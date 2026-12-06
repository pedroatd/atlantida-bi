"""Contratos de la orquestación (contratos/calidad.yml y contratos/gobierno.yml): este módulo es
el único que los lee. En la imagen viajan dentro del paquete; en el repositorio están en
platform/orchestration/contratos."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import yaml


def _ruta(nombre: str) -> Path:
    empaquetado = Path(__file__).resolve().parent / "contratos" / nombre
    if empaquetado.is_file():
        return empaquetado
    return Path(__file__).resolve().parents[2] / "contratos" / nombre


@dataclass(frozen=True)
class Calidad:
    margen_frescura: timedelta
    pueden_estar_vacias: frozenset[str]
    cobertura_minima: float
    se_reemplazan: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Gobierno:
    propietario: str
    custodio: str
    descripcion: str


def cargar_calidad(ruta: Path | None = None) -> Calidad:
    datos = yaml.safe_load((ruta or _ruta("calidad.yml")).read_text(encoding="utf-8"))
    calidad = Calidad(
        margen_frescura=timedelta(hours=float(datos["frescura"]["margen_horas"])),
        pueden_estar_vacias=frozenset(datos["volumen"]["pueden_estar_vacias"]),
        cobertura_minima=float(datos["cobertura_compset"]["minima"]),
        se_reemplazan=frozenset(datos["volumen"].get("se_reemplazan", [])),
    )
    if not 0 < calidad.cobertura_minima <= 1:
        raise ValueError("cobertura_compset.minima debe estar en (0, 1]")
    return calidad


def cargar_gobierno(ruta: Path | None = None) -> dict[str, Gobierno]:
    ruta = ruta or _ruta("gobierno.yml")
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or not isinstance(datos.get("capas"), dict):
        raise ValueError(f"{ruta.name}: falta la sección «capas» con una entrada por esquema")
    campos = {"propietario", "custodio", "descripcion"}
    capas: dict[str, Gobierno] = {}
    for esquema, valores in datos["capas"].items():
        if not isinstance(valores, dict) or set(valores) != campos:
            tiene = ", ".join(sorted(map(str, valores or {}))) or "ninguna"
            raise ValueError(
                f"{ruta.name}: la capa «{esquema}» debe tener exactamente las claves "
                f"{', '.join(sorted(campos))} (tiene: {tiene})"
            )
        capas[esquema] = Gobierno(**valores)
    return capas
