#!/usr/bin/env bash
# Prueba de humo de la IA: el modo se dice; con SMOKE_IA=1 (CI, tras make pipeline y make ia) las
# reseñas están clasificadas por el modelo oficial, su ficha está en meta y el KPI de aspectos en
# rojo del periodo base tiene valor.
set -euo pipefail
cd "$(dirname "$0")/.."
fallo() { echo "FALLO: $1"; exit 1; }
set -a; . ./.env; set +a
modo=$(docker compose exec -T dagster-codigo atlantida-ia modo 2>&1) || fallo "atlantida-ia modo: $modo"
echo "$modo" | grep -q '^Modo IA:' || fallo "la IA no dice su modo: $modo"
echo "$modo"
if [ "${SMOKE_IA:-0}" = "1" ]; then
  q() { docker compose exec -T dwh psql -U "$DWH_USER" -d "$DWH_DB" -tAXqc "$1"; }
  [ "$(q "select count(*) > 0 from ml.resena_sentimiento where modelo = (select modelo from meta.modelo_ia where oficial and tarea = 'resenas')")" = t ] \
    || fallo "no hay reseñas clasificadas (make pipeline)"
  [ "$(q "select count(*) = 1 from meta.modelo_ia where oficial and tarea = 'resenas'")" = t ] \
    || fallo "falta la ficha del modelo oficial en meta.modelo_ia"
  [ "$(q "select count(*) > 0 from ml.prevision_ocupacion")" = t ] || fallo "sin previsión (make ia)"
  base=$(q "select valor from marts_kpi.kpi_periodo where ambito = 'CADENA' and kpi = 'dias_max_aspecto_en_rojo' and periodo_id = (select valor from staging.def_parametro where clave = 'periodo_base')")
  [ -n "$base" ] || fallo "el KPI de aspectos en rojo del periodo base no tiene valor"
fi
echo "OK prueba de humo: IA"
