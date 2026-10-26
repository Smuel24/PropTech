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
    ] + [_anuncio(str(i)) for i in range(10, 22)],
}


@pytest.fixture
def entorno():
    with mock_aws():
        s3 = boto3.client('s3')
        s3.create_bucket(Bucket=BUCKET)
        handler = importar_handler('src.validate_and_clean.handler')
        yield handler, s3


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


def _leer(s3, prefijo, key=KEY):
    return json.loads(
        s3.get_object(Bucket=BUCKET, Key=key.replace('raw/', prefijo,
                                                     1))['Body'].read())


def test_guarda_limpios_en_clean_y_rechazados_en_rejected(entorno):
    handler, s3 = entorno
    _subir(s3, PAGINA)

    handler.handler(_evento(KEY), None)

    limpios = _leer(s3, 'clean/')['anuncios']
    assert sorted(a['listing_id']
                  for a in limpios) == sorted(['1'] +
                                              [str(i) for i in range(10, 22)])
    primero = next(a for a in limpios if a['listing_id'] == '1')
    assert primero['portal'] == 'ciencuadras'
    assert primero['fecha'] == '2026-10-12'
    assert primero['fuente_s3_key'] == KEY
    assert primero['precio_m2'] == 5_000_000
    assert primero['barrio'] == 'Belen'
    assert primero['direccion_normalizada'] == 'calle 30 # 76-20'
    assert primero['payload']['id'] == '1'  # el crudo va para anuncios_raw

    rechazados = _leer(s3, 'rejected/')['rechazados']
    assert {
        r['anuncio']['id']: r['motivos']
        for r in rechazados
    } == {
        '2': ['area_invalida'],
        '3': ['ciudad_fuera_de_alcance'],
    }


def test_sin_rechazados_no_escribe_en_rejected(entorno):
    handler, s3 = entorno
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1')]
    })

    handler.handler(_evento(KEY), None)

    claves = [o['Key'] for o in s3.list_objects_v2(Bucket=BUCKET)['Contents']]
    assert sorted(claves) == sorted([KEY, KEY.replace('raw/', 'clean/', 1)])


def test_pagina_sin_limpios_deja_clean_vacio(entorno):
    # Reprocesar con reglas nuevas no debe dejar limpios viejos en clean/.
    handler, s3 = entorno
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('3', city='Rionegro')]
    })

    handler.handler(_evento(KEY), None)

    assert _leer(s3, 'clean/')['anuncios'] == []


def test_un_anuncio_con_forma_inesperada_no_tumba_la_pagina(entorno):
    handler, s3 = entorno
    roto = _anuncio('99', coordinates='no-es-un-dict')
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1'), roto]
    })

    handler.handler(_evento(KEY), None)

    assert [a['listing_id'] for a in _leer(s3, 'clean/')['anuncios']] == ['1']
    assert _leer(s3,
                 'rejected/')['rechazados'][0]['motivos'] == ['error_de_mapeo']


def test_llave_con_caracteres_codificados_en_el_evento(entorno):
    # S3 manda la llave codificada en el evento (espacios como "+").
    handler, s3 = entorno
    key = 'raw/ciencuadras/2026-10-12/venta-medellin-belen casa/pagina-001.json'
    _subir(s3, {
        **PAGINA, 'anuncios': [_anuncio('1')]
    }, key=key)

    handler.handler(_evento(key.replace(' ', '+')), None)

    assert len(_leer(s3, 'clean/', key=key)['anuncios']) == 1
