import json

import boto3
import pytest
from moto import mock_aws

from tests.conftest import importar_handler

BUCKET = 'proptech-listings-raw-test'
KEY = 'raw/ciencuadras/2026-10-12/venta-medellin-belen-casa/pagina-001.json'


def _anuncio(id_, **cambios):
    return {
        'id': id_,
        'url': f'/inmueble/casa-en-venta-{id_}',
        'offerType': 'Venta',
        'salePrice': 450000000,
        'rentPrice': 0,
        'realEstateType': 'Casa',
        'area': '90',
        'rooms': '3',
        'stratum': '3',
        'city': 'Medellín',
        'neighborhood': 'BELEN',
        'locality': 'Belén',
        'coordinates': {
            'latitude': 6.23,
            'longitude': -75.6
        },
        'address': 'CL 30 # 76-20',
        **cambios,
    }


PAGINA = {
    'portal':
        'ciencuadras',
    'url':
        'https://www.ciencuadras.com/venta/medellin/belen/casa',
    'busqueda': {
        'operacion': 'venta',
        'ciudad': 'medellin',
        'ruta': '/venta/medellin/belen/casa',
    },
    'pagina':
        1,
    'scraped_at':
        '2026-10-12T02:00:00-05:00',
    'anuncios': [
        _anuncio('1'),
        _anuncio('2', area='-90'),  # área negativa
        _anuncio('3', city='Rionegro'),  # fuera del Valle de Aburrá
    ] + [_anuncio(str(i)) for i in range(10, 22)],  # 12 más: dos lotes SQS
}


@pytest.fixture
def entorno(monkeypatch):
    with mock_aws():
        s3 = boto3.client('s3')
        s3.create_bucket(Bucket=BUCKET)
        sqs = boto3.client('sqs')
        queue_url = sqs.create_queue(
            QueueName='listings-to-persist')['QueueUrl']
        monkeypatch.setenv('LISTINGS_TO_PERSIST_QUEUE_URL', queue_url)
        handler = importar_handler('src.validate_and_clean.handler')
        yield handler, s3, sqs, queue_url


def _evento(key):
    return {
        'Records': [{
            's3': {
                'bucket': {
                    'name': BUCKET
                },
                'object': {
                    'key': key
                },
            }
        }]
    }


def _subir(s3, pagina, key=KEY):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(pagina))


def _mensajes(sqs, queue_url):
    mensajes = []
    while True:
        lote = sqs.receive_message(QueueUrl=queue_url,
                                   MaxNumberOfMessages=10).get('Messages', [])
        if not lote:
            return mensajes
        mensajes += [json.loads(m['Body']) for m in lote]
        for m in lote:
            sqs.delete_message(QueueUrl=queue_url,
                               ReceiptHandle=m['ReceiptHandle'])


def test_encola_los_limpios_y_guarda_los_rechazados(entorno):
    handler, s3, sqs, queue_url = entorno
    _subir(s3, PAGINA)

    handler.handler(_evento(KEY), None)

    mensajes = _mensajes(sqs, queue_url)
    assert sorted(m['listing_id']
                  for m in mensajes) == sorted(['1'] +
                                               [str(i) for i in range(10, 22)])
    primero = next(m for m in mensajes if m['listing_id'] == '1')
    assert primero['portal'] == 'ciencuadras'
    assert primero['fecha'] == '2026-10-12'
    assert primero['fuente_s3_key'] == KEY
    assert primero['precio_m2'] == 5_000_000
    assert primero['barrio'] == 'Belen'
    assert primero['direccion_normalizada'] == 'calle 30 # 76-20'
    assert primero['payload']['id'] == '1'  # el crudo viaja para anuncios_raw

    rechazados = json.loads(
        s3.get_object(Bucket=BUCKET,
                      Key=KEY.replace('raw/', 'rejected/',
                                      1))['Body'].read())['rechazados']
    assert {
        r['anuncio']['id']: r['motivos']
        for r in rechazados
    } == {
        '2': ['area_invalida'],
        '3': ['ciudad_fuera_de_alcance'],
    }


def test_sin_rechazados_no_escribe_en_rejected(entorno):
    handler, s3, _, _ = entorno
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1')]
    })

    handler.handler(_evento(KEY), None)

    claves = [o['Key'] for o in s3.list_objects_v2(Bucket=BUCKET)['Contents']]
    assert claves == [KEY]


def test_un_anuncio_con_forma_inesperada_no_tumba_la_pagina(entorno):
    handler, s3, sqs, queue_url = entorno
    roto = _anuncio('99', coordinates='no-es-un-dict')
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1'), roto]
    })

    handler.handler(_evento(KEY), None)

    assert [m['listing_id'] for m in _mensajes(sqs, queue_url)] == ['1']
    rechazados = json.loads(
        s3.get_object(Bucket=BUCKET,
                      Key=KEY.replace('raw/', 'rejected/',
                                      1))['Body'].read())['rechazados']
    assert rechazados[0]['motivos'] == ['error_de_mapeo']


def test_llave_con_caracteres_codificados_en_el_evento(entorno):
    # S3 manda la llave codificada en el evento (espacios como "+").
    handler, s3, sqs, queue_url = entorno
    key = 'raw/ciencuadras/2026-10-12/venta-medellin-belen casa/pagina-001.json'
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1')]
    }, key=key)

    handler.handler(_evento(key.replace(' ', '+')), None)

    assert len(_mensajes(sqs, queue_url)) == 1
