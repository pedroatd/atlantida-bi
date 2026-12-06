"""Esqueleto del diccionario de datos (laboratorio L1), generado desde el perfil.

Una entrada por tabla lógica y, dentro, una por columna. Una misma tabla puede estar en varias
ubicaciones del perfil (su CSV, `proyecto_origen` y `proyecto.raw`): se describe una sola vez, y
`ubicaciones` dice dónde está (eso es linaje, no otra tabla). Se agrupan por el nombre que deja
dlt («Préstamos.csv» y `raw.prestamos` son la misma); las columnas también («Fecha Alta» y
`fecha_alta`). Lo que solo sabes tú lleva «COMPLETA»: sustitúyelo por tu respuesta y comprueba
el resultado con `make comprobar`.

- Por tabla: `descripcion` (qué es), `grano` (qué representa una fila), `clave` (la lista de
  columnas que identifican cada fila) y `origen` (qué sistema o persona produce los datos y
  cómo llegan). `ubicaciones` (el CSV, o base.esquema.tabla) empareja la entrada con el perfil:
  no lo cambies, salvo para juntar en una entrada dos ubicaciones que el kit no ha sabido unir
  (un CSV con otro nombre que su tabla de raw) o separar dos que no son la misma tabla.
- Por columna: `descripcion`, `tipo_semantico` (identificador, medida, importe, fecha,
  categoría, texto libre…), `unidad` (euros, días, kg… o «-» si no tiene), `personal` (true o
  false) y `admite_nulos` (true o false: si un nulo es válido en el negocio, no si hoy los
  hay). En las columnas con pocos valores distintos, `valores`: los permitidos (una lista, o
  `"rango: mínimo–máximo"`, entre comillas), el dominio que comprobará una prueba. `tipo` es el
  que ha visto el perfilador, como referencia. Las columnas técnicas de la carga (dlt, Airbyte,
  el linaje del L3) ya van rellenas.

Uso (lo hace `make diccionario`):

    python diccionario.py --perfil perfil/perfil.json --salida diccionario.yml

Nunca pisa un diccionario que ya existe: si `--salida` está, escribe el esqueleto nuevo al lado
(`diccionario-nuevo.yml`) para que copies de él las tablas o columnas nuevas.
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import sys
from pathlib import Path

import yaml

AQUI = Path(__file__).resolve().parent
CABECERA = """\
# Diccionario de datos de tu proyecto (laboratorio L1). Generado por `make diccionario` desde
# el perfil: sustituye cada marca de completar por tu respuesta y valídalo con `make comprobar`.
# Una entrada por tabla, aunque esté en varios sitios: `ubicaciones` la empareja con el perfil.
"""
MAX_VALORES = 20  # distintos hasta los que una columna de texto parece un catálogo cerrado
TEXTO = ("texto", "text", "character", "varchar")


@functools.cache
def _perfilar():
    spec = importlib.util.spec_from_file_location("perfilar_l01_dic", AQUI / "perfilar.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _parece_categoria(c) -> bool:
    """Texto con pocos valores distintos y visibles: probablemente un catálogo cerrado."""
    return (
        not c.tecnica
        and not c.valores_ocultos
        and c.distintos is not None
        and 0 < c.distintos <= MAX_VALORES
        and str(c.tipo).lower().startswith(TEXTO)
    )


def _campos(c) -> dict:
    if c.tecnica:
        return {
            "tipo": c.tipo,
            "descripcion": "Columna técnica de la carga (dlt, Airbyte o el linaje del L3), no de "
            "los datos de origen",
            "tipo_semantico": "técnico",
            "unidad": "-",
            "personal": False,
            "admite_nulos": bool(c.nulos),
        }
    campos = {
        "tipo": c.tipo,
        "descripcion": "COMPLETA",
        "tipo_semantico": "COMPLETA: identificador, medida, fecha, categoría…",
        "unidad": "COMPLETA (o - si no tiene)",
        "personal": "COMPLETA: true o false",
        "admite_nulos": "COMPLETA: true o false",
    }
    if _parece_categoria(c):
        campos["valores"] = "COMPLETA: lista de valores permitidos, p. ej. [a, b]"
    return campos


def generar(perfiles: list) -> dict:
    """El esqueleto: una entrada por tabla lógica (las ubicaciones del perfil con el mismo
    nombre normalizado) y por columna, con COMPLETA en lo que debe rellenar el alumno."""
    m = _perfilar()
    entradas: dict[str, dict] = {}
    for t in perfiles:
        nombre = m.normalizar(t.nombre)
        e = entradas.setdefault(
            nombre,
            {
                "tabla": nombre,
                "ubicaciones": [],
                "descripcion": "COMPLETA: qué es esta tabla",
                "grano": "COMPLETA: una fila por …",
                "clave": "COMPLETA: lista de columnas, p. ej. [id]",
                "origen": "COMPLETA: qué sistema o persona la produce y cómo llega",
                "columnas": {},
            },
        )
        e["ubicaciones"].append(m.ubicacion_completa(t))
        vistas = {m.normalizar(c): c for c in e["columnas"]}
        for c in t.columnas:
            igual = vistas.get(m.normalizar(c.nombre))
            if igual is None:
                e["columnas"][c.nombre] = _campos(c)
            elif c.tipo not in str(e["columnas"][igual]["tipo"]).split(" / "):
                e["columnas"][igual]["tipo"] = f"{e['columnas'][igual]['tipo']} / {c.tipo}"
    return {"version": 1, "tablas": list(entradas.values())}


def volcar(diccionario: dict) -> str:
    return CABECERA + yaml.safe_dump(diccionario, allow_unicode=True, sort_keys=False, width=100)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--perfil", type=Path, default=Path("perfil/perfil.json"))
    ap.add_argument("--salida", type=Path, default=Path("diccionario.yml"))
    a = ap.parse_args(argv)
    if not a.perfil.is_file():
        print(f"FALLO perfil: no existe {a.perfil}; ejecuta antes make perfil", file=sys.stderr)
        return 1
    perfiles = _perfilar().leer(a.perfil)
    salida = a.salida
    if salida.exists():
        salida = salida.with_name(f"{salida.stem}-nuevo{salida.suffix}")
        print(f"AVISO {a.salida} ya existe y no se pisa: el esqueleto nuevo va a {salida}")
    salida.write_text(volcar(generar(perfiles)), encoding="utf-8")
    print(f"Esqueleto del diccionario en {salida} ({len(perfiles)} tablas): completa cada COMPLETA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
