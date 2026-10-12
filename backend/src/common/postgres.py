import json

import boto3
import psycopg2

secrets_client = boto3.client('secretsmanager')

_CACHE = {}


def get_connection(secret_name):
    # La conexión se reutiliza entre invocaciones de la misma Lambda. Si RDS
    # se reinició (conexión cerrada), se abre una nueva.
    conexion = _CACHE.get(secret_name)
    if conexion is None or conexion.closed:
        secret = json.loads(
            secrets_client.get_secret_value(
                SecretId=secret_name)['SecretString'])
        conexion = psycopg2.connect(
            host=secret['host'],
            port=secret['port'],
            dbname=secret['dbname'],
            user=secret['username'],
            password=secret['password'],
            sslmode='require',
        )
        _CACHE[secret_name] = conexion
    return conexion
