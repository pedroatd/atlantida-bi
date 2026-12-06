"""Reverse ETL (capítulos 13 y 20): devuelve al PMS la acción de una alerta. Solo escribe las
dos tablas del contrato (guest_flag y rate_restriction) con el rol pms_reverse, y nunca toca las
filas del simulador (RLS del PMS: solo puede escribir filas con set_by «almacen:…»). Propiedades:

* Simulado por omisión: sin escribir=True solo cuenta lo que haría. Con ORIGEN_PMS=api (la API
  del profesor es de solo lectura) solo lee y escribe tu PMS de prácticas (practicas.py): una
  base marcada, nunca PMS_DB; sin ella, ReverseEtlNoDisponible.
* Idempotente: omite reglas ya vigentes y huéspedes ya marcados (en el PMS o, por golden record,
  ya_vip en el almacén), e inserta con ON CONFLICT DO NOTHING; dos ejecuciones de la misma
  alerta no duplican nada y nunca sobrescriben una marca ajena.
* Auditado en dos fases y conciliable: cada fila que se va a insertar, cerrar o borrar se audita
  antes en meta.accion_pms como «pendiente» (con su lote y la época de la siembra); después se
  escribe el PMS (las filas llevan el lote en set_by = «almacen:<lote>»); por último la auditoría
  pasa a «aplicada» o «fallida». Nunca se borra auditoría. Si algo se corta entre medias (un
  proceso muerto, un ack perdido), conciliar al empezar aplicar, revertir o el estado mira en el
  PMS, que manda, si cada fila pendiente está o no: nunca hay una fila del almacén en el PMS sin
  su rastro en meta, ni dos rastros vivos de la misma fila.
* Reversible: revertir cierra las reglas (to_date = hoy) y borra las marcas del lote; solo las
  filas que escribió el almacén (borrar, solo en guest_flag). Las filas auditadas en otra
  siembra se marcan «obsoleta» con --olvidar, sin confundirlas con las de la siembra actual.
* Acotado: cada transacción en el PMS fija su lock_timeout y su statement_timeout (SET LOCAL; no
  depende del ajuste del rol, que el propio rol podría quitarse) y nunca bloquea tablas enteras.
  Un lote de más de ACCION_MAX_FILAS filas no se escribe.
* Con el reloj simulado: set_at, created_at y updated_at son el instante de sim.reloj.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd
import psycopg
from atlantida_el.secretos import enmascarar
from psycopg.types.json import Jsonb

from . import piezas, practicas
from .alertas import Disparo, actualizar_estado
from .conexiones import cerrojo_almacen, comprobar_destino, conectar
from .errores import (
    EpocaDistinta,
    ErrorAccion,
    ErrorBase,
    LoteDemasiadoGrande,
    LoteDesconocido,
    PlanRechazado,
    PmsOcupado,
)
from .impacto import DID

TOPE_FILAS = 20000  # holgado para el lote mayor medido (A7)
LOCK_TIMEOUT = "5s"
STATEMENT_TIMEOUT = "30s"
ALERTA_EJERCICIO = "EJERCICIO"
"""El disparo de ejercicio del laboratorio L11 (make accion-ejercicio): no es una alerta."""
ACCION_EJERCICIO = "A1"
AMBITO_EJERCICIO = "CADENA"
PREFIJO_EJERCICIO = f"{ALERTA_EJERCICIO}-"
"""Sus lotes se llaman EJERCICIO-CADENA-<mes> (nombre_lote): ni cuentan como tratamiento en el
impacto ni salen en el panel."""


@dataclass(frozen=True)
class ContextoPms:
    epoca: str
    instante: datetime
    hoy: date
    hoteles: dict[str, int]
    canales_ota: list[int]
    reglas_vigentes: set[tuple[int, int, str]] = field(default_factory=set)
    marcados: set[tuple[int, str]] = field(default_factory=set)
    cerradas_hoy: set[tuple[int, int, str]] = field(default_factory=set)
    """Las reglas vigentes con to_date igual a hoy (p. ej., un lote revertido hoy): siguen vigentes
    hasta el final del día del reloj."""


@dataclass(frozen=True)
class FilaPms:
    tabla: str
    clave: dict
    fila: dict


@dataclass(frozen=True)
class Plan:
    lote: str
    accion_id: str
    alerta_ref: int | None
    filas: list[FilaPms]
    omitidas: int
    tabla: str | None = None
    excluidos: tuple[str, ...] = ()
    """Hoteles que la acción automática no toca por ser de control («TEJ (control de A1…)»)."""
    extendidos: tuple[str, ...] = ()
    """Antiguos hoteles de control de la acción a los que se extiende tras cerrar su evaluación."""


@dataclass(frozen=True)
class Resultado:
    """Lo que hizo (o, simulado, haría) un lote: ``planificadas`` son las filas nuevas que el plan
    escribiría en ``tabla``; ``escritas``, las que de verdad entraron en el PMS."""

    lote: str
    simulado: bool
    escritas: int
    omitidas: int
    planificadas: int = 0
    tabla: str | None = None
    excluidos: tuple[str, ...] = ()
    extendidos: tuple[str, ...] = ()
    accion_id: str | None = None
    cerradas_hoy: bool = False
    """Alguna fila omitida es una regla cerrada hoy (sigue vigente hasta el final del día)."""


def filas(n: int) -> str:
    """«1 fila», «3 filas»."""
    return f"{n} fila" if n == 1 else f"{n} filas"


def describir(res: Resultado, env: Mapping[str, str] = os.environ) -> str:
    """Una línea por lote para la orden y para Dagster: qué escribiría (simulado) o qué escribió;
    sin filas nuevas no dice «escrito» ni sugiere revertir. Con ORIGEN_PMS=api, «tu PMS de
    prácticas» (F22). En guest_flag no cuenta las marcas que ya estaban (solo el total que
    escribiría); en rate_restriction, sí las reglas ya vigentes. Un lote del disparo de ejercicio
    remite a make accion-ejercicio."""
    try:
        api = practicas.origen(env) == "api"
    except ErrorAccion:  # un ORIGEN_PMS no válido ya lo niega la conexión; aquí solo se describe
        api = False
    destino = "tu PMS de prácticas" if api else "tu PMS"
    orden = "make accion-ejercicio" if res.lote.startswith(PREFIJO_EJERCICIO) else "make accion"
    donde = f" en {res.tabla}" if res.tabla else ""
    resto = ""
    if res.excluidos:
        resto += "; sin tocar los hoteles de control: " + ", ".join(res.excluidos)
    if res.extendidos:
        resto += (
            f"; extiende {res.accion_id or 'la acción'} a sus antiguos hoteles de control "
            f"(evaluación cerrada): " + ", ".join(res.extendidos)
        )
    if res.tabla == "guest_flag":
        ya = "sin repetir las marcas que ya estaban"
    else:
        ya = f"{filas(res.omitidas)} ya presentes"
    presentes = ya + resto
    if res.simulado:
        if not res.planificadas:
            return f"SIMULADO lote {res.lote}: nada que escribir ({presentes})."
        return (
            f"SIMULADO lote {res.lote}: escribiría {filas(res.planificadas)}{donde} ({presentes}); "
            f"nada escrito. Para escribir en {destino}: {orden} ESCRIBIR=1"
        )
    if not res.escritas:
        # Sin recuento de lo que ya estaba (M-1, M4 de la T12).
        if res.tabla != "guest_flag" and res.cerradas_hoy:
            rehacer = (
                "para repetirlo, rehaz tu PMS de prácticas con make pms-practicas"
                if api
                else "para repetirlo, espera al día siguiente del reloj"
            )
            ya = (
                "hay filas ya presentes o cerradas hoy: una regla revertida sigue vigente hasta el "
                f"final del día del reloj; {rehacer}"
            )
        elif res.tabla != "guest_flag":
            ya = "sus filas ya estaban"
        return f"SIN CAMBIOS lote {res.lote}: ninguna fila nueva ({ya}{resto})."
    return (
        f"ESCRITO lote {res.lote}: {filas(res.escritas)}{donde} ({presentes}). "
        f"Para deshacerlo: make revertir LOTE={res.lote} ESCRIBIR=1"
    )


def nombre_lote(x: Disparo) -> str:
    return f"{x.alerta_id}-{x.ambito}-{x.periodo_id}"


def set_by(lote: str) -> str:
    return f"almacen:{lote}"


# --- Conexiones y errores -----------------------------------------------------------------------


def _conectar_pms(url_pms: str, env: Mapping[str, str] = os.environ) -> psycopg.Connection:
    """Con ORIGEN_PMS=api, solo una base de prácticas válida, existente y marcada (cada lectura y
    cada escritura del PMS pasa por aquí); con pms, el PMS local."""
    if practicas.origen(env) == "api":
        return practicas.conectar_reverse(url_pms, env)
    return conectar(url_pms, "el PMS", "PMS_REVERSE_PASSWORD", env)


def _limitar(c: psycopg.Connection, solo_lectura: bool = False) -> None:
    """Abre la transacción con sus propios límites: no espera más de LOCK_TIMEOUT por un bloqueo
    ni más de STATEMENT_TIMEOUT por una sentencia, diga lo que diga la sesión del rol."""
    if solo_lectura:
        c.execute("set transaction read only")
    c.execute(f"set local lock_timeout = '{LOCK_TIMEOUT}'")
    c.execute(f"set local statement_timeout = '{STATEMENT_TIMEOUT}'")


@contextmanager
def _errores_pg(destino: str, env: Mapping[str, str]) -> Iterator[None]:
    """Un error de PostgreSQL a media acción se convierte en ErrorAccion (el ciclo salta ese lote)
    con las claves enmascaradas y sin encadenar la excepción original."""
    try:
        yield
    except (psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled) as exc:
        detalle = enmascarar(str(exc).splitlines()[0], env)
        error: ErrorAccion = PmsOcupado(
            f"{destino} está ocupado (otro proceso bloquea la tabla más de {LOCK_TIMEOUT} o la "
            f"sentencia supera {STATEMENT_TIMEOUT}); no se ha escrito nada: vuelve a intentarlo. "
            f"Detalle: {detalle}"
        )
    except psycopg.Error as exc:
        detalle = enmascarar(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, env)
        que_hacer = _que_hacer(exc, destino)
        error = ErrorBase(f"Error de PostgreSQL en {destino}: {detalle}. {que_hacer}")
    else:
        return
    raise error from None


_SIN_TABLAS = (
    psycopg.errors.UndefinedTable,
    psycopg.errors.UndefinedColumn,
    psycopg.errors.InvalidSchemaName,
)


def _que_hacer(exc: psycopg.Error, destino: str) -> str:
    """Qué hacer ante un error de PostgreSQL que no es un bloqueo (E2 de la aceptación del L11)."""
    if isinstance(exc, _SIN_TABLAS):
        if destino == "el DWH":
            return "Migra el almacén con make -C platform up y repite la orden."
        return (
            "Esa base no es un PMS completo: si cargas de la API del profesor, pon ORIGEN_PMS=api "
            "en platform/.env y crea tu PMS de prácticas (make -C platform pms-practicas); si "
            "tienes un PMS local, revisa PMS_DB en platform/.env."
        )
    return "Revisa el detalle y repite la orden (make -C platform accion-estado lista lo escrito)."


def _tope(tope: int | None, env: Mapping[str, str]) -> int:
    if tope is not None:
        return tope
    texto = (env.get("ACCION_MAX_FILAS") or "").strip()
    try:
        return int(texto) if texto else TOPE_FILAS
    except ValueError:
        raise ErrorAccion(
            f"ACCION_MAX_FILAS debe ser un número entero de filas, no {texto!r}."
        ) from None


# --- Lectura ------------------------------------------------------------------------------------


def leer_contexto(url_pms: str, env: Mapping[str, str] = os.environ) -> ContextoPms:
    """Reloj, época de la siembra, hoteles, canales OTA, reglas vigentes y marcas del PMS (una
    transacción de lectura con sus límites)."""
    with _errores_pg("el PMS", env), _conectar_pms(url_pms, env) as c:
        _limitar(c, solo_lectura=True)
        epoca, instante, hoy = c.execute(
            "select sembrado_en, corte, (corte at time zone 'Atlantic/Canary')::date "
            "from sim.reloj where id = 1"
        ).fetchone()
        hoteles = dict(c.execute("select code, hotel_id from hotel").fetchall())
        ota = [
            i
            for (i,) in c.execute(
                "select channel_id from channel where channel_type = 'ota' order by channel_id"
            )
        ]
        vigentes = set(
            c.execute(
                "select hotel_id, channel_id, rule from rate_restriction "
                "where from_date <= %s and (to_date is null or to_date >= %s)",
                (hoy, hoy),
            ).fetchall()
        )
        cerradas = set(
            c.execute(
                "select hotel_id, channel_id, rule from rate_restriction "
                "where from_date <= %s and to_date = %s",
                (hoy, hoy),
            ).fetchall()
        )
        marcados = set(c.execute("select guest_id, flag from guest_flag").fetchall())
    return ContextoPms(epoca, instante, hoy, hoteles, ota, vigentes, marcados, cerradas)


def candidatos(url_lector: str, env: Mapping[str, str] = os.environ) -> pd.DataFrame:
    """Fichas del PMS de cada huésped del golden record con su valor, grupo y si ya es VIP."""
    with conectar(url_lector, "el DWH", "BI_READER_PASSWORD", env) as c:
        filas = c.execute(
            "select huesped_id, huesped_golden_id, es_alto_valor, grupo, ya_vip "
            "from marts_marketing.mkt_valor_huesped order by huesped_golden_id, huesped_id"
        ).fetchall()
    return pd.DataFrame(
        filas, columns=["huesped_id", "huesped_golden_id", "es_alto_valor", "grupo", "ya_vip"]
    )


# --- Plan (puro) --------------------------------------------------------------------------------


def controles_protegidos(d, accion, hoy: date) -> dict[str, str]:
    """Hoteles de control que la acción automática no toca, con su motivo: los de cualquier
    acción con diferencias en diferencias (también la propia) cuya evaluación sigue abierta en
    «hoy», es decir, hasta el corte de su ventana, también si aún no ha empezado. Escribir la
    regla en un hotel de control mientras se mide lo trataría y destruiría el contrafactual de esa
    comparación; cerrada la evaluación, la regla puede extenderse a esos hoteles."""
    out: dict[str, str] = {}
    for a in d.acciones:
        if a.hoteles_control and a.metodo_evaluacion == DID and hoy <= a.evaluacion.corte:
            for h in a.hoteles_control:
                out.setdefault(
                    h, f"control de {a.id}, evaluación abierta hasta el {a.evaluacion.corte}"
                )
    return out


def cerradas_hoy(d, x: Disparo, ctx: ContextoPms) -> bool:
    """¿Alguna fila que el plan del disparo omitiría por vigente es una regla cerrada hoy? (un
    lote revertido el mismo día del reloj: su regla sigue vigente hasta el final del día). Solo en
    rate_restriction, en el ámbito del disparo sin los controles protegidos y en un canal OTA."""
    accion = next((a for a in d.acciones if a.id == x.accion_id), None)
    if accion is None or accion.regla_pms is None or not ctx.cerradas_hoy:
        return False
    if accion.regla_pms.tabla != "rate_restriction":
        return False
    codigos = sorted(ctx.hoteles) if x.ambito == "CADENA" else [x.ambito]
    protegidos = controles_protegidos(d, accion, ctx.hoy)
    hoteles = {ctx.hoteles[c] for c in codigos if c in ctx.hoteles and c not in protegidos}
    return any(
        h in hoteles and c in ctx.canales_ota and r == accion.regla_pms.valor
        for h, c, r in ctx.cerradas_hoy
    )


def extensiones(accion, hoy: date, codigos: list[str]) -> list[str]:
    """Hoteles de control de la propia acción en los que la regla se escribe porque su evaluación
    ya se cerró: la acción se extiende más allá del piloto («TEJ»)."""
    if not accion.hoteles_control or hoy <= accion.evaluacion.corte:
        return []
    return [c for c in codigos if c in accion.hoteles_control]


def planificar(d, x: Disparo, alerta_ref: int | None, ctx: ContextoPms, cand: pd.DataFrame) -> Plan:
    """Filas que la acción de la alerta escribiría en el PMS, sin las que ya están: las calcula la
    pieza accion del laboratorio L11 (plan.planificar), cargada al usarla. Sin la pieza (sin
    completar, rota o que no importa), PiezaNoDisponible: el ciclo salta el lote. La pieza recibe
    copias de la definición, del contexto y de los candidatos: si las cambia, la guarda
    (validar_plan) y aplicar siguen juzgando con los originales."""
    accion = next(a for a in d.acciones if a.id == x.accion_id)
    if accion.regla_pms.tabla == "guest_flag" and "ya_vip" not in cand.columns:
        raise ValueError("candidatos sin la columna ya_vip: léelos con reverse_etl.candidatos")
    copia_d = d.model_copy(deep=True) if hasattr(d, "model_copy") else copy.deepcopy(d)
    return piezas.llamar(
        "accion", "planificar", copia_d, x, alerta_ref, copy.deepcopy(ctx), cand.copy(deep=True)
    )


# --- La guarda del plan (completa, de la referencia) --------------------------------------------

COLUMNAS_PLAN = {
    "rate_restriction": frozenset(
        {
            "hotel_id",
            "channel_id",
            "rate_plan_id",
            "from_date",
            "to_date",
            "rule",
            "parametro",
            "set_at",
            "set_by",
            "created_at",
            "updated_at",
        }
    ),
    "guest_flag": frozenset(
        {"guest_id", "flag", "reason", "set_at", "set_by", "created_at", "updated_at"}
    ),
}
"""Columnas exactas que escribe cada fila del plan (un subconjunto fijo de contrato_pms.yml): el
SQL de _insertar las interpola, así que ningún nombre de columna lo decide la pieza."""
CLAVES_PLAN = {
    "rate_restriction": {
        "hotel_id": int,
        "channel_id": int,
        "rate_plan_id": type(None),
        "from_date": str,
        "rule": str,
    },
    "guest_flag": {"guest_id": int, "flag": str},
}
"""Claves de cada fila con sus tipos (las de la auditoría y de la reversión)."""
TOPE_SUPERADO = "el lote supera el tope de filas (ACCION_MAX_FILAS)"
_MARCAS_DE_TIEMPO = ("set_at", "created_at", "updated_at")


def _del_tipo(valor, tipo: type) -> bool:
    """Del tipo exacto: ni bool por int ni una subclase (con un __eq__ a medida pasaría)."""
    return type(valor) is tipo


def _candidatos_por_id(cand: pd.DataFrame) -> dict[int, tuple[bool, str, bool]] | None:
    if not {"huesped_id", "es_alto_valor", "grupo", "ya_vip"} <= set(cand.columns):
        return None
    return {
        int(h): (bool(e), str(g), bool(v))
        for h, e, g, v in zip(
            cand.huesped_id, cand.es_alto_valor, cand.grupo, cand.ya_vip, strict=True
        )
    }


def validar_plan(
    d,
    x: Disparo,
    alerta_ref: int | None,
    plan: Plan,
    ctx: ContextoPms,
    cand: pd.DataFrame,
    tope: int,
) -> list[str]:
    """La guarda de la escritura: juzga el plan de un lote con las reglas de la referencia (las del
    README, apartado 3), nunca con las de la pieza que lo calculó. Devuelve una línea por regla
    incumplida (vacía si el plan se puede escribir), sin nombrar hoteles ni huéspedes ni dar
    cifras. La llama ciclo.ejecutar_ciclo entre planificar y aplicar, también en simulado."""
    problemas: list[str] = []

    def mal(texto: str) -> None:
        if texto not in problemas:
            problemas.append(texto)

    if type(plan) is not Plan:  # exacto: una subclase podría cambiar lo que se lee después
        return ["planificar debe devolver un reverse_etl.Plan"]
    accion = next((a for a in d.acciones if a.id == x.accion_id), None)
    if accion is None or accion.regla_pms is None:
        return ["la alerta no cita una acción de reverse ETL de atlantida.yml"]
    regla = accion.regla_pms
    if x.alerta_id == ALERTA_EJERCICIO:
        if not str(ctx.epoca).startswith(practicas.PREFIJO_EPOCA):
            mal("el disparo de ejercicio solo escribe en tu PMS de prácticas")
        fijos = x.accion_id == ACCION_EJERCICIO and x.ambito == AMBITO_EJERCICIO
        if not fijos or alerta_ref is not None:
            mal("el disparo de ejercicio solo admite su acción y su ámbito fijos")
    if plan.accion_id != x.accion_id:
        mal("el plan es de otra acción que la de la alerta")
    if plan.alerta_ref != alerta_ref:
        mal("el plan no lleva la alerta que lo dispara (alerta_ref)")
    if plan.tabla != regla.tabla:
        mal("el plan escribe en otra tabla que la de la regla_pms de la acción")
    if plan.lote != nombre_lote(x):
        mal("el lote debe llamarse como el disparo (reverse_etl.nombre_lote)")
    if not _del_tipo(plan.omitidas, int) or plan.omitidas < 0:
        mal("omitidas debe ser un número entero de filas, no negativo")
    for nombre in ("excluidos", "extendidos"):
        valor = getattr(plan, nombre)
        if not isinstance(valor, (tuple, list)) or not all(isinstance(v, str) for v in valor):
            mal(f"{nombre} debe ser una tupla de textos")
    if not isinstance(plan.filas, list):
        mal("filas debe ser una lista de reverse_etl.FilaPms")
        return problemas
    if len(plan.filas) > tope:
        mal(TOPE_SUPERADO)
    columnas, claves = COLUMNAS_PLAN.get(regla.tabla), CLAVES_PLAN.get(regla.tabla)
    if columnas is None:
        mal("la acción escribe en una tabla que no es del contrato del reverse ETL")
        return problemas
    ambito, protegidos, por_id = set(), set(), None
    if regla.tabla == "rate_restriction":
        codigos = sorted(ctx.hoteles) if x.ambito == "CADENA" else [x.ambito]
        ambito = {ctx.hoteles[c] for c in codigos if c in ctx.hoteles}
        protegidos = {
            ctx.hoteles[c] for c in controles_protegidos(d, accion, ctx.hoy) if c in ctx.hoteles
        }
    else:
        por_id = _candidatos_por_id(cand)
        if por_id is None and plan.filas:
            mal("faltan los candidatos del almacén (reverse_etl.candidatos) para juzgar las marcas")
            por_id = {}
    instante = (ctx.instante, ctx.instante.isoformat())
    vistas: set[tuple] = set()
    for f in plan.filas:
        if type(f) is not FilaPms:
            mal("cada fila del plan debe ser un reverse_etl.FilaPms")
            continue
        if f.tabla != regla.tabla:
            mal("una fila escribe en otra tabla que la de la regla_pms de la acción")
            continue
        if type(f.clave) is not dict or type(f.fila) is not dict:
            mal("la clave y la fila de cada FilaPms son diccionarios")
            continue
        if set(f.fila) != columnas:
            mal(f"cada fila de {regla.tabla} escribe exactamente las columnas de COLUMNAS_PLAN")
            continue
        if set(f.clave) != set(claves):
            mal(f"la clave de cada fila de {regla.tabla} tiene exactamente las de CLAVES_PLAN")
            continue
        if not all(_del_tipo(f.clave[k], t) for k, t in claves.items()):
            mal(f"la clave de cada fila de {regla.tabla} lleva los tipos de CLAVES_PLAN")
            continue
        if any(f.fila[k] != f.clave[k] for k in claves):
            mal("cada fila repite su clave con los mismos valores")
            continue
        if not _del_tipo(f.fila["set_by"], str) or f.fila["set_by"] != set_by(plan.lote):
            mal("set_by debe ser el del lote (reverse_etl.set_by)")
        if any(
            not any(_del_tipo(f.fila[k], type(i)) and f.fila[k] == i for i in instante)
            for k in _MARCAS_DE_TIEMPO
        ):
            mal("set_at, created_at y updated_at son el instante del reloj del PMS")
        k = tuple(f.clave[c] for c in claves)
        if k in vistas:
            mal("una clave se repite en el plan")
        vistas.add(k)
        if regla.tabla == "rate_restriction":
            if f.clave["rule"] != regla.valor:
                mal("rule debe ser el valor de la regla_pms de la acción")
            parametro = f.fila["parametro"]
            if not _del_tipo(parametro, type(regla.parametro)) or parametro != regla.parametro:
                mal("parametro debe ser el de la regla_pms de la acción")
            if f.fila["to_date"] is not None:
                mal("to_date debe ser nulo: la regla queda vigente hasta que se revierta")
            if f.clave["from_date"] != ctx.hoy.isoformat():
                mal("from_date debe ser la fecha de hoy del reloj del PMS")
            if f.clave["hotel_id"] not in ambito:
                mal("una fila escribe en un hotel fuera del ámbito del disparo")
            elif f.clave["hotel_id"] in protegidos:
                mal("una fila escribe en un hotel de control con su evaluación abierta")
            if f.clave["channel_id"] not in ctx.canales_ota:
                mal("una fila escribe en un canal que no es OTA")
            if (f.clave["hotel_id"], f.clave["channel_id"], f.clave["rule"]) in ctx.reglas_vigentes:
                mal("una fila repite una regla ya vigente en el PMS")
        else:
            if f.clave["flag"] != regla.valor:
                mal("flag debe ser el valor de la regla_pms de la acción")
            if not _del_tipo(f.fila["reason"], str) or not f.fila["reason"].strip():
                mal("reason es un texto que explica la marca")
            datos = (por_id or {}).get(f.clave["guest_id"])
            if datos is None:
                mal("una fila marca a un huésped que no está entre los candidatos del almacén")
            else:
                alto_valor, grupo, ya_vip = datos
                if not alto_valor:
                    mal("una fila marca a un huésped que no es de alto valor")
                if grupo != "tratamiento":
                    mal("una fila marca a un huésped que no es del grupo de tratamiento")
                if ya_vip:
                    mal("una fila marca a un huésped que ya es VIP en el almacén")
            if (f.clave["guest_id"], f.clave["flag"]) in ctx.marcados:
                mal("una fila repite una marca que ya está en el PMS")
    return problemas


def rechazar_si_no_vale(
    d, x: Disparo, alerta_ref: int | None, plan, ctx: ContextoPms, cand: pd.DataFrame, tope: int
):
    """El plan que se puede aplicar: una copia propia (filas y diccionarios nuevos), validada.
    PlanRechazado si la guarda encuentra algún problema. El tope no cuenta aquí: lo aplica
    aplicar (LoteDemasiadoGrande), que se salta sin contar como plan rechazado."""
    plan = _congelar(plan)
    problemas = [
        p for p in validar_plan(d, x, alerta_ref, plan, ctx, cand, tope) if p != TOPE_SUPERADO
    ]
    if problemas:
        raise PlanRechazado(problemas)
    return plan


def _congelar(plan):
    """Copia de un Plan bien formado (lo que se valida es lo que se aplica); otra cosa, tal cual:
    la guarda la rechaza."""
    if type(plan) is not Plan or type(plan.filas) is not list:
        return plan
    if not all(
        type(f) is FilaPms and type(f.clave) is dict and type(f.fila) is dict for f in plan.filas
    ):
        return plan
    filas = [FilaPms(f.tabla, dict(f.clave), dict(f.fila)) for f in plan.filas]
    return Plan(
        plan.lote,
        plan.accion_id,
        plan.alerta_ref,
        filas,
        plan.omitidas,
        plan.tabla,
        tuple(plan.excluidos) if isinstance(plan.excluidos, (tuple, list)) else plan.excluidos,
        tuple(plan.extendidos) if isinstance(plan.extendidos, (tuple, list)) else plan.extendidos,
    )


# --- Auditoría en dos fases y conciliación ------------------------------------------------------


def _paso(nombre: str) -> None:
    """Frontera entre fases («tras_pendiente», «tras_pms», «tras_commit_pms» y sus «rev_…»): las
    pruebas inyectan aquí caídas del proceso y errores del cliente. No hace nada."""


def _insertar(c: psycopg.Connection, f: FilaPms) -> bool:
    cols = list(f.fila)
    sql = (
        f"insert into public.{f.tabla} ({', '.join(cols)}) "
        f"values ({', '.join(['%s'] * len(cols))}) on conflict do nothing returning 1"
    )
    return c.execute(sql, [f.fila[k] for k in cols]).fetchone() is not None


def _fila_pms(c: psycopg.Connection, tabla: str, clave: dict, origen: str) -> tuple | None:
    """La fila de «clave» escrita por «origen» en el PMS ((to_date,) en rate_restriction) o
    None."""
    if tabla == "rate_restriction":
        return c.execute(
            "select to_date from public.rate_restriction where hotel_id = %s and channel_id = %s "
            "and rate_plan_id is not distinct from %s and from_date = %s and rule = %s "
            "and set_by = %s",
            (
                clave["hotel_id"],
                clave["channel_id"],
                clave["rate_plan_id"],
                clave["from_date"],
                clave["rule"],
                origen,
            ),
        ).fetchone()
    return c.execute(
        "select null from public.guest_flag where guest_id = %s and flag = %s and set_by = %s",
        (clave["guest_id"], clave["flag"], origen),
    ).fetchone()


def _auditar(
    c: psycopg.Connection,
    plan: Plan,
    filas: list[FilaPms],
    operacion: str,
    epoca: str,
    aplicacion: str,
    estado: str = "pendiente",
) -> list[int | None]:
    """Una fila de auditoría por fila del PMS. Devuelve sus id; None si ya había una fila viva de
    auditoría para esa misma fila del PMS (índice único accion_pms_viva): no se duplica."""
    salida = []
    for f in filas:
        fila = c.execute(
            "insert into meta.accion_pms "
            "(lote, alerta_ref, accion_id, epoca, tabla, clave, operacion, fila, aplicacion, "
            "estado) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict do nothing returning id",
            (
                plan.lote,
                plan.alerta_ref,
                plan.accion_id,
                epoca,
                f.tabla,
                Jsonb(f.clave),
                operacion,
                Jsonb(f.fila),
                aplicacion,
                estado,
            ),
        ).fetchone()
        salida.append(fila[0] if fila else None)
    return salida


def _marcar(c: psycopg.Connection, ids: list[int], estado: str) -> None:
    """Resuelve auditoría pendiente (solo pendiente: nunca reescribe una resolución)."""
    if ids:
        c.execute(
            "update meta.accion_pms set estado = %s where id = any(%s) and estado = 'pendiente'",
            (estado, ids),
        )


def _cerrar_insert(c: psycopg.Connection, lote: str, epoca: str, tabla: str, clave: dict) -> None:
    """La fila insertada ya no está viva en el PMS (cerrada, borrada o ausente)."""
    c.execute(
        "update meta.accion_pms set revertida_en = now() where lote = %s and epoca = %s "
        "and tabla = %s and clave = %s and operacion = 'insert' and estado = 'aplicada' "
        "and revertida_en is null",
        (lote, epoca, tabla, Jsonb(clave)),
    )


def _estado_tras_revertir(c: psycopg.Connection, lote: str, alerta_ref: int | None) -> None:
    vivas = c.execute(
        "select count(*) from meta.accion_pms where lote = %s and operacion = 'insert' "
        "and revertida_en is null and estado in ('pendiente', 'aplicada')",
        (lote,),
    ).fetchone()[0]
    if not vivas:
        actualizar_estado(c, alerta_ref, "revertida")


def _comprobar_epoca(c: psycopg.Connection, epoca: str, lote: str) -> None:
    """Dentro de la transacción de escritura: la siembra no ha cambiado desde que se planificó."""
    (actual,) = c.execute("select sembrado_en from sim.reloj where id = 1").fetchone()
    if actual != epoca:
        raise EpocaDistinta(
            f"El PMS se ha vuelto a sembrar desde que se planificó el lote {lote}: "
            "vuelve a ejecutar make accion para planificarlo sobre la siembra actual."
        )


def _reloj(p: psycopg.Connection) -> tuple[str, datetime, date]:
    return p.execute(
        "select sembrado_en, corte, (corte at time zone 'Atlantic/Canary')::date "
        "from sim.reloj where id = 1"
    ).fetchone()


def _conciliar(
    m: psycopg.Connection, url_pms: str, env: Mapping[str, str]
) -> tuple[tuple[str, datetime, date], dict[str, int]]:
    """Resuelve la auditoría pendiente mirando el PMS (que manda) en una transacción de solo
    lectura, y confirma meta. Pendiente de otra siembra: obsoleta. Insert: aplicada si la fila del
    lote está en el PMS, fallida si no (volver a aplicar la reintenta). Cierre: aplicada si la
    regla está cerrada o ya no está. Borrado: aplicada si la marca ya no está. Devuelve el reloj
    del PMS y cuántas filas pasaron a cada estado."""
    pendientes = m.execute(
        "select id, lote, alerta_ref, epoca, tabla, clave, operacion from meta.accion_pms "
        "where estado = 'pendiente' order by id"
    ).fetchall()
    with _errores_pg("el PMS", env), _conectar_pms(url_pms, env) as p:
        _limitar(p, solo_lectura=True)
        reloj = _reloj(p)
        decisiones = []
        for i, lote, ref, epoca, tabla, clave, operacion in pendientes:
            if epoca != reloj[0]:
                decisiones.append((i, lote, ref, epoca, tabla, clave, operacion, "obsoleta"))
                continue
            fila = _fila_pms(p, tabla, clave, set_by(lote))
            if operacion == "insert":
                hecha = fila is not None
            elif operacion == "cierre":
                hecha = fila is None or fila[0] is not None
            else:
                hecha = fila is None
            estado = "aplicada" if hecha else "fallida"
            decisiones.append((i, lote, ref, epoca, tabla, clave, operacion, estado))
    cuenta: dict[str, int] = {}
    revertidos: dict[str, int | None] = {}
    for i, lote, ref, epoca, tabla, clave, operacion, estado in decisiones:
        _marcar(m, [i], estado)
        cuenta[estado] = cuenta.get(estado, 0) + 1
        if estado == "aplicada" and operacion == "insert":
            actualizar_estado(m, ref, "accion_escrita")
        elif estado == "aplicada":
            _cerrar_insert(m, lote, epoca, tabla, clave)
            revertidos[lote] = ref
    for lote, ref in revertidos.items():
        _estado_tras_revertir(m, lote, ref)
    m.commit()
    return reloj, cuenta


def reconciliar(
    url_pms: str,
    url_escritor: str,
    aplicacion: str,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> dict[str, int]:
    """Concilia la auditoría pendiente con el PMS (lo usan aplicar, revertir y el estado)."""
    comprobar_destino(url_pms, env)
    with (
        cerrojo_almacen(url_escritor, aplicacion, espera, avisar, env),
        _errores_pg("el DWH", env),
        conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as m,
    ):
        return _conciliar(m, url_pms, env)[1]


def _hay_pendientes(m: psycopg.Connection) -> bool:
    return (
        m.execute("select 1 from meta.accion_pms where estado = 'pendiente' limit 1").fetchone()
        is not None
    )


def _fase_pms(m: psycopg.Connection, ids: list[int], hacer: Callable[[dict], None]) -> None:
    """Ejecuta la transacción del PMS. Si falla antes de pedir el COMMIT, el PMS no ha escrito
    nada de seguro: las pendientes pasan a fallida. Si falla al confirmar (ack perdido), se
    quedan pendientes y las resuelve la siguiente conciliación."""
    estado = {"confirmando": False}
    try:
        hacer(estado)
    except BaseException:
        if not estado["confirmando"] and ids:
            try:
                _marcar(m, ids, "fallida")
                m.commit()
            except psycopg.Error:
                pass  # siguen pendientes: las resuelve la siguiente conciliación
        raise


# --- Escritura ----------------------------------------------------------------------------------


def aplicar(
    plan: Plan,
    url_pms: str,
    url_escritor: str,
    ctx: ContextoPms,
    aplicacion: str,
    escribir: bool = False,
    tope: int | None = None,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> Resultado:
    comprobar_destino(url_pms, env)
    tope = _tope(tope, env)
    if len(plan.filas) > tope:
        raise LoteDemasiadoGrande(
            f"El lote {plan.lote} escribiría {len(plan.filas)} filas (tope {tope}, "
            "ACCION_MAX_FILAS): revisa la alerta y la selección antes de subir el tope."
        )
    with (
        cerrojo_almacen(url_escritor, aplicacion, espera, avisar, env),
        _errores_pg("el DWH", env),
        conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as m,
    ):
        if not escribir:
            if _hay_pendientes(m):
                _conciliar(m, url_pms, env)
            # Simular no hace retroceder el estado: solo una alerta nueva (o saltada antes, que
            # deja de estarlo) pasa a accion_simulada; sin_accion, escrita o revertida se quedan.
            m.execute(
                "update meta.alerta set estado = 'accion_simulada', detalle = null "
                "where id = %s and estado in ('nueva', 'saltada')",
                (plan.alerta_ref,),
            )
            m.commit()
            return Resultado(
                plan.lote,
                True,
                0,
                plan.omitidas,
                len(plan.filas),
                plan.tabla,
                plan.excluidos,
                plan.extendidos,
                plan.accion_id,
            )
        (epoca, _, _), _ = _conciliar(m, url_pms, env)
        if epoca != ctx.epoca:
            raise EpocaDistinta(
                f"El PMS se ha vuelto a sembrar desde que se planificó el lote {plan.lote}: "
                "vuelve a ejecutar make accion para planificarlo sobre la siembra actual."
            )
        # Fase 1: la intención, auditada y confirmada antes de tocar el PMS.
        ids = _auditar(m, plan, plan.filas, "insert", ctx.epoca, aplicacion)
        pendientes = [(i, f) for i, f in zip(ids, plan.filas, strict=True) if i is not None]
        m.commit()
        _paso("tras_pendiente")
        # Fase 2: el PMS, en una transacción con sus límites.
        decision: dict[int, str] = {}
        escritas = 0

        def escribir_pms(estado: dict) -> None:
            nonlocal escritas
            with _errores_pg("el PMS", env), _conectar_pms(url_pms, env) as p:
                _limitar(p)
                _comprobar_epoca(p, ctx.epoca, plan.lote)
                for i, f in pendientes:
                    if _insertar(p, f):
                        decision[i], escritas = "aplicada", escritas + 1
                    elif _fila_pms(p, f.tabla, f.clave, set_by(plan.lote)) is not None:
                        decision[i] = "aplicada"  # ya estaba, escrita por este mismo lote
                    else:
                        decision[i] = "fallida"  # la clave la ocupa otra fila (no es nuestra)
                _paso("tras_pms")
                estado["confirmando"] = True
                p.commit()

        _fase_pms(m, [i for i, _ in pendientes], escribir_pms)
        _paso("tras_commit_pms")
        # Fase 3: la auditoría refleja lo que confirmó el PMS.
        for resultado in ("aplicada", "fallida"):
            _marcar(m, [i for i, e in decision.items() if e == resultado], resultado)
        hecho = "accion_escrita" if plan.filas or plan.omitidas else "sin_accion"
        detalle = None
        if plan.excluidos:
            detalle = "Hoteles de control sin tocar: " + ", ".join(plan.excluidos)
        if plan.extendidos:
            detalle = (detalle + ". " if detalle else "") + (
                f"Extiende {plan.accion_id} a sus antiguos hoteles de control: "
                + ", ".join(plan.extendidos)
            )
        actualizar_estado(m, plan.alerta_ref, hecho, detalle)
        m.commit()
    return Resultado(
        plan.lote,
        False,
        escritas,
        plan.omitidas + len(plan.filas) - escritas,
        len(plan.filas),
        plan.tabla,
        plan.excluidos,
        plan.extendidos,
        plan.accion_id,
    )


# --- Reversión ----------------------------------------------------------------------------------


def _deshacer(
    p: psycopg.Connection, lote: str, instante: datetime, hoy: date, tabla: str, clave: dict
) -> bool:
    """Cierra una regla o borra una marca del lote; solo filas escritas por el almacén."""
    if tabla == "rate_restriction":
        return bool(
            p.execute(
                "update public.rate_restriction set to_date = %s, updated_at = %s "
                "where hotel_id = %s and channel_id = %s and rate_plan_id is null "
                "and from_date = %s and rule = %s and set_by = %s and to_date is null",
                (
                    hoy,
                    instante.isoformat(),
                    clave["hotel_id"],
                    clave["channel_id"],
                    clave["from_date"],
                    clave["rule"],
                    set_by(lote),
                ),
            ).rowcount
        )
    return bool(
        p.execute(
            "delete from public.guest_flag where guest_id = %s and flag = %s and set_by = %s",
            (clave["guest_id"], clave["flag"], set_by(lote)),
        ).rowcount
    )


def revertir(
    lote: str,
    url_pms: str,
    url_escritor: str,
    aplicacion: str,
    escribir: bool = False,
    olvidar: bool = False,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> int:
    """Deshace las filas vivas del lote en la siembra actual. Sin escribir=True solo devuelve
    cuántas son (el PMS solo se lee). Las filas auditadas en otra siembra ya no existen: sin
    olvidar=True se niega; con olvidar=True (y escribir) las marca obsoletas, y solo a ellas."""
    comprobar_destino(url_pms, env)
    with (
        cerrojo_almacen(url_escritor, aplicacion, espera, avisar, env),
        _errores_pg("el DWH", env),
        conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as m,
    ):
        if not m.execute(
            "select 1 from meta.accion_pms where lote = %s limit 1", (lote,)
        ).fetchone():
            raise LoteDesconocido(
                f"No hay ningún lote {lote!r} en meta.accion_pms (make accion-estado los lista)."
            )
        (epoca, instante, hoy), _ = _conciliar(m, url_pms, env)
        vivas = m.execute(
            "select id, alerta_ref, accion_id, epoca, tabla, clave from meta.accion_pms "
            "where lote = %s and operacion = 'insert' and estado = 'aplicada' "
            "and revertida_en is null order by id",
            (lote,),
        ).fetchall()
        viejas = [v for v in vivas if v[3] != epoca]
        actuales = [v for v in vivas if v[3] == epoca]
        if viejas and not olvidar:
            raise EpocaDistinta(
                f"El lote {lote} tiene {len(viejas)} filas escritas en otra siembra del PMS (make "
                "reseed borra lo escrito por el reverse ETL): ya no existen. Usa --olvidar para "
                "marcarlas como obsoletas; las de la siembra actual se revierten igual."
            )
        if not escribir:
            return len(actuales)
        if viejas:
            m.execute(
                "update meta.accion_pms set estado = 'obsoleta', revertida_en = now() "
                "where id = any(%s)",
                ([v[0] for v in viejas],),
            )
        alerta_ref = vivas[0][1] if vivas else None
        if not actuales:
            if viejas:
                _estado_tras_revertir(m, lote, alerta_ref)
            m.commit()
            return 0
        plan = Plan(lote, actuales[0][2], alerta_ref, [], 0)
        objetivos = []
        for *_, tabla, clave in actuales:
            if tabla == "rate_restriction":
                cambio = {"to_date": hoy.isoformat(), "updated_at": instante.isoformat()}
                operacion = "cierre"
            else:
                cambio, operacion = {}, "borrado"
            (i,) = _auditar(m, plan, [FilaPms(tabla, clave, cambio)], operacion, epoca, aplicacion)
            objetivos.append((i, tabla, clave))
        m.commit()
        _paso("rev_tras_pendiente")
        hechas: dict[int, bool] = {}

        def deshacer_pms(estado: dict) -> None:
            with _errores_pg("el PMS", env), _conectar_pms(url_pms, env) as p:
                _limitar(p)
                _comprobar_epoca(p, epoca, lote)
                for i, tabla, clave in objetivos:
                    hechas[i] = _deshacer(p, lote, instante, hoy, tabla, clave)
                _paso("rev_tras_pms")
                estado["confirmando"] = True
                p.commit()

        _fase_pms(m, [i for i, _, _ in objetivos], deshacer_pms)
        _paso("rev_tras_commit_pms")
        for i, tabla, clave in objetivos:
            # Si no había nada que deshacer (ya cerrada o ausente), tampoco queda nada vivo.
            _marcar(m, [i], "aplicada" if hechas[i] else "fallida")
            _cerrar_insert(m, lote, epoca, tabla, clave)
        _estado_tras_revertir(m, lote, alerta_ref)
        m.commit()
    return sum(hechas.values())
