#!/usr/bin/env bash
# Base de datos de Dagster (historial de ejecuciones, eventos, planificaciones y sensores) en el
# mismo servidor que el DWH pero en su propia base: el rol orquestador no lee el almacén y los
# roles del almacén no ven la base de Dagster. Idempotente (make migrar). La contraseña se lee del
# entorno dentro de psql (\getenv): no aparece en la línea de órdenes.
set -euo pipefail
# Sin la contraseña (copia sin esa capa: la edición del alumnado llega por etapas), se salta;
# la edición completa siempre la tiene (make la añade a .env desde .env.example).
if [ -z "${ORQUESTADOR_PASSWORD:-}" ]; then
  echo "Sin ORQUESTADOR_PASSWORD en el entorno del contenedor dwh: se omite la base de Dagster (llega con la orquestación)."
  exit 0
fi
psql -v ON_ERROR_STOP=1 -q -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv clave ORQUESTADOR_PASSWORD
select 'create role orquestador login'
  where not exists (select from pg_roles where rolname = 'orquestador') \gexec
select format('alter role orquestador with login nosuperuser nocreatedb nocreaterole noreplication password %L', :'clave') \gexec
select 'create database dagster owner orquestador'
  where not exists (select from pg_database where datname = 'dagster') \gexec
revoke connect on database dagster from public;
grant connect on database dagster to orquestador;
SQL
