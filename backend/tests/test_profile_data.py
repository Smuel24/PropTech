import json

import boto3
import pytest
from moto import mock_aws

from src.profile_data import calidad
from tests.conftest import importar_handler

BUCKET = 'proptech-test'
PESOS = {
    'completitud': 0.25,
    'validez': 0.25,
    'exactitud': 0.20,
    'unicidad': 0.15,
    'consistencia': 0.15,
}


def _anuncio(**campos):
    base = {
        'operacion': 'venta',
        'precio_m2': 6_000_000,
        'barrio': 'Laureles',
        'estrato': 4,
        'habitaciones': 3,
        'banos': 2,
        'garajes': 1,
        'latitud': 6.2,
        'longitud': -75.6,
        'coordenadas_aproximadas': False,
        'direccion': 'calle 10 # 20-30',
        'titulo': 'Apartamento',
        'imagen_url': 'https://x/y.jpg',
        'administracion': 300_000,
        'publicado_en': '2026-11-01',
    }
    return {
        **base,
        **campos
    }


# --- Dimensiones --------------------------------------------------------------


def test_completitud_cuenta_campos_vacios():
    limpios = [_anuncio(), _anuncio(estrato=None, direccion='')]
    por_campo = calidad.completitud_por_campo(limpios)
    assert por_campo['estrato'] == 50.0
    assert por_campo['direccion'] == 50.0
    assert por_campo['barrio'] == 100.0
    # 11 campos: 9 al 100 % y 2 al 50 %.
    assert calidad.completitud(limpios) == round((9 * 100 + 2 * 50) / 11, 1)


def test_coordenadas_aproximadas_no_cuentan_como_completas():
    por_campo = calidad.completitud_por_campo(
        [_anuncio(coordenadas_aproximadas=True)])
    assert por_campo['coordenadas_exactas'] == 0.0


def test_validez_y_sin_datos():
    assert calidad.validez(90, 10) == 90.0
    assert calidad.validez(0, 0) is None


def test_exactitud_marca_el_precio_atipico():
    normales = [_anuncio(precio_m2=v) for v in (5e6, 5.5e6, 6e6, 6.5e6, 7e6)]
    absurdo = _anuncio(precio_m2=90e6)
    assert calidad.exactitud(normales) == 100.0
    assert calidad.exactitud(normales + [absurdo]) == round(100 * 5 / 6, 1)


def test_exactitud_separa_venta_de_arriendo():
    # El m² de arriendo (miles) no es atípico frente al de venta (millones).
    venta = [_anuncio(precio_m2=v) for v in (5e6, 5.5e6, 6e6, 6.5e6)]
    arriendo = [
        _anuncio(operacion='arriendo', precio_m2=v)
        for v in (40e3, 45e3, 50e3, 55e3)
    ]
    assert calidad.exactitud(venta + arriendo) == 100.0


def test_motivos_de_rechazo():
    rechazados = [{
        'motivos': ['area_invalida']
    }, {
        'motivos': ['area_invalida', 'precio_invalido']
    }]
    assert calidad.motivos_de_rechazo(rechazados) == {
        'area_invalida': 2,
        'precio_invalido': 1,
    }


def test_dqs_con_los_numeros_del_sprint_1():
    # Con los pesos propuestos, el dataset sintético da 86,8 (el informe
    # del Sprint 1 reportó 87,1 con pesos que no quedaron documentados).
    dimensiones = {
        'completitud': 91.7,
        'validez': 90.2,
        'exactitud': 98.7,
        'unicidad': 80.2,
        'consistencia': 63.6,
    }
    assert calidad.dqs(dimensiones, PESOS) == 86.8


def test_dqs_reparte_el_peso_de_lo_que_falta():
    dimensiones = {
        'completitud': 80.0,
        'validez': 100.0,
        'exactitud': None,
        'unicidad': None,
        'consistencia': None,
    }
    # Solo quedan completitud y validez, con el mismo peso.
    assert calidad.dqs(dimensiones, PESOS) == 90.0
    assert calidad.dqs(dict.fromkeys(PESOS), PESOS) is None


# --- Handler -----------------------------------------------------------------


class _CursorFalso:

    def __init__(self, respuestas):
        self._respuestas = list(respuestas)

    def execute(self, sql, parametros=None):
        pass

    def fetchone(self):
        return self._respuestas.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class _ConexionFalsa:

    def __init__(self, respuestas):
        self._cursor = _CursorFalso(respuestas)
        self.rollbacks = 0

    def cursor(self):
        return self._cursor

    def rollback(self):
        self.rollbacks += 1


@pytest.fixture
def perfilador(monkeypatch):
    # psycopg2 llega por la capa Postgresql (instalada en el devcontainer).
    pytest.importorskip('psycopg2')
    with mock_aws():
        s3 = boto3.client('s3')
        s3.create_bucket(Bucket=BUCKET)
        monkeypatch.setenv('RAW_LISTINGS_BUCKET_NAME', BUCKET)
        monkeypatch.setenv('READONLY_CREDENTIALS_SECRET_NAME', 'secreto')
        for dimension, peso in PESOS.items():
            monkeypatch.setenv(f'PESO_{dimension.upper()}', str(peso))
        handler = importar_handler('src.profile_data.handler')
        # 10 anuncios -> 9 inmuebles; 4 edificios con varios, 3 coherentes.
        conexion = _ConexionFalsa([(10, 9), (3, 4)])
        monkeypatch.setattr(handler, 'get_connection', lambda _: conexion)
        yield handler, s3, conexion


def _subir(s3, key, cuerpo):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(cuerpo))


def test_informe_y_metricas_del_dia(perfilador):
    handler, s3, conexion = perfilador
    fecha = '2026-11-08'
    ruta = f'fincaraiz/{fecha}/venta-apartamento-medellin/pagina-001.json'
    _subir(s3, f'clean/{ruta}', {
        'anuncios': [_anuncio()] * 3
    })
    _subir(s3, f'rejected/{ruta}', {
        'rechazados': [{
            'motivos': ['area_invalida'],
            'anuncio': {}
        }]
    })
    # Un día de otra fecha no debe contar.
    _subir(s3, 'clean/fincaraiz/2026-11-07/x/pagina-001.json', {
        'anuncios': [_anuncio()] * 50
    })

    respuesta = handler.handler({
        'fecha': fecha
    }, None)

    informe = json.loads(
        s3.get_object(Bucket=BUCKET,
                      Key=f'profiling/{fecha}.json')['Body'].read())
    assert respuesta == {
        'fecha': fecha,
        'dqs': informe['dqs']
    }
    assert informe['por_portal']['fincaraiz']['limpios'] == 3
    assert informe['por_portal']['fincaraiz']['validez'] == 75.0
    # Un portal sin datos queda en 0 (es lo que dispara la alarma).
    assert informe['por_portal']['ciencuadras']['limpios'] == 0
    assert informe['dimensiones']['unicidad'] == 90.0
    assert informe['dimensiones']['consistencia'] == 75.0
    assert informe['motivos_de_rechazo'] == {
        'area_invalida': 1
    }
    assert conexion.rollbacks == 1

    metricas = boto3.client('cloudwatch').list_metrics(
        Namespace='PropTech/Calidad')['Metrics']
    nombres = {(m['MetricName'], tuple(d['Value']
                                       for d in m['Dimensions']))
               for m in metricas}
    assert ('AnunciosLimpios', ('ciencuadras', )) in nombres
    assert ('DQS', ()) in nombres


def test_dia_sin_datos_en_el_oro(perfilador, monkeypatch):
    handler, s3, _ = perfilador
    monkeypatch.setattr(handler, 'get_connection',
                        lambda _: _ConexionFalsa([(0, 0), (0, 0)]))
    _subir(s3, 'clean/fincaraiz/2026-11-08/x/pagina-001.json', {
        'anuncios': [_anuncio()]
    })

    handler.handler({
        'fecha': '2026-11-08'
    }, None)

    informe = json.loads(
        s3.get_object(Bucket=BUCKET,
                      Key='profiling/2026-11-08.json')['Body'].read())
    assert set(
        informe['dimensiones_sin_datos']) == {'unicidad', 'consistencia'}
    assert informe['dqs'] is not None
