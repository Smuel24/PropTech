import json
import logging
import os
import time

import boto3

from src.common.fechas import ahora_colombia
from src.common.http import descargar
from src.common.portales import obtener_portal

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3_client = boto3.client('s3')

RAW_LISTINGS_BUCKET_NAME = os.environ['RAW_LISTINGS_BUCKET_NAME']

RAW_PREFIX = 'raw/'
PAUSA_SEGUNDOS = 3


def handler(event, context):  # pylint: disable=unused-argument
    # batchSize: 1 -> un mensaje (una página) por invocación. Si falla, SQS
    # lo reintenta y a los 3 intentos lo manda a la DLQ.
    for record in event['Records']:
        _procesar_pagina(json.loads(record['body']))


def _procesar_pagina(mensaje):
    portal = obtener_portal(mensaje['portal'])
    url = portal.url_pagina(mensaje['busqueda'], mensaje['pagina'])

    html = descargar(url)
    anuncios = [portal.quitar_pii(a) for a in portal.extraer_anuncios(html)]

    if anuncios:
        _guardar(portal, mensaje, url, anuncios)
    else:
        # Pasa si el portal tiene menos páginas que cuando se encoló.
        logger.warning('Página sin anuncios: %s', url)

    # Cortesía con el portal: con concurrencia 2, ~1 petición cada 2 s.
    time.sleep(PAUSA_SEGUNDOS)


def _guardar(portal, mensaje, url, anuncios):
    busqueda = mensaje['busqueda']
    # Llave determinística: reprocesar el mismo mensaje sobrescribe el mismo
    # objeto en vez de crear un duplicado (idempotencia).
    key = (f"{RAW_PREFIX}{mensaje['portal']}/{mensaje['fecha']}/"
           f"{portal.nombre_busqueda(busqueda)}/"
           f"pagina-{mensaje['pagina']:03d}.json")
    cuerpo = {
        'portal': mensaje['portal'],
        'url': url,
        'busqueda': busqueda,
        'pagina': mensaje['pagina'],
        'scraped_at': ahora_colombia().isoformat(),
        'anuncios': anuncios,
    }
    s3_client.put_object(
        Bucket=RAW_LISTINGS_BUCKET_NAME,
        Key=key,
        Body=json.dumps(cuerpo, ensure_ascii=False).encode('utf-8'),
        ContentType='application/json',
    )
    logger.info('%d anuncios -> s3://%s/%s', len(anuncios),
                RAW_LISTINGS_BUCKET_NAME, key)
