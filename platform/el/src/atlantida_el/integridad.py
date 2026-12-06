"""Integridad referencial de raw_pms: filas hijas cuya madre no está cargada.

En el PMS de origen cada columna `<tabla>_id` que apunta a otra tabla del contrato tiene su clave
ajena, así que una fila hija sin madre en raw_pms solo puede venir de la carga: con el vivo del
profesor en marcha, una reserva cambiada después del corte de la sincronización no llega, pero sus
noches (sin cambios) sí. Las relaciones salen del contrato (C3), no de una lista escrita a mano.

Los resultados se nombran por la relación (`hija.columna`), nunca por la fila: ni ids, ni valores,
ni recuentos en lo que se enseña."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import NamedTuple

import psycopg
from psycopg import sql

from .errores import error_de_conexion


class Relacion(NamedTuple):
    hija: str
    columna: str
    madre: str

    @property
    def nombre(self) -> str:
        return f"{self.hija}.{self.columna}"


def relaciones_del_contrato(contrato: dict | None = None) -> tuple[Relacion, ...]:
    """La columna `c` de la tabla `T` apunta a `M` si `c == f"{M}_id"`, `M` está en el contrato y
    `M != T` (una tabla no es madre de sí misma). Ordenadas por hija y columna."""
    if contrato is None:
        from atlantida_def import cargar_contrato

        contrato = cargar_contrato()
    return tuple(
        sorted(
            Relacion(hija, columna, columna[: -len("_id")])
            for hija, columnas in contrato.items()
            for columna in columnas
            if columna.endswith("_id")
            and columna[: -len("_id")] in contrato
            and columna[: -len("_id")] != hija
        )
    )


def contar_huerfanas(
    url_dwh: str,
    relaciones: Iterable[Relacion],
    esquema: str = "raw_pms",
    cargadas_en: Sequence[datetime] | None = None,
) -> dict[str, int]:
    """{`hija.columna`: filas} de las relaciones con filas hijas cuya columna no es nula y no
    tiene madre. Omite las relaciones con alguna tabla ausente y no mira los nulos. Con
    `cargadas_en` (los instantes de las pasadas de una carga), solo cuenta las hijas con
    `_loaded_at` en esa lista: las huérfanas de esa carga, no las que vienen de antes. El recuento
    es para las pruebas: lo que se enseña son los nombres (`nombres`)."""
    relaciones = tuple(relaciones)
    filtro = sql.SQL(" and h._loaded_at = any(%s)") if cargadas_en is not None else sql.SQL("")
    parametros = (list(cargadas_en),) if cargadas_en is not None else None
    try:
        conexion = psycopg.connect(url_dwh, connect_timeout=10)
    except psycopg.OperationalError as exc:
        raise error_de_conexion("el DWH", exc, "LOADER_PASSWORD") from None
    with conexion as c:
        existentes = {
            t
            for (t,) in c.execute(
                "select table_name from information_schema.tables where table_schema = %s",
                (esquema,),
            )
        }
        huerfanas: dict[str, int] = {}
        for r in relaciones:
            if r.hija not in existentes or r.madre not in existentes:
                continue
            (n,) = c.execute(
                sql.SQL(
                    "select count(*) from {e}.{hija} h where h.{col} is not null{filtro} and not "
                    "exists (select 1 from {e}.{madre} m where m.{col} = h.{col})"
                ).format(
                    e=sql.Identifier(esquema),
                    hija=sql.Identifier(r.hija),
                    madre=sql.Identifier(r.madre),
                    col=sql.Identifier(r.columna),
                    filtro=filtro,
                ),
                parametros,
            ).fetchone()
            if n:
                huerfanas[r.nombre] = n
    return huerfanas


def nombres(huerfanas: Mapping[str, int]) -> list[str]:
    """Los nombres de las relaciones con huérfanas, ordenados y sin recuentos."""
    return sorted(huerfanas)
