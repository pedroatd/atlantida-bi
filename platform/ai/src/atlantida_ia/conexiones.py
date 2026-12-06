"""Conexiones al DWH con los roles que usa la IA (contrato C4): ml_writer escribe en ml y en
meta.modelo_ia y lee staging.stg_pms__resenas y los marts; bi_reader solo lee (capa semántica)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from atlantida_el.config import url_dwh_como


def url_ml_writer(entorno: Mapping[str, str] = os.environ) -> str:
    return url_dwh_como(
        entorno.get("ML_WRITER_USER", "ml_writer"), entorno.get("ML_WRITER_PASSWORD", ""), entorno
    )


def url_lector(entorno: Mapping[str, str] = os.environ) -> str:
    return url_dwh_como(
        entorno.get("BI_READER_USER", "bi_reader"), entorno.get("BI_READER_PASSWORD", ""), entorno
    )
