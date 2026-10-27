import pytest

from src.common.limpieza import (
    clave,
    limpiar,
    normalizar_direccion,
)

VALIDO = {
    'listing_id': 123,
    'operaciones': 'Venta',
    'precio_venta': 500_000_000,
    'precio_arriendo': None,
    'tipo': 'Apartamento',
    'area_m2': '80.0',
    'habitaciones': '3',
    'estrato': '4',
    'ciudad': 'Medellín',
    'barrio': 'LOS BALSOS No.2',
    'sector': 'El Poblado',
    'latitud': '6.2081',
    'longitud': '-75.5539',
    'direccion': 'Cra 43A # 1 Sur-50',
}


def _con(**cambios):
    return {
        **VALIDO,
        **cambios
    }


def test_anuncio_valido():
    registro, motivos = limpiar(VALIDO, 'venta')
    assert motivos == []
    assert registro['listing_id'] == '123'
    assert registro['precio'] == 500_000_000
    assert registro['area_m2'] == 80.0
    assert registro['precio_m2'] == 6_250_000
    assert registro['habitaciones'] == 3
    assert registro['estrato'] == 4
    assert registro['tipo_inmueble'] == 'apartamento'
    assert registro['ciudad'] == 'Medellín'
    assert registro['latitud'] == 6.2081


@pytest.mark.parametrize('ciudad,esperada', [
    ('Medellín', 'Medellín'),
    ('MEDELLIN', 'Medellín'),
    ('itagui', 'Itagüí'),
    ('Itagüí', 'Itagüí'),
])
def test_ciudad_contra_catalogo(ciudad, esperada):
    registro, _ = limpiar(_con(ciudad=ciudad), 'venta')
    assert registro['ciudad'] == esperada


def test_ciudad_fuera_del_valle_de_aburra_se_rechaza():
    # La búsqueda de casas en Envigado de FincaRaíz trae casas de Rionegro.
    _, motivos = limpiar(_con(ciudad='Rionegro'), 'venta')
    assert motivos == ['ciudad_fuera_de_alcance']


@pytest.mark.parametrize(
    'barrio,esperado',
    [
        ('LOS BALSOS No.2', 'Los Balsos 2'),
        ('Los Balsos no 2', 'Los Balsos 2'),
        ('EL DIAMANTE NO2', 'El Diamante 2'),
        ('El Poblado', 'El Poblado'),
        ('NA', None),
        ('A.S.D', None),
        ('', None),
        ('ENVIGADO', None),  # la ciudad puesta como barrio
    ])
def test_barrio_normalizado(barrio, esperado):
    ciudad = 'Envigado' if barrio == 'ENVIGADO' else 'Medellín'
    registro, _ = limpiar(_con(barrio=barrio, ciudad=ciudad), 'venta')
    assert registro['barrio'] == esperado


def test_anuncio_de_venta_y_arriendo_usa_el_precio_de_la_busqueda():
    anuncio = _con(operaciones='Venta y Arriendo',
                   precio_venta=900_000_000,
                   precio_arriendo=4_000_000)
    venta, _ = limpiar(anuncio, 'venta')
    arriendo, _ = limpiar(anuncio, 'arriendo')
    assert venta['precio'] == 900_000_000
    assert arriendo['precio'] == 4_000_000


def test_titulo_del_portal_se_conserva():
    registro, _ = limpiar(_con(titulo='Apto con vista'), 'venta')
    assert registro['titulo'] == 'Apto con vista'


@pytest.mark.parametrize('cambios,operacion,esperado', [
    ({}, 'venta', 'Apartamento en venta en Los Balsos 2'),
    ({
        'titulo': '  '
    }, 'venta', 'Apartamento en venta en Los Balsos 2'),
    ({
        'operaciones': 'Venta y Arriendo',
        'precio_arriendo': 4_000_000
    }, 'arriendo', 'Apartamento en arriendo en Los Balsos 2'),
    ({
        'barrio': 'NA'
    }, 'venta', 'Apartamento en venta en Medellín'),
])
def test_sin_titulo_se_genera(cambios, operacion, esperado):
    # Ciencuadras no trae título.
    registro, _ = limpiar(_con(**cambios), operacion)
    assert registro['titulo'] == esperado


def test_operacion_distinta_a_la_busqueda_se_rechaza():
    _, motivos = limpiar(_con(operaciones='Arriendo'), 'venta')
    assert 'operacion_no_coincide' in motivos


@pytest.mark.parametrize('cambios,motivo', [
    ({
        'precio_venta': 0
    }, 'precio_invalido'),
    ({
        'precio_venta': None
    }, 'precio_invalido'),
    ({
        'area_m2': -80
    }, 'area_invalida'),
    ({
        'area_m2': 30_000
    }, 'area_invalida'),
    ({
        'precio_venta': 5_000_000
    }, 'precio_m2_fuera_de_rango'),
    ({
        'tipo': 'Oficina'
    }, 'tipo_fuera_de_catalogo'),
    ({
        'listing_id': None
    }, 'sin_id'),
])
def test_rechazos(cambios, motivo):
    _, motivos = limpiar(_con(**cambios), 'venta')
    assert motivo in motivos


def test_rango_de_precio_m2_de_arriendo_es_mensual():
    anuncio = _con(operaciones='Arriendo',
                   precio_arriendo=3_000_000,
                   precio_venta=None)
    _, motivos = limpiar(anuncio, 'arriendo')
    assert motivos == []  # 37.500 COP/m² al mes


def test_datos_sospechosos_se_vacian_sin_rechazar():
    registro, motivos = limpiar(
        _con(estrato=9, habitaciones=-1, latitud='0', longitud='0'), 'venta')
    assert motivos == []
    assert registro['estrato'] is None
    assert registro['habitaciones'] is None
    assert registro['latitud'] is None and registro['longitud'] is None
    assert registro['coordenadas_aproximadas'] is None


@pytest.mark.parametrize('direccion,esperada', [
    ('Cra 43A # 1 Sur-50', 'carrera 43a # 1 sur-50'),
    ('KR 25 2 80', 'carrera 25 2 80'),
    ('Carrera 25 No. 2-80', 'carrera 25 # 2-80'),
    ('CL 16 #41-51', 'calle 16 #41-51'),
    ('Tv 42C # 63C-65', 'transversal 42c # 63c-65'),
    ('Cll. 7 Sur  Nro 23-91', 'calle 7 sur # 23-91'),
    ('Avenida El Poblado', 'avenida el poblado'),
])
def test_normalizar_direccion(direccion, esperada):
    assert normalizar_direccion(direccion) == esperada


def test_direcciones_equivalentes_quedan_iguales():
    assert normalizar_direccion('Cra. 25 No 2-80') == normalizar_direccion(
        'carrera 25 # 2-80')


def test_clave_quita_tildes_y_signos():
    assert clave('Itagüí') == 'itagui'
    assert clave('A.S.D') == 'a s d'
