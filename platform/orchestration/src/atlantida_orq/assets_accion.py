"""Cierre del ciclo en Dagster (grupo «accion»): envuelve atlantida_accion sin reimplementarlo.
El sensor alertas_kpi vigila que pipeline_diario o cierre_mensual terminen bien y pide el job
accion_pms, que evalúa las alertas de atlantida.yml (y las de alertas_propias.yml del laboratorio
L11, si valen; si no, lo avisa sin fallar), las registra en meta.alerta y aplica su
acción de reverse ETL (simulada salvo ACCION_ESCRIBIR_EN_PMS=1 o escribir: true en el
Launchpad). El asset meta/accion_evaluacion mide el impacto de las acciones (cierre_mensual).
Las escrituras en el almacén toman su cerrojo (con el nombre de la corrida) y las del PMS son
transacciones cortas con sus propios límites. Todo error sale enmascarado y sin causa. Una pieza
del laboratorio L11 sin completar o rota no para nada: su lote queda «saltada» y sus filas de
impacto, «no_evaluable», con el motivo en un aviso.

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones."""

import os

import dagster as dg

from .recursos import Cargas, fallo

GRUPO = "accion"


class ConfigAccion(dg.Config):
    """escribir=true escribe de verdad en el PMS local (como make accion ESCRIBIR=1). mes
    (AAAA-MM, un mes cerrado) evalúa las reglas mensuales en ese mes (como make accion MES=…);
    vacío, el último mes cerrado, que es lo que pide el sensor."""

    escribir: bool = False
    mes: str = ""


def _secretos(cargas: Cargas) -> dict[str, str]:
    return {
        **cargas.secretos(),
        **{
            v: os.environ.get(v, "")
            for v in ("LOADER_PASSWORD", "BI_READER_PASSWORD", "PMS_REVERSE_PASSWORD")
        },
    }


@dg.op(
    description=(
        "Alertas de atlantida.yml → meta.alerta → reverse ETL al PMS (atlantida_accion.ciclo)."
    )
)
def aplicar_acciones(
    context: dg.OpExecutionContext, config: ConfigAccion, cargas: dg.ResourceParam[Cargas]
) -> dict:
    from atlantida_accion import ciclo, propias, reverse_etl
    from atlantida_def import cargar_definicion

    try:
        d, problemas = propias.cargar_reglas(cargar_definicion())
        for p in problemas:  # alertas_propias.yml no vale: solo las oficiales, sin fallar
            context.log.warning(f"{p} (se evalúan solo las reglas de atlantida.yml)")
        r = ciclo.ejecutar_ciclo(
            d,
            escribir=config.escribir,
            aplicacion=f"dagster {context.run.run_id[:8]} accion_pms",
            avisar=context.log.info,
            espera=cargas.espera_cerrojo,
            mes=config.mes.strip() or None,
        )
    except Exception as exc:  # incluye psycopg: ningún mensaje sin enmascarar ni causa
        raise fallo(exc, _secretos(cargas)) from None
    for x in r.disparos:
        accion = f", acción {x.accion_id}" if x.accion_id else ""
        context.log.info(
            f"Alerta {x.alerta_id} {x.kpi} {x.ambito} {x.periodo_id} → {x.destinatario}{accion}"
        )
    for res in r.resultados:
        context.log.info(reverse_etl.describir(res))
    for s in r.saltadas:
        context.log.warning(f"Acción saltada: {s}")
    resumen = {
        "lotes": len(r.resultados),
        "filas_escritas": sum(x.escritas for x in r.resultados),
        "saltadas": len(r.saltadas),
    }
    context.add_output_metadata(resumen)
    return resumen


@dg.job(
    name="accion_pms",
    tags={"atlantida/pipeline": "si"},
    description=(
        "Alertas sobre los KPI y su acción de reverse ETL al PMS (simulada por omisión; escribe "
        "con escribir: true o ACCION_ESCRIBIR_EN_PMS=1 en el sensor alertas_kpi)."
    ),
)
def accion_pms():
    aplicar_acciones()


def sensor_alertas() -> dg.SensorDefinition:
    """El sensor con los jobs que vigila (importados aquí: planificacion no importa este módulo,
    así que no hay ciclo de importación)."""
    from .planificacion import cierre_mensual, pipeline_diario

    @dg.run_status_sensor(
        name="alertas_kpi",
        run_status=dg.DagsterRunStatus.SUCCESS,
        monitored_jobs=[pipeline_diario, cierre_mensual],
        request_job=accion_pms,
        default_status=dg.DefaultSensorStatus.STOPPED,
        description=(
            "Tras cada pipeline_diario o cierre_mensual correcto, evalúa las alertas y aplica sus "
            "acciones (escribe en el PMS solo con ACCION_ESCRIBIR_EN_PMS=1)."
        ),
    )
    def alertas_kpi(context: dg.RunStatusSensorContext):
        escribir = os.environ.get("ACCION_ESCRIBIR_EN_PMS", "0").strip() == "1"
        return dg.RunRequest(
            run_key=context.dagster_run.run_id,
            run_config={"ops": {"aplicar_acciones": {"config": {"escribir": escribir}}}},
        )

    return alertas_kpi


alertas_kpi = sensor_alertas()

# Las tablas que lee la evaluación del impacto (atlantida_accion.impacto e impacto_huespedes).
DEPS_IMPACTO = [
    ["marts_kpi", "kpi_aportaciones"],
    ["marts_core", "fct_reserva"],
    ["marts_core", "fct_ocupacion_diaria"],
    ["marts_core", "fct_compset_diario"],
    ["marts_core", "fct_resena"],
    ["marts_core", "dim_hotel_actual"],
    ["marts_core", "dim_huesped"],
    ["marts_marketing", "mkt_marca_huesped"],
    ["marts_marketing", "mkt_fidelizacion"],
    ["marts_marketing", "mkt_grupo_a7"],
    ["marts_experiencia", "exp_aspectos_diario"],
]


@dg.asset(
    key=["meta", "accion_evaluacion"],
    group_name=GRUPO,
    kinds={"python", "postgres"},
    owners=["team:datos"],
    deps=[dg.AssetKey(k) for k in DEPS_IMPACTO],
    description=(
        "Impacto de las acciones de atlantida.yml (antes/después, grupo de control, DiD y "
        "placebo), publicado en meta.accion_evaluacion."
    ),
)
def accion_evaluacion(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from atlantida_accion import ciclo
    from atlantida_def import cargar_definicion

    try:
        filas = ciclo.ejecutar_impacto(
            cargar_definicion(),
            aplicacion=f"dagster {context.run.run_id[:8]} impacto",
            avisar=context.log.info,
            espera=cargas.espera_cerrojo,
        )
    except Exception as exc:  # incluye psycopg: ningún mensaje sin enmascarar ni causa
        raise fallo(exc, _secretos(cargas)) from None
    from atlantida_accion import piezas

    notas = []
    for f in filas:
        if f.estado != "no_evaluable":
            continue
        if piezas.es_nota(f.motivo):  # la pieza impacto del L11: un aviso, y la corrida sigue
            if f.motivo not in notas:
                notas.append(f.motivo)
                context.log.warning(f"{f.motivo} (sus filas se publican como no evaluables)")
            continue
        context.log.info(f"{f.accion_id} {f.kpi} ({f.papel}): no evaluable: {f.motivo}")
    return dg.MaterializeResult(
        metadata={
            "criterios": len(filas),
            "evaluados": sum(f.estado == "evaluada" for f in filas),
        }
    )
