"""Comprobador del catálogo y de las instantáneas de tus fuentes externas (laboratorio L2).

Sin red, mira:

- que el catálogo `fuentes.yml` está completo: cada fuente con `nombre`, `proveedor`, `url`,
  `formato` (csv o json), `licencia`, `atribucion`, `frecuencia` (diaria, semanal, mensual,
  trimestral, anual, irregular o unica), `grano`, `clave` y `union`, sin ningún «COMPLETA», y
  con `clave_api` (si la lleva) como nombre de una variable de `.env`, nunca la clave;
- que cada unión cubre la clave de la fuente: si no, cada fila de tus datos casa con varias
  de la fuente y la unión multiplica las filas (un AVISO);
- que cada fuente tiene su crudo y su CSV en `externas/` y que sus huellas SHA-256 cuadran con
  las de `externas/manifiesto.json` (lo crudo y lo convertido no se editan a mano);
- que las columnas de `clave` y de `union` están en el CSV y que la clave no se repite; con una
  fecha en la clave (un día AAAA-MM-DD, un mes AAAA-MM o un año), informa de los periodos sin
  ninguna fila entre el primero y el último (un hueco temporal de la fuente).

Con `--datos` (tus CSV, por omisión los del kit del L3), informa además de la **cobertura de
cada unión**: qué parte de los valores distintos de tu columna está en la fuente (y, si la unión
es de varias columnas, de sus combinaciones). Por debajo del 50 %, un AVISO. No muestra tus
valores. Si tu tabla no es un CSV de DATOS (tus datos están en una base), lo dice con un AVISO:
mídela con una consulta.

Uso (lo hace `make comprobar [DATOS=…]`):

    python comprobar_fuentes.py --fuentes fuentes.yml --raiz . [--datos ../l03-kit/datos]

Una línea FALLO, AVISO o INFO por punto y, al final, una OK si no hay fallos. Sale con 1 si hay
algún FALLO y con 0 si no.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

import yaml

CAMPOS = (
    "nombre",
    "proveedor",
    "url",
    "formato",
    "licencia",
    "atribucion",
    "frecuencia",
    "grano",
    "clave",
    "union",
)
FORMATOS = ("csv", "json")
FRECUENCIAS = ("diaria", "semanal", "mensual", "trimestral", "anual", "irregular", "unica")
# Forma de una columna de fecha de la clave (día, mes o año), para buscar periodos sin fila.
PERIODO = {
    "diaria": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "mensual": re.compile(r"^\d{4}-\d{2}$"),
    "anual": re.compile(r"^(1[89]|2[01])\d{2}$"),
}
ES_ANIO = re.compile(r"(?i)^(anio|ano|año|a_o|year|ejercicio)$|_(anio|ano|año|year)$")
MAX_PERIODOS = 100_000  # periodos como mucho entre el primero y el último
UMBRAL_COBERTURA = 50  # %
NOMBRE = re.compile(r"^[a-z][a-z0-9_]*$")
VARIABLE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
CON = re.compile(r"^[^.\s]+\.[^.\s]+$")
SECRETO = re.compile(r"(api_?key|apikey|token|clave|secret|password)", re.IGNORECASE)


@dataclass(frozen=True)
class Problema:
    nivel: Literal["FALLO", "AVISO", "INFO"]
    mensaje: str


def _vacio(v) -> bool:
    return v is None or (isinstance(v, str | list | dict) and not v)


def _pendiente(v) -> bool:
    if isinstance(v, str):
        return "COMPLETA" in v
    if isinstance(v, list):
        return any(_pendiente(x) for x in v)
    if isinstance(v, dict):
        return any(_pendiente(x) for x in v.values())
    return False


def _huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def leer_csv(ruta: Path) -> tuple[list[str], list[dict]]:
    """Cabecera y filas de un CSV (UTF-8 con o sin BOM, o cp1252; separador , ; tabulador o |)."""
    datos = ruta.read_bytes()
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("cp1252", errors="replace")
    primera = texto.split("\n", 1)[0]
    separador = max(",;\t|", key=primera.count)
    lector = csv.DictReader(io.StringIO(texto, newline=""), delimiter=separador)
    filas = list(lector)
    return list(lector.fieldnames or []), filas


# --- Catálogo ---


def _problemas_fuente(f, i: int, vistos: set[str]) -> list[Problema]:
    if not isinstance(f, dict):
        return [Problema("FALLO", f"fuente {i}: debe ser un mapa campo → valor")]
    nombre = f.get("nombre")
    quien = nombre if isinstance(nombre, str) and nombre else f"fuente {i}"
    ps: list[Problema] = []

    def fallo(m):
        ps.append(Problema("FALLO", f"{quien}: {m}"))

    if "grano" not in f and "granularidad" in f:  # el nombre de una versión anterior del kit
        f = {**f, "grano": f["granularidad"]}
        ps.append(Problema("AVISO", f"{quien}: «granularidad» se llama ahora «grano»: cámbialo"))

    for campo in CAMPOS:
        if _vacio(f.get(campo)):
            fallo(f"falta «{campo}»")
        elif _pendiente(f.get(campo)):
            fallo(f"«{campo}» está por completar (COMPLETA)")
    if isinstance(nombre, str) and nombre:
        if not NOMBRE.match(nombre):
            fallo(
                f"«nombre» {nombre!r} no vale: usa minúsculas, dígitos y _ (en el L3 será la "
                "tabla ext_<nombre>)"
            )
        elif nombre in vistos:
            fallo("hay otra fuente con el mismo «nombre»")
        vistos.add(nombre)
    if f.get("formato") and f["formato"] not in FORMATOS:
        fallo(f"«formato» {f['formato']!r} no vale: usa {' o '.join(FORMATOS)}")
    if f.get("frecuencia") and f["frecuencia"] not in FRECUENCIAS:
        fallo(f"«frecuencia» {f['frecuencia']!r} no vale: usa {', '.join(FRECUENCIAS)}")
    url = f.get("url")
    if isinstance(url, str) and url and not _pendiente(url):
        if not url.startswith(("http://", "https://")):
            fallo("«url» debe empezar por http:// o https://")
        if any(SECRETO.search(k) and v for k, v in parse_qsl(urlsplit(url).query)):
            fallo(
                "la «url» parece llevar una clave: quítala, guárdala en .env y nombra su "
                "variable en «clave_api»"
            )
    parametros = f.get("parametros")
    if parametros is not None and not isinstance(parametros, dict):
        fallo("«parametros» debe ser un mapa nombre → valor")
    elif parametros and any(SECRETO.search(str(k)) and v for k, v in parametros.items()):
        fallo(
            "«parametros» parece llevar una clave: guárdala en .env y nombra su variable en "
            "«clave_api»"
        )
    clave = f.get("clave")
    if not _vacio(clave) and (
        not isinstance(clave, list) or not all(isinstance(c, str) and c for c in clave)
    ):
        fallo("«clave» debe ser una lista de columnas del CSV de la fuente, p. ej. [fecha]")
    union = f.get("union")
    if not _vacio(union):
        bien = isinstance(union, list) and all(
            isinstance(u, dict)
            and isinstance(u.get("columna"), str)
            and u["columna"]
            and isinstance(u.get("con"), str)
            and CON.match(u["con"])
            for u in union
        )
        if not bien:
            fallo(
                "cada «union» lleva «columna» (del CSV de la fuente) y «con» (tabla.columna "
                "de tus datos), p. ej. [{columna: fecha, con: venta.fecha}]"
            )
        elif isinstance(clave, list) and not _pendiente(clave) and not _pendiente(union):
            for tabla, columnas in _uniones_por_tabla(union).items():
                faltan = [c for c in clave if c not in columnas]
                if faltan:
                    ps.append(
                        Problema(
                            "AVISO",
                            f"{quien}: la unión con {tabla} (por {', '.join(columnas)}) no cubre "
                            f"la clave [{', '.join(clave)}]: cada fila de tus datos casará con "
                            f"varias de la fuente (una por cada {', '.join(faltan)}) y la unión "
                            "multiplicará las filas; une también por esas columnas, o filtra o "
                            "agrega la fuente antes de unir",
                        )
                    )
    variable = f.get("clave_api")
    if variable is not None and (not isinstance(variable, str) or not VARIABLE.match(variable)):
        # Nunca se muestra: puede ser la clave pegada aquí por error.
        fallo(
            "«clave_api» es el NOMBRE de una variable de .env (p. ej. PROVEEDOR_CLAVE_API), "
            "no la clave. Si has pegado aquí la clave, bórrala, ponla en .env y, si ya estaba "
            "en git, pide otra al proveedor"
        )
    return ps


def _uniones_por_tabla(union: list) -> dict[str, list[str]]:
    """Las columnas de la fuente de cada unión, por tabla de tus datos (varias entradas con la
    misma tabla son una unión de varias columnas)."""
    tablas: dict[str, list[str]] = {}
    for u in union:
        tablas.setdefault(u["con"].split(".", 1)[0], []).append(u["columna"])
    return tablas


def problemas_catalogo(catalogo) -> list[Problema]:
    if not isinstance(catalogo, dict):
        return [Problema("FALLO", "fuentes.yml debe tener «version: 1» y una lista «fuentes»")]
    ps: list[Problema] = []
    if catalogo.get("version") != 1:
        ps.append(Problema("FALLO", "fuentes.yml: falta «version: 1»"))
    fuentes = catalogo.get("fuentes")
    if not isinstance(fuentes, list) or not fuentes:
        return ps + [Problema("FALLO", "fuentes.yml no tiene ninguna fuente en «fuentes»")]
    vistos: set[str] = set()
    for i, f in enumerate(fuentes, start=1):
        ps += _problemas_fuente(f, i, vistos)
    return ps


# --- Instantáneas ---


def _manifiesto(raiz: Path) -> dict | None:
    ruta = raiz / "externas/manifiesto.json"
    try:
        return json.loads(ruta.read_text(encoding="utf-8")).get("fuentes", {})
    except (FileNotFoundError, ValueError, AttributeError):
        return None


def _orden_crudo(nombre: str):
    """Clave de orden de los crudos de una fuente: instante y número de la repetición."""
    patron = re.compile(rf"^{re.escape(nombre)}-(\d{{8}}T\d{{6}}Z)(?:-(\d+))?\.(csv|json)$")

    def orden(fichero: str) -> tuple[str, int]:
        m = patron.match(fichero)
        return (m.group(1), int(m.group(2) or 1)) if m else ("", 0)

    return orden


def _problemas_instantanea(f: dict, raiz: Path, manifiesto: dict | None) -> list[Problema]:
    nombre = f["nombre"]
    entrada = (manifiesto or {}).get(nombre)
    if not entrada:
        return [
            Problema(
                "FALLO",
                f"{nombre}: no hay instantánea en externas/manifiesto.json "
                f"(make descargar FUENTE={nombre})",
            )
        ]
    ps: list[Problema] = []
    crudo = raiz / "externas" / str(entrada.get("crudo", ""))
    if not entrada.get("crudo") or not crudo.is_file():
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: falta su crudo {entrada.get('crudo')} en "
                "externas/ (recupéralo de git o make descargar)",
            )
        )
    elif _huella(crudo) != entrada.get("sha256_crudo"):
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: la huella del crudo {crudo.name} no cuadra con la "
                "del manifiesto: lo crudo no se edita a mano; recupera el "
                "versionado (git restore externas/crudo) o descarga otro",
            )
        )
    else:
        orden = _orden_crudo(nombre)
        recientes = sorted(
            (p.name for p in crudo.parent.glob(f"{nombre}-*") if orden(p.name) > orden(crudo.name)),
            key=orden,
        )
        if recientes:
            ps.append(
                Problema(
                    "AVISO",
                    f"{nombre}: hay un crudo más reciente ({recientes[-1]}) "
                    "que el del manifiesto: make reconstruir",
                )
            )
    if entrada.get("licencia") != f.get("licencia"):
        ps.append(
            Problema(
                "AVISO",
                f"{nombre}: la licencia del manifiesto no es la del catálogo "
                "(make reconstruir la actualiza)",
            )
        )
    csv_ = raiz / f"externas/{nombre}.csv"
    if not entrada.get("sha256_csv") and csv_.is_file():
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: externas/{nombre}.csv es de una instantánea anterior: la última "
                f"({entrada.get('crudo')}) no se ha convertido; completa registros() en "
                "descargar.py y ejecuta make reconstruir",
            )
        )
        return ps
    if not entrada.get("sha256_csv") or not csv_.is_file():
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: falta externas/{nombre}.csv: completa registros() "
                "en descargar.py si hace falta y ejecuta make reconstruir (o make descargar "
                "si no tienes lo crudo)",
            )
        )
        return ps
    if _huella(csv_) != entrada["sha256_csv"]:
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: la huella de externas/{nombre}.csv no cuadra con "
                "la del manifiesto: no lo edites a mano; make reconstruir lo "
                "rehace desde lo crudo",
            )
        )
    columnas, filas = leer_csv(csv_)
    if entrada.get("filas") is not None and entrada["filas"] != len(filas):
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: el manifiesto dice {entrada['filas']} filas y "
                f"{nombre}.csv tiene {len(filas)}",
            )
        )
    ps += _problemas_columnas(f, columnas, filas)
    return ps


def _problemas_columnas(f: dict, columnas: list[str], filas: list[dict]) -> list[Problema]:
    nombre = f["nombre"]
    ps: list[Problema] = []
    lista = ", ".join(columnas)
    clave = [c for c in f.get("clave") or [] if isinstance(c, str)]
    faltan = [c for c in clave if c not in columnas]
    for c in faltan:
        ps.append(
            Problema(
                "FALLO",
                f"{nombre}: la columna de «clave» {c} no está en {nombre}.csv (columnas: {lista})",
            )
        )
    for u in f.get("union") or []:
        if isinstance(u, dict) and u.get("columna") and u["columna"] not in columnas:
            ps.append(
                Problema(
                    "FALLO",
                    f"{nombre}: la columna de «union» {u['columna']} no está "
                    f"en {nombre}.csv (columnas: {lista})",
                )
            )
    if clave and not faltan:
        valores = [tuple(fila.get(c) or "" for c in clave) for fila in filas]
        vacias = sum(1 for v in valores if any(x == "" for x in v))
        if vacias:
            ps.append(
                Problema(
                    "FALLO",
                    f"{nombre}: {vacias} filas tienen vacía alguna columna de "
                    f"la clave [{', '.join(clave)}]",
                )
            )
        repetidas = {v: n for v, n in Counter(valores).items() if n > 1}
        if repetidas:
            ejemplo = ", ".join(next(iter(repetidas)))
            ps.append(
                Problema(
                    "FALLO",
                    f"{nombre}: la clave [{', '.join(clave)}] se repite: "
                    f"{len(repetidas)} valores repetidos (p. ej. {ejemplo}); "
                    "revisa el grano o añade columnas a la clave",
                )
            )
    ps += _periodos_sin_fila(f, clave, filas)
    huecos = {c: sum(1 for fila in filas if not (fila.get(c) or "").strip()) for c in columnas}
    huecos = {c: n for c, n in huecos.items() if n}
    if huecos:
        detalle = ", ".join(f"{c} ({n})" for c, n in huecos.items())
        ps.append(Problema("INFO", f"{nombre}: celdas vacías por columna: {detalle}"))
    return ps


def _siguiente(periodo: str, frecuencia: str) -> str:
    if frecuencia == "diaria":
        return (dt.date.fromisoformat(periodo) + dt.timedelta(days=1)).isoformat()
    if frecuencia == "mensual":
        a, m = map(int, periodo.split("-"))
        return f"{a + m // 12:04d}-{m % 12 + 1:02d}"
    return f"{int(periodo) + 1:04d}"


def _periodo_de(col: str, valores: set[str]) -> str | None:
    """«diaria», «mensual» o «anual» si todos los valores de la columna son días, meses o años
    (un año solo si el nombre de la columna lo dice: anio, year…)."""
    for periodo in ("diaria", "mensual", "anual"):
        if periodo == "anual" and not ES_ANIO.search(col):
            continue
        if valores and all(PERIODO[periodo].match(v) for v in valores):
            return periodo
    return None


def _periodos_sin_fila(f: dict, clave: list[str], filas: list[dict]) -> list[Problema]:
    """Con una fecha en la clave (días, meses o años): los periodos entre el primero y el último
    que no tienen ninguna fila (un hueco temporal de la fuente)."""
    if not filas:
        return []
    for col in clave:
        valores = {(fila.get(col) or "").strip() for fila in filas} - {""}
        periodo = _periodo_de(col, valores)
        if periodo is None:
            continue
        try:
            primero, ultimo = min(valores), max(valores)
            faltan, p, n = [], primero, 0
            while p <= ultimo and n < MAX_PERIODOS:
                if p not in valores:
                    faltan.append(p)
                p, n = _siguiente(p, periodo), n + 1
        except ValueError:  # 2031-02-30, 2031-13: no son fechas; ya lo dirá la cobertura
            continue
        if faltan:
            ejemplo = ", ".join(faltan[:3]) + (" …" if len(faltan) > 3 else "")
            return [
                Problema(
                    "INFO",
                    f"{f['nombre']}: {len(faltan)} periodos sin ninguna fila en {col} entre "
                    f"{primero} y {ultimo} (p. ej. {ejemplo}): ¿un hueco de la fuente, o lo que "
                    "publica (días laborables, por ejemplo)? Dilo en tu nota",
                )
            ]
        return []
    return []


# --- Cobertura de las uniones ---


def _problemas_cobertura(f: dict, raiz: Path, datos: Path) -> list[Problema]:
    nombre = f["nombre"]
    csv_ = raiz / f"externas/{nombre}.csv"
    if not csv_.is_file():
        return []
    columnas, filas = leer_csv(csv_)
    ps: list[Problema] = []
    for u in f.get("union") or []:
        if not (
            isinstance(u, dict) and u.get("columna") in columnas and CON.match(u.get("con", ""))
        ):
            continue
        tabla, columna = u["con"].split(".", 1)
        propio = datos / f"{tabla}.csv"
        if not propio.is_file():
            # Tus datos pueden estar en una base (proyecto_origen), no en un CSV: no se mide,
            # pero no bloquea (make a-l3 solo se para por un FALLO).
            ps.append(
                Problema(
                    "AVISO",
                    f"{nombre}: no se mide la cobertura de la unión con {u['con']}: {tabla} no "
                    f"es un CSV de {datos}/. Si esa tabla está en tu base, mídela con una "
                    "consulta (la de la cobertura del paso 2 de la parte guiada) y pon el "
                    "resultado en tu nota",
                )
            )
            continue
        cab, suyas = leer_csv(propio)
        if columna not in cab:
            ps.append(
                Problema(
                    "FALLO",
                    f"{nombre}: {tabla}.csv no tiene la columna {columna} "
                    f"(columnas: {', '.join(cab)})",
                )
            )
            continue
        tuyos = {(x.get(columna) or "").strip() for x in suyas} - {""}
        de_la_fuente = {(x.get(u["columna"]) or "").strip() for x in filas}
        if not tuyos:
            ps.append(Problema("AVISO", f"{nombre}: {u['con']} no tiene valores"))
            continue
        dentro = len(tuyos & de_la_fuente)
        pct = round(100 * dentro / len(tuyos))
        texto = (
            f"{nombre}: cobertura de {nombre}.{u['columna']} ← {u['con']}: {pct} % ({dentro} "
            f"de {len(tuyos)} valores distintos de {u['con']} están en la fuente)"
        )
        if pct < UMBRAL_COBERTURA:
            ps.append(
                Problema(
                    "AVISO",
                    texto + "; revisa el formato de la clave (fechas, "
                    "mayúsculas, espacios, códigos) y el periodo o ámbito que cubre",
                )
            )
        else:
            ps.append(Problema("INFO", texto))
    ps += _cobertura_de_pares(f, columnas, filas, datos)
    return ps


def _cobertura_de_pares(f: dict, columnas: list[str], filas: list[dict], datos: Path):
    """Una unión de varias columnas con la misma tabla: el 100 % en cada una no garantiza que
    estén sus combinaciones, así que se mide la de las combinaciones."""
    ps: list[Problema] = []
    validas = [
        u
        for u in f.get("union") or []
        if isinstance(u, dict) and u.get("columna") in columnas and CON.match(u.get("con", ""))
    ]
    for tabla, suyas in _uniones_por_tabla(validas).items():
        if len(suyas) < 2:
            continue
        mias = [u["con"].split(".", 1)[1] for u in validas if u["con"].startswith(f"{tabla}.")]
        propio = datos / f"{tabla}.csv"
        if not propio.is_file():
            continue
        cab, filas_mias = leer_csv(propio)
        if any(c not in cab for c in mias):
            continue

        def tuplas(fs, cols):
            ts = {tuple((x.get(c) or "").strip() for c in cols) for x in fs}
            return {t for t in ts if all(t)}

        tuyas, de_la_fuente = tuplas(filas_mias, mias), tuplas(filas, suyas)
        if not tuyas:
            continue
        dentro = len(tuyas & de_la_fuente)
        pct = round(100 * dentro / len(tuyas))
        texto = (
            f"{f['nombre']}: cobertura de las combinaciones ({', '.join(suyas)}) ← "
            f"{tabla}.({', '.join(mias)}): {pct} % ({dentro} de {len(tuyas)} combinaciones "
            "distintas de tus datos están en la fuente)"
        )
        nivel = "AVISO" if pct < UMBRAL_COBERTURA else "INFO"
        ps.append(Problema(nivel, texto + ("; cada columna puede estar y la pareja no" if
                                           nivel == "AVISO" else "")))  # fmt: skip
    return ps


def problemas(catalogo: dict, raiz: Path, datos_propios: Path | None) -> list[Problema]:
    """Todo lo que no cuadra en el catálogo y en las instantáneas de raiz/externas y, con
    `datos_propios`, la cobertura de cada unión."""
    raiz = Path(raiz)
    ps = problemas_catalogo(catalogo)
    if not isinstance(catalogo, dict) or not isinstance(catalogo.get("fuentes"), list):
        return ps
    if datos_propios is not None and not Path(datos_propios).is_dir():
        ps.append(
            Problema(
                "FALLO",
                f"no existe la carpeta DATOS={datos_propios}: fija "
                "DATOS=carpeta/con/tus/csv (por omisión, $(L3_KIT)/datos)",
            )
        )
        datos_propios = None
    manifiesto = _manifiesto(raiz)
    for f in catalogo["fuentes"]:
        if not isinstance(f, dict) or not isinstance(f.get("nombre"), str):
            continue
        if not NOMBRE.match(f["nombre"]):
            continue
        ps += _problemas_instantanea(f, raiz, manifiesto)
        if datos_propios is not None:
            ps += _problemas_cobertura(f, raiz, Path(datos_propios))
    return ps


def a_l3(catalogo: dict, raiz: Path, l3_kit: Path) -> list[Path]:
    """Copia el CSV de cada fuente del catálogo a l3_kit/datos/ext_<nombre>.csv."""
    destino = Path(l3_kit) / "datos"
    destino.mkdir(exist_ok=True)
    copiados = []
    for f in catalogo["fuentes"]:
        copia = destino / f"ext_{f['nombre']}.csv"
        shutil.copyfile(Path(raiz) / f"externas/{f['nombre']}.csv", copia)
        copiados.append(copia)
    return copiados


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Comprueba el catálogo y las instantáneas.")
    ap.add_argument("--fuentes", type=Path, default=Path("fuentes.yml"))
    ap.add_argument("--raiz", type=Path, default=Path("."), help="carpeta con externas/")
    ap.add_argument("--datos", type=Path, default=None, help="tus CSV, para la cobertura")
    ap.add_argument(
        "--a-l3",
        type=Path,
        default=None,
        metavar="L3_KIT",
        help="sin ningún FALLO, copia los CSV a L3_KIT/datos/ext_<nombre>.csv",
    )
    args = ap.parse_args(argv)
    # Una ruta con ~ que el shell no ha expandido (zsh no lo hace tras «=»): la de tu carpeta.
    for opcion in ("fuentes", "raiz", "datos", "a_l3"):
        if getattr(args, opcion) is not None:
            setattr(args, opcion, getattr(args, opcion).expanduser())
    if args.a_l3 is not None and not args.a_l3.is_dir():
        print(
            f"FALLO no existe la carpeta L3_KIT={args.a_l3}: fija L3_KIT=ruta/al/kit/del/L3 "
            "(make a-l3 L3_KIT=…)"
        )
        return 1
    try:
        catalogo = yaml.safe_load(args.fuentes.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"FALLO no existe {args.fuentes}")
        return 1
    except yaml.YAMLError as exc:
        print(f"FALLO {args.fuentes} no es YAML válido: {exc}")
        return 1
    ps = problemas(catalogo, args.raiz, args.datos)
    if args.datos is None:
        ps.append(
            Problema(
                "AVISO",
                "sin DATOS no se mide la cobertura de las uniones (make "
                "comprobar DATOS=carpeta/con/tus/csv)",
            )
        )
    for p in ps:
        print(f"{p.nivel} {p.mensaje}")
    sys.stdout.flush()
    if any(p.nivel == "FALLO" for p in ps):
        if args.a_l3 is not None:
            print(
                "FALLO no se copia nada al L3 hasta que no haya ningún FALLO (make descargar o "
                "make reconstruir y make comprobar)"
            )
        return 1
    n = len(catalogo["fuentes"])
    if args.a_l3 is not None:
        for copia in a_l3(catalogo, args.raiz, args.a_l3):
            print(f"Copiado {copia} (tabla {copia.stem})")
        print(
            f"Ahora declara cada tabla ext_<nombre> en {args.a_l3}/contrato.yml (columnas, "
            "clave, disposicion y fichero: ext_<nombre>.csv) y valídalo con make contrato en "
            "el kit del L3."
        )
        return 0
    print(f"OK catálogo e instantáneas: {n} fuente{'s' if n != 1 else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
