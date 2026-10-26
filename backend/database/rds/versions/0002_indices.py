# pylint: disable=invalid-name  # nombres que exige Alembic
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

# Optimización 1: índices. Cada uno responde a una consulta concreta del
# pipeline (persistencia.py) o de la QueryAPI; sin ellos, Postgres recorre la
# tabla completa (Seq Scan) en cada anuncio que se carga o en cada consulta.
INDICES = {
    # DedupeAndPersist busca el edificio más cercano con una caja de
    # latitud/longitud antes de calcular la distancia exacta.
    'ix_edificios_coordenadas':
        'ON edificios (latitud, longitud)',
    # Candidatos a "mismo apartamento" dentro de un edificio. Parcial: los
    # inmuebles sin edificio nunca se buscan por aquí.
    'ix_inmuebles_edificio':
        'ON inmuebles (edificio_id, operacion, tipo_inmueble_id) '
        'WHERE edificio_id IS NOT NULL',
    # Anuncios de un inmueble (portales que ya lo publicaron y su precio).
    'ix_anuncios_raw_inmueble':
        'ON anuncios_raw (inmueble_id)',
    # Buscador de la API (/anuncios): filtra por zona, operación, tipo y
    # rango de precio.
    'ix_anuncios_raw_busqueda':
        'ON anuncios_raw (ubicacion_id, operacion, tipo_inmueble_id, precio)',
    # Anuncios vigentes (vistos hace poco) para las vistas de mercado.
    'ix_anuncios_raw_last_seen':
        'ON anuncios_raw (last_seen)',
    # Búsqueda difusa de direcciones (`%` y similarity() de pg_trgm). Un
    # B-tree no sirve para similitud de texto; GIN con trigramas sí.
    'ix_anuncios_raw_direccion_trgm':
        'ON anuncios_raw USING GIN (direccion_normalizada gin_trgm_ops)',
    # Series del hecho por zona: filtra por zona, operación y tipo, y
    # recorre las fechas en orden.
    'ix_hecho_zona_fecha':
        'ON hecho_publicaciones '
        '(ubicacion_id, operacion, tipo_inmueble_id, fecha_id)',
}


def upgrade():
    for nombre, definicion in INDICES.items():
        op.execute(f'CREATE INDEX {nombre} {definicion}')


def downgrade():
    for nombre in reversed(list(INDICES)):
        op.execute(f'DROP INDEX {nombre}')
