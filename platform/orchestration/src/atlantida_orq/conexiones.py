"""Conexiones al DWH con cada rol (contrato C4) y el manifest de dbt de prod."""

from __future__ import annotations

from pathlib import Path

from atlantida_dbt.rutas import manifest_codigo
from atlantida_el.config import url_dwh_como  # noqa: F401 (reexportada)


def ruta_manifest() -> Path:
    ruta = manifest_codigo() / "manifest.json"
    if not ruta.is_file():
        raise FileNotFoundError(
            f"No hay manifest de dbt del código en {ruta}: ejecuta `uv run atlantida-dbt manifest` "
            "(la imagen lo genera al construirse)."
        )
    return ruta
