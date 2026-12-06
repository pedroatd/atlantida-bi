"""Comprobador del diccionario de datos y de los hallazgos (laboratorio L1).

Mira la forma, nunca el contenido de tus respuestas:

- el diccionario cubre exactamente las tablas y columnas del perfil (ni falta ni sobra
  ninguna: cada ubicación del perfil, en una sola entrada de `ubicaciones`; las columnas se
  comparan con el nombre que deja dlt, así que «Fecha Alta» y `fecha_alta` son la misma), no le
  queda ningún «COMPLETA», `clave` es una lista de columnas de la tabla, `personal` y
  `admite_nulos` son true o false y `valores`, si está, es una lista o `"rango: mínimo–máximo"`;
- cada hallazgo tiene `tabla`, `dimension` (exactitud, completitud, consistencia, actualidad,
  unicidad o validez), `descripcion`, `evidencia` (una consulta SQL o una métrica del perfil)
  y `decision` (qué harás y en qué capa); `columna` y `alcance` (cuánto afecta: «312 filas, el
  0,4 %») son opcionales. Con el perfil, la tabla y la columna deben existir en él. Con menos de
  tres hallazgos, o todos de una sola dimensión, avisa.

Y avisa (nunca falla) de lo que conviene mirar: una `clave` con nulos o repetidos en una tabla
leída entera, una columna de categoría sin `valores` y, con `--contrato` (el `contrato.yml` del
kit del L3), una `clave` o unas columnas con `personal: true` distintas de las del contrato.

Uso (lo hacen `make comprobar` y `make comprobar-hallazgos HALLAZGOS=…`):

    python comprobar_diccionario.py --perfil perfil/perfil.json --diccionario diccionario.yml \\
        --hallazgos hallazgos.yml [--contrato ../l03-kit/contrato.yml]
    python comprobar_diccionario.py --solo-hallazgos hallazgos.yml

Una línea FALLO o AVISO por problema y, al final, una OK si no hay fallos. Sale con 1 si hay
algún FALLO y con 0 si no.
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

AQUI = Path(__file__).resolve().parent
DIMENSIONES = ("exactitud", "completitud", "consistencia", "actualidad", "unicidad", "validez")
CAMPOS_TABLA = ("descripcion", "grano", "clave", "origen")
CAMPOS_COLUMNA = ("descripcion", "tipo_semantico", "unidad", "personal", "admite_nulos")
CAMPOS_HALLAZGO = ("tabla", "dimension", "descripcion", "evidencia", "decision")
OPCIONALES_HALLAZGO = ("columna", "alcance")
MINIMO_HALLAZGOS = 3


class NoSePuedeLeer(Exception):
    """Un fichero que falta o no es YAML válido, con qué hacer."""


@dataclass(frozen=True)
class Problema:
    nivel: Literal["FALLO", "AVISO"]
    mensaje: str


def _pendiente(v) -> bool:
    return isinstance(v, str) and "COMPLETA" in v


def _vacio(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _n(nombre) -> str:
    return _perfilar().normalizar(str(nombre))


def _problemas_valores(nombre: str, col: str, campos: dict) -> list[Problema]:
    v = campos.get("valores")
    if v is None or _pendiente(v):
        semantico = campos.get("tipo_semantico")
        if v is None and isinstance(semantico, str) and "categor" in semantico.lower():
            return [
                Problema(
                    "AVISO",
                    f"{nombre}: {col} es una categoría y no dice sus «valores» permitidos "
                    '(una lista, o el texto "rango: mínimo–máximo", entre comillas)',
                )
            ]
        return []
    lista = isinstance(v, list) and v and all(isinstance(x, str | int | float | bool) for x in v)
    rango = isinstance(v, str) and v.strip().lower().startswith("rango:")
    if isinstance(v, dict):
        # «valores: rango: 0–120» no es YAML; «valores:» con «rango: 0–120» debajo es un mapa.
        return [
            Problema(
                "FALLO",
                f"{nombre}: {col}.valores es un mapa: escribe el rango como texto entre "
                f'comillas, valores: "rango: 0–120", o una lista, valores: [a, b]',
            )
        ]
    if not (lista or rango):
        return [
            Problema(
                "FALLO",
                f"{nombre}: {col}.valores debe ser una lista de valores, p. ej. [a, b], o un "
                'texto entre comillas, "rango: mínimo–máximo"',
            )
        ]
    return []


def _problemas_tabla(
    e: dict, nombre: str, columnas_perfil: dict[str, str] | None, tablas_perfil: list
) -> list[Problema]:
    """Los problemas de una entrada. `columnas_perfil`: nombre normalizado → nombre en el perfil
    de las columnas de sus ubicaciones (None sin perfil); `tablas_perfil`, sus perfiles."""
    ps: list[Problema] = []
    pendientes = [c for c in CAMPOS_TABLA if _pendiente(e.get(c))]
    for c in CAMPOS_TABLA:
        if c not in pendientes and _vacio(e.get(c)):
            ps.append(Problema("FALLO", f"{nombre}: falta «{c}»"))
    columnas = e.get("columnas")
    if not isinstance(columnas, dict):
        return ps + [Problema("FALLO", f"{nombre}: «columnas» debe ser un mapa columna → campos")]
    propias = {_n(c): c for c in columnas}
    clave = e.get("clave")
    clave_bien = False
    if "clave" not in pendientes and not _vacio(clave):
        if not isinstance(clave, list) or not clave or not all(isinstance(c, str) for c in clave):
            ps.append(
                Problema(
                    "FALLO",
                    f"{nombre}: «clave» debe ser una lista de nombres de columna, p. ej. [a, b]",
                )
            )
        else:
            ajenas = [str(c) for c in clave if _n(c) not in propias]
            if ajenas:
                ps.append(
                    Problema(
                        "FALLO",
                        f"{nombre}: la clave nombra columnas que no tiene la tabla: "
                        + ", ".join(ajenas),
                    )
                )
            else:
                clave_bien = True
    if columnas_perfil is not None:
        for n, c in columnas_perfil.items():
            if n not in propias:
                ps.append(Problema("FALLO", f"{nombre}: falta la columna {c} (está en el perfil)"))
        for n, c in propias.items():
            if n not in columnas_perfil:
                ps.append(
                    Problema("FALLO", f"{nombre}: la columna {c} sobra (no está en el perfil)")
                )
    for col, campos in columnas.items():
        if not isinstance(campos, dict):
            ps.append(Problema("FALLO", f"{nombre}: la columna {col} no tiene sus campos"))
            continue
        for c in CAMPOS_COLUMNA:
            v = campos.get(c)
            if _pendiente(v):
                pendientes.append(f"{col}.{c}")
            elif c in ("personal", "admite_nulos"):
                if not isinstance(v, bool):
                    ps.append(Problema("FALLO", f"{nombre}: {col}.{c} debe ser true o false"))
            elif _vacio(v):
                ps.append(Problema("FALLO", f"{nombre}: falta {col}.{c}"))
        if _pendiente(campos.get("valores")):
            pendientes.append(f"{col}.valores")
        ps += _problemas_valores(nombre, col, campos)
    if pendientes:
        muestra = ", ".join(pendientes[:4]) + (" …" if len(pendientes) > 4 else "")
        ps.insert(
            0,
            Problema(
                "FALLO",
                f"{nombre}: quedan {len(pendientes)} campos con COMPLETA ({muestra})",
            ),
        )
    if clave_bien:
        ps += _avisos_clave(nombre, clave, tablas_perfil)
    return ps


def _avisos_clave(nombre: str, clave: list[str], tablas_perfil: list) -> list[Problema]:
    """La clave declarada, contra el perfil de las tablas leídas enteras (sin muestra)."""
    ps: list[Problema] = []
    claves = {_n(c) for c in clave}
    for t in tablas_perfil:
        if t.muestreada or not t.filas:
            continue
        for c in t.columnas:
            if _n(c.nombre) not in claves:
                continue
            if c.nulos:
                ps.append(
                    Problema(
                        "AVISO",
                        f"{nombre}: la columna de la clave {c.nombre} tiene {c.nulos} nulos en "
                        f"{_perfilar().ubicacion_completa(t)}: una clave no admite nulos (¿es un "
                        "hallazgo?)",
                    )
                )
            elif len(claves) == 1 and c.distintos is not None and c.distintos < t.filas:
                ps.append(
                    Problema(
                        "AVISO",
                        f"{nombre}: la clave [{c.nombre}] se repite en "
                        f"{_perfilar().ubicacion_completa(t)} ({c.distintos} valores distintos "
                        f"en {t.filas} filas): ¿falta una columna en la clave, o es un hallazgo?",
                    )
                )
    return ps


def _avisos_contrato(e: dict, nombre: str, contrato: dict) -> list[Problema]:
    """La clave y los datos personales de una entrada, contra su tabla del contrato del L3."""
    t = contrato.get(_n(e.get("tabla", "")))
    columnas = e.get("columnas")
    if not isinstance(t, dict) or not isinstance(columnas, dict):
        return []
    ps: list[Problema] = []
    clave, suya = e.get("clave"), t.get("clave")
    if isinstance(clave, list) and isinstance(suya, list) and not _pendiente(clave):
        if {_n(c) for c in clave} != {_n(c) for c in suya}:  # el orden no cambia la clave
            ps.append(
                Problema(
                    "AVISO",
                    f"{nombre}: la clave {clave} no es la del contrato del L3 ({suya}): si el "
                    "perfil te ha hecho cambiar de opinión, cambia los dos y explícalo en tu nota",
                )
            )
    marcadas = {
        _n(c) for c, v in columnas.items() if isinstance(v, dict) and v.get("personal") is True
    }
    del_contrato = {_n(c) for c in t.get("personales") or []}
    if all(isinstance(v, dict) and isinstance(v.get("personal"), bool) for v in columnas.values()):
        if marcadas != del_contrato:
            detalle = []
            if marcadas - del_contrato:
                detalle.append("solo aquí: " + ", ".join(sorted(marcadas - del_contrato)))
            if del_contrato - marcadas:
                detalle.append("solo en el contrato: " + ", ".join(sorted(del_contrato - marcadas)))
            ps.append(
                Problema(
                    "AVISO",
                    f"{nombre}: las columnas con personal: true no son las «personales» del "
                    f"contrato del L3 ({'; '.join(detalle)})",
                )
            )
    return ps


def _ubicaciones(e: dict) -> list[str] | None:
    """Las ubicaciones de una entrada; también la «ubicacion» de un diccionario anterior."""
    u = e.get("ubicaciones")
    if isinstance(u, list) and u and all(isinstance(x, str) and x for x in u):
        return u
    viejo = e.get("ubicacion")
    if u is None and isinstance(viejo, str) and viejo and isinstance(e.get("tabla"), str):
        return [viejo if viejo.startswith("csv:") else f"{viejo}.{e['tabla']}"]
    return None


def _problemas_diccionario(d: dict, perfiles: list, contrato: dict | None = None):
    if not isinstance(d, dict) or d.get("version") != 1 or not isinstance(d.get("tablas"), list):
        return [Problema("FALLO", "diccionario: debe tener «version: 1» y una lista «tablas»")]
    ps: list[Problema] = []
    m = _perfilar()
    perfil = {m.ubicacion_completa(t): t for t in perfiles}
    vistas: set[str] = set()
    for i, e in enumerate(d["tablas"], start=1):
        ubicaciones = _ubicaciones(e) if isinstance(e, dict) else None
        if not isinstance(e, dict) or not isinstance(e.get("tabla"), str) or not ubicaciones:
            ps.append(
                Problema(
                    "FALLO",
                    f"diccionario: la entrada {i} no tiene «tabla» y una lista «ubicaciones»",
                )
            )
            continue
        nombre = e["tabla"]
        suyas = []
        for u in ubicaciones:
            if u in vistas:
                ps.append(Problema("FALLO", f"{nombre}: {u} está en dos entradas del diccionario"))
            elif perfiles and u not in perfil:
                ps.append(Problema("FALLO", f"{nombre}: {u} sobra (no está en el perfil)"))
            else:
                suyas.append(u)
            vistas.add(u)
        columnas = None
        if perfiles:
            columnas = {}
            for u in suyas:
                for c in perfil[u].columnas:
                    columnas.setdefault(_n(c.nombre), c.nombre)
        ps += _problemas_tabla(e, nombre, columnas, [perfil[u] for u in suyas if u in perfil])
        if contrato:
            ps += _avisos_contrato(e, nombre, contrato)
    for u in perfil:
        if u not in vistas:
            ps.append(Problema("FALLO", f"{u}: falta en el diccionario (está en el perfil)"))
    return ps


def _problemas_hallazgos(h: dict, perfiles: list) -> list[Problema]:
    if not isinstance(h, dict) or h.get("version") != 1:
        return [Problema("FALLO", "hallazgos: debe tener «version: 1» y una lista «hallazgos»")]
    lista = h.get("hallazgos")
    if lista is None:
        lista = []
    if not isinstance(lista, list):
        return [Problema("FALLO", "hallazgos: «hallazgos» debe ser una lista")]
    columnas: dict[str, set[str]] = {}
    for t in perfiles:  # por su nombre en el perfil y por el que deja dlt
        for nombre in (t.nombre, _n(t.nombre)):
            columnas.setdefault(nombre, set()).update(
                n for c in t.columnas for n in (c.nombre, _n(c.nombre))
            )
    ps: list[Problema] = []
    for i, x in enumerate(lista, start=1):
        donde = f"hallazgo {i}"
        if not isinstance(x, dict):
            campos = ", ".join(CAMPOS_HALLAZGO)
            ps.append(Problema("FALLO", f"{donde}: debe ser un mapa con {campos}"))
            continue
        for c in CAMPOS_HALLAZGO:
            if _vacio(x.get(c)):
                ps.append(Problema("FALLO", f"{donde}: falta «{c}»"))
            elif _pendiente(x.get(c)):
                ps.append(Problema("FALLO", f"{donde}: «{c}» aún dice COMPLETA"))
        sobran = sorted(set(x) - set(CAMPOS_HALLAZGO) - set(OPCIONALES_HALLAZGO))
        if sobran:
            ps.append(Problema("FALLO", f"{donde}: campos desconocidos: {', '.join(sobran)}"))
        dim = x.get("dimension")
        if not _vacio(dim) and dim not in DIMENSIONES:
            ps.append(
                Problema(
                    "FALLO",
                    f"{donde}: la dimensión «{dim}» no es ninguna de {', '.join(DIMENSIONES)}",
                )
            )
        tabla, columna = x.get("tabla"), x.get("columna")
        if perfiles and not _vacio(tabla):
            if tabla not in columnas:
                ps.append(Problema("FALLO", f"{donde}: la tabla {tabla} no está en el perfil"))
            elif columna is not None and columna not in columnas[tabla]:
                ps.append(
                    Problema("FALLO", f"{donde}: la tabla {tabla} no tiene la columna {columna}")
                )
    if len(lista) < MINIMO_HALLAZGOS:
        ps.append(
            Problema(
                "AVISO",
                f"hallazgos: hay {len(lista)}; se piden al menos tres, cada uno con su dimensión, "
                "su evidencia y tu decisión",
            )
        )
    dimensiones = {x.get("dimension") for x in lista if isinstance(x, dict)} & set(DIMENSIONES)
    if len(lista) > 1 and len(dimensiones) == 1:
        ps.append(
            Problema(
                "AVISO",
                f"hallazgos: todos son de una sola dimensión ({dimensiones.pop()}); se piden de "
                "más de una: mira el perfil con las preguntas de las demás",
            )
        )
    return ps


def problemas(
    diccionario: dict | None, hallazgos: dict | None, perfiles: list, contrato: dict | None = None
) -> list[Problema]:
    """Los problemas del diccionario (si se da) y de los hallazgos (si se dan), contrastados con
    los perfiles (si hay alguno) y con las tablas del contrato del L3 (si se da)."""
    ps: list[Problema] = []
    if diccionario is not None:
        ps += _problemas_diccionario(diccionario, perfiles, contrato)
    if hallazgos is not None:
        ps += _problemas_hallazgos(hallazgos, perfiles)
    return ps


def _yaml(ruta: Path, que: str, como_crearlo: str):
    if not ruta.is_file():
        raise NoSePuedeLeer(f"FALLO {que}: no existe {ruta}; {como_crearlo}")
    try:
        return yaml.safe_load(ruta.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        marca = getattr(exc, "problem_mark", None)
        linea = f" (línea {marca.line + 1})" if marca else ""
        raise NoSePuedeLeer(f"FALLO {que}: {ruta} no es YAML válido{linea}") from None


def tablas_del_contrato(ruta: Path) -> dict:
    """Las tablas del contrato.yml del L3 (nombre → entrada); vacío si no se puede leer."""
    try:
        contrato = yaml.safe_load(Path(ruta).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        print(f"AVISO contrato: no se puede leer {ruta}; no se compara con él")
        return {}
    tablas = contrato.get("tablas") if isinstance(contrato, dict) else None
    return {str(k): v for k, v in tablas.items()} if isinstance(tablas, dict) else {}


@functools.cache
def _perfilar():
    spec = importlib.util.spec_from_file_location("perfilar_l01_comp", AQUI / "perfilar.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--perfil", type=Path, default=Path("perfil/perfil.json"))
    ap.add_argument("--diccionario", type=Path, default=Path("diccionario.yml"))
    ap.add_argument("--hallazgos", type=Path, default=Path("hallazgos.yml"))
    ap.add_argument("--solo-hallazgos", type=Path, help="valida solo el formato de este fichero")
    ap.add_argument("--contrato", type=Path, help="contrato.yml del kit del L3, para comparar")
    a = ap.parse_args(argv)
    try:
        if a.solo_hallazgos is not None:
            h = _yaml(a.solo_hallazgos, "hallazgos", "créalo copiando hallazgos.yml del kit")
            ps = problemas(None, h, [])
        else:
            if not a.perfil.is_file():
                raise NoSePuedeLeer(
                    f"FALLO perfil: no existe {a.perfil}; ejecuta antes make perfil"
                )
            perfiles = _perfilar().leer(a.perfil)
            d = _yaml(a.diccionario, "diccionario", "genéralo con make diccionario")
            h = _yaml(a.hallazgos, "hallazgos", "parte de hallazgos.yml del kit")
            contrato = tablas_del_contrato(a.contrato) if a.contrato else None
            ps = problemas(d, h, perfiles, contrato)
    except NoSePuedeLeer as exc:
        print(exc)
        return 1
    for p in ps:
        print(f"{p.nivel} {p.mensaje}")
    fallos = sum(p.nivel == "FALLO" for p in ps)
    if fallos:
        sys.stdout.flush()  # el resumen, después de las líneas, también por una tubería
        print(f"\n{fallos} fallos: corrígelos y vuelve a comprobar", file=sys.stderr)
        return 1
    print(f"OK comprobación: sin fallos ({len(ps)} avisos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
