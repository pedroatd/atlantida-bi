"""make comparar: cada consulta de consultas/ (*.sql), con el mismo texto, en PostgreSQL (una
conexión de solo lectura) y en tu lakehouse (lakehouse/proyecto.duckdb, abierto en solo lectura).
Compara los resultados ordenados: las mismas columnas, el mismo número de filas y, fila a fila,
los mismos valores; los números, con una tolerancia relativa de 1e-9 (un double de DuckDB frente a
un numeric de PostgreSQL). Dice «iguales» o qué consulta difiere y en qué (las columnas, el
recuento o la primera fila distinta, por su posición y su columna), nunca los valores.

Las dos sesiones usan la misma zona horaria (la de PostgreSQL), para que date_trunc y los
instantes con zona den lo mismo."""

from __future__ import annotations

import argparse
import datetime as dt
import math
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from comprobar_l7 import (
    DUCKDB,
    KIT,
    Problema,
    Veredicto,
    _fallo,
    _ok,
    _primera,
    abrir_duckdb,
    conectar,
    consultas_de,
    error_de_base,
    leer_l7,
    secretos,
    sin_literales,
    sin_secretos,
)

TOLERANCIA = 1e-9


def _normal(valor):
    """Un valor comparable entre motores: números a float, instantes con zona a UTC, listas a
    tuplas."""
    if isinstance(valor, bool) or valor is None:
        return valor
    if isinstance(valor, (int, float, Decimal)):
        return float(valor)
    if isinstance(valor, dt.datetime) and valor.tzinfo is not None:
        return valor.astimezone(dt.UTC)
    if isinstance(valor, (list, tuple)):
        return tuple(_normal(v) for v in valor)
    if isinstance(valor, memoryview):
        return bytes(valor)
    return valor


def _clave(fila: Sequence) -> tuple:
    """Orden total de una fila con nulos y tipos mezclados: nulos al final de cada columna."""
    return tuple((v is None, type(v).__name__, v if v is not None else 0) for v in fila)


def _iguales(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        return math.isclose(a, b, rel_tol=TOLERANCIA, abs_tol=0.0) or a == b
    return a == b


def ordenar(filas: Sequence[Sequence]) -> list[tuple]:
    normales = [tuple(_normal(v) for v in f) for f in filas]
    try:
        return sorted(normales, key=_clave)
    except TypeError:  # tipos que no se ordenan entre sí: por su texto
        return sorted(normales, key=lambda f: tuple(repr(v) for v in f))


def comparar_resultados(
    nombre: str,
    postgres: tuple[Sequence[str], Sequence[Sequence]],
    duckdb_: tuple[Sequence[str], Sequence[Sequence]],
) -> str | None:
    """None si los dos resultados son iguales; si no, qué difiere, sin ningún valor."""
    columnas_pg, filas_pg = postgres
    columnas_dk, filas_dk = duckdb_
    if list(columnas_pg) != list(columnas_dk):
        return (
            f"{nombre}: columnas distintas (PostgreSQL: {', '.join(columnas_pg)}; DuckDB: "
            f"{', '.join(columnas_dk)})"
        )
    if len(filas_pg) != len(filas_dk):
        return f"{nombre}: {len(filas_pg)} filas en PostgreSQL y {len(filas_dk)} en DuckDB"
    for i, (a, b) in enumerate(zip(ordenar(filas_pg), ordenar(filas_dk), strict=True), 1):
        for columna, x, y in zip(columnas_pg, a, b, strict=True):
            if not _iguales(x, y):
                return (
                    f"{nombre}: la fila {i} (con las filas ordenadas) difiere en la columna "
                    f"{columna}"
                )
    return None


def ejecutar_pg(con, sql: str) -> tuple[list[str], list[tuple]]:
    cursor = con.execute(sql)
    columnas = [d.name for d in cursor.description or []]
    return columnas, cursor.fetchall()


def ejecutar_duckdb(dk, sql: str) -> tuple[list[str], list[tuple]]:
    cursor = dk.execute(sql)
    columnas = [d[0] for d in cursor.description or []]
    return columnas, cursor.fetchall()


def comparar_todas(con, consultas: Sequence[Path], ruta: Path = DUCKDB) -> list[Veredicto]:
    """Un veredicto por consulta (con la conexión de solo lectura a PostgreSQL ya abierta)."""
    import duckdb
    import psycopg

    if not consultas:
        return []
    if not ruta.is_file():
        return [_fallo("comparar", "no hay lakehouse/proyecto.duckdb: make lakehouse")]
    hallazgos = []
    zona = con.execute("show timezone").fetchone()[0]
    with abrir_duckdb(ruta) as dk:
        dk.execute("set TimeZone = ?", [zona])
        for consulta in consultas:
            nombre = f"{consulta.parent.name}/{consulta.name}"
            sql = consulta.read_text(encoding="utf-8")
            if "COMPLETA" in sql:
                hallazgos.append(_fallo("comparar", f"{nombre}: sin completar (COMPLETA)"))
                continue
            sql = sql.strip().rstrip(";")
            try:
                pg = ejecutar_pg(con, sql)
            except psycopg.Error as exc:  # en autocommit: la sesión sigue sirviendo
                texto = sin_literales(sin_secretos(_primera(exc), secretos()))
                hallazgos.append(_fallo("comparar", f"{nombre}: PostgreSQL da un error: {texto}"))
                continue
            try:
                dkr = ejecutar_duckdb(dk, sql)
            except duckdb.Error as exc:
                texto = sin_literales(_primera(exc))[:300]
                hallazgos.append(_fallo("comparar", f"{nombre}: DuckDB da un error: {texto}"))
                continue
            diferencia = comparar_resultados(nombre, pg, dkr)
            if diferencia:
                hallazgos.append(_fallo("comparar", diferencia))
            else:
                hallazgos.append(_ok("comparar", f"{nombre}: iguales ({len(pg[1])} filas)"))
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    import psycopg

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l7", type=Path, default=KIT / "l7.yml")
    args = ap.parse_args(argv)
    l7, problemas = leer_l7(args.l7)
    if l7 is None:
        for p in problemas:
            print(p)
        print("FALLO comparar: completa antes l7.yml (lakehouse.consultas)")
        return 1
    consultas = consultas_de(l7)
    if not consultas:
        print(f"FALLO comparar: no hay consultas (*.sql) en {l7.consultas}")
        return 1
    try:
        with conectar() as con:
            hallazgos = comparar_todas(con, consultas)
    except (Problema, psycopg.Error) as exc:
        print(f"FALLO comparar: {error_de_base(exc)}")
        return 1
    for h in hallazgos:
        print(h)
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO comparar: {fallos} de {len(consultas)} consultas no dan lo mismo")
        return 1
    print(f"OK comparar: las {len(consultas)} consultas dan lo mismo en PostgreSQL y en DuckDB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
