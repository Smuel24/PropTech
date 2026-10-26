"""Comparativo antes/después de las optimizaciones de base de datos.

Mide la MISMA consulta en dos estados y reporta tiempo de ejecución y plan
(EXPLAIN ANALYZE):

- Optimización 1, índices (migración 0002): cada consulta se corre con los
  índices y sin ellos. "Sin" se logra borrándolos DENTRO de una transacción
  que al final se revierte (en Postgres el DDL es transaccional), así que la
  base queda igual que antes.
- Optimización 2, vistas materializadas (migración 0003): la consulta de cada
  endpoint calculada sobre las tablas (la definición de la vista, leída con
  pg_get_viewdef) contra la lectura de la vista ya calculada.

Uso, dentro del contenedor de backend:

  # 1. Sembrar volumen sintético (solo en una base de PRUEBA, nunca en RDS):
  DATABASE_URL=postgresql://postgres@host.docker.internal:54329/proptech \\
      python3 database/rds/benchmark/benchmark.py sembrar --anuncios 100000

  # 2. Medir y escribir el informe:
  DATABASE_URL=... python3 database/rds/benchmark/benchmark.py comparar \\
      --salida ../docs/BENCHMARK.md

`sembrar` parte de los anuncios reales ya cargados y los copia con
coordenadas, precio y fechas perturbados al azar (semilla fija), para que
las distribuciones por barrio se parezcan a las reales.
"""

import argparse
import importlib.util
import json
import os
import statistics
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import psycopg2

VERSIONES = Path(__file__).resolve().parent.parent / 'versions'
REPETICIONES = 7

# Ids sintéticos desde aquí: no chocan con los reales.
OFFSET_ID = 10_000_000


def _conectar():
    return psycopg2.connect(os.environ['DATABASE_URL'])


def _es_rds():
    return '.rds.amazonaws.com' in (urlparse(
        os.environ['DATABASE_URL']).hostname or '')


def _indices_0002():
    # Los mismos índices de la migración, sin duplicar la lista aquí.
    spec = importlib.util.spec_from_file_location('indices',
                                                  VERSIONES / '0002_indices.py')
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return list(modulo.INDICES)


# --- Sembrar -----------------------------------------------------------------


def sembrar(anuncios):
    if _es_rds():
        sys.exit('sembrar mete datos falsos: solo en una base de prueba, '
                 'nunca en RDS.')
    conexion = _conectar()
    with conexion, conexion.cursor() as cursor:
        cursor.execute('SELECT setseed(0.42)')
        cursor.execute('DELETE FROM hecho_publicaciones WHERE anuncio_id >= %s',
                       (OFFSET_ID, ))
        for tabla in ('anuncios_raw', 'inmuebles', 'edificios'):
            cursor.execute(f'DELETE FROM {tabla} WHERE id >= %s', (OFFSET_ID, ))

        # Base: los anuncios reales con las coordenadas de su edificio.
        cursor.execute(
            """
            CREATE TEMP TABLE base ON COMMIT DROP AS
            SELECT row_number() OVER (ORDER BY a.id) - 1 AS rn, a.*,
                   coalesce(e.latitud, a.latitud, 6.25) AS b_lat,
                   coalesce(e.longitud, a.longitud, -75.58) AS b_lon,
                   i.habitaciones AS i_hab, i.banos AS i_banos
            FROM anuncios_raw a
            JOIN inmuebles i ON i.id = a.inmueble_id
            LEFT JOIN edificios e ON e.id = i.edificio_id
            WHERE a.id < %s
        """, (OFFSET_ID, ))
        cursor.execute('SELECT count(*) FROM base')
        n_base = cursor.fetchone()[0]
        if not n_base:
            sys.exit('No hay anuncios reales: carga primero un día con '
                     'DedupeAndPersist.')

        # Una fila por anuncio sintético, con sus valores al azar fijados una
        # sola vez (para que edificio, inmueble y anuncio sean coherentes).
        cursor.execute(
            """
            CREATE TEMP TABLE sint ON COMMIT DROP AS
            SELECT g AS n, b.*,
                   b.b_lat + (random() - 0.5) * 0.04 AS s_lat,
                   b.b_lon + (random() - 0.5) * 0.04 AS s_lon,
                   round((b.area_m2 * (0.85 + random() * 0.3))::NUMERIC, 2)
                       AS s_area,
                   (b.precio * (0.85 + random() * 0.3))::BIGINT AS s_precio,
                   DATE '2026-01-01' + (random() * 280)::INT AS s_first,
                   (random() * 30)::INT AS s_dias
            FROM generate_series(0, %s - 1) AS g
            JOIN base b ON b.rn = g %% %s
        """, (anuncios, n_base))

        cursor.execute(
            """
            INSERT INTO edificios (id, latitud, longitud, ubicacion_id,
                                   direccion)
            SELECT %(o)s + n, s_lat, s_lon, ubicacion_id, direccion FROM sint
        """, {
                'o': OFFSET_ID
            })
        cursor.execute(
            """
            INSERT INTO inmuebles (id, edificio_id, tipo_inmueble_id,
                                   operacion, ubicacion_id, area_m2,
                                   habitaciones, banos, es_nuevo)
            SELECT %(o)s + n, %(o)s + n, tipo_inmueble_id, operacion,
                   ubicacion_id, s_area, i_hab, i_banos, FALSE
            FROM sint
        """, {
                'o': OFFSET_ID
            })
        cursor.execute(
            """
            INSERT INTO anuncios_raw (
                id, portal, listing_id, operacion, inmueble_id, url,
                imagen_url, titulo, tipo_inmueble_id, ubicacion_id, precio,
                administracion, area_m2, precio_m2, habitaciones, banos,
                garajes, estrato, latitud, longitud, coordenadas_aproximadas,
                direccion, direccion_normalizada, es_nuevo, publicado_en,
                payload, first_seen, last_seen, scraped_at)
            SELECT %(o)s + n, portal, 'sint-' || n, operacion, %(o)s + n,
                   url, imagen_url, titulo, tipo_inmueble_id, ubicacion_id,
                   s_precio, administracion, s_area,
                   round(s_precio / s_area), habitaciones, banos, garajes,
                   estrato, s_lat, s_lon, FALSE, direccion,
                   direccion_normalizada, FALSE, publicado_en, payload,
                   s_first, s_first + s_dias, scraped_at
            FROM sint
        """, {
                'o': OFFSET_ID
            })
        # Un snapshot por día entre first_seen y last_seen (grano del hecho).
        cursor.execute(
            """
            INSERT INTO hecho_publicaciones (
                anuncio_id, fecha_id, inmueble_id, ubicacion_id,
                tipo_inmueble_id, operacion, portal, precio, area_m2,
                precio_m2)
            SELECT a.id, to_char(d, 'YYYYMMDD')::INTEGER, a.inmueble_id,
                   a.ubicacion_id, a.tipo_inmueble_id, a.operacion, a.portal,
                   a.precio, a.area_m2, a.precio_m2
            FROM anuncios_raw a,
                 generate_series(a.first_seen, a.last_seen,
                                 INTERVAL '1 day') AS d
            WHERE a.id >= %s
        """, (OFFSET_ID, ))
        for tabla in ('edificios', 'inmuebles', 'anuncios_raw'):
            cursor.execute(f"SELECT setval(pg_get_serial_sequence('{tabla}', "
                           f"'id'), (SELECT max(id) FROM {tabla}))")

    conexion.autocommit = True
    with conexion.cursor() as cursor:
        cursor.execute('REFRESH MATERIALIZED VIEW mv_precio_m2_zona')
        cursor.execute('REFRESH MATERIALIZED VIEW mv_evolucion_mensual')
        cursor.execute('VACUUM ANALYZE')
        print(json.dumps(_volumen(cursor), ensure_ascii=False))


def _volumen(cursor):
    tablas = ('edificios', 'inmuebles', 'anuncios_raw', 'hecho_publicaciones',
              'mv_precio_m2_zona', 'mv_evolucion_mensual')
    volumen = {}
    for tabla in tablas:
        cursor.execute(f'SELECT count(*) FROM {tabla}')
        volumen[tabla] = cursor.fetchone()[0]
    return volumen


# --- Comparar ----------------------------------------------------------------


def _parametros(cursor):
    """Valores reales para las consultas: la zona con más datos, etc."""
    cursor.execute("""
        SELECT ubicacion_id, operacion, tipo_inmueble_id, ciudad, barrio, tipo
        FROM mv_precio_m2_zona WHERE barrio <> ''
        ORDER BY inmuebles DESC LIMIT 3
    """)
    zonas = cursor.fetchall()
    ubicacion_id, operacion, tipo_id, ciudad, barrio, tipo = zonas[0]
    # El último edificio (un solo inmueble, al final de la tabla): sin índice,
    # el Seq Scan no encuentra pronto sus filas y no puede cortar por LIMIT,
    # que es el caso normal al cargar un anuncio nuevo.
    cursor.execute("""
        SELECT e.id, e.latitud, e.longitud FROM edificios e
        ORDER BY e.id DESC LIMIT 1
    """)
    edificio_id, lat, lon = cursor.fetchone()
    cursor.execute(
        """
        SELECT percentile_cont(0.25) WITHIN GROUP (ORDER BY precio)::BIGINT,
               percentile_cont(0.75) WITHIN GROUP (ORDER BY precio)::BIGINT,
               (SELECT direccion_normalizada FROM anuncios_raw
                WHERE direccion_normalizada IS NOT NULL LIMIT 1)
        FROM anuncios_raw
        WHERE ubicacion_id = %s AND operacion = %s AND tipo_inmueble_id = %s
    """, (ubicacion_id, operacion, tipo_id))
    precio_min, precio_max, direccion = cursor.fetchone()
    return {
        'ubicacion_id': ubicacion_id,
        'operacion': operacion,
        'tipo_id': tipo_id,
        'ciudad': ciudad,
        'barrio': barrio,
        'tipo': tipo,
        'barrios': [z[4] for z in zonas],
        'edificio_id': edificio_id,
        'lat': lat,
        'lon': lon,
        'precio_min': precio_min,
        'precio_max': precio_max,
        'direccion': direccion,
    }


def _consultas_indices():
    # Las mismas consultas de persistencia.py y de la QueryAPI.
    return [
        ('Edificio más cercano (DedupeAndPersist, por cada anuncio)', """
            SELECT id FROM edificios
            WHERE latitud BETWEEN %(lat)s - 0.0003 AND %(lat)s + 0.0003
              AND longitud BETWEEN %(lon)s - 0.0003 AND %(lon)s + 0.0003
              AND distancia_m(latitud, longitud, %(lat)s, %(lon)s) <= 30
            ORDER BY distancia_m(latitud, longitud, %(lat)s, %(lon)s)
            LIMIT 1
        """),
        ('Candidatos a mismo apartamento en un edificio (DedupeAndPersist, '
         'simplificada)', """
            SELECT i.id FROM inmuebles i
            WHERE i.edificio_id = %(edificio_id)s
              AND i.operacion = %(operacion)s
              AND i.tipo_inmueble_id = %(tipo_id)s
              AND NOT EXISTS (SELECT 1 FROM anuncios_raw a
                              WHERE a.inmueble_id = i.id
                                AND a.portal = 'otro-portal')
            LIMIT 2
        """),
        ('Buscador de anuncios por zona y rango de precio (/anuncios)', """
            SELECT id, titulo, precio, area_m2, precio_m2 FROM anuncios_raw
            WHERE ubicacion_id = %(ubicacion_id)s
              AND operacion = %(operacion)s
              AND tipo_inmueble_id = %(tipo_id)s
              AND precio BETWEEN %(precio_min)s AND %(precio_max)s
            ORDER BY precio LIMIT 20
        """),
        ('Serie diaria del hecho para una zona', """
            SELECT fecha_id, count(*), avg(precio_m2)
            FROM hecho_publicaciones
            WHERE ubicacion_id = %(ubicacion_id)s
              AND operacion = %(operacion)s
              AND tipo_inmueble_id = %(tipo_id)s
            GROUP BY fecha_id ORDER BY fecha_id
        """),
        ('Búsqueda difusa de dirección (pg_trgm)', """
            SELECT id FROM anuncios_raw
            WHERE direccion_normalizada %% %(direccion)s
            ORDER BY similarity(direccion_normalizada, %(direccion)s) DESC
            LIMIT 5
        """),
    ]


def _consultas_vistas(cursor):
    cursor.execute("SELECT pg_get_viewdef('mv_precio_m2_zona')")
    zona = cursor.fetchone()[0].rstrip().rstrip(';')
    cursor.execute("SELECT pg_get_viewdef('mv_evolucion_mensual')")
    evolucion = cursor.fetchone()[0].rstrip().rstrip(';')
    filtro_ciudad = ('WHERE ciudad = %(ciudad)s AND operacion = %(operacion)s '
                     'AND tipo = %(tipo)s')
    filtro_barrio = ('WHERE ciudad = %(ciudad)s AND barrio = %(barrio)s '
                     'AND operacion = %(operacion)s AND tipo = %(tipo)s '
                     'ORDER BY mes')
    filtro_comparar = (
        'WHERE ciudad = %(ciudad)s AND barrio = ANY(%(barrios)s) '
        'AND operacion = %(operacion)s AND tipo = %(tipo)s')
    # (nombre, consulta calculada sobre las tablas, lectura de la vista)
    return [
        ('Precio/m² por barrio de una ciudad (/zonas/precio-m2)',
         f'SELECT * FROM ({zona}) v {filtro_ciudad}',
         f'SELECT * FROM mv_precio_m2_zona {filtro_ciudad}'),
        ('Evolución mensual de un barrio (/zonas/{barrio}/evolucion)',
         f'SELECT * FROM ({evolucion}) v {filtro_barrio}',
         f'SELECT * FROM mv_evolucion_mensual {filtro_barrio}'),
        ('Comparar 3 barrios (/comparar)',
         f'SELECT * FROM ({zona}) v {filtro_comparar}',
         f'SELECT * FROM mv_precio_m2_zona {filtro_comparar}'),
    ]


def _medir(cursor, consulta, parametros):
    """Mediana del tiempo de ejecución de N corridas (tras 1 de
    calentamiento) y el plan de la última."""
    tiempos, plan = [], None
    for i in range(REPETICIONES + 1):
        cursor.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + consulta,
                       parametros)
        plan = cursor.fetchone()[0][0]
        if i:
            tiempos.append(plan['Execution Time'])
    cursor.execute(
        'EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF) ' + consulta,
        parametros)
    texto = '\n'.join(fila[0] for fila in cursor.fetchall())
    return statistics.median(tiempos), _accesos(plan['Plan']), texto


def _accesos(nodo):
    """Cómo se leyó cada tabla: 'Seq Scan edificios', 'Index Scan ix_...'."""
    accesos = []
    tipo = nodo['Node Type']
    if 'Scan' in tipo and ('Relation Name' in nodo or 'Index Name' in nodo):
        objetivo = nodo.get('Index Name') or nodo.get('Relation Name')
        accesos.append(f'{tipo} `{objetivo}`')
    for hijo in nodo.get('Plans', []):
        accesos += _accesos(hijo)
    return list(dict.fromkeys(accesos))


def comparar(salida):
    conexion = _conectar()
    with conexion.cursor() as cursor:
        cursor.execute('SHOW server_version')
        version = cursor.fetchone()[0]
        volumen = _volumen(cursor)
        parametros = _parametros(cursor)
        indices = _indices_0002()

        resultados_indices = []
        for nombre, consulta in _consultas_indices():
            despues = _medir(cursor, consulta, parametros)
            # "Antes": sin los índices de 0002, en una transacción que se
            # revierte al final de cada consulta.
            for indice in indices:
                cursor.execute(f'DROP INDEX {indice}')
            antes = _medir(cursor, consulta, parametros)
            conexion.rollback()
            resultados_indices.append((nombre, consulta, antes, despues))

        resultados_vistas = []
        for nombre, calculada, vista in _consultas_vistas(cursor):
            antes = _medir(cursor, calculada, parametros)
            despues = _medir(cursor, vista, parametros)
            resultados_vistas.append((nombre, vista, antes, despues))
        conexion.rollback()

    informe = _informe(version, volumen, parametros, resultados_indices,
                       resultados_vistas)
    Path(salida).write_text(informe, encoding='utf-8')
    print(f'Informe escrito en {salida}')


# --- Informe -----------------------------------------------------------------


def _ms(valor):
    return f'{valor:,.3f} ms'.replace(',', '_').replace('.',
                                                        ',').replace('_', '.')


def _mejora(antes, despues):
    if not despues:
        return '—'
    veces = antes / despues
    texto = f'{veces:.1f}'.replace('.', ',') if veces < 10 else f'{veces:,.0f}'
    return f'**{texto.replace(",", ".") if veces >= 10 else texto}×**'


def _tabla(resultados, col_antes, col_despues):
    filas = [
        f'| Consulta | {col_antes} | {col_despues} | Mejora | '
        'Plan antes | Plan después |', '|---|---:|---:|---:|---|---|'
    ]
    for nombre, _, antes, despues in resultados:
        filas.append(f'| {nombre} | {_ms(antes[0])} | {_ms(despues[0])} | '
                     f'{_mejora(antes[0], despues[0])} | '
                     f'{"<br>".join(antes[1])} | {"<br>".join(despues[1])} |')
    return '\n'.join(filas)


def _planes(resultados):
    bloques = []
    for nombre, _, antes, despues in resultados:
        bloques.append(f"""<details>
<summary>{nombre}</summary>

**Antes** ({_ms(antes[0])})

```
{antes[2]}
```

**Después** ({_ms(despues[0])})

```
{despues[2]}
```

</details>""")
    return '\n\n'.join(bloques)


def _informe(version, volumen, parametros, indices, vistas):  # pylint: disable=too-many-locals
    volumen_md = '\n'.join(f'| `{tabla}` | {filas:,} |'.replace(',', '.')
                           for tabla, filas in volumen.items())
    return f"""# Comparativo de optimizaciones de base de datos

Generado con `backend/database/rds/benchmark/benchmark.py` el
{date.today().isoformat()}. Se mide **la misma consulta** antes y después de
cada optimización con `EXPLAIN (ANALYZE, BUFFERS)`. El tiempo es la **mediana
de {REPETICIONES} ejecuciones**, después de una de calentamiento, para que el
caché no favorezca a ninguno de los dos estados.

## Entorno

- PostgreSQL {version} local, con el mismo esquema de las migraciones
  `0001`–`0003` que está en RDS.
- **Datos:** los anuncios reales del 2026-10-25 más copias sintéticas, con
  coordenadas, precio y fechas perturbados al azar (`benchmark.py sembrar`).
  Con solo los ~1.000 anuncios reales, todas las consultas tardan menos de
  1 ms y la diferencia no se ve. Este es el volumen esperado tras unos meses
  de corridas diarias con los topes normales.

| Tabla / vista | Filas |
|---|---:|
{volumen_md}

Parámetros usados: zona `{parametros['barrio']}`
({parametros['ciudad']}), `{parametros['operacion']}` de
`{parametros['tipo']}`; barrios comparados:
{', '.join(f"`{b}`" for b in parametros['barrios'])}.

## Optimización 1: índices (migración `0002_indices`)

**Antes:** el esquema sin los índices de `0002` (se borran dentro de una
transacción que después se revierte). **Después:** con los índices.

{_tabla(indices, 'Sin índices', 'Con índices')}

Sin índices, Postgres lee **la tabla completa** (`Seq Scan`) para encontrar
unas pocas filas. Con índices, va directo a ellas (`Index Scan` o
`Bitmap Index Scan`). La búsqueda del edificio más cercano y la de candidatos
a duplicado se ejecutan **por cada anuncio** que carga el batch, así que la
mejora se multiplica por unos 10 mil anuncios al día.

La búsqueda difusa mejora menos porque los datos sintéticos **repiten** las
~1.000 direcciones reales unas 100 veces cada una: muchas filas se parecen a
la dirección buscada y el índice no puede descartar casi ninguna. Con
direcciones reales, que casi no se repiten, el índice GIN es más selectivo.

Los tiempos varían unos milisegundos entre corridas; lo que se mantiene es el
orden de magnitud y el cambio de plan.

## Optimización 2: vistas materializadas (migración `0003_vistas_mercado`)

**Antes:** la consulta del endpoint calculada sobre las tablas en cada
petición (es la definición de la vista, leída con `pg_get_viewdef`), con los
índices de `0002` ya puestos. **Después:** se lee la vista materializada, que
se recalcula una vez al día al final del batch.

{_tabla(vistas, 'Calculada en cada consulta', 'Vista materializada')}

La mediana (`percentile_cont`) obliga a ordenar todos los precios de cada
zona y deduplicar por inmueble. La vista hace ese trabajo **una vez al día**,
y cada consulta de la API lee unas pocas filas ya resumidas, por índice. El
costo se traslada al `REFRESH MATERIALIZED VIEW CONCURRENTLY` del batch
nocturno, que no bloquea las lecturas.

## Planes de ejecución

{_planes(indices)}

{_planes(vistas)}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='comando', required=True)
    p_sembrar = sub.add_parser('sembrar')
    p_sembrar.add_argument('--anuncios', type=int, default=100_000)
    p_comparar = sub.add_parser('comparar')
    p_comparar.add_argument('--salida', default='BENCHMARK.md')
    p_comparar.add_argument('--permitir-rds',
                            action='store_true',
                            help='borra índices en transacciones revertidas: '
                            'bloquea esas tablas mientras mide')
    args = parser.parse_args()
    if args.comando == 'sembrar':
        sembrar(args.anuncios)
    else:
        if _es_rds() and not args.permitir_rds:
            sys.exit('comparar en RDS bloquea tablas mientras mide; usa '
                     '--permitir-rds si estás seguro.')
        comparar(args.salida)


if __name__ == '__main__':
    main()
