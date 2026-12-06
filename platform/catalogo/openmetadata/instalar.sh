#!/usr/bin/env bash
# Perfil full: instala OpenMetadata (catálogo de datos, capítulo 16) con su quickstart oficial, en
# un proyecto Compose propio (atlantida-om), separado de la plataforma. Versión y suma SHA-256
# fijadas: si el fichero descargado no coincide, no se instala. Necesita Internet y unos 8 GB de
# RAM libres. Nunca lo ejecutan las pruebas ni CI.
set -euo pipefail
cd "$(dirname "$0")"
VERSION=2.0.4-release
SHA256=15b230540e673a37e55e22cb4ecfa48443ce93db7be0e8f2370097b1ee46e6e2
URL="https://raw.githubusercontent.com/open-metadata/OpenMetadata/${VERSION}/docker/docker-compose-quickstart/docker-compose-postgres.yml"
mkdir -p .om
if [ ! -f .om/docker-compose.yml ]; then
  curl -fsSL "$URL" -o .om/descargado.yml
  if ! echo "$SHA256  .om/descargado.yml" | sha256sum -c --quiet; then
    rm -f .om/descargado.yml
    echo "ERROR: el quickstart descargado no coincide con la suma fijada (¿otra versión?)." >&2
    exit 1
  fi
  # Como el resto de la plataforma, los puertos solo en 127.0.0.1 (el quickstart los abre a toda la
  # red), y la API sin devolver las claves de los servicios (la de bi_reader): el quickstart trae
  # MASK_PASSWORDS_API=false.
  sed -E -e 's/^(\s*-\s*)"([0-9]+):([0-9]+)"/\1"127.0.0.1:\2:\3"/' \
    -e 's/MASK_PASSWORDS_API:-false/MASK_PASSWORDS_API:-true/' \
    .om/descargado.yml > .om/docker-compose.yml
  rm -f .om/descargado.yml
fi
# También en una instalación anterior a este cambio (su .om/docker-compose.yml no se regenera).
MASK_PASSWORDS_API=true docker compose -p atlantida-om -f .om/docker-compose.yml up -d
for _ in $(seq 1 120); do
  curl -fsS http://127.0.0.1:8586/healthcheck >/dev/null 2>&1 && break
  sleep 5
done
curl -fsS http://127.0.0.1:8586/healthcheck >/dev/null || { echo "OpenMetadata no responde tras 10 min: docker compose -p atlantida-om logs openmetadata-server" >&2; exit 1; }
echo "OpenMetadata en http://localhost:8585 (admin@open-metadata.org / admin). Copia el token del bot de ingesta"
echo "(Settings → Bots → ingestion-bot) a OPENMETADATA_JWT en platform/.env, ejecuta make docs y make openmetadata-ingestar."
