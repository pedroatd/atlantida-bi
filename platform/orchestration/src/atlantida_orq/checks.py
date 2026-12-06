"""Asset checks de las cargas (severidad WARN: avisan, no detienen nada). Las reglas están en
calidad.py; aquí solo se leen meta.carga y raw_ext con el rol loader y se publican en Dagster."""

from collections.abc import Iterator
from datetime import UTC, datetime

import dagster as dg
from atlantida_def import cargar_definicion

from .assets_cargas import TABLAS_EXT, TABLAS_PMS
from .cadencias import DIARIA, cadencia_por_tabla
from .calidad import (
    NOMBRES,
    comprobar_tabla,
    evaluar_cobertura,
    leer_cargas,
    leer_cobertura_compset,
)
from .contratos import cargar_calidad
from .recursos import Cargas, sin_secretos

DESCRIPCIONES = {
    "ultima_carga_correcta": "La última carga de la tabla (meta.carga) no terminó en error.",
    "frescura": (
        "Tiempo desde la última carga correcta (reloj real): no supera el periodo de su cadencia "
        "(latencia de los KPI que usan la tabla, atlantida.yml) más el margen de "
        "contratos/calidad.yml. Se evalúa tras cada carga y, sin cargar nada, con el job "
        "vigilancia."
    ),
    "volumen": "La tabla no está vacía (salvo las permitidas) y no ha perdido filas sin reiniciar.",
}


def _specs(esquema: str, tablas) -> list[dg.AssetCheckSpec]:
    return [
        dg.AssetCheckSpec(n, asset=[esquema, t], description=DESCRIPCIONES[n])
        for t in tablas
        for n in NOMBRES
    ]


def _evaluar(
    esquema: str, tablas, fuentes: tuple[str, ...], cargas: Cargas
) -> Iterator[dg.AssetCheckResult]:
    calidad, cadencias, ahora = cargar_calidad(), cadencia_por_tabla(), datetime.now(UTC)
    todas = leer_cargas(cargas.config.url_dwh, fuentes, tablas)
    for t in tablas:
        for r in comprobar_tabla(t, todas[t], cadencias.get(t, DIARIA), calidad, ahora):
            yield dg.AssetCheckResult(
                asset_key=[esquema, t],
                check_name=r.nombre,
                passed=r.correcto,
                severity=dg.AssetCheckSeverity.WARN,
                description=sin_secretos(r.descripcion, cargas.secretos()),
                metadata=r.metadatos,
            )


@dg.multi_asset_check(
    name="calidad_cargas_pms",
    specs=_specs("raw_pms", TABLAS_PMS),
    description="Última carga, frescura y volumen de cada tabla del PMS.",
)
def calidad_cargas_pms(cargas: dg.ResourceParam[Cargas]):
    yield from _evaluar("raw_pms", TABLAS_PMS, ("pms", "api"), cargas)


@dg.multi_asset_check(
    name="calidad_cargas_externas",
    specs=_specs("raw_ext", TABLAS_EXT),
    description="Última carga, frescura y volumen de cada fuente externa.",
)
def calidad_cargas_externas(cargas: dg.ResourceParam[Cargas]):
    yield from _evaluar("raw_ext", TABLAS_EXT, ("externa",), cargas)


@dg.asset_check(
    asset=dg.AssetKey(["raw_ext", "compset_diario"]),
    name="cobertura_compset",
    description=(
        "Días con informe del compset por hotel y mes completo ≥ "
        "cobertura_compset.minima (calidad.yml)."
    ),
)
def cobertura_compset(cargas: dg.ResourceParam[Cargas]) -> dg.AssetCheckResult:
    r = evaluar_cobertura(
        leer_cobertura_compset(
            cargas.config.url_dwh, cargar_definicion().horizonte_simulado.inicio
        ),
        cargar_calidad().cobertura_minima,
    )
    return dg.AssetCheckResult(
        passed=r.correcto,
        severity=dg.AssetCheckSeverity.WARN,
        description=sin_secretos(r.descripcion, cargas.secretos()),
        metadata=r.metadatos,
    )
