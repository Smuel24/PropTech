import json
import logging
import os
from datetime import datetime

import boto3

from src.common.fechas import ahora_colombia
from src.common.portales import PORTALES
from src.common.postgres import get_connection
from src.profile_data import calidad

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3_client = boto3.client('s3')
cloudwatch_client = boto3.client('cloudwatch')

RAW_LISTINGS_BUCKET_NAME = os.environ['RAW_LISTINGS_BUCKET_NAME']
READONLY_CREDENTIALS_SECRET_NAME = os.environ[
    'READONLY_CREDENTIALS_SECRET_NAME']
# Pesos del DQS, uno por variable (PESO_COMPLETITUD, ...); se ajustan en
# serverless.yml (custom.calidad.pesosDqs) sin tocar código.
DIMENSIONES = ('completitud', 'validez', 'exactitud', 'unicidad',
               'consistencia')
PESOS_DQS = {
    d: float(os.environ[f'PESO_{d.upper()}'])
    for d in DIMENSIONES
}

CLEAN_PREFIX = 'clean/'
REJECTED_PREFIX = 'rejected/'
PROFILING_PREFIX = 'profiling/'
NAMESPACE = 'PropTech/Calidad'


def handler(event, context):  # pylint: disable=unused-argument
    # Diario, después de DedupeAndPersist. A mano se puede perfilar otro día
    # con {"fecha": "yyyy-mm-dd"}.
    fecha = (event or {}).get('fecha') or ahora_colombia().strftime('%Y-%m-%d')

    por_portal = {}
    todos_limpios, todos_rechazados = [], []
    for portal in PORTALES:
        limpios = _leer(portal, fecha, CLEAN_PREFIX, 'anuncios')
        rechazados = _leer(portal, fecha, REJECTED_PREFIX, 'rechazados')
        todos_limpios += limpios
        todos_rechazados += rechazados
        por_portal[portal] = {
            'limpios': len(limpios),
            'rechazados': len(rechazados),
            'validez': calidad.validez(len(limpios), len(rechazados)),
            'completitud': calidad.completitud(limpios),
            'exactitud': calidad.exactitud(limpios),
        }

    oro = _medir_oro(fecha)
    dimensiones = {
        'completitud':
            calidad.completitud(todos_limpios),
        'validez':
            calidad.validez(len(todos_limpios), len(todos_rechazados)),
        'exactitud':
            calidad.exactitud(todos_limpios),
        'unicidad':
            calidad.unicidad(oro['anuncios'], oro['inmuebles']),
        'consistencia':
            calidad.consistencia(oro['edificios_consistentes'],
                                 oro['edificios_con_varios']),
    }
    informe = {
        'fecha': fecha,
        'generado_en': datetime.now().astimezone().isoformat(),
        'dqs': calidad.dqs(dimensiones, PESOS_DQS),
        'pesos': PESOS_DQS,
        'dimensiones': dimensiones,
        'dimensiones_sin_datos': [
            d for d, v in dimensiones.items() if v is None
        ],
        'por_portal': por_portal,
        'completitud_por_campo': calidad.completitud_por_campo(todos_limpios),
        'motivos_de_rechazo': calidad.motivos_de_rechazo(todos_rechazados),
        'oro': oro,
    }

    s3_client.put_object(
        Bucket=RAW_LISTINGS_BUCKET_NAME,
        Key=f'{PROFILING_PREFIX}{fecha}.json',
        Body=json.dumps(informe, ensure_ascii=False, indent=2).encode('utf-8'),
        ContentType='application/json',
    )
    _publicar_metricas(informe)
    logger.info(
        json.dumps({
            'fecha': fecha,
            'dqs': informe['dqs'],
            'dimensiones': dimensiones,
            'limpios': {
                p: v['limpios']
                for p, v in por_portal.items()
            },
        }))
    return {
        'fecha': fecha,
        'dqs': informe['dqs']
    }


def _leer(portal, fecha, prefijo, campo):
    # clean/<portal>/<fecha>/<busqueda>/pagina-NNN.json (rejected/ igual).
    registros = []
    paginator = s3_client.get_paginator('list_objects_v2')
    for pagina in paginator.paginate(Bucket=RAW_LISTINGS_BUCKET_NAME,
                                     Prefix=f'{prefijo}{portal}/{fecha}/'):
        for objeto in pagina.get('Contents', []):
            cuerpo = s3_client.get_object(Bucket=RAW_LISTINGS_BUCKET_NAME,
                                          Key=objeto['Key'])['Body'].read()
            registros += json.loads(cuerpo).get(campo, [])
    return registros


def _medir_oro(fecha):
    # Lo que solo se sabe después de deduplicar: cuántos anuncios del día
    # resultaron ser el mismo inmueble, y si los anuncios de un mismo
    # edificio coinciden en el barrio.
    conexion = get_connection(READONLY_CREDENTIALS_SECRET_NAME)
    fecha_id = int(fecha.replace('-', ''))
    try:
        with conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*), count(DISTINCT inmueble_id)
                FROM hecho_publicaciones WHERE fecha_id = %s
            """, (fecha_id, ))
            anuncios, inmuebles = cursor.fetchone()
            cursor.execute(
                """
                SELECT count(*) FILTER (WHERE barrios = 1), count(*)
                FROM (
                    SELECT i.edificio_id,
                           count(DISTINCT h.ubicacion_id) AS barrios
                    FROM hecho_publicaciones h
                    JOIN inmuebles i ON i.id = h.inmueble_id
                    WHERE h.fecha_id = %s AND i.edificio_id IS NOT NULL
                    GROUP BY i.edificio_id
                    HAVING count(*) > 1
                ) edificios
            """, (fecha_id, ))
            consistentes, con_varios = cursor.fetchone()
    finally:
        # Solo lectura: cierra la transacción de la conexión reutilizada.
        conexion.rollback()
    return {
        'anuncios': anuncios,
        'inmuebles': inmuebles,
        'edificios_con_varios': con_varios,
        'edificios_consistentes': consistentes,
    }


def _publicar_metricas(informe):
    # Las alarmas del stack alerts miran estas métricas: un portal con 0
    # anuncios limpios en el día avisa aunque ninguna Lambda haya fallado.
    datos = [{
        'MetricName': 'AnunciosLimpios',
        'Dimensions': [{
            'Name': 'Portal',
            'Value': portal
        }],
        'Value': valores['limpios'],
        'Unit': 'Count',
    } for portal, valores in informe['por_portal'].items()]
    datos += [{
        'MetricName': 'TasaRechazo',
        'Dimensions': [{
            'Name': 'Portal',
            'Value': portal
        }],
        'Value': 100 - valores['validez'],
        'Unit': 'Percent',
    }
              for portal, valores in informe['por_portal'].items()
              if valores['validez'] is not None]
    if informe['dqs'] is not None:
        datos.append({
            'MetricName': 'DQS',
            'Value': informe['dqs'],
            'Unit': 'None'
        })
    cloudwatch_client.put_metric_data(Namespace=NAMESPACE, MetricData=datos)
