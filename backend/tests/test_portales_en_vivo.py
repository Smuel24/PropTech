"""Pruebas contra los portales reales: avisan si un sitio cambió su
estructura o bloqueó al bot. No corren con `npm test` (marca `vivo`); se
corren a propósito con `npm run test:vivo`, con pausas entre peticiones."""

import time

import pytest

from src.common.http import descargar
from src.common.portales import (
    ciencuadras,
    fincaraiz,
    metrocuadrado,
)
from tests.conftest import tiene_campo

pytestmark = pytest.mark.vivo

PAUSA_SEGUNDOS = 3

# Campos que ValidateAndClean necesita de cada portal.
CAMPOS_NECESARIOS = {
    'fincaraiz': ('id', 'price.amount', 'm2', 'bedrooms', 'property_type.name',
                  'operation_type.name', 'locations.city', 'latitude',
                  'longitude', 'link', 'img'),
    'ciencuadras':
        ('id', 'salePrice', 'area', 'rooms', 'realEstateType', 'offerType',
         'city', 'neighborhood', 'coordinates.latitude', 'url'),
    'metrocuadrado': ('midinmueble', 'mvalorventa', 'marea', 'mnrocuartos',
                      'mtipoinmueble.nombre', 'mtiponegocio', 'mciudad.nombre',
                      'mbarrio', 'localizacion.lat', 'link', 'imageLink'),
}


@pytest.fixture(autouse=True)
def pausa():
    yield
    time.sleep(PAUSA_SEGUNDOS)


def _verificar(nombre, modulo, html):
    anuncios = [modulo.quitar_pii(a) for a in modulo.extraer_anuncios(html)]
    assert anuncios, f'{nombre}: la página no trajo anuncios'
    for anuncio in anuncios:
        for campo in modulo.CAMPOS_PII:
            assert not tiene_campo(anuncio, campo), f'{nombre}: PII {campo}'
    faltantes = {
        campo
        for campo in CAMPOS_NECESARIOS[nombre]
        if not any(tiene_campo(a, campo) for a in anuncios)
    }
    assert not faltantes, f'{nombre}: ya no trae {faltantes}'


def test_fincaraiz():
    busqueda = {
        'operacion': 'venta',
        'tipo': 'apartamentos',
        'ciudad': 'medellin'
    }
    html = descargar(fincaraiz.url_pagina(busqueda, 1))
    assert fincaraiz.total_paginas(html) > 1
    _verificar('fincaraiz', fincaraiz, html)


def test_ciencuadras_sitemap():
    # Solo un sitemap (venta-medellin) para no hacer 10 peticiones.
    def descargar_uno(url):
        if url.endswith('/sitemap-venta-medellin.xml'):
            return descargar(url)
        return ''

    busquedas = ciencuadras.listar_busquedas(descargar_uno)
    assert len(busquedas) > 50


def test_ciencuadras():
    busqueda = {
        'operacion': 'venta',
        'ciudad': 'medellin',
        'ruta': '/venta/medellin/apartamento'
    }
    _verificar('ciencuadras', ciencuadras,
               descargar(ciencuadras.url_pagina(busqueda, 1)))


def test_metrocuadrado():
    busqueda = {
        'operacion': 'venta',
        'tipo': 'apartamentos',
        'ciudad': 'medellin'
    }
    _verificar('metrocuadrado', metrocuadrado,
               descargar(metrocuadrado.url_pagina(busqueda, 1)))
