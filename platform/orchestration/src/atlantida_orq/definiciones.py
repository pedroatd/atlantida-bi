"""Definiciones de Dagster de Atlántida: lo que carga
`dagster api grpc -m atlantida_orq.definiciones` (servicio dagster-codigo).
construir_definiciones permite a las pruebas cambiar los recursos.

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones de los assets."""

import dagster as dg
from dagster_dbt import DbtCliResource

from .assets_cargas import cargas_externas, cargas_pms
from .assets_dbt import ALMACEN, recurso_dbt
from .checks import calidad_cargas_externas, calidad_cargas_pms, cobertura_compset
from .contratos import cargar_gobierno
from .planificacion import (
    cierre_mensual,
    compset_semanal,
    pipeline_diario,
    plan_vigilancia,
    planificaciones,
    relanzar_cubiertos,
    reloj_simulado,
    vigilancia,
)
from .recursos import Cargas

EXTERNOS = [
    dg.AssetSpec(
        ["meta", "carga"],
        group_name="meta",
        owners=[f"team:{cargar_gobierno()['meta'].propietario}"],
        description=(
            "Registro de cargas (una fila por tabla y ejecución): lo escriben los assets de cargas."
        ),
    ),
]
# Las cargas, el almacén y sus checks; cada capa que llega con su laboratorio añade lo suyo.
ASSETS: list = [cargas_pms, cargas_externas, *ALMACEN]
CHECKS: list = [calidad_cargas_pms, calidad_cargas_externas, cobertura_compset]
JOBS: list = [
    pipeline_diario,
    compset_semanal,
    cierre_mensual,
    vigilancia,
]
SENSORES: list = [reloj_simulado, relanzar_cubiertos]
# meta.modelo_ia y ml.resena_aspecto no son externos: los materializa assets_ia.resenas_ia.
from .assets_ia import ASSETS_IA, CHECKS_IA  # noqa: E402
from .planificacion import evaluacion_ia_job  # noqa: E402

ASSETS += ASSETS_IA
CHECKS += CHECKS_IA
JOBS.append(evaluacion_ia_job)
from .assets_gobierno import gobierno  # noqa: E402
from .checks_gobierno import CHECKS_GOBIERNO  # noqa: E402

ASSETS.append(gobierno)
CHECKS += CHECKS_GOBIERNO
from .assets_lakehouse import lakehouse  # noqa: E402

ASSETS.append(lakehouse)
from .assets_accion import accion_evaluacion, accion_pms, alertas_kpi  # noqa: E402

ASSETS.append(accion_evaluacion)
JOBS.append(accion_pms)
SENSORES.append(alertas_kpi)


def _sin_productor(assets: list) -> list[dg.AssetSpec]:
    """Lo que leen los assets y ninguno materializa (en la edición del alumnado, las tablas que
    escriben capas que aún no han llegado, como las de ml): asset externo en el grupo de su
    esquema, con el propietario de su capa. En la edición completa no hay ninguno."""
    gobierno = cargar_gobierno()
    producidos = {k for a in assets for k in a.keys} | {s.key for s in EXTERNOS}
    leidos = {d for a in assets for d in a.dependency_keys} - producidos
    return [
        dg.AssetSpec(
            k,
            group_name=k.path[0],
            owners=[f"team:{g.propietario}"] if (g := gobierno.get(k.path[0])) else [],
            description="Tabla que lee el almacén y que ningún asset de esta plataforma escribe.",
        )
        for k in sorted(leidos, key=lambda k: k.path)
    ]


def construir_definiciones(
    cargas: Cargas | None = None, dbt: DbtCliResource | None = None
) -> dg.Definitions:
    return dg.Definitions(
        assets=[*ASSETS, *EXTERNOS, *_sin_productor(ASSETS)],
        asset_checks=CHECKS,
        jobs=JOBS,
        schedules=[*planificaciones(), plan_vigilancia],
        sensors=SENSORES,
        resources={"cargas": cargas or Cargas(), "dbt": dbt or recurso_dbt()},
        executor=dg.in_process_executor,  # sin un proceso por paso: menos memoria
    )


defs = construir_definiciones()
