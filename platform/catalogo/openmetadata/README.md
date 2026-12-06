# Catálogo de datos con OpenMetadata (perfil full)

OpenMetadata es el catálogo de datos del capítulo 16: reúne descripciones, propietarios, pruebas
de calidad y linaje de las tablas del almacén. Aquí se instala con su *quickstart* oficial (versión
2.0.4) en un proyecto Compose aparte (`atlantida-om`), con los puertos solo en `127.0.0.1`.

No forma parte del perfil `lite` ni de la integración continua. Necesita Internet y unos 8 GB de
RAM libres.

## Pasos

1. `make openmetadata-instalar` descarga el quickstart, comprueba su suma SHA-256 y lo arranca
   (tarda unos minutos). La interfaz queda en http://localhost:8585.
2. En la interfaz: Settings → Bots → `ingestion-bot`; copia su token a `OPENMETADATA_JWT` en
   `platform/.env`.
3. `make docs` genera la documentación de dbt y su catálogo (`catalog.json`).
4. `make openmetadata-ingestar` lanza los dos flujos de `ingesta_dwh.yml` e `ingesta_dbt.yml`.

## Qué verás

Los esquemas `marts_*` y `ml`, con las descripciones, las pruebas y el linaje de dbt. No aparece
`raw_*` (contiene datos personales) ni las capas intermedias: la ingesta usa el rol de los
paneles, `bi_reader`.

## Seguridad y versiones

- Los puertos del quickstart solo escuchan en `127.0.0.1`. Uno de ellos es el 5432 (su PostgreSQL):
  si ya tienes un PostgreSQL en el equipo en ese puerto, detenlo antes de instalar.
- La API no devuelve las claves de los servicios conectados (`MASK_PASSWORDS_API=true`; el quickstart
  trae `false`). El usuario `admin`/`admin` es el de ejemplo: no expongas OpenMetadata fuera de tu equipo.
- El quickstart va fijado por su suma SHA-256, pero sus imágenes (y la de ingesta del `Makefile`) se fijan
  por etiqueta (`2.0.4`), no por *digest*: si el proveedor volviera a publicar esa etiqueta, se descargaría
  otra imagen. Para fijarlas del todo, sustituye la etiqueta por su `@sha256:…`.

## Quitarlo

`make openmetadata-quitar` lo detiene y conserva sus datos. Para borrarlos también:
`docker compose -p atlantida-om -f platform/catalogo/openmetadata/.om/docker-compose.yml down -v`.
