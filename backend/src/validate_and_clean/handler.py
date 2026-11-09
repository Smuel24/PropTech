import json
import logging
from collections import Counter
from urllib.parse import unquote_plus

import boto3

from src.common.limpieza import limpiar
from src.common.portales import obtener_portal

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3_client = boto3.client('s3')

RAW_PREFIX = 'raw/'
CLEAN_PREFIX = 'clean/'
REJECTED_PREFIX = 'rejected/'


def handler(event, context):  # pylint: disable=unused-argument
    # Evento S3 ObjectCreated: un objeto = una página con varios anuncios.
    for record in event['Records']:
        bucket_name = record['s3']['bucket']['name']
        object_key = unquote_plus(record['s3']['object']['key'])
        _procesar_pagina(bucket_name, object_key)


def _procesar_pagina(bucket_name, object_key):
    response = s3_client.get_object(Bucket=bucket_name, Key=object_key)
    pagina = json.loads(response['Body'].read())
    portal = obtener_portal(pagina['portal'])
    operacion = pagina['busqueda']['operacion']

    limpios, rechazados = [], []
    for anuncio in pagina['anuncios']:
        try:
            registro, motivos = limpiar(portal.mapear_a_esquema_comun(anuncio),
                                        operacion)
        except Exception:  # pylint: disable=broad-except
            # Un anuncio con forma inesperada no debe tumbar toda la página.
            logger.exception('No se pudo mapear un anuncio de %s', object_key)
            registro, motivos = {}, ['error_de_mapeo']
        if motivos:
            rechazados.append({
                'motivos': motivos,
                'anuncio': anuncio
            })
        else:
            limpios.append({
                'portal':
                    pagina['portal'],
                'fecha':
                    _fecha(object_key),
                'scraped_at':
                    pagina['scraped_at'],
                'fuente_s3_key':
                    object_key,
                **registro,
                # El crudo va junto para guardarse en anuncios_raw.payload.
                'payload':
                    anuncio,
            })

    # Plata: se escribe siempre, aunque quede vacía, para que reprocesar una
    # página con reglas nuevas no deje limpios viejos en clean/.
    _guardar(bucket_name, CLEAN_PREFIX, object_key, {
        'fuente': object_key,
        'anuncios': limpios,
    })
    if rechazados:
        _guardar(bucket_name, REJECTED_PREFIX, object_key, {
            'fuente': object_key,
            'rechazados': rechazados,
        })

    # Log estructurado: se puede filtrar en CloudWatch Logs Insights.
    logger.info(
        json.dumps({
            'fuente': object_key,
            'anuncios': len(pagina['anuncios']),
            'limpios': len(limpios),
            'rechazados': len(rechazados),
            'motivos': Counter(m for r in rechazados for m in r['motivos']),
        }))


def _fecha(object_key):
    # raw/<portal>/<yyyy-mm-dd>/<busqueda>/pagina-NNN.json
    return object_key.split('/')[2]


def _guardar(bucket_name, prefijo, object_key, cuerpo):
    # Misma ruta que el crudo bajo otro prefijo: reprocesar sobrescribe.
    s3_client.put_object(
        Bucket=bucket_name,
        Key=prefijo + object_key.removeprefix(RAW_PREFIX),
        Body=json.dumps(cuerpo, ensure_ascii=False).encode('utf-8'),
        ContentType='application/json',
    )
