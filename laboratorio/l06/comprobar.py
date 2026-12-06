"""Comprobador de la parte guiada del laboratorio L6 (make -C platform l6-comprobar).

Ejecuta las pruebas de las tres piezas de la capa gobierno que completas en el laboratorio
(esquema.py, privacidad.py y versiones.py, en platform/orchestration/src/atlantida_orq/) sobre el
código de tu clon, sin reconstruir la imagen ni ejecutar cargas ni dbt: el contenedor monta
platform/orchestration por delante del paquete instalado. Después resume, por pieza, una línea:

    esquema     OK
    privacidad  FALLA: test_privacidad_texto_corto
    versiones   sin completar

«sin completar» quiere decir que la pieza aún tiene alguna marca «# COMPLETA»: bórrala cuando
resuelvas su hueco. Debajo dice por qué falla cada prueba (su error, resumido, y la línea de la
prueba). Sale con 0 si las tres piezas están en OK y con 1 si no.

Revisa también la forma de tus pruebas de origen (platform/dbt/pruebas/origen/): la etiqueta
defectos_origen y severity='warn' en su config, las líneas «-- Regla:» y «-- Dimensión:», que no
sean la plantilla sin tocar, que haya al menos tres y que ninguna esté en models/. Nunca juzga si
la regla acierta. Sin PIEZA, lo que encuentre es un AVISO que no cambia la salida; con
PIEZA=origen, solo revisa eso y sale con 1 si hay algo que arreglar.

Antes de las pruebas de las piezas carga las definiciones de Dagster (atlantida_orq.definiciones),
como hace la interfaz. Si no cargan (un error de sintaxis, por ejemplo), lo dice en una línea con
el fichero y la línea, y sale con 1.

Uso: python comprobar.py [--pieza PIEZA] [--orq DIR] [--pruebas FICHERO] [--dbt-pruebas DIR]
[--dbt-modelos DIR] (PIEZA también en la variable L6_PIEZA; DIR, la carpeta platform/orchestration,
por omisión /orq, la del contenedor; las carpetas de dbt, por omisión /dbt-pruebas y /dbt-models).
Las pruebas son funciones test_<pieza>_… sin fixtures: no hace falta pytest.

Reutiliza, tal cual, las funciones del comprobador del L5 (../l05/comprobar.py) que no dependen de
sus piezas: ejecutar las pruebas y cargar las definiciones."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import re
import sys
import warnings
from pathlib import Path
from types import ModuleType

PIEZAS = ("esquema", "privacidad", "versiones")  # en el orden del laboratorio
ORIGEN = "origen"  # las pruebas de origen: sin esqueleto, solo se revisa su forma
MARCA = "# COMPLETA:"  # la de cada hueco (los comentarios la citan sin los dos puntos)
PRUEBAS = "test_piezas_l06.py"
ANCHO = max(len(p) for p in (*PIEZAS, ORIGEN))
MAX_ERROR = 300
PLANTILLA = "laboratorio/l06/plantillas/origen/plantilla_origen.sql"
EN_EL_CLON = {"pruebas": "platform/dbt/pruebas", "modelos": "platform/dbt/models"}
ETIQUETA = "defectos_origen"
SIN_TOCAR = "CAMBIA"  # lo que marca la plantilla en lo que hay que cambiar
MINIMO = 3
SIN_PRUEBAS = (
    f"sin pruebas (copia la plantilla {PLANTILLA} a {EN_EL_CLON['pruebas']}/{ORIGEN}/ y escribe "
    "al menos tres)"
)
_COMENTARIO_JINJA = re.compile(r"\{#.*?#\}", re.S)
_CONFIG = re.compile(r"\{\{-?\s*config\s*\((.*?)\)\s*-?\}\}", re.S)
_SEVERIDAD = re.compile(r"""severity\s*=\s*['"](\w+)['"]""")


def _cargar_l5() -> ModuleType:
    """El comprobador del L5, cargado por su ruta (laboratorio/l05/comprobar.py), sin cambiarlo."""
    ruta = Path(__file__).resolve().parents[1] / "l05" / "comprobar.py"
    spec = importlib.util.spec_from_file_location("comprobar_l05_para_l06", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_L5 = _cargar_l5()
# Del L5, tal cual: no dependen de sus piezas (ejecutar recibe siempre las del L6).
ejecutar = _L5.ejecutar
cargar_definiciones = _L5.cargar_definiciones
_ubicacion = _L5._ubicacion


def _resumen(exc: BaseException, donde: str = "") -> str:
    lineas = str(exc).strip().splitlines()
    texto = type(exc).__name__ + (f": {lineas[0]}" if lineas else "")
    if len(texto) > MAX_ERROR:
        texto = texto[: MAX_ERROR - 1] + "…"
    return texto + (f" ({donde})" if donde else "")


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


def _cargar_pruebas(ruta: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_piezas_l06", ruta)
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


# --- Pruebas de origen: solo la forma ------------------------------------------------------------


def _sql(carpeta: Path) -> list[Path]:
    return sorted(carpeta.rglob("*.sql")) if carpeta.is_dir() else []


def _forma(texto: str, ruta: str) -> list[str]:
    """Lo que falta en la forma de una prueba de origen (nunca su contenido)."""
    texto = _COMENTARIO_JINJA.sub("", texto)  # dbt no ejecuta los comentarios de Jinja
    if SIN_TOCAR in texto:
        return [f"{ruta}: es la plantilla sin tocar (cambia todo lo marcado con {SIN_TOCAR})"]
    problemas = []
    config = " ".join(_CONFIG.findall(texto))
    if not re.search(rf"tags\s*=.*['\"]{ETIQUETA}['\"]", config, re.S):
        problemas.append(f"{ruta}: sin la etiqueta {ETIQUETA} en su config (tags=['{ETIQUETA}'])")
    if (severidad := _SEVERIDAD.search(config)) is None:
        problemas.append(
            f"{ruta}: sin severity='warn' en su config (sin ella, dbt la trata como un error)"
        )
    elif severidad.group(1).lower() != "warn":
        problemas.append(
            f"{ruta}: severidad «{severidad.group(1)}»; una prueba de origen avisa sin parar la "
            "carga: severity='warn'"
        )
    for linea in ("-- Regla:", "-- Dimensión:"):
        if not re.search(rf"^[ \t]*{re.escape(linea)}[ \t]*\S", texto, re.M):
            problemas.append(f"{ruta}: sin la línea «{linea}» (con lo que dice)")
    return problemas


def revisar_origen(pruebas: Path, modelos: Path) -> list[str]:
    """Los problemas de forma de las pruebas de origen (pruebas: la carpeta platform/dbt/pruebas;
    modelos: platform/dbt/models), con el fichero tal como lo ves en tu clon. Lista vacía si no
    hay nada que arreglar; SIN_PRUEBAS si aún no hay ninguna. No juzga si la regla acierta."""
    origen = pruebas / ORIGEN
    ficheros = _sql(origen)
    problemas = []
    if not ficheros:
        problemas.append(SIN_PRUEBAS)
    elif len(ficheros) < MINIMO:
        n = len(ficheros)
        problemas.append(
            f"{EN_EL_CLON['pruebas']}/{ORIGEN}/: {n} prueba{'s' if n != 1 else ''}; escribe al "
            "menos tres, una regla en cada una"
        )
    for f in ficheros:
        ruta = f"{EN_EL_CLON['pruebas']}/{ORIGEN}/{f.relative_to(origen).as_posix()}"
        problemas += _forma(f.read_text(encoding="utf-8", errors="replace"), ruta)
    for f in _sql(modelos):
        texto = _COMENTARIO_JINJA.sub("", f.read_text(encoding="utf-8", errors="replace"))
        if ETIQUETA in texto:
            ruta = f"{EN_EL_CLON['modelos']}/{f.relative_to(modelos).as_posix()}"
            problemas.append(
                f"{ruta}: una prueba de origen ({ETIQUETA}) en models/, donde dbt la toma por un "
                f"modelo: muévela a {EN_EL_CLON['pruebas']}/{ORIGEN}/"
            )
    return problemas


def _fila(pieza: str, veredicto: str) -> str:
    return f"  {pieza:<{ANCHO}}  {veredicto}"


def _solo_origen(problemas: list[str]) -> int:
    print("Revisando la forma de tus pruebas de origen…")
    print("\nLaboratorio L6, parte guiada:")
    if not problemas:
        print(_fila(ORIGEN, "OK"))
        print("\nLa forma es la pedida; si cada regla acierta lo explicas en tu entrega.")
        return 0
    print(_fila(ORIGEN, f"FALLA: {len(problemas)} cosa{'s' if len(problemas) != 1 else ''} que "
                        "arreglar"))  # fmt: skip
    print("\nQué arreglar:")
    for p in problemas:
        print(f"  {p}")
    return 1


def _avisos_de_origen(problemas: list[str]) -> None:
    if not problemas:
        print("\nPruebas de origen: con la forma pedida.")
        return
    print()
    for p in problemas:
        print(f"AVISO {ORIGEN}: {p}")
    if problemas != [SIN_PRUEBAS]:
        print(f"(Solo las pruebas de origen: make -C platform l6-comprobar PIEZA={ORIGEN}.)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L6_PIEZA") or None)
    ap.add_argument("--orq", type=Path, default=Path(os.environ.get("L6_ORQ", "/orq")))
    ap.add_argument("--pruebas", type=Path, default=None)
    ap.add_argument("--dbt-pruebas", type=Path, default=Path("/dbt-pruebas"))
    ap.add_argument("--dbt-modelos", type=Path, default=Path("/dbt-models"))
    a = ap.parse_args(argv)
    if a.pieza and a.pieza not in (*PIEZAS, ORIGEN):
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L6. Las piezas son: "
            f"{', '.join((*PIEZAS, ORIGEN))} (PIEZA=<pieza>, o nada para todas).",
            file=sys.stderr,
        )
        return 2
    origen = revisar_origen(a.dbt_pruebas, a.dbt_modelos)
    if a.pieza == ORIGEN:
        return _solo_origen(origen)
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
    print("\nLaboratorio L6, parte guiada:")
    for p, v in veredictos:
        print(_fila(p, v))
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
    if not a.pieza:
        _avisos_de_origen(origen)
    todo = all(v == "OK" for _, v in veredictos)
    if not todo:
        print("\nCompleta los huecos «# COMPLETA:» de cada pieza y vuelve a comprobar.")
    return 0 if todo else 1


if __name__ == "__main__":
    sys.exit(main())
