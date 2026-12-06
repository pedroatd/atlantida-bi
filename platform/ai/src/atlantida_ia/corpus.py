"""Corpus etiquetado de reseñas (platform/ai/datos/corpus_resenas): único lector. Lo genera
`atlantida-sim etiquetado` y se versiona; una prueba comprueba que está al día."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from .rutas import corpus_dir

CONJUNTOS = ("entrenamiento", "validacion", "prueba")


def cargar_corpus(conjunto: str, carpeta: Path | None = None) -> pd.DataFrame:
    if conjunto not in CONJUNTOS:
        raise ValueError(f"Conjunto «{conjunto}» desconocido: {', '.join(CONJUNTOS)}.")
    return pd.read_csv((carpeta or corpus_dir()) / f"{conjunto}.csv", dtype={"informal": bool})


def huella_corpus(carpeta: Path | None = None, conjuntos: tuple[str, ...] = CONJUNTOS) -> str:
    """Huella del contenido. Quien entrena pide solo «entrenamiento»."""
    h = hashlib.sha256()
    for c in conjuntos:
        h.update(((carpeta or corpus_dir()) / f"{c}.csv").read_bytes())
    return h.hexdigest()[:12]
