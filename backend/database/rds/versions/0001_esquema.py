# pylint: disable=invalid-name  # nombres que exige Alembic
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # pg_trgm: similitud de textos (direcciones) para la deduplicación.
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')

    # Distancia en metros entre dos coordenadas (haversine). IMMUTABLE:
    # mismo resultado para los mismos argumentos, Postgres puede optimizarla.
    # Sin PostGIS por ahora: basta para agrupar anuncios en edificios.
    op.execute("""
        CREATE FUNCTION distancia_m(lat1 DOUBLE PRECISION,
                                    lon1 DOUBLE PRECISION,
                                    lat2 DOUBLE PRECISION,
                                    lon2 DOUBLE PRECISION)
        RETURNS DOUBLE PRECISION
        LANGUAGE sql IMMUTABLE PARALLEL SAFE
        AS $$
            SELECT 2 * 6371000 * asin(least(1, sqrt(
                power(sin(radians(lat2 - lat1) / 2), 2)
                + cos(radians(lat1)) * cos(radians(lat2))
                  * power(sin(radians(lon2 - lon1) / 2), 2))))
        $$
    """)

    # --- Dimensiones ---------------------------------------------------------
    op.execute("""
        CREATE TABLE dim_tipo_inmueble (
            id SMALLSERIAL PRIMARY KEY,
            nombre TEXT NOT NULL UNIQUE
        )
    """)
    # Los mismos tipos del catálogo de src/common/limpieza.py.
    op.execute("""
        INSERT INTO dim_tipo_inmueble (nombre)
        VALUES ('apartamento'), ('apartaestudio'), ('casa'), ('casa campestre')
    """)

    # Barrio vacío como '' y no NULL: NULL no cuenta para el UNIQUE.
    op.execute("""
        CREATE TABLE dim_ubicacion (
            id SERIAL PRIMARY KEY,
            ciudad TEXT NOT NULL,
            barrio TEXT NOT NULL DEFAULT '',
            sector TEXT NOT NULL DEFAULT '',
            UNIQUE (ciudad, barrio)
        )
    """)

    # Id en formato yyyymmdd (20261025): legible y se calcula sin consultar.
    op.execute("""
        CREATE TABLE dim_tiempo (
            id INTEGER PRIMARY KEY,
            fecha DATE NOT NULL UNIQUE,
            dia SMALLINT NOT NULL,
            mes SMALLINT NOT NULL,
            trimestre SMALLINT NOT NULL,
            anio SMALLINT NOT NULL,
            dia_semana SMALLINT NOT NULL  -- ISO: 1 = lunes, 7 = domingo
        )
    """)
    op.execute("""
        INSERT INTO dim_tiempo
        SELECT to_char(d, 'YYYYMMDD')::INTEGER, d,
               extract(DAY FROM d), extract(MONTH FROM d),
               extract(QUARTER FROM d), extract(YEAR FROM d),
               extract(ISODOW FROM d)
        FROM generate_series(DATE '2026-01-01', DATE '2030-12-31',
                             INTERVAL '1 day') AS g(dia),
             LATERAL (SELECT g.dia::DATE AS d) AS f
    """)

    # --- Entidades -----------------------------------------------------------
    # Anuncios con coordenadas exactas a menos de 30 m del mismo punto.
    op.execute("""
        CREATE TABLE edificios (
            id BIGSERIAL PRIMARY KEY,
            latitud DOUBLE PRECISION NOT NULL,
            longitud DOUBLE PRECISION NOT NULL,
            ubicacion_id INTEGER NOT NULL REFERENCES dim_ubicacion (id),
            direccion TEXT,
            creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # El inmueble físico: uno o varios anuncios (de distintos portales) que
    # la deduplicación considera el mismo apartamento o casa.
    op.execute("""
        CREATE TABLE inmuebles (
            id BIGSERIAL PRIMARY KEY,
            edificio_id BIGINT REFERENCES edificios (id),
            tipo_inmueble_id SMALLINT NOT NULL
                REFERENCES dim_tipo_inmueble (id),
            operacion TEXT NOT NULL
                CHECK (operacion IN ('venta', 'arriendo')),
            ubicacion_id INTEGER NOT NULL REFERENCES dim_ubicacion (id),
            area_m2 NUMERIC(10, 2) NOT NULL,
            habitaciones SMALLINT,
            banos SMALLINT,
            es_nuevo BOOLEAN NOT NULL DEFAULT FALSE,
            creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # Último estado de cada anuncio, con el crudo en JSONB. La operación va
    # en la llave: un anuncio "Venta y Arriendo" sale en las dos búsquedas.
    op.execute("""
        CREATE TABLE anuncios_raw (
            id BIGSERIAL PRIMARY KEY,
            portal TEXT NOT NULL,
            listing_id TEXT NOT NULL,
            operacion TEXT NOT NULL
                CHECK (operacion IN ('venta', 'arriendo')),
            inmueble_id BIGINT NOT NULL REFERENCES inmuebles (id),
            url TEXT,
            imagen_url TEXT,
            titulo TEXT,
            tipo_inmueble_id SMALLINT NOT NULL
                REFERENCES dim_tipo_inmueble (id),
            ubicacion_id INTEGER NOT NULL REFERENCES dim_ubicacion (id),
            precio BIGINT NOT NULL,
            administracion BIGINT,
            area_m2 NUMERIC(10, 2) NOT NULL,
            precio_m2 BIGINT NOT NULL,
            habitaciones SMALLINT,
            banos SMALLINT,
            garajes SMALLINT,
            estrato SMALLINT,
            latitud DOUBLE PRECISION,
            longitud DOUBLE PRECISION,
            coordenadas_aproximadas BOOLEAN,
            direccion TEXT,
            direccion_normalizada TEXT,
            es_nuevo BOOLEAN,
            publicado_en DATE,
            payload JSONB NOT NULL,
            first_seen DATE NOT NULL,
            last_seen DATE NOT NULL,
            scraped_at TIMESTAMPTZ NOT NULL,
            UNIQUE (portal, listing_id, operacion)
        )
    """)

    # --- Hecho ---------------------------------------------------------------
    # Grano: un snapshot por anuncio por día observado. Las columnas de
    # dimensión se copian para que las consultas de la API no hagan joins
    # con anuncios_raw.
    op.execute("""
        CREATE TABLE hecho_publicaciones (
            anuncio_id BIGINT NOT NULL REFERENCES anuncios_raw (id),
            fecha_id INTEGER NOT NULL REFERENCES dim_tiempo (id),
            inmueble_id BIGINT NOT NULL REFERENCES inmuebles (id),
            ubicacion_id INTEGER NOT NULL REFERENCES dim_ubicacion (id),
            tipo_inmueble_id SMALLINT NOT NULL
                REFERENCES dim_tipo_inmueble (id),
            operacion TEXT NOT NULL,
            portal TEXT NOT NULL,
            precio BIGINT NOT NULL,
            area_m2 NUMERIC(10, 2) NOT NULL,
            precio_m2 BIGINT NOT NULL,
            PRIMARY KEY (anuncio_id, fecha_id)
        )
    """)

    # --- Rol de solo lectura (QueryAPI) --------------------------------------
    # NOLOGIN y sin contraseña: migrate.sh le pone la del secreto
    # ReadOnlyCredentials al aplicar, así no queda en el repo.
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles
                           WHERE rolname = 'proptech_lectura') THEN
                CREATE ROLE proptech_lectura NOLOGIN;
            END IF;
        END
        $$
    """)
    op.execute('GRANT USAGE ON SCHEMA public TO proptech_lectura')
    op.execute(
        'GRANT SELECT ON ALL TABLES IN SCHEMA public TO proptech_lectura')
    # Tablas y vistas que creen migraciones futuras también quedan legibles.
    op.execute('ALTER DEFAULT PRIVILEGES IN SCHEMA public '
               'GRANT SELECT ON TABLES TO proptech_lectura')


def downgrade():
    op.execute('ALTER DEFAULT PRIVILEGES IN SCHEMA public '
               'REVOKE SELECT ON TABLES FROM proptech_lectura')
    op.execute(
        'REVOKE SELECT ON ALL TABLES IN SCHEMA public FROM proptech_lectura')
    op.execute('REVOKE USAGE ON SCHEMA public FROM proptech_lectura')
    op.execute('DROP ROLE IF EXISTS proptech_lectura')
    op.execute('DROP TABLE hecho_publicaciones')
    op.execute('DROP TABLE anuncios_raw')
    op.execute('DROP TABLE inmuebles')
    op.execute('DROP TABLE edificios')
    op.execute('DROP TABLE dim_tiempo')
    op.execute('DROP TABLE dim_ubicacion')
    op.execute('DROP TABLE dim_tipo_inmueble')
    op.execute('DROP FUNCTION distancia_m')
    op.execute('DROP EXTENSION IF EXISTS pg_trgm')
