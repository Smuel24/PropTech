"""Validación de parámetros y consultas SQL de la QueryAPI.

Cada endpoint tiene una consulta fija: los valores que manda el usuario nunca
se pegan al texto SQL, van como parámetros (`%s`) y psycopg2 los escapa. Así
no hay inyección SQL posible.

Los textos se normalizan igual que en ValidateAndClean (`common/limpieza.py`)
para que "medellin", "Medellín" o "MEDELLIN" encuentren lo mismo en la base.
"""

from src.common.limpieza import (
    CIUDADES,
    OPERACIONES,
    TIPOS,
    clave,
)

TAMANO_PAGINA = 100
MAX_BARRIOS_COMPARAR = 5
# Mismo criterio de "oferta vigente" que mv_precio_m2_zona (0003).
DIAS_VIGENCIA = 30


class ParametroInvalido(Exception):
    """El usuario mandó un parámetro que falta o no sirve (respuesta 400)."""


# --- Validación --------------------------------------------------------------


def ciudad(valor):
    nombre = CIUDADES.get(clave(valor or ''))
    if nombre is None:
        raise ParametroInvalido(
            f'ciudad debe ser una de: {", ".join(CIUDADES.values())}')
    return nombre


def operacion(valor):
    if valor not in OPERACIONES:
        raise ParametroInvalido(
            f'operacion debe ser una de: {", ".join(OPERACIONES)}')
    return valor


def tipo(valor, obligatorio=False):
    if not valor and not obligatorio:
        return None
    nombre = TIPOS.get(clave(valor or ''))
    if nombre is None:
        raise ParametroInvalido(
            f'tipo debe ser uno de: {", ".join(TIPOS.values())}')
    return nombre


def barrio(valor):
    # En la base el barrio quedó como `clave(...).title()` ("El Poblado").
    llave = clave(valor or '')
    if not llave:
        raise ParametroInvalido('barrio es obligatorio')
    return llave.title()


def barrios(valor):
    lista = list(
        dict.fromkeys(barrio(b) for b in (valor or '').split(',') if clave(b)))
    if not 2 <= len(lista) <= MAX_BARRIOS_COMPARAR:
        raise ParametroInvalido(
            f'barrios debe traer entre 2 y {MAX_BARRIOS_COMPARAR} barrios '
            'separados por coma')
    return lista


def entero(valor, nombre, minimo=0):
    if valor in (None, ''):
        return None
    try:
        numero = int(valor)
    except ValueError as error:
        raise ParametroInvalido(
            f'{nombre} debe ser un número entero') from error
    if numero < minimo:
        raise ParametroInvalido(f'{nombre} debe ser mayor o igual a {minimo}')
    return numero


# --- Consultas ----------------------------------------------------------------


def _filas(cursor, sql, parametros):
    cursor.execute(sql, parametros)
    columnas = [descripcion[0] for descripcion in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def precio_m2_por_zona(cursor, params):
    # Lee la vista materializada: las medianas ya están calculadas.
    return {
        'zonas':
            _filas(
                cursor, """
            SELECT barrio, sector, tipo, inmuebles, precio_m2_promedio,
                   precio_m2_mediana, precio_m2_p25, precio_m2_p75
            FROM mv_precio_m2_zona
            WHERE ciudad = %(ciudad)s AND operacion = %(operacion)s
              AND (%(tipo)s::text IS NULL OR tipo = %(tipo)s)
            ORDER BY barrio, tipo
        """, {
                    'ciudad': ciudad(params.get('ciudad')),
                    'operacion': operacion(params.get('operacion')),
                    'tipo': tipo(params.get('tipo')),
                })
    }


def _serie(cursor, ciudad_, barrios_, operacion_, tipo_):
    return _filas(
        cursor, """
        SELECT barrio, tipo, mes, inmuebles, precio_m2_promedio,
               precio_m2_mediana
        FROM mv_evolucion_mensual
        WHERE ciudad = %(ciudad)s AND barrio = ANY(%(barrios)s)
          AND operacion = %(operacion)s
          AND (%(tipo)s::text IS NULL OR tipo = %(tipo)s)
        ORDER BY barrio, tipo, mes
    """, {
            'ciudad': ciudad_,
            'barrios': barrios_,
            'operacion': operacion_,
            'tipo': tipo_,
        })


def evolucion(cursor, params, barrio_ruta):
    ciudad_ = ciudad(params.get('ciudad'))
    barrio_ = barrio(barrio_ruta)
    serie = _serie(cursor, ciudad_, [barrio_],
                   operacion(params.get('operacion')), tipo(params.get('tipo')))
    for punto in serie:
        del punto['barrio']
    return {
        'ciudad': ciudad_,
        'barrio': barrio_,
        'serie': serie
    }


def comparar(cursor, params):
    ciudad_ = ciudad(params.get('ciudad'))
    barrios_ = barrios(params.get('barrios'))
    operacion_ = operacion(params.get('operacion'))
    tipo_ = tipo(params.get('tipo'))

    actuales = _filas(
        cursor, """
        SELECT barrio, tipo, inmuebles, precio_m2_promedio,
               precio_m2_mediana, precio_m2_p25, precio_m2_p75
        FROM mv_precio_m2_zona
        WHERE ciudad = %(ciudad)s AND barrio = ANY(%(barrios)s)
          AND operacion = %(operacion)s
          AND (%(tipo)s::text IS NULL OR tipo = %(tipo)s)
        ORDER BY barrio, tipo
    """, {
            'ciudad': ciudad_,
            'barrios': barrios_,
            'operacion': operacion_,
            'tipo': tipo_,
        })
    serie = _serie(cursor, ciudad_, barrios_, operacion_, tipo_)

    # Un bloque por barrio, en el orden en que los pidió el usuario. Un
    # barrio sin datos aparece vacío para que la web lo diga.
    resultado = [{
        'barrio': nombre,
        'actual': _del_barrio(actuales, nombre),
        'evolucion': _del_barrio(serie, nombre),
    } for nombre in barrios_]
    return {
        'ciudad': ciudad_,
        'barrios': resultado
    }


def _del_barrio(filas, nombre):
    # Las filas de un barrio, sin repetir el nombre en cada una.
    return [{
        k: v
        for k, v in fila.items()
        if k != 'barrio'
    }
            for fila in filas
            if fila['barrio'] == nombre]


def historial(cursor, params):
    # Precio diario del inmueble en cada portal donde está publicado: el
    # hecho guarda una foto por anuncio y día.
    anuncio_id = entero(params.get('id'), 'id', minimo=1)
    if anuncio_id is None:
        raise ParametroInvalido('id es obligatorio')
    puntos = _filas(
        cursor, """
        SELECT d.fecha, a.portal, h.precio, h.precio_m2
        FROM anuncios_raw a
        JOIN hecho_publicaciones h ON h.anuncio_id = a.id
        JOIN dim_tiempo d ON d.id = h.fecha_id
        WHERE a.inmueble_id = (SELECT inmueble_id FROM anuncios_raw
                               WHERE id = %(id)s)
        ORDER BY d.fecha, a.portal
    """, {
            'id': anuncio_id
        })
    return {
        'anuncio_id': anuncio_id,
        'puntos': puntos
    }


# FROM y WHERE del buscador, compartidos por la página y por el conteo. Es
# texto fijo del código (nada del usuario): los valores van en `filtros`.
_ANUNCIOS_FILTRADOS = """
        FROM anuncios_raw a
        JOIN dim_ubicacion u ON u.id = a.ubicacion_id
        JOIN dim_tipo_inmueble t ON t.id = a.tipo_inmueble_id
        JOIN inmuebles i ON i.id = a.inmueble_id
        WHERE u.ciudad = %(ciudad)s
          AND (%(barrio)s::text IS NULL OR u.barrio = %(barrio)s)
          AND a.operacion = %(operacion)s
          AND (%(tipo)s::text IS NULL OR t.nombre = %(tipo)s)
          AND (%(precio_min)s::bigint IS NULL OR a.precio >= %(precio_min)s)
          AND (%(precio_max)s::bigint IS NULL OR a.precio <= %(precio_max)s)
          AND a.last_seen >= (SELECT max(last_seen) FROM anuncios_raw)
                             - %(dias)s
"""


def anuncios(cursor, params):
    pagina = entero(params.get('page'), 'page', minimo=1) or 1
    precio_min = entero(params.get('precio_min'), 'precio_min')
    precio_max = entero(params.get('precio_max'), 'precio_max')
    if precio_min is not None and precio_max is not None \
            and precio_min > precio_max:
        raise ParametroInvalido('precio_min no puede ser mayor que precio_max')

    filtros = {
        'ciudad': ciudad(params.get('ciudad')),
        'barrio': barrio(params['barrio']) if params.get('barrio') else None,
        'operacion': operacion(params.get('operacion')),
        'tipo': tipo(params.get('tipo')),
        'precio_min': precio_min,
        'precio_max': precio_max,
        'dias': DIAS_VIGENCIA,
        'limite': TAMANO_PAGINA,
        'desde': (pagina - 1) * TAMANO_PAGINA,
    }
    # Sin payload ni datos del anunciante: solo lo que muestra la tarjeta.
    # edificio_id e inmueble_id dejan a la web agrupar por edificio.
    # count(*) OVER () da el total sin una segunda consulta.
    filas = _filas(
        cursor, f"""
        SELECT a.id, a.portal, a.url, a.imagen_url, a.titulo,
               t.nombre AS tipo, u.barrio, u.sector, a.precio,
               a.administracion, a.area_m2, a.precio_m2, a.habitaciones,
               a.banos, a.garajes, a.estrato, a.latitud, a.longitud,
               a.coordenadas_aproximadas, a.direccion, a.es_nuevo,
               a.publicado_en, a.last_seen, a.inmueble_id, i.edificio_id,
               count(*) OVER () AS total
        {_ANUNCIOS_FILTRADOS}
        ORDER BY a.precio, a.id
        LIMIT %(limite)s OFFSET %(desde)s
    """, filtros)

    if filas:
        total = filas[0]['total']
    elif pagina > 1:
        # Página más allá del final: no hay filas que traigan el total, pero
        # la web necesita saber cuántas páginas hay en realidad.
        total = _filas(cursor,
                       f'SELECT count(*) AS total {_ANUNCIOS_FILTRADOS}',
                       filtros)[0]['total']
    else:
        total = 0
    for fila in filas:
        del fila['total']
    return {
        'pagina': pagina,
        'tamano_pagina': TAMANO_PAGINA,
        'total': total,
        'paginas': -(-total // TAMANO_PAGINA),
        'anuncios': filas,
    }
