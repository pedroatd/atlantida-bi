#!/bin/sh
# Rol del reverse ETL (capítulos 13 y 16): el almacén devuelve al PMS solo marcas de huésped
# (guest_flag) y reglas comerciales (rate_restriction). Mínimo privilegio: lee lo justo para
# resolver claves y el reloj; inserta y actualiza esas dos tablas; borra solo en guest_flag (para
# revertir una marca VIP); y la seguridad a nivel de fila del PMS le impide tocar filas que no
# escribió él (set_by debe empezar por «almacen:»). Las tablas las crea la siembra: este guion se
# ejecuta después (make up, make seed y make reseed; servicio pms-reverse-rol). Idempotente.
# Variables: PG* (conexión como propietario del PMS), PMS_REVERSE_USER y PMS_REVERSE_PASSWORD.
set -eu
if [ -z "${PMS_REVERSE_USER:-}" ]; then
  echo "AVISO: PMS_REVERSE_USER vacío: el reverse ETL no podrá escribir en el PMS."
  exit 0
fi
if [ "$PMS_REVERSE_USER" = "${PGUSER:-}" ]; then
  echo "PMS_REVERSE_USER no puede ser el propietario del PMS ($PGUSER)." >&2
  exit 1
fi
if [ -z "${PMS_REVERSE_PASSWORD:-}" ]; then
  echo "Falta PMS_REVERSE_PASSWORD para el rol $PMS_REVERSE_USER." >&2
  exit 1
fi
# La contraseña se lee del entorno dentro de psql (\getenv): no aparece en la línea de órdenes.
# Una sola transacción: al rehacer las políticas, ningún lector ve las tablas sin la de lectura
# (una carga que leyera guest_flag vacía la vaciaría también en el almacén).
psql -v ON_ERROR_STOP=1 -q -X --single-transaction <<'SQL'
set client_min_messages = warning;  -- sin «no existe, se omite» al rehacer las políticas
\getenv usuario PMS_REVERSE_USER
\getenv clave PMS_REVERSE_PASSWORD
select format('create role %I login', :'usuario')
  where not exists (select from pg_roles where rolname = :'usuario') \gexec
select format('alter role %I with login nosuperuser nocreatedb nocreaterole noreplication '
              'nobypassrls password %L', :'usuario', :'clave') \gexec
select format('alter role %I set statement_timeout = %L', :'usuario', '30s') \gexec
select format('alter role %I set idle_in_transaction_session_timeout = %L', :'usuario', '5min') \gexec
select format('grant connect on database %I to %I', current_database(), :'usuario') \gexec
select format('grant usage on schema public to %I', :'usuario') \gexec
select format('grant select on public.hotel, public.channel to %I', :'usuario')
  where to_regclass('public.hotel') is not null \gexec
select format('grant select, insert, update on public.guest_flag, public.rate_restriction to %I', :'usuario')
  where to_regclass('public.guest_flag') is not null \gexec
select format('grant delete on public.guest_flag to %I', :'usuario')
  where to_regclass('public.guest_flag') is not null \gexec
select format('grant usage on schema sim to %I', :'usuario') where to_regnamespace('sim') is not null \gexec
select format('grant select on sim.reloj to %I', :'usuario') where to_regclass('sim.reloj') is not null \gexec
-- Seguridad a nivel de fila (row level security) en las dos tablas del reverse ETL. El propietario
-- (el simulador) no está sujeto a ella; los lectores (pms_el, pms_api) ven todo.
select format('alter table public.%I enable row level security', t)
  from unnest(array['guest_flag', 'rate_restriction']) as t where to_regclass('public.' || t) is not null \gexec
select format('drop policy if exists %I on public.%I', p, t)
  from unnest(array['guest_flag', 'rate_restriction']) as t,
       unnest(array['lectura', 'almacen_alta', 'almacen_cambio', 'almacen_baja']) as p
 where to_regclass('public.' || t) is not null \gexec
select format('create policy lectura on public.%I for select using (true)', t)
  from unnest(array['guest_flag', 'rate_restriction']) as t where to_regclass('public.' || t) is not null \gexec
select format('create policy almacen_alta on public.%I for insert to %I with check (set_by like %L)', t, :'usuario', 'almacen:%')
  from unnest(array['guest_flag', 'rate_restriction']) as t where to_regclass('public.' || t) is not null \gexec
select format('create policy almacen_cambio on public.%I for update to %I using (set_by like %L) with check (set_by like %L)', t, :'usuario', 'almacen:%', 'almacen:%')
  from unnest(array['guest_flag', 'rate_restriction']) as t where to_regclass('public.' || t) is not null \gexec
select format('create policy almacen_baja on public.guest_flag for delete to %I using (set_by like %L)', :'usuario', 'almacen:%')
  where to_regclass('public.guest_flag') is not null \gexec
SQL
echo "Rol $PMS_REVERSE_USER listo para el reverse ETL (guest_flag y rate_restriction, con RLS)."
