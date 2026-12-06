"""Comprobador de la parte guiada del laboratorio L5 (make -C platform l5-comprobar).

Ejecuta las pruebas de las tres piezas de la orquestación que completas en el laboratorio
(traductor.py, planes.py y reloj.py, en platform/orchestration/src/atlantida_orq/) sobre el código
de tu clon, sin reconstruir la imagen ni ejecutar cargas ni dbt: el contenedor monta
platform/orchestration por delante del paquete instalado y usa el manifest de dbt de la imagen.
Después resume, por pieza, una línea:

    traductor  OK
    planes     FALLA: test_planes_salta_con_motivo
    reloj      sin completar

«sin completar» quiere decir que la pieza aún tiene alguna marca «# COMPLETA»: bórrala cuando
resuelvas su hueco. Debajo dice por qué falla cada prueba (su error, resumido, y la línea de la
prueba). Sale con 0 si todas las piezas están en OK y con 1 si no.

Antes de las pruebas carga las definiciones de Dagster (atlantida_orq.definiciones), como hace la
interfaz. Si no cargan (un error de sintaxis, por ejemplo), lo dice en una línea con el fichero y
la línea, y sale con 1.

Uso: python comprobar.py [--pieza PIEZA] [--orq DIR] [--pruebas FICHERO]
(PIEZA también en la variable L5_PIEZA; DIR, la carpeta platform/orchestration, por omisión /orq,
la del contenedor). Las pruebas son funciones test_<pieza>_… sin fixtures: no hace falta pytest.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import sys
import traceback
import warnings
from pathlib import Path
from types import ModuleType

PIEZAS = ("traductor", "planes", "reloj")  # en el orden de dificultad del laboratorio
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l05.py"
# Si falta alguno de estos módulos, la imagen es de una etapa anterior (sin Dagster).
DE_LA_IMAGEN = ("dagster", "dagster_dbt", "atlantida_orq")
MAX_ERROR = 300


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


def ejecutar(modulo: ModuleType, piezas: tuple[str, ...] = PIEZAS) -> dict[str, str | None]:
    """Ejecuta cada función test_* del módulo (solo las test_<pieza>_… de «piezas»), en orden: su
    nombre → None si pasa, o su error resumido (tipo, primera línea del mensaje y la línea de la
    prueba) si falla."""
    pruebas = Path(modulo.__file__).resolve() if getattr(modulo, "__file__", None) else None
    resultados: dict[str, str | None] = {}
    for nombre, funcion in vars(modulo).items():
        if not callable(funcion) or not any(nombre.startswith(f"test_{p}_") for p in piezas):
            continue
        try:
            funcion()
        except Exception as exc:  # una prueba que falla no para las demás
            preferidas = (pruebas,) if pruebas else ()
            resultados[nombre] = _resumen(exc, _ubicacion(exc.__traceback__, preferidas, nombre))
        else:
            resultados[nombre] = None
    return resultados


def resumir(resultados: dict[str, str | None], marcas: dict[str, bool]) -> list[tuple[str, str]]:
    """(pieza, veredicto) por cada pieza de «marcas» (pieza → aún tiene «# COMPLETA:»), en el orden
    del laboratorio. Cada prueba es de la pieza de su prefijo test_<pieza>_. Veredicto: "OK",
    "sin completar" o "FALLA: <prueba>, <prueba>…"."""
    salida = []
    for pieza in sorted(marcas, key=lambda p: PIEZAS.index(p) if p in PIEZAS else 99):
        suyas = {n: e for n, e in resultados.items() if n.startswith(f"test_{pieza}_")}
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


def _imagen_anterior(exc: BaseException) -> str | None:
    """El módulo de la imagen que falta (la imagen es de una etapa anterior), si es eso."""
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        raiz = exc.name.split(".")[0]
        if raiz in DE_LA_IMAGEN:
            return raiz
    return None


def _ruta_en_el_clon(ruta: str, orq: Path) -> str:
    """La ruta tal como la ves en tu clon (platform/orchestration/…), si es del código montado."""
    try:
        return "platform/orchestration/" + Path(ruta).resolve().relative_to(orq).as_posix()
    except ValueError:
        return ruta


def cargar_definiciones(orq: Path) -> str | None:
    """Importa atlantida_orq.definiciones, como la interfaz de Dagster. None si cargan; si no, la
    línea que lo explica (sin traza)."""
    try:
        importlib.import_module("atlantida_orq.definiciones")
    except Exception as exc:
        if falta := _imagen_anterior(exc):
            return (
                f"la imagen es de una etapa anterior (no trae {falta}): ejecuta "
                "`make -C platform up` en la raíz de tu clon, que la reconstruye, y vuelve a "
                "comprobar."
            )
        if isinstance(exc, SyntaxError) and exc.filename:
            donde = f"{_ruta_en_el_clon(exc.filename, orq)}:{exc.lineno}"
            mensaje = f"{type(exc).__name__}: {exc.msg}"
        else:
            marcos = traceback.extract_tb(exc.__traceback__)
            propios = [m for m in marcos if Path(m.filename).resolve().is_relative_to(orq)]
            m = (propios or marcos or [None])[-1]
            donde = f"{_ruta_en_el_clon(m.filename, orq)}:{m.lineno}" if m else "?"
            mensaje = _resumen(exc)
        return f"las definiciones no cargan: {mensaje} ({donde})"
    return None


def _cargar_pruebas(ruta: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_piezas_l05", ruta)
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L5_PIEZA") or None)
    ap.add_argument("--orq", type=Path, default=Path(os.environ.get("L5_ORQ", "/orq")))
    ap.add_argument("--pruebas", type=Path, default=None)
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L5. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    orq = a.orq.resolve()
    pruebas = _ruta_pruebas(orq, a.pruebas)
    if pruebas is None:
        print(f"No encuentro las pruebas de las piezas ({PRUEBAS}).", file=sys.stderr)
        return 1
    os.environ.setdefault("DAGSTER_DISABLE_TELEMETRY", "1")
    # Los avisos de Dagster (APIs en beta o que cambiarán) no son del laboratorio.
    warnings.filterwarnings("ignore")
    print("Cargando las definiciones de Dagster…", flush=True)
    if error := cargar_definiciones(orq):
        print(f"\n{error}", file=sys.stderr)
        return 1
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    marcas = {}
    for p in piezas:
        fichero = Path(importlib.import_module(f"atlantida_orq.{p}").__file__)
        marcas[p] = MARCA in fichero.read_text(encoding="utf-8")
    try:
        modulo = _cargar_pruebas(pruebas)
    except Exception as exc:
        donde = _ubicacion(exc.__traceback__, (pruebas.resolve(),))
        print(f"\nLas pruebas no cargan: {_resumen(exc, donde)}", file=sys.stderr)
        return 1
    print(f"Ejecutando las pruebas de {', '.join(piezas)}…", flush=True)
    resultados = ejecutar(modulo, tuple(piezas))
    veredictos = resumir(resultados, marcas)
    ancho = max(len(p) for p, _ in veredictos)
    print("\nLaboratorio L5, parte guiada:")
    for p, v in veredictos:
        print(f"  {p:<{ancho}}  {v}")
    errores = [
        (n, e)
        for p, v in veredictos
        if v.startswith("FALLA")
        for n, e in resultados.items()
        if n.startswith(f"test_{p}_") and e
    ]
    if errores:
        print("\nPor qué falla:")
        for n, e in errores:
            print(f"  {n}: {e}")
    todo = all(v == "OK" for _, v in veredictos)
    if not todo:
        print("\nCompleta los huecos «# COMPLETA:» de cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


if __name__ == "__main__":
    sys.exit(main())
