"""Comprobador de la orquestación de tu proyecto (make comprobar). Carga definiciones.py, lee lo que
declaras en orquestacion.yml y mira, con una línea por comprobación (OK, AVISO o FALLO):

1. que las definiciones de Dagster cargan y no les queda ninguna marca «# COMPLETA:»;
2. que hay un asset de carga por tabla del contrato del L3 (contrato.yml de L3_KIT);
3. que cada fuente de dbt tiene su asset de carga (sin linaje cortado); avisa de las tablas del
   contrato que ningún modelo usa;
4. que cada modelo y cada snapshot del L4 es un asset, en el grupo de su capa (no en «default»);
5. que el job de orquestacion.yml cubre la carga y el modelo;
6. que una planificación sobre ese job tiene un cron válido y su zona (execution_timezone),
   arranca detenida y coincide con una cadencia de orquestacion.yml; que cada cron cumple la
   latencia de su tabla (el mayor hueco entre dos lanzamientos no pasa de ella, con una hora de
   margen por el cambio de horario), y que cada cadencia tiene una planificación que lanza al
   menos tan a menudo;
7. que al menos un asset de marts tiene un sensor o una política de frescura, la que declaras (un
   sensor reacciona a lo que llega: avisa de que no ve que marts deje de llegar);
8. que la carga tiene una política de reintentos (retry_policy);
9. la idempotencia: dos ejecuciones del job, en este proceso, dejan los mismos recuentos en raw y
   la segunda termina bien (solo si todo lo anterior pasa, y no con --sin-ejecutar); avisa si,
   con las mismas filas, cambian las claves de la tabla (clave del contrato) o se repiten;
10. que no hay secretos en el código: ningún valor de las claves secretas de los .env del L3 y del
    L4 aparece en los ficheros del kit, ni hay credenciales en una URL. Dice el fichero y la
    línea, nunca el valor.

definiciones.py usa también lo que este módulo da para las rutas de los kits, el contrato, el
manifest y la ejecución de órdenes (como carga.py usa comprobar_carga.py en el L3)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
L4_POR_OMISION = "../l04-kit"
# Claves de los .env cuyo valor es secreto (y solo los valores largos: un puerto no lo es).
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
# Lo que el kit no revisa al buscar secretos: entornos, estado y lo generado.
NO_REVISAR = {".venv", ".dagster", "target", "logs", "__pycache__", ".git", "dbt_packages"}
UNIDADES = {"minuto": 60, "minutos": 60, "hora": 3600, "horas": 3600, "día": 86400, "días": 86400}
VIGILANCIAS = ("sensor", "frescura")


# --- Errores que se explican sin traza ------------------------------------------------------------


class HuecoSinCompletar(RuntimeError):
    """Un hueco de definiciones.py que aún no has completado."""

    def __init__(self, nombre: str, pista: str):
        super().__init__(f"completa «{nombre}» en definiciones.py: {pista}")


class FaltaKit(RuntimeError):
    """Falta un fichero de otro kit (o el manifest): el mensaje dice qué ejecutar."""


class OrquestacionNoValida(ValueError):
    """orquestacion.yml no declara lo que hace falta."""


# --- Rutas y datos de los otros kits (también para definiciones.py) ---------------------------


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


def tablas_del_contrato(l3: Path | None = None) -> list[str]:
    """Los nombres de las tablas de raw que declara el contrato del L3, en su orden."""
    ruta = (l3 or kit_l3()) / "contrato.yml"
    if not ruta.is_file():
        raise FaltaKit(
            f"no encuentro {ruta}, el contrato del L3: deja este kit junto a l03-kit o fija "
            "L3_KIT=ruta/al/l03-kit"
        )
    try:
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise FaltaKit(
            f"{ruta}: no es YAML válido ({_primera(exc)}): make contrato en el L3"
        ) from None
    tablas = datos.get("tablas") if isinstance(datos, dict) else None
    if not isinstance(tablas, dict) or not tablas:
        raise FaltaKit(f"{ruta}: no tiene «tablas»: make contrato en el kit del L3")
    return [str(t) for t in tablas]


def ruta_manifest() -> Path:
    """El manifest de dbt del L4 que genera make manifest (target/manifest.json de este kit)."""
    ruta = KIT / "target" / "manifest.json"
    if not ruta.is_file():
        raise FaltaKit(f"no encuentro {ruta}: ejecuta make manifest (dbt parse del kit del L4)")
    return ruta


def dbt_con_sal() -> str:
    """dbt_con_sal.sh, el dbt que lanza Dagster: pone la sal en la conexión, solo para dbt."""
    return os.fspath(KIT / "dbt_con_sal.sh")


@contextmanager
def destino_dbt() -> Iterator[Path]:
    """Un target/ temporal para un dbt build lanzado por Dagster, con el análisis del proyecto que
    dejó make manifest (partial_parse.msgpack): dbt no vuelve a leer todo el proyecto en cada
    corrida si el modelo no ha cambiado (si ha cambiado, dbt lo detecta y lo lee entero)."""
    (KIT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dbt-", dir=KIT / "target") as destino:
        previo = KIT / "target" / "partial_parse.msgpack"
        if previo.is_file():
            shutil.copy2(previo, destino)
        yield Path(destino)


def ejecutar(orden: list[str], log=None) -> None:
    """Ejecuta una orden (por ejemplo, make -C <kit del L3> cargar). Su salida va, línea a línea,
    a la salida estándar, que Dagster guarda aparte (los compute logs: pestaña stdout del paso), y
    al registro de la corrida (log.info, context.log en un asset) solo van sus últimas líneas, en
    un mensaje: miles de líneas no se vuelven miles de eventos. Si termina mal, lanza un
    RuntimeError con su código y sus últimas líneas, que Dagster muestra en la corrida (y que
    activa la retry_policy)."""
    proceso = subprocess.Popen(
        orden, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=KIT
    )
    ultimas: list[str] = []
    assert proceso.stdout is not None
    for linea in proceso.stdout:
        linea = linea.rstrip()
        ultimas = (ultimas + [linea])[-15:]
        print(linea, flush=True)
    if log is not None:
        cola = "\n".join(ultimas)
        log.info(f"«{' '.join(orden)}», últimas líneas (todas, en stdout):\n{cola}")
    if proceso.wait() != 0:
        cola = "\n".join(ultimas)
        raise RuntimeError(
            f"«{' '.join(orden)}» terminó con el código {proceso.returncode}:\n{cola}"
        )


# --- orquestacion.yml --------------------------------------------------------------------------


@dataclass(frozen=True)
class Cadencia:
    tabla: str
    latencia: int  # segundos
    cron: str
    zona: str


@dataclass(frozen=True)
class Orquestacion:
    cadencias: tuple[Cadencia, ...]
    job: str
    vigilancia: str  # sensor o frescura
    motivo: str


def latencia_en_segundos(donde: str, valor) -> int:
    m = re.fullmatch(r"\s*(\d+)\s+(\w+)\s*", str(valor or ""))
    if not m or m.group(2) not in UNIDADES or int(m.group(1)) <= 0:
        raise OrquestacionNoValida(
            f"{donde}: «latencia» es un número y una unidad (minutos, horas o días), como "
            f"«6 horas» o «1 día»; dice «{valor}»"
        )
    return int(m.group(1)) * UNIDADES[m.group(2)]


def _texto(donde: str, d: dict, campo: str) -> str:
    valor = d.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise OrquestacionNoValida(f"{donde}: falta «{campo}»")
    if "COMPLETA" in valor:
        raise OrquestacionNoValida(f"{donde}: completa «{campo}» (sigue como en la plantilla)")
    return valor.strip()


def orquestacion_desde_yaml(ruta: Path) -> Orquestacion:
    """Lo que declaras en orquestacion.yml, validado (OrquestacionNoValida si no lo es)."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not ruta.is_file():
        raise OrquestacionNoValida(f"no encuentro {ruta}")
    texto = ruta.read_bytes().decode("utf-8")
    if "\r" in texto:
        aviso_crlf(ruta)
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise OrquestacionNoValida(f"{ruta.name}: no es YAML válido ({_primera(exc)})") from None
    if not isinstance(datos, dict):
        raise OrquestacionNoValida(f"{ruta.name}: debe ser un mapa (tablas, job, vigilancia)")
    tablas = datos.get("tablas")
    if not isinstance(tablas, dict) or not tablas:
        raise OrquestacionNoValida(f"{ruta.name}: falta «tablas», una entrada por tabla de raw")
    cadencias = []
    for nombre, d in tablas.items():
        donde = f"{ruta.name}, tabla {nombre}"
        if not isinstance(d, dict):
            raise OrquestacionNoValida(f"{donde}: debe tener latencia, cron y zona")
        zona = _texto(donde, d, "zona")
        try:
            ZoneInfo(zona)
        except (ZoneInfoNotFoundError, ValueError):
            raise OrquestacionNoValida(
                f"{donde}: «zona» no es una zona horaria IANA (como Atlantic/Canary): «{zona}»"
            ) from None
        cron = _texto(donde, d, "cron")
        if not cron_valido(cron):
            raise OrquestacionNoValida(f"{donde}: «cron» no es un cron válido: «{cron}»")
        latencia = latencia_en_segundos(donde, d.get("latencia"))
        cadencias.append(Cadencia(str(nombre), latencia, cron, zona))
    job = _texto(ruta.name, datos, "job")
    vigilancia = datos.get("vigilancia")
    if not isinstance(vigilancia, dict):
        raise OrquestacionNoValida(f"{ruta.name}: falta «vigilancia» (tipo y motivo)")
    tipo = vigilancia.get("tipo")
    if tipo not in VIGILANCIAS:
        raise OrquestacionNoValida(
            f"{ruta.name}: «vigilancia.tipo» es «sensor» o «frescura»; dice «{tipo}»"
        )
    motivo = _texto(f"{ruta.name}, vigilancia", vigilancia, "motivo")
    return Orquestacion(tuple(cadencias), job, tipo, motivo)


def cron_valido(cron: str) -> bool:
    from dagster._utils.schedules import is_valid_cron_string

    return is_valid_cron_string(cron)


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


_AVISADOS: set[Path] = set()  # un aviso de CRLF por fichero y ejecución


def aviso_crlf(ruta: Path) -> None:
    if ruta.resolve() in _AVISADOS:
        return
    _AVISADOS.add(ruta.resolve())
    print(
        f"AVISO {ruta.name}: tiene finales de línea de Windows (CRLF), quizá porque lo has "
        f"guardado con el Bloc de notas. Arréglalo con: sed -i 's/\\r$//' {ruta} (y edítalo con "
        "nano o con VS Code desde WSL)",
        file=sys.stderr,
    )


def leer_env(ruta: Path) -> dict[str, str]:
    """Variables NOMBRE=valor de un .env (sin expandir nada). Con finales de línea de Windows lo
    lee igual, pero avisa: make lo incluye y cada valor llevaría un retorno de carro."""
    if not ruta.is_file():
        return {}
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    if "\r" in texto:
        aviso_crlf(ruta)
    variables = {}
    for linea in texto.splitlines():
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
    return encontrados


def sin_secretos(texto: str, valores: Iterable[str]) -> str:
    for v in sorted(valores, key=len, reverse=True):
        texto = texto.replace(v, "***")
    return URL_CON_CREDENCIALES.sub(lambda m: m.group(0).split("://")[0] + "://***@", texto)


def conninfo() -> str:
    """La base «proyecto» del kit del L3 (las variables PROYECTO_* de su .env, que make lee)."""
    import psycopg

    if not os.environ.get("PROYECTO_CLAVE"):
        raise FaltaKit(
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


def _clave(key) -> str:
    return key.to_user_string()


def _lista(claves: Iterable, maximo: int = 5) -> str:
    claves = sorted(claves)
    texto = ", ".join(claves[:maximo])
    return texto + (f" (y {len(claves) - maximo} más)" if len(claves) > maximo else "")


# --- 1. Las definiciones cargan -----------------------------------------------------------------


def _linea_en(exc: BaseException, ruta: Path) -> int | None:
    if isinstance(exc, SyntaxError) and exc.filename and Path(exc.filename).resolve() == ruta:
        return exc.lineno
    lineas = [
        f.lineno
        for f in traceback.extract_tb(exc.__traceback__)
        if Path(f.filename).resolve() == ruta
    ]
    return lineas[-1] if lineas else None


def cargar_definiciones(ruta: Path):
    """Importa definiciones.py y devuelve su dg.Definitions, validada como la carga Dagster.
    Un error se explica en una línea, con el fichero y la línea (FaltaKit)."""
    import importlib.util

    import dagster as dg

    sys.modules.setdefault("comprobar_orquestacion", sys.modules[__name__])
    ruta = ruta.resolve()
    if str(ruta.parent) not in sys.path:
        sys.path.insert(0, str(ruta.parent))
    nombre = f"definiciones_l05_{abs(hash((str(ruta), ruta.stat().st_mtime_ns)))}"
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    modulo = importlib.util.module_from_spec(spec)
    try:
        # Desde la fuente, sin __pycache__: Python valida el .pyc por segundo y tamaño, y una
        # versión guardada en el mismo segundo con el mismo tamaño cargaría la anterior.
        fuente = ruta.read_bytes()
        exec(compile(fuente, str(ruta), "exec", dont_inherit=True), vars(modulo))
        encontradas = [v for v in vars(modulo).values() if isinstance(v, dg.Definitions)]
        if not encontradas:
            raise FaltaKit(
                f"{ruta.name} no define ningún dg.Definitions (defs = dg.Definitions(…))"
            )
        defs = getattr(modulo, "defs", None) or encontradas[0]
        dg.Definitions.validate_loadable(defs)
    except (HuecoSinCompletar, FaltaKit) as exc:
        raise FaltaKit(str(exc)) from None
    except Exception as exc:  # cualquier error del alumno: una línea, sin traza
        linea = _linea_en(exc, ruta)
        donde = f"{ruta.name}, línea {linea}" if linea else ruta.name
        raise FaltaKit(f"no cargan: {donde}: {type(exc).__name__}: {_primera(exc)}") from None
    return defs


def marcas_sin_completar(ruta: Path) -> list[Veredicto]:
    """Una línea por marca «# COMPLETA:» que siga en el fichero, con su pista (y las líneas de
    comentario que la continúan, «#   …»)."""
    hallazgos = []
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    for n, linea in enumerate(lineas, 1):
        if not linea.strip().startswith("# COMPLETA:"):
            continue
        pista = [linea.split("# COMPLETA:", 1)[1].strip()]
        for siguiente in lineas[n:]:
            if not siguiente.strip().startswith("#   "):
                break
            pista.append(siguiente.strip().removeprefix("#").strip())
        hallazgos.append(
            _fallo(
                f"{ruta.name}, línea {n}",
                "sin completar (borra la marca al completarlo): " + " ".join(pista),
            )
        )
    return hallazgos


# --- El grafo: lo que Dagster ve -----------------------------------------------------------------


@dataclass
class Grafo:
    defs: object
    asset_graph: object
    carga: dict  # clave → AssetsDefinition (assets que no son de dbt)
    dbt: dict  # unique_id del manifest → clave
    dbt_defs: list  # AssetsDefinition de dbt
    especificaciones: dict  # clave → AssetSpec


def grafo(defs) -> Grafo:
    asset_graph = defs.resolve_asset_graph()
    carga, dbt, dbt_defs, especificaciones = {}, {}, [], {}
    for ad in asset_graph.assets_defs:
        de_dbt = False
        for spec in ad.specs:
            especificaciones[spec.key] = spec
            uid = spec.metadata.get("dagster_dbt/unique_id")
            if uid:
                dbt[uid] = spec.key
                de_dbt = True
            elif ad.is_executable:
                carga[spec.key] = ad
        if de_dbt:
            dbt_defs.append(ad)
    return Grafo(defs, asset_graph, carga, dbt, dbt_defs, especificaciones)


def leer_manifest(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


# --- I2: el manifest completo (make manifest) ----------------------------------------------------
# En una máquina cargada, `dbt parse` puede dejar modelos sin dependencias (depends_on vacío o con
# menos nodos de los que el modelo cita): Dagster vería el linaje cortado. Copia de lo que usa la
# plataforma del curso: una prueba del repositorio las mantiene iguales.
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


def validar_manifest(ruta: Path) -> str | None:
    """None si el manifest de ruta está completo; si no, «dbt parse dejó N modelos sin
    dependencias (a, b, c)», la línea que imprime make manifest."""
    try:
        manifest = leer_manifest(ruta)
    except (OSError, ValueError):
        return f"dbt parse no dejó un manifest legible en {ruta}"
    ausentes = dependencias_ausentes(manifest)
    if not ausentes:
        return None
    nodos = manifest.get("nodes", {})
    nombres = [nodos.get(u, {}).get("name") or u.split(".")[-1] for u in ausentes]
    return f"dbt parse dejó {_modelos(nombres)}"


def claves_de_fuentes(g: Grafo, manifest: dict) -> dict[str, object]:
    """unique_id de cada fuente del manifest → la clave que le da el traductor de tus assets."""
    from dagster_dbt import get_asset_keys_by_output_name_for_source

    claves = {}
    nombres = {s["source_name"] for s in manifest.get("sources", {}).values()}
    por_salida = {uid.replace(".", "_"): uid for uid in manifest.get("sources", {})}
    for nombre in nombres:
        try:
            salidas = get_asset_keys_by_output_name_for_source(g.dbt_defs, nombre)
        except Exception:  # ninguna fuente con ese nombre llega a los assets de dbt
            continue
        for salida, clave in salidas.items():
            if salida in por_salida:
                claves[por_salida[salida]] = clave
    return claves


def _usadas(manifest: dict) -> set[str]:
    """Fuentes de las que depende algún modelo o snapshot."""
    usadas = set()
    for nodo in manifest.get("nodes", {}).values():
        if nodo.get("resource_type") not in ("model", "snapshot"):
            continue  # una prueba de dbt sobre la fuente no es un uso
        usadas |= {
            u for u in nodo.get("depends_on", {}).get("nodes", []) if u.startswith("source.")
        }
    return usadas


def es_marts(manifest: dict, uid: str) -> bool:
    nodo = manifest.get("nodes", {}).get(uid, {})
    return nodo.get("schema") == "marts" or "marts" in nodo.get("fqn", [])[1:-1]


# --- 2 a 8: el grafo frente al contrato, al manifest y a orquestacion.yml -----------------------


def comprobar_cadencias(orq: Orquestacion, tablas: list[str]) -> list[Veredicto]:
    declaradas = [c.tabla for c in orq.cadencias]
    hallazgos = [
        _fallo(
            "orquestacion.yml",
            f"la tabla «{t}» del contrato del L3 no tiene cadencia (latencia, cron y zona)",
        )
        for t in tablas
        if t not in declaradas
    ]
    hallazgos += [
        _fallo(
            "orquestacion.yml",
            f"«{t}» tiene cadencia, pero no es una tabla del contrato del L3: usa sus nombres",
        )
        for t in declaradas
        if t not in tablas
    ]
    return hallazgos


def comprobar_carga(g: Grafo, tablas: list[str]) -> list[Veredicto]:
    faltan = [t for t in tablas if _key(["raw", t]) not in g.carga]
    if faltan:
        return [
            _fallo(
                "carga",
                f"la tabla «{t}» del contrato del L3 no tiene asset de carga (clave raw/{t}): "
                'añade su dg.AssetSpec(["raw", …]) a carga_raw',
            )
            for t in faltan
        ]
    hallazgos = [
        _ok(
            "carga",
            f"un asset por tabla del contrato ({len(tablas)}: "
            f"{_lista(f'raw/{t}' for t in tablas)})",
        )
    ]
    sobran = [_clave(k) for k in g.carga if k.path[:1] == ["raw"] and k.path[-1] not in tablas]
    if sobran:
        hallazgos.append(
            _aviso("carga", f"assets de raw que no están en el contrato: {_lista(sobran)}")
        )
    return hallazgos


def comprobar_linaje(g: Grafo, manifest: dict, tablas: list[str]) -> list[Veredicto]:
    hallazgos = []
    claves = claves_de_fuentes(g, manifest)
    usadas = _usadas(manifest)
    for uid, fuente in sorted(manifest.get("sources", {}).items()):
        if uid not in usadas:
            continue
        nombre = f"{fuente['source_name']}.{fuente['name']}"
        clave = claves.get(uid)
        if clave is None or clave not in g.carga:
            visto = f" (asset {_clave(clave)})" if clave is not None else ""
            hallazgos.append(
                _fallo(
                    "linaje",
                    f"la fuente {nombre} de dbt{visto} no tiene asset de carga: el linaje se "
                    f"corta antes de staging. Su clave debe ser la de un asset de carga_raw "
                    f"(raw/{fuente['name']}): revisa el traductor (get_asset_key) y el contrato",
                )
            )
    if not hallazgos:
        hallazgos.append(_ok("linaje", "cada fuente de dbt tiene su asset de carga"))
    con_uso = {f["name"] for uid, f in manifest.get("sources", {}).items() if uid in usadas}
    for t in tablas:
        if t not in con_uso:
            hallazgos.append(
                _aviso(
                    "linaje",
                    f"ningún modelo de dbt usa la tabla «{t}» del contrato: se carga, pero no "
                    "llega a staging (puede ser legítimo si aún no la modelas; dilo en tu nota)",
                )
            )
    return hallazgos


def comprobar_modelos(g: Grafo, manifest: dict) -> list[Veredicto]:
    nodos = {
        uid: n
        for uid, n in manifest.get("nodes", {}).items()
        if n.get("resource_type") in ("model", "snapshot")
    }
    if not nodos:
        return [
            _fallo(
                "modelo",
                "el manifest no tiene ningún modelo: ¿has completado el L4? "
                "Ejecuta make manifest después de cambiarlo",
            )
        ]
    faltan = [n["name"] for uid, n in nodos.items() if uid not in g.dbt]
    if faltan:
        return [
            _fallo(
                "modelo",
                f"del L4 no son assets: {_lista(faltan)}: ¿un select o un "
                "exclude en @dbt_assets? ¿make manifest tras cambiar el L4?",
            )
        ]
    sin_grupo = [
        n["name"]
        for uid, n in nodos.items()
        if getattr(g.especificaciones.get(g.dbt[uid]), "group_name", None) in (None, "default")
    ]
    if sin_grupo:
        return [
            _fallo(
                "modelo",
                f"{_lista(sin_grupo)} en el grupo «default»: el grupo de cada modelo es su capa "
                "(get_group_name del traductor)",
            )
        ]
    return [_ok("modelo", f"cada modelo y snapshot del L4 es un asset ({len(nodos)})")]


def _job(g: Grafo, nombre: str):
    try:
        return g.defs.resolve_job_def(nombre)
    except Exception:
        return None


def comprobar_job(g: Grafo, orq: Orquestacion) -> list[Veredicto]:
    job = _job(g, orq.job)
    if job is None:
        return [
            _fallo(
                "job",
                f"no hay ningún job «{orq.job}» (el de orquestacion.yml): "
                'dg.define_asset_job("' + orq.job + '", selection=…)',
            )
        ]
    cubiertos = set(job.asset_layer.selected_asset_keys)
    faltan = [_clave(k) for k in (*g.carga, *g.dbt.values()) if k not in cubiertos]
    if faltan:
        return [
            _fallo(
                "job",
                f"«{orq.job}» no cubre {_lista(faltan)}: la selección debe llevar "
                "de la carga (raw) al modelo (marts)",
            )
        ]
    return [_ok("job", f"«{orq.job}» cubre la carga y el modelo ({len(cubiertos)} assets)")]


def _texto_de_segundos(s: int) -> str:
    for unidad, singular, plural in (
        (86400, "día", "días"),
        (3600, "hora", "horas"),
        (60, "minuto", "minutos"),
    ):
        if s % unidad == 0 or unidad == 60:
            n = round(s / unidad)
            return f"{n} {singular if n == 1 else plural}"
    return f"{s} s"


def hueco_maximo(cron: str, zona: str) -> tuple[int, int]:
    """Los mayores intervalos reales, en segundos, entre dos lanzamientos seguidos del cron en su
    zona, a lo largo de un año (o de 20 000 lanzamientos): sin contar los que cruzan un cambio de
    hora, y contándolos (un cron diario da 24 y 25 horas)."""
    from datetime import UTC, datetime

    from dagster._utils.schedules import cron_string_iterator  # API interna de Dagster

    inicio = datetime(2030, 1, 1, tzinfo=UTC).timestamp()
    previo, sin_cambio, con_cambio = None, 0, 0
    for n, tic in enumerate(cron_string_iterator(inicio, cron, zona)):
        if previo is not None:
            hueco = round(tic.timestamp() - previo.timestamp())
            con_cambio = max(con_cambio, hueco)
            if tic.utcoffset() == previo.utcoffset():
                sin_cambio = max(sin_cambio, hueco)
        previo = tic
        if n >= 20_000 or tic.timestamp() - inicio > 366 * 86400:
            break
    return sin_cambio or con_cambio, con_cambio


# El día de 25 horas, un cron diario deja una hora más entre dos lanzamientos: no cuenta.
MARGEN_CAMBIO_DE_HORA = 3600
# Lo que la carga tarda en dejar los datos (R6): un cron que cumple la latencia con menos de este
# margen avisa.
MARGEN_CARGA_S = 900


def comprobar_planificacion(g: Grafo, orq: Orquestacion) -> list[Veredicto]:
    import dagster as dg

    planes = [s for s in g.defs.schedules or [] if getattr(s, "job_name", None) == orq.job]
    if not planes:
        return [
            _fallo(
                "planificación",
                f"ninguna planificación lanza el job «{orq.job}»: "
                "dg.ScheduleDefinition(job=…, cron_schedule=…, "
                "execution_timezone=…)",
            )
        ]
    hallazgos = []
    margen: list[Veredicto] = []  # avisos de margen, tras el OK o los FALLO
    huecos: dict[tuple[str, str], tuple[int, int]] = {}

    def hueco(cron: str, zona: str) -> tuple[int, int]:
        if (cron, zona) not in huecos:
            huecos[(cron, zona)] = hueco_maximo(cron, zona)
        return huecos[(cron, zona)]

    for c in orq.cadencias:
        sin_cambio, con_cambio = hueco(c.cron, c.zona)
        if sin_cambio > c.latencia or con_cambio > c.latencia + MARGEN_CAMBIO_DE_HORA:
            h = sin_cambio if sin_cambio > c.latencia else con_cambio
            hallazgos.append(
                _fallo(
                    "planificación",
                    f"«{c.tabla}»: su cron {c.cron} en {c.zona} deja hasta "
                    f"{_texto_de_segundos(h)} entre dos lanzamientos, más que su latencia "
                    f"({_texto_de_segundos(c.latencia)}): no cumple la latencia",
                )
            )
        elif c.latencia - sin_cambio < MARGEN_CARGA_S:
            margen.append(
                _aviso(
                    "planificación",
                    f"«{c.tabla}»: su cron deja hasta {_texto_de_segundos(sin_cambio)} y su "
                    f"latencia es {_texto_de_segundos(c.latencia)}: quedan menos de 15 min para "
                    "la carga; deja margen o explícalo en tu nota",
                )
            )
    declaradas = {(c.cron, c.zona) for c in orq.cadencias}
    vistas = set()
    for p in planes:
        if not p.execution_timezone:
            hallazgos.append(
                _fallo(
                    "planificación",
                    f"«{p.name}» no tiene execution_timezone: sin zona, el cron va en UTC y la "
                    "hora cambia con el horario de verano. Pon la zona de orquestacion.yml",
                )
            )
            continue
        if p.default_status == dg.DefaultScheduleStatus.RUNNING:
            hallazgos.append(
                _fallo(
                    "planificación",
                    f"«{p.name}» arranca activa (default_status RUNNING): déjala detenida hasta "
                    "probar el job, y actívala en la interfaz",
                )
            )
        crones = [p.cron_schedule] if isinstance(p.cron_schedule, str) else list(p.cron_schedule)
        for cron in crones:
            if (cron, p.execution_timezone) not in declaradas:
                hallazgos.append(
                    _fallo(
                        "planificación",
                        f"«{p.name}» ({cron} en {p.execution_timezone}) no coincide con ninguna "
                        "cadencia de orquestacion.yml (cron y zona)",
                    )
                )
            vistas.add((cron, p.execution_timezone))
    for cron, zona in sorted(declaradas):
        # La cubre una planificación con su cron y su zona, o una en su zona que lanza al menos
        # tan a menudo: una sola carga trae todas las tablas, y la más frecuente manda.
        if (cron, zona) in vistas or any(
            z == zona and hueco(c, z) <= hueco(cron, zona) for c, z in vistas
        ):
            continue
        tablas = [c.tabla for c in orq.cadencias if (c.cron, c.zona) == (cron, zona)]
        hallazgos.append(
            _fallo(
                "planificación",
                f"la cadencia {cron} en {zona} de orquestacion.yml ({_lista(tablas)}) no tiene "
                f"planificación sobre «{orq.job}» (con su cron, o una que lance al menos tan a "
                "menudo en su zona)",
            )
        )
    if not hallazgos:
        texto = "; ".join(f"«{p.name}» {p.cron_schedule} en {p.execution_timezone}" for p in planes)
        hallazgos.append(_ok("planificación", f"sobre «{orq.job}»: {texto}"))
    hallazgos += margen
    if len({c.cron for c in orq.cadencias}) > 1:
        hallazgos.append(
            _aviso(
                "planificación",
                "tus tablas tienen cadencias distintas, pero make cargar las carga todas a la "
                "vez: la más frecuente manda (dilo en tu nota)",
            )
        )
    return hallazgos


def _claves_de_sensor(g: Grafo, sensor, marts: set) -> set:
    """Los assets de marts que vigila un sensor: el de un asset_sensor o los de un
    multi_asset_sensor. Un sensor que solo lanza un job no vigila ningún asset."""
    import dagster as dg

    vigiladas = set()
    if isinstance(sensor, dg.AssetSensorDefinition):
        vigiladas.add(sensor.asset_key)
    elif isinstance(sensor, dg.MultiAssetSensorDefinition):
        vigilados = getattr(sensor, "_monitored_assets", None)
        try:
            if isinstance(vigilados, dg.AssetSelection):
                vigiladas |= set(vigilados.resolve(g.asset_graph))
            else:
                vigiladas |= {dg.AssetKey.from_coercible(k) for k in vigilados or []}
        except Exception:  # una selección que no resuelve: no vigila nada que se vea
            pass
    return vigiladas & marts


def ventana_de_frescura(spec) -> int | None:
    """Los segundos del fail_window de la política de frescura del AssetSpec (None si no tiene
    una con ventana). Se lee del atributo público de la política, sin API interna de Dagster."""
    ventana = getattr(getattr(spec, "freshness_policy", None), "fail_window", None)
    if ventana is None:
        return None
    if hasattr(ventana, "to_timedelta"):
        ventana = ventana.to_timedelta()
    try:
        return int(ventana.total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def avisos_de_frescura(g: Grafo, frescas: set, orq: Orquestacion) -> list[Veredicto]:
    """R6: una política que avisa más tarde que la mayor latencia declarada no ve a tiempo que
    el asset llega tarde."""
    if not orq.cadencias:
        return []
    mayor = max(c.latencia for c in orq.cadencias)
    avisos = []
    for k in sorted(frescas, key=_clave):
        ventana = ventana_de_frescura(g.especificaciones.get(k))
        if ventana is not None and ventana > mayor:
            avisos.append(
                _aviso(
                    "vigilancia",
                    f"la política de frescura de {_clave(k)} avisa tras "
                    f"{_texto_de_segundos(ventana)}, más que la latencia que declaras "
                    f"({_texto_de_segundos(mayor)}): {_clave(k)} puede llegar tarde sin que se "
                    "entere",
                )
            )
    return avisos


def comprobar_vigilancia(g: Grafo, manifest: dict, orq: Orquestacion) -> list[Veredicto]:
    marts = {k for uid, k in g.dbt.items() if es_marts(manifest, uid)}
    if not marts:
        return [_fallo("vigilancia", "no hay ningún asset de marts (esquema marts del L4)")]
    frescas = [k for k in marts if getattr(g.especificaciones.get(k), "freshness_policy", None)]
    for ad in g.dbt_defs:
        frescas += [k for k in getattr(ad, "legacy_freshness_policies_by_key", {}) if k in marts]
    con_sensor = {}
    for s in g.defs.sensors or []:
        claves = _claves_de_sensor(g, s, marts)
        if claves:
            con_sensor[s.name] = claves
    if orq.vigilancia == "frescura":
        if frescas:
            return [
                _ok(
                    "vigilancia",
                    f"política de frescura en {_lista(_clave(k) for k in set(frescas))}",
                )
            ] + avisos_de_frescura(g, set(frescas), orq)
        return [
            _fallo(
                "vigilancia",
                "orquestacion.yml dice «frescura», pero ningún asset de "
                "marts tiene freshness_policy (dg.FreshnessPolicy en su "
                "AssetSpec, desde el traductor)",
            )
        ]
    if con_sensor:
        nombre, claves = sorted(con_sensor.items())[0]
        hallazgos = [
            _ok("vigilancia", f"sensor «{nombre}» sobre {_lista(_clave(k) for k in claves)}")
        ]
        for s in g.defs.sensors or []:
            if s.name not in con_sensor:
                continue
            if not s.targets:
                hallazgos.append(
                    _aviso(
                        "vigilancia",
                        f"«{s.name}» no lanza ningún job (job=…): si tampoco avisa por otro "
                        "medio, no hace nada que se vea",
                    )
                )
            hallazgos.append(
                _aviso(
                    "vigilancia",
                    f"«{s.name}» reacciona cuando se materializa un asset de marts: si marts deja "
                    "de llegar, no se entera (eso lo vigila una política de frescura); dilo en "
                    "tu nota",
                )
            )
        return hallazgos
    return [
        _fallo(
            "vigilancia",
            "orquestacion.yml dice «sensor», pero ningún sensor vigila un asset de marts "
            "(dg.asset_sensor o dg.multi_asset_sensor): uno que solo lanza el job no vigila nada",
        )
    ]


def comprobar_reintentos(g: Grafo, orq: Orquestacion) -> list[Veredicto]:
    sin, con = [], []
    nodos = {id(ad): ad for ad in g.carga.values()}
    for ad in nodos.values():
        politica = getattr(ad.node_def, "retry_policy", None)
        (con if politica else sin).append((ad.node_def.name, politica))
    job = next((j for j in g.defs.jobs or [] if getattr(j, "name", None) == orq.job), None)
    del_job = getattr(job, "op_retry_policy", None)
    if not nodos:
        return [_fallo("reintentos", "no hay asset de carga al que poner retry_policy")]
    if sin and not del_job:
        return [
            _fallo(
                "reintentos",
                f"{_lista(n for n, _ in sin)} sin retry_policy: un fallo "
                "de red se arregla reintentando (dg.RetryPolicy)",
            )
        ]
    nombre, politica = (con or [(orq.job, del_job)])[0]
    return [_ok("reintentos", f"«{nombre}» con {politica.max_retries} reintentos")]


# --- 9. Idempotencia ----------------------------------------------------------------------------


def _error_de(resultado, valores) -> str:
    """El paso que falló y la causa última de su error, en una línea y sin secretos."""
    for evento in resultado.all_events:
        if evento.is_step_failure:
            error = evento.step_failure_data.error
            while error is not None and error.cause is not None:
                error = error.cause
            mensaje = _primera(Exception(error.message)) if error else "sin mensaje"
            return f"{evento.step_key}: {sin_secretos(mensaje, valores)}"
    return "sin detalle (mira la corrida en make dagster)"


def recuentos(tablas: list[str]) -> dict[str, int | None]:
    import psycopg
    from psycopg import sql

    cuentas: dict[str, int | None] = {}
    with psycopg.connect(conninfo(), autocommit=True) as con:
        for t in tablas:
            existe = con.execute("select to_regclass(%s)", (f'raw."{t}"',)).fetchone()[0]
            cuentas[t] = (
                con.execute(
                    sql.SQL("select count(*) from raw.{}").format(sql.Identifier(t))
                ).fetchone()[0]
                if existe
                else None
            )
    return cuentas


def claves_del_contrato(l3: Path | None = None) -> dict[str, list[str]]:
    """Tabla de raw → las columnas de su «clave» en el contrato del L3 ([] si no la declara)."""
    tablas_del_contrato(l3)  # los mismos FaltaKit si el contrato falta o no se lee
    ruta = (l3 or kit_l3()) / "contrato.yml"
    tablas = yaml.safe_load(ruta.read_text(encoding="utf-8"))["tablas"]
    claves = {}
    for t, d in tablas.items():
        clave = d.get("clave") if isinstance(d, dict) else None
        clave = [clave] if isinstance(clave, str) else clave
        claves[str(t)] = [str(c) for c in clave] if isinstance(clave, list) else []
    return claves


def huella_claves(
    tablas: list[str], claves: dict[str, list[str]]
) -> dict[str, tuple[int, int, str] | None]:
    """Tabla → (filas, claves distintas, md5 de las claves ordenadas) de raw.<tabla>, calculado en
    la base (las claves no salen de ella); None si la tabla no existe. Sin clave en el contrato
    (o si sus columnas no están), solo las filas."""
    import psycopg
    from psycopg import sql

    huellas: dict[str, tuple[int, int, str] | None] = {}
    with psycopg.connect(conninfo(), autocommit=True) as con:
        for t in tablas:
            if not con.execute("select to_regclass(%s)", (f'raw."{t}"',)).fetchone()[0]:
                huellas[t] = None
                continue
            tabla = sql.Identifier("raw", t)
            columnas = sql.SQL(", ").join(sql.Identifier(c) for c in claves.get(t) or [])
            if claves.get(t):
                consulta = sql.SQL(
                    "select count(*), count(distinct row({c})), "
                    "coalesce(md5(string_agg(row({c})::text, ',' order by {c})), '') from {t}"
                ).format(c=columnas, t=tabla)
                try:
                    filas, distintas, huella = con.execute(consulta).fetchone()
                    huellas[t] = (filas, distintas, huella)
                    continue
                except psycopg.errors.UndefinedColumn:
                    pass
            filas = con.execute(sql.SQL("select count(*) from {}").format(tabla)).fetchone()[0]
            huellas[t] = (filas, filas, "")
    return huellas


def ejecutar_job(defs, nombre: str, instancia, nivel: str = "CRITICAL"):
    """El job en este proceso. Con CRITICAL, ni Dagster escribe sus eventos (ni sus trazas) en la
    terminal ni sale la de las órdenes que lanza (ejecutar): el comprobador da su propia línea."""
    job = defs.resolve_job_def(nombre)
    config = {"loggers": {"console": {"config": {"log_level": nivel}}}}
    callar = contextlib.redirect_stdout(io.StringIO()) if nivel == "CRITICAL" else nullcontext()
    with callar:
        return job.execute_in_process(instance=instancia, raise_on_error=False, run_config=config)


def comprobar_idempotencia(defs, orq: Orquestacion, tablas: list[str]) -> list[Veredicto]:
    import dagster as dg
    import psycopg

    valores = secretos()
    cuentas = []
    try:
        claves = claves_del_contrato()
        recuentos(tablas)  # antes del job: sin base, falla en segundos y no tras los reintentos
        with dg.DagsterInstance.ephemeral() as instancia:
            for vez in ("primera", "segunda"):
                r = ejecutar_job(defs, orq.job, instancia)
                if not r.success:
                    return [
                        _fallo(
                            "idempotencia",
                            f"la {vez} ejecución de «{orq.job}» falló en {_error_de(r, valores)}",
                        )
                    ]
                cuentas.append(huella_claves(tablas, claves))
    except (FaltaKit, psycopg.OperationalError) as exc:
        texto = sin_secretos(_primera(exc), valores)
        return [
            _fallo(
                "idempotencia",
                f"no se pudo comprobar: {texto}: ¿está levantada la "
                "base del L3 (make base en l03-kit)?",
            )
        ]
    primera, segunda = cuentas
    hallazgos = []
    avisos = []
    for t in tablas:
        antes, despues = primera[t], segunda[t]
        if antes is None:
            hallazgos.append(_fallo("idempotencia", f"raw.{t} no existe tras ejecutar «{orq.job}»"))
        elif despues is None or antes[0] != despues[0]:
            filas = despues[0] if despues else None
            hallazgos.append(
                _fallo(
                    "idempotencia",
                    f"raw.{t} tenía {antes[0]} filas tras la primera ejecución y {filas} "
                    "tras la segunda: la carga no es idempotente (disposición del contrato)",
                )
            )
        else:  # mismas filas: ¿las mismas claves? (R6; la huella no se muestra)
            if antes[2] != despues[2]:
                avisos.append(
                    _aviso(
                        "idempotencia",
                        f"raw.{t}: mismas filas pero otras claves tras la segunda ejecución: "
                        "revisa la disposición",
                    )
                )
            if despues[1] < despues[0]:
                avisos.append(
                    _aviso(
                        "idempotencia",
                        f"raw.{t}: claves repetidas ({', '.join(claves.get(t) or [])}) tras la "
                        "segunda ejecución",
                    )
                )
    if not hallazgos:
        texto = ", ".join(f"{t} {primera[t][0]}" for t in tablas)
        hallazgos.append(
            _ok(
                "idempotencia",
                f"dos ejecuciones de «{orq.job}», los mismos recuentos de raw "
                f"({texto}) y la segunda termina bien",
            )
        )
    return hallazgos + avisos


# --- 10. Secretos en el código ------------------------------------------------------------------


def ficheros_del_kit(raiz: Path = KIT) -> list[Path]:
    """Los ficheros del kit que se revisan, sin entrar en NO_REVISAR: .venv tiene miles."""
    ficheros = []
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        subcarpetas[:] = [d for d in subcarpetas if d not in NO_REVISAR]
        for nombre in nombres:
            ruta = Path(carpeta) / nombre
            if nombre == ".env" or not ruta.is_file():
                continue
            if ruta.stat().st_size <= 2_000_000:
                ficheros.append(ruta)
    return sorted(ficheros)


def comprobar_secretos(raiz: Path = KIT) -> list[Veredicto]:
    valores = secretos()
    hallazgos = []
    for ruta in ficheros_del_kit(raiz):
        try:
            texto = ruta.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        nombre = ruta.relative_to(raiz).as_posix()
        for n, linea in enumerate(texto.splitlines(), 1):
            for valor, origen in valores.items():
                if valor in linea:
                    hallazgos.append(
                        _fallo(
                            "secretos",
                            f"{nombre}, línea {n}: el valor de {origen}: léelo "
                            "del entorno (os.environ), nunca en el código",
                        )
                    )
            if URL_CON_CREDENCIALES.search(linea):
                hallazgos.append(
                    _fallo(
                        "secretos",
                        f"{nombre}, línea {n}: una URL con usuario y contraseña: "
                        "arma la conexión con las variables PROYECTO_*",
                    )
                )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "secretos",
                f"ninguno en los ficheros del kit ({len(valores)} "
                "valores secretos de los .env buscados)",
            )
        )
    return hallazgos


# --- Orden ------------------------------------------------------------------------------------


def comprobar(ruta_def: Path, ruta_orq: Path, ejecutar_job_dos_veces: bool) -> list[Veredicto]:
    hallazgos: list[Veredicto] = []
    orq = None
    try:
        orq = orquestacion_desde_yaml(ruta_orq)
        hallazgos.append(
            _ok(
                ruta_orq.name,
                f"{len(orq.cadencias)} cadencias, job «{orq.job}», vigilancia por {orq.vigilancia}",
            )
        )
    except OrquestacionNoValida as exc:
        texto = str(exc).removeprefix(f"{ruta_orq.name}: ").removeprefix(f"{ruta_orq.name}, ")
        hallazgos.append(_fallo(ruta_orq.name, texto))
    try:
        tablas = tablas_del_contrato()
        manifest = leer_manifest(ruta_manifest())
        defs = cargar_definiciones(ruta_def)
    except FaltaKit as exc:
        hallazgos.append(_fallo("definiciones", str(exc)))
        return hallazgos + comprobar_secretos(ruta_def.parent)
    g = grafo(defs)
    hallazgos.append(
        _ok("definiciones", f"cargan ({len(g.carga)} assets de carga, {len(g.dbt)} de dbt)")
    )
    hallazgos += marcas_sin_completar(ruta_def)
    if orq is not None:
        hallazgos += comprobar_cadencias(orq, tablas)
    hallazgos += comprobar_carga(g, tablas)
    hallazgos += comprobar_linaje(g, manifest, tablas)
    hallazgos += comprobar_modelos(g, manifest)
    if orq is not None:
        hallazgos += comprobar_job(g, orq)
        hallazgos += comprobar_planificacion(g, orq)
        hallazgos += comprobar_vigilancia(g, manifest, orq)
        hallazgos += comprobar_reintentos(g, orq)
    hallazgos += comprobar_secretos(ruta_def.parent)
    if not ejecutar_job_dos_veces:
        hallazgos.append(_aviso("idempotencia", "sin comprobar (--sin-ejecutar)"))
    elif orq is None or any(h.nivel == "FALLO" for h in hallazgos):
        hallazgos.append(
            _aviso("idempotencia", "sin comprobar: el job se ejecuta cuando lo anterior pasa")
        )
    else:
        hallazgos += comprobar_idempotencia(defs, orq, tablas)
    return hallazgos


def materializar(ruta_def: Path, ruta_orq: Path) -> int:
    """make materializar: el job de orquestacion.yml, una vez, en la instancia de DAGSTER_HOME
    (la corrida se ve después en make dagster)."""
    import dagster as dg

    try:
        orq = orquestacion_desde_yaml(ruta_orq)
        defs = cargar_definiciones(ruta_def)
    except (OrquestacionNoValida, FaltaKit) as exc:
        print(f"FALLO materializar: {exc}", file=sys.stderr)
        return 1
    if _job(grafo(defs), orq.job) is None:
        print(
            f"FALLO materializar: no hay ningún job «{orq.job}» (el de orquestacion.yml)",
            file=sys.stderr,
        )
        return 1
    instancia = dg.DagsterInstance.get() if os.environ.get("DAGSTER_HOME") else None
    with instancia or dg.DagsterInstance.ephemeral() as inst:
        r = ejecutar_job(defs, orq.job, inst, nivel="INFO")
    if not r.success:
        print(
            f"FALLO materializar: «{orq.job}» falló en {_error_de(r, secretos())}", file=sys.stderr
        )
        return 1
    print(f"OK materializar: «{orq.job}» terminó bien (corrida {r.run_id[:8]})")
    return 0


def _key(path: list[str]):
    import dagster as dg

    return dg.AssetKey(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--definiciones", type=Path, default=KIT / "definiciones.py")
    ap.add_argument("--orquestacion", type=Path, default=KIT / "orquestacion.yml")
    ap.add_argument("--sin-ejecutar", action="store_true", help="no ejecuta el job (sin base)")
    ap.add_argument("--materializar", action="store_true", help="ejecuta el job una vez")
    ap.add_argument(
        "--manifest-completo",
        action="store_true",
        help="valida target/manifest.json (make manifest)",
    )
    args = ap.parse_args(argv)
    if args.manifest_completo:
        falta = validar_manifest(KIT / "target" / "manifest.json")
        if falta:
            print(falta)
            return 1
        return 0
    warnings.filterwarnings("ignore")  # avisos de versiones preliminares de Dagster
    if args.materializar:
        return materializar(args.definiciones, args.orquestacion)
    _AVISADOS.clear()
    hallazgos = comprobar(args.definiciones, args.orquestacion, not args.sin_ejecutar)
    for h in hallazgos:
        print(h)
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO orquestación: {fallos} comprobaciones fallan")
        return 1
    print("OK orquestación: tu proyecto está orquestado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
