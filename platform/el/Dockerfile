# Imagen de las cargas, del almacén, de la IA, del cierre del ciclo y de la orquestación (dlt +
# dbt + MetricFlow + atlantida-ia + atlantida-accion, con las alertas, el reverse ETL y el
# impacto, + Dagster, y el simulador para make historico). La usan el servicio elt (órdenes únicas:
# make pipeline, make accion…) y los tres servicios de Dagster (código, interfaz y daemon). Contexto de
# construcción: la raíz del repositorio (ver .dockerignore). En ejecución no usa la red salvo el
# LLM que se configure (Ollama o, con LLM_PROVIDER, la API externa): sin paquetes de dbt que
# descargar, sin extensiones de DuckDB y sin telemetría. El modelo clásico de reseñas se entrena
# la primera vez y se guarda en /datos/modelos (volumen ia-modelos).
FROM ghcr.io/astral-sh/uv:0.12.22 AS uv

FROM python:3.12.15-slim-trixie AS construccion
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
# 1) Dependencias de terceros (capa que solo cambia con uv.lock).
COPY pyproject.toml uv.lock ./
COPY platform/definicion/pyproject.toml platform/definicion/README.md platform/definicion/
COPY platform/sources/pyproject.toml platform/sources/README.md platform/sources/
COPY platform/el/pyproject.toml platform/el/README.md platform/el/
COPY platform/dbt/pyproject.toml platform/dbt/README.md platform/dbt/
COPY platform/orchestration/pyproject.toml platform/orchestration/README.md platform/orchestration/
COPY platform/ai/pyproject.toml platform/ai/README.md platform/ai/
COPY platform/accion/pyproject.toml platform/accion/README.md platform/accion/
COPY platform/viz/dash/pyproject.toml platform/viz/dash/README.md platform/viz/dash/
# Paquete que se instala con sus dependencias: el de Dagster, que arrastra todos los demás, o, en
# una copia sin orquestación (la edición del alumnado llega por etapas), el más alto de los que
# tiene: el de dbt (que arrastra el de las cargas) o, sin dbt, el de las cargas. Cada ARG de un
# bloque, después, sustituye al anterior.
ARG PAQUETE=atlantida-el
ARG PAQUETE=atlantida-dbt
ARG PAQUETE=atlantida-orq
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package "$PAQUETE" --no-editable --no-install-workspace
# 2) Paquetes del proyecto (instalación no editable).
COPY platform/definicion platform/definicion
COPY platform/sources platform/sources
COPY platform/el platform/el
# Solo el código del paquete: los modelos, macros, semillas… van a la imagen final (abajo), así que
# editar un modelo no invalida esta capa ni la instalación de los paquetes.
COPY platform/dbt/src platform/dbt/src
COPY platform/orchestration platform/orchestration
COPY platform/ai platform/ai
COPY platform/accion platform/accion
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package "$PAQUETE" --no-editable

FROM python:3.12.15-slim-trixie
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 \
    DBT_PROJECT_DIR=/opt/atlantida/dbt DBT_PROFILES_DIR=/opt/atlantida/dbt \
    DBT_MANIFEST_CODIGO=/opt/atlantida/manifest DBT_ESTADO_PROD=/datos/estado/prod \
    LAKEHOUSE_DIR=/datos/lakehouse DAGSTER_HOME=/opt/dagster/home DAGSTER_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1 RUNTIME__DLTHUB_TELEMETRY=false EL_DIR_DLT=/tmp/atlantida-dlt
RUN useradd --uid 10001 --create-home atlantida \
    && mkdir -p /datos/mercado /datos/historia /datos/lakehouse /datos/estado /datos/modelos \
       /opt/atlantida/dbt /opt/atlantida/manifest /opt/dagster/home /opt/dagster/datos \
    && chown -R atlantida /datos /opt/atlantida /opt/dagster
COPY --from=construccion /opt/venv /opt/venv
# El proyecto dbt (modelos, macros, semillas, snapshots y pruebas) con permiso de escritura para
# target/ y logs/.
COPY --chown=atlantida platform/dbt/dbt_project.yml platform/dbt/profiles.yml /opt/atlantida/dbt/
COPY --chown=atlantida platform/dbt/models /opt/atlantida/dbt/models
COPY --chown=atlantida platform/dbt/macros /opt/atlantida/dbt/macros
COPY --chown=atlantida platform/dbt/seeds /opt/atlantida/dbt/seeds
COPY --chown=atlantida platform/dbt/snapshots /opt/atlantida/dbt/snapshots
COPY --chown=atlantida platform/dbt/pruebas /opt/atlantida/dbt/pruebas
COPY --chown=atlantida platform/dbt/perfiles /opt/atlantida/dbt/perfiles
# Configuración de la instancia de Dagster (solo lectura).
COPY --chown=atlantida platform/orchestration/dagster.yaml platform/orchestration/workspace.yaml /opt/dagster/home/
# La capa del ciclo de acciones (sin sus pruebas: .dockerignore), con las reglas propias del
# laboratorio L11 si las hay: make alertas, make alertas-historial y Dagster las leen por
# ALERTAS_PROPIAS (sin el fichero, solo las de atlantida.yml).
COPY --chown=atlantida platform/accion/ /opt/atlantida/accion/
ENV ALERTAS_PROPIAS=/opt/atlantida/accion/alertas_propias.yml
USER atlantida
WORKDIR /opt/atlantida/dbt
# Manifest del código (dbt parse, sin base de datos ni secretos): lo leen Dagster (assets, checks y
# linaje) y el diccionario. El estado de prod para dev (--defer) es otro: lo deja cada construcción
# en prod en el volumen dbt-estado (/datos/estado/prod).
RUN atlantida-dbt manifest
ARG REV=desconocida
LABEL org.opencontainers.image.revision=$REV
