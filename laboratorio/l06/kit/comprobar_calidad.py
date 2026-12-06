"""Comprobador de la calidad y el gobierno de tu proyecto (make comprobar). Lee lo que declaras en
calidad.yml y tu proyecto dbt del kit del L4 (con dbt parse, que no conecta a la base), y mira,
con una línea por comprobación (OK, AVISO o FALLO), con el modelo, el fichero y la línea:

1. que calidad.yml es válido: reglas (con su dimensión, su prueba, su severidad y su motivo),
   plazos de frescura por tabla de raw y propietario y custodio por capa;
2. que la clave de cada dimensión y de cada hecho de modelo.yml del L4 tiene unique y not_null, y
   cada clave ajena, relationships hacia su dimensión;
3. que al menos dos reglas de negocio tienen su prueba singular (en tests/ del L4), citada en
   calidad.yml y con la severidad de la regla;
4. que cada tabla de la fuente raw tiene frescura (loaded_at_field: _loaded_at, warn_after y
   error_after), con los plazos de calidad.yml; si está el kit del L5 (L5_KIT), avisa cuando el
   periodo de tu cron más lo que tarda la carga pasa de error_after;
5. que cada mart tiene contrato forzado y data_type en cada columna;
6. el gobierno: meta.propietario en cada mart (y en la semilla propietarios), la semilla y el
   modelo meta_diccionario en el esquema meta, y persist_docs en los marts;
7. con base: que ningún dato personal del contrato del L3 está en claro fuera de raw (dice el
   esquema, la tabla, la columna y cuántos valores, nunca cuáles) y que meta_diccionario cubre
   los marts;
8. los destinos: prod (el de siempre, por omisión) y dev, y que en dev cada modelo va a un esquema
   dev_… distinto de los de prod (generate_schema_name);
9. que no hay secretos en los ficheros: dice el fichero y la línea, nunca el valor.

Solo lee: cada conexión a la base es de solo lectura, y dbt parse escribe en target/ y logs/ de
este kit, nunca en el del L4. make dev-prod (dev_prod.py) usa lo que da este módulo."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
L4_POR_OMISION = "../l04-kit"
L5_POR_OMISION = "../l05-kit"
# Toda conexión del kit es de solo lectura: el kit nunca escribe en una base.
SOLO_LECTURA = "-c default_transaction_read_only=on"
DIMENSIONES = ("exactitud", "completitud", "consistencia", "actualidad", "unicidad", "validez")
SEVERIDADES = ("error", "warn")
UNIDADES = {
    "minuto": 60, "minutos": 60, "hora": 3600, "horas": 3600, "día": 86400, "días": 86400,
}  # fmt: skip
PERIODOS_DBT = {"minute": 60, "hour": 3600, "day": 86400}
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
NO_REVISAR = {".venv", "target", "logs", "__pycache__", ".git", "dbt_packages", ".dagster"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
HUELLA = "huella_del_l4.txt"  # en target/<destino>/: la del proyecto del último parse bueno
# Un dato personal «identificativo» (es_identificativo: muchos valores distintos, largos y poco
# repetidos en raw) se busca también por sus valores en columnas con otro nombre: al menos
# MIN_COINCIDENCIAS valores distintos, y la mitad, en raw.
MIN_DISTINTOS = 20
MIN_LARGO = 6  # caracteres de media
MIN_PROPORCION = 0.25  # distintos por fila: hasta unas cuatro filas por persona
# Los esquemas de la carga del L3: raw, el que usa dlt para la disposición merge (raw_staging) y
# los de Airbyte (raw_airbyte, de la parte opcional, y airbyte_internal, el suyo de trabajo).
DE_LA_CARGA = {"raw", "raw_staging", "raw_airbyte", "airbyte_internal"}
MIN_COINCIDENCIAS = 10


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
    """El kit del L3 (L3_KIT; por omisión, ../l03-kit, junto a este)."""
    return _kit("L3_KIT", L3_POR_OMISION)


def kit_l4() -> Path:
    """El kit del L4 (L4_KIT; por omisión, ../l04-kit, junto a este)."""
    return _kit("L4_KIT", L4_POR_OMISION)


def kit_l5() -> Path | None:
    """El kit del L5 (L5_KIT; por omisión, ../l05-kit), si está: es opcional."""
    ruta = _kit("L5_KIT", L5_POR_OMISION)
    return ruta if (ruta / "orquestacion.yml").is_file() else None


def _leer_yaml(ruta: Path, que: str):
    if not ruta.is_file():
        raise Problema(f"no encuentro {ruta}, {que}")
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        return yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise Problema(f"{ruta.name}: no es YAML válido ({_primera(exc)})") from None


def contrato_l3(l3: Path | None = None) -> dict:
    """Las tablas del contrato del L3: nombre → definición (columnas, clave, personales…)."""
    datos = _leer_yaml((l3 or kit_l3()) / "contrato.yml", "el contrato del kit del L3 (L3_KIT)")
    tablas = datos.get("tablas") if isinstance(datos, dict) else None
    if not isinstance(tablas, dict) or not tablas:
        raise Problema("contrato.yml del L3 no tiene «tablas»: make contrato en el kit del L3")
    return {str(t): (d if isinstance(d, dict) else {}) for t, d in tablas.items()}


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


def conninfo() -> str:
    """La base «proyecto» del kit del L3 (las variables PROYECTO_* de su .env, que make lee)."""
    import psycopg

    if not os.environ.get("PROYECTO_CLAVE"):
        raise Problema(
            "falta la variable PROYECTO_CLAVE: está en el .env del kit del L3; ejecuta make "
            "comprobar, que lo lee de L3_KIT (por omisión, ../l03-kit)"
        )
    return psycopg.conninfo.make_conninfo(
        host=os.environ.get("PROYECTO_HOST", "127.0.0.1"),
        port=os.environ.get("PROYECTO_PUERTO", "5440"),
        user=os.environ.get("PROYECTO_USUARIO", "proyecto"),
        password=os.environ["PROYECTO_CLAVE"],
        dbname=os.environ.get("PROYECTO_BASE", "proyecto"),
        connect_timeout=10,
    )


def conectar():
    """Una conexión de solo lectura a tu base: cualquier escritura falla. Lleva una sal al azar
    (no la tuya, que el kit no lee) para que las vistas de staging, que la piden, se puedan leer:
    sus seudónimos no son los reales, y no hace falta, porque solo se buscan valores en claro."""
    import secrets as azar

    import psycopg

    con = psycopg.connect(conninfo(), options=SOLO_LECTURA, autocommit=True)
    con.execute("select set_config('proyecto.sal', %s, false)", (azar.token_hex(32),))
    return con


def segundos(donde: str, valor) -> int:
    """«12 horas», «1 día», «30 minutos» → segundos (Problema si no lo es)."""
    m = re.fullmatch(r"\s*(\d+)\s+(\w+)\s*", str(valor or ""))
    if not m or m.group(2) not in UNIDADES or int(m.group(1)) <= 0:
        raise Problema(
            f"{donde} es un número y una unidad (minutos, horas o días), como «12 horas» o "
            f"«1 día»; dice «{valor}»"
        )
    return int(m.group(1)) * UNIDADES[m.group(2)]


def texto_de_segundos(s: int) -> str:
    for unidad, singular, plural in ((86400, "día", "días"), (3600, "hora", "horas")):
        if s % unidad == 0:
            n = s // unidad
            return f"{n} {singular if n == 1 else plural}"
    n = round(s / 60)
    return f"{n} {'minuto' if n == 1 else 'minutos'}"


def _lista(nombres: Iterable[str], maximo: int = 5) -> str:
    nombres = sorted(nombres)
    texto = ", ".join(nombres[:maximo])
    return texto + (f" (y {len(nombres) - maximo} más)" if len(nombres) > maximo else "")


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


# --- 1. calidad.yml -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Regla:
    id: str
    dimension: str
    prueba: str
    severidad: str
    linea: int  # la de «prueba»


@dataclass(frozen=True)
class Plazos:
    tabla: str
    warn_after: int  # segundos
    error_after: int
    latencia: int


@dataclass(frozen=True)
class Calidad:
    reglas: tuple[Regla, ...]
    fuentes: dict[str, Plazos]
    capas: dict[str, dict]


def lineas_yaml(texto: str) -> dict[tuple, int]:
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("reglas", 0, "id")."""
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


def leer_calidad(ruta: Path, tablas: Iterable[str]) -> tuple[Calidad | None, list[Veredicto]]:
    """calidad.yml validado: lo declarado, o los problemas, cada uno con su línea."""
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
        return None, [_fallo(nombre, "debe ser un mapa (version, reglas, fuentes y capas)")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def problema(ruta_yaml: tuple, mensaje: str):
        n = lineas.get(ruta_yaml) or lineas.get(ruta_yaml[:-1]) or lineas.get(ruta_yaml[:1])
        problemas.append(_fallo(f"{nombre}, línea {n}" if n else nombre, mensaje))

    reglas = []
    lista = datos.get("reglas")
    if not isinstance(lista, list) or not lista:
        problema(("reglas",), "falta «reglas»: una por regla, con su prueba de dbt")
        lista = []
    vistos = set()
    for i, r in enumerate(lista):
        if not isinstance(r, dict):
            problema(("reglas", i), "cada regla es un mapa (id, descripcion, dimension…)")
            continue
        rid = str(r.get("id") or f"n.º {i + 1}")
        if rid in vistos:
            problema(("reglas", i, "id"), f"el id «{rid}» se repite")
        vistos.add(rid)
        for campo in ("id", "descripcion", "dimension", "prueba", "severidad", "motivo"):
            if not str(r.get(campo) or "").strip():
                problema(("reglas", i, campo), f"regla {rid}: falta «{campo}»")
        dimension = str(r.get("dimension") or "").strip().lower()
        if dimension and dimension not in DIMENSIONES:
            problema(
                ("reglas", i, "dimension"),
                f"regla {rid}: «dimension» es una de exactitud, completitud, consistencia, "
                f"actualidad, unicidad o validez; dice «{r.get('dimension')}»",
            )
        severidad = str(r.get("severidad") or "").strip().lower()
        if severidad and severidad not in SEVERIDADES:
            problema(
                ("reglas", i, "severidad"),
                f"regla {rid}: «severidad» es error o warn (la de dbt); dice "
                f"«{r.get('severidad')}»",
            )
        linea = lineas.get(("reglas", i, "prueba")) or lineas.get(("reglas", i)) or 0
        reglas.append(Regla(rid, dimension, str(r.get("prueba") or "").strip(), severidad, linea))
    fuentes: dict[str, Plazos] = {}
    declaradas = datos.get("fuentes")
    if not isinstance(declaradas, dict) or not declaradas:
        problema(("fuentes",), "falta «fuentes»: los plazos de frescura de cada tabla de raw")
        declaradas = {}
    for tabla, d in declaradas.items():
        if not isinstance(d, dict):
            problema(("fuentes", tabla), f"fuente {tabla}: warn_after, error_after y latencia")
            continue
        try:
            valores = {
                c: segundos(f"fuente {tabla}: «{c}»", d.get(c))
                for c in ("warn_after", "error_after", "latencia")
            }
        except Problema as exc:
            campo = re.search(r"«(\w+)»", str(exc)).group(1)
            problema(("fuentes", tabla, campo), str(exc))
            continue
        if valores["warn_after"] > valores["error_after"]:
            problema(
                ("fuentes", tabla, "warn_after"),
                f"fuente {tabla}: «warn_after» pasa de «error_after»: primero se avisa",
            )
        fuentes[str(tabla)] = Plazos(str(tabla), **valores)
    tablas = list(tablas)
    for t in tablas:
        if t not in declaradas:
            problema(("fuentes",), f"la tabla «{t}» del contrato del L3 no tiene plazos")
    for t in declaradas:
        if t not in tablas:
            problema(("fuentes", t), f"«{t}» no es una tabla del contrato del L3: usa sus nombres")
    capas = datos.get("capas")
    if not isinstance(capas, dict) or "marts" not in capas:
        problema(("capas",), "falta «capas», con propietario y custodio de cada una (y marts)")
        capas = {}
    for capa, d in capas.items():
        for campo in ("propietario", "custodio"):
            if not isinstance(d, dict) or not str(d.get(campo) or "").strip():
                problema(("capas", capa), f"capa {capa}: falta «{campo}»")
    if problemas:
        return None, problemas
    return Calidad(tuple(reglas), fuentes, capas), []


# --- El proyecto dbt del L4 ---------------------------------------------------------------------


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
    entorno = {k: v for k, v in os.environ.items() if k not in {"PGOPTIONS", "DBT_PROFILES_DIR"}}
    entorno.update(DO_NOT_TRACK="1", DBT_SEND_ANONYMOUS_USAGE_STATS="False")
    return {**entorno, **(extra or {})}


@dataclass(frozen=True)
class Perfil:
    nombre: str
    por_omision: str | None
    destinos: dict[str, dict]
    lineas: dict[tuple, int]


def leer_perfil(l4: Path) -> Perfil:
    """El perfil de profiles.yml del L4 que usa su dbt_project.yml."""
    proyecto = _leer_yaml(l4 / "dbt_project.yml", "el del kit del L4 (L4_KIT)")
    nombre = str((proyecto or {}).get("profile") or "")
    ruta = l4 / "profiles.yml"
    perfiles = _leer_yaml(ruta, "el profiles.yml del kit del L4")
    perfil = (perfiles or {}).get(nombre) if isinstance(perfiles, dict) else None
    if not isinstance(perfil, dict):
        raise Problema(f"profiles.yml del L4 no tiene el perfil «{nombre}» de dbt_project.yml")
    destinos = perfil.get("outputs") if isinstance(perfil.get("outputs"), dict) else {}
    lineas = lineas_yaml(ruta.read_text(encoding="utf-8"))
    return Perfil(nombre, perfil.get("target"), destinos, lineas)


def destino_prod(perfil: Perfil) -> str | None:
    return "prod" if "prod" in perfil.destinos else perfil.por_omision


def parse(l4: Path, destinos: Iterable[str | None]) -> dict[str | None, dict | str]:
    """dbt parse del proyecto del L4 con cada destino, a la vez: su manifest (dict) o el error
    (str, en una línea y sin secretos). Escribe en target/ y logs/ de este kit, nunca en el L4.
    Si el proyecto no ha cambiado desde el último parse bueno (misma huella), reutiliza su
    manifest: cambiar solo calidad.yml no vuelve a lanzar dbt. Si ha cambiado, el análisis es
    completo (--no-partial-parse): el parcial de dbt se fía de la fecha de cada fichero, y un
    fichero restaurado con su fecha de antes (cp -a) dejaría el manifest del caso roto."""
    procesos, huellas = {}, {}
    resultado: dict[str | None, dict | str] = {}
    for destino in dict.fromkeys(destinos):
        carpeta = destino or "omision"
        huellas[destino] = huella_del_proyecto(l4, destino)
        guardada = KIT / "target" / carpeta / HUELLA
        manifest = KIT / "target" / carpeta / "manifest.json"
        if guardada.is_file() and manifest.is_file():
            if guardada.read_text(encoding="utf-8") == huellas[destino]:
                resultado[destino] = json.loads(manifest.read_text(encoding="utf-8"))
                continue
        orden = [
            dbt_ejecutable(), "parse", "--project-dir", os.fspath(l4), "--profiles-dir",
            os.fspath(l4), "--target-path", os.fspath(KIT / "target" / carpeta), "--log-path",
            os.fspath(KIT / "logs" / carpeta), "--no-use-colors", "--quiet", "--no-partial-parse",
        ]  # fmt: skip
        if destino:
            orden += ["--target", destino]
        procesos[destino] = subprocess.Popen(
            orden, cwd=KIT, env=entorno_dbt(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True,
        )  # fmt: skip
    valores = secretos()
    for destino, proceso in procesos.items():
        salida, _ = proceso.communicate()
        carpeta = KIT / "target" / (destino or "omision")
        manifest = carpeta / "manifest.json"
        if proceso.returncode == 0 and manifest.is_file():
            resultado[destino] = json.loads(manifest.read_text(encoding="utf-8"))
            (carpeta / HUELLA).write_text(huellas[destino], encoding="utf-8")
        else:
            resultado[destino] = sin_secretos(_error_dbt(salida), valores)
            if carpeta.is_dir():
                (carpeta / HUELLA).write_text("", encoding="utf-8")
    return resultado


def huella_del_proyecto(l4: Path, destino: str | None) -> str:
    """Lo que decide el resultado de dbt parse: el destino, el dbt, las variables PROYECTO_* (de
    las secretas, solo si están) y las rutas y los bytes de los ficheros del L4 (sin .env)."""
    h = hashlib.sha256(f"{destino}\0{dbt_ejecutable()}\0".encode())
    for nombre in sorted(os.environ):
        if nombre.startswith("PROYECTO_"):
            valor = "*" if CLAVES_SECRETAS.search(nombre) else os.environ[nombre]
            h.update(f"{nombre}={valor}\0".encode())
    for ruta in ficheros(l4):
        h.update(ruta.relative_to(l4).as_posix().encode() + b"\0" + ruta.read_bytes() + b"\0")
    return h.hexdigest()


def _error_dbt(salida: str) -> str:
    lineas = [ANSI.sub("", x).strip() for x in salida.splitlines()]
    lineas = [re.sub(r"^\d\d:\d\d:\d\d\s+", "", x) for x in lineas if x]
    errores = [x for x in lineas if re.search(r"error|not found|could not|no se", x, re.I)]
    utiles = [x for x in (errores or lineas) if not x.startswith("Running with dbt")]
    return " ".join(utiles[:3])[:500] or "dbt parse falló sin decir por qué"


def es_marts(nodo: dict) -> bool:
    return nodo.get("resource_type") == "model" and (
        nodo.get("config", {}).get("schema") == "marts"
        or nodo.get("schema") == "marts"
        or "marts" in nodo.get("fqn", [])[1:-1]
    )


def marts_de(manifest: dict) -> dict[str, dict]:
    return {n["name"]: n for n in manifest.get("nodes", {}).values() if es_marts(n)}


def _fichero(nodo: dict) -> str:
    ruta = nodo.get("patch_path") or nodo.get("original_file_path") or ""
    return ruta.split("://", 1)[-1]


def _linea_de(
    l4: Path, rel: str, nombre: str, desde: int = 0, hasta: int | None = None
) -> int | None:
    ruta = l4 / rel
    if not ruta.is_file() or not rel.endswith((".yml", ".yaml")):
        return None
    patron = re.compile(rf"^\s*(-\s*)?name:\s*['\"]?{re.escape(nombre)}['\"]?\s*(#.*)?$")
    for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        if hasta is not None and n >= hasta:
            break
        if n > desde and patron.match(linea):
            return n
    return None


def _fin_del_bloque(l4: Path, rel: str, desde: int) -> int | None:
    """La línea del siguiente «- name:» con la sangría del de la línea desde (el modelo que
    sigue en el mismo YAML), o None si es el último."""
    lineas = (l4 / rel).read_text(encoding="utf-8").splitlines()
    sangria = len(lineas[desde - 1]) - len(lineas[desde - 1].lstrip())
    for n, linea in enumerate(lineas[desde:], desde + 1):
        cuerpo = linea.lstrip()
        if cuerpo and len(linea) - len(cuerpo) <= sangria and not cuerpo.startswith("#"):
            return n
    return None


def donde(l4: Path, nodo: dict, columna: str | None = None) -> str:
    """«models/marts/_marts.yml, línea 3» del modelo (o de su columna) en su YAML o su SQL."""
    rel = _fichero(nodo)
    linea = _linea_de(l4, rel, nodo["name"])
    if columna is not None and linea is not None:
        linea = _linea_de(l4, rel, columna, linea) or linea
    return f"{rel}, línea {linea}" if linea else rel


def donde_columna(l4: Path, nodo: dict, columna: str) -> str:
    """La línea de la columna en la entrada del modelo en su YAML (hasta el modelo siguiente) o,
    si no está allí, en su SQL (la del alias «as columna» o, si no lo hay, la primera que la
    nombra); si no, la del modelo."""
    rel = _fichero(nodo)
    modelo = _linea_de(l4, rel, nodo["name"])
    if modelo is not None:
        fin = _fin_del_bloque(l4, rel, modelo)
        if n := _linea_de(l4, rel, columna, modelo, fin):
            return f"{rel}, línea {n}"
    sql = nodo.get("original_file_path") or ""
    if sql.endswith(".sql") and (l4 / sql).is_file():
        lineas = (l4 / sql).read_text(encoding="utf-8").splitlines()
        for patron in (rf"\bas\s+\"?{re.escape(columna)}\b", rf"\b{re.escape(columna)}\b"):
            n = next((i for i, x in enumerate(lineas, 1) if re.search(patron, x, re.I)), None)
            if n:
                return f"{sql}, línea {n}"
    return donde(l4, nodo)


# --- 2. Claves ----------------------------------------------------------------------------------


def _pruebas_por_columna(manifest: dict) -> dict[tuple[str, str], list[dict]]:
    """(modelo, columna) → pruebas genéricas sobre ella (la columna puede ser una expresión)."""
    pruebas: dict[tuple[str, str], list[dict]] = {}
    for nodo in manifest.get("nodes", {}).values():
        meta = nodo.get("test_metadata") or {}
        if nodo.get("resource_type") != "test" or not meta:
            continue
        modelo = (nodo.get("attached_node") or "").rsplit(".", 1)[-1]
        columna = nodo.get("column_name") or (meta.get("kwargs") or {}).get("column_name") or ""
        pruebas.setdefault((modelo, str(columna)), []).append(nodo)
    return pruebas


def _restricciones(nodo: dict, columna: str) -> set[str]:
    tipos = {c.get("type") for c in nodo.get("columns", {}).get(columna, {}).get("constraints", [])}
    for c in nodo.get("constraints", []):
        if columna in (c.get("columns") or []):
            tipos.add(c.get("type"))
    return {str(t) for t in tipos if t}


def _tiene(pruebas, nodo: dict, columna: str, prueba: str) -> bool:
    if any(p["test_metadata"]["name"] == prueba for p in pruebas.get((nodo["name"], columna), [])):
        return True
    return bool(_restricciones(nodo, columna) & {prueba, "primary_key"})


def _nombre_modelo(nombre: str) -> str:
    return str(nombre).rsplit(".", 1)[-1]


def leer_modelo_l4(l4: Path) -> dict:
    datos = _leer_yaml(l4 / "modelo.yml", "el modelo.yml del kit del L4 (tus hechos y dimensiones)")
    if not isinstance(datos, dict):
        raise Problema("modelo.yml del L4 no declara hechos ni dimensiones")
    return datos


def comprobar_claves(l4: Path, manifest: dict, modelo: dict) -> list[Veredicto]:
    hallazgos = []
    nodos = manifest.get("nodes", {}).values()
    marts = {n["name"]: n for n in nodos if n["resource_type"] == "model"}
    pruebas = _pruebas_por_columna(manifest)
    claves = ajenas = 0
    sustitutas: dict[str, str] = {}
    for nombre, d in (modelo.get("dimensiones") or {}).items():
        dim, sk = _nombre_modelo(nombre), str((d or {}).get("clave_sustituta") or "")
        sustitutas[dim] = sk
        nodo = marts.get(dim)
        if nodo is None:
            hallazgos.append(_fallo("claves", f"{dim} (modelo.yml del L4): no está en tu proyecto"))
            continue
        for prueba in ("unique", "not_null"):
            if not _tiene(pruebas, nodo, sk, prueba):
                hallazgos.append(
                    _fallo(
                        "claves",
                        f"{dim}.{sk} ({donde(l4, nodo, sk)}): sin {prueba}: añade "
                        f"data_tests: [{prueba}] a la columna (es la clave de la dimensión)",
                    )
                )
        claves += 1
    for nombre, d in (modelo.get("hechos") or {}).items():
        fct, d = _nombre_modelo(nombre), d or {}
        nodo = marts.get(fct)
        if nodo is None:
            hallazgos.append(_fallo("claves", f"{fct} (modelo.yml del L4): no está en tu proyecto"))
            continue
        grano = [str(c) for c in d.get("grano") or []]
        for c in grano:
            if not _tiene(pruebas, nodo, c, "not_null"):
                hallazgos.append(
                    _fallo("claves", f"{fct}.{c} ({donde(l4, nodo, c)}): sin not_null (grano)")
                )
        if len(grano) == 1 and not _tiene(pruebas, nodo, grano[0], "unique"):
            hallazgos.append(
                _fallo(
                    "claves",
                    f"{fct}.{grano[0]} ({donde(l4, nodo, grano[0])}): sin unique: es el grano del "
                    "hecho (una fila por…)",
                )
            )
        elif len(grano) > 1 and not any(
            p["test_metadata"]["name"] == "unique"
            and all(re.search(rf"\b{re.escape(c)}\b", col) for c in grano)
            for (m, col), lista in pruebas.items()
            if m == fct
            for p in lista
        ):
            hallazgos.append(
                _fallo(
                    "claves",
                    f"{fct} ({donde(l4, nodo)}): sin unique sobre el grano ({', '.join(grano)}): "
                    "una prueba unique del modelo con la expresión de las columnas, como hace "
                    "_fuentes.yml del L4 con las claves de varias columnas",
                )
            )
        claves += 1
        for columna, destino in (d.get("claves_foraneas") or {}).items():
            dim = _nombre_modelo(destino.get("dimension") if isinstance(destino, dict) else destino)
            sk = sustitutas.get(dim, "")
            ok = any(
                p["test_metadata"]["name"] == "relationships"
                and str((p["test_metadata"].get("kwargs") or {}).get("field")) == sk
                and any(u.rsplit(".", 1)[-1] == dim for u in p["depends_on"]["nodes"])
                for p in pruebas.get((fct, str(columna)), [])
            )
            if not ok:
                hallazgos.append(
                    _fallo(
                        "claves",
                        f"{fct}.{columna} ({donde(l4, nodo, str(columna))}): sin relationships "
                        f"hacia {dim}.{sk}: añade la prueba relationships a la columna "
                        f"(arguments: to y field)",
                    )
                )
            ajenas += 1
    if not hallazgos:
        hallazgos.append(
            _ok(
                "claves",
                f"{claves} claves con unique y not_null y {ajenas} claves ajenas con relationships",
            )
        )
    return hallazgos


# --- 3. Pruebas singulares ----------------------------------------------------------------------


def singulares(manifest: dict) -> dict[str, dict]:
    return {
        n["name"]: n
        for n in manifest.get("nodes", {}).values()
        if n.get("resource_type") == "test" and not n.get("test_metadata")
    }


def comprobar_pruebas(manifest: dict, calidad: Calidad | None) -> list[Veredicto]:
    hallazgos = []
    propias = singulares(manifest)
    for _, nodo in sorted(propias.items()):
        if "hueco(" in (nodo.get("raw_code") or ""):
            hallazgos.append(
                _fallo(
                    "pruebas",
                    f"{nodo['original_file_path']}: sin completar: escribe la consulta que "
                    "devuelve las filas que incumplen la regla y quita hueco(…)",
                )
            )
    if calidad is None:
        return hallazgos
    todas = {n["name"] for n in manifest.get("nodes", {}).values() if n["resource_type"] == "test"}
    citadas = set()
    for r in calidad.reglas:
        if r.prueba not in todas:
            hallazgos.append(
                _fallo(
                    "pruebas",
                    f"calidad.yml, línea {r.linea}: la regla {r.id} cita la prueba «{r.prueba}», "
                    "que no está en tu proyecto dbt (el nombre del fichero de tests/ sin .sql, o "
                    "el de una prueba genérica)",
                )
            )
            continue
        nodo = propias.get(r.prueba)
        if nodo is None:
            continue
        citadas.add(r.prueba)
        severidad = str(nodo.get("config", {}).get("severity") or "error").lower()
        if severidad != r.severidad:
            hallazgos.append(
                _fallo(
                    "pruebas",
                    f"{nodo['original_file_path']}: la regla {r.id} dice {r.severidad} y la "
                    f"prueba tiene severity {severidad}: "
                    f"{{{{ config(severity='{r.severidad}') }}}}",
                )
            )
    if len(citadas) < 2:
        hallazgos.append(
            _fallo(
                "pruebas",
                f"calidad.yml cita {len(citadas)} pruebas singulares (de tests/ del L4): hacen "
                "falta al menos dos reglas de negocio, cada una con su prueba singular",
            )
        )
    if not hallazgos:
        hallazgos.append(
            _ok("pruebas", f"{len(citadas)} pruebas singulares de negocio citadas en calidad.yml")
        )
    return hallazgos


# --- 4. Frescura --------------------------------------------------------------------------------


def _segundos_dbt(plazo: dict | None) -> int | None:
    if not plazo or plazo.get("count") is None or plazo.get("period") not in PERIODOS_DBT:
        return None
    return int(plazo["count"]) * PERIODOS_DBT[plazo["period"]]


def periodo_del_cron(cron: str) -> int | None:
    """Con el día del mes, el mes y el día de la semana en *: 24 horas si la hora es un número y
    1 hora si es *. Cualquier otro cron no se estima (None): uno con la hora * pero solo los
    lunes deja casi una semana entre el domingo y el lunes."""
    campos = str(cron).split()
    if len(campos) != 5:
        return None
    _, hora, dia, mes, semana = campos
    if not dia == mes == semana == "*":
        return None
    if hora == "*":
        return 3600
    return 86400 if hora.isdigit() else None


def comprobar_frescura(
    l4: Path, manifest: dict, calidad: Calidad | None, tablas: list[str]
) -> list[Veredicto]:
    hallazgos = []
    fuentes = {
        s["name"]: s for s in manifest.get("sources", {}).values() if s.get("source_name") == "raw"
    }
    for t in tablas:
        fuente = fuentes.get(t)
        if fuente is None:
            hallazgos.append(
                _fallo("frescura", f"raw.{t}: no está en tus fuentes de dbt: make fuentes en el L4")
            )
            continue
        lugar = f"raw.{t} ({donde(l4, fuente)})"
        campo = fuente.get("loaded_at_field") or fuente.get("config", {}).get("loaded_at_field")
        if campo != "_loaded_at":
            hallazgos.append(
                _fallo(
                    "frescura",
                    f"{lugar}: sin loaded_at_field: _loaded_at (dice «{campo}»): añade "
                    "«config: {loaded_at_field: _loaded_at}» a la fuente raw (make fuentes "
                    "reescribe el fichero: vuelve a añadirlo si lo regeneras)",
                )
            )
        frescura = fuente.get("freshness") or fuente.get("config", {}).get("freshness") or {}
        aviso, error = (_segundos_dbt(frescura.get(k)) for k in ("warn_after", "error_after"))
        if aviso is None or error is None:
            hallazgos.append(
                _fallo(
                    "frescura",
                    f"{lugar}: sin freshness (warn_after y error_after): ponlos en "
                    "dbt_project.yml, en sources (plantillas/dbt_project_fragmento.yml)",
                )
            )
            continue
        plazos = calidad.fuentes.get(t) if calidad else None
        if plazos is None:
            continue
        for nombre, dbt, declarado in (
            ("warn_after", aviso, plazos.warn_after),
            ("error_after", error, plazos.error_after),
        ):
            if dbt != declarado:
                hallazgos.append(
                    _fallo(
                        "frescura",
                        f"{lugar}: {nombre} es {texto_de_segundos(dbt)} en dbt y "
                        f"{texto_de_segundos(declarado)} en calidad.yml: que digan lo mismo",
                    )
                )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "frescura",
                f"{len(tablas)} fuentes de raw con loaded_at_field y plazos de calidad.yml",
            )
        )
    return hallazgos + aviso_cron(calidad)


def aviso_cron(calidad: Calidad | None) -> list[Veredicto]:
    """Con el kit del L5: el dato más viejo antes de la siguiente carga tiene el periodo del cron
    más lo que tarda la carga (latencia). Si pasa de error_after, la frescura falla sin que nada
    vaya mal."""
    l5 = kit_l5()
    if l5 is None or calidad is None:
        return []
    try:
        orq = _leer_yaml(l5 / "orquestacion.yml", "el del kit del L5")
        crones = {str(t): str(d.get("cron")) for t, d in (orq.get("tablas") or {}).items()}
    except (Problema, AttributeError):
        return [_aviso("frescura", "no se puede leer orquestacion.yml del L5 (L5_KIT)")]
    hallazgos = []
    for t, plazos in calidad.fuentes.items():
        cron = crones.get(t)
        if cron is None:
            continue
        periodo = periodo_del_cron(cron)
        if periodo is None:
            hallazgos.append(
                _aviso(
                    "frescura",
                    f"raw.{t}: no se puede estimar el periodo de tu cron «{cron}» "
                    "(orquestacion.yml del L5): mira tú que su periodo más lo que tarda la carga "
                    "no pase de error_after",
                )
            )
        elif periodo + plazos.latencia > plazos.error_after:
            hallazgos.append(
                _aviso(
                    "frescura",
                    f"raw.{t}: tu cron {cron} (orquestacion.yml del L5) carga "
                    f"{'cada día' if periodo == 86400 else 'cada hora'} y la carga tarda hasta "
                    f"{texto_de_segundos(plazos.latencia)}: los datos llegan a tener "
                    f"{texto_de_segundos(periodo + plazos.latencia)}, más que su error_after "
                    f"({texto_de_segundos(plazos.error_after)}): la frescura fallará sin que nada "
                    "vaya mal",
                )
            )
    return hallazgos


# --- 5. Contratos -------------------------------------------------------------------------------


def comprobar_contratos(l4: Path, manifest: dict) -> list[Veredicto]:
    marts = marts_de(manifest)
    if not marts:
        return [_fallo("contratos", "no hay ningún modelo en marts: ¿has completado el L4?")]
    hallazgos = []
    for nombre, nodo in sorted(marts.items()):
        if not nodo.get("config", {}).get("contract", {}).get("enforced"):
            hallazgos.append(
                _fallo(
                    "contratos",
                    f"{nombre} ({donde(l4, nodo)}): sin contrato forzado: config: contract: "
                    "{enforced: true} (plantillas/models/_contratos.yml)",
                )
            )
            continue
        columnas = nodo.get("columns") or {}
        if not columnas:
            hallazgos.append(
                _fallo("contratos", f"{nombre} ({donde(l4, nodo)}): contrato sin columnas")
            )
        for columna, d in columnas.items():
            if not d.get("data_type"):
                hallazgos.append(
                    _fallo(
                        "contratos",
                        f"{nombre}.{columna} ({donde(l4, nodo, columna)}): sin data_type "
                        "(el tipo de PostgreSQL de la columna, como bigint o text)",
                    )
                )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "contratos",
                f"{len(marts)} marts con contrato forzado y data_type en cada columna",
            )
        )
    return hallazgos


# --- 6. Gobierno --------------------------------------------------------------------------------


def _propietario(nodo: dict) -> str:
    meta = nodo.get("config", {}).get("meta") or nodo.get("meta") or {}
    return str(meta.get("propietario") or "").strip()


def comprobar_gobierno(l4: Path, manifest: dict) -> list[Veredicto]:
    hallazgos = []
    marts = marts_de(manifest)
    nodos = manifest.get("nodes", {}).values()
    semilla = next(
        (n for n in nodos if n["resource_type"] == "seed" and n["name"] == "propietarios"), None
    )
    propietarios: set[str] | None = None
    if semilla is None:
        hallazgos.append(
            _fallo(
                "gobierno",
                "falta la semilla propietarios (seeds/propietarios.csv): copia "
                "plantillas/seeds/propietarios.csv al kit del L4 y complétala",
            )
        )
    else:
        rel = semilla["original_file_path"]
        texto = (l4 / rel).read_text(encoding="utf-8") if (l4 / rel).is_file() else ""
        if semilla.get("schema") != "meta":
            hallazgos.append(
                _fallo(
                    "gobierno",
                    f"{rel}: la semilla va al esquema «{semilla.get('schema')}», no a meta: "
                    "seeds: +schema: meta en dbt_project.yml",
                )
            )
        for n, linea in enumerate(texto.splitlines(), 1):
            if "COMPLETA" in linea:
                hallazgos.append(_fallo("gobierno", f"{rel}, línea {n}: sin completar"))
        filas = list(csv.DictReader(texto.splitlines()))
        if filas and "propietario" in filas[0]:
            propietarios = {str(f["propietario"]).strip() for f in filas}
        else:
            hallazgos.append(_fallo("gobierno", f"{rel}: falta la columna «propietario»"))
    diccionario = next(
        (n for n in nodos if n["resource_type"] == "model" and n["name"] == "meta_diccionario"),
        None,
    )
    if diccionario is None:
        hallazgos.append(
            _fallo(
                "gobierno",
                "falta el modelo meta_diccionario (models/meta/meta_diccionario.sql): copia "
                "plantillas/models/meta/meta_diccionario.sql al kit del L4 y complétalo",
            )
        )
    else:
        rel = diccionario["original_file_path"]
        if "hueco(" in (diccionario.get("raw_code") or ""):
            hallazgos.append(
                _fallo("gobierno", f"{rel}: sin completar (quita hueco(…) al completarlo)")
            )
        if diccionario.get("schema") != "meta":
            hallazgos.append(
                _fallo(
                    "gobierno",
                    f"{rel}: va al esquema «{diccionario.get('schema')}», no a meta: "
                    "models: proyecto: meta: +schema: meta en dbt_project.yml",
                )
            )
    for nombre, nodo in sorted(marts.items()):
        propietario = _propietario(nodo)
        if not propietario:
            hallazgos.append(
                _fallo(
                    "gobierno",
                    f"{nombre} ({donde(l4, nodo)}): sin meta.propietario (config: meta: "
                    "propietario: …), quien responde de su contenido",
                )
            )
        elif propietarios is not None and propietario not in propietarios:
            hallazgos.append(
                _fallo(
                    "gobierno",
                    f"{nombre} ({donde(l4, nodo)}): su propietario «{propietario}» no está en "
                    "seeds/propietarios.csv",
                )
            )
        persistir = nodo.get("config", {}).get("persist_docs") or {}
        if not (persistir.get("relation") and persistir.get("columns")):
            hallazgos.append(
                _fallo(
                    "gobierno",
                    f"{nombre}: sin persist_docs (relation y columns): +persist_docs en "
                    f"models: proyecto: marts: de dbt_project.yml{_linea_proyecto(l4, 'marts')}",
                )
            )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "gobierno",
                f"propietario en {len(marts)} marts, semilla propietarios, meta_diccionario y "
                "persist_docs, en el esquema meta",
            )
        )
    return hallazgos


def comprobar_plantillas(l4: Path) -> list[Veredicto]:
    """Los YAML de models/ del L4 sin ningún «COMPLETA» (los de las plantillas de este kit)."""
    hallazgos = []
    for ruta in sorted((l4 / "models").rglob("*.y*ml")):
        for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if "COMPLETA" in linea:
                rel = ruta.relative_to(l4).as_posix()
                hallazgos.append(_fallo("contratos", f"{rel}, línea {n}: sin completar"))
    return hallazgos


# --- 8. Destinos --------------------------------------------------------------------------------


def comprobar_perfil(perfil: Perfil) -> list[Veredicto]:
    hallazgos = []
    # La línea de «outputs:» del perfil (o la del perfil), donde va el destino que falta.
    n = perfil.lineas.get((perfil.nombre, "outputs")) or perfil.lineas.get((perfil.nombre,))
    for falta in ("prod", "dev"):
        if falta not in perfil.destinos:
            hallazgos.append(
                _fallo(
                    "destinos",
                    f"profiles.yml{f', línea {n}' if n else ''}: no tiene destino «{falta}»: "
                    "plantillas/profiles_fragmento.yml dice cómo dejarlo (prod, el de siempre, y "
                    "dev)",
                )
            )
    if perfil.por_omision != "prod":
        n = perfil.lineas.get((perfil.nombre, "target"))
        hallazgos.append(
            _aviso(
                "destinos",
                f"profiles.yml, línea {n}: el destino por omisión es «{perfil.por_omision}», no "
                "«prod»: make dbt del L4 y el job del L5 construyen en el destino por omisión "
                "(target: prod)",
            )
        )
    prod, dev = perfil.destinos.get("prod"), perfil.destinos.get("dev")
    if isinstance(prod, dict) and isinstance(dev, dict):
        if (prod.get("dbname"), prod.get("schema")) == (dev.get("dbname"), dev.get("schema")):
            n = perfil.lineas.get((perfil.nombre, "outputs", "dev", "schema"))
            hallazgos.append(
                _fallo(
                    "destinos",
                    f"profiles.yml, línea {n}: dev y prod tienen el mismo schema "
                    f"(«{dev.get('schema')}»): el de dev empieza por dev_",
                )
            )
    return hallazgos


def esquemas(manifest: dict) -> dict[str, str]:
    """Modelo, semilla o snapshot → esquema donde se construye con ese destino."""
    return {
        n["name"]: n["schema"]
        for n in manifest.get("nodes", {}).values()
        if n.get("resource_type") in ("model", "seed", "snapshot")
    }


def _linea_proyecto(l4: Path, capa: str) -> str:
    """«, línea N» de la capa (marts:) en dbt_project.yml del L4, si está."""
    ruta = l4 / "dbt_project.yml"
    lineas = lineas_yaml(ruta.read_text(encoding="utf-8")) if ruta.is_file() else {}
    n = next((v for k, v in lineas.items() if k[:1] == ("models",) and k[-1] == capa), None)
    return f", línea {n}" if n else ""


def comprobar_dev(prod: dict, dev: dict) -> list[Veredicto]:
    propias = [
        m for m in dev.get("macros", {}).values()
        if m.get("name") == "generate_schema_name" and m.get("package_name") != "dbt"
    ]  # fmt: skip
    macro = propias[0].get("original_file_path") if propias else None
    de_prod = set(esquemas(prod).values()) | {"raw"}
    mal = {n: e for n, e in esquemas(dev).items() if e in de_prod or not e.startswith("dev_")}
    if mal:
        return [
            _fallo(
                "destinos",
                f"en dev, {len(mal)} modelos van a esquemas de prod o sin dev_ "
                f"({_lista(f'{n} → {e}' for n, e in mal.items())}): completa generate_schema_name "
                f"en {macro or 'macros/'} (plantillas/macros/esquemas_dev.sql) para que en dev el "
                "esquema empiece por dev_",
            )
        ]
    return [
        _ok(
            "destinos",
            f"prod por omisión y dev en dev_* ({_lista(set(esquemas(dev).values()))}), sin tocar "
            "los esquemas de prod",
        )
    ]


# --- 9. Secretos --------------------------------------------------------------------------------


def ficheros(raiz: Path) -> list[Path]:
    encontrados = []
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        subcarpetas[:] = [d for d in subcarpetas if d not in NO_REVISAR]
        for nombre in nombres:
            ruta = Path(carpeta) / nombre
            if nombre != ".env" and ruta.is_file() and ruta.stat().st_size <= 2_000_000:
                encontrados.append(ruta)
    return sorted(encontrados)


def comprobar_secretos(raices: dict[str, Path]) -> list[Veredicto]:
    valores = secretos()
    hallazgos = []
    revisados = 0
    for prefijo, raiz in raices.items():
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
                if (
                    ruta.name == "profiles.yml"
                    and m
                    and m.group(2).strip()
                    and ("env_var(" not in m.group(2))
                ):
                    hallazgos.append(
                        _fallo(
                            "secretos",
                            f"{nombre}, línea {n}: una contraseña escrita en el fichero: "
                            "password: \"{{ env_var('PROYECTO_CLAVE') }}\"",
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


# --- 7. Con base: privacidad y diccionario ------------------------------------------------------


def _id(*partes: str):
    from psycopg import sql

    return sql.Identifier(*partes)


def _relaciones(con) -> list[tuple[str, str, list[str]]]:
    filas = con.execute(
        "select table_schema, table_name, column_name from information_schema.columns "
        "where table_schema <> all(%s) and table_schema not like 'pg\\_%%' "
        "order by table_schema, table_name, ordinal_position",
        (sorted(DE_LA_CARGA | {"information_schema"}),),
    ).fetchall()
    relaciones: dict[tuple[str, str], list[str]] = {}
    for esquema, tabla, columna in filas:
        relaciones.setdefault((esquema, tabla), []).append(columna)
    return [(e, t, c) for (e, t), c in relaciones.items()]


def _en_claro(con, esquema, relacion, c, tabla, p, mismo_nombre: bool) -> int:
    """Cuántos valores distintos de la columna son valores de raw.tabla.p (nunca cuáles)."""
    from psycopg import sql

    distintos, en_raw = con.execute(
        sql.SQL(
            "with v as (select distinct m.{c}::text as v from {m} m "
            "where nullif(m.{c}::text, '') is not null) "
            "select count(*), count(*) filter (where v in (select r.{p}::text from {r} r)) from v"
        ).format(c=_id(c), m=_id(esquema, relacion), p=_id(p), r=_id("raw", tabla))
    ).fetchone()
    if mismo_nombre:
        return en_raw
    return en_raw if en_raw >= MIN_COINCIDENCIAS and en_raw >= 0.5 * distintos else 0


def es_identificativo(distintos: int, filas: int, largo: float | None) -> bool:
    """Un dato personal que se busca también por valores en columnas con otro nombre: con
    MIN_DISTINTOS valores distintos o más en su columna de raw, valores largos (MIN_LARGO
    caracteres de media: un correo, un nombre, un teléfono, no una edad ni un código postal) y
    poco repetidos (MIN_PROPORCION distintos por fila: el correo de quien hace tres pedidos sale
    en tres filas, pero un pueblo lo comparten cientos). Así una columna corriente de otro
    significado (la semana del año, un municipio de una dimensión) no da un FALLO falso."""
    return (
        distintos >= MIN_DISTINTOS
        and float(largo or 0) >= MIN_LARGO
        and distintos >= MIN_PROPORCION * filas
    )


def comprobar_privacidad(con, contrato: dict, prod: dict | None, l4: Path) -> list[Veredicto]:
    """Un dato personal está en claro fuera de la carga (raw, y los esquemas de DE_LA_CARGA) si
    una columna del mismo nombre tiene alguno de sus valores o si, siendo identificativo
    (es_identificativo), otra columna tiene muchos de sus valores. Es una heurística: un dato
    transformado (en mayúsculas, recortado) no se ve, ni uno de pocos valores, de valores cortos
    o muy repetidos copiado con otro nombre."""
    import psycopg
    from psycopg import sql

    personales = [(t, str(p)) for t, d in contrato.items() for p in d.get("personales") or ()]
    if not personales:
        return [_aviso("privacidad", "tu contrato del L3 no declara «personales»: nada que mirar")]
    # pg_namespace lista todos los esquemas, también los de otro rol (information_schema.schemata
    # solo los que el usuario puede usar): si raw existe pero no se puede leer, cada dato lo dice.
    esquemas = {e for (e,) in con.execute("select nspname from pg_namespace").fetchall()}
    if "raw" not in esquemas:
        return [
            _fallo(
                "privacidad",
                "no hay esquema raw en tu base, así que no hay con qué comparar: carga tus datos "
                "con el kit del L3 (make cargar) y vuelve a comprobar",
            )
        ]
    modelos = {
        (n["schema"], n.get("alias") or n["name"]): n
        for n in (prod or {}).get("nodes", {}).values()
        if n.get("resource_type") in ("model", "seed", "snapshot")
    }
    identificativos, hallazgos = set(), []
    for tabla, p in personales:
        try:
            distintos, filas, largo = con.execute(
                sql.SQL(
                    "select count(distinct {p}::text), count({p}), avg(length({p}::text)) "
                    "from {t} where nullif({p}::text, '') is not null"
                ).format(p=_id(p), t=_id("raw", tabla))
            ).fetchone()
        except psycopg.Error as exc:
            hallazgos.append(
                _fallo(
                    "privacidad",
                    f"raw.{tabla}.{p}: no se pudo leer ({type(exc).__name__}): ¿has cargado con "
                    "el kit del L3?",
                )
            )
            continue
        if es_identificativo(distintos, filas, largo):
            identificativos.add((tabla, p))
    vistas = 0
    for esquema, relacion, columnas in _relaciones(con):
        vistas += 1
        nodo = modelos.get((esquema, relacion))
        for tabla, p in personales:
            for c in columnas:
                mismo = c == p
                if not mismo and (tabla, p) not in identificativos:
                    continue
                try:
                    n = _en_claro(con, esquema, relacion, c, tabla, p, mismo)
                except psycopg.Error as exc:
                    hallazgos.append(
                        _aviso(
                            "privacidad",
                            f"{esquema}.{relacion}.{c}: no se pudo comprobar "
                            f"({type(exc).__name__})",
                        )
                    )
                    break
                if n:
                    fichero = f" ({donde_columna(l4, nodo, c)})" if nodo else ""
                    hallazgos.append(
                        _fallo(
                            "privacidad",
                            f"{esquema}.{relacion}.{c}{fichero}: {n} valores de raw.{tabla}.{p} "
                            "en claro fuera de raw (no se muestran): seudonimízalo en staging "
                            "con seudonimo() o no lo uses",
                        )
                    )
    if not any(h.nivel == "FALLO" for h in hallazgos):
        hallazgos.append(
            _ok(
                "privacidad",
                f"{len(personales)} datos personales del contrato, ninguno en claro fuera de raw "
                f"({vistas} tablas y vistas mirados)",
            )
        )
    return hallazgos


def comprobar_diccionario(con, prod: dict) -> list[Veredicto]:
    import psycopg

    nodo = next(
        (n for n in prod.get("nodes", {}).values() if n.get("name") == "meta_diccionario"), None
    )
    if nodo is None:
        return []
    relacion = f"{nodo['schema']}.{nodo.get('alias') or nodo['name']}"
    try:
        vistos = {
            str(r[0])
            for r in con.execute(
                psycopg.sql.SQL("select distinct modelo from {}").format(
                    _id(nodo["schema"], nodo.get("alias") or nodo["name"])
                )
            )
        }
    except psycopg.Error as exc:
        return [
            _fallo(
                "gobierno",
                f"no se puede leer {relacion} ({type(exc).__name__}): constrúyelo (make dbt en el "
                "L4) y dale una columna «modelo» con el nombre de cada mart",
            )
        ]
    faltan = sorted(set(marts_de(prod)) - vistos)
    if faltan:
        return [_fallo("gobierno", f"{relacion} no describe {_lista(faltan)}: ¿make dbt en el L4?")]
    return [_ok("gobierno", f"{relacion} describe los {len(marts_de(prod))} marts")]


# --- Orden ------------------------------------------------------------------------------------


def comprobar(ruta_calidad: Path, con_base: bool) -> list[Veredicto]:
    hallazgos: list[Veredicto] = []
    l3, l4 = kit_l3(), kit_l4()
    try:
        contrato = contrato_l3(l3)
    except Problema as exc:
        return [_fallo("kits", str(exc))]
    calidad, problemas = leer_calidad(ruta_calidad, contrato)
    if calidad is not None:
        hallazgos.append(
            _ok(
                ruta_calidad.name,
                f"{len(calidad.reglas)} reglas, {len(calidad.fuentes)} fuentes y "
                f"{len(calidad.capas)} capas",
            )
        )
    hallazgos += problemas
    try:
        perfil = leer_perfil(l4)
    except Problema as exc:
        return [*hallazgos, _fallo("kits", str(exc))]
    hallazgos += comprobar_perfil(perfil)
    hallazgos += comprobar_secretos({"": l4, f"{KIT.name}/": KIT})
    prod_destino = destino_prod(perfil)
    hay_dev = "dev" in perfil.destinos and prod_destino != "dev"
    manifests = parse(l4, [prod_destino, *(["dev"] if hay_dev else [])])
    prod = manifests[prod_destino]
    if isinstance(prod, str):
        hallazgos.append(_fallo("dbt", f"tu proyecto del L4 no se lee (dbt parse): {prod}"))
        return hallazgos
    hallazgos.append(
        _ok(
            "dbt",
            f"tu proyecto del L4 se lee (dbt parse, destino {prod_destino}): "
            f"{len(marts_de(prod))} marts y {len(singulares(prod))} pruebas singulares",
        )
    )
    try:
        hallazgos += comprobar_claves(l4, prod, leer_modelo_l4(l4))
    except Problema as exc:
        hallazgos.append(_fallo("claves", str(exc)))
    hallazgos += comprobar_pruebas(prod, calidad)
    hallazgos += comprobar_frescura(l4, prod, calidad, list(contrato))
    hallazgos += comprobar_plantillas(l4)
    hallazgos += comprobar_contratos(l4, prod)
    hallazgos += comprobar_gobierno(l4, prod)
    if hay_dev:
        dev = manifests["dev"]
        if isinstance(dev, str):
            hallazgos.append(_fallo("destinos", f"dbt parse --target dev falla: {dev}"))
        else:
            hallazgos += comprobar_dev(prod, dev)
    if not con_base:
        hallazgos.append(_aviso("privacidad", "sin comprobar (--sin-base)"))
        return hallazgos
    import psycopg

    try:
        with conectar() as con:
            hallazgos += comprobar_privacidad(con, contrato, prod, l4)
            hallazgos += comprobar_diccionario(con, prod)
    except (Problema, psycopg.OperationalError) as exc:
        texto = sin_secretos(_primera(exc), secretos())
        hallazgos.append(
            _fallo(
                "privacidad",
                f"no se pudo comprobar: {texto}: ¿está levantada la base (make base en l03-kit)?",
            )
        )
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--calidad", type=Path, default=KIT / "calidad.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta (sin privacidad)")
    args = ap.parse_args(argv)
    try:
        hallazgos = comprobar(args.calidad, not args.sin_base)
    except Problema as exc:
        hallazgos = [_fallo("kits", str(exc))]
    for h in hallazgos:
        print(h)
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO calidad: {fallos} comprobaciones fallan")
        return 1
    print("OK calidad: tu proyecto tiene sus pruebas, su frescura, sus contratos y su gobierno")
    return 0


if __name__ == "__main__":
    sys.exit(main())
