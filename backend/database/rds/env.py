import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import (
    create_engine,
    pool,
)

if context.config.config_file_name:
    fileConfig(context.config.config_file_name)

# La arma migrate.sh con las credenciales del secreto maestro.
DATABASE_URL = os.environ['DATABASE_URL']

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
