"""Jobs, planificaciones y sensor. Cada cadencia de atlantida.yml (latencia de los KPI) da una
planificación sobre su job antes de la hora de disponibilidad (zona Atlantic/Canary): la diaria,
una hora antes; las semanales y mensuales, diez minutos después de la diaria. El sensor
reloj_simulado lanza a esas mismas horas siguiendo el reloj del simulador. Ninguno encola un job
que ya está en la cola o en marcha, ni lo que ya contiene otra corrida (pipeline_diario contiene
compset_semanal; cierre_mensual no, porque segmenta los huéspedes). Si la corrida que cubría otro
job falla, el sensor relanzar_cubiertos lanza ese job. Todo arranca detenido: se activa desde la
interfaz (Automation) o con make orquestar-activar. Se usa o el sensor (simulador en vivo) o las
planificaciones (reloj real), nunca los dos."""

# Sin «from __future__ import annotations»: Dagster lee las anotaciones de los recursos.

from collections.abc import Sequence

import dagster as dg

from .assets_cargas import cargas_externas
from .assets_dbt import ALMACEN
from .cadencias import ZONA, Cadencia, cadencias_definicion
from .checks import calidad_cargas_externas, calidad_cargas_pms, cobertura_compset
from .planes import (
    ACTIVAS,
    CUBIERTOS,
    CUBREN,
    _contenedores,
    _sin_redundantes,
    apuntar_cubierto,
    planificacion_de,
)
from .planes import CUBRE as CUBRE  # se siguen importando desde aquí
from .planes import VENTANA_CUBRE as VENTANA_CUBRE
from .planes import corrida_que_cubre as corrida_que_cubre
from .recursos import Cargas, sin_secretos
from .reloj import EstadoReloj, evaluar, leer_reloj

ETIQUETA = {"atlantida/pipeline": "si"}
# Lo que construye cada job además de las cargas y del almacén lo añaden las capas que lo traen,
# y con ello lo que dice su descripción (lo que se ve en la interfaz).
DIARIO: list = [*ALMACEN]
MENSUAL = dg.AssetSelection.groups("marts_kpi", "gobierno", "lakehouse")
HACE_DIARIO = ["Cargas del PMS y externas", "almacén dbt"]
HACE_MENSUAL = ["KPI e índice de logro"]
# Lo que dice el sensor del reloj que sigue (la última definición manda).
SIGUE = "Sigue el reloj del PMS del que cargas (con ORIGEN_PMS=api, el de la API del profesor)"
SIN_RELOJ = "El PMS del que cargas aún no publica su reloj: no hay reloj que seguir."
from .assets_ia import (  # noqa: E402
    anomalias_kpi,
    evaluacion_ia,
    muestra_llm,
    prevision_ocupacion,
    resenas_ia,
    segmentacion,
)

DIARIO += [resenas_ia, muestra_llm, prevision_ocupacion, anomalias_kpi]
MENSUAL |= dg.AssetSelection.assets(segmentacion)
HACE_DIARIO[1] = "almacén dbt en dos tramos con las reseñas (IA) en medio"
HACE_DIARIO += ["muestra del LLM (si lo hay)", "previsión", "anomalías"]
HACE_MENSUAL += ["segmentación de huéspedes"]
MENSUAL |= dg.AssetSelection.assets(dg.AssetKey(["meta", "accion_evaluacion"]))
HACE_MENSUAL += ["impacto de las acciones"]
HACE_DIARIO += ["gobierno"]
HACE_MENSUAL += ["gobierno"]
HACE_DIARIO += ["lakehouse"]
HACE_MENSUAL += ["exportación al lakehouse"]


def _enumera(partes: Sequence[str]) -> str:
    """«a, b y c»."""
    return partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"


pipeline_diario = dg.define_asset_job(
    "pipeline_diario",
    selection=dg.AssetSelection.groups("cargas")
    | dg.AssetSelection.assets(*DIARIO)
    | dg.AssetSelection.groups("gobierno", "lakehouse"),
    tags=ETIQUETA,
    description=f"{_enumera(HACE_DIARIO)}.",
)
compset_semanal = dg.define_asset_job(
    "compset_semanal",
    selection=dg.AssetSelection.assets(cargas_externas)
    | (
        dg.AssetSelection.assets(dg.AssetKey(["staging", "stg_ext__compset_diario"])).downstream()
        # el impacto de las acciones también lee el compset, pero es mensual (cierre_mensual)
        - dg.AssetSelection.groups("accion")
    ),
    tags=ETIQUETA,
    description=(
        "Informe semanal del compset: fuentes externas y todo lo que depende del compset "
        "(MPI, ARI, RGI)."
    ),
)
cierre_mensual = dg.define_asset_job(
    "cierre_mensual",
    selection=MENSUAL,
    tags=ETIQUETA,
    description=f"Cierre del mes: {_enumera(HACE_MENSUAL)}.",
)
# Sin planificación: manual, desde la interfaz o con make ia-evaluar.
evaluacion_ia_job = dg.define_asset_job(
    "evaluacion_ia",
    selection=dg.AssetSelection.assets(evaluacion_ia),
    description=(
        "Evaluación del texto a SQL (y del LLM con reseñas, si lo hay): manual, desde la "
        "interfaz o con make ia-evaluar."
    ),
)
# Solo los checks de las cargas, sin materializar nada: la frescura (edad real de la última carga)
# se evalúa aunque no llegue ninguna carga, que es justo cuando importa (planificación parada,
# sensor caído o cargas que fallan).
vigilancia = dg.define_asset_job(
    "vigilancia",
    selection=dg.AssetSelection.checks(
        calidad_cargas_pms, calidad_cargas_externas, cobertura_compset
    ),
    description=(
        "Vigila las cargas sin lanzar ninguna: última carga, frescura (tiempo desde la última "
        "carga, reloj real) y volumen de cada tabla, y cobertura del compset."
    ),
)
JOB_DE_TIPO = {"diaria": pipeline_diario, "semanal": compset_semanal, "mensual": cierre_mensual}
_JOB = {j.name: j for j in JOB_DE_TIPO.values()}


def _planificacion(c: Cadencia) -> dg.ScheduleDefinition:
    return planificacion_de(c, JOB_DE_TIPO[c.tipo])


def planificaciones(cadencias: Sequence[Cadencia] | None = None) -> list[dg.ScheduleDefinition]:
    """Una por cadencia. Las horas de lanzamiento (06:00-06:10) quedan fuera de la franja del
    cambio de hora de Canarias (01:00-02:00): el día de 25 horas no lanza dos veces ni el de 23
    salta."""
    return [_planificacion(c) for c in (cadencias or cadencias_definicion())]


plan_vigilancia = dg.ScheduleDefinition(
    name="plan_vigilancia_horaria",
    cron_schedule="0 * * * *",
    job=vigilancia,
    execution_timezone=ZONA,
    default_status=dg.DefaultScheduleStatus.STOPPED,
    description=(
        "Cada hora (reloj real): evalúa los checks de las cargas sin cargar nada, para que la "
        "frescura avise si dejan de llegar cargas."
    ),
)


@dg.sensor(
    name="reloj_simulado",
    jobs=[pipeline_diario, compset_semanal, cierre_mensual],
    minimum_interval_seconds=30,
    default_status=dg.DefaultSensorStatus.STOPPED,
    description=(
        f"{SIGUE} y lanza el job de cada cadencia cuando el tiempo simulado cruza su hora."
    ),
)
def reloj_simulado(context: dg.SensorEvaluationContext, cargas: dg.ResourceParam[Cargas]):
    try:
        lectura = leer_reloj(cargas.config, cargas.cliente_api)
    except Exception as exc:  # el sensor no se cae: lo dice y vuelve a mirar en 30 s
        motivo = sin_secretos(str(exc), cargas.secretos())[:200]
        return dg.SkipReason(f"No se pudo leer el reloj del PMS ({type(exc).__name__}): {motivo}")
    if lectura is None:
        return dg.SkipReason(SIN_RELOJ)
    epoca, corte = lectura
    en_marcha = context.instance.get_runs(dg.RunsFilter(statuses=ACTIVAS, tags=ETIQUETA), limit=1)
    peticiones, nuevo = evaluar(
        EstadoReloj.de_cursor(context.cursor),
        epoca,
        corte,
        cadencias_definicion(),
        bool(en_marcha),
    )
    if not peticiones:
        motivo = " (hay una corrida en marcha)" if en_marcha else ""
        return dg.SensorResult(
            skip_reason=f"Reloj simulado en {nuevo.corte:%Y-%m-%d %H:%M}: nada que lanzar{motivo}.",
            cursor=nuevo.a_cursor(),
        )
    clave_de: dict[str, str] = {}
    for p in peticiones:
        clave_de.setdefault(JOB_DE_TIPO[p.cadencia.tipo].name, p.run_key)
    return dg.SensorResult(
        run_requests=[
            dg.RunRequest(
                run_key=clave_de[job],
                job_name=job,
                tags={
                    "atlantida/reloj": nuevo.corte.isoformat(timespec="minutes"),
                    **_cubiertos(job, list(clave_de)),
                },
            )
            for job in _sin_redundantes(list(clave_de))
        ],
        cursor=nuevo.a_cursor(),
    )


def _cubiertos(job: str, lote: Sequence[str]) -> dict[str, str]:
    """La etiqueta CUBIERTOS de la corrida de «job»: los del lote que se quedan sin pedir porque
    «job» los contiene (si falla, relanzar_cubiertos los lanza)."""
    dentro = [j for j in dict.fromkeys(lote) if job in _contenedores(j)[1:]]
    return {CUBIERTOS: ",".join(dentro)} if dentro else {}


@dg.run_failure_sensor(
    name="relanzar_cubiertos",
    monitored_jobs=[_JOB[j] for j in CUBRE],
    request_jobs=[_JOB[j] for cubiertos in CUBRE.values() for j in cubiertos],
    default_status=dg.DefaultSensorStatus.STOPPED,
    description=(
        "Si falla una corrida que cubría otro job (una planificación o reloj_simulado no lo "
        "lanzaron porque ella ya hacía ese trabajo), lanza ese job: lo saltado no se pierde. "
        "Si ese job ya está en la cola o en marcha, no lo repite."
    ),
)
def relanzar_cubiertos(context: dg.RunFailureSensorContext):
    corrida = context.dagster_run
    cubiertos = [j for j in corrida.tags.get(CUBIERTOS, "").split(",") if j]
    if not cubiertos:
        return dg.SkipReason(
            f"La corrida {corrida.run_id[:8]} de {corrida.job_name} falló sin cubrir otro job."
        )
    pedidas, saltados = [], []
    for j in cubiertos:
        if previa := _en_cola_o_en_marcha(context.instance, j):
            # Ya lo hace otra corrida: no se encola otra vez; si es de otro job, se apunta en ella
            # para que, si también falla, se relance (la cadena no se pierde).
            if previa.job_name != j:
                apuntar_cubierto(context.instance, previa, j)
            saltados.append(f"{j} (lo hace {previa.run_id[:8]} de {previa.job_name})")
            continue
        pedidas.append(
            dg.RunRequest(
                run_key=f"{corrida.run_id}:{j}",
                job_name=j,
                tags={"atlantida/relanza": corrida.run_id},
            )
        )
    if pedidas:
        return pedidas
    return dg.SkipReason(
        f"La corrida {corrida.run_id[:8]} de {corrida.job_name} falló, pero lo que cubría ya está "
        f"en la cola o en marcha: {', '.join(saltados)}."
    )


def _en_cola_o_en_marcha(instancia: dg.DagsterInstance, job: str) -> dg.DagsterRun | None:
    """Una corrida del job, o de uno que lo contiene, en la cola o en marcha (CUBREN). Propia de
    este módulo: no usa corrida_que_cubre, que es un hueco de la pieza planes del L5."""
    for j in _contenedores(job):
        if corridas := instancia.get_runs(dg.RunsFilter(job_name=j, statuses=CUBREN), limit=1):
            return corridas[0]
    return None
