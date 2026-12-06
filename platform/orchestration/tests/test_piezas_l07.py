"""Pruebas de la pieza «lakehouse» de la parte guiada del laboratorio L7: el exportador de los
marts a Parquet y a DuckDB (lakehouse.py, en platform/orchestration/src/atlantida_orq/), en sus
dos huecos: tipo_arrow (test_lakehouse_*) y _duckdb (test_duckdb_*).

Pasan cuando la pieza está completa. Cada prueba es una función test_… con assert, sin fixtures:
las ejecuta make -C platform l7-comprobar PIEZA=lakehouse (en el contenedor de la plataforma) y
también pytest. No leen la base de datos: los Parquet los escribe cada prueba en una carpeta
temporal, con ejemplos de «Huerta Común», una red de huertos urbanos inventada (parcelas, socios,
riegos y cosechas)."""

import tempfile
from decimal import Decimal
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from atlantida_orq.lakehouse import _TIPOS, _duckdb, tipo_arrow

# --- tipo_arrow: el tipo de cada columna en Parquet (cap. 5) -------------------------------------


def test_lakehouse_tipos_de_la_tabla():
    for tipo_pg, esperado in _TIPOS.items():
        assert tipo_arrow(tipo_pg) == (esperado, ""), tipo_pg
    assert tipo_arrow("bigint") == (pa.int64(), "")
    assert tipo_arrow("date") == (pa.date32(), "")
    assert tipo_arrow("timestamp without time zone") == (pa.timestamp("us"), "")


def test_lakehouse_numeric_con_precision_es_decimal():
    # Un importe con céntimos se guarda exacto, con su precisión y su escala.
    assert tipo_arrow("numeric(12,2)") == (pa.decimal128(12, 2), "")
    assert tipo_arrow("numeric(5,0)") == (pa.decimal128(5, 0), "")
    assert tipo_arrow("numeric(38,10)") == (pa.decimal128(38, 10), "")
    tipo, _ = tipo_arrow("numeric(7,3)")
    assert pa.array([Decimal("1234.567")], type=tipo).to_pylist() == [Decimal("1234.567")]


def test_lakehouse_numeric_sin_precision_es_double_con_conversion():
    # Sin precisión, un numeric puede no caber en ningún decimal de Parquet: pasa a double, y
    # la conversión la hace PostgreSQL en el SELECT. Es un compromiso: double puede perder
    # precisión.
    tipo, conversion = tipo_arrow("numeric")
    assert tipo == pa.float64()
    assert conversion == "::double precision"


def test_lakehouse_varchar_y_char_son_texto():
    for tipo_pg in ("character varying(40)", "character varying", "character(3)", "character(1)"):
        assert tipo_arrow(tipo_pg) == (pa.string(), ""), tipo_pg


def test_lakehouse_tipo_sin_equivalente_pasa_a_texto():
    # Lo que este exportador no convierte a un tipo de Arrow equivalente sale como texto,
    # convertido en el SELECT (Parquet sí tiene JSON y listas, pero aquí no se usan).
    for tipo_pg in ("jsonb", "integer[]", "interval", "json", "uuid"):
        assert tipo_arrow(tipo_pg) == (pa.string(), "::text"), tipo_pg


def test_lakehouse_timestamptz_en_utc():
    tipo, conversion = tipo_arrow("timestamp with time zone")
    assert tipo == pa.timestamp("us", tz="UTC") and conversion == ""
    assert tipo.tz == "UTC"


# --- _duckdb: una base con una tabla por Parquet (cap. 12) ---------------------------------------

_PARCELAS = pa.table(
    {
        "parcela_id": pa.array([1, 2, 3], type=pa.int64()),
        "nombre": ["Bancal norte", "Era del pozo", "Huerto escolar"],
        "superficie_m2": pa.array([Decimal("12.50"), Decimal("30.00"), Decimal("8.25")],
                                  type=pa.decimal128(8, 2)),
    }
)  # fmt: skip
_RIEGOS = pa.table({"riego_id": pa.array([10, 11], type=pa.int32()), "litros": [120.0, 80.5]})


def _parquet(carpeta: Path, relacion: str, tabla: pa.Table) -> None:
    esquema, nombre = relacion.split(".")
    (carpeta / "parquet" / esquema).mkdir(parents=True, exist_ok=True)
    pq.write_table(tabla, carpeta / "parquet" / esquema / f"{nombre}.parquet")


def _tablas(ruta: Path) -> dict[str, int]:
    """Cada tabla de la base («esquema.tabla») con su número de filas."""
    with duckdb.connect(str(ruta), read_only=True) as d:
        nombres = d.execute(
            "select table_schema, table_name from information_schema.tables "
            "where table_catalog = current_database() order by 1, 2"
        ).fetchall()
        return {
            f"{e}.{t}": d.execute(f'select count(*) from "{e}"."{t}"').fetchone()[0]
            for e, t in nombres
        }


def test_duckdb_una_tabla_por_relacion():
    with tempfile.TemporaryDirectory() as t:
        carpeta = Path(t)
        _parquet(carpeta, "marts_huerta.dim_parcela", _PARCELAS)
        _parquet(carpeta, "marts_huerta.fct_riego", _RIEGOS)
        ruta = _duckdb(carpeta, ["marts_huerta.dim_parcela", "marts_huerta.fct_riego"])
        assert ruta.is_file() and ruta.parent == carpeta
        assert set(_tablas(ruta)) == {"marts_huerta.dim_parcela", "marts_huerta.fct_riego"}


def test_duckdb_mismas_filas_que_el_parquet():
    with tempfile.TemporaryDirectory() as t:
        carpeta = Path(t)
        _parquet(carpeta, "marts_huerta.dim_parcela", _PARCELAS)
        ruta = _duckdb(carpeta, ["marts_huerta.dim_parcela"])
        assert _tablas(ruta) == {"marts_huerta.dim_parcela": 3}
        with duckdb.connect(str(ruta), read_only=True) as d:
            filas = d.execute(
                'select parcela_id, nombre, superficie_m2 from "marts_huerta"."dim_parcela" '
                "order by parcela_id"
            ).fetchall()
        assert filas == list(zip(*_PARCELAS.to_pydict().values(), strict=True))


def test_duckdb_esquemas_separados():
    # Dos relaciones con el mismo nombre en esquemas distintos son dos tablas distintas.
    with tempfile.TemporaryDirectory() as t:
        carpeta = Path(t)
        _parquet(carpeta, "marts_huerta.resumen", _PARCELAS)
        _parquet(carpeta, "ml_huerta.resumen", _RIEGOS)
        ruta = _duckdb(carpeta, ["marts_huerta.resumen", "ml_huerta.resumen"])
        assert _tablas(ruta) == {"marts_huerta.resumen": 3, "ml_huerta.resumen": 2}


def test_duckdb_ruta_con_comilla():
    # La carpeta del lakehouse puede llevar una comilla simple (p. ej. la de una persona).
    with tempfile.TemporaryDirectory() as t:
        carpeta = Path(t) / "huerta d'Ana"
        carpeta.mkdir()
        _parquet(carpeta, "marts_huerta.fct_riego", _RIEGOS)
        ruta = _duckdb(carpeta, ["marts_huerta.fct_riego"])
        assert _tablas(ruta) == {"marts_huerta.fct_riego": 2}
