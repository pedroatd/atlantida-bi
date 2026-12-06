#!/usr/bin/env bash
# $compose son varias palabras a propósito.
# shellcheck disable=SC2086
# Ejecuta un servicio de roles del PMS (como pms-el-rol): un contenedor que crea o
# actualiza un rol y sale en un segundo. Lo usa make roles-pms (y con ella make up).
#   rol_pms.sh SERVICIO
# Docker Engine 29 puede perder la salida de un contenedor tan breve: su registro dice «ignoring
# duplicate container exit event … state=running», el contenedor queda «Up» sin procesos y
# docker compose run espera para siempre. Si no termina en ROL_LIMITE_SEGUNDOS (60), por eso o
# porque espera un bloqueo de otra sesión (una carga en curso), se retira ese contenedor y se
# repite una vez: el guion del rol es idempotente. Sin «timeout», que macOS no trae.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
compose="${COMPOSE:-docker compose}"
servicio="${1:?uso: rol_pms.sh SERVICIO}"
limite="${ROL_LIMITE_SEGUNDOS:-60}"
for intento in 1 2; do
  $compose --progress quiet run --rm -T "$servicio" </dev/null &
  pid=$!
  decimas=0
  while kill -0 "$pid" 2>/dev/null && [ "$decimas" -lt $((limite * 10)) ]; do
    sleep 0.1
    decimas=$((decimas + 1))
  done
  if ! kill -0 "$pid" 2>/dev/null; then
    wait "$pid"
    exit $?
  fi
  echo "AVISO: $servicio no ha terminado en ${limite} s (o Docker no registró su salida, o espera un bloqueo del PMS): retiro su contenedor y lo repito." >&2
  ids=$($compose ps -a -q "$servicio" 2>/dev/null)
  if [ -n "$ids" ]; then docker rm -f $ids >/dev/null 2>&1; fi
  kill "$pid" 2>/dev/null
  wait "$pid" 2>/dev/null
  [ "$intento" -eq 1 ] || break
done
echo "ERROR: $servicio no ha terminado tras dos intentos de ${limite} s. Si hay una carga en marcha (make el, make orquestar), espera a que acabe y repite la orden; si no, reinicia Docker y repítela." >&2
exit 1
