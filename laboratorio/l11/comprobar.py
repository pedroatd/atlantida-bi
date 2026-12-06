"""Comprobador de la parte guiada del laboratorio L11 (make -C platform l11-comprobar).

Comprueba las tres piezas que construyes en el laboratorio y resume, por pieza, una línea:

    alerta   OK
    accion   sin completar
    impacto  FALLA: test_impacto_did_absoluta

Cada pieza es un módulo de platform/accion/src/atlantida_accion/ (alerta: fatiga.py; accion:
plan.py; impacto: contraste.py) y se comprueba en dos fases, en el contenedor elt, con
platform/accion de tu clon montado por delante del paquete de la imagen (no hace falta
reconstruirla con make up para comprobar):

- sin almacén (la orden sin --vivo, que no arranca las bases): «sin completar» si el módulo aún
  tiene alguna marca «# COMPLETA:» (dice el fichero, la línea de cada marca y su función; bórrala
  cuando resuelvas su hueco); el fichero y la línea si el módulo no se puede importar; si no,
  ejecuta las pruebas de la pieza (test_alerta_*, test_accion_* o test_impacto_* de
  test_piezas_l11.py), que usan datos sintéticos. La pieza alerta revisa además tu
  platform/accion/alertas_propias.yml: que exista (copia la plantilla), que su regla cargue y que
  lleve encima un comentario que justifique el margen;
- con el almacén (--vivo; make la ejecuta solo si la primera da OK): la pieza con los datos de la
  plataforma, leídos como bi_reader, y tu PMS de prácticas, en una transacción de solo lectura.
  alerta: el historial de AL1 y de AL2 da, mes a mes, los mismos saltos que make alertas MES=…, y
  el de tu regla termina a tiempo; accion: el plan de un disparo de prueba de AL1 en cada hotel y
  de AL2 en la cadena pasa la guarda (reverse_etl.validar_plan), es idempotente y está completo;
  impacto: la evaluación de A1 termina a tiempo sin quedar sin evaluar por la pieza, estimar
  cumple las identidades del método con los valores de A1, los solapes de A1, A2 y A6 contienen
  las coincidencias de calendario de la tabla de solapes del capítulo 20 y cada uno cumple la
  regla de los tratamientos.

Nunca escribe: ni en el almacén ni en ningún PMS. Sale con 0 si todas las piezas comprobadas están
en OK y con 1 si no. La salida nombra la pieza, el fichero, la línea, la función, la prueba, la
clave y la regla que falla; nunca una alerta (ni en qué hotel o mes salta, ni cuántas veces, ni
su contexto), un valor del almacén, un hotel, un huésped, un efecto, una tendencia previa, un
error placebo, un número de placebos, un «cumple» ni un «concluyente», ni un secreto del entorno.

Uso: python comprobar.py [--pieza PIEZA] [--accion DIR] [--pruebas FICHERO] [--vivo] (PIEZA
también en la variable L11_PIEZA; DIR, la carpeta platform/accion, por omisión /accion, la del
contenedor). Las pruebas son funciones test_<pieza>_… sin fixtures: no hace falta pytest. Lo que
comparte con los comprobadores de otros laboratorios (ejecutar las pruebas y resumir) va copiado
aquí, con sus propias constantes."""

from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import dataclasses
import functools
import importlib
import importlib.util
import math
import os
import re
import sys
import time
import traceback
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from urllib.parse import quote, quote_plus

PIEZAS = ("alerta", "accion", "impacto")  # en el orden del laboratorio
MODULOS = {"alerta": "fatiga.py", "accion": "plan.py", "impacto": "contraste.py"}
# Los huecos de cada pieza (las funciones con «# COMPLETA:» en el esqueleto).
FUNCIONES = {
    "alerta": ("historial", "fatiga"),
    "accion": ("planificar",),
    "impacto": ("estimar", "solapes"),
}
# Las pruebas de cada pieza, por el prefijo de su nombre (test_<prefijo>_…).
PREFIJOS = {p: (p,) for p in PIEZAS}
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l11.py"
PROPIAS = "alertas_propias.yml"
PLANTILLA = "laboratorio/l11/plantillas/alertas_propias.yml"
MARCA_PROPIAS = "COMPLETA"  # la de cada valor de la plantilla
# El comentario de la justificación que trae la plantilla (sin su «(COMPLETA)»): no cuenta como
# justificación propia.
JUSTIFICACION_PLANTILLA = (
    "Justifica aquí el margen: qué cuesta una falsa alarma y qué cuesta un aviso",
    "perdido con este KPI, y por qué este margen equilibra los dos.",
)
# Las constantes de cada pieza, como en su esqueleto: el comprobador juzga con estas, no con las
# del módulo (una pieza que cambia la suya da FALLA: «no cambies …»).
CONSTANTES: dict[str, dict[str, object]] = {"alerta": {"MAX_PROPORCION": 0.2}}
# Lo más que puede tardar cada pieza con los datos del almacén (a escala 1): alerta, el historial
# y la fatiga de cada regla propia; accion, todos los planes de prueba; impacto, la evaluación de
# A1 (la referencia tarda una fracción).
TIEMPO_MAX_S = {"alerta": 60.0, "accion": 60.0, "impacto": 120.0}
TOLERANCIA = 1e-9
# Las reglas con las que se comprueba el historial (P5: sus saltos, mes a mes, son los de make
# alertas MES=…) y la acción de la que salen los disparos de prueba.
REGLAS_HISTORIAL = ("AL1", "AL2")
REGLA_HOTEL, REGLA_CADENA = "AL1", "AL2"
ACCION_IMPACTO = "A1"
ALERTA_REF = 1  # la de los disparos de prueba (no se registra en ningún sitio)
# Coincidencias de calendario de la tabla de solapes del capítulo 20 (@tbl-solapes): para A1, A2
# y A6, las otras acciones en marcha en algún día de su ventana evaluada o de la misma ventana un
# año antes, según los campos públicos de atlantida.yml. Solo calendario: ningún efecto ni
# diagnóstico. Las vigila test_solapes_cap20_igual_que_el_libro.
SOLAPES_CAP20 = {"A1": ("A2",), "A2": ("A1",), "A6": ("A1",)}
ANCHO = max(len(p) for p in PIEZAS)
MAX_ERROR = 300
CLON_ACCION = "platform/accion"
SIN_ALMACEN = "el almacén no responde: make -C platform up"
SIN_MARTS = "el almacén aún no tiene los marts: make -C platform pipeline"
# La clave de bi_reader la fija el primer arranque del almacén (platform/db/dwh/01-roles.sh).
SIN_CLAVE = (
    "el almacén rechaza la clave de bi_reader: pon en BI_READER_PASSWORD de platform/.env la "
    "clave con la que se creó el almacén (la fija su primer arranque) y vuelve a comprobar"
)
SIN_PRACTICAS = "crea tu PMS de prácticas: make -C platform pms-practicas"
SIN_PMS = "el PMS no responde: make -C platform up"
# Los marts que leen las comprobaciones vivas (si falta alguno, make pipeline).
MARTS = (
    "marts_kpi.kpi_periodo",
    "marts_kpi.kpi_metricas_base",
    "marts_marketing.mkt_valor_huesped",
    "marts_kpi.kpi_aportaciones",
    "marts_core.dim_hotel_actual",
)

_NOMBRE_SECRETO = re.compile(r"PASSWORD|(^|_)(TOKEN|SECRET|SAL|KEY)(_|$)", re.IGNORECASE)


# --- Lo común: secretos, ejecutar las pruebas y resumir -----------------------------------------


def _limpio(texto: str, env: Mapping[str, str] | None = None) -> str:
    """Sustituye por *** los valores secretos del entorno (claves, tokens, contraseñas, la sal) y
    sus formas codificadas para URL (como atlantida_el.secretos.enmascarar)."""
    formas: set[str] = set()
    for nombre, valor in (os.environ if env is None else env).items():
        if len(valor) >= 4 and _NOMBRE_SECRETO.search(nombre):
            formas |= {valor, quote(valor, safe=""), quote(valor), quote_plus(valor)}
    for forma in sorted(formas, key=len, reverse=True):
        texto = texto.replace(forma, "***")
    return texto


def _ubicacion(tb, preferidas: tuple[Path, ...] = (), funcion: str | None = None) -> str:
    """«fichero:línea» de la traza: la línea de la función «funcion» (la prueba) si está en ella;
    si no, el marco más profundo que está en una de las rutas preferidas o, si no hay ninguno, el
    último."""
    marcos = traceback.extract_tb(tb)
    if not marcos:
        return ""
    elegido = marcos[-1]
    propios = [m for m in marcos if m.name == funcion] if funcion else []
    for m in propios or reversed(marcos):
        ruta = Path(m.filename).resolve()
        if any(ruta.is_relative_to(p) for p in preferidas):
            elegido = m
            break
    return f"{Path(elegido.filename).name}:{elegido.lineno}"


def _resumen(exc: BaseException, donde: str = "") -> str:
    lineas = str(exc).strip().splitlines()
    texto = type(exc).__name__ + (f": {lineas[0]}" if lineas else "")
    if len(texto) > MAX_ERROR:
        texto = texto[: MAX_ERROR - 1] + "…"
    return texto + (f" ({donde})" if donde else "")


def _en_la_pieza(tb, pieza: Path | None) -> str:
    """«fichero:línea, función» del último marco de la traza que está en el fichero de la pieza
    (donde hay que arreglar), o "" si la excepción no pasa por él."""
    if pieza is None:
        return ""
    suyos = [m for m in traceback.extract_tb(tb) if Path(m.filename).resolve() == pieza]
    return f"{pieza.name}:{suyos[-1].lineno}, {suyos[-1].name}" if suyos else ""


def ejecutar(
    modulo: ModuleType, prefijos: tuple[str, ...], pieza: Path | None = None
) -> dict[str, str | None]:
    """Ejecuta cada función test_<prefijo>_… del módulo, en orden: su nombre → None si pasa, o su
    error resumido (tipo, primera línea del mensaje y dónde) si falla. Dónde: la línea y la
    función del fichero de la pieza («pieza») si la excepción sale de él; si no, la de la
    prueba."""
    pruebas = Path(modulo.__file__).resolve() if getattr(modulo, "__file__", None) else None
    pieza = pieza.resolve() if pieza is not None else None
    resultados: dict[str, str | None] = {}
    for nombre, funcion in vars(modulo).items():
        if not callable(funcion) or not any(nombre.startswith(f"test_{p}_") for p in prefijos):
            continue
        try:
            funcion()
        except Exception as exc:  # una prueba que falla no para las demás
            preferidas = (pruebas,) if pruebas else ()
            donde = _en_la_pieza(exc.__traceback__, pieza) or _ubicacion(
                exc.__traceback__, preferidas, nombre
            )
            resultados[nombre] = _resumen(exc, donde)
        else:
            resultados[nombre] = None
    return resultados


def veredicto(problemas: Sequence[str], vacio: str) -> str:
    """ "OK", "sin completar" (si el único problema es «vacio») o "FALLA: N cosas que arreglar"."""
    if not problemas:
        return "OK"
    if list(problemas) == [vacio]:
        return "sin completar"
    n = len(problemas)
    return f"FALLA: {n} cosa{'s' if n != 1 else ''} que arreglar"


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
    spec = importlib.util.spec_from_file_location("test_piezas_l11", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _ruta_pruebas(accion: Path, indicada: Path | None) -> Path | None:
    """Las pruebas de las piezas: las indicadas, las de platform/accion/tests (edición del
    alumnado) o las de junto a este fichero (esqueletos/, en el repositorio del profesor)."""
    candidatas = [indicada] if indicada else [
        accion / "tests" / PRUEBAS,
        Path(__file__).resolve().parent / "esqueletos" / PRUEBAS,
    ]  # fmt: skip
    return next((c for c in candidatas if c.is_file()), None)


def _ruta_en_el_clon(ruta: str, accion: Path) -> str:
    """La ruta tal como la ves en tu clon (platform/accion/…), si es del código montado."""
    try:
        return f"{CLON_ACCION}/" + Path(ruta).resolve().relative_to(accion.resolve()).as_posix()
    except ValueError:
        return Path(ruta).name


def _no_carga(exc: BaseException, accion: Path) -> str:
    if isinstance(exc, SyntaxError) and exc.filename:
        donde = f"{_ruta_en_el_clon(exc.filename, accion)}:{exc.lineno}"
        return f"no carga: {type(exc).__name__}: {exc.msg} ({donde})"
    marcos = traceback.extract_tb(exc.__traceback__)
    propios = [m for m in marcos if Path(m.filename).resolve().is_relative_to(accion.resolve())]
    m = (propios or marcos or [None])[-1]
    donde = f"{_ruta_en_el_clon(m.filename, accion)}:{m.lineno}" if m else "?"
    return f"no carga: {_resumen(exc)} ({donde})"


def _fichero_roto(linea: str) -> str | None:
    """El fichero del clon que no carga, de la línea de _no_carga («(<ruta>:<línea>)»): el que
    hay que arreglar, que puede no ser el de la pieza comprobada (sus pruebas importan las tres).
    None si no es un fichero del clon."""
    m = re.search(rf"\(({re.escape(CLON_ACCION)}/[^\s:()]+)(?::\d+)?\)", linea)
    return m.group(1) if m else None


def _hueco_abierto(funcion: ast.AST) -> bool:
    """Si la función aún lanza el error del hueco: NotImplementedError("completa …") o un
    NotImplementedError sin mensaje (raise NotImplementedError, o con paréntesis)."""
    for nodo in ast.walk(funcion):
        if not isinstance(nodo, ast.Raise):
            continue
        if isinstance(nodo.exc, ast.Name) and nodo.exc.id == "NotImplementedError":
            return True
        if isinstance(nodo.exc, ast.Call):
            llamada = nodo.exc
            if isinstance(llamada.func, ast.Name) and llamada.func.id == "NotImplementedError":
                if not llamada.args:
                    return True
                if isinstance(llamada.args[0], ast.Constant) and str(
                    llamada.args[0].value
                ).startswith("completa "):
                    return True
    return False


def marcas_pendientes(fichero: Path, accion: Path) -> list[str]:
    """Una línea por cada marca «# COMPLETA:» del fichero: la ruta en el clon, la línea de la marca
    y la función que la contiene. Si esa función ya no lanza el error del hueco, dice que la marca
    sobra; si no, qué función completar."""
    texto = fichero.read_text(encoding="utf-8")
    ruta = _ruta_en_el_clon(str(fichero), accion)
    try:
        funciones = [
            n
            for n in ast.walk(ast.parse(texto))
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        ]
    except SyntaxError:
        funciones = []
    lineas = []
    for n, linea in enumerate(texto.splitlines(), 1):
        if MARCA not in linea:
            continue
        dentro = [f for f in funciones if f.lineno <= n <= (f.end_lineno or f.lineno)]
        funcion = max(dentro, key=lambda f: f.lineno) if dentro else None
        if funcion is None:
            lineas.append(f"{ruta}, línea {n}: queda la marca «{MARCA}»: bórrala si ya está hecho")
        elif _hueco_abierto(funcion):
            lineas.append(f"{ruta}, línea {n}: completa {funcion.name} (y borra su marca)")
        else:
            lineas.append(
                f"{ruta}, línea {n}: queda la marca «{MARCA}» en {funcion.name}, que ya no lanza "
                "el error del hueco: bórrala si la terminaste"
            )
    return lineas


# --- Tus reglas propias (alertas_propias.yml), sin almacén ---------------------------------------


def _propias_en_el_clon() -> str:
    return f"{CLON_ACCION}/{PROPIAS}"


def falta_propias() -> str:
    return (
        f"{_propias_en_el_clon()}: no existe: copia la plantilla {PLANTILLA} en {CLON_ACCION}/ y "
        "completa su regla"
    )


def _sin_completar_propias(linea: str) -> bool:
    """Si la línea solo dice que alertas_propias.yml aún no está hecho (falta o lleva COMPLETA)."""
    return linea == falta_propias() or linea.endswith(f"sin completar: sustituye {MARCA_PROPIAS}")


def _normal(linea: str) -> str:
    """Una línea de comentario sin la marca de la plantilla ni espacios de más."""
    return " ".join(linea.replace(f"({MARCA_PROPIAS})", "").split()).replace(" :", ":")


def _justificadas(texto: str) -> list[int]:
    """Los índices de las reglas de alertas sin un comentario de justificación encima (las líneas
    de comentario justo antes de la regla, sin la marca ni las líneas de la plantilla)."""
    import yaml

    raiz = yaml.compose(texto)
    if not isinstance(raiz, yaml.MappingNode):
        return []
    reglas = next(
        (v for k, v in raiz.value if isinstance(k, yaml.ScalarNode) and k.value == "alertas"), None
    )
    if not isinstance(reglas, yaml.SequenceNode):
        return []
    lineas = texto.splitlines()
    de_la_plantilla = {_normal(x) for x in JUSTIFICACION_PLANTILLA}
    sin = []
    for i, regla in enumerate(reglas.value):
        n = regla.start_mark.line - 1  # la línea anterior a la de la regla (índice de 0)
        comentario = []
        while n >= 0 and lineas[n].strip().startswith("#"):
            x = lineas[n].strip().lstrip("#").strip()
            if _normal(x) not in de_la_plantilla:
                comentario.append(x)
            n -= 1
        texto_comentario = " ".join(comentario)
        if len(texto_comentario) < 20 or MARCA_PROPIAS in texto_comentario:
            sin.append(i)
    return sin


def propias_validas(ruta: Path) -> list[str]:
    """Los problemas de tu alertas_propias.yml (vacía si está bien): que exista, que sus reglas
    carguen con propias.cargar_reglas de tu clon (con el fichero y la clave de cada problema) y
    que cada regla lleve encima un comentario que justifique su margen."""
    if not ruta.is_file():
        return [falta_propias()]
    from atlantida_accion import propias
    from atlantida_def import cargar_definicion

    d = cargar_definicion()
    unida, problemas = propias.cargar_reglas(d, ruta=ruta)
    if problemas:
        return [_propias_en_el_clon() + p.removeprefix(propias.FICHERO) for p in problemas]
    if len(unida.alertas) == len(d.alertas):
        return [
            f"{_propias_en_el_clon()}: alertas: está vacío: escribe al menos una regla (copia la "
            f"de {PLANTILLA} y completa sus valores)"
        ]
    try:
        sin = _justificadas(ruta.read_text(encoding="utf-8"))
    except Exception:  # cargar_reglas ya lo ha leído: no debería pasar
        sin = []
    return [
        f"{_propias_en_el_clon()}: alertas[{i}]: justifica el margen en un comentario encima de "
        "la regla (qué cuesta una falsa alarma y qué cuesta un aviso perdido)"
        for i in sin
    ]


# --- Sin almacén: las marcas y las pruebas de la pieza -------------------------------------------


def _modulo(pieza: str) -> str:
    return f"atlantida_accion.{MODULOS[pieza].removesuffix('.py')}"


def comprobar_codigo(
    pieza: str, accion: Path, indicada: Path | None = None
) -> tuple[str, list[str]]:
    """(veredicto, líneas): las que explican por qué no está en OK, o los AVISO."""
    pruebas = _ruta_pruebas(accion, indicada)
    if pruebas is None:
        return "FALLA: sin pruebas", [f"No encuentro las pruebas de las piezas ({PRUEBAS})."]
    warnings.filterwarnings("ignore")  # los avisos de las bibliotecas no son del laboratorio
    try:
        modulo = importlib.import_module(_modulo(pieza))
    except Exception as exc:
        return "FALLA: no carga (el fichero y la línea, abajo)", [_no_carga(exc, accion)]
    fichero = Path(modulo.__file__).resolve()
    avisos = []
    if not fichero.is_relative_to(accion.resolve()):
        avisos.append(f"AVISO: el código comprobado no es el de tu clon ({fichero.name}).")
    propias = propias_validas(accion / PROPIAS) if pieza == "alerta" else []
    if MARCA in fichero.read_text(encoding="utf-8"):
        pendientes = [p for p in propias if _sin_completar_propias(p)]
        return "sin completar", marcas_pendientes(fichero, accion) + pendientes + avisos
    if cambiadas := [
        n for n, v in CONSTANTES.get(pieza, {}).items() if getattr(modulo, n, None) != v
    ]:
        return "FALLA: constantes cambiadas", [
            f"no cambies {n}: déjala como en el esqueleto (el comprobador juzga con ese valor)"
            for n in cambiadas
        ]
    try:
        modulo_pruebas = _cargar_pruebas(pruebas)
    except Exception as exc:
        donde = _no_carga(exc, accion).removeprefix("no carga: ")
        return "FALLA: las pruebas no cargan", [
            f"Las pruebas ({PRUEBAS}) no cargan: {donde} (importan las tres piezas: arregla ese "
            "fichero)"
        ]
    resultados = ejecutar(modulo_pruebas, PREFIJOS[pieza], fichero)
    ((_, v),) = resumir(resultados, {pieza: False})
    if v.startswith("FALLA"):
        return v, [f"{n}: {e}" for n, e in resultados.items() if e]
    if propias:
        if all(_sin_completar_propias(p) for p in propias):
            return "sin completar", propias + avisos
        return veredicto(propias, ""), propias + avisos
    return v, avisos


# --- Con el almacén: la pieza con los datos de la plataforma -------------------------------------


class AlmacenNoDisponible(Exception):
    """El almacén no responde o no tiene los marts (el mensaje es la línea que se imprime)."""


class SinPracticas(Exception):
    """El PMS de prácticas no existe, no lleva su marca o no responde (el mensaje es la línea)."""


class FallaLaPieza(Exception):
    """Una función de la pieza lanza con los datos del almacén."""

    def __init__(self, funcion: str, exc: BaseException):
        super().__init__(funcion)
        self.funcion, self.exc = funcion, exc


def _llamar(modulo: ModuleType, funcion: str, *args):
    try:
        return getattr(modulo, funcion)(*args)
    except Exception as exc:  # el tipo y el sitio, nunca el mensaje (podría llevar un valor)
        raise FallaLaPieza(funcion, exc) from exc


@contextlib.contextmanager
def _lineas_de_los_fallos(modulo: ModuleType, nombres: Sequence[str]):
    """Mientras dura, las funciones «nombres» de la pieza guardan la línea de su primer fallo
    (en el fichero de la pieza) antes de relanzarlo: la plataforma lo captura sin traza
    (piezas.llamar) y el comprobador puede decir dónde. Al salir, la pieza queda como estaba."""
    lineas: dict[str, int | None] = {}
    originales = {n: getattr(modulo, n) for n in nombres if callable(getattr(modulo, n, None))}

    def envolver(nombre: str, f):
        @functools.wraps(f)
        def con_registro(*args, **kwargs):
            try:
                return f(*args, **kwargs)
            except Exception as exc:
                if nombre not in lineas:
                    marco = _marco("impacto", exc)
                    lineas[nombre] = marco.lineno if marco else None
                raise

        return con_registro

    for n, f in originales.items():
        setattr(modulo, n, envolver(n, f))
    try:
        yield lineas
    finally:
        for n, f in originales.items():
            setattr(modulo, n, f)


def _en(pieza: str, funcion: str, texto: str, linea: int | None = None) -> str:
    """Un problema de la fase con almacén: la ruta de la pieza en el clon (con la línea, si la
    hay), la función y lo que hay que hacer."""
    ruta = f"{CLON_ACCION}/src/atlantida_accion/{MODULOS[pieza]}" + (f":{linea}" if linea else "")
    return f"{ruta}, {funcion}: {texto}"


def _marco(pieza: str, exc: BaseException):
    """El último marco de la traza que está en el fichero de la pieza (o None)."""
    marcos = traceback.extract_tb(exc.__traceback__)
    suyos = [m for m in marcos if Path(m.filename).name == MODULOS[pieza]]
    return suyos[-1] if suyos else None


def motivo_sin_conexion(exc: BaseException) -> str:
    """La línea fija para un error al conectar con el almacén: la clave de bi_reader rechazada
    (como atlantida_dbt) o el almacén que no responde. Nunca el texto del error."""
    texto = str(exc)
    if "password authentication failed" in texto or "no password supplied" in texto:
        return SIN_CLAVE
    return SIN_ALMACEN


class FuenteAlmacen:
    """Los datos de la plataforma, leídos con las mismas funciones que make alertas, make accion y
    make impacto: el almacén como bi_reader y el PMS de prácticas con el rol del reverse ETL, en
    una transacción de solo lectura (reverse_etl.leer_contexto)."""

    def __init__(self, env: Mapping[str, str] = os.environ):
        from atlantida_accion import conexiones

        self.env = env
        self.url = conexiones.url_lector(env)

    def comprobar(self) -> None:
        import psycopg

        try:
            c = psycopg.connect(self.url, connect_timeout=5)
        except psycopg.OperationalError as exc:
            raise AlmacenNoDisponible(motivo_sin_conexion(exc)) from None
        with c:
            faltan = [
                t for t in MARTS if c.execute("select to_regclass(%s)", (t,)).fetchone()[0] is None
            ]
        if faltan:
            raise AlmacenNoDisponible(SIN_MARTS)

    def kpis(self, metricas: list[str]):
        from atlantida_accion import alertas

        kpis, muestras, _ = alertas.leer(self.url, self.env, metricas)
        return kpis, muestras

    def contexto(self):
        from atlantida_accion import conexiones, reverse_etl
        from atlantida_accion.errores import ErrorAccion, ReverseEtlNoDisponible, SinRolReverse
        from atlantida_el.errores import SinConexion

        try:
            return reverse_etl.leer_contexto(conexiones.url_pms_reverse(self.env), self.env)
        except (ReverseEtlNoDisponible, SinRolReverse):
            raise SinPracticas(SIN_PRACTICAS) from None
        except SinConexion:
            raise SinPracticas(SIN_PMS) from None
        except ErrorAccion as exc:  # un nombre de PMS de prácticas no válido: dice cuál cambiar
            raise SinPracticas(str(exc)) from None

    def candidatos(self):
        from atlantida_accion import reverse_etl

        return reverse_etl.candidatos(self.url, self.env)

    def lector(self):
        from atlantida_accion import impacto

        return impacto.LectorDwh(self.url, self.env)


def _definicion():
    from atlantida_def import cargar_definicion

    return cargar_definicion()


def _numero(v) -> float | None:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _cerca(a, b, tolerancia: float = 1e-6) -> bool:
    a, b = _numero(a), _numero(b)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tolerancia * max(1.0, abs(a), abs(b))


def _verdad(x) -> bool:
    """Un booleano de un DataFrame (bool, numpy.bool_ o nulo: falso)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return False
    try:
        return bool(x)
    except (TypeError, ValueError):  # pd.NA
        return False


def _ignorar_muestra(env: Mapping[str, str]) -> bool:
    return (env.get("ALERTAS_SIN_MUESTRA_MINIMA") or "").strip() == "1"


def _del_kpi(regla, kpis):
    """Las filas de kpi_periodo del KPI y el periodo de la regla."""
    return kpis.loc[(kpis["kpi"] == regla.kpi) & (kpis["tipo_periodo"] == regla.periodo)]


def _cerrados(regla, kpis) -> list[str]:
    filas = _del_kpi(regla, kpis)
    return sorted({p for p, c in zip(filas.periodo_id, filas.completo, strict=True) if _verdad(c)})


def vivo_alerta(d, kpis, muestras, env: Mapping[str, str] = os.environ) -> list[str]:
    """P5: las filas que saltan en el historial de AL1 y de AL2 son, mes a mes, los disparos de
    make alertas MES=<mes> (ámbito, mes, valor y umbral), y no hay otras; el historial y la fatiga
    de cada regla propia («d» es la definición unida) terminan sin error a tiempo. Nunca una
    alerta, su recuento ni su contexto."""
    import pandas as pd
    from atlantida_accion import alertas

    f = importlib.import_module(_modulo("alerta"))
    ignorar = _ignorar_muestra(env)
    vacias = pd.DataFrame(columns=["fecha", "ambito", "kpi", "metodo", "es_anomalia"])
    columnas = ["ambito", "periodo_id", "valor", "referencia", "umbral", "muestra_ok", "salta"]
    problemas = []
    por_id = {a.id: a for a in d.alertas}
    for regla_id in REGLAS_HISTORIAL:
        regla = por_id[regla_id]
        h = _llamar(f, "historial", regla, kpis, muestras, ignorar)
        if not isinstance(h, pd.DataFrame) or list(h.columns)[: len(columnas)] != columnas:
            return [
                _en("alerta", "historial", "devuelve un DataFrame con las columnas de COLUMNAS")
            ]
        cerrados = _cerrados(regla, kpis)
        sola = d.model_copy(update={"alertas": [regla]})
        esperados = {}
        for mes in cerrados:
            for x in alertas.evaluar(sola, kpis, vacias, muestras, ignorar, mes=mes):
                esperados[(x.ambito, x.periodo_id)] = (x.valor, x.umbral)
        saltan = {
            (str(r.ambito), str(r.periodo_id)): (r.valor, r.umbral)
            for r in h.itertuples()
            if _verdad(r.salta)
        }
        ambitos = set(alertas._de_ambito(_del_kpi(regla, kpis), "ambito", regla.ambito).ambito)
        filas = {(str(r.ambito), str(r.periodo_id)) for r in h.itertuples()}
        if not filas <= {(a, m) for a in ambitos for m in cerrados}:
            problemas.append(
                _en(
                    "alerta",
                    "historial",
                    f"da filas que no son de un ámbito de {regla_id} o de un mes cerrado: usa "
                    "solo los meses con completo verdadero y los ámbitos de la regla",
                )
            )
        iguales = set(saltan) == set(esperados) and all(
            _cerca(saltan[k][0], esperados[k][0]) and _cerca(saltan[k][1], esperados[k][1])
            for k in saltan
        )
        if not iguales:
            problemas.append(
                _en(
                    "alerta",
                    "historial",
                    f"las filas que saltan en el historial de {regla_id} deben ser, mes a mes, "
                    "los disparos de make alertas MES=<mes> (mismo ámbito, mes, valor y umbral) "
                    "y ninguna otra: decide si salta con dispara, como alertas.evaluar",
                )
            )
        fa = _llamar(f, "fatiga", h)
        if getattr(fa, "aviso", "x") not in (None, "nunca salta", "salta demasiado"):
            problemas.append(
                _en("alerta", "fatiga", "el aviso es None, «nunca salta» o «salta demasiado»")
            )
        elif getattr(fa, "saltos", None) != len(saltan):
            problemas.append(
                _en("alerta", "fatiga", "saltos cuenta las filas del historial que saltan")
            )
    oficiales = {a.id for a in _definicion().alertas}
    for regla in [a for a in d.alertas if a.id not in oficiales]:
        inicio = time.perf_counter()
        h = _llamar(f, "historial", regla, kpis, muestras, ignorar)
        _llamar(f, "fatiga", h)
        if time.perf_counter() - inicio > TIEMPO_MAX_S["alerta"]:
            problemas.append(
                _en(
                    "alerta",
                    "historial",
                    f"el historial y la fatiga de tu regla {regla.id} deben terminar en menos de "
                    f"{TIEMPO_MAX_S['alerta']:.0f} s: recorre cada ámbito y mes una sola vez",
                )
            )
    return problemas


def _disparo(d, regla_id: str, ambito: str, mes: str):
    from atlantida_accion.alertas import Disparo

    a = next(x for x in d.alertas if x.id == regla_id)
    return Disparo(a.id, a.kpi, ambito, mes, None, None, a.accion, a.destinatario)


def _planificar(modulo: ModuleType, d, x, ctx, cand, alerta_ref: int | None = ALERTA_REF):
    """El plan de la pieza con copias (como reverse_etl.planificar): si las cambia, la guarda
    sigue juzgando con los originales. El disparo de ejercicio va sin alerta (alerta_ref None)."""
    return _llamar(
        modulo,
        "planificar",
        d.model_copy(deep=True),
        x,
        alerta_ref,
        copy.deepcopy(ctx),
        cand.copy(deep=True),
    )


def _ejercicio_en_la_evaluacion(modulo: ModuleType, d, ctx, cand) -> list[str]:
    """La protección de los controles, ejercida aunque el reloj del PMS de prácticas ya haya
    pasado el corte de A1 (experto I3): el disparo de ejercicio planificado por la pieza con el
    reloj en el primer día de la evaluación de A1 pasa la guarda de la referencia y ninguna fila
    toca un hotel de control con su evaluación abierta ese día. Nada se escribe; el mensaje no da
    fechas, recuentos ni la lista de controles."""
    from atlantida_accion import ciclo, reverse_etl

    a1 = next(a for a in d.acciones if a.id == reverse_etl.ACCION_EJERCICIO)
    dia = a1.evaluacion.desde
    protegidos = reverse_etl.controles_protegidos(d, a1, dia)
    if not protegidos:
        return []
    instante = ctx.instante + (dia - ctx.hoy)
    otro = dataclasses.replace(ctx, hoy=dia, instante=instante)
    x = ciclo.disparo_de_ejercicio(d, otro)
    plan = _planificar(modulo, d, x, otro, cand, None)
    texto = (
        f"con el reloj dentro de la evaluación de {a1.id}, el disparo de ejercicio no toca ningún "
        "hotel de control"
    )
    tope = reverse_etl._tope(None, {})
    guarda = [
        g
        for g in reverse_etl.validar_plan(d, x, None, plan, otro, cand, tope)
        if g != reverse_etl.TOPE_SUPERADO
    ]
    if guarda:
        return [f"{texto}: la guarda rechaza el plan: {g}" for g in guarda]
    ids = {otro.hoteles[c] for c in protegidos if c in otro.hoteles}
    if any(f.clave.get("hotel_id") in ids for f in plan.filas):
        return [f"{texto} (README de platform/accion, apartado 3)"]
    return []


def vivo_accion(d, ctx, cand) -> list[str]:
    """Con el contexto de tu PMS de prácticas y los candidatos del almacén, para un disparo de
    prueba de AL1 en cada hotel y uno de AL2 en la cadena: el plan pasa la guarda de la
    referencia (validar_plan), es idempotente y está completo según el README (apartado 3). Nunca
    un hotel, un huésped ni una cifra."""
    from atlantida_accion import reverse_etl

    p = importlib.import_module(_modulo("accion"))
    mes = f"{ctx.hoy:%Y-%m}"
    disparos = [_disparo(d, REGLA_HOTEL, codigo, mes) for codigo in sorted(ctx.hoteles)]
    disparos.append(_disparo(d, REGLA_CADENA, "CADENA", mes))
    acciones = {a.id: a for a in d.acciones}
    tope = reverse_etl._tope(None, {})
    problemas: list[str] = []

    def mal(texto: str) -> None:
        linea = _en("accion", "planificar", texto)
        if linea not in problemas:
            problemas.append(linea)

    inicio = time.perf_counter()
    for x in disparos:
        accion = acciones[x.accion_id]
        regla = accion.regla_pms
        plan = _planificar(p, d, x, ctx, cand)
        # El tope no es de la guarda del ciclo: lo aplica aplicar (LoteDemasiadoGrande), como en
        # reverse_etl.rechazar_si_no_vale.
        guarda = [
            g
            for g in reverse_etl.validar_plan(d, x, ALERTA_REF, plan, ctx, cand, tope)
            if g != reverse_etl.TOPE_SUPERADO
        ]
        for g in guarda:
            mal(f"la guarda rechaza el plan de un disparo de prueba de {x.alerta_id}: {g}")
        if guarda:
            continue
        nuevas = {
            tuple(f.clave[k] for k in reverse_etl.CLAVES_PLAN[regla.tabla]) for f in plan.filas
        }
        if regla.tabla != "guest_flag":  # rate_restriction
            protegidos = reverse_etl.controles_protegidos(d, accion, ctx.hoy)
            if x.ambito != "CADENA" and x.ambito not in protegidos:
                h = ctx.hoteles[x.ambito]
                faltan = [
                    c for c in ctx.canales_ota if (h, c, regla.valor) not in ctx.reglas_vigentes
                ]
                if len(plan.filas) != len(faltan):
                    mal(
                        f"el plan de {x.alerta_id} en un hotel sin control abierto lleva una fila "
                        "por canal OTA en que la regla aún no está vigente, ni más ni menos "
                        "(README de platform/accion, apartado 3)"
                    )
            ya = {(f.clave["hotel_id"], f.clave["channel_id"], f.clave["rule"]) for f in plan.filas}
            otro = dataclasses.replace(ctx, reglas_vigentes=set(ctx.reglas_vigentes) | ya)
        else:
            marcados = {g for g, flag in ctx.marcados if flag == regla.valor}
            esperados = {
                int(g)
                for g, alto, grupo, vip in zip(
                    cand.huesped_id, cand.es_alto_valor, cand.grupo, cand.ya_vip, strict=True
                )
                if _verdad(alto)
                and grupo == "tratamiento"
                and not _verdad(vip)
                and int(g) not in marcados
            }
            if {k[0] for k in nuevas} != esperados:
                mal(
                    f"el plan de {x.alerta_id} marca a cada candidato de alto valor del grupo de "
                    "tratamiento que aún no es VIP ni está marcado en el PMS (README de "
                    "platform/accion, apartado 3)"
                )
            ya = {(f.clave["guest_id"], f.clave["flag"]) for f in plan.filas}
            otro = dataclasses.replace(ctx, marcados=set(ctx.marcados) | ya)
        segundo = _planificar(p, d, x, otro, cand)
        if not isinstance(getattr(segundo, "filas", None), list) or segundo.filas:
            mal(
                f"planificar no es idempotente: con las filas del plan de {x.alerta_id} ya en el "
                "PMS, el segundo plan sale vacío (omite lo que ya está vigente o marcado)"
            )
    for g in _ejercicio_en_la_evaluacion(p, d, ctx, cand):
        mal(g)
    if time.perf_counter() - inicio > TIEMPO_MAX_S["accion"]:
        mal(
            f"los planes de prueba deben salir en menos de {TIEMPO_MAX_S['accion']:.0f} s: "
            "recorre los candidatos y los canales una sola vez"
        )
    return problemas


def _tramos(a) -> list[tuple]:
    from atlantida_accion import impacto

    ev = a.evaluacion
    v = impacto.Ventana(ev.desde, ev.hasta, ev.corte, ev.reservas_desde)
    return [impacto._extension(v), impacto._extension(impacto.desplazar(v, 1))]


CASOS_ESQUELETO = (
    # (tipo, ap, dp, ac, dc, antes y después, diferencias en diferencias): el ejemplo público del
    # esqueleto (Huerta Común), no un dato de Atlántida.
    ("variacion_absoluta", 100.0, 120.0, 100.0, 110.0, 20.0, 10.0),
    ("variacion_absoluta", 100.0, 120.0, 50.0, 55.0, 20.0, 15.0),
    ("variacion_relativa", 100.0, 120.0, 50.0, 55.0, 0.2, 1.2 / 1.1 - 1),
)
"""Los casos con los que el comprobador fija la fórmula de estimar (experto I4): las identidades
no distinguen (dp − ap) − (dc − ac) de (dp − dc) + (ap − ac)."""


def _casos_del_esqueleto(c: ModuleType, metodo_did: str, metodo_ad: str) -> list[str]:
    """estimar da el resultado del ejemplo del esqueleto en antes y después y en diferencias en
    diferencias, absoluto y relativo. Una línea por método y tipo que falla, con la fórmula y sin
    cifras (el ejemplo está en el comentario de estimar)."""
    rotas: list[str] = []

    def mal(texto: str) -> None:
        if texto not in rotas:
            rotas.append(texto)

    for tipo, ap, dp, ac, dc, ad, did in CASOS_ESQUELETO:
        absoluta = tipo == "variacion_absoluta"
        if not _cerca(_numero(_llamar(c, "estimar", metodo_ad, tipo, ap, dp)), ad, 1e-9):
            mal(
                f"con el ejemplo del esqueleto (en el comentario de estimar), antes y después en "
                f"{tipo} da " + ("dp − ap" if absoluta else "dp / ap − 1")
            )
        if not _cerca(_numero(_llamar(c, "estimar", metodo_did, tipo, ap, dp, ac, dc)), did, 1e-9):
            mal(
                f"con el ejemplo del esqueleto (en el comentario de estimar), diferencias en "
                f"diferencias en {tipo} da "
                + ("(dp − ap) − (dc − ac)" if absoluta else "(dp / ap) / (dc / ac) − 1")
            )
    return rotas


def _identidades(c: ModuleType, metodo_did: str, metodo_ad: str, tipo: str, ap, dp) -> list[str]:
    """Las identidades del método que estimar cumple con los valores ap y dp de una fila de A1:
    reglas que no dependen de la solución. Una línea por identidad rota."""
    rotas = []
    ap, dp = _numero(ap), _numero(dp)
    if dp is not None and not _cerca(_llamar(c, "estimar", metodo_ad, "umbral", ap, dp), dp):
        rotas.append("con tipo umbral, estimar da el nivel después (dp)")
    if ap is None or dp is None:
        return rotas
    if _llamar(c, "estimar", metodo_ad, tipo, None, dp) is not None:
        rotas.append("sin el valor de antes, estimar da None")
    if _llamar(c, "estimar", metodo_did, tipo, ap, dp, None, dp) is not None:
        rotas.append("en diferencias en diferencias sin el control, estimar da None")
    relativa = tipo == "variacion_relativa"
    if relativa and (ap == 0 or dp == 0):
        return rotas
    if not _cerca(_llamar(c, "estimar", metodo_did, tipo, ap, dp, ap, dp), 0.0, 1e-9):
        rotas.append("en diferencias en diferencias, con el control igual al piloto, estimar da 0")
    if not _cerca(_llamar(c, "estimar", metodo_ad, tipo, ap, ap), 0.0, 1e-9):
        rotas.append("en antes y después, sin cambio (dp igual a ap), estimar da 0")
    x = _numero(_llamar(c, "estimar", metodo_ad, tipo, ap, dp))
    signo = (dp > ap) - (dp < ap)
    if relativa and ap < 0:
        signo = -signo
    if x is None or (x > TOLERANCIA) - (x < -TOLERANCIA) != signo:
        rotas.append("en antes y después, estimar tiene el signo de dp − ap (sube si dp > ap)")
    return rotas


def vivo_impacto(d, lector) -> list[str]:
    """La evaluación de A1 con los datos del almacén (como make impacto) termina a tiempo y sin
    quedar sin evaluar por la pieza; estimar cumple las identidades del método con sus valores;
    los solapes de A1, A2 y A6 contienen las coincidencias de la tabla de solapes del capítulo 20
    y cumplen la regla de los tratamientos; limpia no da por limpia una celda que trata A1. Nunca
    un efecto, una tendencia, un error placebo, un número de placebos, un «cumple» ni un
    «concluyente»."""
    from atlantida_accion import impacto, piezas

    piezas.olvidar()
    c = importlib.import_module(_modulo("impacto"))
    acciones = {a.id: a for a in d.acciones}
    a1 = acciones[ACCION_IMPACTO]
    problemas: list[str] = []
    inicio = time.perf_counter()
    with _lineas_de_los_fallos(c, FUNCIONES["impacto"]) as lineas:
        filas = impacto.evaluar_accion(d, a1, lector)
    if time.perf_counter() - inicio > TIEMPO_MAX_S["impacto"]:
        problemas.append(
            _en(
                "impacto",
                "estimar",
                f"la evaluación de {ACCION_IMPACTO} debe terminar en menos de "
                f"{TIEMPO_MAX_S['impacto']:.0f} s: estimar y solapes no leen datos ni repiten "
                "cálculos",
            )
        )
    por_la_pieza = sorted(
        {
            f.motivo
            for f in filas
            if f.estado == "no_evaluable"
            and (piezas.es_nota(f.motivo) or "pieza impacto" in (f.motivo or ""))
        }
    )
    if por_la_pieza:
        for m in por_la_pieza:
            # La nota de la plataforma remite a l11-comprobar: aquí sobra.
            texto = m.split(": make -C platform l11-comprobar", 1)[0]
            funcion = re.search(r"(?:falló en |sin completar \(|no define la función )(\w+)", texto)
            nombre = funcion.group(1) if funcion else "(make impacto)"
            linea = lineas.get(nombre)
            if linea is None and (n := re.search(r"en la línea (\d+)", texto)):
                linea = int(n.group(1))
            problemas.append(
                _en("impacto", nombre, f"{ACCION_IMPACTO} queda sin evaluar: {texto}", linea)
            )
        return problemas
    for regla in _casos_del_esqueleto(c, impacto.DID, impacto.ANTES_DESPUES):
        problemas.append(_en("impacto", "estimar", regla))
    tipos = {(a1.kpi_exito, "exito"): a1.criterio_exito.tipo} | {
        (g.kpi, "guardarrail"): g.comparacion.tipo for g in a1.guardarrailes
    }
    for f in filas:
        tipo = tipos.get((f.kpi, f.papel))
        if tipo is None:
            continue
        for regla in _identidades(
            c, impacto.DID, impacto.ANTES_DESPUES, tipo, f.antes_piloto, f.despues_piloto
        ):
            texto = f"{regla} (con los valores de {ACCION_IMPACTO})"
            if (linea := _en("impacto", "estimar", texto)) not in problemas:
                problemas.append(linea)
    trat = impacto.tratamientos(d, lector)
    por_accion = {t.accion_id: t for t in trat}
    faltan = mal_lista = propia = 0
    for aid, otras in SOLAPES_CAP20.items():
        a = acciones[aid]
        piloto, control, _ = impacto._grupos(d, a, lector)
        hoteles = list(piloto) + list(control or [])
        resultado = _llamar(c, "solapes", d, a, a.kpi_exito, list(hoteles), list(trat))
        if (
            not isinstance(resultado, tuple)
            or len(resultado) != 2
            or not all(
                isinstance(x, list) and all(isinstance(i, str) for i in x) for x in resultado
            )
        ):
            return [*problemas, _en("impacto", "solapes", "devuelve dos listas de ids de acción")]
        mezclan, tiempo = resultado
        if aid in mezclan or aid in tiempo:
            propia += 1
        if not set(otras) <= set(mezclan) | set(tiempo):
            faltan += 1
        tramos = _tramos(a)
        for lista, mezcla in ((mezclan, True), (tiempo, False)):
            if lista != sorted(lista) or len(set(lista)) != len(lista):
                mal_lista += 1
            for i in lista:
                t = por_accion.get(i)
                if t is None or i == aid:
                    continue
                en_marcha = any(t.en_el_tiempo(de, h) for de, h in tramos)
                toca = any(t.toca(hoteles, de, h, a.kpi_exito) for de, h in tramos)
                if not en_marcha or toca != mezcla:
                    mal_lista += 1
        if set(mezclan) & set(tiempo):
            mal_lista += 1
    if propia:
        problemas.append(
            _en("impacto", "solapes", "nunca pongas en sus solapes la propia acción evaluada")
        )
    if faltan:
        problemas.append(
            _en(
                "impacto",
                "solapes",
                "faltan coincidencias de la tabla de solapes del capítulo 20: mira la ventana "
                "evaluada y la del año anterior, con los días de _extension",
            )
        )
    if mal_lista:
        problemas.append(
            _en(
                "impacto",
                "solapes",
                "cada acción de la primera lista está en marcha en algún tramo y toca a los "
                "hoteles comparados con ese KPI (Tratamiento.toca); las de la segunda, solo en el "
                "tiempo (en_el_tiempo); cada lista, ordenada y sin repetidos",
            )
        )
    ev = a1.evaluacion
    v = impacto.Ventana(ev.desde, ev.hasta, ev.corte, ev.reservas_desde)
    piloto, _, _ = impacto._grupos(d, a1, lector)
    if piloto and _llamar(c, "limpia", list(trat), list(piloto), v, a1.kpi_exito) is not False:
        problemas.append(
            _en(
                "impacto",
                "limpia",
                f"una celda con el piloto de {ACCION_IMPACTO} en su ventana no está limpia: "
                "déjala como en el esqueleto",
            )
        )
    return problemas


def comprobar_vivo(
    pieza: str, d, fuente, accion: Path, env: Mapping[str, str]
) -> tuple[str, list[str]]:
    """(veredicto, problemas) de la pieza con los datos del almacén."""
    try:
        if pieza == "alerta":
            from atlantida_accion import alertas, propias

            unida, problemas = propias.cargar_reglas(d, ruta=accion / PROPIAS)
            if problemas:
                return veredicto(problemas, ""), [
                    _propias_en_el_clon() + x.removeprefix(propias.FICHERO) for x in problemas
                ]
            kpis, muestras = fuente.kpis(alertas.metricas_de_muestra(unida))
            problemas = vivo_alerta(unida, kpis, muestras, env)
        elif pieza == "accion":
            try:
                ctx = fuente.contexto()
            except SinPracticas as exc:
                return veredicto([str(exc)], ""), [str(exc)]
            problemas = vivo_accion(d, ctx, fuente.candidatos())
        else:
            problemas = vivo_impacto(d, fuente.lector())
    except FallaLaPieza as falla:
        marco, tipo = _marco(pieza, falla.exc), type(falla.exc).__name__
        if isinstance(falla.exc, NotImplementedError):
            que = "complétala y borra el raise del hueco"
        else:
            que = "corrígela (sus pruebas no cubren estos datos)"
        texto = f"lanza {tipo} con los datos del almacén: {que}"
        problemas = [_en(pieza, falla.funcion, texto, marco.lineno if marco else None)]
    except AlmacenNoDisponible:
        raise
    except Exception as exc:  # la pieza no se carga o le falta algo que usa la plataforma
        marco = _marco(pieza, exc)
        texto = (
            f"no se puede comprobar con los datos del almacén ({type(exc).__name__}): arregla "
            "ese error y vuelve a comprobar"
        )
        funcion = marco.name if marco else "(sin línea en la pieza)"
        problemas = [_en(pieza, funcion, texto, marco.lineno if marco else None)]
    # Con la marca borrada y las pruebas en verde, nada aquí es «sin completar».
    return veredicto(problemas, ""), problemas


# --- La salida ----------------------------------------------------------------------------------


def _fila(pieza: str, veredicto_: str) -> str:
    return f"  {pieza:<{ANCHO}}  {veredicto_}"


def _imprimir(
    titulo: str, filas: list[tuple[str, str]], detalles: list[tuple[str, list[str], str]]
) -> None:
    print(f"\n{titulo}")
    for p, v in filas:
        print(_limpio(_fila(p, v)))
    for pieza, lineas, encabezado in detalles:
        print(f"\n{encabezado} en {pieza}:")
        for x in lineas:
            print(f"  {_limpio(x)}")


def _vivo(piezas: list[str], accion: Path, fuente=None) -> int:
    env = os.environ
    try:
        fuente = FuenteAlmacen(env) if fuente is None else fuente
        fuente.comprobar()
    except AlmacenNoDisponible as exc:
        print(str(exc))
        return 1
    except Exception as exc:
        print(f"no puedo leer el almacén ({_limpio(_resumen(exc))}): ¿make -C platform up?")
        return 1
    d = _definicion()
    filas, detalles = [], []
    for pieza in piezas:
        print(f"Comprobando {pieza} con los datos del almacén…", flush=True)
        try:
            v, problemas = comprobar_vivo(pieza, d, fuente, accion, env)
        except AlmacenNoDisponible as exc:
            print(str(exc))
            return 1
        filas.append((pieza, v))
        if problemas:
            detalles.append((pieza, problemas, "Qué arreglar"))
    _imprimir("Laboratorio L11, parte guiada, con los datos del almacén:", filas, detalles)
    todo = all(v == "OK" for _, v in filas)
    if not todo:
        print("\nArregla lo que dice cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


def main(argv: list[str] | None = None, fuente=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L11_PIEZA") or None)
    ap.add_argument("--accion", type=Path, default=Path(os.environ.get("L11_ACCION", "/accion")))
    ap.add_argument("--pruebas", type=Path, default=None)
    ap.add_argument("--vivo", action="store_true")
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L11. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    accion = a.accion.resolve()
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    if a.vivo:
        return _vivo(piezas, accion, fuente)
    filas: list[tuple[str, str]] = []
    detalles: list[tuple[str, list[str], str]] = []
    avisos: list[str] = []
    for pieza in piezas:
        print(f"Ejecutando las pruebas de {pieza}…", flush=True)
        v, lineas = comprobar_codigo(pieza, accion, a.pruebas)
        if errores := [x for x in lineas if not x.startswith("AVISO")]:
            if v == "sin completar":
                detalles.append((pieza, errores, "Qué falta"))
            else:  # las pruebas remiten a su línea; el fichero, el de la pieza o el que no carga
                ruta = f"{CLON_ACCION}/src/atlantida_accion/{MODULOS[pieza]}"
                if "no carga" in v:
                    ruta = _fichero_roto(errores[0])
                elif all(x.startswith(_propias_en_el_clon()) for x in errores):
                    ruta = _propias_en_el_clon()
                titulo = f"{pieza} ({ruta})" if ruta else pieza
                detalles.append((titulo, errores, "Por qué falla"))
        avisos += [
            f"AVISO {pieza}: {x.removeprefix('AVISO: ')}" for x in lineas if x.startswith("AVISO")
        ]
        filas.append((pieza, v))
    _imprimir("Laboratorio L11, parte guiada:", filas, detalles)
    if avisos:
        print()
        for x in avisos:
            print(_limpio(x))
    todo = all(v == "OK" for _, v in filas)
    if not todo:
        print("\nArregla lo que dice cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


if __name__ == "__main__":
    sys.exit(main())
