#!/usr/bin/env bash
# Prueba de humo de la visualización: Superset aplicado, con cada usuario viendo solo sus paneles y
# cada dirección de hotel solo su hotel.
# Dash responde con los datos del almacén (leídos con bi_reader) y el what-if igual al scorecard
# sin cambios.
# Cierre del ciclo, con SMOKE_ACCION=1 (CI, tras make accion ESCRIBIR=1, make pipeline y make
# impacto): alguna alerta con acción, sus filas en el PMS, su llegada al almacén, la auditoría
# conciliada con el PMS y el impacto evaluado. Nunca concilia la auditoría (eso lo hace make
# accion-estado).
# Solo lee el PMS y el almacén, con esperas acotadas: nunca escribe en ellos.
set -euo pipefail
cd "$(dirname "$0")/.."
fallo() { echo "FALLO: $1"; exit 1; }
set -a; . ./.env; set +a
# Salida de una orden con las claves de .env sustituidas (por si algún mensaje las llevara).
enmascarar() {
  local texto=$1 v
  for v in $(compgen -v | grep -E 'PASSWORD|SECRET|_KEY|SAL|TOKEN' || true); do
    [ -n "${!v:-}" ] && texto=${texto//"${!v}"/XXXXXXXXXX}
  done
  printf '%s\n' "$texto"
}
if ! salida=$(timeout 900 ./scripts/aplicar_superset.sh --comprobar 2>&1); then
  enmascarar "$salida"
  fallo "Superset: paneles, usuarios o seguridad a nivel de fila (make superset)"
fi
layout=$(curl -fsS --max-time 30 "http://127.0.0.1:${DASH_PORT:-8050}/_dash-layout") \
  || fallo "Dash no responde en el puerto ${DASH_PORT:-8050}"
[[ "$layout" == *Scorecard* ]] || fallo "Dash responde sin el scorecard en el puerto ${DASH_PORT:-8050}"
timeout 300 docker compose exec -T dash python -m atlantida_dash.comprobar \
  || fallo "Dash no muestra los datos del almacén (make pipeline)"
que="visualización"
que="visualización y cierre del ciclo"
if [ "${SMOKE_ACCION:-0}" = "1" ]; then
  # Consultas de solo lectura con tiempo acotado (sesión read only y statement_timeout).
  ro="-c default_transaction_read_only=on -c statement_timeout=60s"
  q() { timeout 120 docker compose exec -T -e PGOPTIONS="$ro" dwh psql -U "$DWH_USER" -d "$DWH_DB" -tAXqc "$1"; }
  p() { timeout 120 docker compose exec -T -e PGOPTIONS="$ro" pms-db psql -U "$PMS_USER" -d "$PMS_DB" -tAXqc "$1"; }
  [ "$(q "select count(*) > 0 from meta.alerta where accion_id is not null")" = t ] \
    || fallo "ninguna alerta con acción (make alertas)"
  [ "$(p "select (select count(*) from rate_restriction where set_by like 'almacen:%') + (select count(*) from guest_flag where set_by like 'almacen:%') > 0")" = t ] \
    || fallo "el reverse ETL no escribió en el PMS (make accion ESCRIBIR=1)"
  [ "$(q "select (select count(*) from staging.stg_pms__restricciones_tarifa where fijada_por like 'almacen:%') + (select count(*) from staging.stg_pms__marcas_huesped where marcada_por like 'almacen:%') > 0")" = t ] \
    || fallo "la acción no llegó al almacén (make pipeline después de make accion)"
  # Auditoría a medias (un make accion cortado): se concilia con make accion-estado, no aquí.
  [ "$(q "select count(*) from meta.accion_pms where estado = 'pendiente'")" = 0 ] \
    || fallo "auditoría del reverse ETL sin conciliar (make accion-estado)"
  n_pms=$(p "select (select count(*) from rate_restriction where set_by like 'almacen:%') + (select count(*) from guest_flag where set_by like 'almacen:%')")
  n_meta=$(q "select count(*) from meta.accion_pms where operacion = 'insert' and estado = 'aplicada' and (tabla = 'rate_restriction' or revertida_en is null)")
  [ "$n_pms" = "$n_meta" ] || fallo "auditoría del reverse ETL incompleta ($n_pms filas en el PMS, $n_meta en meta.accion_pms)"
  [ "$(q "select count(*) > 0 from meta.accion_evaluacion")" = t ] || fallo "sin evaluación del impacto (make impacto)"
fi
echo "OK prueba de humo: $que"
