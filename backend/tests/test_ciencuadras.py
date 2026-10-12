import pytest

from src.common.portales import ciencuadras
from tests.conftest import FIXTURES

CARPETA = FIXTURES / 'ciencuadras'


@pytest.fixture
def html_ciencuadras():
    return (CARPETA /
            'venta-apartamento-medellin.html').read_text(encoding='utf-8')


def _descargar_sitemap(url):
    # Mismo sitemap de prueba para todas las ciudades y operaciones.
    assert url.startswith('https://www.ciencuadras.com/sitemap-')
    return (CARPETA / 'sitemap-venta-medellin.xml').read_text(encoding='utf-8')


def test_no_es_paginado():
    assert ciencuadras.PAGINADO is False


def test_lista_solo_busquedas_de_apartamento_y_casa():
    busquedas = ciencuadras.listar_busquedas(_descargar_sitemap)
    rutas = {b['ruta']
             for b in busquedas}
    assert rutas == {
        '/venta/medellin/el-poblado/buenos-aires/apartamento',
        '/venta/medellin/laureles-estadio/apartamento',
        '/venta/medellin/belen/casa',
    }
    # 3 rutas válidas x 2 operaciones x 5 ciudades (el sitemap falso se repite)
    assert len(busquedas) == 3 * 2 * 5


def test_url_y_nombre_de_la_busqueda():
    busqueda = {
        'operacion': 'venta',
        'ciudad': 'medellin',
        'ruta': '/venta/medellin/el-poblado/buenos-aires/apartamento',
    }
    assert ciencuadras.url_pagina(
        busqueda, 1) == ('https://www.ciencuadras.com'
                         '/venta/medellin/el-poblado/buenos-aires/apartamento')
    assert ciencuadras.nombre_busqueda(busqueda) == (
        'venta-medellin-el-poblado-buenos-aires-apartamento')


def test_extrae_los_anuncios_del_result_state(html_ciencuadras):
    anuncios = ciencuadras.extraer_anuncios(html_ciencuadras)
    assert [a['id'] for a in anuncios] == ['3903971', '3905201', '3907986']
    primero = anuncios[0]
    assert primero['salePrice'] == 695000000
    assert primero['address'] == 'carrera 76A #53-35'
    assert primero['coordinates']['latitude'] == 6.264637


def test_quita_los_datos_del_anunciante(html_ciencuadras):
    for anuncio in ciencuadras.extraer_anuncios(html_ciencuadras):
        limpio = ciencuadras.quitar_pii(anuncio)
        for campo in ciencuadras.CAMPOS_PII:
            assert campo not in limpio
        assert limpio['address']  # la dirección del inmueble sí se queda


def test_pagina_sin_result_state_es_un_error():
    with pytest.raises(ciencuadras.PaginaInesperadaError):
        ciencuadras.extraer_anuncios('<html>Acceso denegado</html>')
