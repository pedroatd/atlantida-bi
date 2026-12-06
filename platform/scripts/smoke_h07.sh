#!/usr/bin/env bash
# Prueba de humo de la visualización: Superset aplicado, con cada usuario viendo solo sus paneles y
# cada dirección de hotel solo su hotel.
# Dash responde con los datos del almacén (leídos con bi_reader) y el what-if igual al scorecard
# sin cambios.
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
echo "OK prueba de humo: $que"
