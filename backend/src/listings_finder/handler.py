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

sqs_client = boto3.client('sqs')

PAGES_TO_SCRAPE_QUEUE_URL = os.environ['PAGES_TO_SCRAPE_QUEUE_URL']
MAX_PAGES = int(os.environ['MAX_PAGES'])
MAX_BUSQUEDAS = int(os.environ['MAX_BUSQUEDAS'])

PAUSA_SEGUNDOS = 3
SQS_BATCH_SIZE = 10


def handler(event, context):  # pylint: disable=unused-argument
    nombre_portal = event['portal']
    portal = obtener_portal(nombre_portal)
    # La fecha se fija aquí y viaja en cada mensaje: todas las páginas de la
    # corrida caen en la misma carpeta de S3 aunque se procesen tras medianoche.
    hoy = ahora_colombia().date()
    fecha = hoy.isoformat()

    busquedas = _rotar(portal.listar_busquedas(_descargar_con_pausa), hoy)
    logger.info('%s: %d búsquedas', nombre_portal, len(busquedas))

    fallidas = []
    for busqueda in busquedas:
        try:
            paginas = _contar_paginas(portal, busqueda)
        except Exception:
            logger.exception('No se pudo contar páginas de %s', busqueda)
            fallidas.append(busqueda)
            continue
        _encolar_paginas(nombre_portal, busqueda, paginas, fecha)
        logger.info('%s %s: %d páginas encoladas', nombre_portal,
                    portal.nombre_busqueda(busqueda), paginas)

    # Se sigue con las demás búsquedas, pero al final se falla para que el
    # error quede en la métrica Errors de CloudWatch.
    if fallidas:
        raise RuntimeError(f'{len(fallidas)} búsquedas fallaron: {fallidas}')


def _rotar(busquedas, hoy):
    """Si hay más búsquedas que MAX_BUSQUEDAS (Ciencuadras tiene ~3.500
    barrios), toma un bloque distinto cada día: en unos días se recorren
    todas sin saturar el portal en una sola corrida."""
    if len(busquedas) <= MAX_BUSQUEDAS:
        return busquedas
    inicio = (hoy.toordinal() * MAX_BUSQUEDAS) % len(busquedas)
    return (busquedas + busquedas)[inicio:inicio + MAX_BUSQUEDAS]


def _contar_paginas(portal, busqueda):
    # Portales sin paginación (Ciencuadras, Metrocuadrado): cada búsqueda es
    # una sola página y no hace falta descargar nada para saberlo.
    if not portal.PAGINADO:
        return 1
    html = _descargar_con_pausa(portal.url_pagina(busqueda, 1))
    return min(portal.total_paginas(html), MAX_PAGES)


def _descargar_con_pausa(url):
    html = descargar(url)
    time.sleep(PAUSA_SEGUNDOS)
    return html


def _encolar_paginas(nombre_portal, busqueda, paginas, fecha):
    entries = []
    for pagina in range(1, paginas + 1):
        mensaje = {
            'portal': nombre_portal,
            'busqueda': busqueda,
            'pagina': pagina,
            'fecha': fecha,
        }
        entries.append({
            'Id': str(pagina),
            'MessageBody': json.dumps(mensaje),
        })
        if len(entries) == SQS_BATCH_SIZE:
            _send_batch(entries)
            entries = []
    if entries:
        _send_batch(entries)


def _send_batch(entries):
    respuesta = sqs_client.send_message_batch(
        QueueUrl=PAGES_TO_SCRAPE_QUEUE_URL, Entries=entries)
    # send_message_batch no lanza excepción si fallan mensajes sueltos.
    if respuesta.get('Failed'):
        raise RuntimeError(f"SQS rechazó mensajes: {respuesta['Failed']}")
