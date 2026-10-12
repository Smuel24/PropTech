import json

import boto3
import pytest
from moto import mock_aws

from tests.conftest import importar_handler

BUCKET = 'proptech-listings-raw-test'
MENSAJE = {
    'portal': 'fincaraiz',
    'busqueda': {
        'operacion': 'venta',
        'tipo': 'apartamentos',
        'ciudad': 'medellin',
    },
    'pagina': 3,
    'fecha': '2026-10-12',
}
KEY = 'raw/fincaraiz/2026-10-12/venta-apartamentos-medellin/pagina-003.json'


@pytest.fixture
def entorno(monkeypatch, sin_pausas):
    with mock_aws():
        s3 = boto3.client('s3')
        s3.create_bucket(Bucket=BUCKET)
        monkeypatch.setenv('RAW_LISTINGS_BUCKET_NAME', BUCKET)
        handler = importar_handler('src.page_scraper.handler')
        yield handler, s3


def _evento(mensaje):
    return {
        'Records': [{
            'body': json.dumps(mensaje)
        }]
    }


def _leer(s3, key):
    return json.loads(s3.get_object(Bucket=BUCKET, Key=key)['Body'].read())


def test_guarda_la_pagina_en_s3_sin_pii(entorno, html_fincaraiz, monkeypatch):
    handler, s3 = entorno
    urls = []
    monkeypatch.setattr(handler, 'descargar',
                        lambda url: urls.append(url) or html_fincaraiz)

    handler.handler(_evento(MENSAJE), None)

    assert urls == [
        'https://www.fincaraiz.com.co/venta/apartamentos/medellin/antioquia'
        '/pagina3'
    ]
    guardado = _leer(s3, KEY)
    assert guardado['portal'] == 'fincaraiz'
    assert guardado['pagina'] == 3
    assert len(guardado['anuncios']) == 21
    assert all('owner' not in a for a in guardado['anuncios'])


def test_reprocesar_el_mismo_mensaje_no_duplica(entorno, html_fincaraiz,
                                                monkeypatch):
    handler, s3 = entorno
    monkeypatch.setattr(handler, 'descargar', lambda url: html_fincaraiz)

    handler.handler(_evento(MENSAJE), None)
    handler.handler(_evento(MENSAJE), None)

    objetos = s3.list_objects_v2(Bucket=BUCKET)['Contents']
    assert [o['Key'] for o in objetos] == [KEY]


def test_pagina_vacia_no_guarda_nada(entorno, monkeypatch):
    handler, s3 = entorno
    vacia = ('<script id="__NEXT_DATA__">'
             '{"props": {"pageProps": {"fetchResult": {}}}}</script>')
    monkeypatch.setattr(handler, 'descargar', lambda url: vacia)

    handler.handler(_evento(MENSAJE), None)

    assert s3.list_objects_v2(Bucket=BUCKET)['KeyCount'] == 0


def test_bloqueo_del_portal_lanza_error_para_que_sqs_reintente(
        entorno, monkeypatch):
    handler, _ = entorno
    monkeypatch.setattr(handler, 'descargar',
                        lambda url: '<html>Acceso denegado</html>')

    with pytest.raises(Exception, match='__NEXT_DATA__'):
        handler.handler(_evento(MENSAJE), None)
