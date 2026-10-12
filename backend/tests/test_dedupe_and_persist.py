import json

import pytest

# psycopg2 llega por la capa Postgresql (instalada en el devcontainer).
pytest.importorskip('psycopg2')

from src.dedupe_and_persist import (
    persistencia,  # pylint: disable=wrong-import-position
)
from tests.conftest import (
    importar_handler,  # pylint: disable=wrong-import-position
)


def test_fecha_id_es_yyyymmdd():
    assert persistencia.fecha_id('2026-10-12') == 20261012


@pytest.mark.parametrize('valor,esperado', [
    ('2025-08-05', '2025-08-05'),
    ('2026-10-06T17:19:36.000Z', '2026-10-06'),
    (None, None),
    ('ayer', None),
])
def test_publicado_en(valor, esperado):
    assert persistencia.publicado_en(valor) == esperado


@pytest.mark.parametrize('registro,esperado', [
    ({
        'latitud': 6.2,
        'longitud': -75.5,
        'coordenadas_aproximadas': False
    }, True),
    ({
        'latitud': 6.2,
        'longitud': -75.5,
        'coordenadas_aproximadas': True
    }, False),
    ({
        'latitud': None,
        'longitud': None
    }, False),
])
def test_solo_coordenadas_exactas_agrupan_por_edificio(registro, esperado):
    assert persistencia.coordenadas_exactas(registro) is esperado


def test_proyecto_nuevo_nunca_se_fusiona():
    # No llega a consultar la base: los proyectos no se deduplican.
    assert persistencia._buscar_inmueble(  # pylint: disable=protected-access
        None, {
            'es_nuevo': True
        },
        edificio_id=1,
        tipo_id=1) is None


def test_sin_edificio_nunca_se_fusiona():
    assert persistencia._buscar_inmueble(  # pylint: disable=protected-access
        None, {
            'es_nuevo': False
        },
        edificio_id=None,
        tipo_id=1) is None


def test_handler_persiste_cada_mensaje(monkeypatch):
    monkeypatch.setenv('RDS_CREDENTIALS_SECRET_NAME', '/proptech-rds/test')
    handler = importar_handler('src.dedupe_and_persist.handler')
    conexion = object()
    recibidos = []
    monkeypatch.setattr(handler, 'get_connection', lambda nombre: conexion)
    monkeypatch.setattr(handler, 'persistir', lambda c, r: recibidos.append(
        (c, r)) or (1, 2))

    registro = {
        'portal': 'fincaraiz',
        'listing_id': '5399371'
    }
    handler.handler({
        'Records': [{
            'body': json.dumps(registro)
        }]
    }, None)

    assert recibidos == [(conexion, registro)]
