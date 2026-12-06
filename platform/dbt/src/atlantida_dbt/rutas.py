"""Dónde está el proyecto dbt: DBT_PROJECT_DIR (imagen) o platform/dbt (instalación editable)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


def _proyecto() -> Path:
    if os.environ.get("DBT_PROJECT_DIR"):
        return Path(os.environ["DBT_PROJECT_DIR"])
    return Path(__file__).resolve().parents[2]


PROYECTO = _proyecto()


def ruta_target(entorno: Mapping[str, str] | None = None) -> Path:
    """El target/ de dbt de este proceso (manifest, run_results y semantic_manifest.json):
    DBT_TARGET_PATH (de `entorno`, si lo trae, o del proceso) o platform/dbt/target. Con uno
    propio por proceso, dos procesos no se pisan el semantic_manifest.json. Uno relativo se
    resuelve, como hace dbt, respecto del proyecto dbt (no del directorio actual)."""
    return PROYECTO / ({**os.environ, **(entorno or {})}.get("DBT_TARGET_PATH") or "target")


def estado_prod() -> Path:
    """Estado de la última construcción correcta en prod (manifest y run_results): lo usa
    --defer/--state en dev. DBT_ESTADO_PROD (volumen dbt-estado en Compose) o
    platform/dbt/estado/prod."""
    return Path(os.environ.get("DBT_ESTADO_PROD") or PROYECTO / "estado" / "prod")


def manifest_codigo() -> Path:
    """Manifest del código (dbt parse con el destino prod): lo leen Dagster (assets, checks y
    linaje) y el diccionario. DBT_MANIFEST_CODIGO (la imagen lo genera al construirse) o
    platform/dbt/estado/codigo."""
    return Path(os.environ.get("DBT_MANIFEST_CODIGO") or PROYECTO / "estado" / "codigo")
