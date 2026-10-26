import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import (
    create_engine,
    make_url,
    pool,
)

if context.config.config_file_name:
    fileConfig(context.config.config_file_name)

# La arma migrate.sh con las credenciales del secreto maestro. El driver va
# explícito: desde SQLAlchemy 2.1, "postgresql://" usa psycopg 3, y la capa
# Postgresql trae psycopg2.
DATABASE_URL = make_url(
    os.environ['DATABASE_URL']).set(drivername='postgresql+psycopg2')

if context.is_offline_mode():
    # `alembic upgrade head --sql`: imprime el SQL sin conectarse.
    context.configure(url=DATABASE_URL, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(DATABASE_URL, poolclass=pool.NullPool)
    with engine.connect() as connection:
        # Una transacción por migración: si una falla, las anteriores quedan
        # aplicadas y registradas en alembic_version.
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
