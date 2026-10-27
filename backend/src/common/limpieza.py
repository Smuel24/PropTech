"""Limpieza y validación del esquema común, igual para todos los portales.

Cada adaptador traduce su anuncio con `mapear_a_esquema_comun()` (solo
renombra y convierte tipos); aquí se normaliza contra catálogos y se decide si
el anuncio sirve. `limpiar()` devuelve `(registro, motivos)`: si `motivos`
no está vacío el anuncio se rechaza.

Rangos calibrados con páginas reales del 2026-10-12 (venta: 1,3 M a 16 M
COP/m²; arriendo: 19 mil a 96 mil COP/m² al mes), con margen.
"""

import re
import unicodedata

CIUDADES = {
    'medellin': 'Medellín',
    'envigado': 'Envigado',
    'itagui': 'Itagüí',
    'sabaneta': 'Sabaneta',
    'bello': 'Bello',
}

TIPOS = {
    'apartamento': 'apartamento',
    'apartaestudio': 'apartaestudio',
    'casa': 'casa',
    'casa campestre': 'casa campestre',
}

OPERACIONES = ('venta', 'arriendo')

# Precio por m² aceptado (COP; en arriendo es mensual).
RANGO_PRECIO_M2 = {
    'venta': (800_000, 40_000_000),
    'arriendo': (8_000, 300_000),
}
RANGO_AREA_M2 = (10, 10_000)

# Caja que contiene el Valle de Aburrá; coordenadas fuera de ella se botan.
LATITUD = (5.9, 6.5)
LONGITUD = (-75.8, -75.3)

# Valores que los portales ponen como barrio pero no lo son.
BARRIOS_VACIOS = {'', 'na', 'n a', 'asd', 'a s d', 'otros', 'sin barrio'}

# Abreviaturas de direcciones colombianas -> forma única.
_VIAS = {
    'calle': ('calle', 'cl', 'cll', 'cal', 'clle'),
    'carrera': ('carrera', 'cra', 'cr', 'kr', 'kra', 'crr', 'carr'),
    'transversal': ('transversal', 'tv', 'tr', 'trans', 'transv'),
    'diagonal': ('diagonal', 'dg', 'diag'),
    'circular': ('circular', 'cq', 'cir', 'circ'),
    'avenida': ('avenida', 'av', 'avda', 'ave'),
}
_VIA_RE = {
    canonica: re.compile(r'\b(?:' + '|'.join(variantes) + r')\b\.?')
    for canonica, variantes in _VIAS.items()
}
# "no", "nro", "n°", "num" seguidos de un número -> "#".
_NUMERO_RE = re.compile(r'\b(?:no|nro|num|n)\s*[.°º]?\s*(?=\d)')


def sin_tildes(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', texto)
                   if unicodedata.category(c) != 'Mn')


def clave(texto):
    """Forma comparable de un texto: minúsculas, sin tildes ni signos."""
    texto = sin_tildes(str(texto)).lower()
    texto = _NUMERO_RE.sub(' ', texto)
    texto = re.sub(r'[^a-z0-9]+', ' ', texto)
    return ' '.join(texto.split())


def normalizar_direccion(direccion):
    if not direccion:
        return None
    texto = sin_tildes(direccion).lower()
    texto = _NUMERO_RE.sub(' # ', texto)
    for canonica, patron in _VIA_RE.items():
        texto = patron.sub(canonica, texto)
    texto = re.sub(r'[^a-z0-9#-]+', ' ', texto)
    return ' '.join(texto.split()) or None


def _barrio(texto, ciudad):
    if not texto:
        return None
    llave = clave(texto)
    if llave in BARRIOS_VACIOS or llave == clave(ciudad or ''):
        return None
    return llave.title()


def _titulo(tipo, operacion, barrio, ciudad):
    # Ciencuadras no trae título en sus datos: se arma como lo muestra su
    # web ("Apartamento en venta en Laureles") para que la tarjeta no quede
    # vacía.
    lugar = barrio or ciudad
    if not tipo or not lugar:
        return None
    return f'{tipo.capitalize()} en {operacion} en {lugar}'


def _entero(valor, minimo, maximo):
    try:
        numero = int(float(valor))
    except (TypeError, ValueError):
        return None
    return numero if minimo <= numero <= maximo else None


def _decimal(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _coordenadas(latitud, longitud):
    latitud, longitud = _decimal(latitud), _decimal(longitud)
    if latitud is None or longitud is None:
        return None, None
    if not (LATITUD[0] <= latitud <= LATITUD[1] and
            LONGITUD[0] <= longitud <= LONGITUD[1]):
        return None, None
    return latitud, longitud


def limpiar(mapeado, operacion):
    """`mapeado` sale de `mapear_a_esquema_comun()`; `operacion` es la de la
    búsqueda (venta/arriendo): decide qué precio usar cuando el anuncio
    ofrece las dos."""
    motivos = []

    if not mapeado.get('listing_id'):
        motivos.append('sin_id')

    if operacion not in OPERACIONES or operacion not in clave(
            mapeado.get('operaciones') or ''):
        motivos.append('operacion_no_coincide')

    tipo = TIPOS.get(clave(mapeado.get('tipo') or ''))
    if not tipo:
        motivos.append('tipo_fuera_de_catalogo')

    ciudad = CIUDADES.get(clave(mapeado.get('ciudad') or ''))
    if not ciudad:
        motivos.append('ciudad_fuera_de_alcance')

    precio = _entero(mapeado.get(f'precio_{operacion}'), 1, 10**12)
    if not precio:
        motivos.append('precio_invalido')

    area = _decimal(mapeado.get('area_m2'))
    if area is None or not RANGO_AREA_M2[0] <= area <= RANGO_AREA_M2[1]:
        area = None
        motivos.append('area_invalida')

    precio_m2 = round(precio / area) if precio and area else None
    if precio_m2 is not None:
        minimo, maximo = RANGO_PRECIO_M2[operacion]
        if not minimo <= precio_m2 <= maximo:
            motivos.append('precio_m2_fuera_de_rango')

    latitud, longitud = _coordenadas(mapeado.get('latitud'),
                                     mapeado.get('longitud'))
    direccion = (mapeado.get('direccion') or '').strip() or None
    sector = (mapeado.get('sector') or '').strip()

    registro = {
        'listing_id':
            str(mapeado.get('listing_id') or ''),
        'url_anuncio':
            mapeado.get('url_anuncio'),
        'imagen_url':
            mapeado.get('imagen_url'),
        'titulo': (mapeado.get('titulo') or '').strip() or None,
        'operacion':
            operacion,
        'tipo_inmueble':
            tipo,
        'precio':
            precio,
        'administracion':
            _entero(mapeado.get('administracion'), 1, 10**9),
        'area_m2':
            area,
        'precio_m2':
            precio_m2,
        'habitaciones':
            _entero(mapeado.get('habitaciones'), 0, 20),
        'banos':
            _entero(mapeado.get('banos'), 0, 20),
        'garajes':
            _entero(mapeado.get('garajes'), 0, 20),
        'estrato':
            _entero(mapeado.get('estrato'), 1, 6),
        'ciudad':
            ciudad,
        'barrio':
            _barrio(mapeado.get('barrio'), ciudad),
        'sector':
            _barrio(sector, ciudad),
        'latitud':
            latitud,
        'longitud':
            longitud,
        'coordenadas_aproximadas':
            bool(mapeado.get('coordenadas_aproximadas'))
            if latitud is not None else None,
        'direccion':
            direccion,
        'direccion_normalizada':
            normalizar_direccion(direccion),
        'es_nuevo':
            mapeado.get('es_nuevo'),
        'publicado_en':
            mapeado.get('publicado_en'),
    }
    if not registro['titulo']:
        registro['titulo'] = _titulo(tipo, operacion, registro['barrio'],
                                     ciudad)
    return registro, motivos
