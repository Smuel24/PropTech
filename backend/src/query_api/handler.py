import datetime as dt
import decimal
import json
import logging
import os

import psycopg2

from src.common.postgres import get_connection
from src.query_api import consultas

logger = logging.getLogger()
logger.setLevel(logging.INFO)

READONLY_CREDENTIALS_SECRET_NAME = os.environ[
    'READONLY_CREDENTIALS_SECRET_NAME']
STATEMENT_TIMEOUT_MS = int(os.environ['STATEMENT_TIMEOUT_MS'])

# Ruta de API Gateway (event['resource']) -> función que la atiende.
RUTAS = {
    '/zonas/precio-m2':
        lambda cursor, params, _: consultas.precio_m2_por_zona(cursor, params),
    '/zonas/{barrio}/evolucion':
        lambda cursor, params, ruta: consultas.evolucion(
            cursor, params, ruta.get('barrio')),
    '/comparar':
        lambda cursor, params, _: consultas.comparar(cursor, params),
    '/anuncios':
        lambda cursor, params, _: consultas.anuncios(cursor, params),
    '/anuncios/{id}/historial':
        lambda cursor, _, ruta: consultas.historial(cursor, {
            'id': ruta.get('id')
        }),
}

# Con integración lambda-proxy, `cors: true` solo responde el preflight
# (OPTIONS): la respuesta real también debe traer el encabezado.
HEADERS = {
    'Content-Type': 'application/json',
    'Access-Control-Allow-Origin': '*',
}


def handler(event, context):  # pylint: disable=unused-argument
    ruta = event.get('resource')
    atender = RUTAS.get(ruta)
    if atender is None:
        return _respuesta(404, {
            'error': f'Ruta no encontrada: {ruta}'
        })

    params = event.get('queryStringParameters') or {}
    ruta_params = event.get('pathParameters') or {}
    try:
        cuerpo = _consultar(atender, params, ruta_params)
    except consultas.ParametroInvalido as error:
        return _respuesta(400, {
            'error': str(error)
        })
    except psycopg2.Error:
        # El detalle va al log, no al usuario.
        logger.exception('Falló la consulta de %s', ruta)
        return _respuesta(500, {
            'error': 'Error consultando la base'
        })
    return _respuesta(200, cuerpo)


def _consultar(atender, params, ruta_params):
    conexion = get_connection(READONLY_CREDENTIALS_SECRET_NAME)
    try:
        with conexion.cursor() as cursor:
            # Postgres corta la consulta antes de que la Lambda se cuelgue.
            cursor.execute('SET statement_timeout = %s',
                           (STATEMENT_TIMEOUT_MS, ))
            return atender(cursor, params, ruta_params)
    finally:
        # Solo lectura: se cierra la transacción para que la conexión
        # reutilizada no quede "idle in transaction" ni vea datos viejos.
        if not conexion.closed:
            conexion.rollback()


def _respuesta(codigo, cuerpo):
    return {
        'statusCode': codigo,
        'headers': HEADERS,
        'body': json.dumps(cuerpo, default=_json_safe, ensure_ascii=False),
    }


def _json_safe(valor):
    # Tipos de Postgres que json no sabe escribir.
    if isinstance(valor, (dt.date, dt.datetime)):
        return valor.isoformat()
    if isinstance(valor, decimal.Decimal):
        return float(valor)
    raise TypeError(f'No serializable: {type(valor).__name__}')
