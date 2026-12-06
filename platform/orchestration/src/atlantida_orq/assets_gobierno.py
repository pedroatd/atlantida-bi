"""El gobierno del dato como asset: publica en meta el diccionario de datos, las versiones de los
KPI y el propietario de cada capa (lo mismo que atlantida-orq gobierno), después de los marts.

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones de los assets."""

import json

import dagster as dg

from .assets_dbt import ALMACEN
from .conexiones import ruta_manifest
from .contratos import cargar_gobierno
from .recursos import Cargas, fallo

# Los marts: los assets de dbt en los esquemas marts_* (las capas que da el traductor).
_MARTS = [k for a in ALMACEN for k in a.keys if k.path[0].startswith("marts_")]
_META = {
    "diccionario": (
        "Diccionario de datos: medidas, métricas y KPI de atlantida.yml y tablas y columnas "
        "documentadas en dbt."
    ),
    "kpi_version": (
        "Versiones de cada KPI: una fila nueva cuando cambia su definición en atlantida.yml."
    ),
    "propietario": "Propietario y custodio de cada capa del DWH (contratos/gobierno.yml).",
}


@dg.multi_asset(
    name="gobierno",
    specs=[
        dg.AssetSpec(
            ["meta", t],
            group_name="gobierno",
            kinds={"postgres"},
            owners=["team:datos"],
            description=d,
            deps=_MARTS,
        )
        for t, d in _META.items()
    ],
    description="Publica en meta el gobierno del dato (lo mismo que atlantida-orq gobierno).",
)
def gobierno(context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]):
    from atlantida_def import cargar_definicion

    from .gobierno import publicar

    try:
        r = publicar(
            cargas.config.url_dwh,
            cargar_definicion(),
            json.loads(ruta_manifest().read_text(encoding="utf-8")),
            cargar_gobierno(),
        )
    except NotImplementedError as exc:  # una pieza del L6 sin completar: una línea, sin traza
        raise dg.Failure(
            description=f"sin completar: {exc}".splitlines()[0],
            allow_retries=False,
        ) from None
    except Exception as exc:  # incluye psycopg y duckdb: ningún mensaje sin enmascarar
        raise fallo(exc, cargas.secretos()) from None
    yield dg.MaterializeResult(asset_key=["meta", "diccionario"], metadata={"entradas": r.entradas})
    yield dg.MaterializeResult(
        asset_key=["meta", "kpi_version"], metadata={"versiones_nuevas": r.versiones_nuevas}
    )
    yield dg.MaterializeResult(asset_key=["meta", "propietario"], metadata={"capas": r.capas})
