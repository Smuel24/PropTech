import pytest

from src.common.portales import metrocuadrado
from tests.conftest import FIXTURES

BUSQUEDA = {
    'operacion': 'venta',
    'tipo': 'apartamentos',
    'ciudad': 'medellin',
}


@pytest.fixture
def html_metrocuadrado():
    return (FIXTURES / 'metrocuadrado' /
            'apartamentos-venta-medellin.html').read_text(encoding='utf-8')


def test_no_es_paginado():
    assert metrocuadrado.PAGINADO is False


def test_hay_una_busqueda_por_operacion_tipo_y_ciudad():
    assert len(metrocuadrado.listar_busquedas(None)) == 2 * 2 * 5


def test_url_tiene_el_orden_tipo_operacion_ciudad():
    assert metrocuadrado.url_pagina(
        BUSQUEDA,
        1) == ('https://www.metrocuadrado.com/apartamentos/venta/medellin/')


def test_une_los_pedazos_de_next_f_y_extrae_los_anuncios(html_metrocuadrado):
    anuncios = metrocuadrado.extraer_anuncios(html_metrocuadrado)
    assert [a['midinmueble'] for a in anuncios
            ] == ['22274-C0019-04', '22274-C0019-07', '22274-C0019-01']
    assert anuncios[0]['mvalorventa'] == 2111214000
    assert anuncios[0]['marea'] == 140.28
    assert anuncios[0]['mbarrio'] == 'EL POBLADO'


def test_quita_los_datos_del_anunciante(html_metrocuadrado):
    anuncios = metrocuadrado.extraer_anuncios(html_metrocuadrado)
    limpios = [metrocuadrado.quitar_pii(a) for a in anuncios]
    for limpio in limpios:
        for campo in metrocuadrado.CAMPOS_PII:
            assert campo not in limpio
    # El fixture tiene un celular y un correo escritos en el comentario.
    assert '310 555 1234' not in limpios[0]['comment']
    assert 'ventas@ejemplo.com' not in limpios[0]['comment']


def test_quita_el_nombre_del_anunciante_anidado_en_data(html_metrocuadrado):
    anuncio = metrocuadrado.extraer_anuncios(html_metrocuadrado)[0]
    limpio = metrocuadrado.quitar_pii(anuncio)
    assert 'mnombrevisitor' not in limpio['data']
    assert limpio['data']['murldetalle'] == '/proyecto/klint/22274-C0019-04'
    # El anuncio original no se modifica.
    assert anuncio['data']['mnombrevisitor'] == 'Vendedor Falso'


def test_pagina_sin_initial_results_es_un_error():
    with pytest.raises(metrocuadrado.PaginaInesperadaError):
        metrocuadrado.extraer_anuncios('<html>Incapsula incident</html>')


def test_mapea_al_esquema_comun(html_metrocuadrado):
    mapeado = metrocuadrado.mapear_a_esquema_comun(
        metrocuadrado.extraer_anuncios(html_metrocuadrado)[0])
    assert mapeado['listing_id'] == '22274-C0019-04'
    assert mapeado['precio_venta'] == 2111214000
    assert mapeado['area_m2'] == 140.28
    assert mapeado['barrio'] == 'EL POBLADO'
    assert mapeado['latitud'] == 6.2081
    assert mapeado['direccion'] is None  # Metrocuadrado no trae dirección
    assert mapeado['es_nuevo'] is True


def test_marca_las_coordenadas_aproximadas():
    mapeado = metrocuadrado.mapear_a_esquema_comun({
        'ubicacionaproximada': 'S',
        'localizacion': {
            'lat': 6.2,
            'lon': -75.5
        },
    })
    assert mapeado['coordenadas_aproximadas'] is True
