"""El lakehouse ligero como asset: los marts (y, con la capa de IA, sus salidas en ml) exportados
a Parquet y a una base DuckDB (lo mismo que atlantida-orq exportar).

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones de los assets."""

from urllib.parse import unquote, urlsplit

import dagster as dg
from atlantida_el.cerrojo import cerrojo

from .assets_dbt import ALMACEN
from .lakehouse import ESQUEMAS_EXPORTADOS
from .recursos import Cargas, fallo

_MARTS = [k for a in ALMACEN for k in a.keys if k.path[0] in ESQUEMAS_EXPORTADOS]
_IA: list = []
from .assets_ia import ASSETS_IA, evaluacion_ia  # noqa: E402

# Las salidas de IA en ml que exporta el lakehouse (la evaluación es manual: no se espera).
_IA = [k for a in ASSETS_IA if a is not evaluacion_ia for k in a.keys if k.path[0] == "ml"]


@dg.asset(
    key=["lakehouse", "atlantida"],
    group_name="lakehouse",
    kinds={"parquet", "duckdb"},
    owners=["team:datos"],
    deps=[*_MARTS, *_IA],
    description=(
        "Marts y salidas de IA exportados a Parquet y a una base DuckDB (make lakehouse los "
        "copia a platform/lakehouse)."
    ),
)
def lakehouse(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from .lakehouse import exportar

    secretos = cargas.secretos()
    try:
        secretos["BI_READER_PASSWORD"] = unquote(urlsplit(cargas.url_lector).password or "")
        with cerrojo(
            cargas.url_lector,
            cargas.espera_cerrojo,
            avisar=context.log.info,
            variable_clave="BI_READER_PASSWORD",
            aplicacion=f"dagster {context.run.run_id[:8]} lakehouse",
        ):
            inf = exportar(cargas.url_lector, cargas.dir_lakehouse)
    except NotImplementedError as exc:  # el exportador del L7 sin completar: una línea, sin traza
        raise dg.Failure(
            description=f"sin completar: {exc}".splitlines()[0],
            allow_retries=False,
        ) from None
    except Exception as exc:  # incluye psycopg y duckdb: ningún mensaje sin enmascarar
        raise fallo(exc, secretos) from None
    return dg.MaterializeResult(
        metadata={
            "relaciones": len(inf.filas),
            "filas": sum(inf.filas.values()),
            "duckdb": dg.MetadataValue.path(str(inf.duckdb)),
        }
    )
