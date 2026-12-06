#!/usr/bin/env bash
# Prueba de humo de la orquestación: la interfaz de Dagster responde y ha cargado el código.
# SMOKE_DAGSTER=1 (CI, tras make orquestar) exige además una corrida correcta de pipeline_diario.
set -euo pipefail
cd "$(dirname "$0")/.."
fallo() { echo "FALLO: $1"; exit 1; }
salida=$(docker compose exec -T dagster-codigo atlantida-orq salud 2>&1) \
  || fallo "la interfaz de Dagster no responde o no ha cargado el código: $salida"
echo "$salida"
if [ "${SMOKE_DAGSTER:-0}" = "1" ]; then
  salida=$(docker compose exec -T dagster-codigo atlantida-orq salud --exigir-ejecucion pipeline_diario 2>&1) \
    || fallo "la última corrida de pipeline_diario no fue correcta o Dagster no responde (make orquestar): $salida"
  echo "$salida"
fi
echo "OK prueba de humo: orquestación"
