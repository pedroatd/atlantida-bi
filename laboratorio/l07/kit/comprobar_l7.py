"""Comprobador de la capa semántica, el lakehouse y el Data Vault de tu proyecto (make comprobar).
Lee lo que declaras en l7.yml y tu proyecto dbt del kit del L4 (con dbt parse sobre una copia
temporal, que no conecta a la base), y mira, con una línea por comprobación (OK, AVISO o FALLO),
con el modelo, el fichero y la línea:

1. que l7.yml es válido y no le queda ningún COMPLETA;
2. que hay una time spine: un modelo con time_spine (y su standard_granularity_column) o uno que
   se llama metricflow_time_spine;
3. que cada hecho de modelo.yml del L4 tiene su modelo semántico, con agg_time_dimension y
   entidades primaria y foránea;
4. que cada métrica de l7.yml está en la capa semántica (semantic_manifest.json) y que la de un KPI
   de cociente (tipo: ratio) es ratio o derived; una media (agg: average), en la métrica o en sus
   métricas de entrada, da AVISO: solo es un error si la columna ya es un cociente;
5. con base: que cada métrica responde a mf query por meses (sesión de solo lectura), y que la
   time spine cubre las fechas de cada hecho (AVISO si no);
6. con base: el lakehouse (lakehouse/proyecto.duckdb, de make lakehouse): las relaciones de los
   esquemas declarados, con los mismos recuentos que en PostgreSQL, y al menos dos consultas en
   consultas/ que dan lo mismo en los dos motores (make comparar, que se recalcula aquí);
7. el Data Vault: al menos un hub y un satélite en models/vault/, claves con clave_hash() (la
   macro del kit), incrementales de solo inserción, que leen staging con ref() y nunca raw con
   source(), con la columna de carga en el staging que leen, con las pruebas de sus claves y con
   una prueba de cuadre en tests/vault/;
8. que no hay secretos en los ficheros: dice el fichero y la línea, nunca el valor.

Solo lee: cada conexión a la base es de solo lectura, y dbt parse y mf trabajan sobre una copia
del proyecto en target/ de este kit, nunca en el del L4. Con --consultar, consulta métricas a
MetricFlow (make consultar). Los demás módulos del kit usan lo que da este."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
L4_POR_OMISION = "../l04-kit"
L6_POR_OMISION = "../l06-kit"
# Toda conexión del kit es de solo lectura: el kit nunca escribe en una base salvo make vault, que
# lanza dbt en el destino dev.
SOLO_LECTURA = "-c default_transaction_read_only=on"
TIPOS = ("simple", "ratio", "derived")
CARGA_AUTO = ("_loaded_at", "_airbyte_extracted_at")  # dlt (L3) y Airbyte (parte opcional del L3)
PREFIJOS = {"hub_": "hub", "lnk_": "link", "sat_": "satelite"}
MACROS_CLAVE = ("clave_hash(", "satelite_kit(")
POR = {"dia": "day", "mes": "month", "anio": "year"}
LAKEHOUSE = KIT / "lakehouse"
DUCKDB = LAKEHOUSE / "proyecto.duckdb"
EXTENSIONES = KIT / ".duckdb" / "extensiones"  # la extensión postgres de DuckDB, dentro del kit
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
NO_REVISAR = {".venv", "target", "logs", "__pycache__", ".git", "dbt_packages", ".dagster",
              ".duckdb", "lakehouse", "lakehouse.nuevo"}  # fmt: skip
# dbt_packages/ sí se copia (los paquetes que instaló dbt deps): sin él, un proyecto con
# packages.yml no se lee.
NO_COPIAR = shutil.ignore_patterns(".venv", "target", "logs", ".env", "__pycache__", ".git",
                                   ".user.yml")  # fmt: skip
ANSI = re.compile(r"\x1b\[[0-9;]*m")


# --- Errores que se explican sin traza ------------------------------------------------------------


class Problema(ValueError):
    """Algo que el kit explica en una línea (sin traza): qué falta y qué hacer."""


class HuecoSinCompletar(Problema):
    """Un «COMPLETA» de una plantilla que aún no has completado."""

    def __init__(self, donde: str, pista: str):
        super().__init__(f"{donde}: sin completar: {pista}")


# --- Rutas de los otros kits --------------------------------------------------------------------


def casa(ruta: str) -> Path:
    """Una ruta con ~ al principio que el shell no ha expandido (zsh no lo hace tras «=»)."""
    if ruta == "~" or ruta.startswith("~/"):
        ruta = str(Path.home()) + ruta[1:]
    return Path(ruta)


def _kit(variable: str, omision: str) -> Path:
    ruta = casa(os.environ.get(variable) or omision)
    return ruta if ruta.is_absolute() else (KIT / ruta).resolve()


def kit_l3() -> Path:
    """El kit del L3 (L3_KIT; por omisión, ../l03-kit): solo se lee su .env, la conexión."""
    return _kit("L3_KIT", L3_POR_OMISION)


def kit_l4() -> Path:
    """El kit del L4 (L4_KIT; por omisión, ../l04-kit): tu proyecto dbt."""
    return _kit("L4_KIT", L4_POR_OMISION)


def kit_l6() -> Path | None:
    """El kit del L6 (L6_KIT; por omisión, ../l06-kit), si está: es opcional."""
    ruta = _kit("L6_KIT", L6_POR_OMISION)
    return ruta if (ruta / "calidad.yml").is_file() else None


def _leer_yaml(ruta: Path, que: str):
    if not ruta.is_file():
        raise Problema(f"no encuentro {ruta}, {que}")
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        return yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise Problema(f"{ruta.name}: no es YAML válido ({_primera(exc)})") from None


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException | str) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


def leer_env(ruta: Path) -> dict[str, str]:
    """Variables NOMBRE=valor de un .env (sin expandir nada)."""
    if not ruta.is_file():
        return {}
    variables = {}
    for linea in ruta.read_bytes().decode("utf-8", errors="replace").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        nombre, valor = linea.removeprefix("export ").split("=", 1)
        variables[nombre.strip()] = valor.strip().strip("'\"")
    return variables


def secretos() -> dict[str, str]:
    """Valor → de dónde viene («PROYECTO_CLAVE del .env del L3»), de las claves secretas."""
    encontrados = {}
    for kit, etiqueta in ((kit_l3(), "L3"), (kit_l4(), "L4")):
        for nombre, valor in leer_env(kit / ".env").items():
            if CLAVES_SECRETAS.search(nombre) and len(valor) >= MINIMO_SECRETO:
                encontrados.setdefault(valor, f"{nombre} del .env del {etiqueta}")
    clave = os.environ.get("PROYECTO_CLAVE", "")
    if len(clave) >= MINIMO_SECRETO:
        encontrados.setdefault(clave, "PROYECTO_CLAVE del .env del L3")
    return encontrados


def sin_secretos(texto: str, valores: Iterable[str]) -> str:
    for v in sorted(valores, key=len, reverse=True):
        texto = texto.replace(v, "***")
    return URL_CON_CREDENCIALES.sub(lambda m: m.group(0).split("://")[0] + "://***@", texto)


def parametros_conexion() -> dict[str, str]:
    """La base «proyecto» del kit del L3 (las variables PROYECTO_* de su .env, que make lee)."""
    if not os.environ.get("PROYECTO_CLAVE"):
        raise Problema(
            "falta la variable PROYECTO_CLAVE: está en el .env del kit del L3; ejecuta las órdenes "
            "con make, que lo lee de L3_KIT (por omisión, ../l03-kit)"
        )
    return {
        "host": os.environ.get("PROYECTO_HOST", "127.0.0.1"),
        "port": os.environ.get("PROYECTO_PUERTO", "5440"),
        "user": os.environ.get("PROYECTO_USUARIO", "proyecto"),
        "password": os.environ["PROYECTO_CLAVE"],
        "dbname": os.environ.get("PROYECTO_BASE", "proyecto"),
    }


def conectar():
    """Una conexión de solo lectura a tu base: cualquier escritura falla. Lleva una sal al azar
    (no la tuya, que el kit no lee) para que las vistas de staging que la piden se puedan leer:
    sus seudónimos no son los reales, y el kit no los necesita."""
    import secrets as azar

    import psycopg

    con = psycopg.connect(
        **parametros_conexion(), connect_timeout=10, options=SOLO_LECTURA, autocommit=True
    )
    con.execute("select set_config('proyecto.sal', %s, false)", (azar.token_hex(32),))
    return con


def error_de_base(exc: BaseException) -> str:
    """Un error de la base en una línea, sin secretos."""
    import psycopg

    texto = sin_secretos(_primera(exc), secretos())
    if isinstance(exc, (Problema, psycopg.OperationalError)):
        return f"no se pudo conectar: {texto}: ¿está levantada la base (make base en el L3)?"
    return f"la base respondió con un error ({type(exc).__name__}): {texto}"


def _lista(nombres: Iterable[str], maximo: int = 5) -> str:
    nombres = sorted(nombres)
    texto = ", ".join(nombres[:maximo])
    return texto + (f" (y {len(nombres) - maximo} más)" if len(nombres) > maximo else "")


def lineas_yaml(texto: str) -> dict[tuple, int]:
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("semantica",
    "metricas", 0, "tipo")."""
    lineas: dict[tuple, int] = {}

    def recorrer(nodo, ruta):
        if isinstance(nodo, yaml.MappingNode):
            for clave, valor in nodo.value:
                sub = (*ruta, clave.value)
                lineas[sub] = clave.start_mark.line + 1
                recorrer(valor, sub)
        elif isinstance(nodo, yaml.SequenceNode):
            for i, valor in enumerate(nodo.value):
                lineas[(*ruta, i)] = valor.start_mark.line + 1
                recorrer(valor, (*ruta, i))

    try:
        recorrer(yaml.compose(texto), ())
    except yaml.YAMLError:
        pass
    return lineas


# --- Veredictos ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Veredicto:
    nivel: str  # OK, AVISO o FALLO
    que: str
    mensaje: str

    def __str__(self) -> str:
        return f"{self.nivel} {self.que}: {self.mensaje}"


def _ok(que, mensaje):
    return Veredicto("OK", que, mensaje)


def _aviso(que, mensaje):
    return Veredicto("AVISO", que, mensaje)


def _fallo(que, mensaje):
    return Veredicto("FALLO", que, mensaje)


# --- 1. l7.yml ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Metrica:
    kpi: str
    metrica: str
    tipo: str
    linea: int


@dataclass(frozen=True)
class L7:
    tiempo: str
    metricas: tuple[Metrica, ...]
    esquemas: tuple[str, ...]
    consultas: Path
    proceso: str
    columna_carga: str
    lineas: dict = field(default_factory=dict, compare=False)

    def linea(self, *ruta) -> str:
        n = self.lineas.get(ruta) or self.lineas.get(ruta[:-1]) or self.lineas.get(ruta[:1])
        return f"l7.yml, línea {n}" if n else "l7.yml"

    def columnas_carga(self) -> tuple[str, ...]:
        """Las columnas de carga que se buscan: _loaded_at, _airbyte_extracted_at y la tuya."""
        propia = () if self.columna_carga == "auto" else (self.columna_carga,)
        return (*propia, *(c for c in CARGA_AUTO if c not in propia))


def leer_l7(ruta: Path) -> tuple[L7 | None, list[Veredicto]]:
    """l7.yml validado: lo declarado, o los problemas, cada uno con su línea."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_fallo(nombre, f"no encuentro {ruta}")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(nombre, f"no es YAML válido ({_primera(exc)})")]
    pendientes = [
        _fallo(f"{nombre}, línea {n}", "sin completar: " + linea.split("COMPLETA", 1)[1]
               .lstrip(":").strip().rstrip("\"'"))
        for n, linea in enumerate(texto.splitlines(), 1)
        if "COMPLETA" in linea and not linea.lstrip().startswith("#")
    ]  # fmt: skip
    if pendientes:
        return None, pendientes
    if not isinstance(datos, dict):
        return None, [_fallo(nombre, "debe ser un mapa (version, semantica, lakehouse y vault)")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def problema(ruta_yaml: tuple, mensaje: str):
        n = next((lineas[ruta_yaml[:i]] for i in range(len(ruta_yaml), 0, -1)
                  if ruta_yaml[:i] in lineas), None)  # fmt: skip
        problemas.append(_fallo(f"{nombre}, línea {n}" if n else nombre, mensaje))

    def seccion(clave: str) -> dict:
        valor = datos.get(clave)
        if not isinstance(valor, dict):
            problema((clave,), f"falta «{clave}» (mira la plantilla del kit)")
            return {}
        return valor

    semantica, lakehouse, vault = seccion("semantica"), seccion("lakehouse"), seccion("vault")
    tiempo = str(semantica.get("tiempo") or "").strip()
    if semantica and not tiempo:
        problema(("semantica", "tiempo"), "falta «tiempo»: el modelo de tu time spine")
    metricas: list[Metrica] = []
    lista = semantica.get("metricas")
    if semantica and not isinstance(lista, list):
        problema(("semantica", "metricas"), "falta «metricas»: una por KPI de tu documento")
        lista = []
    vistas = set()
    for i, m in enumerate(lista or []):
        ruta_m = ("semantica", "metricas", i)
        if not isinstance(m, dict):
            problema(ruta_m, "cada métrica es un mapa (kpi, metrica y tipo)")
            continue
        for campo in ("kpi", "metrica", "tipo"):
            if not str(m.get(campo) or "").strip():
                problema((*ruta_m, campo), f"métrica n.º {i + 1}: falta «{campo}»")
        tipo = str(m.get("tipo") or "").strip().lower()
        if tipo and tipo not in TIPOS:
            problema(
                (*ruta_m, "tipo"),
                f"métrica n.º {i + 1}: «tipo» es simple, ratio o derived; dice «{m['tipo']}»",
            )
        nombre_m = str(m.get("metrica") or "").strip()
        if nombre_m in vistas:
            problema((*ruta_m, "metrica"), f"la métrica «{nombre_m}» se repite")
        vistas.add(nombre_m)
        linea = lineas.get((*ruta_m, "metrica")) or lineas.get(ruta_m) or 0
        metricas.append(Metrica(str(m.get("kpi") or "").strip(), nombre_m, tipo, linea))
    if semantica and isinstance(lista, list):
        if len(metricas) < 3:
            problema(
                ("semantica", "metricas"),
                f"declara {len(metricas)} métricas: hacen falta al menos tres, una por KPI",
            )
        if metricas and not any(m.tipo == "ratio" for m in metricas):
            problema(
                ("semantica", "metricas"),
                "ninguna métrica es de tipo ratio: al menos un KPI es un cociente",
            )
    esquemas = lakehouse.get("esquemas")
    if lakehouse and (not isinstance(esquemas, list) or not esquemas):
        problema(("lakehouse", "esquemas"), "falta «esquemas»: los de tus marts, en una lista")
        esquemas = []
    consultas = str(lakehouse.get("consultas") or "consultas/").strip()
    proceso = str(vault.get("proceso") or "").strip()
    if vault and not proceso:
        problema(("vault", "proceso"), "falta «proceso»: qué proceso de negocio guarda tu vault")
    carga = str(vault.get("columna_carga") or "auto").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", carga):
        problema(("vault", "columna_carga"),
                 f"«columna_carga» es auto o el nombre de una columna; dice «{carga}»")  # fmt: skip
    if problemas:
        return None, problemas
    ruta_consultas = Path(consultas)
    if not ruta_consultas.is_absolute():
        ruta_consultas = (ruta.parent / ruta_consultas).resolve()
    return L7(tiempo, tuple(metricas), tuple(str(e) for e in esquemas), ruta_consultas, proceso,
              carga, lineas), []  # fmt: skip


# --- El proyecto dbt del L4, en una copia ---------------------------------------------------------


def dbt_ejecutable() -> str:
    """El dbt del mismo entorno que este Python (el de uv.lock del kit)."""
    junto = Path(sys.executable).with_name("dbt")
    if junto.is_file():
        return os.fspath(junto)
    encontrado = shutil.which("dbt")
    if not encontrado:
        raise Problema("no encuentro dbt: ejecuta las órdenes con make (uv run --locked)")
    return encontrado


def entorno_dbt(extra: dict[str, str] | None = None) -> dict[str, str]:
    quitar = {"PGOPTIONS", "DBT_PROFILES_DIR", "DBT_PROJECT_DIR", "DBT_TARGET_PATH"}
    entorno = {k: v for k, v in os.environ.items() if k not in quitar}
    entorno.update(DO_NOT_TRACK="1", DBT_SEND_ANONYMOUS_USAGE_STATS="False")
    return {**entorno, **(extra or {})}


@contextlib.contextmanager
def copia_del_proyecto(l4: Path) -> Iterator[Path]:
    """Una copia del proyecto del L4 (sin .env, target/ ni logs/) en target/ de este kit, que se
    borra al salir: dbt parse, dbt build y mf trabajan en ella, nunca en el kit del L4."""
    if not (l4 / "dbt_project.yml").is_file():
        raise Problema(
            f"no encuentro {l4}/dbt_project.yml, el del kit del L4 (tu proyecto dbt): "
            "L4_KIT=$HOME/ruta/al/l04-kit"
        )
    (KIT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="copia-", dir=KIT / "target") as carpeta:
        copia = Path(carpeta) / "proyecto"
        shutil.copytree(l4, copia, ignore=NO_COPIAR, symlinks=False)
        yield copia


def ejecutar_dbt(copia: Path, argumentos: list[str], extra: dict[str, str] | None = None):
    """dbt con la copia como proyecto y como carpeta de perfiles; target/ y logs/ dentro de ella."""
    orden = [
        dbt_ejecutable(), *argumentos, "--project-dir", os.fspath(copia), "--profiles-dir",
        os.fspath(copia), "--target-path", os.fspath(copia / "target"), "--log-path",
        os.fspath(copia / "logs"), "--no-use-colors", "--no-partial-parse",
    ]  # fmt: skip
    return subprocess.run(
        orden, cwd=copia, env=entorno_dbt(extra), capture_output=True, text=True, timeout=1800
    )


LITERAL = re.compile(r"\"[^\"]*\"|'[^']*'|«[^»]*»")


def sin_literales(texto: str) -> str:
    """Un mensaje de error de un motor sin lo que cita entre comillas (puede ser un valor del
    dato): «…» en su lugar."""
    return LITERAL.sub("«…»", texto)


def sin_jinja(codigo: str) -> str:
    """El código sin comentarios de Jinja ({# … #}), con sus saltos de línea."""
    return re.sub(r"\{#.*?#\}", lambda m: "\n" * m[0].count("\n"), codigo, flags=re.S)


def sin_comentarios(codigo: str) -> str:
    """El SQL de un modelo sin comentarios de Jinja ({# … #}) ni de SQL (-- …), con sus saltos
    de línea: cada línea sigue en su sitio. Solo para buscar texto del SQL: un {{ … }} dentro de
    un «--» se ejecuta igual (Jinja va antes que el SQL)."""
    return re.sub(r"--[^\n]*", "", sin_jinja(codigo))


# Una llamada viva a hueco(…): dentro de {{ … }}, aunque esté en un comentario «--» o tras un
# «--» de una cadena, porque Jinja la ejecuta antes que el SQL. Solo {# … #} es inerte.
HUECO_VIVO = re.compile(r"\{\{[^}]*?\bhueco\(")


def lineas_hueco(codigo: str) -> list[int]:
    """Las líneas (desde 1) con una llamada viva a hueco(…) o un COMPLETA fuera de los
    comentarios (la cabecera de una plantilla nombra hueco(…) y sus líneas «-- COMPLETA» dicen
    qué completar: eso no cuenta)."""
    texto = sin_jinja(codigo)
    lineas = {texto.count("\n", 0, m.end()) + 1 for m in HUECO_VIVO.finditer(texto)}
    lineas |= {n for n, x in enumerate(sin_comentarios(codigo).splitlines(), 1) if "COMPLETA" in x}
    return sorted(lineas)


def con_hueco(codigo: str) -> bool:
    """Si el código aún llama a hueco(…) o lleva un COMPLETA (lineas_hueco)."""
    return bool(lineas_hueco(codigo))


def linea_codigo(l4: Path, rel: str, patron: str | re.Pattern) -> str:
    """«fichero, línea N» de la primera línea fuera de los comentarios que casa con el patrón,
    o el fichero."""
    ruta = l4 / rel
    if ruta.is_file():
        codigo = sin_comentarios(ruta.read_text(encoding="utf-8"))
        for n, linea in enumerate(codigo.splitlines(), 1):
            if re.search(patron, linea):
                return f"{rel}, línea {n}"
    return rel


def linea_hueco(l4: Path, rel: str) -> str:
    """«fichero, línea N» del primer hueco (lineas_hueco), o el fichero."""
    ruta = l4 / rel
    if ruta.is_file() and (lineas := lineas_hueco(ruta.read_text(encoding="utf-8"))):
        return f"{rel}, línea {lineas[0]}"
    return rel


def explicar_dbt(salida: str, copia: Path | None = None) -> str:
    """Lo que importa de un error de dbt, en una línea, con las rutas de tu proyecto (no las de la
    copia) y sin secretos."""
    lineas = [ANSI.sub("", x).strip() for x in salida.splitlines()]
    lineas = [re.sub(r"^\d\d:\d\d:\d\d\s+", "", x) for x in lineas if x.strip()]
    if copia is not None:
        lineas = [x.replace(os.fspath(copia) + "/", "").replace(os.fspath(copia), ".")
                  for x in lineas]  # fmt: skip
    # Lo que dice la base tras «Database Error» puede citar un valor del dato: sin literales.
    de_la_base = False
    for i, x in enumerate(lineas):
        if re.search(r"Database Error", x):
            de_la_base = True
        elif de_la_base:
            lineas[i] = sin_literales(x)
    errores = []
    for i, x in enumerate(lineas):
        if re.search(r"error|not found|could not|no se|completa ", x, re.I) and not re.search(
            r"^(Encountered an error|Done\.|Finished running)", x
        ):
            errores.append(x)
            # «Parsing Error» y «Compilation Error» dicen el qué en la línea siguiente.
            if re.fullmatch(r"\w+ Error( in .*)?:?", x) and i + 1 < len(lineas):
                errores.append(lineas[i + 1])
    utiles = [
        x for x in (errores or lineas) if not x.startswith(("Running with dbt", "Registered"))
    ]
    texto = " ".join(dict.fromkeys(utiles[:4]))[:600] or "dbt falló sin decir por qué"
    return sin_secretos(texto, secretos())


@dataclass(frozen=True)
class Parse:
    manifest: dict
    semantica: dict  # semantic_manifest.json


# --- I2: el manifest completo ---------------------------------------------------------------------
# En una máquina cargada, `dbt parse` puede dejar modelos sin dependencias (depends_on vacío o con
# menos nodos de los que el modelo cita). Copia de lo que usa la plataforma del curso: una prueba
# del repositorio las mantiene iguales.
RE_DEPENDENCIA: re.Pattern[str] = re.compile(
    r"\b(?:ref|source)\s*\(\s*(['\"])(?:\\.|(?!\1).)*\1|(['\"])(?:\\.|(?!\2).)*\2", re.DOTALL
)
_RE_COMENTARIO_JINJA = re.compile(r"\{#.*?#\}", re.DOTALL)
_RE_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_TIPOS_CON_DEPENDENCIAS = ("model", "snapshot")
_NOMBRES_MAXIMOS = 3  # nombres de modelo que se citan en un aviso o un fallo


def _modelos(modelos: list[str]) -> str:
    """«N modelos sin dependencias (a, b, c)» («1 modelo» en singular), con como mucho tres
    nombres."""
    citados = ", ".join(modelos[:_NOMBRES_MAXIMOS])
    return f"{len(modelos)} modelo{'' if len(modelos) == 1 else 's'} sin dependencias ({citados})"


def dependencias_ausentes(manifest: dict) -> list[str]:
    """Los unique_id (ordenados) de los modelos y snapshots incompletos (R2): depends_on vacío
    aunque el código cite ref o source (o el manifest le dé refs o sources), o con menos nodos
    que refs distintos más sources distintos (pérdida parcial). Los refs se distinguen por nombre
    y versión, no por paquete (ref('x') y ref('proyecto', 'x') son el mismo nodo), y del código
    solo cuentan las llamadas de Jinja (_cita_dependencia)."""
    ausentes = []
    for uid, nodo in manifest.get("nodes", {}).items():
        if nodo.get("resource_type") not in _TIPOS_CON_DEPENDENCIAS:
            continue
        nodos = set(nodo.get("depends_on", {}).get("nodes") or [])
        refs = {_clave_ref(r) for r in nodo.get("refs") or []}
        fuentes = {tuple(s) for s in nodo.get("sources") or []}
        cita = bool(refs or fuentes or _cita_dependencia(nodo.get("raw_code") or ""))
        if (not nodos and cita) or len(nodos) < len(refs) + len(fuentes):
            ausentes.append(uid)
    return sorted(ausentes)


def _cita_dependencia(codigo: str) -> bool:
    """¿Llama el código a ref o source desde Jinja ({{ … }} o {% … %}, sin comentarios Jinja)?
    Un ref o un source dentro de un literal (el texto de hueco("…")) o fuera de Jinja no cuenta:
    RE_DEPENDENCIA casa la llamada con su primer argumento (grupo 1) o un literal entero."""
    for bloque in _RE_JINJA.findall(_RE_COMENTARIO_JINJA.sub("", codigo)):
        if any(m.group(1) for m in RE_DEPENDENCIA.finditer(bloque)):
            return True
    return False


def _clave_ref(ref) -> str:
    """(name, version) de un ref del manifest (un dict; en manifests antiguos, una lista)."""
    if isinstance(ref, dict):
        return json.dumps([ref.get("name"), ref.get("version")])
    return json.dumps(list(ref)[-1:])


def parse(copia: Path, destino: str | None = None) -> Parse | str:
    """dbt parse de la copia: sus artefactos, o el error en una línea. Si el manifest sale
    incompleto (I2), lo repite una vez; si sigue incompleto, el error dice qué repetir."""
    argumentos = ["parse", "--quiet"] + (["--target", destino] if destino else [])
    manifest = copia / "target" / "manifest.json"
    for intento in (1, 2):
        r = ejecutar_dbt(copia, argumentos)
        if r.returncode != 0 or not manifest.is_file():
            return explicar_dbt(r.stdout + r.stderr, copia)
        datos = json.loads(manifest.read_text(encoding="utf-8"))
        ausentes = dependencias_ausentes(datos)
        if not ausentes:
            break
        if intento == 2:
            nodos = datos.get("nodes", {})
            nombres = [nodos.get(u, {}).get("name") or u.split(".")[-1] for u in ausentes]
            return f"dbt parse dejó {_modelos(nombres)} dos veces: repite make comprobar"
    semantica = copia / "target" / "semantic_manifest.json"
    return Parse(
        datos,
        json.loads(semantica.read_text(encoding="utf-8")) if semantica.is_file() else {},
    )


@dataclass(frozen=True)
class Perfil:
    nombre: str
    por_omision: str | None
    destinos: dict[str, dict]


def leer_perfil(l4: Path) -> Perfil:
    """El perfil de profiles.yml del L4 que usa su dbt_project.yml."""
    proyecto = _leer_yaml(l4 / "dbt_project.yml", "el del kit del L4 (L4_KIT)")
    nombre = str((proyecto or {}).get("profile") or "")
    perfiles = _leer_yaml(l4 / "profiles.yml", "el profiles.yml del kit del L4")
    perfil = (perfiles or {}).get(nombre) if isinstance(perfiles, dict) else None
    if not isinstance(perfil, dict):
        raise Problema(f"profiles.yml del L4 no tiene el perfil «{nombre}» de dbt_project.yml")
    destinos = perfil.get("outputs") if isinstance(perfil.get("outputs"), dict) else {}
    return Perfil(nombre, perfil.get("target"), destinos)


def _modelos_por_nombre(manifest: dict) -> dict[str, dict]:
    return {
        n["name"]: n for n in manifest.get("nodes", {}).values() if n["resource_type"] == "model"
    }


def _fichero(nodo: dict) -> str:
    ruta = nodo.get("patch_path") or nodo.get("original_file_path") or ""
    return ruta.split("://", 1)[-1]


def linea_de(l4: Path, rel: str, nombre: str) -> int | None:
    """La línea de «name: nombre» (en bloque o en un mapa {name: nombre, …}) de un YAML."""
    ruta = l4 / rel
    if not ruta.is_file() or not rel.endswith((".yml", ".yaml")):
        return None
    n = re.escape(nombre)
    patron = re.compile(rf"^\s*(-\s*)?name:\s*['\"]?{n}['\"]?\s*(#.*)?$|\{{\s*name:\s*['\"]?{n}\b")
    for i, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        if patron.search(linea):
            return i
    return None


def donde(l4: Path, nodo: dict) -> str:
    """«models/semantic/_semantica.yml, línea 3» del nodo en su YAML, o su fichero."""
    rel = _fichero(nodo)
    linea = linea_de(l4, rel, nodo.get("name", ""))
    return f"{rel}, línea {linea}" if linea else rel


# --- 2. Time spine ------------------------------------------------------------------------------

SIN_TIME_SPINE = (
    "sin time spine: MetricFlow necesita un modelo con un día por fila. Copia "
    "plantillas/models/tiempo/ (metricflow_time_spine.sql y _tiempo.yml) a models/tiempo/ del L4 "
    "y complétalo, o declara tu dimensión de fechas con time_spine y "
    "standard_granularity_column; después, su nombre en semantica.tiempo de l7.yml"
)
SIN_DECLARAR = (
    "metricflow_time_spine vale por su nombre (la forma antigua), sin time_spine en su YAML: "
    "declara time_spine con su standard_granularity_column, como en "
    "plantillas/models/tiempo/_tiempo.yml"
)


def comprobar_tiempo(l4: Path, manifest: dict, l7: L7 | None) -> list[Veredicto]:
    modelos = _modulos_tiempo(manifest)
    if not modelos:
        return [_fallo("tiempo", SIN_TIME_SPINE)]
    hallazgos = []
    for _, nodo in sorted(modelos.items()):
        rel = nodo.get("original_file_path") or ""
        if con_hueco(nodo.get("raw_code") or ""):
            hallazgos.append(_fallo("tiempo", f"{rel}: sin completar (quita hueco(…) al hacerlo)"))
    if l7 is not None and l7.tiempo not in modelos:
        hallazgos.append(
            _fallo(
                "tiempo",
                f"{l7.linea('semantica', 'tiempo')}: semantica.tiempo dice «{l7.tiempo}», que no "
                f"es tu time spine ({_lista(modelos)})",
            )
        )
    if not hallazgos:
        nombre = l7.tiempo if l7 else sorted(modelos)[0]
        hallazgos.append(_ok("tiempo", f"time spine en {nombre} ({_fichero(modelos[nombre])})"))
        if not (modelos[nombre].get("time_spine") or {}).get("standard_granularity_column"):
            hallazgos.append(_aviso("tiempo", SIN_DECLARAR))
    return hallazgos


def _modulos_tiempo(manifest: dict) -> dict[str, dict]:
    """Los modelos que MetricFlow toma como time spine: con time_spine y su columna, o el que se
    llama metricflow_time_spine (la forma antigua)."""
    return {
        nombre: n
        for nombre, n in _modelos_por_nombre(manifest).items()
        if (n.get("time_spine") or {}).get("standard_granularity_column")
        or nombre == "metricflow_time_spine"
    }


# --- 3. Modelos semánticos ----------------------------------------------------------------------


def leer_modelo_l4(l4: Path) -> dict:
    datos = _leer_yaml(l4 / "modelo.yml", "el modelo.yml del kit del L4 (tus hechos y dimensiones)")
    if not isinstance(datos, dict) or not isinstance(datos.get("hechos"), dict):
        raise Problema("modelo.yml del L4 no declara «hechos»")
    return datos


def explicar_parse_semantico(l4: Path, error: str) -> list[Veredicto]:
    """Los errores de dbt parse que son de la capa semántica (dbt valida el manifiesto semántico
    al leer el proyecto), dichos como el resto de las comprobaciones."""
    hallazgos = []
    if "time spine" in error:
        hallazgos.append(_fallo("tiempo", SIN_TIME_SPINE))
    for medida in sorted(set(re.findall(r"Aggregation time dimension for measure (\w+)", error))):
        donde_medida = next(
            (f"{r.relative_to(l4).as_posix()}, línea {n}"
             for r in sorted((l4 / "models").rglob("*.y*ml"))
             if (n := linea_de(l4, r.relative_to(l4).as_posix(), medida))),
            "models/semantic/",
        )  # fmt: skip
        hallazgos.append(
            _fallo(
                "semantica",
                f"la medida {medida} ({donde_medida}): sin agg_time_dimension: defaults: "
                "{agg_time_dimension: …} en su modelo semántico, la dimensión de tiempo del hecho",
            )
        )
    return hallazgos


def comprobar_semantica(l4: Path, manifest: dict, modelo: dict) -> list[Veredicto]:
    hallazgos = []
    semanticos = list(manifest.get("semantic_models", {}).values())
    hechos = [str(h).rsplit(".", 1)[-1] for h in modelo.get("hechos") or {}]
    for fct in hechos:
        suyos = [
            s for s in semanticos
            if any(u.rsplit(".", 1)[-1] == fct for u in s.get("depends_on", {}).get("nodes", []))
        ]  # fmt: skip
        if not suyos:
            hallazgos.append(
                _fallo(
                    "semantica",
                    f"{fct} (modelo.yml del L4): sin modelo semántico: añádelo a "
                    "models/semantic/ (plantillas/models/semantic/_semantica.yml) con model: "
                    f"ref('{fct}')",
                )
            )
            continue
        for s in suyos:
            lugar = f"{s['name']} ({donde(l4, s)})"
            medidas = s.get("measures") or []
            por_omision = (s.get("defaults") or {}).get("agg_time_dimension")
            if not por_omision and (not medidas or any(not m.get("agg_time_dimension")
                                                       for m in medidas)):  # fmt: skip
                hallazgos.append(
                    _fallo(
                        "semantica",
                        f"{lugar}: sin agg_time_dimension: defaults: {{agg_time_dimension: …}}, "
                        "la dimensión de tiempo del hecho",
                    )
                )
            tipos = {e.get("type") for e in s.get("entities") or []}
            for tipo, que in (("primary", "el grano del hecho"),
                              ("foreign", "una clave hacia una dimensión")):  # fmt: skip
                if tipo not in tipos:
                    hallazgos.append(
                        _fallo(
                            "semantica",
                            f"{lugar}: sin entidad {tipo} ({que}): {{name: …, type: {tipo}, "
                            "expr: …}} en entities",
                        )
                    )
    if not hallazgos:
        hallazgos.append(
            _ok("semantica", f"{len(hechos)} hechos con su modelo semántico, tiempo y entidades")
        )
    return hallazgos


# --- 4. Métricas --------------------------------------------------------------------------------


def _medidas(semantica: dict) -> dict[str, dict]:
    return {
        m["name"]: m
        for s in semantica.get("semantic_models") or []
        for m in s.get("measures") or []
    }


def _es_media(metrica: dict, medidas: dict[str, dict]) -> bool:
    """Una métrica simple que es la media (agg: average) de una columna."""
    parametros = metrica.get("type_params") or {}
    medida = (parametros.get("measure") or {}).get("name")
    agg = (medidas.get(medida) or {}).get("agg")
    propia = (parametros.get("metric_aggregation_params") or {}).get("agg")
    return "average" in (agg, propia)


def _entradas(metrica: dict) -> list[str]:
    """Las métricas de entrada de una ratio (numerador y denominador) o una derived."""
    parametros = metrica.get("type_params") or {}
    partes = [parametros.get("numerator"), parametros.get("denominator"),
              *(parametros.get("metrics") or [])]  # fmt: skip
    return [p["name"] for p in partes if isinstance(p, dict) and p.get("name")]


def _medias_de_entrada(nombre: str, metricas: dict[str, dict], medidas: dict[str, dict]) -> list:
    """Las métricas simples con media (agg: average) en las que se apoya una ratio o una derived,
    a cualquier profundidad."""
    vistas, pendientes, medias = set(), _entradas(metricas.get(nombre) or {}), []
    while pendientes:
        actual = pendientes.pop(0)
        if actual in vistas or actual not in metricas:
            continue
        vistas.add(actual)
        if _es_media(metricas[actual], medidas):
            medias.append(actual)
        pendientes += _entradas(metricas[actual])
    return medias


MEDIA = (
    "si la columna ya es un cociente por fila, la media de cocientes no es el cociente de las "
    "sumas: decláralo como `ratio`; si es una columna aditiva (un importe por fila), la media es "
    "correcta"
)


def comprobar_metricas(l4: Path, l7: L7, p: Parse) -> list[Veredicto]:
    hallazgos, avisos = [], []
    metricas = {m["name"]: m for m in p.semantica.get("metrics") or []}
    nodos = {n["name"]: n for n in p.manifest.get("metrics", {}).values()}
    medidas = _medidas(p.semantica)
    for m in l7.metricas:
        lugar = f"l7.yml, línea {m.linea}" if m.linea else "l7.yml"
        metrica = metricas.get(m.metrica)
        if metrica is None:
            hallazgos.append(
                _fallo(
                    "metricas",
                    f"{lugar}: la métrica «{m.metrica}» (KPI «{m.kpi}») no está en tu capa "
                    "semántica: decláralo en metrics de models/semantic/ del L4 (con ese name)",
                )
            )
            continue
        tipo = metrica.get("type")
        sitio = f"{m.metrica} ({donde(l4, nodos[m.metrica])})" if m.metrica in nodos else m.metrica
        # Una media (agg: average) no se juzga como error: sobre una columna aditiva es un
        # cociente de sumas; sobre una que ya es un cociente, no (cap. 10, ej. 2). El kit no sabe
        # cuál es: AVISO, en la métrica o en las de entrada de una ratio o una derived.
        if _es_media(metrica, medidas):
            avisos.append(
                _aviso(
                    "metricas",
                    f"{sitio}: el KPI «{m.kpi}» es la media (agg: average) de una columna: {MEDIA}",
                )
            )
        elif tipo in ("ratio", "derived"):
            avisos += [
                _aviso(
                    "metricas",
                    f"{sitio}: su métrica de entrada {entrada} es la media (agg: average) de una "
                    f"columna: {MEDIA}",
                )
                for entrada in _medias_de_entrada(m.metrica, metricas, medidas)
            ]
        if m.tipo == "ratio" and tipo not in ("ratio", "derived"):
            if not _es_media(metrica, medidas):
                hallazgos.append(
                    _fallo(
                        "metricas",
                        f"{sitio}: l7.yml dice tipo ratio y en tu capa semántica es {tipo}: un "
                        "KPI de cociente es type: ratio (numerador y denominador) o derived",
                    )
                )
        elif m.tipo != "ratio" and tipo != m.tipo:
            hallazgos.append(
                _fallo(
                    "metricas",
                    f"{sitio}: l7.yml dice tipo {m.tipo} y en tu capa semántica es {tipo}: que "
                    f"digan lo mismo ({lugar})",
                )
            )
    if not hallazgos:
        hallazgos.append(
            _ok("metricas", f"{len(l7.metricas)} métricas de l7.yml en tu capa semántica")
        )
    return hallazgos + avisos


# --- 5. MetricFlow (con base) --------------------------------------------------------------------


def entorno_mf(copia: Path) -> dict[str, str]:
    """El de mf: la copia como proyecto y como carpeta de perfiles, y la sesión de solo lectura."""
    return entorno_dbt({"DBT_PROFILES_DIR": os.fspath(copia), "PGOPTIONS": SOLO_LECTURA})


def mf(copia: Path, argumentos: list[str], timeout: int = 600):
    """mf (MetricFlow) por mf_sin_red.py, que no pregunta a PyPI, en la copia del proyecto."""
    orden = [sys.executable, os.fspath(KIT / "mf_sin_red.py"), *argumentos]
    return subprocess.run(
        orden, cwd=copia, env=entorno_mf(copia), capture_output=True, text=True, timeout=timeout
    )


def explicar_mf(texto: str) -> str:
    """Una línea con lo que importa de un error de MetricFlow (sin la traza de Python)."""
    lineas = [ANSI.sub("", x).strip() for x in texto.splitlines()]
    utiles = [
        x for x in lineas
        if x and not x.startswith(("Traceback", 'File "', "^", "~", "During handling", "The above"))
    ]  # fmt: skip
    errores = [x for x in utiles if re.search(r"error|exception|invalid|not found", x, re.I)]
    linea = (errores or utiles or ["MetricFlow ha fallado sin mensaje"])[0]
    return sin_secretos(linea[:400], secretos())


def comprobar_mf(copia: Path, l7: L7) -> list[Veredicto]:
    hallazgos = []
    for m in l7.metricas:
        r = mf(copia, ["query", "--metrics", m.metrica, "--group-by", "metric_time__month",
                       "--limit", "1"])  # fmt: skip
        if r.returncode != 0:
            hallazgos.append(
                _fallo(
                    "mf",
                    f"la métrica {m.metrica} no responde a mf query por meses: "
                    f"{explicar_mf(r.stderr + r.stdout)}",
                )
            )
    if not hallazgos:
        hallazgos.append(
            _ok("mf", f"{len(l7.metricas)} métricas responden a mf query por metric_time__month")
        )
    return hallazgos


def _rango(con, esquema: str, tabla: str, expresion: str) -> tuple:
    """(mínimo, máximo) de una fecha de una relación, como date, en la sesión de solo lectura."""
    from psycopg import sql

    consulta = sql.SQL("select min(({e}))::date, max(({e}))::date from {r}").format(
        e=sql.SQL(expresion), r=sql.Identifier(esquema, tabla)
    )
    return con.execute(consulta.as_string(None)).fetchone()


def comprobar_cobertura(con, p: Parse, l7: L7) -> list[Veredicto]:
    """Con la base: que la time spine cubre las fechas de cada hecho (su agg_time_dimension). Un
    AVISO por modelo semántico que tiene fechas fuera, con el lado; nunca las fechas."""
    nodo = _modulos_tiempo(p.manifest).get(l7.tiempo)
    if not nodo:
        return []
    columna = (nodo.get("time_spine") or {}).get("standard_granularity_column") or "date_day"
    try:
        desde, hasta = _rango(con, nodo["schema"], nodo.get("alias") or l7.tiempo, f'"{columna}"')
    except Exception as exc:  # sin construir, u otra cosa: no es el objeto de esta comprobación
        return [_aviso("tiempo", f"no pude medir el rango de {l7.tiempo}: {_primera(exc)[:200]}")]
    hallazgos = []
    for s in p.semantica.get("semantic_models") or []:
        rel = s.get("node_relation") or {}
        tiempo = (s.get("defaults") or {}).get("agg_time_dimension")
        dimension = next((d for d in s.get("dimensions") or [] if d.get("name") == tiempo), None)
        if not (rel.get("schema_name") and rel.get("alias") and dimension):
            continue
        expresion = dimension.get("expr") or f'"{dimension["name"]}"'
        try:
            minimo, maximo = _rango(con, rel["schema_name"], rel["alias"], expresion)
        except Exception:  # lo dice mf query, que consulta las mismas columnas
            continue
        lados = [que for que, fuera in (
            ("antes del comienzo", minimo is not None and desde is not None and minimo < desde),
            ("después del final", maximo is not None and hasta is not None and maximo > hasta),
        ) if fuera]  # fmt: skip
        if lados:
            hallazgos.append(
                _aviso(
                    "tiempo",
                    f"{s['name']} ({rel['schema_name']}.{rel['alias']}) tiene fechas "
                    f"{' y '.join(lados)} de tu time spine {l7.tiempo}: amplía su rango para que "
                    "cubra tus datos",
                )
            )
    return hallazgos


def consultar(l4: Path, metricas: str, por: str) -> int:
    """make consultar: las métricas por día, mes o año, en una sesión de solo lectura."""
    if por not in POR:
        raise Problema(f"POR es dia, mes o anio; dice «{por}»")
    if not metricas.strip():
        raise Problema("di qué métricas: make consultar METRICAS=una,otra POR=mes")
    with copia_del_proyecto(l4) as copia:
        p = parse(copia)
        if isinstance(p, str):
            raise Problema(f"tu proyecto del L4 no se lee (dbt parse): {p}")
        tiempo = f"metric_time__{POR[por]}"
        r = mf(copia, ["query", "--metrics", metricas.replace(" ", ""), "--group-by", tiempo,
                       "--order", tiempo])  # fmt: skip
        if r.returncode != 0:
            raise Problema(f"mf query ha fallado: {explicar_mf(r.stderr + r.stdout)}")
        print(sin_secretos(r.stdout.rstrip(), secretos()))
    return 0


# --- 6. Lakehouse (con base) --------------------------------------------------------------------


def relaciones_pg(con, esquemas: Iterable[str]) -> list[tuple[str, str]]:
    """Las tablas, vistas y vistas materializadas de los esquemas, en orden."""
    return [
        (e, t)
        for e, t in con.execute(
            "select n.nspname, c.relname from pg_class c join pg_namespace n "
            "on n.oid = c.relnamespace where n.nspname = any(%s) and c.relkind in ('r', 'v', 'm', "
            "'p') order by 1, 2",
            (sorted(esquemas),),
        ).fetchall()
    ]


# Tipos de PostgreSQL que el lakehouse guarda como texto (information_schema.columns.data_type).
COMO_TEXTO = ("jsonb", "json", "interval", "ARRAY")


def columnas_pg(con, esquema: str, tabla: str) -> list[tuple[str, str, int | None]]:
    """(columna, tipo, precisión numérica) de una relación, en su orden."""
    return con.execute(
        "select column_name, data_type, numeric_precision from information_schema.columns "
        "where table_schema = %s and table_name = %s order by ordinal_position",
        (esquema, tabla),
    ).fetchall()


def avisos_de_tipos(relacion: str, columnas: Iterable[tuple[str, str, int | None]]) -> list[str]:
    """Las columnas que el lakehouse no guarda con su tipo: las que salen como texto y los
    numeric sin precisión o con más de 38 dígitos, que DuckDB lee como DOUBLE."""
    avisos = []
    for columna, tipo, precision in columnas:
        if tipo in COMO_TEXTO:
            avisos.append(
                f"{relacion}.{columna} ({tipo}) sale como texto (col::text): DuckDB lo tendría "
                "con otro tipo"
            )
        elif tipo == "numeric" and (precision is None or precision > 38):
            # DuckDB lee como DOUBLE un numeric sin precisión o con más de 38 dígitos.
            forma = "numeric" if precision is None else f"numeric({precision})"
            avisos.append(
                f"{relacion}.{columna} ({forma}) sale como DOUBLE: puede perder precisión; "
                "declara numeric(p,s) en tu modelo, con p de 38 o menos"
            )
    return avisos


def recuento_pg(con, esquema: str, tabla: str) -> int:
    from psycopg import sql

    return con.execute(
        sql.SQL("select count(*) from {}").format(sql.Identifier(esquema, tabla))
    ).fetchone()[0]


def abrir_duckdb(ruta: Path = DUCKDB):
    """El lakehouse en solo lectura, sin descargar nada."""
    import duckdb

    return duckdb.connect(
        os.fspath(ruta),
        read_only=True,
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False},
    )


def consultas_de(l7: L7) -> list[Path]:
    return sorted(l7.consultas.glob("*.sql")) if l7.consultas.is_dir() else []


def comprobar_lakehouse(con, l7: L7) -> list[Veredicto]:
    import duckdb

    if not DUCKDB.is_file():
        return [_fallo("lakehouse", "no hay lakehouse/proyecto.duckdb: make lakehouse")]
    hallazgos = []
    esperadas = relaciones_pg(con, l7.esquemas)
    if not esperadas:
        donde_ = l7.linea("lakehouse", "esquemas")
        return [
            _fallo("lakehouse", f"{donde_}: los esquemas {_lista(l7.esquemas)} no tienen tablas")
        ]
    try:
        with abrir_duckdb() as dk:
            tablas = {
                (e, t)
                for e, t in dk.execute(
                    "select table_schema, table_name from information_schema.tables "
                    "where table_catalog = current_database()"
                ).fetchall()
            }
            for e, t in esperadas:
                if (e, t) not in tablas:
                    hallazgos.append(
                        _fallo("lakehouse", f"{e}.{t} no está en el lakehouse: make lakehouse")
                    )
                    continue
                tipos = avisos_de_tipos(f"{e}.{t}", columnas_pg(con, e, t))
                hallazgos += [_aviso("lakehouse", a) for a in tipos]
                en_pg = recuento_pg(con, e, t)
                en_dk = dk.execute(f'select count(*) from "{e}"."{t}"').fetchone()[0]
                if en_pg != en_dk:
                    hallazgos.append(
                        _fallo(
                            "lakehouse",
                            f"{e}.{t}: {en_pg} filas en PostgreSQL y {en_dk} en el lakehouse: "
                            "make lakehouse otra vez",
                        )
                    )
            for e, t in sorted(tablas - set(esperadas)):
                hallazgos.append(
                    _fallo(
                        "lakehouse",
                        f"{e}.{t} está en el lakehouse y no en los esquemas de "
                        f"l7.yml: make lakehouse otra vez",
                    )  # fmt: skip
                )
    except duckdb.Error as exc:
        return [_fallo("lakehouse", f"no se puede leer lakehouse/proyecto.duckdb: {_primera(exc)}")]
    if not any(h.nivel == "FALLO" for h in hallazgos):
        hallazgos.append(
            _ok(
                "lakehouse",
                f"{len(esperadas)} relaciones de {_lista(l7.esquemas)}, con los "
                "mismos recuentos que en PostgreSQL",
            )  # fmt: skip
        )
    consultas = consultas_de(l7)
    if len(consultas) < 2:
        hallazgos.append(
            _fallo(
                "consultas",
                f"{len(consultas)} consultas en {l7.consultas.name}/: hacen falta al menos dos "
                "(plantillas/consultas/plantilla_consulta.sql)",
            )
        )
    from comparar_motores import comparar_todas

    hallazgos += comparar_todas(con, consultas)
    return hallazgos


# --- 7. Data Vault ------------------------------------------------------------------------------


def clase(nombre: str) -> str:
    return next((c for p, c in PREFIJOS.items() if nombre.startswith(p)), "auxiliar")


def modelos_vault(manifest: dict) -> dict[str, dict]:
    return {
        n: d
        for n, d in _modelos_por_nombre(manifest).items()
        if str(d.get("original_file_path") or "").startswith("models/vault/")
    }


def _padres(nodo: dict) -> list[str]:
    return list(nodo.get("depends_on", {}).get("nodes") or [])


def stg_de(manifest: dict, nombre: str, vault: dict[str, dict]) -> dict[str, dict]:
    """Los modelos de fuera de models/vault/ que lee el modelo, directamente o a través de un
    auxiliar de models/vault/."""
    modelos = _modelos_por_nombre(manifest)
    vistos, pendientes, encontrados = set(), [nombre], {}
    while pendientes:
        actual = pendientes.pop()
        if actual in vistos:
            continue
        vistos.add(actual)
        for uid in _padres(vault[actual]):
            padre = uid.rsplit(".", 1)[-1]
            if not uid.startswith("model."):
                continue
            if padre in vault:
                pendientes.append(padre)
            elif padre in modelos:
                encontrados[padre] = modelos[padre]
    return encontrados


def _menciona(texto: str, columna: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(columna)}(?![\w])", texto or "") is not None


def _pruebas(manifest: dict) -> list[dict]:
    return [n for n in manifest.get("nodes", {}).values() if n["resource_type"] == "test"]


BLOQUE_PLANTILLA = re.compile(r"^\s*-\s*name:\s*['\"]?(plantilla_\w+)")


def bloques_plantilla(l4: Path) -> list[Veredicto]:
    """Los bloques de un YAML de models/vault/ que conservan el nombre de la plantilla
    (plantilla_hub…): dbt no los une a ningún modelo y sus pruebas no se ejecutan."""
    hallazgos = []
    carpeta = l4 / "models" / "vault"
    for ruta in sorted(carpeta.rglob("*.y*ml")) if carpeta.is_dir() else []:
        rel = ruta.relative_to(l4).as_posix()
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if m := BLOQUE_PLANTILLA.match(linea):
                hallazgos.append(
                    _fallo(
                        "vault",
                        f"{rel}, línea {numero}: el bloque «{m[1]}» conserva el nombre de la "
                        "plantilla: renómbralo con el de tu modelo o bórralo si no lo usas",
                    )
                )
    return hallazgos


def comprobar_vault(l4: Path, manifest: dict, l7: L7 | None) -> list[Veredicto]:
    vault = modelos_vault(manifest)
    clasificados = {n: d for n, d in vault.items() if clase(n) != "auxiliar"}
    sin_completar = {n: d for n, d in vault.items() if con_hueco(d.get("raw_code") or "")}
    hallazgos = [
        _fallo("vault", f"{linea_hueco(l4, d['original_file_path'])}: sin completar "
                        "(cambia cada COMPLETA y quita hueco(…))")
        for _, d in sorted(sin_completar.items())
    ]  # fmt: skip
    hallazgos += bloques_plantilla(l4)
    if not clasificados:
        return [
            *hallazgos,
            _fallo(
                "vault",
                "ningún modelo hub_, lnk_ ni sat_ en models/vault/ del L4: copia las plantillas "
                "de plantillas/models/vault/ con esos prefijos y complétalas",
            ),
            *_cuadre(l4, manifest, vault),
        ]
    for falta, que in (("hub", "hub_"), ("satelite", "sat_")):
        if not any(clase(n) == falta for n in clasificados):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"ningún {'hub' if falta == 'hub' else 'satélite'} ({que}…) en models/vault/: "
                    f"hace falta al menos uno (plantillas/models/vault/plantilla_"
                    f"{'hub' if falta == 'hub' else 'satelite'}.sql)",
                )
            )
    columnas = l7.columnas_carga() if l7 else CARGA_AUTO
    for nombre, nodo in sorted(vault.items()):
        rel = nodo.get("original_file_path") or nombre
        # Sin comentarios: la cabecera de una plantilla nombra source(), _loaded_at…
        codigo = sin_comentarios(nodo.get("raw_code") or "")
        if nombre in sin_completar:
            continue
        lee_source = "source(" in codigo
        if lee_source or any(u.startswith("source.") for u in _padres(nodo)):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{linea_codigo(l4, rel, r'source\(')}: lee raw con source(): el vault lee "
                    "staging, con ref('stg_…')",
                )
            )
        if nombre not in clasificados:
            continue  # un auxiliar: solo se le pide que compile y no lea raw
        config = nodo.get("config") or {}
        if (config.get("materialized"), config.get("incremental_strategy")) != (
            "incremental", "append"
        ):  # fmt: skip
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{linea_codigo(l4, rel, r'config\(')}: {nombre} es "
                    f"{config.get('materialized')}"
                    f"{', ' + str(config.get('incremental_strategy')) if config.get('incremental_strategy') else ''}"  # noqa: E501
                    ": un modelo de Data Vault es de solo inserción: config(materialized="
                    "'incremental', incremental_strategy='append')",
                )
            )
        if not any(m in sin_comentarios(codigo) for m in MACROS_CLAVE):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{rel}: sus claves hk_… no usan la macro del kit: clave_hash([…]) (o "
                    "satelite_kit en un satélite), de macros/vault_kit.sql",
                )
            )
        externos = stg_de(manifest, nombre, vault)
        otros = sorted(n for n in externos if not n.startswith("stg_"))
        if otros:
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{rel}: lee {_lista(otros)}: el vault lee staging (ref('stg_…')), no marts "
                    "ni otras capas",
                )
            )
        elif not externos and not lee_source:
            hallazgos.append(
                _fallo("vault", f"{rel}: no lee ningún modelo de staging (ref('stg_…'))")
            )  # noqa: E501
        usadas = [c for c in columnas if _menciona(codigo, c)]
        if not usadas:
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{rel}: sin columna de carga: su fecha_carga sale de la columna de staging "
                    f"que dice vault.columna_carga de l7.yml ({' o '.join(columnas)})",
                )
            )
            continue
        for stg, d in sorted(externos.items()):
            if not stg.startswith("stg_"):
                continue
            conocidas = set(d.get("columns") or {})
            if not any(c in conocidas or _menciona(d.get("raw_code") or "", c) for c in usadas):
                rel_stg = d.get("original_file_path") or stg
                hallazgos.append(
                    _fallo(
                        "vault",
                        f"{stg} ({rel_stg}): no tiene la columna de carga {' ni '.join(usadas)} "
                        f"que usa {nombre}: llévala a staging (añádela al select de {rel_stg}: "
                        "en raw está _loaded_at si cargaste con dlt, o _airbyte_extracted_at con "
                        "Airbyte; si su select es «select *», o declárala en columns de su "
                        "YAML) o declara en vault.columna_carga de l7.yml una que tenga",
                    )
                )
    hallazgos += _pruebas_de_clave(manifest, clasificados)
    hallazgos += _cuadre(l4, manifest, vault)
    if not hallazgos:
        cuentas = {c: sum(clase(n) == c for n in clasificados) for c in ("hub", "link", "satelite")}
        hallazgos.append(
            _ok(
                "vault",
                f"{cuentas['hub']} hubs, {cuentas['link']} links y {cuentas['satelite']} "
                "satélites, incrementales de solo inserción, con clave_hash(), sobre staging y "
                "con las pruebas de sus claves y la de cuadre",
            )
        )
    if kit_l6() is None:
        hallazgos.append(
            _aviso(
                "vault",
                "no encuentro el kit del L6 (L6_KIT): make vault construye en su destino dev; "
                "si ya lo tienes en otra carpeta, L6_KIT=$HOME/ruta/al/l06-kit",
            )
        )
    return hallazgos


def _pruebas_de_clave(manifest: dict, clasificados: dict[str, dict]) -> list[Veredicto]:
    hallazgos = []
    por_modelo: dict[str, list[tuple[str, str]]] = {}
    for p in _pruebas(manifest):
        meta = p.get("test_metadata") or {}
        if not meta:
            continue
        modelo = (p.get("attached_node") or "").rsplit(".", 1)[-1]
        argumentos = meta.get("kwargs") or {}
        columna = p.get("column_name") or argumentos.get("column_name") or ""
        if meta.get("name") == "unique_combination_of_columns":  # dbt_utils: una lista
            columna = " || ".join(str(c) for c in argumentos.get("combination_of_columns") or [])
            por_modelo.setdefault(modelo, []).append(("unique", columna))
            continue
        por_modelo.setdefault(modelo, []).append((meta.get("name"), str(columna)))
    for nombre in sorted(clasificados):
        suyas = por_modelo.get(nombre, [])
        tipo = clase(nombre)
        if tipo in ("hub", "link"):
            propia = "hk_lnk_" if tipo == "link" else "hk_"
            unicas = {c for t, c in suyas if t == "unique" and c.startswith(propia)}
            no_nulas = {c for t, c in suyas if t == "not_null" and c.startswith(propia)}
            if not unicas & no_nulas:
                hallazgos.append(
                    _fallo(
                        "vault",
                        f"{nombre}: sin unique y not_null en su clave hash ({propia}…): "
                        "decláralas en tu YAML de models/vault/ "
                        "(plantillas/models/vault/_vault.yml)",
                    )
                )
        elif not any(
            t == "unique" and re.search(r"\bhk_\w+", c) and re.search(r"\bfecha_carga\b", c)
            for t, c in suyas
        ):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{nombre}: sin unique de su clave hash junto con fecha_carga (una versión "
                    "por instante): mira el de plantillas/models/vault/_vault.yml",
                )
            )
    return hallazgos


def _cuadre(l4: Path, manifest: dict, vault: dict[str, dict]) -> list[Veredicto]:
    singulares = [
        p for p in _pruebas(manifest)
        if not p.get("test_metadata") and "/vault/" in "/" + str(p.get("original_file_path"))
        and not str(p.get("original_file_path")).startswith("models/")
    ]  # fmt: skip
    if not singulares:
        return [
            _fallo(
                "vault",
                "sin prueba de cuadre con staging en tests/vault/ del L4: copia "
                "plantillas/pruebas/vault/plantilla_cuadre.sql y complétala",
            )
        ]
    hallazgos = []
    for p in singulares:
        rel = p.get("original_file_path")
        if con_hueco(p.get("raw_code") or ""):
            hallazgos.append(_fallo("vault", f"{rel}: sin completar (quita hueco(…) al hacerlo)"))
        elif not any(u.rsplit(".", 1)[-1] in vault for u in _padres(p)):
            hallazgos.append(
                _fallo("vault", f"{rel}: la prueba de cuadre no lee ningún modelo de tu vault")
            )
        elif not any(u.rsplit(".", 1)[-1].startswith("stg_") for u in _padres(p)):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{rel}: la prueba de cuadre no lee staging (ref('stg_…')): compara tu vault "
                    "con staging",
                )
            )
        elif re.search(r"\bwhere\s+false\s*;?\s*$", sin_comentarios(p.get("raw_code") or ""), re.I):
            hallazgos.append(
                _fallo(
                    "vault",
                    f"{rel}: la prueba de cuadre termina en «where false»: nunca devuelve filas, "
                    "así que no comprueba nada",
                )
            )
    return hallazgos


# --- 8. Secretos --------------------------------------------------------------------------------


def ficheros(raiz: Path) -> list[Path]:
    encontrados = []
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        subcarpetas[:] = [d for d in subcarpetas if d not in NO_REVISAR]
        for nombre in nombres:
            ruta = Path(carpeta) / nombre
            if nombre != ".env" and ruta.is_file() and ruta.stat().st_size <= 2_000_000:
                encontrados.append(ruta)
    return sorted(encontrados)


# Una clave de YAML que nombra un secreto (password, contraseña, token, clave, secret, api_key…),
# sola, al final de un nombre (PROYECTO_CLAVE) o con _key/_value detrás (secret_key), con su valor
# en la misma línea. secret_name o clave_hash no son secretos.
CLAVE_SECRETA_YAML = re.compile(
    r"^\s*(?:-\s*)?[\"']?(?P<clave>(?:[\w-]*[_-])?(?:password|passwd|contraseña|contrasena|token"
    r"|clave|secret|secreto|api[_-]?key)(?:[_-](?:key|value|valor))?)[\"']?\s*:\s*(?P<valor>.*)$",
    re.I,
)
SIN_VALOR = ("", "~", "null", '""', "''")


def valor_escrito(valor: str) -> bool:
    """Si el valor de una clave de YAML es un literal (no vacío, no nulo, no un mapa ni una lista
    en línea y no una variable de entorno: env_var(…) de dbt o ${…}). Un bloque («|», «>») es un
    valor escrito en las líneas siguientes."""
    valor = re.sub(r"\s+#.*$", "", valor).strip()
    if valor.startswith(("|", ">")):
        return True
    if valor.lower() in SIN_VALOR or valor.startswith(("&", "*", "{", "[")):
        return False
    return "env_var(" not in valor and not re.fullmatch(r"[\"']?\$\{\w+\}[\"']?", valor)


def comprobar_secretos(raices: dict[str, Path]) -> list[Veredicto]:
    """Los ficheros de las raíces (prefijo → carpeta): los valores secretos de los .env, una
    contraseña escrita en profiles.yml, una URL con credenciales y, en los YAML del kit (el
    prefijo de este kit), una clave secreta con un valor escrito. Dice el fichero y la línea,
    nunca el valor."""
    valores = secretos()
    hallazgos = []
    revisados = 0
    for prefijo, raiz in raices.items():
        del_kit = raiz.resolve() == KIT
        for ruta in ficheros(raiz):
            try:
                texto = ruta.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            revisados += 1
            nombre = prefijo + ruta.relative_to(raiz).as_posix()
            for n, linea in enumerate(texto.splitlines(), 1):
                for valor, origen in valores.items():
                    if valor in linea:
                        hallazgos.append(
                            _fallo(
                                "secretos",
                                f"{nombre}, línea {n}: el valor de {origen}: léelo del "
                                "entorno (env_var en dbt), nunca en un fichero",
                            )
                        )
                m = re.match(r"\s*(password|pass)\s*:\s*(.*)$", linea)
                if ruta.name == "profiles.yml" and m and m.group(2).strip() and (
                    "env_var(" not in m.group(2)
                ):  # fmt: skip
                    hallazgos.append(
                        _fallo(
                            "secretos",
                            f"{nombre}, línea {n}: una contraseña escrita en el fichero: "
                            "password: \"{{ env_var('PROYECTO_CLAVE') }}\"",
                        )
                    )
                s = CLAVE_SECRETA_YAML.match(linea)
                if (del_kit and ruta.suffix in (".yml", ".yaml") and s
                        and valor_escrito(s["valor"])
                        and not any(v in linea for v in valores)):  # fmt: skip
                    hallazgos.append(
                        _fallo(
                            "secretos",
                            f"{nombre}, línea {n}: «{s['clave']}» tiene un valor escrito en el "
                            "fichero: léelo del entorno (env_var en dbt), nunca en un fichero",
                        )
                    )
                if URL_CON_CREDENCIALES.search(linea):
                    hallazgos.append(
                        _fallo("secretos", f"{nombre}, línea {n}: una URL con usuario y contraseña")
                    )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "secretos",
                f"ninguno en {revisados} ficheros del L4 y de este kit ({len(valores)} valores "
                "secretos de los .env buscados)",
            )
        )
    return hallazgos


# --- Orden --------------------------------------------------------------------------------------


def comprobar(ruta_l7: Path, con_base: bool) -> list[Veredicto]:
    hallazgos: list[Veredicto] = []
    l4 = kit_l4()
    l7, problemas = leer_l7(ruta_l7)
    if l7 is not None:
        hallazgos.append(
            _ok(
                ruta_l7.name,
                f"{len(l7.metricas)} métricas, {len(l7.esquemas)} esquemas del lakehouse y el "
                f"proceso del vault (columna de carga: {l7.columna_carga})",
            )
        )
    hallazgos += problemas
    hallazgos += comprobar_secretos({f"{l4.name}/": l4, f"{KIT.name}/": KIT})
    with copia_del_proyecto(l4) as copia:
        p = parse(copia)
        if isinstance(p, str):
            explicados = explicar_parse_semantico(l4, p)
            # Si el kit ya explica la causa, el error de dbt (en inglés, con su URL) sobra.
            hallazgos += explicados or [
                _fallo("dbt", f"tu proyecto del L4 no se lee (dbt parse): {p}")
            ]
            return hallazgos
        semanticos = len(p.manifest.get("semantic_models", {}))
        hallazgos.append(
            _ok(
                "dbt",
                f"tu proyecto del L4 se lee (dbt parse): {semanticos} modelos semánticos, "
                f"{len(p.manifest.get('metrics', {}))} métricas y "
                f"{len(modelos_vault(p.manifest))} modelos en models/vault/",
            )
        )
        hallazgos += comprobar_tiempo(l4, p.manifest, l7)
        try:
            hallazgos += comprobar_semantica(l4, p.manifest, leer_modelo_l4(l4))
        except Problema as exc:
            hallazgos.append(_fallo("semantica", str(exc)))
        if l7 is not None:
            hallazgos += comprobar_metricas(l4, l7, p)
        hallazgos += comprobar_vault(l4, p.manifest, l7)
        if not con_base:
            hallazgos.append(
                _aviso("base", "sin comprobar mf, lakehouse ni consultas (--sin-base)")
            )
            return hallazgos
        if l7 is None:
            hallazgos.append(_aviso("base", "sin comprobar con la base: completa antes l7.yml"))
            return hallazgos
        hallazgos += comprobar_mf(copia, l7)
    import psycopg

    try:
        with conectar() as con:
            hallazgos += comprobar_cobertura(con, p, l7)
            hallazgos += comprobar_lakehouse(con, l7)
    except (Problema, psycopg.Error) as exc:
        hallazgos.append(_fallo("lakehouse", f"no se pudo comprobar: {error_de_base(exc)}"))
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l7", type=Path, default=KIT / "l7.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta (sin mf ni lakehouse)")
    ap.add_argument("--consultar", metavar="METRICAS", help="consulta métricas (make consultar)")
    ap.add_argument("--por", default="mes", help="dia, mes o anio (con --consultar)")
    args = ap.parse_args(argv)
    if args.consultar is not None:
        try:
            return consultar(kit_l4(), args.consultar, args.por)
        except Problema as exc:
            print(f"FALLO consultar: {exc}")
            return 1
    try:
        hallazgos = comprobar(args.l7, not args.sin_base)
    except Problema as exc:
        hallazgos = [_fallo("kits", str(exc))]
    for h in hallazgos:
        print(h)
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO l7: {fallos} comprobaciones fallan")
        return 1
    if args.sin_base:
        print(
            "OK l7: nada falla en lo que se comprueba sin la base (mf, lakehouse y consultas, "
            "sin comprobar)"
        )
        return 0
    print("OK l7: tu proyecto tiene su capa semántica, su lakehouse y su Data Vault")
    return 0


if __name__ == "__main__":
    sys.exit(main())
