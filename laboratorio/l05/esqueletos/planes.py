"""Pieza 2 del laboratorio L5: planificaciones sin trabajo repetido.

Cada planificación lanza su job a la hora de su cadencia (el cron de Cadencia.cron(), en hora de
Canarias) y arranca detenida: eso ya está hecho en planificacion_de. Lo que falta es lo que hace
en cada tic. Antes de lanzar, mira si otra corrida ya hace ese trabajo:

- una del mismo job, o de uno que lo contiene (CUBRE), en la cola o en marcha (CUBREN: una que se
  está cancelando ya no hará el trabajo);
- o una de un job que lo contiene que se lanzó en la ventana VENTANA_CUBRE antes del tic y terminó
  bien (la diaria de las 06:00 cubre la semanal de las 06:10 aunque ya haya acabado).

Entonces no lanza nada y lo dice: un SkipReason con el motivo, que se ve en la interfaz. Es
deduplicación a nivel de job: evita repetir trabajo (la idempotencia de la carga y del modelo hace
que, si se repitiera, no se duplicara nada). Si la que lo cubre es de otro job y aún no ha
terminado, todavía puede fallar: apunta en ella el job que se salta con apuntar_cubierto, y si
falla, el sensor relanzar_cubiertos (planificacion.py) lo lanza. Si nada lo cubre, pide la corrida
(RunRequest). (L5, pasos 4 y 5: planificación frente a sensor; cap. 13, la hora de disponibilidad
de los datos.)

Mientras un hueco tenga su marca «COMPLETA», lanza NotImplementedError: las definiciones cargan,
pero el tic de la planificación falla con «completa …» y fallan las pruebas de la pieza
(make -C platform l5-comprobar PIEZA=planes). Al completarlo, borra su marca.

ACTIVAS, CUBREN, CUBRE, VENTANA_CUBRE, CUBIERTOS, _contenedores, _sin_redundantes y
apuntar_cubierto están completos: los usan también los sensores de planificacion.py, que son otra
pieza.

Sin «from __future__ import annotations»: Dagster lee las anotaciones de las funciones."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta  # noqa: F401 (UTC: Dagster compara en UTC)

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
    «desde» y terminada bien: lanzar otra repetiría el mismo trabajo. None si no hay ninguna.

    Una corrida terminada del propio job no cubre (la de ayer no hace el trabajo de hoy): solo
    cuentan las terminadas bien de un job que lo contiene, y solo si «desde» no es None."""
    # COMPLETA: consulta la instancia de Dagster por las corridas del trabajo y de los que lo
    # contienen. ¿Qué estados cuentan en cada caso? ¿En qué zona compara Dagster las fechas?
    raise NotImplementedError("completa planes.corrida_que_cubre (laboratorio L5, pieza planes)")


def planificacion_de(c: Cadencia, job: dg.JobDefinition) -> dg.ScheduleDefinition:
    """La planificación de una cadencia sobre su job: a la hora de c.cron() en hora de Canarias,
    detenida al arrancar; en cada tic, no lanza si otra corrida ya hace ese trabajo."""

    def lanzar(context: dg.ScheduleEvaluationContext):
        """El tic: un dg.SkipReason que dice qué corrida (las 8 primeras cifras de su run_id),
        de qué job y en qué estado ya hace el trabajo, o un dg.RunRequest() si ninguna lo hace.
        Antes de saltar, apunta el job en la que lo cubre si es de otro job y aún no ha
        terminado."""
        # COMPLETA: ¿desde qué instante, respecto a la hora del tic, cubre una corrida
        # terminada? ¿Qué devuelve el tic si ya la hay y qué si no? ¿Cuándo hay que apuntarlo?
        raise NotImplementedError(
            f"completa la función lanzar de planes.planificacion_de (laboratorio L5, pieza planes):"
            f" el tic de plan_{c.nombre} aún no decide si lanza {job.name}"
        )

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
