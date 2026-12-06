"""PMS de prácticas (laboratorio L11): en la edición del alumnado no hay un PMS propio (los datos
llegan de la API del profesor, de solo lectura), así que el reverse ETL escribe en una base aparte
y marcada del servidor pms-db de tu copia, con solo lo que lee y escribe (hoteles, canales, reglas
comerciales y marcas de huésped) y el mismo rol pms_reverse con la misma seguridad a nivel de
fila que el PMS completo.

* Se llena desde la copia del PMS que ya está en tu almacén (raw_pms, rol loader), nunca desde la
  API ni desde el simulador; su reloj (sim.reloj.corte) es el corte de tu última carga.
* Lo escrito en él no vuelve por la carga (la carga lee la API) ni cuenta como tratamiento en
  make impacto: es para practicar escribir y revertir.
* Nunca puede ser el PMS real: el nombre (PMS_PRACTICAS_DB) debe casar con PATRON_NOMBRE y ser
  distinto de PMS_DB; solo se rehace una base que lleve su marca (practicas.marca, y la época con
  el prefijo «practicas:» en sim.reloj.sembrado_en, que el reverse ETL comprueba antes de
  escribir); con ORIGEN_PMS=pms se niega salvo forzar=True, y aun así nunca toca PMS_DB.

El DDL es estático (platform/db/pms-practicas/00-practicas.sql): el catálogo de la API no dice que
la clave de rate_restriction trata los nulos como iguales (unique nulls not distinct)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

import psycopg
from psycopg import sql

from .errores import ErrorAccion, ReverseEtlNoDisponible

PMS_PRACTICAS_DB = "pms_practicas"
PATRON_NOMBRE = r"^pms_practicas(_[a-z0-9]+)?$"
PREFIJO_EPOCA = "practicas:"


def _raiz(fichero: Path) -> Path:
    """La raíz del repositorio (cinco niveles por encima de este fichero) o, si el paquete está
    más arriba (montado en /accion por make l11-comprobar), la del sistema: el módulo importa
    igual y leer_ddl dice que no encuentra el DDL."""
    padres = fichero.parents
    return padres[4] if len(padres) > 4 else padres[len(padres) - 1]


RUTA_DDL = _raiz(Path(__file__).resolve()) / "platform/db/pms-practicas/00-practicas.sql"
CANARIAS = ZoneInfo("Atlantic/Canary")

NO_EXISTE = "Tu PMS de prácticas no existe: make -C platform pms-practicas (tras make pipeline)."
LISTO = "PMS de prácticas listo"

# Lo que se copia de raw_pms: nada de guest (ningún dato personal), solo lo que lee el reverse ETL.
_COPIA = {
    "hotel": ("hotel_id", "code"),
    "channel": ("channel_id", "channel_type"),
    "rate_restriction": (
        "hotel_id", "channel_id", "rate_plan_id", "from_date", "to_date", "rule", "parametro",
        "set_at", "set_by", "created_at", "updated_at",
    ),
    "guest_flag": ("guest_id", "flag", "reason", "set_at", "set_by", "created_at", "updated_at"),
}  # fmt: skip


# --- Guardas (puras) ----------------------------------------------------------------------------


def origen(env: Mapping[str, str] = os.environ) -> str:
    """ORIGEN_PMS normalizado: pms (por omisión) o api; cualquier otro valor se niega."""
    valor = (env.get("ORIGEN_PMS") or "pms").strip().lower()
    if valor not in ("pms", "api"):
        raise ErrorAccion(f"ORIGEN_PMS={valor!r} no es válido: usa pms o api.")
    return valor


def comprobar_nombre(base: str, env: Mapping[str, str] = os.environ) -> None:
    """La base del PMS de prácticas casa con PATRON_NOMBRE y no es PMS_DB."""
    if not re.fullmatch(PATRON_NOMBRE, base):
        raise ErrorAccion(
            f"PMS_PRACTICAS_DB={base!r} no es un nombre de PMS de prácticas: usa pms_practicas "
            "(o pms_practicas_<sufijo>, en minúsculas y cifras) en platform/.env."
        )
    if base == (env.get("PMS_DB") or "pms").strip():
        raise ErrorAccion(
            "PMS_PRACTICAS_DB no puede ser PMS_DB: el PMS de prácticas es una base aparte. Usa "
            "pms_practicas en platform/.env."
        )


def nombre(env: Mapping[str, str] = os.environ) -> str:
    """El nombre validado del PMS de prácticas (PMS_PRACTICAS_DB, por omisión pms_practicas)."""
    base = (env.get("PMS_PRACTICAS_DB") or PMS_PRACTICAS_DB).strip()
    comprobar_nombre(base, env)
    return base


def comprobar_url(url_pms: str, env: Mapping[str, str] = os.environ) -> str:
    """Con ORIGEN_PMS=api, la URL del reverse ETL apunta a una base de prácticas válida (nunca a
    PMS_DB ni a otra base). Devuelve el nombre de la base."""
    base = unquote(urlsplit(url_pms).path.lstrip("/"))
    comprobar_nombre(base, env)
    return base


def aviso_antiguedad(corte_carga: datetime | None, corte_practicas: datetime) -> str | None:
    """F15: si tu última carga es posterior al corte del PMS de prácticas, el aviso."""
    if corte_carga is None or corte_carga <= corte_practicas:
        return None
    dia = corte_practicas.astimezone(CANARIAS).date().isoformat()
    return f"AVISO: tu PMS de prácticas es del {dia}: rehazlo con make pms-practicas"


# --- Lectura del almacén ------------------------------------------------------------------------


def _instante(texto: str) -> datetime:
    """Un corte de meta.carga; sin zona, la hora local de Canarias (como el simulador)."""
    t = datetime.fromisoformat(str(texto))
    return t if t.tzinfo else t.replace(tzinfo=CANARIAS)


def _corte_de_carga(c: psycopg.Connection) -> datetime | None:
    fila = c.execute(
        "select detalle ->> 'hasta' from meta.carga where estado = 'ok' and detalle ? 'hasta' "
        "order by id desc limit 1"
    ).fetchone()
    return _instante(fila[0]) if fila and fila[0] else None


def ultimo_corte(url_dwh: str, env: Mapping[str, str] = os.environ) -> datetime | None:
    """El corte de la última sincronización correcta del PMS (meta.carga, detalle.hasta)."""
    from .conexiones import conectar

    with conectar(url_dwh, "el DWH", "BI_READER_PASSWORD", env) as c:
        return _corte_de_carga(c)


def _leer_copia(c: psycopg.Connection) -> tuple[dict[str, list[tuple]], datetime]:
    faltan = [
        t
        for t in _COPIA
        if not c.execute("select to_regclass(%s) is not null", (f"raw_pms.{t}",)).fetchone()[0]
    ]
    if faltan:
        raise ErrorAccion(
            "Tu almacén aún no tiene la copia del PMS (raw_pms): ejecuta make pipeline y después "
            "make pms-practicas."
        )
    filas: dict[str, list[tuple]] = {}
    for tabla, columnas in _COPIA.items():
        consulta = sql.SQL("select {} from {} order by {}").format(
            sql.SQL(", ").join(map(sql.Identifier, columnas)),
            sql.Identifier("raw_pms", tabla),
            sql.SQL(", ").join(map(sql.Identifier, columnas[:2])),
        )
        filas[tabla] = c.execute(consulta).fetchall()
    corte = _corte_de_carga(c)
    if corte is None:
        # Origen pms (FORZAR=1): la carga no anota corte; vale la última actualización copiada.
        maximos = [
            c.execute(
                sql.SQL("select max(updated_at) from {}").format(sql.Identifier("raw_pms", t))
            ).fetchone()[0]
            for t in ("rate_restriction", "guest_flag")
        ]
        maximos = [m for m in maximos if m is not None]
        if not maximos:
            raise ErrorAccion(
                "Tu almacén no tiene ninguna carga correcta del PMS con su corte: ejecuta make "
                "pipeline y después make pms-practicas."
            )
        corte = max(maximos)
    return filas, corte


# --- Creación -----------------------------------------------------------------------------------


def _url_propietario(base: str, env: Mapping[str, str]) -> str:
    from .conexiones import url_pms

    return url_pms(env.get("PMS_USER") or "pms", env.get("PMS_PASSWORD") or "", base, env)


def _conectar_propietario(base: str, env: Mapping[str, str], **opciones) -> psycopg.Connection:
    from .conexiones import conectar

    return conectar(
        _url_propietario(base, env), "el servidor del PMS", "PMS_PASSWORD", env, **opciones
    )


def _tiene_marca(base: str, env: Mapping[str, str]) -> bool:
    with _conectar_propietario(base, env) as c:
        if not c.execute("select to_regclass('practicas.marca') is not null").fetchone()[0]:
            return False
        return c.execute(
            "select exists (select from practicas.marca where epoca like %s)",
            (PREFIJO_EPOCA + "%",),
        ).fetchone()[0]


def _borrar(a: psycopg.Connection, base: str, env: Mapping[str, str]) -> None:
    comprobar_nombre(base, env)  # otra vez, justo antes de borrar: nunca PMS_DB
    a.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(base)))


def _de_profesor(set_by: str) -> str:
    """F16: las filas que escribió el almacén del profesor no son tuyas: pms_reverse (que solo
    toca filas «almacen:…») no puede cambiarlas ni borrarlas."""
    return f"profesor:{set_by}" if str(set_by).startswith("almacen:") else set_by


def _llenar(
    base: str, ddl: str, filas: dict[str, list[tuple]], corte: datetime, epoca: str, env
) -> None:
    """DDL, copia, reloj y marca en una sola transacción: o la base queda entera y marcada, o
    vacía (y se borra)."""
    fase = "el DDL"
    try:
        with _conectar_propietario(base, env) as c:
            c.execute(ddl)
            for tabla in ("hotel", "channel", "rate_restriction", "guest_flag"):
                fase = f"la tabla {tabla}"
                _copiar_tabla(c, tabla, filas[tabla])
            fase = "el reloj y la marca"
            c.execute(
                "insert into sim.reloj (id, corte, sembrado_en) values (1, %s, %s)", (corte, epoca)
            )
            c.execute("insert into practicas.marca (epoca) values (%s)", (epoca,))
            c.commit()
    except psycopg.Error as e:
        # Ni el texto de PostgreSQL ni su detalle: podrían citar un valor de la copia.
        restriccion = getattr(getattr(e, "diag", None), "constraint_name", None)
        donde = f", restricción {restriccion}" if restriccion else ""
        raise ErrorAccion(
            f"No se pudo llenar el PMS de prácticas ({fase}: {type(e).__name__}{donde}): revisa "
            "el DDL y vuelve a ejecutar make pms-practicas."
        ) from None


def _copiar_tabla(c: psycopg.Connection, tabla: str, datos: list[tuple]) -> None:
    columnas = _COPIA[tabla]
    if "set_by" in columnas:
        i = columnas.index("set_by")
        datos = [(*f[:i], _de_profesor(f[i]), *f[i + 1 :]) for f in datos]
    insercion = sql.SQL("insert into {} ({}) values ({})").format(
        sql.Identifier("public", tabla),
        sql.SQL(", ").join(map(sql.Identifier, columnas)),
        sql.SQL(", ").join(sql.Placeholder() * len(columnas)),
    )
    with c.cursor() as cur:
        cur.executemany(insercion, datos)


def leer_ddl(ruta: Path | None = None) -> str:
    ruta = ruta or RUTA_DDL
    try:
        return ruta.read_text(encoding="utf-8")
    except OSError:
        raise ErrorAccion(
            "No encuentro el DDL del PMS de prácticas (platform/db/pms-practicas/"
            "00-practicas.sql): créalo con make pms-practicas, que lo pasa a la orden."
        ) from None


def crear(
    env: Mapping[str, str] = os.environ,
    avisar: Callable[[str], None] = print,
    forzar: bool = False,
    ddl: str | None = None,
) -> str:
    """Crea (o rehace) el PMS de prácticas desde la copia del PMS en el almacén y devuelve su
    época. Las guardas van antes de conectar con nada; la copia se lee antes de borrar nada.
    Rehacerlo cambia la época: los lotes escritos en el anterior se revierten con OLVIDAR=1."""
    if origen(env) == "pms" and not forzar:
        raise ErrorAccion(
            "Tienes un PMS local (ORIGEN_PMS=pms): el reverse ETL escribe en él y no necesitas un "
            "PMS de prácticas. Si de verdad quieres uno aparte: make pms-practicas FORZAR=1 "
            "(nunca toca PMS_DB)."
        )
    base = nombre(env)
    texto = leer_ddl() if ddl is None else ddl
    from .conexiones import conectar, url_escritor

    with conectar(url_escritor(env), "el DWH", "LOADER_PASSWORD", env) as c:
        filas, corte = _leer_copia(c)
    epoca = PREFIJO_EPOCA + datetime.now(UTC).isoformat()
    with _conectar_propietario("postgres", env, autocommit=True) as a:
        if a.execute("select 1 from pg_database where datname = %s", (base,)).fetchone():
            if not _tiene_marca(base, env):
                raise ErrorAccion(
                    f"Existe una base {base} que no es un PMS de prácticas: no la toco. Elige "
                    "otro nombre en PMS_PRACTICAS_DB (pms_practicas_<sufijo>) en platform/.env."
                )
            _borrar(a, base, env)
        a.execute(sql.SQL("create database {}").format(sql.Identifier(base)))
    try:
        _llenar(base, texto, filas, corte, epoca, env)
    except BaseException as e:
        with _conectar_propietario("postgres", env, autocommit=True) as a:
            _borrar(a, base, env)
        if isinstance(e, psycopg.Error):  # p. ej. al conectar: sin su texto (_llenar)
            raise ErrorAccion(
                f"No se pudo llenar el PMS de prácticas ({type(e).__name__}): vuelve a ejecutar "
                "make pms-practicas."
            ) from None
        raise
    avisar(LISTO)
    return epoca


# --- Conexión del reverse ETL -------------------------------------------------------------------


def _no_existe(url_pms: str, base: str) -> bool:
    """Tras un fallo de conexión, sin depender del idioma de los mensajes del servidor: con el
    mismo rol, en la base postgres, ¿falta tu PMS de prácticas en pg_database? Si tampoco se
    puede preguntar, no se sabe (False: sale el error de conexión de siempre)."""
    p = urlsplit(url_pms)
    try:
        with psycopg.connect(p._replace(path="/postgres").geturl(), connect_timeout=10) as c:
            fila = c.execute("select 1 from pg_database where datname = %s", (base,)).fetchone()
    except (psycopg.Error, ValueError):
        return False
    return fila is None


def conectar_reverse(url_pms: str, env: Mapping[str, str] = os.environ) -> psycopg.Connection:
    """Con ORIGEN_PMS=api, la conexión del reverse ETL: solo con una base de prácticas válida que
    exista y lleve la marca (la época con el prefijo «practicas:»); si no, ReverseEtlNoDisponible
    (make accion sale con 3). Devuelve la conexión sin ninguna transacción abierta."""
    from .conexiones import _sin_conexion

    base = comprobar_url(url_pms, env)
    try:
        c = psycopg.connect(url_pms, connect_timeout=10)
    except psycopg.Error as exc:  # también una URL malformada
        if f'database "{base}" does not exist' in str(exc) or _no_existe(url_pms, base):
            error: Exception = ReverseEtlNoDisponible(NO_EXISTE)
        else:
            error = _sin_conexion("tu PMS de prácticas", exc, "PMS_REVERSE_PASSWORD", env)
    else:
        error = None
    if error is not None:
        raise error from None
    try:
        fila = c.execute("select sembrado_en from sim.reloj where id = 1").fetchone()
    except psycopg.errors.InsufficientPrivilege:
        c.close()
        raise ReverseEtlNoDisponible(
            f"El rol del reverse ETL no tiene permisos en tu PMS de prácticas ({base}): vuelve a "
            "ejecutar make -C platform pms-practicas."
        ) from None
    except psycopg.Error:  # sin sim.reloj: no es un PMS de prácticas
        fila = None
    c.rollback()
    if not fila or not str(fila[0]).startswith(PREFIJO_EPOCA):
        c.close()
        raise ReverseEtlNoDisponible(
            f"La base {base} no lleva la marca de un PMS de prácticas: el reverse ETL no escribe "
            "en ella. Elige otro nombre en PMS_PRACTICAS_DB y ejecuta make -C platform "
            "pms-practicas (tras make pipeline)."
        )
    return c
