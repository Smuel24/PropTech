"""Adaptador de Metrocuadrado (metrocuadrado.com).

El sitio es Next.js con App Router: los datos vienen partidos en varios
`self.__next_f.push([1, "..."])`. Unidos, contienen `"initialResults":{...}`
con ~50-65 anuncios. Cambiar `from` en la URL no pagina (lo hace el navegador
con una API que requiere su `apiKey`, que decidimos NO usar), así que se toma
solo ese primer bloque por búsqueda.

Ojo: los resultados no traen dirección ni coordenadas; para deduplicar solo
hay barrio, área, precio y habitaciones.

robots.txt (revisado 2026-10-12): permite `/<tipo>/<operacion>/<ciudad>/`.
"""

import json
import re

from src.common import pii

SITIO = 'https://www.metrocuadrado.com'
PAGINADO = False

CIUDADES = ['medellin', 'envigado', 'itagui', 'sabaneta', 'bello']
OPERACIONES = ['venta', 'arriendo']
TIPOS = ['apartamentos', 'casas']

CAMPOS_PII = ('contactPhone', 'whatsapp', 'whatsappMessage',
              'mcontactoinmobiliaria_fijo1', 'mcontactosucursal_celular1',
              'data.mnombrevisitor')
CAMPOS_TEXTO_LIBRE = ('title', 'comment')

_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_MARCA = '"initialResults":'


class PaginaInesperadaError(Exception):
    """La página no trae `initialResults`: bloqueo o el sitio cambió."""


def listar_busquedas(descargar):  # pylint: disable=unused-argument
    return [{
        'operacion': operacion,
        'tipo': tipo,
        'ciudad': ciudad,
    } for operacion in OPERACIONES for tipo in TIPOS for ciudad in CIUDADES]


def nombre_busqueda(busqueda):
    return f"{busqueda['operacion']}-{busqueda['tipo']}-{busqueda['ciudad']}"


def url_pagina(busqueda, pagina):  # pylint: disable=unused-argument
    return (f"{SITIO}/{busqueda['tipo']}/{busqueda['operacion']}/"
            f"{busqueda['ciudad']}/")


def extraer_anuncios(html):
    # Cada push trae un string JSON; se decodifican y se unen en orden.
    payload = ''.join(json.loads(parte) for parte in _PUSH_RE.findall(html))
    inicio = payload.find(_MARCA)
    if inicio < 0:
        raise PaginaInesperadaError('La página no trae initialResults')
    resultados, _ = json.JSONDecoder().raw_decode(payload, inicio + len(_MARCA))
    return resultados.get('results', [])


def quitar_pii(anuncio):
    return pii.quitar_pii(anuncio, CAMPOS_PII, CAMPOS_TEXTO_LIBRE)


def mapear_a_esquema_comun(anuncio):
    localizacion = anuncio.get('localizacion') or {}
    return {
        'listing_id':
            anuncio.get('midinmueble'),
        'url_anuncio':
            SITIO + anuncio['link'] if anuncio.get('link') else None,
        'imagen_url':
            anuncio.get('imageLink'),
        'titulo':
            anuncio.get('title'),
        'operaciones':
            anuncio.get('mtiponegocio'),
        'precio_venta':
            anuncio.get('mvalorventa'),
        'precio_arriendo':
            anuncio.get('mvalorarriendo'),
        'administracion': (anuncio.get('data') or
                           {}).get('mvaloradministracion'),
        'tipo': (anuncio.get('mtipoinmueble') or {}).get('nombre'),
        'area_m2':
            anuncio.get('marea') or anuncio.get('areaprivada'),
        'habitaciones':
            anuncio.get('mnrocuartos'),
        'banos':
            anuncio.get('mnrobanos'),
        'garajes':
            anuncio.get('mnrogarajes'),
        'estrato':
            anuncio.get('estrato'),
        'ciudad': (anuncio.get('mciudad') or {}).get('nombre'),
        'barrio':
            anuncio.get('mbarrio'),
        'sector': (anuncio.get('mzona') or {}).get('nombre'),
        'latitud':
            localizacion.get('lat'),
        'longitud':
            localizacion.get('lon'),
        'coordenadas_aproximadas':
            anuncio.get('ubicacionaproximada') == 'S',
        # Los resultados no traen dirección.
        'direccion':
            None,
        'es_nuevo':
            anuncio.get('mestadoinmueble') == 'Nuevo',
        'publicado_en':
            None,
    }
