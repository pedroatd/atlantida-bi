# Imagen de la aplicación Dash (scorecard, what-if e informe): solo atlantida-def y atlantida-dash
# (sin dbt, Dagster ni IA: poca memoria). Lee el almacén con bi_reader. Contexto: la raíz del
# repositorio (ver .dockerignore). Si se añaden miembros al workspace, hay que copiar aquí su
# pyproject.toml y README.md (uv valida el lock con todos), cada uno en el bloque de su capa: la
# edición del alumnado llega por etapas y solo trae los miembros de las suyas.
FROM ghcr.io/astral-sh/uv:0.12.22 AS uv

FROM python:3.12.15-slim-trixie AS construccion
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY platform/definicion/pyproject.toml platform/definicion/README.md platform/definicion/
COPY platform/sources/pyproject.toml platform/sources/README.md platform/sources/
COPY platform/el/pyproject.toml platform/el/README.md platform/el/
COPY platform/dbt/pyproject.toml platform/dbt/README.md platform/dbt/
COPY platform/orchestration/pyproject.toml platform/orchestration/README.md platform/orchestration/
COPY platform/ai/pyproject.toml platform/ai/README.md platform/ai/
COPY platform/accion/pyproject.toml platform/accion/README.md platform/accion/
COPY platform/viz/dash/pyproject.toml platform/viz/dash/README.md platform/viz/dash/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package atlantida-dash --no-editable --no-install-workspace
COPY platform/definicion platform/definicion
COPY platform/viz/dash platform/viz/dash
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package atlantida-dash --no-editable

FROM python:3.12.15-slim-trixie
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 ATLANTIDA_PALETA=/opt/atlantida/paleta.json
RUN useradd --uid 10001 --create-home atlantida && mkdir -p /opt/atlantida
COPY --from=construccion /opt/venv /opt/venv
# La paleta viaja con la capa (copia de la del libro, que no sale en la edición del alumnado).
COPY platform/viz/dash/paleta.json /opt/atlantida/paleta.json
USER atlantida
EXPOSE 8050
CMD ["gunicorn", "--workers", "1", "--threads", "4", "--bind", "0.0.0.0:8050", "--timeout", "70", "atlantida_dash.app:server"]
ARG REV=desconocida
LABEL org.opencontainers.image.revision=$REV
