#!/bin/sh
# Arranque del servicio superset: migra los metadatos, crea los permisos y arranca gunicorn.
# Idempotente: se ejecuta en cada arranque. El administrador lo crea (o le repone la contraseña
# de .env) aplicar.py, que es lo único que recibe las contraseñas (scripts/aplicar_superset.sh):
# aquí no hay ninguna, ni en el entorno ni en los argumentos.
set -eu
# Sin clave secreta no arranca (falla cerrado): nunca firma sesiones con una clave vacía (p. ej.
# docker compose up con un .env anterior, sin pasar por make).
: "${SUPERSET_SECRET_KEY:?Falta SUPERSET_SECRET_KEY: ejecuta make up (la genera en .env)}"
superset db upgrade
superset init
exec /app/docker/entrypoints/run-server.sh
