#!/usr/bin/env bash
# Prueba de humo del sensor alertas_kpi en el Dagster de verdad (CI, con SMOKE_DAGSTER=1): activa
# el sensor, lanza pipeline_diario por la cola y espera, con un límite, a que el daemon pida
# accion_pms y aparezcan en meta.alerta alertas nuevas (posteriores al arranque) con su acción
# simulada, sin ninguna fila nueva del reverse ETL en meta.accion_pms (el sensor simula salvo que
# .env ponga ACCION_ESCRIBIR_EN_PMS a 1). Las alertas son una por regla, ámbito y periodo: si ya
# estaban registradas (make alertas o make accion antes), el sensor no crea otras y la prueba lo
# dice. Al salir, también si falla, detiene solo el sensor de alertas y solo si no estaba activo
# antes; el reloj simulado y las planificaciones siguen como estaban. Nunca escribe en el PMS.
# Sin SMOKE_DAGSTER=1 no hace nada.
set -euo pipefail
cd "$(dirname "$0")/.."
fallo() { echo "FALLO: $1"; exit 1; }
if [ "${SMOKE_DAGSTER:-0}" != "1" ]; then
  echo "Sensor de alertas: omitido (SMOKE_DAGSTER=1 para probarlo)."
  exit 0
fi
set -a; . ./.env; set +a
if [ "${ACCION_ESCRIBIR_EN_PMS:-0}" = "1" ]; then
  fallo "con ACCION_ESCRIBIR_EN_PMS a 1 en .env el sensor escribiría en el PMS"
fi
# Salida de una orden con las claves de .env sustituidas (como smoke_h07.sh).
enmascarar() {
  local texto=$1 v
  for v in $(compgen -v | grep -E 'PASSWORD|SECRET|_KEY|SAL|TOKEN' || true); do
    [ -n "${!v:-}" ] && texto=${texto//"${!v}"/XXXXXXXXXX}
  done
  printf '%s\n' "$texto"
}
ro="-c default_transaction_read_only=on -c statement_timeout=60s"
# Consulta de solo lectura con tiempo acotado; si falla, su error (enmascarado) y un FALLO propio
# en stderr, y el llamador sale con «|| exit 1».
q() {
  local salida
  if ! salida=$(timeout 120 docker compose exec -T -e PGOPTIONS="$ro" dwh psql -U "$DWH_USER" -d "$DWH_DB" -tAXqc "$1" 2>&1); then
    enmascarar "$salida" >&2
    echo "FALLO: no se pudo consultar el almacén ($2)" >&2
    exit 1
  fi
  printf '%s' "$salida"
}
ws="-w /opt/dagster/home/workspace.yaml"
# shellcheck disable=SC2086
antes=$(timeout 120 docker compose exec -T dagster-codigo dagster sensor list $ws --name --running 2>/dev/null | tr -d '\r' | grep -cx alertas_kpi || true)
inicio=$(q "select now()" "hora de inicio") || exit 1
if [ "$antes" = 0 ]; then
  trap 'timeout 300 make -s orquestar-parar QUE=alertas >/dev/null || echo "AVISO: no se pudo detener el sensor de alertas (make orquestar-parar QUE=alertas)"' EXIT
fi
timeout 300 make -s orquestar-activar QUE=alertas || fallo "no se pudo activar el sensor alertas_kpi"
timeout 900 make -s orquestar JOB=pipeline_diario || fallo "pipeline_diario no terminó bien (make orquestar)"
# El sensor mira las corridas cada 30 s y accion_pms tarda unos segundos: hasta 5 minutos.
nuevas="select count(*) from meta.alerta where emitida_en >= '$inicio' and accion_id is not null and estado = 'accion_simulada'"
n=0
for _ in $(seq 1 60); do
  n=$(q "$nuevas" "alertas nuevas") || exit 1
  [ "$n" != 0 ] && break
  sleep 5
done
[ "$n" != 0 ] || fallo "el sensor alertas_kpi no registró alertas nuevas con acción en 5 minutos (¿ya estaban registradas para este periodo? docker compose logs dagster-daemon)"
escritas=$(q "select count(*) from meta.accion_pms where escrita_en >= '$inicio'" "auditoría del reverse ETL") || exit 1
[ "$escritas" = 0 ] || fallo "el sensor escribió en el PMS con la escritura desactivada"
echo "Sensor de alertas: $n alertas con acción simulada tras pipeline_diario; nada escrito en el PMS."
echo "OK prueba de humo: sensor de alertas"
