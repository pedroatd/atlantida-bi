"""Lakehouse ligero (capítulo 12, laboratorio L7): los marts exportados a Parquet (formato abierto
y columnar) y una base DuckDB con una tabla por relación, para analizarlos sin la plataforma.
Lee como bi_reader (el rol de los paneles: solo marts y ml). No usa extensiones de DuckDB (la de
PostgreSQL se descargaría de Internet): lee con psycopg y escribe con pyarrow, con un esquema
Arrow explícito sacado del catálogo. El directorio de destino se sustituye de una vez: quien lo
esté leyendo nunca ve una exportación a medias."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
from psycopg import sql

ESQUEMAS_EXPORTADOS = (
    "marts_core",
    "marts_revenue",
    "marts_marketing",
    "marts_experiencia",
    "marts_kpi",
    "ml",
)
_TIPOS = {
    "bigint": pa.int64(), "integer": pa.int32(), "smallint": pa.int16(), "boolean": pa.bool_(),
    "text": pa.string(), "date": pa.date32(), "double precision": pa.float64(),
    "real": pa.float32(), "timestamp with time zone": pa.timestamp("us", tz="UTC"),
    "timestamp without time zone": pa.timestamp("us"),
}  # fmt: skip


def tipo_arrow(tipo_pg: str) -> tuple[pa.DataType, str]:
    """(tipo Arrow, conversión SQL) para un tipo de format_type(). numeric sin precisión pasa a
    double (puede no caber en decimal128); los tipos sin equivalente (json, arrays), a texto."""
    if m := re.fullmatch(r"numeric\((\d+),(\d+)\)", tipo_pg):
        return pa.decimal128(int(m[1]), int(m[2])), ""
    if tipo_pg == "numeric":
        return pa.float64(), "::double precision"
    if tipo_pg.startswith("character varying") or tipo_pg.startswith("character("):
        return pa.string(), ""
    if tipo_pg in _TIPOS:
        return _TIPOS[tipo_pg], ""
    return pa.string(), "::text"


@dataclass(frozen=True)
class Informe:
    filas: dict[str, int]
    duckdb: Path


def _relaciones(c: psycopg.Connection, esquemas: Sequence[str]) -> list[tuple[str, str]]:
    return c.execute(
        "select n.nspname, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = any(%s) and c.relkind in ('r', 'v', 'm', 'p') "
        "and has_table_privilege(c.oid, 'select') order by 1, 2",
        (list(esquemas),),
    ).fetchall()


def _columnas(c: psycopg.Connection, esquema: str, tabla: str) -> list[tuple[str, str]]:
    return c.execute(
        "select a.attname, format_type(a.atttypid, a.atttypmod) from pg_attribute a "
        "where a.attrelid = (quote_ident(%s) || '.' || quote_ident(%s))::regclass "
        "and a.attnum > 0 and not a.attisdropped order by a.attnum",
        (esquema, tabla),
    ).fetchall()


def _exportar_relacion(
    c: psycopg.Connection, esquema: str, tabla: str, ruta: Path, lote: int, n: int
) -> int:
    columnas = [(n, *tipo_arrow(t)) for n, t in _columnas(c, esquema, tabla)]
    esquema_arrow = pa.schema([pa.field(n, t) for n, t, _ in columnas])
    seleccion = sql.SQL(", ").join(
        sql.SQL("{}{}").format(sql.Identifier(n), sql.SQL(conv)) for n, _, conv in columnas
    )
    ruta.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    # nombre corto: el de un cursor de servidor no puede pasar de 63 bytes
    with (
        c.cursor(name=f"exportar_{n}") as cur,
        pq.ParquetWriter(ruta, esquema_arrow, compression="zstd") as escritor,
    ):
        cur.itersize = lote
        cur.execute(
            sql.SQL("select {} from {}.{}").format(
                seleccion, sql.Identifier(esquema), sql.Identifier(tabla)
            )
        )
        while filas := cur.fetchmany(lote):
            columnas_datos = list(zip(*filas, strict=True))
            escritor.write_table(
                pa.Table.from_arrays(
                    [
                        pa.array(col, type=t)
                        for col, (_, t, _) in zip(columnas_datos, columnas, strict=True)
                    ],
                    schema=esquema_arrow,
                )
            )
            total += len(filas)
    return total


def _duckdb(carpeta: Path, relaciones: Sequence[str]) -> Path:
    import duckdb

    ruta = carpeta / "atlantida.duckdb"
    with duckdb.connect(str(ruta)) as d:
        d.execute("set memory_limit = '512MB'")
        d.execute("set threads = 2")
        d.execute("set preserve_insertion_order = false")
        for rel in relaciones:
            esquema, tabla = rel.split(".")
            parquet = str(carpeta / "parquet" / esquema / f"{tabla}.parquet").replace("'", "''")
            d.execute(f'create schema if not exists "{esquema}"')
            d.execute(
                f'create table "{esquema}"."{tabla}" as select * from read_parquet(\'{parquet}\')'
            )
    return ruta


def exportar(
    url_lector: str,
    destino: Path,
    esquemas: Sequence[str] = ESQUEMAS_EXPORTADOS,
    lote: int = 50_000,
) -> Informe:
    nuevo = destino.with_name(destino.name + ".nuevo")
    viejo = destino.with_name(destino.name + ".viejo")
    shutil.rmtree(nuevo, ignore_errors=True)
    nuevo.mkdir(parents=True)
    try:
        filas: dict[str, int] = {}
        with psycopg.connect(url_lector) as c:
            # Una sola transacción de solo lectura y lectura repetible: todas las relaciones salen
            # de la misma foto aunque el pipeline esté escribiendo.
            c.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            c.read_only = True
            c.execute("set time zone 'UTC'")
            for n, (esquema, tabla) in enumerate(_relaciones(c, esquemas)):
                ruta = nuevo / "parquet" / esquema / f"{tabla}.parquet"
                filas[f"{esquema}.{tabla}"] = _exportar_relacion(c, esquema, tabla, ruta, lote, n)
        _duckdb(nuevo, list(filas))
        (nuevo / "manifiesto.json").write_text(
            json.dumps({"exportado_en": datetime.now(UTC).isoformat(), "filas": filas}, indent=2),
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(nuevo, ignore_errors=True)
        raise
    shutil.rmtree(viejo, ignore_errors=True)
    if destino.exists():
        destino.rename(viejo)
    nuevo.rename(destino)
    shutil.rmtree(viejo, ignore_errors=True)
    return Informe(filas, destino / "atlantida.duckdb")
