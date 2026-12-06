"""make dev-prod: construye tu proyecto dbt del kit del L4 en el destino dev (dbt build --target
dev, en los esquemas dev_*) y comprueba que prod no cambia: antes y después mira la huella de cada
tabla y vista de los esquemas de prod y de raw (su oid y su relfilenode, que cambian si se vuelve
a crear; las filas escritas según pg_stat_user_tables, y max(_loaded_at) si la tabla lo tiene).
Si en dev algún modelo fuera a un esquema de prod, no lanza dbt. Si prod no ha cambiado, evalúa
la frescura de tus fuentes (dbt source freshness --target dev, con una conexión de solo lectura)
y muestra su resultado; un ERROR de frescura da un AVISO, no cambia el veredicto sobre prod. Cada
huella se lee dos veces, con una pausa: si prod o raw cambian mientras tanto (otra carga en
marcha), no se puede saber si es cosa tuya y da un AVISO que pide esperar y repetir. Lo mismo si
prod cambia y, mientras se construía dev, otra sesión de la base lanzaba dbt con otro destino o
escribía en prod o en raw (pg_stat_activity, mirado cada poco): otra construcción en marcha.
Antes que eso, el log JSON de la corrida de dev: si dice que tu dbt escribió en prod (un hook o una
macro), FALLO aunque hubiera otra construcción; si no se puede leer, se decide como sin él.

Es la única orden del kit que lanza dbt, y dbt escribe solo en dev_*: el código del kit lee la
base con conexiones de solo lectura. La sal de los seudónimos (PROYECTO_SAL del .env del L4) va
solo en el proceso de dbt (PGOPTIONS), como en make dbt del L4; nunca se muestra."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from comprobar_calidad import (
    KIT,
    SOLO_LECTURA,
    Problema,
    _lista,
    conectar,
    dbt_ejecutable,
    destino_prod,
    entorno_dbt,
    esquemas,
    kit_l4,
    leer_env,
    leer_perfil,
    parse,
    secretos,
    sin_secretos,
)


def huellas(con, esquemas_: set[str]) -> dict[str, tuple]:
    """«esquema.tabla» → (tipo, oid, relfilenode, filas escritas, max(_loaded_at)) de cada tabla
    o vista. El oid cambia si dbt vuelve a crear una vista; el relfilenode, si vuelve a crear una
    tabla; las filas insertadas, cambiadas o borradas (pg_stat_user_tables), si un snapshot o un
    incremental escriben en ella sin crearla de nuevo."""
    from psycopg import sql

    filas = con.execute(
        "select n.nspname, c.relname, c.relkind, c.oid::bigint, c.relfilenode, "
        "s.n_tup_ins + s.n_tup_upd + s.n_tup_del from pg_class c "
        "join pg_namespace n on n.oid = c.relnamespace "
        "left join pg_stat_user_tables s on s.relid = c.oid "
        "where n.nspname = any(%s) and c.relkind in ('r', 'v', 'm', 'p')",
        (sorted(esquemas_),),
    ).fetchall()
    cargadas = {
        (e, t)
        for e, t in con.execute(
            "select table_schema, table_name from information_schema.columns "
            "where column_name = '_loaded_at' and table_schema = any(%s)",
            (sorted(esquemas_),),
        )
    }
    resultado = {}
    for esquema, tabla, tipo, oid, nodo, escritas in filas:
        ultima = None
        if (esquema, tabla) in cargadas and tipo != "v":
            ultima = con.execute(
                sql.SQL("select max(_loaded_at)::text from {}").format(
                    sql.Identifier(esquema, tabla)
                )
            ).fetchone()[0]
        resultado[f"{esquema}.{tabla}"] = (tipo, oid, nodo, escritas, ultima)
    return resultado


# Lo que tarda en verse lo que escribió un proceso que ya terminó (dbt cierra sus conexiones al
# salir): medido en PostgreSQL 18.6, unos 15 ms. Una conexión que sigue abierta (otra carga en
# marcha) puede tardar hasta 10 s en volcar sus contadores.
PAUSA_ESTADISTICAS = 2.0
NO_CONCLUYENTE = (
    "prod o raw cambian mientras compruebo (¿otra carga en marcha: make materializar del L5, "
    "Dagster o make cargar del L3?): espera a que termine y repite make dev-prod"
)


def huellas_estables(
    esquemas_: set[str], pausa: float = PAUSA_ESTADISTICAS
) -> dict[str, tuple] | None:
    """Dos lecturas de huellas separadas por pausa, cada una en una conexión nueva que lee los
    contadores del momento (stats_fetch_consistency = none): la lectura si son iguales; None si
    difieren (algo escribe en esos esquemas mientras se mira)."""
    lecturas = []
    for vez in range(2):
        if vez:
            time.sleep(pausa)
        with conectar() as con:
            con.execute("set stats_fetch_consistency = none")
            lecturas.append(huellas(con, esquemas_))
    return lecturas[0] if lecturas[0] == lecturas[1] else None


OTRA_CONSTRUCCION = (
    "prod cambia mientras construyo en dev y otra sesión de la base lanza dbt con otro destino o "
    "escribe en prod (¿make materializar del L5, Dagster o make dbt del L4?): repite make "
    "dev-prod cuando no haya otra construcción en marcha"
)
CADA_VIGIA = 0.2  # segundos entre dos miradas a pg_stat_activity
ESPERA_VIGIA = 5.0  # segundos, como mucho, que se espera al vigía al terminar
# dbt pone delante de cada consulta un comentario con su destino ("target_name": "dev").
_RE_DESTINO_DBT = re.compile(r'"target_name"\s*:\s*"([^"]*)"')
_RE_COMENTARIO_SQL = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
_NOMBRE = r'(?:"[^"]+"|[\w$]+)'
_RE_ESCRITURA = re.compile(
    r"\b(?:create\s+(?:or\s+replace\s+)?(?:(?:temporary|temp|unlogged)\s+)?"
    r"(?:table|view|materialized\s+view)|alter\s+(?:table|view|materialized\s+view)|"
    r"drop\s+(?:table|view|materialized\s+view)|insert\s+into|merge\s+into|update|delete\s+from|"
    r"(?:truncate)(?:\s+table)?|refresh\s+materialized\s+view)\s+(?:if\s+(?:not\s+)?exists\s+)?"
    rf"(?:only\s+)?({_NOMBRE}(?:\s*\.\s*{_NOMBRE}){{1,2}})",
    re.IGNORECASE,
)


def escritas(consulta: str | None, esquemas_: set[str]) -> list[str]:
    """«esquema.tabla» de cada tabla o vista de esquemas_ en la que escribe la consulta (sin sus
    comentarios). Un nombre sin comillas va en minúsculas, como lo trata PostgreSQL."""
    salida = []
    for nombre in _RE_ESCRITURA.findall(_RE_COMENTARIO_SQL.sub(" ", consulta or "")):
        partes = [
            p[1:-1] if p.startswith('"') else p.lower()
            for p in (x.strip() for x in nombre.split("."))
        ]
        if partes[-2] in esquemas_:
            salida.append(f"{partes[-2]}.{partes[-1]}")
    return salida


def sesion_ajena(consulta: str | None, esquemas_: set[str]) -> bool:
    """¿Es la consulta de otra construcción? Sí si es de un dbt con un destino que no es dev
    (su comentario lo dice) o si, sin ser de dbt, escribe en una tabla de esquemas_. Las de tu
    dbt en dev no cuentan aunque escriban en prod: eso es justo lo que dev-prod detecta."""
    destino = _RE_DESTINO_DBT.search(consulta or "")
    if destino:
        return destino.group(1) != "dev"
    return bool(escritas(consulta, esquemas_))


LOG_DEV = KIT / "logs" / "dev-build" / "dbt.log"  # el de construir_dev (formato JSON)


def tamano_log() -> int:
    """Dónde acaba ahora el log de la corrida de dev (0 si aún no existe)."""
    try:
        return LOG_DEV.stat().st_size
    except OSError:
        return 0


def escritas_por_dev(desde: int, esquemas_: set[str]) -> list[str] | None:
    """Las tablas de esquemas_ en las que escribió tu dbt de dev según su log JSON: las
    sentencias (eventos SQLQuery) que el log añade desde el byte «desde», es decir, las de esta
    corrida. None si no se puede saber (no hay log, se ha rotado o no trae ninguna sentencia)."""
    try:
        with LOG_DEV.open("rb") as f:
            f.seek(0, 2)
            if f.tell() < desde:
                return None  # rotado durante la corrida
            f.seek(desde)
            lineas = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    sentencias = 0
    salida: set[str] = set()
    for linea in lineas:
        try:
            evento = json.loads(linea)
        except ValueError:
            continue
        if not isinstance(evento, dict) or (evento.get("info") or {}).get("name") != "SQLQuery":
            continue
        sentencias += 1
        salida.update(escritas((evento.get("data") or {}).get("sql"), esquemas_))
    return sorted(salida) if sentencias else None


class OtraConstruccion:
    """Mientras dura el bloque, mira pg_stat_activity cada CADA_VIGIA segundos (con una conexión
    de solo lectura) y apunta si alguna otra sesión de la base empezó en ese tiempo una consulta
    de otra construcción (sesion_ajena). Si no puede mirar, no apunta nada."""

    def __init__(self, esquemas_: set[str], cada: float = CADA_VIGIA) -> None:
        self.esquemas = esquemas_
        self.cada = cada
        self.vista = False
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._mirar, daemon=True)
        self._lista = threading.Event()

    def __enter__(self) -> OtraConstruccion:
        self._hilo.start()
        self._lista.wait(2 * ESPERA_VIGIA)  # que la primera mirada sea anterior a lo comparado
        return self

    def __exit__(self, *exc) -> None:
        self._parar.set()
        self._hilo.join(ESPERA_VIGIA)  # una base colgada no deja colgado make dev-prod (daemon)

    def _mirar(self) -> None:
        try:
            with conectar() as con:
                desde = con.execute("select clock_timestamp()").fetchone()[0]
                self._lista.set()
                while True:
                    for (consulta,) in con.execute(
                        "select query from pg_stat_activity where datname = current_database() "
                        "and pid <> pg_backend_pid() and backend_type = 'client backend' "
                        "and query_start >= %s",
                        (desde,),
                    ):
                        self.vista = self.vista or sesion_ajena(consulta, self.esquemas)
                    if self._parar.wait(self.cada):
                        return
        except Exception:  # noqa: BLE001 - sin vigía, dev-prod compara como antes
            self._lista.set()


def construir_dev(l4: Path, sal: str) -> tuple[int, list[str]]:
    """dbt build --target dev, con la sal solo en su proceso. Su salida va a la terminal sin
    secretos; devuelve el código y sus últimas líneas."""
    return _dbt_en_dev(l4, sal, ["build"], "dev-build")


def frescura_dev(l4: Path, sal: str) -> tuple[int, list[str]]:
    """dbt source freshness --target dev con una conexión de solo lectura: mira max(_loaded_at)
    de cada tabla de raw frente a sus plazos (warn_after, error_after). No escribe en la base."""
    return _dbt_en_dev(l4, sal, ["source", "freshness"], "dev-frescura", solo_lectura=True)


def _dbt_en_dev(
    l4: Path, sal: str, orden_dbt: list[str], carpeta: str, solo_lectura: bool = False
) -> tuple[int, list[str]]:
    valores = {**secretos(), sal: "PROYECTO_SAL"}
    orden = [
        dbt_ejecutable(), *orden_dbt, "--target", "dev", "--project-dir", os.fspath(l4),
        "--profiles-dir", os.fspath(l4), "--target-path", os.fspath(KIT / "target" / carpeta),
        "--log-path", os.fspath(KIT / "logs" / carpeta), "--no-use-colors",
        "--log-format-file", "json",  # escritas_por_dev lee sus sentencias (SQLQuery)
        "--no-partial-parse",  # el parcial se fía de la fecha de los ficheros, no de su contenido
    ]  # fmt: skip
    opciones = f"-c proyecto.sal={sal}" + (f" {SOLO_LECTURA}" if solo_lectura else "")
    entorno = entorno_dbt({"PGOPTIONS": opciones, "DBT_ENV_SECRET_SAL": sal})
    proceso = subprocess.Popen(
        orden, cwd=KIT, env=entorno, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    ultimas: list[str] = []
    assert proceso.stdout is not None
    for linea in proceso.stdout:
        linea = sin_secretos(linea.rstrip(), valores)
        ultimas = (ultimas + [linea])[-12:]
        print(linea, flush=True)
    return proceso.wait(), ultimas


def dev_prod(l4: Path) -> tuple[bool | None, str]:
    """(True, …) si dev se construye y prod no cambia; (False, …) con lo que falla; (None, …) si
    no se puede saber porque prod o raw cambian mientras se mira (otra carga en marcha)."""
    import psycopg

    perfil = leer_perfil(l4)
    if "dev" not in perfil.destinos or "prod" not in perfil.destinos:
        return False, (
            "profiles.yml del L4 necesita los destinos prod y dev (plantillas/"
            "profiles_fragmento.yml): make comprobar dice qué falta"
        )
    manifests = parse(l4, [destino_prod(perfil), "dev"])
    prod, dev = manifests[destino_prod(perfil)], manifests["dev"]
    for nombre, m in (("prod", prod), ("dev", dev)):
        if isinstance(m, str):
            return False, f"tu proyecto no se lee con el destino {nombre} (dbt parse): {m}"
    de_prod = set(esquemas(prod).values()) | {"raw"}
    de_dev = set(esquemas(dev).values())
    pisados = sorted(e for e in de_dev if e in de_prod or not e.startswith("dev_"))
    if pisados:
        return False, (
            f"en dev, tu proyecto escribiría en {', '.join(pisados)}, esquemas de prod o sin "
            "dev_: no lanzo dbt. Completa generate_schema_name (plantillas/macros/esquemas_dev.sql)"
        )
    sal = leer_env(l4 / ".env").get("PROYECTO_SAL", "")
    if not sal:
        return False, f"no encuentro PROYECTO_SAL en {l4}/.env: make sal en el kit del L4"
    try:
        with OtraConstruccion(de_prod) as otra:
            antes = huellas_estables(de_prod)
            if antes is None:
                return None, NO_CONCLUYENTE  # sin lanzar dbt
            desde = tamano_log()
            codigo, ultimas = construir_dev(l4, sal)
            if codigo != 0:
                cola = " | ".join(x for x in ultimas if x.strip())[-600:]
                return False, f"dbt build --target dev terminó con el código {codigo}: {cola}"
            time.sleep(PAUSA_ESTADISTICAS)  # que se vean los contadores de lo que dbt escribió
            despues = huellas_estables(de_prod)
        if despues is None:
            return None, NO_CONCLUYENTE
        with conectar() as con:
            en_dev = huellas(con, de_dev)
    except (Problema, psycopg.Error) as exc:
        primera = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        texto = sin_secretos(primera, secretos())
        if isinstance(exc, (Problema, psycopg.OperationalError)):
            return False, (
                f"no se pudo conectar: {texto}: ¿está levantada la base (make base en el L3)?"
            )
        return False, f"la base respondió con un error ({type(exc).__name__}): {texto}"
    cambios = sorted(k for k in antes.keys() | despues.keys() if antes.get(k) != despues.get(k))
    por_dev = escritas_por_dev(desde, de_prod)
    if por_dev:
        # Su log lo dice: FALLO aunque a la vez otra sesión construyera prod o cargara raw.
        return False, f"construir en dev ha escrito en prod: {_lista(por_dev)}"
    if any(k.startswith("raw.") for k in cambios):
        # dbt en dev no escribe en raw: lo que cambia ahí es otra carga, no tu proyecto.
        return None, NO_CONCLUYENTE
    if cambios and otra.vista:
        # Otra sesión construía prod a la vez (un dbt con el destino prod no toca raw si no hay
        # filas nuevas): no se puede saber si el cambio es tuyo.
        return None, OTRA_CONSTRUCCION
    if cambios:
        return False, f"construir en dev ha cambiado prod: {_lista(cambios)}"
    print("--- dbt source freshness, destino dev, solo lectura (paso 5: tus plazos) ---")
    codigo, _ = frescura_dev(l4, sal)
    if codigo != 0:
        print(
            f"AVISO frescura: dbt source freshness terminó con el código {codigo}: mira arriba qué "
            "tabla pasa de error_after (ERROR STALE) o qué falla; no cambia lo que dice dev-prod",
            flush=True,
        )
    return True, (
        f"construido en dev ({len(en_dev)} tablas y vistas en {', '.join(sorted(de_dev))}) y prod "
        f"sin cambios ({len(antes)} tablas y vistas de {', '.join(sorted(de_prod))}: mismo oid, "
        "mismo relfilenode, ninguna fila escrita y mismo max(_loaded_at))"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.parse_args(argv)
    try:
        bien, mensaje = dev_prod(kit_l4())
    except Problema as exc:
        bien, mensaje = False, str(exc)
    nivel = "AVISO" if bien is None else "OK" if bien else "FALLO"
    print(f"{nivel} dev-prod: {mensaje}")
    return 0 if bien else 1


if __name__ == "__main__":
    sys.exit(main())
