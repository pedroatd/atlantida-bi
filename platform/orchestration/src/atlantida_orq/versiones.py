"""Versionado de los KPI en meta.kpi_version (capítulo 16): qué filas abrir, cerrar o reabrir
cuando se publica una versión de atlantida.yml. Es la decisión de gobierno.publicar, sin la base:
recibe lo que ya está publicado y las huellas de la definición nueva, y devuelve las operaciones.

Reglas:

- un KPI cuya huella no ha cambiado no se toca;
- un KPI retirado de atlantida.yml se cierra (vigente_hasta);
- un KPI nuevo, o cambiado con una versión nueva del documento, abre una fila (KPI, versión), y
  la vigente anterior, si la hay, se cierra;
- un cambio sin versión nueva se rechaza, y publicar una versión menor (semver) que la mayor ya
  publicada también: otra rama o una imagen antigua no hacen retroceder la definición vigente;
- una fila (KPI, versión) existente nunca se reescribe: si vuelve con la misma huella se reabre,
  y con otra se rechaza."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Operacion:
    tipo: Literal["abrir", "cerrar", "reabrir"]
    kpi_id: str


def _semver(version: str) -> tuple[int, int, int]:
    """«2.10.0» → (2, 10, 0): el orden de las versiones es numérico, no de texto."""
    partes = version.split(".")
    if len(partes) != 3 or not all(p.isdigit() for p in partes):
        raise ValueError(f"Versión «{version}» no válida: se espera MAYOR.MENOR.PARCHE")
    return tuple(int(p) for p in partes)


def plan_versiones(
    huellas: Mapping[str, str],
    vigentes: Mapping[str, tuple[str, str]],
    registradas: Mapping[str, str],
    version: str,
    version_publicada: str | None,
) -> list[Operacion]:
    """Operaciones sobre meta.kpi_version, en el orden en que se aplican.

    huellas: KPI → huella en la definición que se publica (en el orden de atlantida.yml).
    vigentes: KPI → (huella, versión) de su fila vigente (vigente_hasta nulo).
    registradas: KPI → huella de su fila con esta misma versión, si existe (vigente o cerrada).
    version: la versión del documento que se publica; version_publicada, la mayor ya publicada.

    Primero se cierran los retirados (por orden alfabético) y después cada KPI de «huellas»:
    «cerrar» la vigente si cambió y «abrir» o «reabrir» la nueva. Lanza ValueError si la versión
    es anterior a la publicada o si un KPI cambia sin versión nueva."""
    if version_publicada and _semver(version) < _semver(version_publicada):
        raise ValueError(
            f"La versión de atlantida.yml ({version}) es anterior a la ya publicada "
            f"({version_publicada}): publica desde la versión más reciente del documento."
        )
    operaciones = [Operacion("cerrar", k) for k in sorted(set(vigentes) - set(huellas))]
    for kpi, huella in huellas.items():
        actual = vigentes.get(kpi)
        if actual and actual[0] == huella:
            continue
        if (actual and version in (actual[1], version_publicada)) or (
            kpi in registradas and registradas[kpi] != huella
        ):
            raise ValueError(
                f"La definición del KPI «{kpi}» ha cambiado pero la versión del documento "
                f"sigue siendo {version}: añade una entrada al historial de atlantida.yml."
            )
        if actual:
            operaciones.append(Operacion("cerrar", kpi))
        operaciones.append(Operacion("reabrir" if kpi in registradas else "abrir", kpi))
    return operaciones
