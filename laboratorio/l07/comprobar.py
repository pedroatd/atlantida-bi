"""Comprobador de la parte guiada del laboratorio L7 (make -C platform l7-comprobar).

Comprueba las tres piezas que construyes en el laboratorio y resume, por pieza, una línea:

    lakehouse  OK
    metrica    sin completar
    vault      FALLA: 2 cosas que arreglar

- lakehouse: ejecuta las pruebas del exportador (test_lakehouse_* y test_duckdb_* de
  test_piezas_l07.py) sobre el código de tu clon (platform/orchestration, montado por delante del
  paquete de la imagen), sin reconstruir la imagen ni arrancar bases de datos. Antes carga las
  definiciones de Dagster, como la interfaz; si no cargan, lo dice en una línea con el fichero y
  la línea. «sin completar» quiere decir que lakehouse.py aún tiene alguna marca «# COMPLETA».
- metrica: tu KPI nuevo de platform/definicion/atlantida.yml. Que la definición valide, que los
  ficheros generados estén al día (uv run atlantida-dbt generar), que el KPI esté en la capa
  semántica y que MetricFlow lo consulte sin error. Si ya lo publicaste (make -C platform
  gobierno) y después lo cambiaste, falla: cámbiale el id. Avisa si subiste la versión del
  documento o si aún no lo has publicado.
- vault: tus modelos de Data Vault de las cancelaciones (platform/dbt/models/vault/, con prefijo
  hub_, lnk_ o sat_) y tu prueba de cuadre (platform/dbt/pruebas/vault/). Los construye dos veces
  en el almacén, la primera desde cero (--full-refresh) y la segunda incremental, y mira que la
  segunda no añada filas, que las claves sean hashes, que las pruebas de tu YAML y la de cuadre
  estén declaradas y en verde. Nunca juzga qué hubs o qué atributos elegiste.

metrica y vault trabajan sobre una copia temporal del proyecto dbt y de la definición de tu clon
(montados de solo lectura), nunca sobre los de la imagen: un error de dbt sale con el fichero y la
línea de tu clon aunque la imagen no se haya podido reconstruir. Si la imagen no tiene tus cambios,
un AVISO lo dice. Sale con 0 si todas las piezas comprobadas están en OK y con 1 si no.

Uso: python comprobar.py [--pieza PIEZA] [--orq DIR] [--pruebas FICHERO] [--dbt DIR]
[--definicion DIR] (PIEZA también en la variable L7_PIEZA; por omisión, las carpetas del
contenedor: /orq, /clon/dbt y /clon/definicion).

Reutiliza, tal cual, las funciones del comprobador del L5 (../l05/comprobar.py) que no dependen de
sus piezas: ejecutar las pruebas y cargar las definiciones."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Literal

PIEZAS = ("lakehouse", "metrica", "vault")  # en el orden del laboratorio
# Las pruebas de cada pieza con esqueleto, por el prefijo de su nombre (test_<prefijo>_…).
PREFIJOS = {"lakehouse": ("lakehouse", "duckdb")}
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l07.py"
ANCHO = max(len(p) for p in PIEZAS)
MAX_ERROR = 300
SIN_TOCAR = "CAMBIA"  # lo que marca cada plantilla en lo que hay que cambiar
PLANTILLAS = "laboratorio/l07/plantillas/vault"
DBT_CLON = "platform/dbt"
DEFINICION_CLON = "platform/definicion/atlantida.yml"
ARBOL_DBT = ("models", "macros", "pruebas", "seeds", "snapshots", "dbt_project.yml")
PERFILES = ("profiles.yml", "perfiles")  # de la imagen: no son del alumnado
# Lo que no cuenta al comparar el árbol del clon con el de la imagen (no es contenido del proyecto).
FUERA_DE_LA_HUELLA = frozenset({"target", "logs", "__pycache__", ".venv", *PERFILES})

# Lo publicado en la etapa L7, escrito a mano (lo vigila test_constantes_iguales_a_la_referencia,
# que comprueba que sigue incluido en lo actual): lo que no está aquí es del alumnado.
KPIS_DE_REFERENCIA = frozenset({
    "adr", "ari", "cac_reserva_neta", "cuota_directa", "cuota_directa_captacion",
    "dias_max_aspecto_en_rojo", "estancia_media", "goppar", "ingreso_perdido_neto",
    "lead_time_medio", "mpi", "nps", "ocupacion", "pickup", "revpar", "rgi", "tasa_cancelacion",
    "tasa_cancelacion_ota", "tasa_repeticion", "trevpar",
})  # fmt: skip
VERSIONES_CONOCIDAS = (
    "1.0.0", "2.0.0", "2.1.0", "2.2.0", "2.3.0", "2.4.0", "2.4.1", "2.5.0", "2.5.1", "2.5.2",
)  # fmt: skip
VAULT_DE_REFERENCIA = frozenset({
    "hub_canal", "hub_hotel", "hub_huesped", "hub_reserva", "lnk_reserva", "sat_hotel",
    "sat_huesped", "sat_reserva",
})  # fmt: skip
ORIGEN_VAULT = "stg_pms__cancelaciones"  # el ejercicio: las cancelaciones en Data Vault
CARPETA_MODELOS = "models/vault/"
CARPETA_PRUEBAS = "pruebas/vault/"
CLASES = {"hub_": "hub", "lnk_": "link", "sat_": "satelite"}

SIN_KPI = (
    f"sin KPI nuevo: añade uno a {DEFINICION_CLON} (y su id a la lista kpis de cada actor que cite)"
)
SIN_MODELOS = (
    f"sin modelos del vault: copia las plantillas de {PLANTILLAS}/ a {DBT_CLON}/models/vault/ "
    "con los prefijos hub_, lnk_ y sat_"
)
SIN_CUADRE = (
    f"sin prueba de cuadre de tus modelos en {DBT_CLON}/pruebas/vault/ (copia la plantilla "
    f"{PLANTILLAS}/plantilla_cuadre.sql)"
)
OCUPADO = (
    "hay una corrida en marcha; espera o para el sensor (make -C platform orquestar-parar) y "
    "vuelve a comprobar"
)
AVISO_IMAGEN = (
    "la imagen no tiene tus cambios (no se pudo construir): arregla el error de arriba; "
    "make -C platform imagen FORZAR=1"
)
PUBLICA = "publica el gobierno cuando esta comprobación diga OK: make -C platform gobierno"
_COMENTARIO_JINJA = re.compile(r"\{#.*?#\}", re.S)
_HASH = r"^[0-9a-f]{32}$"
_ENTRE_COMILLAS = re.compile(r"\"[^\"]*\"|'[^']*'")


def _cargar_l5() -> ModuleType:
    """El comprobador del L5, cargado por su ruta (laboratorio/l05/comprobar.py), sin cambiarlo."""
    ruta = Path(__file__).resolve().parents[1] / "l05" / "comprobar.py"
    spec = importlib.util.spec_from_file_location("comprobar_l05_para_l07", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_L5 = _cargar_l5()
# Del L5, tal cual: no dependen de sus piezas (ejecutar recibe siempre los prefijos del L7).
ejecutar = _L5.ejecutar
cargar_definiciones = _L5.cargar_definiciones
_ubicacion = _L5._ubicacion
_resumen = _L5._resumen


def _corto(texto: str) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= MAX_ERROR else texto[: MAX_ERROR - 1] + "…"


def veredicto(problemas: Sequence[str], vacio: str) -> str:
    """ "OK", "sin completar" (si el único problema es «vacio») o "FALLA: N cosas que arreglar"."""
    if not problemas:
        return "OK"
    if list(problemas) == [vacio]:
        return "sin completar"
    n = len(problemas)
    return f"FALLA: {n} cosa{'s' if n != 1 else ''} que arreglar"


# --- lakehouse: las pruebas del exportador ------------------------------------------------------


def _suyas(pieza: str, nombre: str) -> bool:
    return any(nombre.startswith(f"test_{p}_") for p in PREFIJOS.get(pieza, (pieza,)))


def resumir(resultados: dict[str, str | None], marcas: dict[str, bool]) -> list[tuple[str, str]]:
    """(pieza, veredicto) por cada pieza de «marcas» (pieza → aún tiene «# COMPLETA:»), en el orden
    del laboratorio. Las pruebas de una pieza son las de sus prefijos (PREFIJOS). Veredicto: "OK",
    "sin completar" o "FALLA: <prueba>, <prueba>…"."""
    salida = []
    for pieza in sorted(marcas, key=lambda p: PIEZAS.index(p) if p in PIEZAS else 99):
        suyas = {n: e for n, e in resultados.items() if _suyas(pieza, n)}
        fallan = [n for n, e in suyas.items() if e is not None]
        if marcas[pieza]:
            salida.append((pieza, "sin completar"))
        elif not suyas:
            salida.append((pieza, f"FALLA: no se ha ejecutado ninguna prueba de {pieza}"))
        elif fallan:
            salida.append((pieza, "FALLA: " + ", ".join(fallan)))
        else:
            salida.append((pieza, "OK"))
    return salida


def _cargar_pruebas(ruta: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_piezas_l07", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _ruta_pruebas(orq: Path, indicada: Path | None) -> Path | None:
    """Las pruebas de las piezas: las indicadas, las de platform/orchestration/tests (edición del
    alumnado) o las de junto a este fichero (esqueletos/, en el repositorio del profesor)."""
    candidatas = [indicada] if indicada else [
        orq / "tests" / PRUEBAS,
        Path(__file__).resolve().parent / "esqueletos" / PRUEBAS,
    ]  # fmt: skip
    return next((c for c in candidatas if c.is_file()), None)


def comprobar_lakehouse(orq: Path, indicada: Path | None) -> tuple[str, list[str]]:
    """(veredicto, líneas que explican por qué falla)."""
    pruebas = _ruta_pruebas(orq, indicada)
    if pruebas is None:
        return "FALLA: sin pruebas", [f"No encuentro las pruebas de la pieza ({PRUEBAS})."]
    os.environ.setdefault("DAGSTER_DISABLE_TELEMETRY", "1")
    # Los avisos de Dagster (APIs en beta o que cambiarán) no son del laboratorio.
    warnings.filterwarnings("ignore")
    print("Cargando las definiciones de Dagster…", flush=True)
    if error := cargar_definiciones(orq):
        return "FALLA: no cargan (el fichero y la línea, abajo)", [error]
    fichero = Path(importlib.import_module("atlantida_orq.lakehouse").__file__)
    marcas = {"lakehouse": MARCA in fichero.read_text(encoding="utf-8")}
    try:
        modulo = _cargar_pruebas(pruebas)
    except Exception as exc:
        donde = _ubicacion(exc.__traceback__, (pruebas.resolve(),))
        return "FALLA: las pruebas no cargan", [f"Las pruebas no cargan: {_resumen(exc, donde)}"]
    print("Ejecutando las pruebas de lakehouse…", flush=True)
    resultados = ejecutar(modulo, PREFIJOS["lakehouse"])
    ((_, v),) = resumir(resultados, marcas)
    errores = [f"{n}: {e}" for n, e in resultados.items() if e] if v.startswith("FALLA") else []
    return v, errores


# --- La copia del clon y dbt parse ---------------------------------------------------------------


def copiar_arbol(dbt_clon: Path, definicion: Path, perfiles: Path, destino: Path) -> Path:
    """Copia a destino/dbt el proyecto dbt del clon (ARBOL_DBT) con los perfiles de la imagen, y a
    destino/definicion la definición del clon. Devuelve destino/dbt."""
    dbt = destino / "dbt"
    dbt.mkdir(parents=True)
    ignorar = shutil.ignore_patterns("__pycache__", "*.pyc", "target", "logs", ".venv")
    for nombre in ARBOL_DBT:
        origen = dbt_clon / nombre
        if origen.is_dir():
            shutil.copytree(origen, dbt / nombre, ignore=ignorar)
        elif origen.is_file():
            shutil.copy2(origen, dbt / nombre)
    for nombre in PERFILES:
        origen = perfiles / nombre
        if origen.is_dir():
            shutil.copytree(origen, dbt / nombre, ignore=ignorar)
        elif origen.is_file():
            shutil.copy2(origen, dbt / nombre)
    shutil.copytree(definicion, destino / "definicion", ignore=ignorar)
    return dbt


def usar_definicion(carpeta: Path) -> None:
    """atlantida_def (y con él generar) lee la definición de la copia, no la de la imagen."""
    import atlantida_def.carga as carga

    def _ruta(nombre: str) -> Path:
        return carpeta / nombre

    carga._ruta_por_defecto = _ruta


def _argumentos_dbt(orden: list[str], dbt: Path) -> list[str]:
    trabajo = dbt.parent
    return [
        *orden,
        "--project-dir", str(dbt),
        "--profiles-dir", str(dbt),
        "--target-path", str(trabajo / "target"),
        "--log-path", str(trabajo / "logs"),
        "--log-level", "none",
    ]  # fmt: skip


_RUTA_DBT = re.compile(r"\(((?:models|macros|pruebas|seeds|snapshots)/[^)]+?\.(?:sql|ya?ml|csv))\)")
_RUTA_YAML = re.compile(r"\b((?:models|macros|pruebas|seeds|snapshots)/\S+?\.ya?ml)\b")
_LINEA = re.compile(r"^\s*line (\d+)\s*$", re.M)
_NO_ENCONTRADO = re.compile(r"depends on a node named '([^']+)'")
_CABECERAS = ("Compilation Error", "Parsing Error", "Runtime Error", "Encountered an error")


def explicar_parse(texto: str, dbt: Path) -> str:
    """Una línea con el fichero (tal como lo ves en tu clon), la línea y el error de dbt parse,
    leídos de la copia del proyecto; nunca el código de esa línea."""
    ruta = _RUTA_DBT.search(texto) or _RUTA_YAML.search(texto)
    linea = _LINEA.search(texto)
    numero = int(linea[1]) if linea else None
    if falta := _NO_ENCONTRADO.search(texto):
        mensaje = f"cita con ref() un modelo que no existe, «{falta[1]}» (revisa el nombre)"
        if ruta and numero is None and (dbt / ruta[1]).is_file():
            lineas = (dbt / ruta[1]).read_text(encoding="utf-8", errors="replace").splitlines()
            numero = next((i for i, x in enumerate(lineas, 1) if falta[1] in x), None)
    else:
        utiles = [
            x.strip()
            for x in texto.strip().splitlines()
            if x.strip() and not _LINEA.match(x) and not x.strip().startswith(_CABECERAS)
        ]
        mensaje = utiles[0] if utiles else texto.strip().splitlines()[0]
    donde = f"{DBT_CLON}/{ruta[1]}" if ruta else DBT_CLON
    return _corto(f"{donde}{f':{numero}' if numero else ''}: {mensaje}")


_SIN_CAUSA = "Semantic Manifest validation failed"
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _recoger_causas(causas: list[str]) -> Callable:
    """Un callback de dbtRunner que guarda los errores de validación de la capa semántica: dbt
    los registra uno a uno y solo lanza «Semantic Manifest validation failed.», sin la causa."""

    def recoger(evento) -> None:
        info = getattr(evento, "info", None)
        if getattr(info, "name", "") == "SemanticValidationFailure" and (
            str(getattr(info, "level", "")).lower() == "error"
        ):
            causas.append(str(getattr(getattr(evento, "data", None), "msg", "") or ""))

    return recoger


def parsear(dbt: Path) -> tuple[dict | None, dict | None, str | None]:
    """dbt parse sobre la copia (target y logs temporales): (manifest, manifiesto semántico, None)
    o (None, None, la línea que explica el error)."""
    from dbt.cli.main import dbtRunner

    previo = os.environ.get("DO_NOT_TRACK")
    os.environ["DO_NOT_TRACK"] = "1"
    causas: list[str] = []
    try:
        r = dbtRunner(callbacks=[_recoger_causas(causas)]).invoke(
            _argumentos_dbt(["parse", "--no-partial-parse"], dbt)
        )
    finally:
        if previo is None:
            os.environ.pop("DO_NOT_TRACK", None)
    if not r.success:
        error = explicar_parse(str(r.exception or "dbt parse ha fallado"), dbt)
        if causas and _SIN_CAUSA in error:  # la causa solo está en el registro de dbt
            primera = (causas[0].strip().splitlines() or [""])[0]
            error = _corto(f"{error} {_ANSI.sub('', primera)}")
        return None, None, error
    target = dbt.parent / "target"
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    ruta = target / "semantic_manifest.json"
    semantico = json.loads(ruta.read_text(encoding="utf-8")) if ruta.is_file() else {}
    return manifest, semantico, None


def _ficheros(raiz: Path, entradas: Sequence[str]) -> dict[str, bytes]:
    """Ruta relativa → contenido de cada fichero de las entradas (ficheros o carpetas) de raiz,
    sin lo de FUERA_DE_LA_HUELLA ni los .pyc."""
    salida: dict[str, bytes] = {}
    for entrada in entradas:
        origen = raiz / entrada
        candidatos = sorted(origen.rglob("*")) if origen.is_dir() else [origen]
        for f in candidatos:
            relativa = f.relative_to(raiz)
            if not f.is_file() or f.suffix == ".pyc" or FUERA_DE_LA_HUELLA & set(relativa.parts):
                continue
            salida[relativa.as_posix()] = f.read_bytes()
    return salida


def huella_arbol(raiz: Path, entradas: Sequence[str]) -> str:
    """Huella (sha256) de las rutas relativas y el contenido de las entradas de raiz."""
    import hashlib

    h = hashlib.sha256()
    for ruta, contenido in sorted(_ficheros(raiz, entradas).items()):
        h.update(ruta.encode() + b"\0" + hashlib.sha256(contenido).digest())
    return h.hexdigest()


def _yaml_de(carpeta: Path) -> list[str]:
    return sorted(f.name for f in carpeta.glob("*.yml")) if carpeta.is_dir() else []


def aviso_imagen(
    dbt_clon: Path,
    definicion_clon: Path,
    dbt_imagen: Path | None,
    definicion_imagen: Path | None,
    parse_roto: bool,
) -> str | None:
    """AVISO_IMAGEN si la imagen no tiene los cambios del clon: el contenido del proyecto dbt
    (ARBOL_DBT) o de los YAML de la definición del clon no es el que lleva la imagen (lo que pasa
    si la imagen no se pudo reconstruir), o dbt parse falla en la copia (la construcción de la
    imagen hace el mismo parse). La imagen solo se lee para comparar, nunca para juzgar."""
    if parse_roto:
        return AVISO_IMAGEN
    if dbt_imagen is not None and dbt_imagen.is_dir():
        if huella_arbol(dbt_clon, ARBOL_DBT) != huella_arbol(dbt_imagen, ARBOL_DBT):
            return AVISO_IMAGEN
    if definicion_imagen is not None and definicion_imagen.is_dir():
        nombres = sorted(set(_yaml_de(definicion_clon)) | set(_yaml_de(definicion_imagen)))
        if huella_arbol(definicion_clon, nombres) != huella_arbol(definicion_imagen, nombres):
            return AVISO_IMAGEN
    return None


def definicion_de_la_imagen() -> Path | None:
    """La carpeta de la que atlantida_def lee la definición instalada (la de la imagen), antes de
    que usar_definicion la cambie por la copia."""
    try:
        from atlantida_def.carga import _ruta_por_defecto

        return _ruta_por_defecto("atlantida.yml").parent
    except Exception:  # sin atlantida_def o sin la definición: no se compara
        return None


# --- metrica: el KPI nuevo -----------------------------------------------------------------------


def kpis_nuevos(definicion: Mapping) -> list[str]:
    """Los id de KPI que no son de la referencia, y los de la referencia repetidos (un KPI nuevo
    con el id de otro), en el orden del documento."""
    ids = [str(k.get("id")) for k in definicion.get("kpis") or [] if isinstance(k, Mapping)]
    nuevos: list[str] = []
    for i in ids:
        if (i not in KPIS_DE_REFERENCIA or ids.count(i) > 1) and i not in nuevos:
            nuevos.append(i)
    return nuevos


_ACTOR_SIN_KPI = re.compile(r"KPI (\S+) cita al actor (\S+), pero el actor no lo incluye")


def explicar_definicion(exc: Exception) -> str:
    """Una línea con el campo y el error de validación de atlantida.yml (sin el valor leído)."""
    errores = exc.errors() if hasattr(exc, "errors") else None
    if errores:
        e = errores[0]
        campo = ".".join(str(x) for x in e.get("loc") or ())
        mensaje = str(e.get("msg", "")).removeprefix("Value error, ")
    else:
        campo = ""
        lineas = [x.strip() for x in str(exc).splitlines() if x.strip()]
        mensaje = next((x for x in lineas if not x[0].isdigit()), lineas[0] if lineas else "")
        mensaje = re.sub(r"^Value error, ", "", mensaje.split(" [type=")[0])
    if m := _ACTOR_SIN_KPI.search(mensaje):
        mensaje += f" (añade «{m[1]}» a la lista kpis del actor {m[2]})"
    return _corto(f"{DEFINICION_CLON}{f' ({campo})' if campo else ''}: {mensaje}")


# Las listas del documento con identificador (el validador los quiere únicos entre todas ellas).
SECCIONES_CON_ID = {
    "hoteles": ("codigo", "un hotel (hoteles)"),
    "actores": ("id", "un actor (actores)"),
    "medidas_raw": ("id", "una medida (medidas_raw)"),
    "metricas_base": ("id", "una métrica base (metricas_base)"),
    "kpis": ("id", "otro KPI (kpis)"),
    "objetivos": ("id", "un objetivo (objetivos)"),
    "acciones": ("id", "una acción (acciones)"),
    "riesgos": ("id", "un riesgo (riesgos)"),
    "supuestos": ("id", "un supuesto (supuestos)"),
    "alertas": ("id", "una alerta (alertas)"),
}


def choques_de_id(kpis: Sequence[str], definicion: Mapping, texto: str | None = None) -> list[str]:
    """Los KPI nuevos cuyo id ya es el de otra cosa del documento (una métrica base, otro KPI…):
    qué id, con qué choca y, con el texto del documento, la línea de tu KPI (la última con ese
    id). El validador solo diría «identificadores duplicados»."""
    problemas = []
    for k in kpis:
        con = []
        for seccion, (campo, que) in SECCIONES_CON_ID.items():
            elementos = [e for e in definicion.get(seccion) or [] if isinstance(e, Mapping)]
            veces = sum(str(e.get(campo)) == k for e in elementos)
            if veces > (1 if seccion == "kpis" else 0):
                con.append(que)
        if not con:
            continue
        linea = ""
        if texto:
            patron = re.compile(rf"^\s*-?\s*id:\s*[\"']?{re.escape(k)}[\"']?\s*(#.*)?$")
            numeros = [i for i, x in enumerate(texto.splitlines(), 1) if patron.match(x)]
            linea = f":{numeros[-1]}" if numeros else ""
        problemas.append(
            f"{DEFINICION_CLON}{linea}: el id «{k}» de tu KPI choca con {' y con '.join(con)}: "
            "ponle otro (también en la lista kpis de sus actores)"
        )
    return problemas


def _definicion(definicion: Mapping):
    from atlantida_def import Definicion

    return Definicion.model_validate(dict(definicion))


def revisar_metrica(
    kpis: list[str],
    definicion: Mapping,
    manifiesto_semantico: Mapping,
    vigentes: Mapping[str, str],
    texto: str | None = None,
) -> list[str]:
    """Los problemas de forma de los KPI nuevos (kpis): su id choca con otro, la definición no
    valida, el KPI no está en la capa semántica, o ya está publicado (vigentes: kpi → huella
    publicada en meta.kpi_version) con otra huella. [SIN_KPI] si no hay ninguno. La consulta a
    MetricFlow va aparte. texto: el del documento, para dar la línea."""
    if not kpis:
        return [SIN_KPI]
    if choques := choques_de_id(kpis, definicion, texto):
        return choques
    try:
        d = _definicion(definicion)
    except ValueError as exc:  # ValidationError de pydantic también lo es
        return [explicar_definicion(exc)]
    from atlantida_orq.gobierno import huella_kpi

    metricas = {m.get("name") for m in manifiesto_semantico.get("metrics") or []}
    por_id = {k.id: k for k in d.kpis}
    problemas = []
    for k in kpis:
        if k not in metricas:
            problemas.append(
                f"KPI {k}: no está en la capa semántica (models/semantic/kpis_generado.yml): "
                "ejecuta uv run atlantida-dbt generar en la raíz de tu clon"
            )
        if k in vigentes and k in por_id and vigentes[k] != huella_kpi(por_id[k], d):
            problemas.append(
                f"KPI {k}: publicaste este KPI y lo has cambiado: cámbiale el id (el viejo se "
                "cerrará y el nuevo se abrirá al publicar el gobierno), sin tocar la versión"
            )
    return problemas


def explicar_generados(pendientes: Sequence[str]) -> list[str]:
    """Los ficheros generados desactualizados (generar --comprobar), en una línea."""
    if not pendientes:
        return []
    return [
        _corto(
            f"ficheros generados sin regenerar ({', '.join(pendientes)}): ejecuta uv run "
            "atlantida-dbt generar en la raíz de tu clon"
        )
    ]


def _semver(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in version.split("."))
    except ValueError:
        return (0,)


def aviso_de_version(version: str, conocidas: Sequence[str] = VERSIONES_CONOCIDAS) -> str | None:
    """Un AVISO si la versión del documento no es una conocida y es mayor que la última."""
    if version in conocidas or not conocidas:
        return None
    if _semver(version) <= max(_semver(v) for v in conocidas):
        return None
    return (
        f"has subido la versión del documento a {version}: la versión es del propietario del "
        f"documento; deja la de la referencia ({conocidas[-1]}) y el KPI se abre igual"
    )


def avisos_metrica(
    kpis: list[str],
    definicion: Mapping,
    vigentes: Mapping[str, str],
    conocidas: Sequence[str] = VERSIONES_CONOCIDAS,
) -> list[str]:
    avisos = []
    if aviso := aviso_de_version(str(definicion.get("version", "")), conocidas):
        avisos.append(aviso)
    if sin := [k for k in kpis if k not in vigentes]:
        avisos.append(f"KPI {', '.join(sin)} sin publicar en meta.kpi_version: {PUBLICA}")
    return avisos


def resumir_error_mf(texto: str) -> str:
    """Una línea con lo que importa de un error de MetricFlow (sin la traza de Python)."""
    lineas = [_ANSI.sub("", x).strip() for x in texto.splitlines()]
    marcas = [i for i, x in enumerate(lineas) if "mf query ha fallado" in x]
    if marcas:  # lo que imprimió MetricFlow va tras la última (la del error, no la de la traza)
        lineas = lineas[marcas[-1] + 1 :]
    utiles = [
        x
        for x in lineas
        if x and not x.startswith(("Traceback", 'File "', "^", "~", "During handling", "The above"))
    ]
    errores = [
        x for x in utiles if re.search(r"error|exception|invalid|not found|no existe", x, re.I)
    ]
    linea = (errores or utiles or ["MetricFlow ha fallado sin mensaje"])[0]
    return _corto(_ENTRE_COMILLAS.sub("«…»", linea) if len(linea) > MAX_ERROR else linea)


_CONSULTA = (
    "import sys\n"
    "from datetime import date\n"
    "from atlantida_dbt.semantica import consultar\n"
    "df = consultar([sys.argv[1]], date.fromisoformat(sys.argv[2]), "
    "date.fromisoformat(sys.argv[3]), por='anio')\n"
    "print(len(df))\n"
)


def consultar_kpi(kpi: str, desde: str, hasta: str, dbt: Path) -> str | None:
    """Consulta el KPI a MetricFlow por años (atlantida_dbt.semantica.consultar, en un proceso
    con la copia como proyecto). None si devuelve filas; si no, la línea que lo explica."""
    entorno = {**os.environ, "DBT_PROJECT_DIR": str(dbt), "DO_NOT_TRACK": "1"}
    try:
        r = subprocess.run(
            [sys.executable, "-c", _CONSULTA, kpi, desde, hasta],
            capture_output=True,
            text=True,
            env=entorno,
            cwd=dbt,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        return f"KPI {kpi}: MetricFlow no responde en 10 min (¿almacén ocupado?)"
    if r.returncode:
        return f"KPI {kpi}: MetricFlow no lo consulta: {resumir_error_mf(r.stderr + r.stdout)}"
    filas = r.stdout.strip().splitlines()[-1:] or ["0"]
    if filas[0] == "0":
        return (
            f"KPI {kpi}: MetricFlow no devuelve filas (¿están construidos los marts? "
            "make -C platform pipeline)"
        )
    return None


# --- vault: los modelos de Data Vault del alumnado ----------------------------------------------


def clase_de_modelo(nombre: str) -> Literal["hub", "link", "satelite", "auxiliar"]:
    for prefijo, clase in CLASES.items():
        if nombre.startswith(prefijo):
            return clase  # type: ignore[return-value]
    return "auxiliar"


def _nodos(manifest: Mapping) -> dict[str, Mapping]:
    return dict(manifest.get("nodes") or {})


def _padres(nodo: Mapping) -> list[str]:
    return list((nodo.get("depends_on") or {}).get("nodes") or [])


def modelos_del_alumno(manifest: Mapping) -> list[str]:
    """Los modelos de models/vault/ que no son de la referencia y dependen, directa o
    indirectamente, de stg_pms__cancelaciones, por nombre."""
    nodos = _nodos(manifest)
    cache: dict[str, bool] = {}

    def llega(uid: str, vistos: frozenset[str] = frozenset()) -> bool:
        if uid in cache:
            return cache[uid]
        nodo = nodos.get(uid) or {}
        if nodo.get("resource_type") == "model" and nodo.get("name") == ORIGEN_VAULT:
            return True
        r = any(llega(p, vistos | {uid}) for p in _padres(nodo) if p not in vistos)
        cache[uid] = r
        return r

    return sorted(
        n["name"]
        for uid, n in nodos.items()
        if n.get("resource_type") == "model"
        and str(n.get("original_file_path", "")).startswith(CARPETA_MODELOS)
        and n.get("name") not in VAULT_DE_REFERENCIA
        and llega(uid)
    )


def ordenes_vault(modelos: Sequence[str]) -> list[list[str]]:
    """Las dos construcciones de los modelos del alumnado y de las pruebas que los citan: la
    primera desde cero (una plantilla ya construida y después editada conserva sus columnas
    viejas), la segunda incremental, para ver que no añade filas."""
    seleccion = ["--select", *modelos]
    return [["build", *seleccion, "--full-refresh"], ["build", *seleccion]]


def _ruta(nodo: Mapping) -> str:
    return f"{DBT_CLON}/{nodo.get('original_file_path', '?')}"


def _normal(texto: str) -> str:
    return "\n".join(x.rstrip() for x in texto.strip().splitlines())


def _plantillas() -> set[str]:
    """Los textos de las plantillas del vault (junto a este fichero), normalizados."""
    carpeta = Path(__file__).resolve().parent / "plantillas" / "vault"
    return {_normal(f.read_text(encoding="utf-8")) for f in sorted(carpeta.glob("*.sql"))}


def _marcas(nodo: Mapping) -> str | None:
    """Qué le queda de plantilla a un modelo o una prueba: «sin tocar» si es una plantilla tal
    cual; si no, la primera línea con CAMBIA fuera de los comentarios de Jinja; None si nada."""
    codigo = str(nodo.get("raw_code") or "")
    if _normal(codigo) in _plantillas():
        return f"es la plantilla sin tocar (cambia todo lo marcado con {SIN_TOCAR})"
    sin_comentarios = _COMENTARIO_JINJA.sub(lambda m: "\n" * m[0].count("\n"), codigo)
    for numero, linea in enumerate(sin_comentarios.splitlines(), 1):
        if SIN_TOCAR in linea:
            return f"aún tiene marcas {SIN_TOCAR} (línea {numero}): cámbialas o quítalas"
    return None


def _meta_ref(nodo: Mapping) -> str | None:
    for meta in ((nodo.get("config") or {}).get("meta") or {}, nodo.get("meta") or {}):
        ref = (meta.get("dagster") or {}).get("ref") or {}
        if ref.get("name"):
            return str(ref["name"])
    return None


@dataclass(frozen=True)
class _Prueba:
    uid: str
    nodo: Mapping
    tipo: str | None  # unique, not_null, relationships… (None: singular)
    modelo: str | None  # el modelo al que se une (genéricas)
    columna: str | None
    modelos: tuple[str, ...]  # los modelos que cita


def _pruebas(manifest: Mapping) -> list[_Prueba]:
    nodos = _nodos(manifest)
    nombre = {uid: n.get("name") for uid, n in nodos.items()}
    salida = []
    for uid, n in nodos.items():
        if n.get("resource_type") != "test":
            continue
        meta = n.get("test_metadata") or {}
        unido = n.get("attached_node")
        columna = n.get("column_name") or (meta.get("kwargs") or {}).get("column_name")
        citados = tuple(
            nombre.get(p) or p.split(".")[-1]
            for p in _padres(n)
            if p.split(".")[0] in ("model", "seed", "snapshot")
        )
        salida.append(
            _Prueba(
                uid,
                n,
                meta.get("name"),
                nombre.get(unido) if unido else None,
                columna,
                citados,
            )
        )
    return salida


_MALOS = ("fail", "error")
_VERDES = ("pass", "success")


def _no_verde(
    resultados: Mapping[str, str] | None, uid: str, que: str, si_falla: str
) -> str | None:
    """Lo que se exige en verde (R1.3): None si pasó, o si aún no se ha construido (resultados
    None: solo se mira la forma); si no, la línea que lo explica. Un resultado que falta, en
    aviso (warn) o saltado no es verde."""
    if resultados is None:
        return None
    estado = resultados.get(uid)
    if estado in _VERDES:
        return None
    if estado in _MALOS:
        return si_falla
    if estado == "warn":
        return f"{que}: en aviso (warn), y debe pasar: quítale severity='warn'"
    if estado == "skipped":
        return f"{que}: no se ejecutó (dbt la saltó: falla algo de lo que depende)"
    return f"{que}: no se ejecutó en dbt build (sin resultado)"


def revisar_vault(
    manifest: Mapping,
    recuentos_1: Mapping[str, int],
    recuentos_2: Mapping[str, int],
    claves: Mapping[str, tuple[int, int]],
    resultados: Mapping[str, str] | None = None,
    mensajes: Mapping[str, str] | None = None,
) -> list[str]:
    """Lo que falta o falla en los modelos del alumnado (modelos_del_alumno), en una línea cada
    cosa, con el fichero o el modelo; nunca un valor. recuentos_1 y recuentos_2: filas de cada
    modelo tras la primera y la segunda construcción; claves: «modelo.columna» → (filas, claves
    que no son un hash de 32 hexadecimales) de cada columna hk_*; resultados: unique_id → estado
    en run_results (pass, fail, error, success…); mensajes: unique_id → su error, resumido. Sin
    recuentos ni resultados, solo la forma (antes de construir). [SIN_MODELOS] si no hay
    ninguno. Nunca mira qué hubs o qué atributos elegiste."""
    alumnado = modelos_del_alumno(manifest)
    if not alumnado:
        return [SIN_MODELOS]
    nodos = _nodos(manifest)
    por_nombre = {
        n["name"]: n for n in nodos.values() if n.get("resource_type") == "model" and "name" in n
    }
    problemas: list[str] = []
    # Las plantillas sin tocar, modelos o pruebas.
    pruebas = _pruebas(manifest)
    for nombre in alumnado:
        if marcas := _marcas(por_nombre[nombre]):
            problemas.append(f"{_ruta(por_nombre[nombre])}: {marcas}")
    for p in pruebas:
        if str(p.nodo.get("original_file_path", "")).startswith(CARPETA_PRUEBAS) and (
            marcas := _marcas(p.nodo)
        ):
            problemas.append(f"{_ruta(p.nodo)}: {marcas}")
    clasificados = [m for m in alumnado if clase_de_modelo(m) != "auxiliar"]
    if not clasificados:
        problemas.append(
            f"ningún modelo hub_, lnk_ ni sat_ en {DBT_CLON}/models/vault/ (sin esos prefijos, un "
            "modelo es auxiliar: solo se pide que compile)"
        )
    # Errores al construir.
    for nombre in alumnado:
        uid = por_nombre[nombre].get("unique_id") or f"model.atlantida.{nombre}"
        error = (mensajes or {}).get(uid, "")
        ruta = _ruta(por_nombre[nombre])
        si_falla = f"{ruta}: no se construye" + (
            f": {_corto(_ENTRE_COMILLAS.sub('«…»', error))}" if error else ""
        )
        if problema := _no_verde(resultados, uid, ruta, si_falla):
            problemas.append(problema)
    # Las pruebas de la forma de cada modelo, en su YAML.
    genericas = [p for p in pruebas if p.tipo and p.modelo in alumnado]
    for p in genericas:
        if str(p.nodo.get("original_file_path", "")).endswith("models/vault/_vault.yml"):
            problemas.append(
                f"{p.modelo}: declara sus pruebas en un YAML tuyo de models/vault/, no en "
                "_vault.yml (es de la plataforma)"
            )
            break
    for m in clasificados:
        suyas = [p for p in genericas if p.modelo == m]
        clase = clase_de_modelo(m)
        if clase in ("hub", "link"):
            # La clave propia: la de un hub, su hk_*; la de un link, su hk_lnk_* (las demás hk_*
            # de un link son de sus padres y van con relationships).
            propia = "hk_lnk_" if clase == "link" else "hk_"
            con = {
                t: {p.columna for p in suyas if p.tipo == t and str(p.columna).startswith(propia)}
                for t in ("unique", "not_null")
            }
            llaves = con["unique"] & con["not_null"]
            if not llaves:
                problemas.append(
                    f"{m}: sin unique y not_null en su clave hash ({propia}…): decláralas en tu "
                    "YAML de models/vault/"
                )
            for p in suyas:
                if p.tipo in ("unique", "not_null") and p.columna in llaves:
                    que = f"{m}.{p.columna}: su prueba {p.tipo}"
                    si_falla = f"{m}.{p.columna}: falla su prueba {p.tipo}"
                    if problema := _no_verde(resultados, p.uid, que, si_falla):
                        problemas.append(problema)
            if clase == "link":
                declaradas = {
                    c for c in (por_nombre[m].get("columns") or {}) if str(c).startswith("hk_")
                }
                medidas = {k.split(".", 1)[1] for k in claves if k.startswith(f"{m}.")}
                padres = {c for c in declaradas | medidas if not c.startswith("hk_lnk_")}
                for col in sorted(padres):
                    rel = [
                        p
                        for p in suyas
                        if p.tipo == "relationships"
                        and p.columna == col
                        and any(x.startswith("hub_") for x in p.modelos if x != m)
                    ]
                    if not rel:
                        problemas.append(
                            f"{m}.{col}: sin prueba relationships hacia su hub: decláralo en tu "
                            "YAML de models/vault/"
                        )
                    for p in rel:
                        hub = next(x for x in p.modelos if x.startswith("hub_") and x != m)
                        si_falla = (
                            f"{m}.{col}: falla relationships hacia {hub}: hay claves sin su fila "
                            "en el hub (calcula la clave como la calcula el hub)"
                        )
                        que = f"{m}.{col}: su prueba relationships hacia {hub}"
                        if problema := _no_verde(resultados, p.uid, que, si_falla):
                            problemas.append(problema)
        else:  # satélite
            unicas = [
                p
                for p in suyas
                if p.tipo == "unique"
                and "hk_" in str(p.columna)
                and "fecha_carga" in str(p.columna)
            ]
            if not unicas:
                problemas.append(
                    f"{m}: sin unique en su clave hash junto con fecha_carga: decláralo en tu YAML "
                    "de models/vault/"
                )
            for p in unicas:
                si_falla = (
                    f"{m}: (clave, fecha_carga) repetida: falla su prueba unique (una sola "
                    "versión de cada clave por instante de carga)"
                )
                que = f"{m}: su prueba unique de (clave, fecha_carga)"
                if problema := _no_verde(resultados, p.uid, que, si_falla):
                    problemas.append(problema)
    # La prueba de cuadre: singular, en pruebas/vault/, cita un modelo del alumnado y pasa.
    singulares = [p for p in pruebas if not p.tipo and set(p.modelos) & set(alumnado)]
    fuera = [
        p
        for p in singulares
        if not str(p.nodo.get("original_file_path")).startswith(CARPETA_PRUEBAS)
    ]
    for p in fuera:
        problemas.append(
            f"{_ruta(p.nodo)}: una prueba de tus modelos del vault fuera de pruebas/vault/: "
            f"muévela a {DBT_CLON}/{CARPETA_PRUEBAS}"
        )
    cuadres = [p for p in singulares if p not in fuera]
    if not cuadres:
        problemas.append(SIN_CUADRE)
    for p in cuadres:
        if len(p.modelos) >= 2 and _meta_ref(p.nodo) not in alumnado:
            problemas.append(
                f"{_ruta(p.nodo)}: cita {len(p.modelos)} modelos y Dagster no sabe a cuál unirla: "
                "pon config(meta={'dagster': {'ref': {'name': '<tu modelo>'}}}) con el nombre de "
                "tu modelo"
            )
        si_falla = (
            f"{_ruta(p.nodo)}: la prueba de cuadre falla (devuelve filas): tu vault no cuadra "
            "con staging"
        )
        if problema := _no_verde(
            resultados, p.uid, f"{_ruta(p.nodo)}: la prueba de cuadre", si_falla
        ):
            problemas.append(problema)
    # Tras las dos construcciones: idempotencia y claves.
    for m in clasificados:
        if m in recuentos_1 and m in recuentos_2 and recuentos_2[m] != recuentos_1[m]:
            diferencia = recuentos_2[m] - recuentos_1[m]
            cambio = (
                f"añade {diferencia} filas"
                if diferencia > 0
                else f"pasa de {recuentos_1[m]} a {recuentos_2[m]} filas"
            )
            problemas.append(
                f"{m}: la segunda construcción {cambio}: no es idempotente (es de solo "
                "inserción: no vuelve a insertar lo que ya tiene)"
            )
    for clave, (filas, malas) in sorted(claves.items()):
        if malas and clave.split(".", 1)[0] in clasificados:
            problemas.append(
                f"{clave}: {malas} de {filas} claves no son un hash de 32 hexadecimales "
                "(calcúlalas con hash_dv)"
            )
    return problemas


@dataclass
class Pasadas:
    recuentos_1: dict[str, int] = field(default_factory=dict)
    recuentos_2: dict[str, int] = field(default_factory=dict)
    claves: dict[str, tuple[int, int]] = field(default_factory=dict)
    resultados: dict[str, str] = field(default_factory=dict)
    mensajes: dict[str, str] = field(default_factory=dict)
    problema: str | None = None
    # Las columnas de la tabla de cada modelo en el almacén, antes de construir y tras la primera
    # construcción (desde cero): un incremental editado sin --full-refresh conserva las viejas.
    columnas_antes: dict[str, set[str]] = field(default_factory=dict)
    columnas_despues: dict[str, set[str]] = field(default_factory=dict)


class ConstruccionSinTerminar(RuntimeError):
    """dbt build terminó sin dejar resultados (run_results.json): el mensaje es la línea que lo
    explica."""


Construir = Callable[[list[str]], tuple[dict[str, str], dict[str, str]]]
Medir = Callable[[], tuple[dict[str, int], dict[str, tuple[int, int]]]]
Columnas = Callable[[], dict[str, set[str]]]


def pasadas_vault(
    modelos: Sequence[str],
    construir: Construir,
    medir: Medir,
    cerrojo_: Callable[[], AbstractContextManager],
    columnas: Columnas | None = None,
) -> Pasadas:
    """Las dos construcciones (ordenes_vault) con sus recuentos, dentro del cerrojo del almacén
    (el de make dbt y de Dagster): si otra ejecución lo tiene, no construye y lo dice. Si una
    construcción no termina (ConstruccionSinTerminar), para y lo dice: nunca un OK sin
    resultados. Con «columnas», mira las de cada tabla antes y tras la primera construcción."""
    from atlantida_el.cerrojo import PipelineEnCurso

    p = Pasadas()
    primera, segunda = ordenes_vault(modelos)
    try:
        with cerrojo_():
            if columnas is not None:
                p.columnas_antes = columnas()
            resultados, mensajes = construir(primera)
            if columnas is not None:
                p.columnas_despues = columnas()
            p.resultados.update(resultados)
            p.mensajes.update(mensajes)
            p.recuentos_1, _ = medir()
            resultados, mensajes = construir(segunda)
            p.resultados.update(resultados)
            p.mensajes.update(mensajes)
            p.recuentos_2, p.claves = medir()
    except PipelineEnCurso:
        return Pasadas(problema=OCUPADO)
    except ConstruccionSinTerminar as exc:
        return Pasadas(problema=str(exc))
    return p


def avisos_columnas(p: Pasadas, modelos: Sequence[str]) -> list[str]:
    """Un AVISO por modelo cuya tabla del almacén, ya construida, no tenía columnas que sí tiene
    tras construirlo desde cero: un incremental editado sin --full-refresh. El comprobador ya la
    ha reconstruido; el aviso da la orden para la próxima vez."""
    orden = f'make -C platform dbt ARGS="build --select {" ".join(modelos)} --full-refresh"'
    avisos = []
    for m in modelos:
        antes, despues = p.columnas_antes.get(m), p.columnas_despues.get(m)
        if not antes or not despues or not (faltan := sorted(despues - antes)):
            continue
        que = f"la columna {faltan[0]}" if len(faltan) == 1 else f"las columnas {', '.join(faltan)}"
        avisos.append(
            f"{m}: tu tabla del almacén no tenía {que} (un incremental editado conserva sus "
            "columnas): el comprobador la ha reconstruido desde cero; tras editar un incremental "
            f"ya construido, {orden}"
        )
    return avisos


def _url_dwh() -> str:
    from atlantida_el.config import url_dwh_como

    return url_dwh_como(
        os.environ.get("TRANSFORMER_USER", "transformer"),
        os.environ.get("TRANSFORMER_PASSWORD", ""),
    )


def _construir_en(dbt: Path) -> Construir:
    def construir(orden: list[str]) -> tuple[dict[str, str], dict[str, str]]:
        from atlantida_dbt import sal
        from atlantida_dbt.ejecutar import entorno_temporal
        from dbt.cli.main import dbtRunner

        extra = {"DO_NOT_TRACK": "1", **sal.para_dbt_segun(orden, os.environ)}
        resultados = dbt.parent / "target" / "run_results.json"
        resultados.unlink(missing_ok=True)
        with entorno_temporal(extra):
            r = dbtRunner().invoke(_argumentos_dbt(orden, dbt))
        if not resultados.is_file():
            lineas = str(r.exception or "").strip().splitlines() or ["sin resultados"]
            motivo = _ENTRE_COMILLAS.sub("«…»", lineas[0])
            raise ConstruccionSinTerminar(_corto(f"dbt build no ha terminado: {motivo}"))
        datos = json.loads(resultados.read_text(encoding="utf-8"))
        estados = {r["unique_id"]: str(r.get("status")) for r in datos.get("results") or []}
        errores = {
            r["unique_id"]: (str(r.get("message") or "").strip().splitlines() or [""])[0]
            for r in datos.get("results") or []
            if r.get("status") == "error"
        }
        return estados, errores

    return construir


def _medir_en(url: str, manifest: Mapping, modelos: Sequence[str]) -> Medir:
    def medir() -> tuple[dict[str, int], dict[str, tuple[int, int]]]:
        import psycopg
        from psycopg import sql

        nodos = {
            n["name"]: n for n in _nodos(manifest).values() if n.get("resource_type") == "model"
        }
        recuentos: dict[str, int] = {}
        claves: dict[str, tuple[int, int]] = {}
        with psycopg.connect(
            url, connect_timeout=10, autocommit=True, options="-c default_transaction_read_only=on"
        ) as c:
            for m in modelos:
                if clase_de_modelo(m) == "auxiliar":
                    continue
                esquema, tabla = nodos[m]["schema"], nodos[m].get("alias") or m
                columnas = [
                    col
                    for (col,) in c.execute(
                        "select column_name from information_schema.columns where table_schema = "
                        "%s and table_name = %s and column_name like 'hk\\_%%' order by 1",
                        (esquema, tabla),
                    ).fetchall()
                ]
                existe = c.execute("select to_regclass(%s)", (f'"{esquema}"."{tabla}"',))
                if existe.fetchone()[0] is None:
                    continue
                relacion = sql.Identifier(esquema, tabla)
                recuentos[m] = c.execute(
                    sql.SQL("select count(*) from {}").format(relacion)
                ).fetchone()[0]
                for col in columnas:
                    filas, malas = c.execute(
                        sql.SQL(
                            "select count({c}), count(*) filter (where {c} !~ %s) from {r}"
                        ).format(c=sql.Identifier(col), r=relacion),
                        (_HASH,),
                    ).fetchone()
                    claves[f"{m}.{col}"] = (filas, malas)
        return recuentos, claves

    return medir


def _columnas_en(url: str, manifest: Mapping, modelos: Sequence[str]) -> Columnas:
    """Las columnas de la tabla de cada modelo incremental en el almacén (solo los que existen)."""

    def columnas() -> dict[str, set[str]]:
        import psycopg

        nodos = {
            n["name"]: n for n in _nodos(manifest).values() if n.get("resource_type") == "model"
        }
        salida: dict[str, set[str]] = {}
        with psycopg.connect(
            url, connect_timeout=10, autocommit=True, options="-c default_transaction_read_only=on"
        ) as c:
            for m in modelos:
                nodo = nodos.get(m) or {}
                if (nodo.get("config") or {}).get("materialized") != "incremental":
                    continue
                filas = c.execute(
                    "select column_name from information_schema.columns where table_schema = %s "
                    "and table_name = %s",
                    (nodo.get("schema"), nodo.get("alias") or m),
                ).fetchall()
                if filas:
                    salida[m] = {col for (col,) in filas}
        return salida

    return columnas


_BLOQUE_PLANTILLA = re.compile(r"^\s*-\s*name:\s*['\"]?(plantilla_\w+)")


def bloques_plantilla(dbt: Path) -> list[str]:
    """Los bloques de un YAML tuyo de models/vault/ que conservan el nombre de la plantilla
    (plantilla_hub…): dbt no los une a ningún modelo y sus pruebas no se ejecutan. _vault.yml es
    de la plataforma."""
    problemas = []
    carpeta = dbt / CARPETA_MODELOS
    for ruta in sorted(carpeta.glob("*.y*ml")) if carpeta.is_dir() else []:
        if ruta.name == "_vault.yml":
            continue
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if m := _BLOQUE_PLANTILLA.match(linea):
                problemas.append(
                    f"{DBT_CLON}/{CARPETA_MODELOS}{ruta.name}:{numero}: el bloque «{m[1]}» "
                    "conserva el nombre de la plantilla: renómbralo con el de tu modelo o bórralo "
                    "si no lo usas"
                )
    return problemas


def comprobar_vault(dbt: Path, manifest: Mapping) -> tuple[list[str], list[str]]:
    """(problemas, avisos) de la pieza vault."""
    problemas = bloques_plantilla(dbt) + revisar_vault(manifest, {}, {}, {})
    if problemas:
        return problemas, []
    from atlantida_dbt.sal import SalNoValida
    from atlantida_el.cerrojo import cerrojo

    modelos = modelos_del_alumno(manifest)
    url = _url_dwh()
    print(f"Construyendo dos veces {', '.join(modelos)} y sus pruebas…", flush=True)
    try:
        p = pasadas_vault(
            modelos,
            _construir_en(dbt),
            _medir_en(url, manifest, modelos),
            lambda: cerrojo(url, espera_max=0, variable_clave="TRANSFORMER_PASSWORD"),
            _columnas_en(url, manifest, modelos),
        )
    except SalNoValida as exc:  # su mensaje dice qué hacer en platform/.env (nunca la sal)
        return [_corto(str(exc).strip().splitlines()[0])], []
    except Exception as exc:  # p. ej. el almacén parado: una línea, sin la conexión
        return [
            f"no se puede construir en el almacén ({type(exc).__name__}): make -C platform up"
        ], []
    if p.problema:
        return [p.problema], []
    problemas = revisar_vault(
        manifest, p.recuentos_1, p.recuentos_2, p.claves, p.resultados, p.mensajes
    )
    return problemas, avisos_columnas(p, modelos)


def leer_vigentes(url: str, kpis: Sequence[str]) -> dict[str, str]:
    """kpi → huella de su fila vigente en meta.kpi_version (solo lectura)."""
    import psycopg

    with psycopg.connect(
        url, connect_timeout=10, options="-c default_transaction_read_only=on"
    ) as c:
        return dict(
            c.execute(
                "select kpi_id, huella from meta.kpi_version "
                "where vigente_hasta is null and kpi_id = any(%s)",
                (list(kpis),),
            ).fetchall()
        )


def comprobar_metrica(
    dbt: Path, carpeta_definicion: Path, semantico: Mapping | None, error_parse: str | None
) -> tuple[list[str], list[str]]:
    """(problemas, avisos) de la pieza metrica sobre la copia."""
    import yaml

    texto = (carpeta_definicion / "atlantida.yml").read_text(encoding="utf-8")
    try:
        crudo = yaml.safe_load(texto) or {}
    except yaml.YAMLError as exc:
        marca = getattr(exc, "problem_mark", None)
        linea = f":{marca.line + 1}" if marca else ""
        return [f"{DEFINICION_CLON}{linea}: no es YAML válido"], []
    kpis = kpis_nuevos(crudo)
    if not kpis:
        return [SIN_KPI], []
    if choques := choques_de_id(kpis, crudo, texto):  # antes del validador, que no dice cuál
        return choques, []
    try:
        from atlantida_def import cargar_definicion

        d = cargar_definicion()  # de la copia (usar_definicion), también contra los contratos
    except ValueError as exc:
        return [explicar_definicion(exc)], []
    from atlantida_dbt.generar import comprobar as generados

    problemas = explicar_generados(generados(dbt, None))
    if error_parse:
        return [*problemas, error_parse], []
    try:
        vigentes = leer_vigentes(_url_dwh(), kpis)
    except Exception as exc:
        return [
            *problemas,
            f"no se puede leer meta.kpi_version ({type(exc).__name__}): make -C platform up",
        ], []
    problemas += revisar_metrica(kpis, crudo, semantico or {}, vigentes, texto)
    if not problemas:
        h = d.horizonte_simulado
        print(f"Consultando {', '.join(kpis)} con MetricFlow…", flush=True)
        for k in kpis:
            if error := consultar_kpi(k, h.inicio.isoformat(), h.fin.isoformat(), dbt):
                problemas.append(error)
    return problemas, avisos_metrica(kpis, crudo, vigentes)


# --- La salida ----------------------------------------------------------------------------------


def _fila(pieza: str, veredicto_: str) -> str:
    return f"  {pieza:<{ANCHO}}  {veredicto_}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L7_PIEZA") or None)
    ap.add_argument("--orq", type=Path, default=Path(os.environ.get("L7_ORQ", "/orq")))
    ap.add_argument("--pruebas", type=Path, default=None)
    ap.add_argument("--dbt", type=Path, default=Path("/clon/dbt"))
    ap.add_argument("--definicion", type=Path, default=Path("/clon/definicion"))
    ap.add_argument(
        "--perfiles",
        type=Path,
        default=Path(
            os.environ.get("DBT_PROFILES_DIR")
            or os.environ.get("DBT_PROJECT_DIR")
            or "/opt/atlantida/dbt"
        ),
    )
    # Los de la imagen, solo para avisar si no tiene los cambios del clon (nunca para juzgar).
    ap.add_argument(
        "--dbt-imagen",
        type=Path,
        default=Path(os.environ.get("DBT_PROJECT_DIR") or "/opt/atlantida/dbt"),
    )
    ap.add_argument("--definicion-imagen", type=Path, default=None)
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L7. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    filas: list[tuple[str, str]] = []
    detalles: list[tuple[str, list[str], str]] = []  # (pieza, líneas, título)
    avisos: list[str] = []
    if "lakehouse" in piezas:
        v, errores = comprobar_lakehouse(a.orq.resolve(), a.pruebas)
        filas.append(("lakehouse", v))
        if errores:
            detalles.append(("lakehouse", errores, "Por qué falla"))
    aviso_de_imagen = None
    if {"metrica", "vault"} & set(piezas):
        definicion_imagen = a.definicion_imagen or definicion_de_la_imagen()  # antes de usar_…
        with tempfile.TemporaryDirectory(prefix="l7-comprobar-") as t:
            dbt = copiar_arbol(a.dbt, a.definicion, a.perfiles, Path(t))
            usar_definicion(Path(t) / "definicion")
            print("Leyendo tu proyecto dbt (dbt parse sobre una copia)…", flush=True)
            manifest, semantico, error = parsear(dbt)
            aviso_de_imagen = aviso_imagen(
                a.dbt, a.definicion, a.dbt_imagen, definicion_imagen, error is not None
            )
            if "metrica" in piezas:
                problemas, suyos = comprobar_metrica(dbt, Path(t) / "definicion", semantico, error)
                filas.append(("metrica", veredicto(problemas, SIN_KPI)))
                if problemas:
                    detalles.append(("metrica", problemas, "Qué arreglar"))
                avisos += [f"AVISO metrica: {x}" for x in suyos]
            if "vault" in piezas:
                problemas, suyos = (
                    ([*bloques_plantilla(dbt), error], [])
                    if error
                    else comprobar_vault(dbt, manifest or {})
                )
                filas.append(("vault", veredicto(problemas, SIN_MODELOS)))
                if problemas:
                    detalles.append(("vault", problemas, "Qué arreglar"))
                avisos += [f"AVISO vault: {x}" for x in suyos]
    print("\nLaboratorio L7, parte guiada:")
    for p, v in filas:
        print(_fila(p, v))
    for pieza, lineas, titulo in detalles:
        print(f"\n{titulo} en {pieza}:")
        for x in lineas:
            print(f"  {x}")
    if aviso_de_imagen:
        avisos.insert(0, f"AVISO: {aviso_de_imagen}")
    if avisos:
        print()
        for x in avisos:
            print(x)
    todo = all(v == "OK" for _, v in filas)
    if not todo:
        print("\nArregla lo que dice cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


if __name__ == "__main__":
    sys.exit(main())
