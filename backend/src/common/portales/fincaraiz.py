"""Adaptador de FincaRaíz (fincaraiz.com.co).

El sitio es Next.js: cada página de resultados trae los 21 anuncios completos
(precio, área, dirección, coordenadas, estrato...) en el bloque JSON
`__NEXT_DATA__`, así que no hace falta navegador ni visitar cada anuncio.
Pagina con `.../paginaN`.

robots.txt (revisado 2026-10-12): solo prohíbe búsquedas multi-ubicación
(`/venta/*-y-*`, `/arriendo/*-y-*`), por eso hay una búsqueda por ciudad.
"""

import json
import re

from src.common import pii

SITIO = 'https://www.fincaraiz.com.co'
PAGINADO = True

CIUDADES = ['medellin', 'envigado', 'itagui', 'sabaneta', 'bello']
OPERACIONES = ['venta', 'arriendo']
TIPOS = ['apartamentos', 'casas']

# Datos del anunciante: nombre, teléfono, redes. No se guardan.
CAMPOS_PII = ('owner', 'seller', 'socialMediaLinks')
CAMPOS_TEXTO_LIBRE = ('title', 'description')

_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                           re.DOTALL)


class PaginaInesperadaError(Exception):
    """La página no trae `__NEXT_DATA__`: bloqueo o el sitio cambió."""


def listar_busquedas(descargar):  # pylint: disable=unused-argument
    return [{
        'operacion': operacion,
        'tipo': tipo,
        'ciudad': ciudad,
    } for operacion in OPERACIONES for tipo in TIPOS for ciudad in CIUDADES]


def nombre_busqueda(busqueda):
    return f"{busqueda['operacion']}-{busqueda['tipo']}-{busqueda['ciudad']}"


def url_pagina(busqueda, pagina):
    base = (f"{SITIO}/{busqueda['operacion']}/{busqueda['tipo']}/"
            f"{busqueda['ciudad']}/antioquia")
    return base if pagina == 1 else f'{base}/pagina{pagina}'


def total_paginas(html):
    return _resultados(html).get('paginatorInfo', {}).get('lastPage', 0)


def extraer_anuncios(html):
    return _resultados(html).get('data', [])


def quitar_pii(anuncio):
    return pii.quitar_pii(anuncio, CAMPOS_PII, CAMPOS_TEXTO_LIBRE)


def _resultados(html):
    coincidencia = _NEXT_DATA_RE.search(html)
    if not coincidencia:
        raise PaginaInesperadaError('La página no trae __NEXT_DATA__')
    datos = json.loads(coincidencia.group(1))
    # Más allá de la última página el sitio responde sin resultados: no es
    # un error, simplemente no hay anuncios.
    return (datos.get('props', {}).get('pageProps', {}).get(
        'fetchResult', {}).get('searchFast') or {})
