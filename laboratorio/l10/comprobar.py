"""Comprobador de la parte guiada del laboratorio L10 (make -C platform l10-comprobar).

Comprueba las tres piezas que construyes en el laboratorio y resume, por pieza, una línea:

    bala          OK
    sensibilidad  sin completar
    informe       FALLA: test_informe_determinista

Cada pieza es un módulo de platform/viz/dash/src/atlantida_dash/ (la del informe vive en
cautelas.py) y se comprueba en dos fases, en el contenedor de Dash, con platform/viz/dash de tu
clon montado por delante del paquete de la imagen (no hace falta reconstruirla con make dash):

- sin almacén (la orden sin --vivo, que no arranca las bases): «sin completar» si el módulo aún
  tiene alguna marca «# COMPLETA:» (dice el fichero, la línea de cada marca y su función; bórrala
  cuando resuelvas su hueco); el fichero y la línea si el módulo no se puede importar; si no,
  ejecuta las pruebas de la pieza (test_bala_*, test_sensibilidad_* o test_informe_* de
  test_piezas_l10.py), que usan datos sintéticos;
- con el almacén (--vivo; make la ejecuta solo si la primera da OK): la pieza con los datos del
  almacén, leídos como bi_reader con las mismas consultas que la aplicación. bala: una fila por
  criterio principal anual de la cadena, en orden, con su meta y sus tramos coherentes con la
  regla de atlantida_def.logro, y una subfigura por fila; sensibilidad: la banda y la conclusión
  de cada cambio del ADR del deslizador, a tiempo y iguales a lo que da variacion en la rejilla;
  informe: las reglas del párrafo de cautelas (provisionales, KPI sin dato, guardarraíles
  incumplidos, frases de causas y del supuesto, sin vocabulario causal, determinista).

Sale con 0 si todas las piezas comprobadas están en OK y con 1 si no. La salida nombra la pieza,
el fichero, la línea, la función, la prueba y la regla que falla; nunca un valor del almacén
(KPI, metas, tramos, índices), un objetivo, la banda, la conclusión ni el texto del informe, ni
un secreto del entorno.

Uso: python comprobar.py [--pieza PIEZA] [--dash DIR] [--pruebas FICHERO] [--vivo] (PIEZA
también en la variable L10_PIEZA; DIR, la carpeta platform/viz/dash, por omisión /dash, la del
contenedor). Las pruebas son funciones test_<pieza>_… sin fixtures: no hace falta pytest. Lo que
comparte con los comprobadores de otros laboratorios (ejecutar las pruebas y resumir) va copiado
aquí, con sus propias constantes."""

from __future__ import annotations

import argparse
import ast
import importlib
import importlib.util
import os
import re
import sys
import time
import traceback
import warnings
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from urllib.parse import quote, quote_plus

PIEZAS = ("bala", "sensibilidad", "informe")  # en el orden del laboratorio
MODULOS = {"bala": "bala.py", "sensibilidad": "sensibilidad.py", "informe": "cautelas.py"}
# Los huecos de cada pieza (las funciones con «# COMPLETA:» en el esqueleto).
FUNCIONES = {
    "bala": ("filas_bala", "figura_bala"),
    "sensibilidad": ("banda", "conclusion"),
    "informe": ("cautelas",),
}
# Las pruebas de cada pieza, por el prefijo de su nombre (test_<prefijo>_…).
PREFIJOS = {p: (p,) for p in PIEZAS}
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l10.py"
# Lo más que pueden tardar banda y conclusion con los datos del almacén (todos los cambios del
# ADR del deslizador): la referencia tarda una fracción de segundo.
TIEMPO_MAX_S = 10.0
TOLERANCIA = 1e-9  # al comparar con lo que da variacion en la rejilla
# Las constantes de cada pieza, como en su esqueleto: el comprobador juzga con estas, no con las
# del módulo (una pieza que cambia la suya da FALLA: «no cambies …»).
CONSTANTES: dict[str, dict[str, object]] = {
    "bala": {"OPACIDADES": (0.05, 0.28, 0.47)},
    "sensibilidad": {
        "MARGEN": 0.3,
        "PASOS": 11,
        "LIMITES": (-3.0, 0.0),
        "KPI": "revpar",
        "DELTAS_ADR": tuple(d / 100 for d in range(-20, 21)),
        "TOLERANCIA_SIGNO": 1e-6,
    },
    "informe": {
        "TITULO": "Lo que no se puede afirmar todavía",
        "FRASE_CAUSAS": (
            "Este informe no atribuye las variaciones a ninguna causa: medir el efecto de una "
            "acción pide compararla con un grupo de control (capítulo 20)."
        ),
        "FRASE_SUPUESTO": (
            "El what-if usa una elasticidad supuesta, no medida: su pestaña enseña cuánto depende "
            "la conclusión de ese supuesto."
        ),
        "VOCABULARIO_CAUSAL": (
            "debido a",
            "debido al",
            "debida a",
            "debida al",
            "debidos a",
            "debidos al",
            "debidas a",
            "debidas al",
            "gracias a",
            "gracias al",
            "a causa de",
            "a causa del",
            "por culpa de",
            "por culpa del",
            "se debe a",
            "se debe al",
            "se deben a",
            "se deben al",
            "provocó",
            "provocaron",
            "provocado",
            "provocada",
            "provocados",
            "provocadas",
            "causó",
            "causaron",
            "causado",
            "causada",
            "causados",
            "causadas",
            "impulsado por",
            "impulsada por",
            "impulsados por",
            "impulsadas por",
            "porque",
        ),
    },
}
ANCHO = max(len(p) for p in PIEZAS)
MAX_ERROR = 300
CLON_DASH = "platform/viz/dash"
SIN_ALMACEN = "el almacén no responde: make -C platform up"
SIN_MARTS = "el almacén aún no tiene los marts: make -C platform pipeline"
# La clave de bi_reader la fija el primer arranque del almacén (platform/db/dwh/01-roles.sh).
SIN_CLAVE = (
    "el almacén rechaza la clave de bi_reader: pon en BI_READER_PASSWORD de platform/.env la "
    "clave con la que se creó el almacén (la fija su primer arranque) y vuelve a comprobar"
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
    spec = importlib.util.spec_from_file_location("test_piezas_l10", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _ruta_pruebas(dash: Path, indicada: Path | None) -> Path | None:
    """Las pruebas de las piezas: las indicadas, las de platform/viz/dash/tests (edición del
    alumnado) o las de junto a este fichero (esqueletos/, en el repositorio del profesor)."""
    candidatas = [indicada] if indicada else [
        dash / "tests" / PRUEBAS,
        Path(__file__).resolve().parent / "esqueletos" / PRUEBAS,
    ]  # fmt: skip
    return next((c for c in candidatas if c.is_file()), None)


def _ruta_en_el_clon(ruta: str, dash: Path) -> str:
    """La ruta tal como la ves en tu clon (platform/viz/dash/…), si es del código montado."""
    try:
        return f"{CLON_DASH}/" + Path(ruta).resolve().relative_to(dash.resolve()).as_posix()
    except ValueError:
        return Path(ruta).name


def _no_carga(exc: BaseException, dash: Path) -> str:
    if isinstance(exc, SyntaxError) and exc.filename:
        donde = f"{_ruta_en_el_clon(exc.filename, dash)}:{exc.lineno}"
        return f"no carga: {type(exc).__name__}: {exc.msg} ({donde})"
    marcos = traceback.extract_tb(exc.__traceback__)
    propios = [m for m in marcos if Path(m.filename).resolve().is_relative_to(dash.resolve())]
    m = (propios or marcos or [None])[-1]
    donde = f"{_ruta_en_el_clon(m.filename, dash)}:{m.lineno}" if m else "?"
    return f"no carga: {_resumen(exc)} ({donde})"


def _fichero_roto(linea: str) -> str | None:
    """El fichero del clon que no carga, de la línea de _no_carga («(<ruta>:<línea>)»): el que
    hay que arreglar, que puede no ser el de la pieza comprobada (sus pruebas importan las tres).
    None si no es un fichero del clon."""
    m = re.search(rf"\(({re.escape(CLON_DASH)}/[^\s:()]+)(?::\d+)?\)", linea)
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


def marcas_pendientes(fichero: Path, dash: Path) -> list[str]:
    """Una línea por cada marca «# COMPLETA:» del fichero: la ruta en el clon, la línea de la marca
    y la función que la contiene. Si esa función ya no lanza el error del hueco, dice que la marca
    sobra; si no, qué función completar."""
    texto = fichero.read_text(encoding="utf-8")
    ruta = _ruta_en_el_clon(str(fichero), dash)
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


# --- Sin almacén: las marcas y las pruebas de la pieza -------------------------------------------


def _modulo(pieza: str) -> str:
    return f"atlantida_dash.{MODULOS[pieza].removesuffix('.py')}"


def comprobar_codigo(pieza: str, dash: Path, indicada: Path | None = None) -> tuple[str, list[str]]:
    """(veredicto, líneas): las que explican por qué no está en OK, o los AVISO."""
    pruebas = _ruta_pruebas(dash, indicada)
    if pruebas is None:
        return "FALLA: sin pruebas", [f"No encuentro las pruebas de las piezas ({PRUEBAS})."]
    warnings.filterwarnings("ignore")  # los avisos de las bibliotecas no son del laboratorio
    try:
        modulo = importlib.import_module(_modulo(pieza))
    except Exception as exc:
        return "FALLA: no carga (el fichero y la línea, abajo)", [_no_carga(exc, dash)]
    fichero = Path(modulo.__file__).resolve()
    avisos = []
    if not fichero.is_relative_to(dash.resolve()):
        avisos.append(f"AVISO: el código comprobado no es el de tu clon ({fichero.name}).")
    if MARCA in fichero.read_text(encoding="utf-8"):
        return "sin completar", marcas_pendientes(fichero, dash) + avisos
    if cambiadas := [n for n, v in CONSTANTES[pieza].items() if getattr(modulo, n, None) != v]:
        return "FALLA: constantes cambiadas", [
            f"no cambies {n}: déjala como en el esqueleto (el comprobador juzga con ese valor)"
            for n in cambiadas
        ]
    try:
        modulo_pruebas = _cargar_pruebas(pruebas)
    except Exception as exc:
        return "FALLA: las pruebas no cargan", [
            f"Las pruebas ({PRUEBAS}) no cargan: {_no_carga(exc, dash).removeprefix('no carga: ')}"
            " (importan las tres piezas: arregla ese fichero)"
        ]
    resultados = ejecutar(modulo_pruebas, PREFIJOS[pieza], fichero)
    ((_, v),) = resumir(resultados, {pieza: False})
    if v.startswith("FALLA"):
        return v, [f"{n}: {e}" for n, e in resultados.items() if e]
    return v, avisos


# --- Con el almacén: la pieza con los datos de la plataforma -------------------------------------


class AlmacenNoDisponible(Exception):
    """El almacén no responde o no tiene los marts (el mensaje es la línea que se imprime)."""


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


def _en(pieza: str, funcion: str, texto: str, linea: int | None = None) -> str:
    """Un problema de la fase con almacén: la ruta de la pieza en el clon (con la línea, si la
    hay), la función y lo que hay que hacer."""
    ruta = f"{CLON_DASH}/src/atlantida_dash/{MODULOS[pieza]}" + (f":{linea}" if linea else "")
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


def _datos_del_almacen():
    """Los datos de la aplicación (atlantida_dash.datos), leídos como bi_reader con las mismas
    consultas, sin caché."""
    import psycopg
    from atlantida_dash import datos

    url = datos.url_lector()
    try:
        psycopg.connect(url, connect_timeout=5).close()
    except psycopg.OperationalError as exc:
        raise AlmacenNoDisponible(motivo_sin_conexion(exc)) from None
    try:
        return datos.cargar(url)
    except datos.DatosNoDisponibles:
        raise AlmacenNoDisponible(SIN_MARTS) from None


def _definicion():
    from atlantida_def import cargar_definicion

    return cargar_definicion()


def _numero(v) -> float | None:
    from atlantida_dash.scorecard import _nulo

    v = _nulo(v)
    return None if v is None else float(v)


def _cerca(a: float | None, b: float | None, tolerancia: float = 1e-6) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tolerancia * max(1.0, abs(a), abs(b))


def _principales_anuales(criterios) -> list:
    """Los criterios principales de la evaluación anual de la cadena, en el orden del scorecard
    (objetivo y, dentro de él, su orden)."""
    from atlantida_dash.scorecard import _orden_objetivo

    elegidos = [
        r
        for r in criterios.itertuples()
        if (r.ambito, r.evaluacion, r.papel) == ("CADENA", "anual", "principal")
    ]
    return sorted(elegidos, key=lambda r: (_orden_objetivo(r.objetivo_id), r.orden))


def _criterio_de(r):
    """El criterio de atlantida_def con el tipo, el sentido y la meta de la fila del almacén."""
    from atlantida_def.modelos import Comparacion, Criterio

    comparacion = Comparacion(tipo=r.tipo, sentido=r.sentido, meta=float(r.meta))
    return Criterio(kpi=r.kpi, papel="principal", comparacion=comparacion, peso=1.0)


def _progresa(c, base: float, meta_kpi: float) -> bool:
    """Si la meta progresa desde la base (atlantida_def.logro da un progreso entre 0 y 1 a medio
    camino entre la base y la meta)."""
    from atlantida_def.logro import progreso_criterio

    return 0 < progreso_criterio(c, base, (base + meta_kpi) / 2) < 1


def vivo_bala(datos, d) -> list[str]:
    """Las reglas de la bala con los datos del almacén. Cada problema nombra la regla, nunca un
    objetivo, un valor, una meta ni un tramo."""
    from atlantida_dash import scorecard
    from atlantida_def.logro import magnitud, progreso_criterio

    bala = importlib.import_module(_modulo("bala"))
    umbrales = bala.umbrales(d)
    filas = _llamar(
        bala,
        "filas_bala",
        datos.criterios,
        umbrales,
        scorecard.nombres_kpi(),
        scorecard.unidades_kpi(),
    )
    esperados = _principales_anuales(datos.criterios)
    if not isinstance(filas, list) or not all(hasattr(f, "objetivo_id") for f in filas):
        return [_en("bala", "filas_bala", "devuelve una lista de FilaBala")]
    if len(filas) != len(esperados):
        cuantas = "más" if len(filas) > len(esperados) else "menos"
        return [
            _en(
                "bala",
                "filas_bala",
                "da una fila por criterio principal de la evaluación anual de la cadena (filtra "
                f"por ambito, evaluacion y papel): ahora da {cuantas} filas",
            )
        ]
    problemas = []
    if [(f.objetivo_id, f.kpi) for f in filas] != [(r.objetivo_id, r.kpi) for r in esperados]:
        problemas.append(
            _en(
                "bala",
                "filas_bala",
                "sigue el orden de los objetivos y, dentro de cada uno, el de sus criterios, "
                "con el objetivo_id y el kpi de objetivo_criterio",
            )
        )
    datos_mal = meta_mal = tramos_mal = marcas_mal = 0
    for f, r in zip(filas, esperados, strict=True):
        base, actual, meta = _numero(r.base), _numero(r.actual), _numero(r.meta)
        if not (_cerca(_numero(f.base), base) and _cerca(_numero(f.actual), actual)):
            datos_mal += 1
        provisional = scorecard._bool(getattr(r, "completo", True)) is False
        cumple = scorecard._bool(r.cumple)
        if bool(f.provisional) != provisional or (
            (f.cumple is None) != (cumple is None) or (cumple is not None and f.cumple != cumple)
        ):
            marcas_mal += 1
        if base is None or meta is None or scorecard._bool(getattr(r, "base_cero", False)):
            meta_mal += f.meta_kpi is not None
            tramos_mal += f.tramos is not None
            continue
        if r.tipo == "variacion_relativa" and base == 0:
            continue  # sin base_cero en el almacén: no hay variación relativa que comprobar
        c, meta_kpi = _criterio_de(r), _numero(f.meta_kpi)
        if meta_kpi is None or not _cerca(magnitud(c, base, meta_kpi), meta):
            meta_mal += 1
            continue
        if not _progresa(c, base, meta_kpi):
            tramos_mal += f.tramos is not None
        elif f.tramos is None or len(f.tramos) != 2:
            tramos_mal += 1
        else:
            progresos = [progreso_criterio(c, base, _numero(x)) for x in f.tramos]
            tramos_mal += not (
                _cerca(progresos[0], umbrales["ambar"]) and _cerca(progresos[1], umbrales["verde"])
            )
    reglas = (
        (datos_mal, "toma base y actual de la fila de objetivo_criterio"),
        (marcas_mal, "toma cumple del criterio y marca provisional solo si completo es False"),
        (
            meta_mal,
            "pon en meta_kpi la meta en las unidades del KPI según el tipo del criterio, y None "
            "sin base, sin meta o con base_cero",
        ),
        (
            tramos_mal,
            "pon en tramos los valores del KPI donde el progreso llega a los umbrales ámbar y "
            "verde (valor_en_progreso), y None si la meta no progresa desde la base",
        ),
    )
    for n, regla in reglas:
        if n:
            problemas.append(_en("bala", "filas_bala", f"{regla} (falla en {n} fila(s))"))
    import plotly.graph_objects as go

    figura = _llamar(bala, "figura_bala", filas, _paleta())
    if not isinstance(figura, go.Figure):
        return [*problemas, _en("bala", "figura_bala", "devuelve una figura de Plotly (go.Figure)")]
    ejes = [k for k in figura.to_plotly_json().get("layout", {}) if re.fullmatch(r"xaxis\d*", k)]
    if len(ejes) != len(filas):
        problemas.append(
            _en("bala", "figura_bala", "dibuja una subfigura, con su propio eje x, por cada fila")
        )
    return problemas


def _paleta() -> dict:
    from atlantida_dash.paleta import cargar_paleta

    return cargar_paleta()


def vivo_sensibilidad(datos) -> list[str]:
    """banda y conclusion con el what-if de los datos del almacén, para cada cambio del ADR del
    deslizador: a tiempo y como lo que da variacion en la rejilla. Nunca la banda ni la
    conclusión."""
    import pandas as pd
    from atlantida_dash import whatif

    s = importlib.import_module(_modulo("sensibilidad"))
    k = CONSTANTES["sensibilidad"]
    escenario = whatif.Escenario()
    supuesto = escenario.elasticidad
    rango = s.rejilla(supuesto, k["MARGEN"], k["PASOS"], k["LIMITES"])
    cambios = list(k["DELTAS_ADR"])
    proyectar = s.variacion(whatif.actuales(datos), escenario, k["KPI"])
    inicio = time.perf_counter()
    b = _llamar(s, "banda", proyectar, supuesto, rango, cambios)
    conclusiones = [_llamar(s, "conclusion", b, x) for x in cambios]
    segundos = time.perf_counter() - inicio
    problemas = []
    if segundos > TIEMPO_MAX_S:
        problemas.append(
            _en(
                "sensibilidad",
                "banda",
                f"calcula la banda y su conclusion en menos de {TIEMPO_MAX_S:.0f} s para todos "
                "los cambios del ADR del deslizador: llama a proyectar solo las veces necesarias",
            )
        )
    columnas = ["delta", "minimo", "central", "maximo"]
    if not isinstance(b, pd.DataFrame) or list(b.columns)[:4] != columnas:
        regla = "devuelve un DataFrame con las columnas " + ", ".join(columnas)
        return [*problemas, _en("sensibilidad", "banda", regla)]
    if len(b) != len(cambios):
        return [*problemas, _en("sensibilidad", "banda", "da una fila por cambio del ADR")]
    banda_mal = conclusion_mal = 0
    tolerancia = k["TOLERANCIA_SIGNO"]
    for x, c, fila in zip(cambios, conclusiones, b.itertuples(), strict=True):
        resultados = [proyectar(x, e) for e in rango]
        medio = proyectar(x, supuesto)
        if medio is None or None in resultados:
            esperado = (None, None, None)
        else:
            esperado = (min(resultados), medio, max(resultados))
        obtenido = (_numero(fila.minimo), _numero(fila.central), _numero(fila.maximo))
        if not _cerca(_numero(fila.delta), x, TOLERANCIA) or not all(
            _cerca(a, e, TOLERANCIA) for a, e in zip(obtenido, esperado, strict=True)
        ):
            banda_mal += 1
        if esperado[0] is None:
            signo = "sin_dato"
        else:
            hay = (esperado[2] > tolerancia, esperado[0] < -tolerancia)
            signo = {
                (True, True): "depende",
                (True, False): "sube",
                (False, True): "baja",
                (False, False): "sin_cambio",
            }[hay]
        valores = (getattr(c, "minimo", 0), getattr(c, "central", 0), getattr(c, "maximo", 0))
        if getattr(c, "signo", None) != signo or not all(
            _cerca(_numero(a), e, TOLERANCIA) for a, e in zip(valores, esperado, strict=True)
        ):
            conclusion_mal += 1
    if banda_mal:
        problemas.append(
            _en(
                "sensibilidad",
                "banda",
                "saca minimo, central y maximo de proyectar(delta, e) con las elasticidades del "
                "rango y con el supuesto, como da variacion en la rejilla (falla en "
                f"{banda_mal} cambio(s) del ADR)",
            )
        )
    if conclusion_mal:
        problemas.append(
            _en(
                "sensibilidad",
                "conclusion",
                "da el signo y el mínimo, el central y el máximo de la fila de la banda con ese "
                f"delta (falla en {conclusion_mal} cambio(s) del ADR)",
            )
        )
    return problemas


def _nombrado(texto: str, nombre: str) -> int | None:
    m = re.search(rf"(?<!\w){re.escape(nombre)}(?!\w)", texto)
    return m.start() if m else None


def vivo_informe(datos, d) -> list[str]:
    """Las reglas del párrafo de cautelas con los datos del almacén (GR8: cada problema nombra la
    regla, nunca el objetivo, el KPI, el guardarraíl ni el texto)."""
    from atlantida_dash.informe import Parrafo
    from atlantida_dash.scorecard import _bool, tarjetas

    c = importlib.import_module(_modulo("informe"))
    k = CONSTANTES["informe"]
    titulo, causas, supuesto = k["TITULO"], k["FRASE_CAUSAS"], k["FRASE_SUPUESTO"]
    ts = tarjetas(datos.logro)
    nombres = {k.id: k.nombre for k in d.kpis}
    p = _llamar(c, "cautelas", ts, datos.criterios, nombres)
    otra = _llamar(c, "cautelas", ts, datos.criterios, nombres)
    if not isinstance(p, Parrafo) or not isinstance(p.texto, str) or not p.texto.strip():
        return [_en("informe", "cautelas", "devuelve un Parrafo con texto")]
    texto, reglas = p.texto, []
    if p.titulo != titulo:
        reglas.append("titula el párrafo con TITULO")
    if otra != p:
        reglas.append("da siempre el mismo texto con los mismos datos (determinista)")
    sitios = [_nombrado(texto, t.objetivo_id) for t in ts if not t.datos_completos]
    if None in sitios:
        reglas.append("falta un objetivo provisional: nombra cada uno por su id")
    elif sitios != sorted(sitios):
        reglas.append("nombra los objetivos provisionales en el orden del scorecard")
    sin_dato = {
        nombres.get(k.strip(), k.strip())
        for t in ts
        for k in (t.pendiente or "").split(",")
        if k.strip()
    }
    if any(_nombrado(texto, k) is None for k in sin_dato):
        reglas.append("falta un KPI sin dato: nombra cada uno por su nombre legible")
    anuales = [
        r for r in datos.criterios.itertuples() if (r.ambito, r.evaluacion) == ("CADENA", "anual")
    ]
    sin_logro = sin_guardarrail = 0
    for t in ts:
        suyos = [r for r in anuales if r.objetivo_id == t.objetivo_id]
        principales = [_bool(r.cumple) for r in suyos if r.papel == "principal"]
        fallidos = [
            nombres.get(r.kpi, r.kpi)
            for r in suyos
            if r.papel == "guardarrail" and _bool(r.cumple) is False
        ]
        if not (principales and all(x is True for x in principales) and fallidos):
            continue
        if _nombrado(texto, t.objetivo_id) is None:
            sin_logro += 1
        elif any(_nombrado(texto, k) is None for k in fallidos):
            sin_guardarrail += 1
    if sin_logro:
        reglas.append(
            "falta un objetivo con sus principales cumplidos y algún guardarraíl incumplido: "
            "nombra cada uno y di que no es un logro"
        )
    if sin_guardarrail:
        reglas.append(
            "falta el nombre de un guardarraíl incumplido: nombra cada uno por su nombre legible"
        )
    if causas not in texto:
        reglas.append("falta la frase de causas: añade FRASE_CAUSAS")
    if supuesto not in texto:
        reglas.append("falta la frase del supuesto: añade FRASE_SUPUESTO")
    if causas in texto and supuesto in texto:
        al_final = texto.rstrip().endswith(supuesto)
        if not al_final or texto.index(causas) > texto.index(supuesto):
            reglas.append("pon FRASE_CAUSAS y FRASE_SUPUESTO al final, en ese orden")
    if any(
        re.search(rf"\b{re.escape(v)}\b", texto, re.IGNORECASE) for v in k["VOCABULARIO_CAUSAL"]
    ):
        reglas.append("vocabulario causal: quita del texto las expresiones de VOCABULARIO_CAUSAL")
    return [_en("informe", "cautelas", r) for r in reglas]


def comprobar_vivo(pieza: str, datos, d, dash: Path) -> tuple[str, list[str]]:
    """(veredicto, problemas) de la pieza con los datos del almacén."""
    try:
        if pieza == "bala":
            problemas = vivo_bala(datos, d)
        elif pieza == "sensibilidad":
            problemas = vivo_sensibilidad(datos)
        else:
            problemas = vivo_informe(datos, d)
    except FallaLaPieza as falla:
        marco, tipo = _marco(pieza, falla.exc), type(falla.exc).__name__
        if isinstance(falla.exc, NotImplementedError):
            que = "complétala y borra el raise del hueco"
        else:
            que = "corrígela (sus pruebas no cubren estos datos)"
        texto = f"lanza {tipo} con los datos del almacén: {que}"
        problemas = [_en(pieza, falla.funcion, texto, marco.lineno if marco else None)]
    except Exception as exc:  # la pieza no se carga o le falta algo que usa la aplicación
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


def _vivo(piezas: list[str], dash: Path, cargar_datos: Callable | None) -> int:
    from atlantida_dash.datos import DatosNoDisponibles

    try:
        datos = (cargar_datos or _datos_del_almacen)()
    except AlmacenNoDisponible as exc:
        print(str(exc))
        return 1
    except DatosNoDisponibles:
        print(SIN_MARTS)
        return 1
    except Exception as exc:
        print(f"no puedo leer el almacén ({_limpio(_resumen(exc))}): ¿make -C platform up?")
        return 1
    d = _definicion()
    filas, detalles = [], []
    for pieza in piezas:
        print(f"Comprobando {pieza} con los datos del almacén…", flush=True)
        v, problemas = comprobar_vivo(pieza, datos, d, dash)
        filas.append((pieza, v))
        if problemas:
            titulo = "Qué falta" if v == "sin completar" else "Qué arreglar"
            detalles.append((pieza, problemas, titulo))
    _imprimir("Laboratorio L10, parte guiada, con los datos del almacén:", filas, detalles)
    todo = all(v == "OK" for _, v in filas)
    if not todo:
        print("\nArregla lo que dice cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


def main(argv: list[str] | None = None, cargar_datos: Callable | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L10_PIEZA") or None)
    ap.add_argument("--dash", type=Path, default=Path(os.environ.get("L10_DASH", "/dash")))
    ap.add_argument("--pruebas", type=Path, default=None)
    ap.add_argument("--vivo", action="store_true")
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L10. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    dash = a.dash.resolve()
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    if a.vivo:
        return _vivo(piezas, dash, cargar_datos)
    filas: list[tuple[str, str]] = []
    detalles: list[tuple[str, list[str], str]] = []
    avisos: list[str] = []
    for pieza in piezas:
        print(f"Ejecutando las pruebas de {pieza}…", flush=True)
        v, lineas = comprobar_codigo(pieza, dash, a.pruebas)
        if errores := [x for x in lineas if not x.startswith("AVISO")]:
            if v == "sin completar":
                detalles.append((pieza, errores, "Qué falta"))
            else:  # las pruebas remiten a su línea; el fichero, el de la pieza o el que no carga
                ruta = f"{CLON_DASH}/src/atlantida_dash/{MODULOS[pieza]}"
                if "no carga" in v:
                    ruta = _fichero_roto(errores[0])
                titulo = f"{pieza} ({ruta})" if ruta else pieza
                detalles.append((titulo, errores, "Por qué falla"))
        avisos += [
            f"AVISO {pieza}: {x.removeprefix('AVISO: ')}" for x in lineas if x.startswith("AVISO")
        ]
        filas.append((pieza, v))
    _imprimir("Laboratorio L10, parte guiada:", filas, detalles)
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
