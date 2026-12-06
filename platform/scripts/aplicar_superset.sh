#!/usr/bin/env bash
# aplicar.py en el contenedor superset (make superset, el humo y la CI) con las contraseñas de
# Superset —la del administrador y una por usuario— solo en el entorno de esa orden: el servicio
# superset no las tiene (docker inspect) y nunca van en un argumento (ps, docker top). Se pasan
# por nombre («exec -e NOMBRE»: docker compose toma el valor de este entorno). Los argumentos van
# a aplicar.py (--comprobar, --medir, --probar-informes…).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Falta platform/.env: ejecuta make up (lo crea y genera las claves)." >&2; exit 1; }
set -a; . ./.env; set +a
args=()
for n in $(grep -oE '^SUPERSET_[A-Z0-9_]+_PASSWORD=' .env | sed 's/=$//' | sort -u); do
  # la de los metadatos ya la tiene el servicio (la necesita el servidor web)
  [ "$n" = SUPERSET_METADATOS_PASSWORD ] || args+=(-e "$n")
done
# Huella del paneles.yml de tu copia (con tu paneles_propios.yml, si lo hay, tras un byte nulo;
# como aplicar.huella_de_paneles): si el contenedor no lo ve (creado antes del montaje),
# aplicar.py lo dice y no aplica nada.
if [ -f viz/superset/paneles_propios.yml ]; then
  ATLANTIDA_PANELES_SHA256=$( { cat viz/superset/paneles.yml; printf '\0'; cat viz/superset/paneles_propios.yml; } | sha256sum | cut -c1-64)
else
  ATLANTIDA_PANELES_SHA256=$(sha256sum viz/superset/paneles.yml | cut -c1-64)
fi
export ATLANTIDA_PANELES_SHA256
args+=(-e ATLANTIDA_PANELES_SHA256)
# shellcheck disable=SC2086  # COMPOSE es una orden con sus opciones (make: docker compose --profile …)
exec ${COMPOSE:-docker compose} exec -T "${args[@]}" superset python /app/atlantida/aplicar.py "$@"
