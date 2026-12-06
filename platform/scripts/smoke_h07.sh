#!/usr/bin/env bash
# Prueba de humo de la visualización: Superset aplicado, con cada usuario viendo solo sus paneles y
# cada dirección de hotel solo su hotel.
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
que="visualización"
echo "OK prueba de humo: $que"
