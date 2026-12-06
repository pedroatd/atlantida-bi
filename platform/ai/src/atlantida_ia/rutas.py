"""Rutas de los datos del paquete: en la imagen viajan dentro del paquete; en el repositorio
están en platform/ai/datos y platform/ai/evaluacion."""

from __future__ import annotations

import os
from pathlib import Path

_PAQUETE = Path(__file__).resolve().parent
_MIEMBRO = _PAQUETE.parents[1]


def _carpeta(nombre: str) -> Path:
    empaquetada = _PAQUETE / nombre
    return empaquetada if empaquetada.is_dir() else _MIEMBRO / nombre


def corpus_dir() -> Path:
    return (
        Path(os.environ["IA_CORPUS_DIR"])
        if os.environ.get("IA_CORPUS_DIR")
        else (_carpeta("datos") / "corpus_resenas")
    )


def evaluacion_dir() -> Path:
    return _carpeta("evaluacion")


def paquete_datos() -> Path:
    return _carpeta("datos")
