"""Adaptador de Ciencuadras (ciencuadras.com).

El sitio es Angular: el servidor incrusta los primeros 20 resultados en
`<script id="result-state">` (TransferState, con comillas escapadas como
`&q;`). Las páginas siguientes las pide el navegador a una API que exige
token de sesión, así que NO se paginan: en su lugar se recorren las URLs de
búsqueda por barrio que el propio sitio publica en su sitemap
(`sitemap-<operacion>-<ciudad>.xml`), 20 anuncios cada una. Esas búsquedas
usan un radio de 2 km, así que barrios vecinos repiten anuncios; se
deduplican después por `id`.

robots.txt (revisado 2026-10-12): permite las rutas de búsqueda; prohíbe
parámetros como `?q=`, que no se usan.
"""

import json
import re

from src.common import pii

SITIO = 'https://www.ciencuadras.com'
PAGINADO = False

CIUDADES = ['medellin', 'envigado', 'itagui', 'sabaneta', 'bello']
OPERACIONES = ['venta', 'arriendo']
# Del sitemap solo interesan las búsquedas que terminan en estos tipos
# (se descartan casa-lote, casa-campestre, oficina, etc.).
TIPOS = ('apartamento', 'casa')

CAMPOS_PII = ('userId', 'userName', 'contactPhone', 'contactWhatsapp',
              'realStateEmail')
CAMPOS_TEXTO_LIBRE = ()

_LOC_RE = re.compile(r'<loc>\s*([^<\s]+)\s*</loc>')
_ESTADO_RE = re.compile(r'<script id="result-state"[^>]*>(.*?)</script>',
                        re.DOTALL)
# Escapes de Angular TransferState. `&a;` (el "&") va de último para no
# des-escapar dos veces.
_ESCAPES = (('&q;', '"'), ('&s;', "'"), ('&l;', '<'), ('&g;', '>'), ('&a;',
                                                                     '&'))


class PaginaInesperadaError(Exception):
    """La página no trae `result-state`: bloqueo o el sitio cambió."""


def listar_busquedas(descargar):
    busquedas = []
    for operacion in OPERACIONES:
        for ciudad in CIUDADES:
            sitemap = descargar(f'{SITIO}/sitemap-{operacion}-{ciudad}.xml')
            for url in _LOC_RE.findall(sitemap):
                ruta = url.removeprefix(SITIO)
                if ruta.rsplit('/', 1)[-1] in TIPOS:
                    busquedas.append({
                        'operacion': operacion,
                        'ciudad': ciudad,
                        'ruta': ruta,
                    })
    return busquedas


def nombre_busqueda(busqueda):
    return busqueda['ruta'].strip('/').replace('/', '-')


def url_pagina(busqueda, pagina):  # pylint: disable=unused-argument
    return SITIO + busqueda['ruta']


def extraer_anuncios(html):
    coincidencia = _ESTADO_RE.search(html)
    if not coincidencia:
        raise PaginaInesperadaError('La página no trae result-state')
    texto = coincidencia.group(1)
    for escapado, original in _ESCAPES:
        texto = texto.replace(escapado, original)
    estado = json.loads(texto)
    for llave, valor in estado.items():
        if llave.startswith('results-'):
            return (valor.get('data') or {}).get('results', [])
    return []


def quitar_pii(anuncio):
    return pii.quitar_pii(anuncio, CAMPOS_PII, CAMPOS_TEXTO_LIBRE)


def mapear_a_esquema_comun(anuncio):
    operaciones = anuncio.get('offerType') or ''
    coordenadas = anuncio.get('coordinates') or {}
    return {
        'listing_id': anuncio.get('id'),
        'url_anuncio': SITIO + anuncio['url'] if anuncio.get('url') else None,
        # Sus fotos tienen protección anti-hotlink (responden 403 fuera de
        # ciencuadras.com), así que no se muestran.
        'imagen_url': None,
        'titulo': None,
        'operaciones': operaciones,
        'precio_venta': anuncio.get('salePrice'),
        # En anuncios solo de venta `rentPrice` repite la administración.
        'precio_arriendo': (anuncio.get('rentPrice')
                            if 'arriendo' in operaciones.lower() else None),
        'administracion': anuncio.get('adminValue'),
        'tipo': anuncio.get('realEstateType'),
        'area_m2': anuncio.get('area') or anuncio.get('privateArea'),
        'habitaciones': anuncio.get('rooms'),
        'banos': anuncio.get('baths'),
        'garajes': anuncio.get('garages'),
        'estrato': anuncio.get('stratum'),
        'ciudad': anuncio.get('city'),
        'barrio': anuncio.get('neighborhood'),
        'sector': anuncio.get('locality'),
        'latitud': coordenadas.get('latitude'),
        'longitud': coordenadas.get('longitude'),
        'coordenadas_aproximadas': False,
        'direccion': anuncio.get('address'),
        'es_nuevo': None,
        'publicado_en': anuncio.get('createdAt'),
    }
