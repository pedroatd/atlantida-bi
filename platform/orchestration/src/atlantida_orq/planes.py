"""Planificaciones sin trabajo repetido. Cada planificación lanza su job a la hora de su cadencia
(el cron de Cadencia.cron(), en hora de Canarias) y arranca detenida. Antes de lanzar mira si otra
corrida ya hace ese trabajo: una del mismo job (o de uno que lo contiene, CUBRE) en la cola o en
marcha (CUBREN), o una de un job que lo contiene lanzada en la ventana VENTANA_CUBRE y terminada
bien. Entonces no lanza nada y lo dice (SkipReason con el motivo): deduplicación a nivel de job (la
idempotencia de la carga y del modelo hace que, si se repitiera, no se duplicara nada). Si la que
lo cubre es de otro job y aún no ha terminado, puede fallar: el tic apunta en ella el job que se
salta (apuntar_cubierto), y el sensor relanzar_cubiertos lo lanza si falla.

Sin «from __future__ import annotations»: Dagster lee las anotaciones de las funciones."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import dagster as dg

from .cadencias import ZONA, Cadencia

# Estados de una corrida que aún no ha terminado.
ACTIVAS = [
    dg.DagsterRunStatus.QUEUED,
    dg.DagsterRunStatus.NOT_STARTED,
    dg.DagsterRunStatus.STARTING,
    dg.DagsterRunStatus.STARTED,
    dg.DagsterRunStatus.CANCELING,
]
# Las que cubren un tic: una que se está cancelando ocupa la cola, pero ya no hará el trabajo.
CUBREN = [e for e in ACTIVAS if e != dg.DagsterRunStatus.CANCELING]
# Qué jobs contiene cada uno (lo comprueba un test contra el grafo de assets).
CUBRE = {"pipeline_diario": ("compset_semanal",)}
# Una corrida que terminó bien poco antes también cubre: la diaria de las 06:00 cubre la semanal de
# las 06:10, aunque haya acabado antes.
VENTANA_CUBRE = timedelta(minutes=30)
# Etiqueta de una corrida aún sin terminar con los jobs que se saltaron porque ella los cubre.
CUBIERTOS = "atlantida/cubiertos"


def _contenedores(job: str) -> list[str]:
    """El propio job y los que lo contienen."""
    return [job, *(j for j, pequenos in CUBRE.items() if job in pequenos)]


def _sin_redundantes(jobs: Sequence[str]) -> list[str]:
    """Sin repetidos y sin los que ya contiene otro del lote, en el orden recibido."""
    unicos = list(dict.fromkeys(jobs))
    return [j for j in unicos if not any(o in unicos for o in _contenedores(j)[1:])]


def apuntar_cubierto(instancia: dg.DagsterInstance, corrida: dg.DagsterRun, job: str) -> None:
    """Apunta «job» en la etiqueta CUBIERTOS de «corrida» (sin repetirlo): si la corrida falla,
    el sensor relanzar_cubiertos lanza lo apuntado."""
    actual = instancia.get_run_by_id(corrida.run_id) or corrida
    apuntados = [j for j in actual.tags.get(CUBIERTOS, "").split(",") if j]
    if job not in apuntados:
        instancia.add_run_tags(corrida.run_id, {CUBIERTOS: ",".join([*apuntados, job])})


def corrida_que_cubre(
    instancia: dg.DagsterInstance, job: str, desde: datetime | None = None
) -> dg.DagsterRun | None:
    """Una corrida del job (o de uno que lo contiene) en la cola o en marcha, o lanzada después de
    «desde» y terminada bien: lanzar otra repetiría el mismo trabajo."""
    for j in _contenedores(job):
        filtros = [dg.RunsFilter(job_name=j, statuses=CUBREN)]
        if desde is not None and j != job:
            filtros.append(
                dg.RunsFilter(
                    job_name=j,
                    statuses=[dg.DagsterRunStatus.SUCCESS],
                    # en UTC: Dagster ignora la zona y compararía la hora de Canarias como UTC
                    created_after=desde.astimezone(UTC),
                )
            )
        for f in filtros:
            if corridas := instancia.get_runs(f, limit=1):
                return corridas[0]
    return None


def planificacion_de(c: Cadencia, job: dg.JobDefinition) -> dg.ScheduleDefinition:
    """La planificación de una cadencia sobre su job: a la hora de c.cron() en hora de Canarias,
    detenida al arrancar; en cada tic, no lanza si otra corrida ya hace ese trabajo."""

    def lanzar(context: dg.ScheduleEvaluationContext):
        desde = context.scheduled_execution_time
        desde = desde - VENTANA_CUBRE if desde else None
        if previa := corrida_que_cubre(context.instance, job.name, desde):
            if previa.status in CUBREN and previa.job_name != job.name:
                apuntar_cubierto(context.instance, previa, job.name)
            return dg.SkipReason(
                f"No se lanza {job.name}: la corrida {previa.run_id[:8]} de {previa.job_name} "
                f"({previa.status.value}) ya hace ese trabajo."
            )
        return dg.RunRequest()

    antes = (
        "una hora" if c.antelacion == timedelta(hours=1) else "diez minutos después de la diaria"
    )
    return dg.ScheduleDefinition(
        name=f"plan_{c.nombre}",
        cron_schedule=c.cron(),
        job=job,
        execution_fn=lanzar,
        execution_timezone=ZONA,
        default_status=dg.DefaultScheduleStatus.STOPPED,
        description=(
            f"Datos con cadencia {c.nombre} (latencia de los KPI en atlantida.yml): se lanza "
            f"antes de la hora de disponibilidad ({antes}); no se lanza si ya hay en marcha una "
            "corrida que hace ese trabajo."
        ),
    )
