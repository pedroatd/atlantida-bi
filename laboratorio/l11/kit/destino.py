"""Tu destino de prácticas (salida/destino.sqlite, un fichero de esta carpeta): donde make accion
ESCRIBIR=1 escribe el lote de tu acción, como el reverse ETL de la parte guiada escribe en el PMS
de prácticas. Nunca escribe en tu base ni fuera de salida/. Tiene cuatro tablas:

- regla y marca: las filas que escribe una acción, con las columnas del PMS de Atlántida
  (hotel_id → unidad_id y guest_id → individuo_id); cada fila lleva en set_by su lote
  («kit:<lote>»);
- auditoria: cada fila que se va a insertar, cerrar o borrar, con su lote, la época del destino,
  la operación y su estado, en dos fases: primero «pendiente»; después se escribe y pasa a
  «aplicada» (o a «sin_cambios» si ya estaba); nunca se borra;
- reloj: la época del destino (cuándo se creó) y su instante y su día, los de set_at y from_date.

Propiedades (las del capítulo 13): simulado por omisión; idempotente (el plan omite lo que ya
está, y una fila repetida no se inserta dos veces); auditado en dos fases y conciliable (si algo
se corta entre medias, la siguiente orden mira en el destino, que manda, si cada fila pendiente
está o no); reversible (revertir cierra las reglas del lote, con to_date el día del reloj, y borra
sus marcas; solo las filas de ese lote). make destino-nuevo vacía regla y marca y empieza otra
época: los lotes de la anterior ya no se pueden revertir (sus filas no están) y make revertir
OLVIDAR=1 los marca como obsoletos.

validar_plan es la guarda de la escritura: juzga el plan con las reglas del kit (las del apartado
3 del README de la acción de la plataforma), nunca con las de tu pieza, antes de escribir y
también en simulado.

Si el destino no se puede leer (está dañado, le falta su reloj) o lo tiene bloqueado otro
programa, cada orden lo dice en una línea con qué hacer; make destino-nuevo ESCRIBIR=1 rehace uno
dañado (lo guarda antes como salida/destino.sqlite.danado)."""

from __future__ import annotations

import functools
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
from comun import (
    CLAVES_PLAN,
    COLUMNAS_PLAN,
    KIT,
    SALIDA,
    TOTAL,
    ContextoDestino,
    Disparo,
    FilaDestino,
    Plan,
    Problema,
    controles_protegidos,
    nombre_lote,
    set_by,
)

FICHERO = "destino.sqlite"
PREFIJO_EPOCA = "kit:"
TOPE_FILAS = 20000
TOPE_SUPERADO = "el lote supera el tope de filas del kit (20000)"
ESQUEMA = (
    "create table if not exists reloj (epoca text not null, instante text not null, "
    "hoy text not null)",
    "create table if not exists regla (unidad_id integer not null, channel_id integer not null, "
    "rate_plan_id integer, from_date text not null, to_date text, rule text not null, parametro, "
    "set_at text not null, set_by text not null, created_at text not null, "
    "updated_at text not null)",
    "create unique index if not exists regla_clave on regla (unidad_id, channel_id, "
    "coalesce(rate_plan_id, -1), from_date, rule)",
    "create table if not exists marca (individuo_id integer not null, flag text not null, "
    "reason text not null, set_at text not null, set_by text not null, created_at text not null, "
    "updated_at text not null, primary key (individuo_id, flag))",
    "create table if not exists auditoria (id integer primary key autoincrement, "
    "lote text not null, epoca text not null, operacion text not null, tabla text not null, "
    "clave text not null, estado text not null, alerta_ref integer, accion_id text)",
)
_MARCAS_DE_TIEMPO = ("set_at", "created_at", "updated_at")
ESPERA_S = 1.0  # lo que se espera a un destino bloqueado por otro programa
DANADO = f"{FICHERO}.danado"
BLOQUEADO = (f"{SALIDA}/{FICHERO} está bloqueado: ciérralo en el otro programa que lo tiene "
             "abierto (o espera a que termine la otra orden) y repite la orden")  # fmt: skip
ILEGIBLE = (f"{SALIDA}/{FICHERO} no se puede leer (está dañado o le falta una tabla): rehazlo con "
            "make destino-nuevo ESCRIBIR=1 (guarda el dañado aparte) y vuelve a escribir tu "
            "lote")  # fmt: skip


def _bloqueado(exc: sqlite3.Error) -> bool:
    nombre = getattr(exc, "sqlite_errorname", "") or ""
    return nombre.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")) or "locked" in str(exc)


def _de_sqlite(funcion):
    """Un error de SQLite del destino (dañado, sin su reloj o bloqueado) como un Problema de una
    línea con qué hacer, nunca una traza."""

    @functools.wraps(funcion)
    def envuelta(*args, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except sqlite3.Error as exc:
            raise Problema(BLOQUEADO if _bloqueado(exc) else ILEGIBLE) from None

    return envuelta


def ruta_destino(kit: Path = KIT) -> Path:
    return kit / SALIDA / FICHERO


def _conectar(ruta: Path) -> sqlite3.Connection:
    con = sqlite3.connect(ruta, timeout=ESPERA_S)
    con.execute("pragma foreign_keys = on")
    return con


def _abrir(kit: Path) -> sqlite3.Connection:
    """El destino de prácticas (salida/destino.sqlite de este kit), sin crearlo: Problema si no
    existe."""
    ruta = ruta_destino(kit)
    if not ruta.is_file():
        raise Problema(f"aún no tienes destino de prácticas ({SALIDA}/{FICHERO}): lo crea la "
                       "primera vez make accion ESCRIBIR=1")  # fmt: skip
    return _conectar(ruta)


def _apartar_si_danado(ruta: Path) -> bool:
    """Con make destino-nuevo: si el destino no se puede leer como una base SQLite (no si está
    bloqueado), lo guarda como destino.sqlite.danado (pisando uno anterior) para crear otro.
    Devuelve si lo apartó."""
    if not ruta.is_file():
        return False
    try:
        with closing(_conectar(ruta)) as con:
            con.execute("select count(*) from sqlite_master").fetchone()
            if con.execute("pragma quick_check").fetchone() == ("ok",):
                return False
    except sqlite3.Error as exc:
        if _bloqueado(exc):
            raise
    os.replace(ruta, ruta.with_name(DANADO))
    return True


@_de_sqlite
def crear(kit: Path = KIT, ahora: datetime | None = None, nueva_epoca: bool = False) -> str:
    """Crea el destino de prácticas si no existe (o, con «nueva_epoca», vacía regla y marca y
    empieza otra época, conservando la auditoría) y devuelve su época."""
    ruta = ruta_destino(kit)
    ruta.parent.mkdir(exist_ok=True)
    with closing(_conectar(ruta)) as con, con:
        for sentencia in ESQUEMA:
            con.execute(sentencia)
        fila = con.execute("select epoca from reloj").fetchone()
        if fila is not None and not nueva_epoca:
            return fila[0]
        ahora = (ahora or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
        epoca = f"{PREFIJO_EPOCA}{ahora.isoformat()}"
        if fila is not None and epoca == fila[0]:  # dos épocas en el mismo segundo
            ahora += timedelta(seconds=1)
            epoca = f"{PREFIJO_EPOCA}{ahora.isoformat()}"
        con.execute("delete from regla")
        con.execute("delete from marca")
        con.execute("delete from reloj")
        con.execute("insert into reloj (epoca, instante, hoy) values (?, ?, ?)",
                    (epoca, ahora.isoformat(), ahora.date().isoformat()))  # fmt: skip
        return epoca


@_de_sqlite
def nuevo(kit: Path = KIT) -> bool:
    """make destino-nuevo ESCRIBIR=1: otra época (crear con «nueva_epoca»); si el destino estaba
    dañado, antes lo guarda como destino.sqlite.danado. Devuelve si lo apartó."""
    apartado = _apartar_si_danado(ruta_destino(kit))
    crear(kit, nueva_epoca=True)
    return apartado


def _reloj(con: sqlite3.Connection) -> tuple[str, datetime, object]:
    fila = con.execute("select epoca, instante, hoy from reloj").fetchone()
    if fila is None:  # un reloj vacío: el destino está dañado
        raise sqlite3.DatabaseError("reloj vacío")
    try:
        epoca, instante, hoy = fila
        return str(epoca), datetime.fromisoformat(instante), datetime.fromisoformat(hoy).date()
    except (TypeError, ValueError):
        raise sqlite3.DatabaseError("reloj ilegible") from None


@_de_sqlite
def contexto(
    kit: Path,
    unidades: dict[str, int],
    canales: list[int],
    vigentes: set | None = None,
    marcados: set | None = None,
    ahora: datetime | None = None,
    leer_destino: bool = True,
) -> ContextoDestino:
    """El contexto del destino para planificar: su reloj (si aún no existe, el de ahora, sin
    crearlo), sus reglas vigentes y sus marcas, más las que ya están en tu sistema
    (sql_vigentes). Sin «leer_destino» (make comprobar), como si el destino no existiera: no lo
    abre."""
    vigentes, marcados = set(vigentes or ()), set(marcados or ())
    ruta = ruta_destino(kit)
    if not leer_destino or not ruta.is_file():
        ahora = (ahora or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
        return ContextoDestino(f"{PREFIJO_EPOCA}{ahora.isoformat()}", ahora, ahora.date(),
                               dict(unidades), sorted(canales), vigentes, marcados)  # fmt: skip
    with closing(_abrir(kit)) as con:  # solo lee: concilian aplicar y revertir, que escriben
        epoca, instante, hoy = _reloj(con)
        vigentes |= {(u, c, r) for u, c, r in con.execute(
            "select unidad_id, channel_id, rule from regla where to_date is null")}  # fmt: skip
        marcados |= {(i, f) for i, f in con.execute("select individuo_id, flag from marca")}
    return ContextoDestino(epoca, instante, hoy, dict(unidades), sorted(canales), vigentes,
                           marcados)  # fmt: skip


# --- La guarda del plan --------------------------------------------------------------------------


def _del_tipo(valor, tipo: type) -> bool:
    """Del tipo exacto: ni bool por int ni una subclase (con un __eq__ a medida pasaría)."""
    return type(valor) is tipo


def _candidatos_por_id(cand: pd.DataFrame) -> dict[int, tuple[bool, str, bool, str | None]] | None:
    """individuo_id → (seleccionado, grupo, ya_marcado, unidad o None si sql_candidatos no la
    trae)."""
    if not {"individuo_id", "seleccionado", "grupo", "ya_marcado"} <= set(cand.columns):
        return None
    unidades = cand.unidad if "unidad" in cand.columns else [None] * len(cand)
    filas = zip(cand.individuo_id, cand.seleccionado, cand.grupo, cand.ya_marcado, unidades,
                strict=True)  # fmt: skip
    return {
        int(i): (bool(s), str(g), bool(y), None if u is None else str(u)) for i, s, g, y, u in filas
    }


def validar_plan(
    d, x: Disparo, alerta_ref: int | None, plan: Plan, ctx: ContextoDestino, cand: pd.DataFrame,
    tope: int,
) -> list[str]:  # fmt: skip
    """La guarda de la escritura: juzga el plan de un lote con las reglas del kit, nunca con las de
    la pieza que lo calculó. Devuelve una línea por regla incumplida (vacía si el plan se puede
    escribir), sin nombrar unidades ni individuos ni dar cifras."""
    problemas: list[str] = []

    def mal(texto: str) -> None:
        if texto not in problemas:
            problemas.append(texto)

    if type(plan) is not Plan:  # exacto: una subclase podría cambiar lo que se lee después
        return ["planificar debe devolver un comun.Plan"]
    accion = next((a for a in d.acciones if a.id == x.accion_id), None)
    if accion is None or getattr(accion, "regla_destino", None) is None:
        return ["el disparo no cita la acción de l11.yml (la que escribe en el destino)"]
    regla = accion.regla_destino
    if plan.accion_id != x.accion_id:
        mal("el plan es de otra acción que la del disparo")
    if plan.alerta_ref != alerta_ref:
        mal("el plan no lleva la alerta que lo dispara (alerta_ref)")
    if plan.tabla != regla.tabla:
        mal("el plan escribe en otra tabla que la de la regla_destino de la acción")
    if plan.lote != nombre_lote(x):
        mal("el lote debe llamarse como el disparo (comun.nombre_lote)")
    if not _del_tipo(plan.omitidas, int) or plan.omitidas < 0:
        mal("omitidas debe ser un número entero de filas, no negativo")
    for nombre in ("excluidos", "extendidos"):
        valor = getattr(plan, nombre)
        if not isinstance(valor, (tuple, list)) or not all(isinstance(v, str) for v in valor):
            mal(f"{nombre} debe ser una tupla de textos")
    if not isinstance(plan.filas, list):
        mal("filas debe ser una lista de comun.FilaDestino")
        return problemas
    if len(plan.filas) > tope:
        mal(TOPE_SUPERADO)
    columnas, claves = COLUMNAS_PLAN.get(regla.tabla), CLAVES_PLAN.get(regla.tabla)
    if columnas is None:
        mal("la acción escribe en una tabla que no es del destino (regla o marca)")
        return problemas
    ambito, protegidos, por_id = set(), set(), None
    if regla.tabla == "regla":
        codigos = sorted(ctx.unidades) if x.ambito == TOTAL else [x.ambito]
        ambito = {ctx.unidades[c] for c in codigos if c in ctx.unidades}
        protegidos = {
            ctx.unidades[c] for c in controles_protegidos(d, accion, ctx.hoy) if c in ctx.unidades
        }
    else:
        por_id = _candidatos_por_id(cand)
        if por_id is None and plan.filas:
            mal("faltan los candidatos de accion.sql_candidatos para juzgar las marcas")
            por_id = {}
        # Con la unidad de cada candidato, nadie de una unidad de control con su evaluación
        # abierta (las de accion.controles y las de impacto.grupos.control), sea cual sea su grupo.
        protegidos = set(controles_protegidos(d, accion, ctx.hoy))
    instante = (ctx.instante, ctx.instante.isoformat())
    vistas: set[tuple] = set()
    for f in plan.filas:
        if type(f) is not FilaDestino:
            mal("cada fila del plan debe ser un comun.FilaDestino")
            continue
        if f.tabla != regla.tabla:
            mal("una fila escribe en otra tabla que la de la regla_destino de la acción")
            continue
        if type(f.clave) is not dict or type(f.fila) is not dict:
            mal("la clave y la fila de cada FilaDestino son diccionarios")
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
            mal("set_by debe ser el del lote (comun.set_by)")
        if any(not any(_del_tipo(f.fila[k], type(i)) and f.fila[k] == i for i in instante)
               for k in _MARCAS_DE_TIEMPO):  # fmt: skip
            mal("set_at, created_at y updated_at son el instante del reloj del destino")
        k = tuple(f.clave[c] for c in claves)
        if k in vistas:
            mal("una clave se repite en el plan")
        vistas.add(k)
        if regla.tabla == "regla":
            if f.clave["rule"] != regla.valor:
                mal("rule debe ser el valor de la regla de la acción (accion.valor de l11.yml)")
            parametro = f.fila["parametro"]
            if not _del_tipo(parametro, type(regla.parametro)) or parametro != regla.parametro:
                mal("parametro debe ser el de la acción (accion.parametro de l11.yml)")
            if f.fila["to_date"] is not None:
                mal("to_date debe ser nulo: la regla queda vigente hasta que se revierta")
            if f.clave["from_date"] != ctx.hoy.isoformat():
                mal("from_date debe ser la fecha de hoy del reloj del destino")
            if f.clave["unidad_id"] not in ambito:
                mal("una fila escribe en una unidad fuera del ámbito del disparo")
            elif f.clave["unidad_id"] in protegidos:
                mal("una fila escribe en una unidad de control con su evaluación abierta")
            if f.clave["channel_id"] not in ctx.canales_ota:
                mal("una fila escribe en una subunidad (channel_id) que no está en tus candidatos")
            if (
                f.clave["unidad_id"],
                f.clave["channel_id"],
                f.clave["rule"],
            ) in ctx.reglas_vigentes:
                mal("una fila repite una regla ya vigente")
        else:
            if f.clave["flag"] != regla.valor:
                mal("flag debe ser el valor de la marca de la acción (accion.valor de l11.yml)")
            if not _del_tipo(f.fila["reason"], str) or not f.fila["reason"].strip():
                mal("reason es un texto que explica la marca")
            datos = (por_id or {}).get(f.clave["individuo_id"])
            if datos is None:
                mal("una fila marca a un individuo que no está entre tus candidatos")
            else:
                seleccionado, grupo, ya_marcado, unidad = datos
                if unidad is not None and unidad in protegidos:
                    mal("una fila marca a un individuo de una unidad de control con su evaluación "
                        "abierta")  # fmt: skip
                if not seleccionado:
                    mal("una fila marca a un individuo que no cumple el criterio (seleccionado)")
                if grupo != "tratamiento":
                    mal("una fila marca a un individuo que no es del grupo de tratamiento")
                if ya_marcado:
                    mal("una fila marca a un individuo que ya está marcado en tu sistema")
            if (f.clave["individuo_id"], f.clave["flag"]) in ctx.marcados:
                mal("una fila repite una marca que ya está en el destino")
    return problemas


# --- Auditoría en dos fases, escritura y reversión -----------------------------------------------


def _clave(c: dict) -> str:
    return json.dumps(c, sort_keys=True, ensure_ascii=False)


def _existe(con: sqlite3.Connection, tabla: str, clave: dict) -> bool:
    if tabla == "regla":
        return con.execute(
            "select 1 from regla where unidad_id = ? and channel_id = ? and "
            "coalesce(rate_plan_id, -1) = coalesce(?, -1) and from_date = ? and rule = ?",
            (clave["unidad_id"], clave["channel_id"], clave["rate_plan_id"], clave["from_date"],
             clave["rule"]),
        ).fetchone() is not None  # fmt: skip
    return con.execute("select 1 from marca where individuo_id = ? and flag = ?",
                       (clave["individuo_id"], clave["flag"])).fetchone() is not None  # fmt: skip


def conciliar(con: sqlite3.Connection) -> int:
    """Las filas «pendiente» de la auditoría (algo se cortó entre las dos fases): el destino
    manda. Una inserción pendiente cuya fila está pasa a «aplicada»; si no, a «fallida». Un cierre
    o un borrado, según la fila siga vigente o no. Devuelve cuántas concilia."""
    pendientes = con.execute(
        "select id, operacion, tabla, clave from auditoria where estado = 'pendiente'"
    ).fetchall()
    with con:
        for i, operacion, tabla, clave in pendientes:
            c = json.loads(clave)
            esta = _existe(con, tabla, c)
            if operacion == "cerrar":
                esta = con.execute(
                    "select 1 from regla where unidad_id = ? and channel_id = ? and from_date = ? "
                    "and rule = ? and to_date is null",
                    (c["unidad_id"], c["channel_id"], c["from_date"], c["rule"]),
                ).fetchone() is not None  # fmt: skip
            hecho = esta if operacion == "insertar" else not esta
            con.execute("update auditoria set estado = ? where id = ?",
                        ("aplicada" if hecho else "fallida", i))  # fmt: skip
    return len(pendientes)


def _comprobar_epoca(con: sqlite3.Connection, epoca: str) -> None:
    actual = _reloj(con)[0]
    if epoca != actual:
        raise Problema("el destino de prácticas cambió de época mientras planificabas (otro make "
                       "accion o make destino-nuevo): vuelve a ejecutar make accion")  # fmt: skip


@_de_sqlite
def aplicar(kit: Path, plan: Plan, ctx: ContextoDestino) -> int:
    """Escribe el lote en el destino (que crea si no existe) en dos fases: audita cada fila como
    «pendiente», la inserta (si ya estaba, no) y la marca «aplicada» o «sin_cambios». Devuelve
    cuántas filas entraron de verdad."""
    crear(kit, ctx.instante)
    with closing(_abrir(kit)) as con:
        conciliar(con)
        _comprobar_epoca(con, ctx.epoca)
        epoca = ctx.epoca
        ids = []
        with con:  # fase 1: la auditoría
            for f in plan.filas:
                cur = con.execute(
                    "insert into auditoria (lote, epoca, operacion, tabla, clave, estado, "
                    "alerta_ref, accion_id) values (?, ?, 'insertar', ?, ?, 'pendiente', ?, ?)",
                    (plan.lote, epoca, f.tabla, _clave(f.clave), plan.alerta_ref, plan.accion_id),
                )
                ids.append(cur.lastrowid)
        escritas = 0
        with con:  # fase 2: el destino y el cierre de la auditoría
            for f, i in zip(plan.filas, ids, strict=True):
                columnas = sorted(COLUMNAS_PLAN[f.tabla])
                marcas = ", ".join("?" for _ in columnas)
                cur = con.execute(
                    f"insert or ignore into {f.tabla} ({', '.join(columnas)}) values ({marcas})",
                    [f.fila[c] for c in columnas],
                )
                entro = cur.rowcount == 1
                escritas += entro
                con.execute("update auditoria set estado = ? where id = ?",
                            ("aplicada" if entro else "sin_cambios", i))  # fmt: skip
    return escritas


def _del_lote(con: sqlite3.Connection, lote: str) -> list[tuple]:
    return con.execute(
        "select id, epoca, tabla, clave from auditoria where lote = ? and operacion = 'insertar' "
        "and estado = 'aplicada'",
        (lote,),
    ).fetchall()


@_de_sqlite
def revertir(
    kit: Path, lote: str, escribir: bool = False, olvidar: bool = False
) -> tuple[str, int]:
    """Deshace un lote: cierra sus reglas vigentes (to_date, el día del reloj) y borra sus
    marcas, solo las filas de ese lote, en dos fases como aplicar. Simulado sin «escribir»: solo
    cuenta. Devuelve (qué pasó: «revertido», «revertiría», «nada», «olvidado» u «olvidaría»,
    cuántas filas). Problema si el lote no existe, o si solo le quedan filas de otra época sin
    «olvidar». Un lote reescrito con el mismo nombre tras make destino-nuevo se revierte en la
    época actual; con «olvidar», sus filas de la anterior se marcan obsoletas a la vez."""
    if not lote.strip():
        raise Problema("di qué lote: make revertir LOTE=<lote> ESCRIBIR=1 (make accion-estado los "
                       "lista)")  # fmt: skip
    with closing(_abrir(kit)) as con:
        conciliar(con)
        epoca, _, hoy = _reloj(con)
        filas = _del_lote(con, lote)
        if not filas:
            conocido = con.execute("select 1 from auditoria where lote = ?", (lote,)).fetchone()
            if conocido is not None:  # ya revertido, obsoleto o sin filas nuevas
                return "nada", 0
            raise Problema("ese lote no está en tu destino de prácticas: make accion-estado lista "
                           "los lotes y su estado")  # fmt: skip
        viejas = [f for f in filas if f[1] != epoca]
        actuales = [f for f in filas if f[1] == epoca]
        if viejas and not actuales:
            if not olvidar:
                raise Problema("ese lote es de otra época del destino (lo vaciaste con make "
                               "destino-nuevo): sus filas ya no están; márcalo como obsoleto con "
                               "make revertir LOTE=<lote> ESCRIBIR=1 OLVIDAR=1")  # fmt: skip
            if not escribir:
                return "olvidaría", len(viejas)
            with con:
                con.executemany("update auditoria set estado = 'obsoleta' where id = ?",
                                [(f[0],) for f in viejas])  # fmt: skip
            return "olvidado", len(viejas)
        sb = set_by(lote)
        reglas = con.execute(
            "select unidad_id, channel_id, from_date, rule from regla where set_by = ? and "
            "to_date is null order by 1, 2, 3, 4",
            (sb,),
        ).fetchall()
        marcas = con.execute(
            "select individuo_id, flag from marca where set_by = ? order by 1, 2", (sb,)
        ).fetchall()
        total = len(reglas) + len(marcas)
        if not escribir:
            return ("revertiría" if total else "nada"), total
        pasos = [("cerrar", "regla", dict(zip(("unidad_id", "channel_id", "from_date", "rule"), r,
                                              strict=True))) for r in reglas]  # fmt: skip
        pasos += [("borrar", "marca", {"individuo_id": i, "flag": f}) for i, f in marcas]
        ids = []
        with con:  # fase 1
            for operacion, tabla, clave in pasos:
                cur = con.execute(
                    "insert into auditoria (lote, epoca, operacion, tabla, clave, estado) "
                    "values (?, ?, ?, ?, ?, 'pendiente')",
                    (lote, epoca, operacion, tabla, _clave(clave)),
                )
                ids.append(cur.lastrowid)
        with con:  # fase 2
            for (operacion, _, c), i in zip(pasos, ids, strict=True):
                if operacion == "cerrar":
                    con.execute(
                        "update regla set to_date = ?, updated_at = ? where unidad_id = ? and "
                        "channel_id = ? and from_date = ? and rule = ? and set_by = ? and "
                        "to_date is null",
                        (hoy.isoformat(), datetime.now(UTC).isoformat(), c["unidad_id"],
                         c["channel_id"], c["from_date"], c["rule"], sb),
                    )  # fmt: skip
                else:
                    con.execute("delete from marca where individuo_id = ? and flag = ? and "
                                "set_by = ?", (c["individuo_id"], c["flag"], sb))  # fmt: skip
                con.execute("update auditoria set estado = 'aplicada' where id = ?", (i,))
            con.executemany("update auditoria set estado = 'revertida' where id = ?",
                            [(f[0],) for f in actuales])  # fmt: skip
            if olvidar:
                con.executemany("update auditoria set estado = 'obsoleta' where id = ?",
                                [(f[0],) for f in viejas])  # fmt: skip
        return ("revertido" if total else "nada"), total


@_de_sqlite
def estado(kit: Path = KIT) -> list[tuple[str, str]]:
    """(lote, estado) de cada lote del destino, en orden: «escrito» (con filas vivas),
    «revertido», «sin cambios» (nada nuevo que escribir), «de otra época» (make revertir
    OLVIDAR=1), «obsoleto» o «pendiente» (si algo se cortó y no se pudo conciliar)."""
    if not ruta_destino(kit).is_file():
        return []
    with closing(_abrir(kit)) as con:  # solo lee (un «pendiente» lo concilia la próxima escritura)
        epoca = _reloj(con)[0]
        filas = con.execute(
            "select lote, epoca, estado from auditoria where operacion = 'insertar' order by id"
        ).fetchall()
    por_lote: dict[str, list[tuple[str, str]]] = {}
    for lote, e, est in filas:
        por_lote.setdefault(lote, []).append((e, est))
    salida = []
    for lote, filas_ in por_lote.items():
        estados = {est for _, est in filas_}
        vivas = [e for e, est in filas_ if est == "aplicada"]
        if "pendiente" in estados:
            que = "pendiente"
        elif epoca in vivas:  # con filas vivas en la época actual (también si las hay viejas)
            que = "escrito"
        elif vivas:
            que = "de otra época"
        elif "revertida" in estados:
            que = "revertido"
        elif "obsoleta" in estados:
            que = "obsoleto"
        else:
            que = "sin cambios"
        salida.append((lote, que))
    return salida
