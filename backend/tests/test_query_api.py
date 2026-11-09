import json
from datetime import date
from decimal import Decimal

import pytest

from src.query_api import consultas
from tests.conftest import importar_handler


class CursorFalso:
    """Guarda las consultas y devuelve filas fijas, sin base de datos."""

    def __init__(self, columnas=(), filas=()):
        self.description = [(c, ) for c in columnas]
        self._filas = list(filas)
        self.ejecutadas = []

    def execute(self, sql, parametros=None):
        self.ejecutadas.append((sql, parametros))

    def fetchall(self):
        return self._filas

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class ConexionFalsa:

    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = 0
        self.rollbacks = 0

    def cursor(self):
        return self._cursor

    def rollback(self):
        self.rollbacks += 1


# --- Validación --------------------------------------------------------------


@pytest.mark.parametrize('valor', ['medellin', 'Medellín', 'MEDELLIN'])
def test_ciudad_se_normaliza(valor):
    assert consultas.ciudad(valor) == 'Medellín'


@pytest.mark.parametrize('valor', [None, '', 'Rionegro'])
def test_ciudad_fuera_de_catalogo(valor):
    with pytest.raises(consultas.ParametroInvalido):
        consultas.ciudad(valor)


def test_operacion_invalida():
    with pytest.raises(consultas.ParametroInvalido):
        consultas.operacion('permuta')


def test_tipo_opcional_y_validado():
    assert consultas.tipo(None) is None
    assert consultas.tipo('Apartamento') == 'apartamento'
    with pytest.raises(consultas.ParametroInvalido):
        consultas.tipo('bodega')


def test_barrio_como_quedo_en_la_base():
    # ValidateAndClean guarda clave(...).title().
    assert consultas.barrio('el poblado') == 'El Poblado'
    assert consultas.barrio('LAURELES') == 'Laureles'


def test_barrios_quita_repetidos_y_exige_entre_2_y_5():
    assert consultas.barrios('Laureles, laureles,El Poblado') == [
        'Laureles', 'El Poblado'
    ]
    with pytest.raises(consultas.ParametroInvalido):
        consultas.barrios('Laureles')
    with pytest.raises(consultas.ParametroInvalido):
        consultas.barrios('a,b,c,d,e,f')


@pytest.mark.parametrize('valor', ['abc', '-5'])
def test_entero_invalido(valor):
    with pytest.raises(consultas.ParametroInvalido):
        consultas.entero(valor, 'precio_min')


# --- Consultas ---------------------------------------------------------------


def test_los_valores_van_como_parametros_y_no_en_el_sql():
    cursor = CursorFalso()
    consultas.precio_m2_por_zona(cursor, {
        'ciudad': 'medellin',
        'operacion': 'venta',
    })
    sql, parametros = cursor.ejecutadas[0]
    assert 'Medellín' not in sql
    assert parametros == {
        'ciudad': 'Medellín',
        'operacion': 'venta',
        'tipo': None,
    }


def test_comparar_agrupa_por_barrio_con_su_evolucion():
    cursor = CursorFalso(['barrio', 'tipo', 'mes', 'precio_m2_mediana'], [
        ('Laureles', 'apartamento', date(2026, 10, 1), 6_000_000),
    ])
    respuesta = consultas.comparar(
        cursor, {
            'ciudad': 'Medellín',
            'barrios': 'Laureles,El Poblado',
            'operacion': 'venta',
        })
    laureles = respuesta['barrios'][0]
    poblado = respuesta['barrios'][1]
    assert laureles['barrio'] == 'Laureles'
    assert laureles['evolucion'][0]['precio_m2_mediana'] == 6_000_000
    assert 'barrio' not in laureles['evolucion'][0]
    # Un barrio sin datos aparece vacío, no desaparece.
    assert poblado == {
        'barrio': 'El Poblado',
        'actual': [],
        'evolucion': []
    }


def test_anuncios_pagina_de_100_y_total():
    cursor = CursorFalso(['id', 'precio', 'total'], [(1, 300_000_000, 250)])
    respuesta = consultas.anuncios(cursor, {
        'ciudad': 'Envigado',
        'operacion': 'venta',
        'page': '3',
    })
    _, parametros = cursor.ejecutadas[0]
    assert parametros['limite'] == 100
    assert parametros['desde'] == 200
    assert respuesta['total'] == 250
    assert respuesta['paginas'] == 3
    assert respuesta['anuncios'] == [{
        'id': 1,
        'precio': 300_000_000
    }]


def test_anuncios_rango_de_precio_al_reves():
    with pytest.raises(consultas.ParametroInvalido):
        consultas.anuncios(
            CursorFalso(), {
                'ciudad': 'Medellín',
                'operacion': 'venta',
                'precio_min': '500',
                'precio_max': '100',
            })


# --- Handler -----------------------------------------------------------------


@pytest.fixture(name='api')
def fixture_api(monkeypatch):
    # psycopg2 llega por la capa Postgresql (instalada en el devcontainer).
    pytest.importorskip('psycopg2')
    monkeypatch.setenv('READONLY_CREDENTIALS_SECRET_NAME', 'secreto')
    monkeypatch.setenv('STATEMENT_TIMEOUT_MS', '5000')
    return importar_handler('src.query_api.handler')


def _evento(resource, query=None, path=None):
    return {
        'resource': resource,
        'queryStringParameters': query,
        'pathParameters': path,
    }


def test_evolucion_responde_json_con_cors(api, monkeypatch):
    cursor = CursorFalso(['barrio', 'tipo', 'mes', 'precio_m2_mediana'], [
        ('Laureles', 'apartamento', date(2026, 10, 1), Decimal('6100000.5')),
    ])
    conexion = ConexionFalsa(cursor)
    monkeypatch.setattr(api, 'get_connection', lambda _: conexion)

    respuesta = api.handler(
        _evento('/zonas/{barrio}/evolucion', {
            'ciudad': 'Medellín',
            'operacion': 'venta'
        }, {
            'barrio': 'laureles'
        }), None)

    assert respuesta['statusCode'] == 200
    assert respuesta['headers']['Access-Control-Allow-Origin'] == '*'
    cuerpo = json.loads(respuesta['body'])
    assert cuerpo['barrio'] == 'Laureles'
    assert cuerpo['serie'] == [{
        'tipo': 'apartamento',
        'mes': '2026-10-01',
        'precio_m2_mediana': 6100000.5,
    }]
    # Primero el timeout y luego la consulta; al final se cierra la lectura.
    assert 'statement_timeout' in cursor.ejecutadas[0][0]
    assert conexion.rollbacks == 1


def test_parametro_invalido_es_400(api, monkeypatch):
    monkeypatch.setattr(api, 'get_connection',
                        lambda _: ConexionFalsa(CursorFalso()))
    respuesta = api.handler(
        _evento('/zonas/precio-m2', {
            'ciudad': 'Rionegro',
            'operacion': 'venta'
        }), None)
    assert respuesta['statusCode'] == 400
    assert 'ciudad' in json.loads(respuesta['body'])['error']


def test_error_de_base_es_500_sin_detalle(api, monkeypatch):
    import psycopg2  # pylint: disable=import-outside-toplevel

    class CursorQueFalla(CursorFalso):

        def execute(self, sql, parametros=None):
            if 'statement_timeout' not in sql:
                raise psycopg2.Error('password authentication failed')

    conexion = ConexionFalsa(CursorQueFalla())
    monkeypatch.setattr(api, 'get_connection', lambda _: conexion)
    respuesta = api.handler(
        _evento('/zonas/precio-m2', {
            'ciudad': 'Medellín',
            'operacion': 'venta'
        }), None)
    assert respuesta['statusCode'] == 500
    assert 'password' not in respuesta['body']
    assert conexion.rollbacks == 1


def test_ruta_desconocida_es_404(api):
    assert api.handler(_evento('/otra'), None)['statusCode'] == 404


def test_pagina_mas_alla_del_final_conserva_el_total():

    class CursorSinFilasEnLaPagina(CursorFalso):

        def execute(self, sql, parametros=None):
            super().execute(sql, parametros)
            # La página no trae filas; el conteo aparte sí.
            self._filas = [(4, )] if 'count(*) AS total' in sql else []
            self.description = [('total', )]

    cursor = CursorSinFilasEnLaPagina()
    respuesta = consultas.anuncios(cursor, {
        'ciudad': 'Medellín',
        'operacion': 'venta',
        'page': '2',
    })
    assert respuesta['total'] == 4
    assert respuesta['paginas'] == 1
    assert respuesta['anuncios'] == []
