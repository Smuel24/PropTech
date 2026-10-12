import json
import logging
import os

from src.common.postgres import get_connection
from src.dedupe_and_persist.persistencia import persistir

logger = logging.getLogger()
logger.setLevel(logging.INFO)

RDS_CREDENTIALS_SECRET_NAME = os.environ['RDS_CREDENTIALS_SECRET_NAME']


def handler(event, context):
    # batchSize: 1 -> un anuncio por invocación. Si falla (p. ej. RDS
    # apagado), SQS lo reintenta y a los 3 intentos lo manda a la DLQ.
    for record in event['Records']:
        registro = json.loads(record['body'])
        conexion = get_connection(RDS_CREDENTIALS_SECRET_NAME)
        anuncio_id, inmueble_id = persistir(conexion, registro)
        logger.info('%s/%s -> anuncio %s, inmueble %s', registro['portal'],
                    registro['listing_id'], anuncio_id, inmueble_id)
