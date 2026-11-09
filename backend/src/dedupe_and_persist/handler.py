import json
import logging
import os
from collections import Counter

import boto3

from src.common.fechas import ahora_colombia
from src.common.postgres import get_connection
from src.dedupe_and_persist.persistencia import (
    persistir,
    refrescar_vistas,
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3_client = boto3.client('s3')

RAW_LISTINGS_BUCKET_NAME = os.environ['RAW_LISTINGS_BUCKET_NAME']
RDS_CREDENTIALS_SECRET_NAME = os.environ['RDS_CREDENTIALS_SECRET_NAME']

CLEAN_PREFIX = 'clean/'


def handler(event, context):  # pylint: disable=unused-argument
    # Batch diario: EventBridge lo dispara cuando ya terminó el scraping de
    # los 3 portales. A mano se puede recargar un día con {"fecha": "..."}.
    fecha = (event or {}).get('fecha') or ahora_colombia().strftime('%Y-%m-%d')

    conteo = Counter()
    for object_key in _paginas_limpias(fecha):
        response = s3_client.get_object(Bucket=RAW_LISTINGS_BUCKET_NAME,
                                        Key=object_key)
        pagina = json.loads(response['Body'].read())
        conteo['paginas'] += 1
        for registro in pagina['anuncios']:
            try:
                # get_connection reconecta si RDS cerró la conexión.
                persistir(get_connection(RDS_CREDENTIALS_SECRET_NAME), registro)
                conteo['guardados'] += 1
            except Exception:  # pylint: disable=broad-except
                # Un anuncio que falla no detiene la carga del resto; se
                # reporta al final y se puede recargar el día (idempotente).
                logger.exception('No se pudo guardar %s/%s de %s',
                                 registro.get('portal'),
                                 registro.get('listing_id'), object_key)
                conteo['fallidos'] += 1

    # Aunque algunos anuncios fallen, los que sí se guardaron ya cuentan en
    # las estadísticas de mercado.
    if conteo['guardados']:
        refrescar_vistas(get_connection(RDS_CREDENTIALS_SECRET_NAME))

    resumen = {
        'fecha': fecha,
        **conteo
    }
    logger.info(json.dumps(resumen))
    if conteo['fallidos']:
        # Error -> métrica Errors y destino onFailure (DLQ).
        raise RuntimeError(f'Fallaron {conteo["fallidos"]} anuncios: {resumen}')
    return resumen


def _paginas_limpias(fecha):
    # clean/<portal>/<yyyy-mm-dd>/<busqueda>/pagina-NNN.json
    paginator = s3_client.get_paginator('list_objects_v2')
    for portal in _portales():
        prefijo = f'{CLEAN_PREFIX}{portal}/{fecha}/'
        for pagina in paginator.paginate(Bucket=RAW_LISTINGS_BUCKET_NAME,
                                         Prefix=prefijo):
            for objeto in pagina.get('Contents', []):
                yield objeto['Key']


def _portales():
    # Las carpetas de primer nivel de clean/: no hay que mantener otra lista
    # de portales aquí.
    respuesta = s3_client.list_objects_v2(Bucket=RAW_LISTINGS_BUCKET_NAME,
                                          Prefix=CLEAN_PREFIX,
                                          Delimiter='/')
    return [
        p['Prefix'].removeprefix(CLEAN_PREFIX).rstrip('/')
        for p in respuesta.get('CommonPrefixes', [])
    ]
