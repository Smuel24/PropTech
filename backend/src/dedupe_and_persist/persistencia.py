"""Guardado de un anuncio limpio en Postgres, con agrupación por edificio y
deduplicación conservadora entre portales.

- Edificio: anuncios con coordenadas exactas a menos de DISTANCIA_EDIFICIO_M
  del mismo punto. La web los muestra juntos y el usuario compara; así un
  error de deduplicación no esconde ningún apartamento.
- Inmueble: solo se fusionan dos anuncios cuando es casi seguro que son el
  mismo apartamento (ver `_buscar_inmueble`). Ante la duda, inmueble nuevo:
  en un edificio los apartamentos suelen ser iguales en área, habitaciones y
  baños, así que esas señales solas no bastan.

Esquema: tablas de las migraciones de `backend/database/rds/`.
"""

import re

from psycopg2.extras import Json

DISTANCIA_EDIFICIO_M = 30
# ~33 m en grados; filtro rápido por índice antes de calcular la distancia.
CAJA_GRADOS = 0.0003
TOLERANCIA_AREA = 0.02
TOLERANCIA_PRECIO = 0.01

VISTAS_MERCADO = ('mv_precio_m2_zona', 'mv_evolucion_mensual')

_FECHA_RE = re.compile(r'^\d{4}-\d{2}-\d{2}')

# Campos que se actualizan cuando el anuncio ya existe.
_CAMPOS_ANUNCIO = ('url', 'imagen_url', 'titulo', 'tipo_inmueble_id',
                   'ubicacion_id', 'precio', 'administracion', 'area_m2',
                   'precio_m2', 'habitaciones', 'banos', 'garajes', 'estrato',
                   'latitud', 'longitud', 'coordenadas_aproximadas',
                   'direccion', 'direccion_normalizada', 'es_nuevo',
                   'publicado_en', 'payload')


def persistir(conexion, registro):
    # `with conexion`: una transacción; commit al salir, rollback si falla.
    with conexion, conexion.cursor() as cursor:
        ubicacion_id = _ubicacion(cursor, registro)
        tipo_id = _tipo_inmueble(cursor, registro['tipo_inmueble'])

        # Con 2 Lambdas a la vez, dos anuncios del mismo edificio podrían
        # crear dos edificios o dos inmuebles. El candado por ciudad hace que
        # esa búsqueda y su inserción ocurran de a una.
        cursor.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',
                       (registro['ciudad'], ))

        existente = _anuncio_existente(cursor, registro)
        if existente:
            inmueble_id = existente
        else:
            edificio_id = _edificio(cursor, registro, ubicacion_id)
            inmueble_id = (_buscar_inmueble(
                cursor, registro, edificio_id, tipo_id) or _crear_inmueble(
                    cursor, registro, edificio_id, tipo_id, ubicacion_id))

        anuncio_id = _guardar_anuncio(cursor, registro, inmueble_id, tipo_id,
                                      ubicacion_id)
        _guardar_hecho(cursor, registro, anuncio_id, inmueble_id, tipo_id,
                       ubicacion_id)
    return anuncio_id, inmueble_id


def refrescar_vistas(conexion):
    # Vistas materializadas del análisis de mercado (migración 0003): se
    # recalculan una vez por carga. CONCURRENTLY: la API sigue leyendo la
    # versión anterior mientras tanto.
    with conexion, conexion.cursor() as cursor:
        for vista in VISTAS_MERCADO:
            cursor.execute(f'REFRESH MATERIALIZED VIEW CONCURRENTLY {vista}')


def fecha_id(fecha):
    return int(fecha.replace('-', ''))


def publicado_en(valor):
    # FincaRaíz: '2025-08-05'; Ciencuadras: '2026-10-06T17:19:36.000Z'.
    if isinstance(valor, str) and _FECHA_RE.match(valor):
        return valor[:10]
    return None


def coordenadas_exactas(registro):
    return (registro.get('latitud') is not None and
            registro.get('longitud') is not None and
            not registro.get('coordenadas_aproximadas'))


def _ubicacion(cursor, registro):
    # Barrio vacío como '' y no NULL: NULL no cuenta para el UNIQUE.
    cursor.execute(
        """
        INSERT INTO dim_ubicacion (ciudad, barrio, sector)
        VALUES (%s, %s, %s)
        ON CONFLICT (ciudad, barrio) DO UPDATE
            SET sector = COALESCE(NULLIF(dim_ubicacion.sector, ''),
                                  EXCLUDED.sector)
        RETURNING id
        """, (registro['ciudad'], registro.get('barrio') or
              '', registro.get('sector') or ''))
    return cursor.fetchone()[0]


def _tipo_inmueble(cursor, nombre):
    cursor.execute('SELECT id FROM dim_tipo_inmueble WHERE nombre = %s',
                   (nombre, ))
    fila = cursor.fetchone()
    if not fila:
        raise ValueError(f'Tipo de inmueble sin catálogo: {nombre}')
    return fila[0]


def _anuncio_existente(cursor, registro):
    # Reprocesar o volver a ver el anuncio otro día: se queda en su inmueble.
    cursor.execute(
        """
        SELECT inmueble_id FROM anuncios_raw
        WHERE portal = %s AND listing_id = %s AND operacion = %s
        """,
        (registro['portal'], registro['listing_id'], registro['operacion']))
    fila = cursor.fetchone()
    return fila[0] if fila else None


def _edificio(cursor, registro, ubicacion_id):
    if not coordenadas_exactas(registro):
        return None
    parametros = {
        'lat': registro['latitud'],
        'lon': registro['longitud'],
        'caja': CAJA_GRADOS,
        'distancia': DISTANCIA_EDIFICIO_M,
    }
    cursor.execute(
        """
        SELECT id FROM edificios
        WHERE latitud BETWEEN %(lat)s - %(caja)s AND %(lat)s + %(caja)s
          AND longitud BETWEEN %(lon)s - %(caja)s AND %(lon)s + %(caja)s
          AND distancia_m(latitud, longitud, %(lat)s, %(lon)s)
              <= %(distancia)s
        ORDER BY distancia_m(latitud, longitud, %(lat)s, %(lon)s)
        LIMIT 1
        """, parametros)
    fila = cursor.fetchone()
    if fila:
        return fila[0]
    cursor.execute(
        """
        INSERT INTO edificios (latitud, longitud, ubicacion_id, direccion)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """, (registro['latitud'], registro['longitud'], ubicacion_id,
              registro.get('direccion')))
    return cursor.fetchone()[0]


def _buscar_inmueble(cursor, registro, edificio_id, tipo_id):
    """Mismo apartamento publicado en otro portal. Se exige todo a la vez:
    mismo edificio, portal distinto, mismas habitaciones y baños, área ±2% y
    precio ±1% (la misma inmobiliaria publica el mismo precio). Proyectos
    nuevos no: sus unidades son iguales por diseño. Si hay más de un
    candidato no se sabe cuál es, así que no se fusiona."""
    if edificio_id is None or registro.get('es_nuevo'):
        return None
    cursor.execute(
        """
        SELECT i.id FROM inmuebles i
        WHERE i.edificio_id = %(edificio)s
          AND i.operacion = %(operacion)s
          AND i.tipo_inmueble_id = %(tipo)s
          AND NOT i.es_nuevo
          AND i.habitaciones IS NOT DISTINCT FROM %(habitaciones)s
          AND i.banos IS NOT DISTINCT FROM %(banos)s
          AND i.area_m2 BETWEEN %(area)s * (1 - %(tol_area)s)
                            AND %(area)s * (1 + %(tol_area)s)
          AND NOT EXISTS (
              SELECT 1 FROM anuncios_raw a
              WHERE a.inmueble_id = i.id AND a.portal = %(portal)s)
          AND EXISTS (
              SELECT 1 FROM anuncios_raw a
              WHERE a.inmueble_id = i.id
                AND a.precio BETWEEN %(precio)s * (1 - %(tol_precio)s)
                                 AND %(precio)s * (1 + %(tol_precio)s))
        LIMIT 2
        """, {
            'edificio': edificio_id,
            'operacion': registro['operacion'],
            'tipo': tipo_id,
            'habitaciones': registro.get('habitaciones'),
            'banos': registro.get('banos'),
            'area': registro['area_m2'],
            'tol_area': TOLERANCIA_AREA,
            'portal': registro['portal'],
            'precio': registro['precio'],
            'tol_precio': TOLERANCIA_PRECIO,
        })
    candidatos = cursor.fetchall()
    return candidatos[0][0] if len(candidatos) == 1 else None


def _crear_inmueble(cursor, registro, edificio_id, tipo_id, ubicacion_id):
    cursor.execute(
        """
        INSERT INTO inmuebles (edificio_id, tipo_inmueble_id, operacion,
                               ubicacion_id, area_m2, habitaciones, banos,
                               es_nuevo)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """, (edificio_id, tipo_id, registro['operacion'], ubicacion_id,
              registro['area_m2'], registro.get('habitaciones'),
              registro.get('banos'), bool(registro.get('es_nuevo'))))
    return cursor.fetchone()[0]


def _guardar_anuncio(cursor, registro, inmueble_id, tipo_id, ubicacion_id):
    valores = {
        **{
            campo: registro.get(campo)
            for campo in _CAMPOS_ANUNCIO
        },
        'portal': registro['portal'],
        'listing_id': registro['listing_id'],
        'operacion': registro['operacion'],
        'inmueble_id': inmueble_id,
        'tipo_inmueble_id': tipo_id,
        'ubicacion_id': ubicacion_id,
        'url': registro.get('url_anuncio'),
        'publicado_en': publicado_en(registro.get('publicado_en')),
        'payload': Json(registro['payload']),
        'visto': registro['fecha'],
        'scraped_at': registro['scraped_at'],
    }
    # Un mensaje viejo reprocesado no pisa datos más nuevos: solo se
    # actualiza si su scraped_at es igual o más reciente.
    actualizar = ',\n'.join(
        f'{c} = CASE WHEN EXCLUDED.scraped_at >= anuncios_raw.scraped_at '
        f'THEN EXCLUDED.{c} ELSE anuncios_raw.{c} END'
        for c in _CAMPOS_ANUNCIO + ('scraped_at', ))
    columnas = ('portal', 'listing_id', 'operacion',
                'inmueble_id') + _CAMPOS_ANUNCIO + ('scraped_at', )
    cursor.execute(
        f"""
        INSERT INTO anuncios_raw ({', '.join(columnas)}, first_seen, last_seen)
        VALUES ({', '.join(f'%({c})s' for c in columnas)},
                %(visto)s, %(visto)s)
        ON CONFLICT (portal, listing_id, operacion) DO UPDATE SET
        {actualizar},
        first_seen = LEAST(anuncios_raw.first_seen, EXCLUDED.first_seen),
        last_seen = GREATEST(anuncios_raw.last_seen, EXCLUDED.last_seen)
        RETURNING id
        """, valores)
    return cursor.fetchone()[0]


# Recibe los 4 ids ya resueltos en persistir(); agruparlos en un objeto
# solo para pasarlos no aclara nada.
def _guardar_hecho(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        cursor, registro, anuncio_id, inmueble_id, tipo_id, ubicacion_id):
    # Grano: un snapshot por anuncio por día observado.
    cursor.execute(
        """
        INSERT INTO hecho_publicaciones (anuncio_id, fecha_id, inmueble_id,
                                         ubicacion_id, tipo_inmueble_id,
                                         operacion, portal, precio, area_m2,
                                         precio_m2)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (anuncio_id, fecha_id) DO UPDATE SET
            precio = EXCLUDED.precio,
            area_m2 = EXCLUDED.area_m2,
            precio_m2 = EXCLUDED.precio_m2
        """, (anuncio_id, fecha_id(registro['fecha']), inmueble_id,
              ubicacion_id, tipo_id, registro['operacion'], registro['portal'],
              registro['precio'], registro['area_m2'], registro['precio_m2']))
