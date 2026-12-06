"""Pieza 3 del laboratorio L6: el versionado de los KPI en meta.kpi_version.

Una definición de KPI que cambia sin dejar rastro rompe la comparación entre periodos: por eso
cada KPI publicado guarda su huella (un resumen, hash, de su definición: cambia si la definición
cambia) y la versión del documento (atlantida.yml) en la que entró en vigor, y una fila nunca se
reescribe (cap. 16, versionado de las definiciones y DataOps).
gobierno.publicar (make -C platform gobierno, o el asset gobierno) lee lo ya publicado en
meta.kpi_version, calcula la huella de cada KPI de la definición nueva y llama a plan_versiones,
que decide sin tocar la base qué filas abrir, cerrar o reabrir; después aplica esas operaciones
en una sola transacción. Lo que falta es plan_versiones. Sus reglas:

- un KPI cuya huella no ha cambiado no se toca;
- un KPI retirado del documento se cierra; los retirados van primero, por orden alfabético;
- un KPI nuevo, o cambiado con una versión nueva del documento, abre una fila (KPI, versión), y
  su fila vigente anterior, si la hay, se cierra antes;
- un cambio sin versión nueva (la misma que la vigente del KPI o que la mayor ya publicada) se
  rechaza con ValueError, y publicar una versión menor que la mayor ya publicada también: otra
  rama o una imagen antigua no hacen retroceder la definición vigente. Las versiones se comparan
  como semver (2.10.0 es mayor que 2.9.0), con _semver;
- una fila (KPI, versión) existente nunca se reescribe: si el KPI vuelve con la misma huella se
  reabre, y con otra huella se rechaza.

Qué regla decide cuando se cruzan: la de «sin versión nueva» solo mira los KPI que tienen fila
vigente y cambian de huella. Un KPI sin fila vigente (retirado antes) que vuelve se decide por
registradas: si ya tiene fila con esta misma versión, se reabre (misma huella) o se rechaza (otra);
si no la tiene, abre una fila nueva.

Los mensajes de error nombran el KPI o las dos versiones, para que quien publica sepa qué tocar.

Mientras plan_versiones tenga su marca «COMPLETA», lanza NotImplementedError: las definiciones
cargan, pero publicar el gobierno falla con «sin completar: completa …» y no escribe nada en meta,
y fallan las pruebas de la pieza (make -C platform l6-comprobar PIEZA=versiones). Al completarla,
borra su marca."""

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
    version: la versión del documento que se publica; version_publicada, la mayor ya publicada
    (None si aún no hay ninguna)."""
    # COMPLETA: ¿qué hay que rechazar antes de generar ninguna operación? ¿En qué orden espera
    # publicar las operaciones (mira las pruebas)? ¿Cuándo un KPI que vuelve se reabre y cuándo
    # se rechaza, y qué le dice el docstring del módulo a un KPI cuya huella cambia?
    raise NotImplementedError("completa versiones.plan_versiones (laboratorio L6, pieza versiones)")
