"""Comprobador de la parte guiada del laboratorio L8 (make -C platform l8-comprobar).

Comprueba las tres piezas que construyes en el laboratorio y resume, por pieza, una línea:

    anomalias  OK
    prevision  sin completar
    texto_sql  FALLA: 2 cosas que arreglar

- anomalias y prevision: ejecuta las pruebas de la pieza (test_anomalias_* y test_prevision_* de
  test_piezas_l08.py) sobre el código de tu clon (platform/ai, montado por delante del paquete de
  la imagen), sin reconstruir la imagen ni arrancar bases de datos. «sin completar» quiere decir
  que anomalias.py o prevision.py aún tiene alguna marca «# COMPLETA»: dice el fichero, la línea
  de cada marca y su función; bórrala cuando resuelvas su hueco. Con anomalias en OK, mide además
  cuánto tarda la evaluación por inyección con series sintéticas y avisa si es demasiado lenta
  (un bucle de Python por día, por ejemplo).
- texto_sql: tu conjunto propio de preguntas, platform/ai/evaluacion/preguntas_propias.yml (la
  plantilla está en laboratorio/l08/plantillas/). Que el YAML sea válido y tenga la forma del
  conjunto fijo; que cumpla los mínimos (MINIMOS); que ninguna pregunta repita una del conjunto
  fijo ni del ejercicio 3 del capítulo 17 (aunque cambie el año, las mayúsculas o las tildes); que
  cada consulta esperada sea válida en el catálogo y se ejecute en la capa semántica. Después
  informa de la exactitud del traductor de reglas por conjunto (también sin los rechazos), sin
  umbral: la regla de decisión es tuya y va en tu guiada.md. De desarrollo dice qué preguntas
  fallan; de prueba, solo cuántas. Usa los sinónimos de tu clon
  (platform/ai/src/atlantida_ia/sinonimos.yml), así que ampliarlos cambia la exactitud aunque la
  imagen no los tenga (make la pone al día solo si el clon tiene cambios sin confirmar). Da
  AVISO, sin fallar, por una clave de sinonimos.yml que no existe y por un rechazo de desarrollo
  al que el traductor da una consulta. No publica nada en el almacén.

Si la imagen es de una etapa anterior (sin las bibliotecas de la capa de IA), lo dice en una línea.
Sale con 0 si todas las piezas comprobadas están en OK y con 1 si no. La salida nombra la pieza,
el fichero, la línea, el id de la pregunta, la métrica y recuentos; nunca un resultado ni un
secreto del entorno.

Uso: python comprobar.py [--pieza PIEZA] [--ia DIR] [--pruebas FICHERO] (PIEZA también en la
variable L8_PIEZA; DIR, la carpeta platform/ai, por omisión /ia, la del contenedor). Las pruebas
son funciones test_<pieza>_… sin fixtures: no hace falta pytest. Lo que comparte con los
comprobadores de otros laboratorios (ejecutar las pruebas y resumir) va copiado aquí, con sus
propias constantes."""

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
import unicodedata
import warnings
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from urllib.parse import quote, quote_plus

import yaml

PIEZAS = ("anomalias", "prevision", "texto_sql")  # en el orden del laboratorio
# Las pruebas de cada pieza con esqueleto, por el prefijo de su nombre (test_<prefijo>_…).
PREFIJOS = {"anomalias": ("anomalias",), "prevision": ("prevision",)}
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l08.py"
PROPIAS = "preguntas_propias.yml"
FIJAS = "preguntas_texto_sql.yml"
SIN_TOCAR = "CAMBIA"  # lo que marca la plantilla en lo que hay que cambiar
CONJUNTOS = ("desarrollo", "prueba")
POR_GRUPO = ("hotel__codigo", "hotel__isla", "hotel__tipo_hotel")
CAMPOS = ("id", "conjunto", "pregunta", "esperada")
MINIMOS = {
    "preguntas": 8,
    "desarrollo": 4,
    "prueba": 3,
    "rechazo": 2,
    "orden_y_limite": 1,
    "por_hotel_isla_o_tipo": 1,
}
MINIMO_TEXTO = {
    "preguntas": "preguntas en total",
    "desarrollo": "preguntas de desarrollo",
    "prueba": "preguntas de prueba",
    "rechazo": "rechazos (esperada: rechazo)",
    "orden_y_limite": "preguntas con orden y limite (un top-N)",
    "por_hotel_isla_o_tipo": "preguntas por hotel, isla o tipo de hotel (hotel o agrupar_por)",
}
# Las tres preguntas del ejercicio 3 del capítulo 17, escritas a mano con el año como <anio> (lo
# vigila test_ejercicio_3_igual_que_el_capitulo).
EJERCICIO_3 = (
    "ADR de cada hotel en <anio>",
    "¿Cuál fue la ocupación de la cadena en <anio>?",
    "Los dos hoteles con mayor RevPAR en <anio>",
)
ANCHO = max(len(p) for p in PIEZAS)
MAX_ERROR = 300
CLON_IA = "platform/ai"
PLANTILLA = f"laboratorio/l08/plantillas/{PROPIAS}"
SIN_PROPIAS = (
    f"sin conjunto propio: copia {PLANTILLA} a {CLON_IA}/evaluacion/{PROPIAS} y cambia cada "
    f"{SIN_TOCAR}"
)
SIN_CAPA_IA = "la imagen no tiene la capa de IA: make -C platform up"
# F14: la evaluación por inyección (evaluar_deteccion) con series sintéticas. El umbral está
# calibrado con la referencia: unos 1,3 s en la máquina de calibración (12 hilos), un bucle de
# numpy por día unas 4 veces más y uno de pandas por día unas 30 veces más. Avisa por encima de
# unas 10 veces la referencia.
SERIES_LENTITUD = 30
DIAS_LENTITUD = 1100
UMBRAL_LENTITUD_S = 15.0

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


def _corto(texto: str) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= MAX_ERROR else texto[: MAX_ERROR - 1] + "…"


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


def ejecutar(modulo: ModuleType, prefijos: tuple[str, ...]) -> dict[str, str | None]:
    """Ejecuta cada función test_<prefijo>_… del módulo, en orden: su nombre → None si pasa, o su
    error resumido (tipo, primera línea del mensaje y la línea de la prueba) si falla."""
    pruebas = Path(modulo.__file__).resolve() if getattr(modulo, "__file__", None) else None
    resultados: dict[str, str | None] = {}
    for nombre, funcion in vars(modulo).items():
        if not callable(funcion) or not any(nombre.startswith(f"test_{p}_") for p in prefijos):
            continue
        try:
            funcion()
        except Exception as exc:  # una prueba que falla no para las demás
            preferidas = (pruebas,) if pruebas else ()
            resultados[nombre] = _resumen(exc, _ubicacion(exc.__traceback__, preferidas, nombre))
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
    spec = importlib.util.spec_from_file_location("test_piezas_l08", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def _ruta_pruebas(ia: Path, indicada: Path | None) -> Path | None:
    """Las pruebas de las piezas: las indicadas, las de platform/ai/tests (edición del alumnado) o
    las de junto a este fichero (esqueletos/, en el repositorio del profesor)."""
    candidatas = [indicada] if indicada else [
        ia / "tests" / PRUEBAS,
        Path(__file__).resolve().parent / "esqueletos" / PRUEBAS,
    ]  # fmt: skip
    return next((c for c in candidatas if c.is_file()), None)


# --- anomalias y prevision: las pruebas de la pieza ----------------------------------------------


def capa_ia_en_la_imagen() -> bool:
    """Con PYTHONPATH=/ia/src, atlantida_ia siempre se importa: lo que le falta a una imagen de
    una etapa anterior son las bibliotecas de la capa de IA."""
    try:
        import sklearn  # noqa: F401
        import statsforecast  # noqa: F401
    except Exception:
        return False
    return True


def _ruta_en_el_clon(ruta: str, ia: Path) -> str:
    """La ruta tal como la ves en tu clon (platform/ai/…), si es del código montado."""
    try:
        return f"{CLON_IA}/" + Path(ruta).resolve().relative_to(ia.resolve()).as_posix()
    except ValueError:
        return Path(ruta).name


def _no_carga(exc: BaseException, ia: Path) -> str:
    if isinstance(exc, SyntaxError) and exc.filename:
        donde = f"{_ruta_en_el_clon(exc.filename, ia)}:{exc.lineno}"
        return f"no carga: {type(exc).__name__}: {exc.msg} ({donde})"
    marcos = traceback.extract_tb(exc.__traceback__)
    propios = [m for m in marcos if Path(m.filename).resolve().is_relative_to(ia.resolve())]
    m = (propios or marcos or [None])[-1]
    donde = f"{_ruta_en_el_clon(m.filename, ia)}:{m.lineno}" if m else "?"
    return f"no carga: {_resumen(exc)} ({donde})"


def series_sinteticas(n: int = SERIES_LENTITUD, dias: int = DIAS_LENTITUD, semilla: int = 0):
    """n series diarias inventadas (kilos cosechados al día en n parcelas de «Huerta Común»), con
    ciclo semanal y ruido, con semilla fija."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(semilla)
    fechas = pd.date_range("2031-01-06", periods=dias, freq="D")
    ciclo = np.array([20.0, 25.0, 30.0, 35.0, 40.0, 80.0, 50.0])[fechas.dayofweek]
    return {
        (f"parcela_{i:02d}", "kilos"): pd.Series(100 + ciclo + rng.normal(0, 3, dias), index=fechas)
        for i in range(n)
    }


def medir_deteccion(modulo: ModuleType) -> float:
    """Segundos de evaluar_deteccion sobre las series sintéticas."""
    series = series_sinteticas()
    inicio = time.perf_counter()
    modulo.evaluar_deteccion(series)
    return time.perf_counter() - inicio


def aviso_lentitud(segundos: float, umbral: float | None = None) -> str | None:
    umbral = UMBRAL_LENTITUD_S if umbral is None else umbral
    if segundos <= umbral:
        return None
    return (
        f"AVISO: evaluar_deteccion tarda {segundos:.0f} s con {SERIES_LENTITUD} series sintéticas "
        f"de {DIAS_LENTITUD} días (más de {umbral:.0f} s): ¿un bucle de Python por día? Con los "
        "KPI de la plataforma, make -C platform ia y la corrida diaria tardarán mucho más; "
        "calcula cada día a la vez con numpy o pandas en _escala_movil y puntuar_serie."
    )


def _hueco_abierto(funcion: ast.AST) -> bool:
    """Si la función aún lanza el error del hueco: NotImplementedError("completa …")."""
    for nodo in ast.walk(funcion):
        if isinstance(nodo, ast.Raise) and isinstance(nodo.exc, ast.Call):
            llamada = nodo.exc
            if (
                isinstance(llamada.func, ast.Name)
                and llamada.func.id == "NotImplementedError"
                and llamada.args
                and isinstance(llamada.args[0], ast.Constant)
                and str(llamada.args[0].value).startswith("completa ")
            ):
                return True
    return False


def marcas_pendientes(fichero: Path, ia: Path) -> list[str]:
    """Una línea por cada marca «# COMPLETA:» del fichero: la ruta en el clon, la línea de la marca
    y la función que la contiene. Si esa función ya no lanza el error del hueco, dice que la marca
    sobra; si no, qué función completar (como make ia)."""
    texto = fichero.read_text(encoding="utf-8")
    ruta = _ruta_en_el_clon(str(fichero), ia)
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


def comprobar_codigo(pieza: str, ia: Path, indicada: Path | None = None) -> tuple[str, list[str]]:
    """(veredicto, líneas): las que explican por qué falla o, con OK, los AVISO."""
    pruebas = _ruta_pruebas(ia, indicada)
    if pruebas is None:
        return "FALLA: sin pruebas", [f"No encuentro las pruebas de las piezas ({PRUEBAS})."]
    warnings.filterwarnings("ignore")  # los avisos de las bibliotecas no son del laboratorio
    try:
        modulo = importlib.import_module(f"atlantida_ia.{pieza}")
    except Exception as exc:
        return "FALLA: no carga (el fichero y la línea, abajo)", [_no_carga(exc, ia)]
    fichero = Path(modulo.__file__).resolve()
    avisos = []
    if not fichero.is_relative_to(ia.resolve()):
        avisos.append(f"AVISO: el código comprobado no es el de tu clon ({fichero.name}).")
    if MARCA in fichero.read_text(encoding="utf-8"):
        return "sin completar", marcas_pendientes(fichero, ia) + avisos
    try:
        modulo_pruebas = _cargar_pruebas(pruebas)
    except Exception as exc:
        donde = _ubicacion(exc.__traceback__, (pruebas.resolve(),))
        return "FALLA: las pruebas no cargan", [f"Las pruebas no cargan: {_resumen(exc, donde)}"]
    resultados = ejecutar(modulo_pruebas, PREFIJOS[pieza])
    ((_, v),) = resumir(resultados, {pieza: False})
    if v.startswith("FALLA"):
        return v, [f"{n}: {e}" for n, e in resultados.items() if e]
    if pieza == "anomalias":
        try:
            aviso = aviso_lentitud(medir_deteccion(modulo))
        except Exception as exc:
            aviso = f"AVISO: no he podido medir evaluar_deteccion: {_resumen(exc)}"
        avisos += [aviso] if aviso else []
    return v, avisos


# --- texto_sql: el conjunto propio de preguntas ---------------------------------------------------


def normalizar_pregunta(texto: str) -> str:
    """Minúsculas, sin tildes ni signos y con cada año como <anio>: dos preguntas que solo cambian
    en eso son la misma."""
    t = unicodedata.normalize("NFKD", texto.lower().replace("<anio>", " 2000 "))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"\b(1[89]|2\d)\d\d\b", " <anio> ", t)
    t = re.sub(r"[^\w<>]+", " ", t)
    return " ".join(t.split())


def _linea_yaml(exc: Exception) -> int | None:
    marca = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    return marca.line + 1 if marca is not None else None


def leer_propias(ruta: Path):
    """(preguntas, problemas de forma) del conjunto propio. Sin fichero, o con la plantilla sin
    tocar, el único problema es SIN_PROPIAS."""
    from atlantida_ia.evaluacion_sql import Pregunta, _esperada

    if not ruta.is_file():
        return [], [SIN_PROPIAS]
    texto = ruta.read_text(encoding="utf-8")
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        linea = _linea_yaml(exc)
        problema = getattr(exc, "problem", None) or "error de sintaxis"
        donde = f"{ruta.name}, línea {linea}" if linea else ruta.name
        return [], [f"{donde}: el YAML no es válido ({problema})"]
    lista = datos.get("preguntas") if isinstance(datos, dict) else None
    if not isinstance(lista, list) or not lista:
        return [], [f"{ruta.name}: falta la lista «preguntas» (mira la plantilla, {PLANTILLA})"]
    quedan = [
        i
        for i, x in enumerate(texto.splitlines(), 1)
        if SIN_TOCAR in x and not x.lstrip().startswith("#")
    ]
    if quedan:
        if all(SIN_TOCAR in repr(p) for p in lista):
            return [], [SIN_PROPIAS]
        return [], [f"{ruta.name}, línea {i}: queda un {SIN_TOCAR}" for i in quedan]
    preguntas, problemas = [], []
    for k, p in enumerate(lista, 1):
        if not isinstance(p, dict):
            problemas.append(f"pregunta {k}: no tiene la forma {{{', '.join(CAMPOS)}}}")
            continue
        ident = p.get("id")
        nombre = ident if isinstance(ident, str) and ident.strip() else f"pregunta {k}"
        if faltan := [c for c in CAMPOS if c not in p]:
            problemas.append(f"{nombre}: falta {', '.join(faltan)}")
            continue
        if sobran := sorted(str(c) for c in set(p) - set(CAMPOS)):
            problemas.append(f"{nombre}: campos que no existen: {', '.join(sobran)}")
        elif not isinstance(ident, str) or not ident.strip():
            problemas.append(f"{nombre}: el id debe ser un texto (por ejemplo, a01)")
        elif p["conjunto"] not in CONJUNTOS:
            problemas.append(f"{nombre}: el conjunto debe ser desarrollo o prueba")
        elif not isinstance(p["pregunta"], str) or not p["pregunta"].strip():
            problemas.append(f"{nombre}: la pregunta está vacía")
        elif p["esperada"] != "rechazo" and not isinstance(p["esperada"], dict):
            problemas.append(
                f"{nombre}: la esperada es una consulta (metricas, agrupar_por, periodo…) o rechazo"
            )
        else:
            try:
                esperada = _esperada(p["esperada"])
            except (ValueError, TypeError):
                problemas.append(
                    f'{nombre}: periodo no válido (un año como "2025", un rango de años como '
                    '"2024..2025" o un mes como "AAAA-MM")'
                )
                continue
            preguntas.append(Pregunta(ident, p["conjunto"], p["pregunta"], esperada))
    return preguntas, problemas


def leer_fijas(evaluacion: Path):
    from atlantida_ia.evaluacion_sql import cargar_preguntas

    return cargar_preguntas(evaluacion / FIJAS)


def _cuenta(propias) -> dict[str, int]:
    def es(p, clave: str) -> bool:
        e = p.esperada or {}
        if clave == "orden_y_limite":
            return bool(e.get("orden") and e.get("limite"))
        return bool(e.get("hotel") or set(e.get("agrupar_por") or ()) & set(POR_GRUPO))

    return {
        "preguntas": len(propias),
        "desarrollo": sum(p.conjunto == "desarrollo" for p in propias),
        "prueba": sum(p.conjunto == "prueba" for p in propias),
        "rechazo": sum(p.esperada is None for p in propias),
        "orden_y_limite": sum(es(p, "orden_y_limite") for p in propias),
        "por_hotel_isla_o_tipo": sum(es(p, "por_hotel_isla_o_tipo") for p in propias),
    }


def revisar_preguntas(propias, fijas, cat) -> list[str]:
    """Mínimos, ids y preguntas repetidas (también frente al conjunto fijo y al ejercicio 3) y que
    cada consulta esperada sea válida en el catálogo."""
    from atlantida_ia.texto_sql import ConsultaNoValida, validar

    problemas = []
    cuenta = _cuenta(propias)
    for clave, minimo in MINIMOS.items():
        if cuenta[clave] < minimo:
            problemas.append(
                f"faltan {MINIMO_TEXTO[clave]}: hay {cuenta[clave]}, como mínimo {minimo}"
            )
    ids: set[str] = set()
    for p in propias:
        if p.id in ids:
            problemas.append(f"{p.id}: id repetido (ya lo usa otra pregunta)")
        ids.add(p.id)
    del_fijo = {normalizar_pregunta(f.pregunta): f.id for f in fijas}
    del_ejercicio = {normalizar_pregunta(q): k for k, q in enumerate(EJERCICIO_3, 1)}
    vistas: dict[str, str] = {}
    for p in propias:
        n = normalizar_pregunta(p.pregunta)
        if n in del_fijo:
            problemas.append(
                f"{p.id}: es la pregunta {del_fijo[n]} del conjunto fijo (cambiar el año, las "
                "mayúsculas o las tildes no basta: escribe una tuya)"
            )
        elif n in del_ejercicio:
            problemas.append(
                f"{p.id}: es la pregunta ({del_ejercicio[n]}) del ejercicio 3 del capítulo 17 "
                "(escribe una tuya)"
            )
        elif n in vistas:
            problemas.append(f"{p.id}: repite la pregunta de {vistas[n]}")
        else:
            vistas[n] = p.id
    for p in propias:
        if p.esperada is None:
            continue
        try:
            validar(p.esperada, cat)
        except ConsultaNoValida as exc:
            problemas.append(f"{p.id}: la consulta esperada no es válida: {exc}")
    return problemas


def ejecutar_esperadas(propias, ejecutar_consulta: Callable, cat) -> list:
    """Evalúa un «traductor» que devuelve la consulta esperada de cada pregunta: así cada esperada
    se ejecuta una vez en la capa semántica (obtenida == esperada)."""
    from atlantida_ia.evaluacion_sql import evaluar
    from atlantida_ia.texto_sql import Rechazo, validar

    por_texto = {p.pregunta: p for p in propias}

    def esperada(q: str):
        p = por_texto[q]
        return Rechazo("se espera un rechazo") if p.esperada is None else validar(p.esperada, cat)

    return evaluar(propias, esperada, ejecutar_consulta, cat)


def revisar_ejecucion(resultados) -> list[str]:
    """FALLO por cada consulta esperada que no se ejecuta (la que se ejecutó como obtenida y dio
    error). Que las reglas respondan un rechazo esperado, o rechacen una pregunta que debían
    responder, es un fallo de exactitud (informe_exactitud), no de forma."""
    return [
        f"{r.id}: la consulta esperada no se ejecuta en la capa semántica "
        f"({_corto(_limpio(r.error))})"
        for r in resultados
        if r.esperada is not None and r.error and r.obtenida == r.esperada
    ]


def _coma(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def informe_exactitud(resultados) -> list[str]:
    """La exactitud por conjunto (y en total), también sin los rechazos (las reglas rechazan casi
    gratis lo que no entienden, y eso la infla), sin umbral. De desarrollo, los id que fallan; de
    prueba, solo cuántos: mirar sus fallos antes de ampliar los sinónimos contaminaría la prueba."""
    conjuntos = [c for c in CONJUNTOS if any(r.conjunto == c for r in resultados)]
    conjuntos += sorted({r.conjunto for r in resultados} - set(CONJUNTOS))
    lineas = []
    for conjunto in [*conjuntos, "total"]:
        rs = [r for r in resultados if conjunto in ("total", r.conjunto)]
        if rs:
            bien = sum(bool(r.correcta) for r in rs)
            con = [r for r in rs if r.esperada is not None]
            sin = _coma(sum(bool(r.correcta) for r in con) / len(con)) if con else "—"
            lineas.append(
                f"{conjunto:<10}  exactitud {_coma(bien / len(rs))} ({len(rs)} preguntas); "
                f"sin rechazos {sin} ({len(con)})"
            )
    for conjunto in conjuntos:
        fallan = [r.id for r in resultados if r.conjunto == conjunto and not r.correcta]
        if fallan and conjunto == "prueba":
            lineas.append(
                f"en prueba fallan {len(fallan)} (sin sus id: no las mires antes de ampliar los "
                "sinónimos)"
            )
        elif fallan:
            lineas.append(f"fallan en {conjunto}: {', '.join(fallan)}")
    return lineas


def revisar_sinonimos_todo(ruta: Path, metricas=None) -> tuple[list[str], list[str]]:
    """(fallos, avisos) de sinonimos.yml del clon, con su ruta en el clon, la línea y la clave
    (atlantida_ia.texto_sql.revisar_sinonimos): fallo si no carga o no tiene la forma que leen
    las reglas; aviso por una métrica (con «metricas», las del catálogo), dimensión o grano que no
    existe."""
    from atlantida_ia.texto_sql import revisar_sinonimos as revisar

    return revisar(ruta, f"{CLON_IA}/" + "/".join(ruta.parts[-3:]), metricas)


def revisar_sinonimos(ruta: Path) -> str | None:
    """El primer fallo de sinonimos.yml del clon (revisar_sinonimos_todo), o None."""
    fallos, _ = revisar_sinonimos_todo(ruta)
    return fallos[0] if fallos else None


def avisos_de_rechazo(resultados) -> list[str]:
    """Un AVISO por cada pregunta de desarrollo marcada como rechazo a la que el traductor da una
    consulta: puede que sí tenga respuesta en la capa semántica. No es un fallo: la exactitud ya
    la cuenta. Las de prueba no avisan: reetiquetarlas tras ver la salida del traductor ajustaría
    la verdad de la prueba al resultado."""
    return [
        f"{r.id}: está marcada como rechazo, pero el traductor de reglas la responde con una "
        "consulta: si la capa semántica tiene su respuesta, escribe su esperada; si no, déjala "
        "(ya cuenta como fallo en la exactitud)"
        for r in resultados
        if r.esperada is None and r.obtenida is not None and r.conjunto != "prueba"
    ]


def _catalogo_de_la_plataforma():
    from atlantida_ia.texto_sql import cargar_catalogo

    return cargar_catalogo()


def _ejecutar_en_la_capa(c):
    from atlantida_dbt.semantica import consultar_mf
    from atlantida_ia.texto_sql import a_peticion

    return consultar_mf(a_peticion(c), lectura=True, parsear=False, entorno={})


def _con_cache(ejecutar_consulta: Callable) -> Callable:
    cache: dict = {}

    def ejecutar_una(c):
        if c.clave() not in cache:
            cache[c.clave()] = ejecutar_consulta(c)
        return cache[c.clave()]

    return ejecutar_una


def comprobar_texto_sql(
    ia: Path,
    catalogo: Callable | None = None,
    ejecutar: Callable | None = None,
    avisos: list[str] | None = None,
) -> tuple[str, list[str], list[str]]:
    """(veredicto, problemas, informe de exactitud) del conjunto propio, con los ficheros del clon
    (ia: la carpeta platform/ai). Añade a «avisos», si se da, los de los sinónimos y los rechazos
    que el traductor responde. «catalogo» y «ejecutar», para las pruebas: por omisión, los de
    la capa semántica de la plataforma, en solo lectura."""
    evaluacion = ia / "evaluacion"
    avisos = [] if avisos is None else avisos
    problemas = []
    ruta_sinonimos = ia / "src/atlantida_ia/sinonimos.yml"
    sinonimos_rotos = revisar_sinonimos_todo(ruta_sinonimos)[0]
    problemas += sinonimos_rotos
    propias, forma = leer_propias(evaluacion / PROPIAS)
    problemas += forma
    if forma and not propias:
        return veredicto(problemas, SIN_PROPIAS), problemas, []
    try:
        fijas = leer_fijas(evaluacion)
    except Exception as exc:
        problemas.append(f"{CLON_IA}/evaluacion/{FIJAS}: no se puede leer ({_resumen(exc)})")
        return veredicto(problemas, SIN_PROPIAS), problemas, []
    try:
        cat = (catalogo or _catalogo_de_la_plataforma)()
    except Exception as exc:
        problemas.append(
            f"no puedo leer el catálogo de la capa semántica ({_corto(_limpio(_resumen(exc)))}): "
            "¿está la plataforma en marcha (make -C platform up) y el almacén construido "
            "(make -C platform pipeline)?"
        )
        return veredicto(problemas, SIN_PROPIAS), problemas, []
    if not sinonimos_rotos:  # las claves que no existen (necesitan el catálogo)
        avisos += revisar_sinonimos_todo(ruta_sinonimos, cat.metricas)[1]
    problemas += revisar_preguntas(propias, fijas, cat)
    if problemas:
        return veredicto(problemas, SIN_PROPIAS), problemas, []
    from atlantida_ia.evaluacion_sql import evaluar
    from atlantida_ia.texto_sql import traducir_reglas

    ejecutar_una = _con_cache(ejecutar or _ejecutar_en_la_capa)
    problemas += revisar_ejecucion(ejecutar_esperadas(propias, ejecutar_una, cat))
    if problemas:
        return veredicto(problemas, SIN_PROPIAS), problemas, []
    reglas = evaluar(propias, lambda q: traducir_reglas(q, cat), ejecutar_una, cat)
    avisos += avisos_de_rechazo(reglas)
    return "OK", [], informe_exactitud(reglas)


# --- La salida ----------------------------------------------------------------------------------


def _fila(pieza: str, veredicto_: str) -> str:
    return f"  {pieza:<{ANCHO}}  {veredicto_}"


def main(
    argv: list[str] | None = None,
    catalogo: Callable | None = None,
    ejecutar: Callable | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L8_PIEZA") or None)
    ap.add_argument("--ia", type=Path, default=Path(os.environ.get("L8_IA", "/ia")))
    ap.add_argument("--pruebas", type=Path, default=None)
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L8. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    if not capa_ia_en_la_imagen():
        print(SIN_CAPA_IA)
        return 1
    ia = a.ia.resolve()
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    filas: list[tuple[str, str]] = []
    detalles: list[tuple[str, list[str], str]] = []  # (pieza, líneas, título)
    avisos: list[str] = []
    informe: list[str] = []
    for pieza in piezas:
        if pieza in PREFIJOS:
            print(f"Ejecutando las pruebas de {pieza}…", flush=True)
            v, lineas = comprobar_codigo(pieza, ia, a.pruebas)
            if errores := [x for x in lineas if not x.startswith("AVISO")]:
                titulo = "Qué falta" if v == "sin completar" else "Por qué falla"
                detalles.append((pieza, errores, titulo))
            avisos += [
                f"AVISO {pieza}: {x.removeprefix('AVISO: ')}"
                for x in lineas
                if x.startswith("AVISO")
            ]
        else:
            print("Revisando tu conjunto propio de preguntas…", flush=True)
            suyos: list[str] = []
            v, problemas, informe = comprobar_texto_sql(ia, catalogo, ejecutar, suyos)
            if problemas:
                detalles.append((pieza, problemas, "Qué arreglar"))
            avisos += [f"AVISO {pieza}: {x}" for x in suyos]
        filas.append((pieza, v))
    print("\nLaboratorio L8, parte guiada:")
    for p, v in filas:
        print(_limpio(_fila(p, v)))
    for pieza, lineas, titulo in detalles:
        print(f"\n{titulo} en {pieza}:")
        for x in lineas:
            print(f"  {_limpio(x)}")
    if informe:
        print(
            "\nExactitud del traductor de reglas con tus preguntas (sin umbral: la regla de "
            "decisión es la de tu guiada.md):"
        )
        for x in informe:
            print(f"  {_limpio(x)}")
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
