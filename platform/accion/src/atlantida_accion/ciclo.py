"""El ciclo medida → alerta → acción en una función (la orden atlantida-accion y Dagster la
envuelven, sin reimplementarla): evalúa las alertas de atlantida.yml, las registra en meta.alerta
y aplica la acción de reverse ETL de cada alerta que la tenga (simulada salvo escribir=True). Una
alerta revertida a mano no se vuelve a aplicar. Con ORIGEN_PMS=api las acciones van a tu PMS de
prácticas (practicas.py); si no existe, se saltan todas y se dice por qué (no_disponible: make
accion sale con 3); las alertas se registran igual.

Es el único camino por el que el plan de la pieza accion del laboratorio L11 llega al PMS: entre
planificar y aplicar, la guarda de la referencia (reverse_etl.validar_plan) lo juzga con sus
propias reglas, también en simulado; si algo falla, el lote se salta (PlanRechazado) y no se
escribe nada. La definición que recibe ya lleva unidas las reglas de alertas_propias.yml
(propias.cargar_reglas, en la orden y en Dagster)."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import pandas as pd

from . import alertas, practicas, publicar, reverse_etl
from .conexiones import url_escritor, url_lector, url_pms_reverse
from .errores import ErrorAccion, ErrorBase, LoteRechazado, ReverseEtlNoDisponible, SinRolReverse
from .impacto import FilaEvaluacion


@dataclass
class ResumenCiclo:
    disparos: list = field(default_factory=list)
    nuevas: int = 0
    resultados: list = field(default_factory=list)
    saltadas: list[str] = field(default_factory=list)
    no_disponible: str | None = None
    """El reverse ETL no tiene dónde escribir (sin PMS de prácticas): make accion sale con 3."""
    fallos: list[str] = field(default_factory=list)
    """Lotes saltados por un plan que no se puede usar (LoteRechazado), por una configuración no
    válida (ORIGEN_PMS, PMS_PRACTICAS_DB) o por un error de la base (ErrorBase, p. ej. un PMS sin
    sus tablas): make accion sale con 1 (F14)."""


def _motivo(x: alertas.Disparo, e: Exception) -> str:
    return f"{x.alerta_id} {x.ambito} {x.periodo_id}: {e}"


def ejecutar_ciclo(
    d,
    escribir: bool,
    aplicacion: str,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
    espera: float = 1800.0,
    acciones: bool = True,
    mes: str | None = None,
) -> ResumenCiclo:
    """acciones=False (make alertas): solo evalúa y registra; no lee el PMS ni simula acciones.
    Un lote que falla por una regla del cierre del ciclo (por encima de ACCION_MAX_FILAS, el PMS
    ocupado, otra siembra…) se salta, se registra en meta.alerta (estado saltada, con el motivo;
    el ciclo siguiente lo reintenta) y el ciclo sigue con las demás alertas. «mes» (AAAA-MM, un
    mes cerrado) reproduce las reglas mensuales en ese mes en vez del último cerrado: lo que se
    escriba en el PMS lleva la fecha de hoy del reloj simulado. Un error de conexión
    (SinConexion) sí detiene el ciclo."""
    lector, escritor = url_lector(env), url_escritor(env)
    kpis, muestras, anomalias = alertas.leer(lector, metricas=alertas.metricas_de_muestra(d))
    ignorar = (env.get("ALERTAS_SIN_MUESTRA_MINIMA") or "").strip() == "1"
    if ignorar:
        avisar(
            "AVISO: ALERTAS_SIN_MUESTRA_MINIMA=1: las alertas ignoran la muestra mínima de "
            "atlantida.yml (solo para probar la plataforma a escala reducida, nunca para analizar)."
        )
    if mes is not None:
        alertas.comprobar_mes(mes, kpis)
        avisar(f"Reglas mensuales evaluadas en el mes {mes} (MES), no en el último mes cerrado.")
    disparos = alertas.evaluar(d, kpis, anomalias, muestras, ignorar, mes=mes)
    registros = alertas.registrar(escritor, disparos, aplicacion, espera, avisar, env)
    estado = alertas.estados(escritor, [i for i, _, _ in registros])
    resumen = ResumenCiclo(disparos, sum(1 for *_, n in registros if n))
    pendientes = [(i, x) for i, x, _ in registros if x.accion_id and estado.get(i) != "revertida"]
    if not acciones or not pendientes:
        return resumen

    def saltar(i: int, x: alertas.Disparo, e: Exception) -> None:
        motivo = _motivo(x, e)
        avisar(f"Acción saltada: {motivo}")
        resumen.saltadas.append(motivo)
        alertas.marcar(
            escritor,
            i,
            "saltada",
            str(e),
            aplicacion=aplicacion,
            espera=espera,
            avisar=avisar,
            env=env,
        )

    try:
        url_pms = url_pms_reverse(env)
    except ErrorAccion as e:  # sin rol pms_reverse, ORIGEN_PMS o PMS_PRACTICAS_DB no válidos
        for i, x in pendientes:
            saltar(i, x, e)
        if not isinstance(e, SinRolReverse):
            resumen.fallos.append(str(e))
        return resumen
    cand = pd.DataFrame(columns=["huesped_id", "huesped_golden_id", "es_alto_valor", "grupo"])
    tablas = {a.id: a.regla_pms.tabla for a in d.acciones if a.regla_pms}
    if any(tablas.get(x.accion_id) == "guest_flag" for _, x in pendientes):
        cand = reverse_etl.candidatos(lector)
    api = practicas.origen(env) == "api"
    for n, (i, x) in enumerate(pendientes):
        try:
            # Contexto leído justo antes de cada lote: lo recién escrito cuenta para el siguiente.
            ctx = reverse_etl.leer_contexto(url_pms, env)
        except ReverseEtlNoDisponible as e:  # sin PMS de prácticas: ningún lote puede ir
            for j, y in pendientes[n:]:
                saltar(j, y, e)
            resumen.no_disponible = str(e)
            return resumen
        except ErrorAccion as e:
            saltar(i, x, e)
            if isinstance(e, ErrorBase):
                resumen.fallos.append(_motivo(x, e))
            continue
        if api and n == 0:  # F15: una vez por ciclo
            aviso = practicas.aviso_antiguedad(practicas.ultimo_corte(lector, env), ctx.instante)
            if aviso:
                avisar(aviso)
        try:
            plan = reverse_etl.planificar(d, x, i, ctx, cand)
            # F5: la guarda de la referencia juzga el plan antes de aplicarlo, también en simulado.
            tope = reverse_etl._tope(None, env)
            plan = reverse_etl.rechazar_si_no_vale(d, x, i, plan, ctx, cand, tope)
            resultado = reverse_etl.aplicar(
                plan,
                url_pms,
                escritor,
                ctx,
                aplicacion,
                escribir=escribir,
                espera=espera,
                avisar=avisar,
                env=env,
            )
        except ErrorAccion as e:  # p. ej. LoteDemasiadoGrande o PmsOcupado: se salta y se sigue
            saltar(i, x, e)
            if isinstance(e, LoteRechazado | ErrorBase):
                resumen.fallos.append(_motivo(x, e))
            continue
        resumen.resultados.append(_con_cerradas_hoy(resultado, d, x, ctx))
    return resumen


def _con_cerradas_hoy(res: reverse_etl.Resultado, d, x, ctx) -> reverse_etl.Resultado:
    """El resultado con el aviso de las reglas cerradas hoy cuando el lote sale sin filas nuevas
    (M4 de la T12): «SIN CAMBIOS» tras revertir el mismo día del reloj no parece aplicado."""
    if res.escritas or res.planificadas:
        return res
    return dataclasses.replace(res, cerradas_hoy=reverse_etl.cerradas_hoy(d, x, ctx))


ALERTA_EJERCICIO = reverse_etl.ALERTA_EJERCICIO
AMBITO_EJERCICIO = reverse_etl.AMBITO_EJERCICIO
CONTEXTO_EJERCICIO = "ejercicio: disparo forzado, no es una alerta"
SOLO_PRACTICAS = "el disparo de ejercicio solo escribe en tu PMS de prácticas"


def disparo_de_ejercicio(d, ctx: reverse_etl.ContextoPms) -> alertas.Disparo:
    """El disparo fijo del Paso 4 del laboratorio L11: la acción A1 sobre toda la cadena en el mes
    de hoy del reloj del PMS, sin valor ni umbral (no se lee ningún KPI)."""
    a = next(x for x in d.acciones if x.id == reverse_etl.ACCION_EJERCICIO)
    return alertas.Disparo(
        ALERTA_EJERCICIO,
        a.kpi_exito,
        AMBITO_EJERCICIO,
        ctx.hoy.strftime("%Y-%m"),
        None,
        None,
        a.id,
        a.responsable,
        CONTEXTO_EJERCICIO,
    )


def ejecutar_ejercicio(
    d,
    escribir: bool,
    aplicacion: str,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
    espera: float = 1800.0,
) -> ResumenCiclo:
    """El disparo de ejercicio (make accion-ejercicio): un lote de A1 forzado, rotulado
    «ejercicio», para practicar el reverse ETL sin depender de ningún dato ni de que salte una
    regla. Solo contra tu PMS de prácticas (con ORIGEN_PMS=pms o sin su marca,
    ReverseEtlNoDisponible, sin conectar a otra base). Se planifica con la pieza accion, pasa la
    guarda y se aplica como cualquier lote (lote EJERCICIO-CADENA-<mes>), pero no se registra en
    meta.alerta ni cuenta en el impacto ni en el panel."""
    if practicas.origen(env) != "api":
        raise ReverseEtlNoDisponible(
            f"{SOLO_PRACTICAS} (ORIGEN_PMS=api): con un PMS local, usa make accion."
        )
    url_pms = url_pms_reverse(env)  # con la API, siempre la base de prácticas validada
    ctx = reverse_etl.leer_contexto(url_pms, env)
    if not str(ctx.epoca).startswith(practicas.PREFIJO_EPOCA):
        raise ReverseEtlNoDisponible(f"{SOLO_PRACTICAS}: {practicas.NO_EXISTE}")
    escritor = url_escritor(env)
    aviso = practicas.aviso_antiguedad(practicas.ultimo_corte(url_lector(env), env), ctx.instante)
    if aviso:
        avisar(aviso)
    x = disparo_de_ejercicio(d, ctx)
    resumen = ResumenCiclo([x], 0)
    cand = pd.DataFrame(columns=["huesped_id", "huesped_golden_id", "es_alto_valor", "grupo"])
    try:
        plan = reverse_etl.planificar(d, x, None, ctx, cand)
        tope = reverse_etl._tope(None, env)
        plan = reverse_etl.rechazar_si_no_vale(d, x, None, plan, ctx, cand, tope)
        resultado = reverse_etl.aplicar(
            plan,
            url_pms,
            escritor,
            ctx,
            aplicacion,
            escribir=escribir,
            espera=espera,
            avisar=avisar,
            env=env,
        )
    except ReverseEtlNoDisponible:
        raise
    except ErrorAccion as e:
        motivo = _motivo(x, e)
        avisar(f"Acción saltada: {motivo}")
        resumen.saltadas.append(motivo)
        if isinstance(e, LoteRechazado | ErrorBase):
            resumen.fallos.append(motivo)
        return resumen
    resumen.resultados.append(_con_cerradas_hoy(resultado, d, x, ctx))
    return resumen


def ejecutar_impacto(
    d,
    aplicacion: str,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
    espera: float = 1800.0,
) -> list[FilaEvaluacion]:
    """Evalúa el impacto de todas las acciones y lo publica en meta.accion_evaluacion."""
    filas = publicar.evaluar_todo(d, url_lector(env))
    publicar.publicar(url_escritor(env), filas, aplicacion, espera, avisar, d)
    return filas
