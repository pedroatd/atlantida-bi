"""Pieza del laboratorio L7: el exportador del lakehouse ligero (capítulo 12): los marts exportados
a Parquet (formato abierto y columnar, cap. 5) y una base DuckDB con una tabla por relación, para
analizarlos sin la plataforma. Lee como bi_reader (el rol de los paneles: solo marts y ml). No usa
extensiones de DuckDB (la de PostgreSQL se descargaría de Internet): lee con psycopg y escribe con
pyarrow, con un esquema Arrow explícito sacado del catálogo. El directorio de destino se sustituye
de una vez: quien lo esté leyendo nunca ve una exportación a medias.

Casi todo está hecho: qué esquemas se exportan, cómo se leen las relaciones y sus columnas del
catálogo, la escritura por lotes de cada Parquet y la sustitución atómica del destino. Te faltan
dos funciones, marcadas con «COMPLETA»:

- tipo_arrow: el tipo de cada columna en Parquet (cap. 5: un formato columnar guarda cada columna
  con un tipo; si el tipo no conserva el valor, la exportación miente o falla);
- _duckdb: la base DuckDB que permite consultar con SQL los Parquet exportados (cap. 12: el
  mismo fichero abierto lo leen dos motores distintos).

Mientras tengan su marca, lanzan NotImplementedError: el asset lakehouse y make -C platform
lakehouse fallan con una línea «sin completar: …» y la exportación anterior sigue intacta. Las
pruebas de esta pieza (test_lakehouse_* y test_duckdb_* de test_piezas_l07.py) dicen lo que se
espera; compruébalas con make -C platform l7-comprobar PIEZA=lakehouse."""

from __future__ import annotations

import json
import re  # noqa: F401 (para tipo_arrow)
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
    """(tipo Arrow, conversión SQL) para un tipo tal como lo escribe format_type() de PostgreSQL
    (p. ej. «integer», «numeric(12,2)» o «character varying(40)»). La conversión es el sufijo que
    se añade a la columna en el SELECT («::…»), o "" si no hace falta ninguna."""
    # COMPLETA: elige, para cada forma de tipo_pg, un tipo de Arrow que guarde el valor sin
    # perderlo; si Parquet no tiene un tipo equivalente, la conversión SQL que lo deja en uno que
    # sí tenga (cap. 5, tipos y formato columnar). _TIPOS ya resuelve los tipos sin parámetros;
    # te faltan los que llevan precisión o longitud entre paréntesis y los que no tienen
    # equivalente. re ya está importado. Las pruebas test_lakehouse_* dicen cada caso.
    raise NotImplementedError("completa lakehouse.tipo_arrow (laboratorio L7, pieza lakehouse)")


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
        # COMPLETA: crea en la base d una tabla «esquema».«tabla» por cada relación de la lista
        # (cada una viene como "esquema.tabla"), con el contenido del Parquet que exportar dejó en
        # carpeta/parquet/<esquema>/<tabla>.parquet: DuckDB lee Parquet directamente (cap. 12,
        # lakehouse ligero); aquí, una tabla y no una vista. Ojo con los nombres y las rutas que el
        # SQL ve como texto: una comilla simple en la ruta no debe romper la orden. Las pruebas
        # test_duckdb_* dicen cada caso.
        raise NotImplementedError("completa lakehouse._duckdb (laboratorio L7, pieza lakehouse)")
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
