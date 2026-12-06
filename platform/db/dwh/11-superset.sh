#!/usr/bin/env bash
# Base de metadatos de Superset (usuarios, roles, paneles, consultas guardadas) en el servidor del
# DWH pero en su propia base: superset_meta no lee el almacén (Superset lee los marts con
# bi_reader) y los roles del almacén no ven esta base. Idempotente (make migrar). La contraseña se
# lee del entorno dentro de psql (\getenv): no aparece en la línea de órdenes.
set -euo pipefail
# Sin la contraseña (copia sin esa capa: la edición del alumnado llega por etapas), se salta;
# la edición completa siempre la tiene (make la añade a .env desde .env.example).
if [ -z "${SUPERSET_METADATOS_PASSWORD:-}" ]; then
  echo "Sin SUPERSET_METADATOS_PASSWORD en el entorno del contenedor dwh: se omite la base de metadatos de Superset (llega con la visualización)."
  exit 0
fi
psql -v ON_ERROR_STOP=1 -q -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv clave SUPERSET_METADATOS_PASSWORD
select 'create role superset_meta login'
  where not exists (select from pg_roles where rolname = 'superset_meta') \gexec
select format('alter role superset_meta with login nosuperuser nocreatedb nocreaterole noreplication password %L', :'clave') \gexec
select 'create database superset owner superset_meta'
  where not exists (select from pg_database where datname = 'superset') \gexec
revoke connect on database superset from public;
grant connect on database superset to superset_meta;
SQL
