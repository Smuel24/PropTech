import json
from datetime import datetime

import boto3
import pytest
from moto import mock_aws

# psycopg2 llega por la capa Postgresql (instalada en el devcontainer).
pytest.importorskip('psycopg2')

# Estos imports van después de importorskip: sin psycopg2 fallarían.
# pylint: disable=wrong-import-position
from src.dedupe_and_persist import persistencia
from tests.conftest import importar_handler

# pylint: enable=wrong-import-position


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


BUCKET = 'proptech-listings-raw-test'


@pytest.fixture
def batch(monkeypatch):
    with mock_aws():
        s3 = boto3.client('s3')
        s3.create_bucket(Bucket=BUCKET)
        monkeypatch.setenv('RAW_LISTINGS_BUCKET_NAME', BUCKET)
        monkeypatch.setenv('RDS_CREDENTIALS_SECRET_NAME', '/proptech-rds/test')
        handler = importar_handler('src.dedupe_and_persist.handler')
        guardados = []
        monkeypatch.setattr(handler, 'get_connection', lambda nombre: object())
        monkeypatch.setattr(
            handler, 'persistir',
            lambda c, r: guardados.append(r['listing_id']) or (1, 2))
        refrescos = []
        monkeypatch.setattr(handler, 'refrescar_vistas', refrescos.append)
        yield handler, s3, guardados, refrescos


def _limpio(s3, key, *ids):
    s3.put_object(Bucket=BUCKET,
                  Key=key,
                  Body=json.dumps({
                      'fuente':
                          key.replace('clean/', 'raw/', 1),
                      'anuncios': [{
                          'portal': key.split('/')[1],
                          'listing_id': i
                      } for i in ids],
                  }))


def test_batch_carga_solo_la_fecha_pedida_de_todos_los_portales(batch):
    handler, s3, guardados, refrescos = batch
    _limpio(s3, 'clean/fincaraiz/2026-10-25/venta-medellin/pagina-001.json',
            'f1', 'f2')
    _limpio(
        s3, 'clean/ciencuadras/2026-10-25/venta-medellin-belen/'
        'pagina-001.json', 'c1')
    _limpio(s3, 'clean/fincaraiz/2026-10-24/venta-medellin/pagina-001.json',
            'viejo')

    resumen = handler.handler({
        'fecha': '2026-10-25'
    }, None)

    assert sorted(guardados) == ['c1', 'f1', 'f2']
    assert len(refrescos) == 1  # vistas de mercado, una vez al final
    assert resumen == {
        'fecha': '2026-10-25',
        'paginas': 2,
        'guardados': 3
    }


def test_batch_sigue_si_un_anuncio_falla_y_al_final_lanza_error(
        batch, monkeypatch):
    handler, s3, _, refrescos = batch
    _limpio(s3, 'clean/fincaraiz/2026-10-25/venta-medellin/pagina-001.json',
            'malo', 'bueno')
    guardados = []

    def persistir(_, registro):
        if registro['listing_id'] == 'malo':
            raise ValueError('falla de prueba')
        guardados.append(registro['listing_id'])

    monkeypatch.setattr(handler, 'persistir', persistir)

    with pytest.raises(RuntimeError, match='Fallaron 1'):
        handler.handler({
            'fecha': '2026-10-25'
        }, None)
    assert guardados == ['bueno']
    assert len(refrescos) == 1  # lo que sí se guardó entra a las vistas


def test_batch_sin_fecha_usa_el_dia_de_colombia(batch, monkeypatch):
    handler, s3, guardados, _ = batch
    _limpio(s3, 'clean/metrocuadrado/2026-10-25/venta-medellin/'
            'pagina-001.json', 'm1')
    monkeypatch.setattr(handler, 'ahora_colombia',
                        lambda: datetime(2026, 10, 25, 6, 0))

    handler.handler({}, None)

    assert guardados == ['m1']


def test_batch_sin_datos_del_dia_no_refresca_las_vistas(batch):
    handler, _, guardados, refrescos = batch

    resumen = handler.handler({
        'fecha': '2026-10-25'
    }, None)

    assert guardados == [] and refrescos == []
    assert resumen == {
        'fecha': '2026-10-25'
    }
