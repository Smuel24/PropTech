#!/bin/bash
# Aplica (o revierte) las migraciones de Alembic contra RDS PostgreSQL.
# Alembic registra en la tabla alembic_version lo ya aplicado, así que correrlo
# de nuevo es seguro: solo aplica lo pendiente.
#
# Se corre dentro del devcontainer de backend:
#   cd /app/backend && ./database/rds/migrate.sh                    # aplica todo lo pendiente
#   cd /app/backend && ./database/rds/migrate.sh --downgrade        # revierte TODO
#   cd /app/backend && ./database/rds/migrate.sh --downgrade 0002   # revierte hasta dejar la 0002
set -euo pipefail

EXEC_PATH=$(dirname "$(readlink -f "$0")")

ACCION=(upgrade head)
if [ "${1:-}" == '-d' ] || [ "${1:-}" == '--downgrade' ]; then
  ACCION=(downgrade "${2:-base}")
fi

leer_secreto() {
  aws secretsmanager get-secret-value --secret-id "$1" \
    --query SecretString --output text
}

MAESTRO=$(leer_secreto "/${DEPLOY_APP}-rds/MasterCredentials")
DB_HOST=$(echo "$MAESTRO" | jq -r '.host')
DB_PORT=$(echo "$MAESTRO" | jq -r '.port')
DB_NAME=$(echo "$MAESTRO" | jq -r '.dbname // "proptech"')
DB_USER=$(echo "$MAESTRO" | jq -r '.username')
DB_PASSWORD=$(echo "$MAESTRO" | jq -r '.password' | tr -d '\n' | jq -sRr @uri)

export DATABASE_URL="postgresql://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}?sslmode=require"

alembic -c "$EXEC_PATH/alembic.ini" "${ACCION[@]}"
alembic -c "$EXEC_PATH/alembic.ini" current

# El rol de solo lectura se crea NOLOGIN en la migración 0001. Aquí se le
# activa el login con la contraseña de su secreto (nunca queda en el repo).
if [ "${ACCION[0]}" == 'upgrade' ]; then
  LECTURA=$(leer_secreto "/${DEPLOY_APP}-rds/ReadOnlyCredentials")
  LECTURA_USER=$(echo "$LECTURA" | jq -r '.username') \
  LECTURA_PASSWORD=$(echo "$LECTURA" | jq -r '.password') \
  python3 - <<'EOF'
import os

import psycopg2
from psycopg2 import sql

with psycopg2.connect(os.environ['DATABASE_URL']) as conexion:
    with conexion.cursor() as cursor:
        cursor.execute(
            sql.SQL('ALTER ROLE {} LOGIN PASSWORD %s').format(
                sql.Identifier(os.environ['LECTURA_USER'])),
            (os.environ['LECTURA_PASSWORD'], ))
print(f"Rol {os.environ['LECTURA_USER']}: login activado.")
EOF
fi
