"""El esquema de cada tabla cargada frente al contrato de la fuente (capítulo 15: la señal
«esquema» de la observabilidad y el contrato de datos de la fuente).

Compara nombres de columnas, nunca valores:

- una tabla sin cargar todavía no incumple el contrato: se comprobará tras la primera carga;
- las columnas técnicas que añade la carga (todo nombre que empiece por «_», como _dlt_id,
  _loaded_at u _origen) no cuentan;
- si falta una columna del contrato, ERROR: lo que la usa (staging, marts) se quedará sin ella;
- si sobra una columna, WARN: la fuente ha cambiado y el contrato no lo recoge todavía;
- con faltas y sobras a la vez, ERROR.

Ninguno es bloqueante: el check avisa y la corrida sigue. checks_gobierno.py lo convierte en un
asset check por tabla de raw_pms."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

TECNICAS = "_"  # prefijo de las columnas técnicas de la carga: _dlt_*, _loaded_at, _origen


@dataclass(frozen=True)
class ResultadoEsquema:
    tabla: str
    correcto: bool
    severidad: Literal["ERROR", "WARN"] | None
    descripcion: str
    faltan: tuple[str, ...]
    sobran: tuple[str, ...]


def _lista(columnas: Sequence[str]) -> str:
    return ", ".join(columnas)


def comparar_esquema(
    tabla: str, esperadas: Sequence[str], observadas: Sequence[str] | None
) -> ResultadoEsquema:
    """esperadas: las columnas del contrato; observadas: las de la tabla cargada, o None si la
    tabla aún no existe («sin cargar»)."""
    if observadas is None:
        return ResultadoEsquema(
            tabla,
            True,
            None,
            f"{tabla}: sin cargar; el esquema se comprobará tras la primera carga.",
            (),
            (),
        )
    vistas = {c for c in observadas if not c.startswith(TECNICAS)}
    contrato = [c for c in esperadas if not c.startswith(TECNICAS)]
    faltan = tuple(c for c in contrato if c not in vistas)
    sobran = tuple(c for c in observadas if c in vistas and c not in set(contrato))
    if not faltan and not sobran:
        return ResultadoEsquema(
            tabla,
            True,
            None,
            f"{tabla}: las {len(contrato)} columnas del contrato, ni más ni menos.",
            (),
            (),
        )
    partes = []
    if faltan:
        partes.append(f"faltan {len(faltan)} columnas del contrato ({_lista(faltan)})")
    if sobran:
        partes.append(f"sobran {len(sobran)} columnas que el contrato no recoge ({_lista(sobran)})")
    return ResultadoEsquema(
        tabla,
        False,
        "ERROR" if faltan else "WARN",
        f"{tabla}: {'; '.join(partes)}.",
        faltan,
        sobran,
    )
