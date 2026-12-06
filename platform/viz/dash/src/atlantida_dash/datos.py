"""Lectura del almacén para Dash, solo con bi_reader (solo lectura, 60 s). Si el almacén no
responde (make up), tarda más de 60 s (espera y recarga) o aún no tiene marts (make pipeline),
DatosNoDisponibles con un mensaje que dice qué hacer (sin claves).
cargar() sin URL guarda lo leído TTL_SEGUNDOS por proceso: recargar varias pestañas no repite las
consultas; los errores no se guardan (en cuanto el almacén responde, la página lo muestra)."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote

import pandas as pd
import psycopg

TTL_SEGUNDOS = 60.0
_cache: dict = {}
_cerrojo = threading.Lock()


class DatosNoDisponibles(Exception):
    pass


@dataclass
class Datos:
    logro: pd.DataFrame
    criterios: pd.DataFrame
    kpis_anuales: pd.DataFrame
    anio_evaluado: int
    # comisiones, marketing atribuido y habitaciones del año evaluado en los meses con cierre
    # (cadena): el what-if lleva la cuota directa al CAC y al GOPPAR con ellos
    canal: dict = field(default_factory=dict)


def url_lector() -> str:
    """URL de bi_reader; nunca se imprime ni se registra (lleva la clave)."""
    env = os.environ.get
    usuario = quote(env("BI_READER_USER", "bi_reader"), safe="")
    clave = quote(env("BI_READER_PASSWORD", ""), safe="")
    puerto = env("DWH_PORT_INTERNO") or env("DWH_PORT") or "5434"
    host, base = env("DWH_HOST", "127.0.0.1"), env("DWH_DB", "dwh")
    return f"postgresql://{usuario}:{clave}@{host}:{puerto}/{base}"


def _df(c, sql: str, params=()) -> pd.DataFrame:
    cur = c.execute(sql, params)
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


def limpiar_cache() -> None:
    with _cerrojo:
        _cache.clear()


def cargar(url: str | None = None) -> Datos:
    """Datos del almacén. Sin URL (la aplicación), con caché de TTL_SEGUNDOS por proceso."""
    if url is not None:
        return _leer(url)
    with _cerrojo:  # una sola lectura a la vez: las recargas simultáneas esperan a la primera
        ahora = time.monotonic()
        if _cache and ahora - _cache["momento"] < TTL_SEGUNDOS:
            return _cache["datos"]
        d = _leer(url_lector())
        _cache.update(momento=time.monotonic(), datos=d)
        return d


def _leer(url: str) -> Datos:
    # Como en el capítulo del L10 (Errores frecuentes): si el almacén no responde, make up; si
    # responde y le faltan los marts, make pipeline.
    try:
        conexion = psycopg.connect(url, connect_timeout=5)
    except psycopg.Error as e:
        if "password authentication failed" in str(e):  # el texto, nunca en el mensaje
            raise DatosNoDisponibles(
                "El almacén rechaza la clave de bi_reader: pon en BI_READER_PASSWORD de "
                "platform/.env la clave con la que se creó el almacén y recarga la página."
            ) from None
        raise DatosNoDisponibles(
            "El almacén no responde: ejecuta make -C platform up y recarga la página "
            f"({type(e).__name__})."
        ) from None
    try:
        with conexion as c:
            logro = _df(c, "select * from marts_kpi.objetivo_logro")
            criterios = _df(c, "select * from marts_kpi.objetivo_criterio")
            # el año evaluado sale del almacén: los periodos YTD son los de periodo_base y
            # periodo_evaluado, así que el mayor es el evaluado
            anio = c.execute(
                "select max(anio) from marts_kpi.kpi_periodo where tipo_periodo = 'ytd'"
            ).fetchone()[0]
            if anio is None:
                raise DatosNoDisponibles(
                    "El almacén aún no tiene periodos calculados: ejecuta make -C platform "
                    "pipeline y recarga la página."
                )
            kpis = _df(
                c,
                "select ambito, kpi, valor from marts_kpi.kpi_periodo where periodo_id = %s",
                (str(anio),),
            )
            fila = c.execute(
                "select sum(comisiones), sum(coste_marketing_atribuido), "
                "sum(habitaciones_disponibles) from marts_kpi.kpi_base_diaria "
                "where con_costes and fecha >= make_date(%s, 1, 1) "
                "and fecha < make_date(%s + 1, 1, 1)",
                (anio, anio),
            ).fetchone()
            canal = {
                k: (None if v is None else float(v))
                for k, v in zip(("comisiones", "marketing", "habitaciones"), fila, strict=True)
            }
    except psycopg.errors.QueryCanceled as e:  # statement_timeout de bi_reader: no faltan marts
        raise DatosNoDisponibles(
            "El almacén tarda más de 60 s en responder (¿hay un make -C platform pipeline en "
            f"marcha?): espera a que termine y recarga la página ({type(e).__name__})."
        ) from None
    except (
        psycopg.errors.UndefinedTable,
        psycopg.errors.UndefinedColumn,
        psycopg.errors.InvalidSchemaName,
    ) as e:
        raise DatosNoDisponibles(
            "El almacén aún no tiene los marts: ejecuta make -C platform pipeline y recarga la "
            f"página ({type(e).__name__})."
        ) from None
    except psycopg.Error as e:
        raise DatosNoDisponibles(
            "El almacén respondió con un error al leer los marts: recarga la página; si se "
            f"repite, ejecuta make -C platform pipeline ({type(e).__name__})."
        ) from None
    return Datos(logro, criterios, kpis, anio, canal)
