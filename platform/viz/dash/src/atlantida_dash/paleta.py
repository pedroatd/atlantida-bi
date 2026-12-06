"""Paleta única de la plataforma (platform/viz/dash/paleta.json, copia de la del libro, validada
para daltonismo). El semáforo usa colores con nombre de la paleta y SIEMPRE su texto: el color
nunca es la única señal."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping
from pathlib import Path

TEXTO_SEMAFORO = {"verde": "Verde", "ambar": "Ámbar", "rojo": "Rojo", "sin_datos": "Sin datos"}
_CLAVE_SEMAFORO = {"verde": "laurisilva", "ambar": "arena", "rojo": "volcan", "sin_datos": "bruma"}
CONTRASTE_MINIMO = 3.0  # WCAG 1.4.11: marcas no textuales frente al fondo


class PaletaNoDisponible(RuntimeError):
    pass


def cargar_paleta(ruta: Path | None = None) -> dict:
    ruta = Path(
        ruta
        or os.environ.get("ATLANTIDA_PALETA")
        or Path(__file__).resolve().parents[2] / "paleta.json"
    )
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PaletaNoDisponible(
            "No se encuentra la paleta de colores: define ATLANTIDA_PALETA con la ruta de "
            "paleta.json (en el repositorio está en platform/viz/dash/paleta.json)."
        ) from None


def colores_semaforo(p: dict) -> dict[str, str]:
    """Colores del semáforo derivados de la paleta recibida."""
    return {estado: p[clave] for estado, clave in _CLAVE_SEMAFORO.items()}


class _ColoresSemaforo(Mapping):
    """COLOR_SEMAFORO: se resuelve al consultarlo, así importar el módulo no exige el fichero."""

    def __getitem__(self, estado: str) -> str:
        if estado not in _CLAVE_SEMAFORO:
            raise KeyError(estado)
        return colores_semaforo(cargar_paleta())[estado]

    def __iter__(self) -> Iterator[str]:
        return iter(_CLAVE_SEMAFORO)

    def __len__(self) -> int:
        return len(_CLAVE_SEMAFORO)


COLOR_SEMAFORO: Mapping[str, str] = _ColoresSemaforo()
"""En el workspace se lee platform/viz/dash/paleta.json; en la imagen, ATLANTIDA_PALETA."""


def _luminancia(color: str) -> float:
    c = color.lstrip("#")
    canales = [int(c[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in canales)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: str, b: str) -> float:
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def fondo(p: dict) -> str:
    """Superficie de los gráficos: el color de fondo de la paleta (bruma)."""
    return p["bruma"]


def contorno(p: dict) -> str:
    """Color de los contornos de las marcas: tinta, que cumple 3:1 frente al fondo."""
    c = p["tinta"]
    if contraste(c, fondo(p)) < CONTRASTE_MINIMO:
        raise PaletaNoDisponible("La tinta de la paleta no contrasta lo bastante con el fondo.")
    return c


# Familia sans del libro (sus títulos, book/styles/comun.scss) y de Superset; sin red, el
# navegador cae en la sans del sistema.
FUENTE = '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'


def plantilla(p: dict) -> dict:
    return {
        "layout": {
            "colorway": p["categorica"],
            "font": {"family": FUENTE, "color": p["tinta"]},
            "paper_bgcolor": fondo(p),
            "plot_bgcolor": fondo(p),
            "separators": ", ",
        }
    }
