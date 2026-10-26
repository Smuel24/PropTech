# pylint: disable=invalid-name  # nombres que exige Alembic
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

# Optimización 2: vistas materializadas para el análisis de mercado.
# La mediana (percentile_cont) obliga a ordenar todos los precios de cada
# zona: calcularla en cada consulta de la API sería lento. Como los datos
# llegan una vez al día (batch), se precalcula al final de DedupeAndPersist
# (REFRESH ... CONCURRENTLY) y la API solo lee filas ya resumidas.
#
# En las dos vistas cuenta el INMUEBLE, no el anuncio: el mismo apartamento
# publicado en 2 portales vale una vez en la estadística.

# Días sin verse tras los que un anuncio deja de contar como oferta actual.
DIAS_VIGENCIA = 30


def upgrade():
    # /zonas/precio-m2 y /comparar: la oferta actual por barrio.
    op.execute(f"""
        CREATE MATERIALIZED VIEW mv_precio_m2_zona AS
        WITH vigentes AS (
            -- Un precio por inmueble: el del anuncio visto más recientemente.
            SELECT DISTINCT ON (a.inmueble_id)
                   a.inmueble_id, a.ubicacion_id, a.operacion,
                   a.tipo_inmueble_id, a.precio_m2
            FROM anuncios_raw a
            -- Relativo al último día cargado y no a hoy: si el scraping se
            -- detiene unos días, la vista sigue mostrando los últimos datos.
            WHERE a.last_seen >= (SELECT max(last_seen) FROM anuncios_raw)
                                 - {DIAS_VIGENCIA}
            ORDER BY a.inmueble_id, a.last_seen DESC, a.scraped_at DESC
        )
        SELECT v.ubicacion_id, u.ciudad, u.barrio, u.sector,
               v.operacion, v.tipo_inmueble_id, t.nombre AS tipo,
               count(*) AS inmuebles,
               round(avg(v.precio_m2)) AS precio_m2_promedio,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY v.precio_m2)
                   AS precio_m2_mediana,
               percentile_cont(0.25) WITHIN GROUP (ORDER BY v.precio_m2)
                   AS precio_m2_p25,
               percentile_cont(0.75) WITHIN GROUP (ORDER BY v.precio_m2)
                   AS precio_m2_p75
        FROM vigentes v
        JOIN dim_ubicacion u ON u.id = v.ubicacion_id
        JOIN dim_tipo_inmueble t ON t.id = v.tipo_inmueble_id
        GROUP BY v.ubicacion_id, u.ciudad, u.barrio, u.sector,
                 v.operacion, v.tipo_inmueble_id, t.nombre
    """)
    # REFRESH CONCURRENTLY exige un índice único; mientras refresca, la API
    # sigue leyendo la versión anterior sin bloquearse.
    op.execute('CREATE UNIQUE INDEX ux_mv_precio_m2_zona ON mv_precio_m2_zona '
               '(ubicacion_id, operacion, tipo_inmueble_id)')
    op.execute('CREATE INDEX ix_mv_precio_m2_zona_ciudad ON mv_precio_m2_zona '
               '(ciudad, operacion, tipo, barrio)')

    # /zonas/{barrio}/evolucion: serie mensual por barrio, desde el hecho.
    op.execute("""
        CREATE MATERIALIZED VIEW mv_evolucion_mensual AS
        WITH por_inmueble AS (
            -- Un valor por inmueble y mes: un anuncio visto 30 días seguidos
            -- no pesa 30 veces más que uno visto un solo día.
            SELECT h.ubicacion_id, h.operacion, h.tipo_inmueble_id,
                   h.inmueble_id, make_date(d.anio, d.mes, 1) AS mes,
                   avg(h.precio_m2) AS precio_m2
            FROM hecho_publicaciones h
            JOIN dim_tiempo d ON d.id = h.fecha_id
            GROUP BY h.ubicacion_id, h.operacion, h.tipo_inmueble_id,
                     h.inmueble_id, d.anio, d.mes
        )
        SELECT p.ubicacion_id, u.ciudad, u.barrio, p.operacion,
               p.tipo_inmueble_id, t.nombre AS tipo, p.mes,
               count(*) AS inmuebles,
               round(avg(p.precio_m2)) AS precio_m2_promedio,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY p.precio_m2)
                   AS precio_m2_mediana
        FROM por_inmueble p
        JOIN dim_ubicacion u ON u.id = p.ubicacion_id
        JOIN dim_tipo_inmueble t ON t.id = p.tipo_inmueble_id
        GROUP BY p.ubicacion_id, u.ciudad, u.barrio, p.operacion,
                 p.tipo_inmueble_id, t.nombre, p.mes
    """)
    op.execute(
        'CREATE UNIQUE INDEX ux_mv_evolucion_mensual ON mv_evolucion_mensual '
        '(ubicacion_id, operacion, tipo_inmueble_id, mes)')
    op.execute(
        'CREATE INDEX ix_mv_evolucion_mensual_barrio ON mv_evolucion_mensual '
        '(ciudad, barrio, operacion, tipo, mes)')

    # Por si los privilegios por defecto no cubren vistas materializadas.
    op.execute('GRANT SELECT ON mv_precio_m2_zona, mv_evolucion_mensual '
               'TO proptech_lectura')


def downgrade():
    op.execute('DROP MATERIALIZED VIEW mv_evolucion_mensual')
    op.execute('DROP MATERIALIZED VIEW mv_precio_m2_zona')
