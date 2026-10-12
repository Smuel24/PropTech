import json
import logging
import os
from collections import Counter
from urllib.parse import unquote_plus

import boto3

from src.common.limpieza import limpiar
from src.common.portales import obtener_portal

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3_client = boto3.client('s3')
sqs_client = boto3.client('sqs')

LISTINGS_TO_PERSIST_QUEUE_URL = os.environ['LISTINGS_TO_PERSIST_QUEUE_URL']

RAW_PREFIX = 'raw/'
REJECTED_PREFIX = 'rejected/'
SQS_BATCH_SIZE = 10


def handler(event, context):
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
                # El crudo viaja para guardarse en anuncios_raw.payload.
                'payload':
                    anuncio,
            })

    _encolar(limpios)
    if rechazados:
        _guardar_rechazados(bucket_name, object_key, rechazados)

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


def _encolar(registros):
    for inicio in range(0, len(registros), SQS_BATCH_SIZE):
        lote = registros[inicio:inicio + SQS_BATCH_SIZE]
        respuesta = sqs_client.send_message_batch(
            QueueUrl=LISTINGS_TO_PERSIST_QUEUE_URL,
            Entries=[{
                'Id': str(i),
                'MessageBody': json.dumps(r, ensure_ascii=False),
            } for i, r in enumerate(lote)],
        )
        # send_message_batch no lanza error si fallan algunos mensajes.
        if respuesta.get('Failed'):
            raise RuntimeError(f"SQS rechazó {len(respuesta['Failed'])} "
                               f"mensajes: {respuesta['Failed']}")


def _guardar_rechazados(bucket_name, object_key, rechazados):
    # Misma ruta que el crudo, bajo rejected/: reprocesar sobrescribe.
    key = REJECTED_PREFIX + object_key.removeprefix(RAW_PREFIX)
    s3_client.put_object(
        Bucket=bucket_name,
        Key=key,
        Body=json.dumps({
            'fuente': object_key,
            'rechazados': rechazados,
        },
                        ensure_ascii=False).encode('utf-8'),
        ContentType='application/json',
    )
