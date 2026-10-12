import pytest

from src.common.limpieza import limpiar
from src.common.portales import fincaraiz, obtener_portal

BUSQUEDA = {
    'operacion': 'venta',
    'tipo': 'apartamentos',
    'ciudad': 'medellin',
}


def test_url_de_la_primera_pagina_no_lleva_sufijo():
    assert fincaraiz.url_pagina(BUSQUEDA, 1) == (
        'https://www.fincaraiz.com.co/venta/apartamentos/medellin/antioquia')


def test_url_de_las_demas_paginas_lleva_paginaN():
    assert fincaraiz.url_pagina(BUSQUEDA, 7).endswith('/antioquia/pagina7')


def test_hay_una_busqueda_por_operacion_tipo_y_ciudad():
    assert len(fincaraiz.listar_busquedas(None)) == 2 * 2 * 5


def test_nombre_de_la_busqueda():
    assert fincaraiz.nombre_busqueda(BUSQUEDA) == 'venta-apartamentos-medellin'


def test_extrae_los_21_anuncios(html_fincaraiz):
    assert len(fincaraiz.extraer_anuncios(html_fincaraiz)) == 21


def test_lee_el_total_de_paginas(html_fincaraiz):
    assert fincaraiz.total_paginas(html_fincaraiz) == 507


def test_el_anuncio_trae_los_datos_para_deduplicar(html_fincaraiz):
    anuncio = fincaraiz.extraer_anuncios(html_fincaraiz)[0]
    assert anuncio['id'] == 5399371
    assert anuncio['price']['amount'] == 1125585055
    assert anuncio['m2'] == 87
    assert anuncio['latitude'] and anuncio['longitude']
    assert anuncio['address']


def test_quita_los_datos_del_anunciante(html_fincaraiz):
    for anuncio in fincaraiz.extraer_anuncios(html_fincaraiz):
        limpio = fincaraiz.quitar_pii(anuncio)
        for campo in fincaraiz.CAMPOS_PII:
            assert campo not in limpio


def test_oculta_celulares_y_correos_en_la_descripcion():
    limpio = fincaraiz.quitar_pii({
        'id': 1,
        'description': 'Llame al 300 123 4567 o a ventas@inmo.co. '
                       'Precio 1.125.585.055',
    })
    assert '300 123 4567' not in limpio['description']
    assert 'ventas@inmo.co' not in limpio['description']
    assert '1.125.585.055' in limpio['description']  # el precio no se toca


def test_pagina_sin_next_data_es_un_error():
    with pytest.raises(fincaraiz.PaginaInesperadaError):
        fincaraiz.extraer_anuncios('<html>Acceso denegado</html>')


def test_pagina_mas_alla_del_final_no_tiene_anuncios():
    html = ('<script id="__NEXT_DATA__">'
            '{"props": {"pageProps": {"fetchResult": {}}}}</script>')
    assert fincaraiz.extraer_anuncios(html) == []


def test_portal_desconocido():
    with pytest.raises(ValueError):
        obtener_portal('olx')


def test_mapea_al_esquema_comun(html_fincaraiz):
    mapeado = fincaraiz.mapear_a_esquema_comun(
        fincaraiz.extraer_anuncios(html_fincaraiz)[0])
    assert mapeado['listing_id'] == 5399371
    assert mapeado['precio_venta'] == 1125585055
    assert mapeado['precio_arriendo'] is None
    assert mapeado['area_m2'] == 87
    assert mapeado['tipo'] == 'Apartamento'
    assert mapeado['ciudad'] == 'Medellín'
    assert mapeado['latitud'] == '6.2184562'
    assert mapeado['url_anuncio'].startswith('https://www.fincaraiz.com.co/')
    assert mapeado['imagen_url'].startswith('https://')


def test_todos_los_anuncios_del_fixture_pasan_la_limpieza(html_fincaraiz):
    for anuncio in fincaraiz.extraer_anuncios(html_fincaraiz):
        _, motivos = limpiar(fincaraiz.mapear_a_esquema_comun(anuncio), 'venta')
        assert motivos == []
