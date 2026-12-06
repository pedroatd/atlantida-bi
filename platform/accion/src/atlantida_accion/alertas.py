"""Alertas sobre los KPI (capítulos 2 y 18). Las reglas están en atlantida.yml (alertas); cuándo
salta una la decide atlantida_def.dispara. Umbral y deterioro: el KPI del último mes cerrado
(completo) de cada ámbito en marts_kpi.kpi_periodo; el deterioro lo compara con el mismo mes del
año anterior y la muestra mínima se lee en marts_kpi.kpi_metricas_base. Anomalía: días marcados
en ml.anomalia_kpi en los DIAS_ANOMALIA últimos días con dato. Cada alerta se registra una sola
vez por regla, ámbito y periodo en meta.alerta (idempotente).

ALERTAS_SIN_MUESTRA_MINIMA=1 (solo para probar la plataforma a escala reducida, como en CI, donde
ningún mes llega a la muestra mínima) hace que se ignore: nunca para analizar."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pandas as pd
import psycopg
from atlantida_def import dispara
from atlantida_def.alertas import umbral_efectivo

from . import piezas
from .conexiones import cerrojo_almacen, conectar

DIAS_ANOMALIA = 7
_NO_HOTELES = {"CADENA", "-1"}
FIRMES = ("accion_escrita", "revertida")
"""Estados que reflejan filas reales en el PMS (escritas o deshechas): ningún estado «blando»
(nueva, accion_simulada, sin_accion, saltada) los sobrescribe."""


def actualizar_estado(
    c: psycopg.Connection, alerta_ref: int | None, estado: str, detalle: str | None = None
) -> bool:
    """Cambio de estado monótono de una alerta (en la transacción de «c»): accion_escrita y
    revertida solo se sustituyen entre sí; el resto nunca las pisa. La condición va en el propio
    UPDATE, así que vale también con ejecuciones concurrentes. Devuelve si cambió."""
    if alerta_ref is None:
        return False
    condicion = "" if estado in FIRMES else " and not (estado = any(%(firmes)s))"
    return (
        c.execute(
            "update meta.alerta set estado = %(estado)s, detalle = coalesce(%(detalle)s, detalle) "
            "where id = %(id)s" + condicion,
            {"estado": estado, "detalle": detalle, "id": alerta_ref, "firmes": list(FIRMES)},
        ).rowcount
        == 1
    )


@dataclass(frozen=True)
class Disparo:
    alerta_id: str
    kpi: str
    ambito: str
    periodo_id: str
    valor: float | None
    umbral: float | None
    accion_id: str | None
    destinatario: str
    contexto: str | None = None


def _valor(v) -> float | None:
    if v is None or v is pd.NA:
        return None
    v = float(v)
    return None if math.isnan(v) else v


def _de_ambito(df: pd.DataFrame, columna: str, ambito: str) -> pd.DataFrame:
    if ambito == "cadena":
        return df[df[columna] == "CADENA"]
    return df[~df[columna].isin(_NO_HOTELES)]


def anio_anterior(periodo_id: str) -> str:
    """'2026-02' → '2025-02'."""
    anio, resto = periodo_id.split("-", 1)
    return f"{int(anio) - 1}-{resto}"


MUESTRAS_VACIAS = pd.DataFrame(columns=["periodo_id", "ambito", "metrica", "valor"])


def _numero(x: float) -> str:
    return f"{x:.4g}"


def evaluar(
    d,
    kpis: pd.DataFrame,
    anomalias: pd.DataFrame,
    muestras: pd.DataFrame | None = None,
    ignorar_muestra: bool = False,
    mes: str | None = None,
) -> list[Disparo]:
    """Pura: qué alertas saltan con estos KPI, sus muestras (métricas base por periodo y ámbito)
    y estas anomalías. Con «mes» (AAAA-MM, cerrado) las reglas mensuales se evalúan en ese mes en
    lugar del último cerrado, y las anomalías (diarias, de los últimos días) no se evalúan."""
    muestras = MUESTRAS_VACIAS if muestras is None else muestras
    disparos: list[Disparo] = []
    for a in d.alertas:
        if a.tipo in ("umbral", "deterioro"):
            todos = kpis[(kpis.kpi == a.kpi) & (kpis.tipo_periodo == a.periodo)]
            f = _de_ambito(todos[todos.completo.astype(bool)], "ambito", a.ambito)
            for ambito, g in f.groupby("ambito", sort=True):
                if mes is not None:
                    g = g[g.periodo_id == mes]
                    if g.empty:
                        continue
                ultimo = g.loc[g.periodo_id.idxmax()]
                g = f[f.ambito == ambito]
                periodos = [ultimo.periodo_id]
                referencia = None
                if a.tipo == "deterioro":
                    periodos.append(anio_anterior(ultimo.periodo_id))
                    r = g[g.periodo_id == periodos[1]]
                    referencia = _valor(r.valor.iloc[0]) if len(r) else None
                n = None
                if a.muestra_minima is not None:
                    m = muestras[
                        (muestras.ambito == ambito) & (muestras.metrica == a.muestra_minima.metrica)
                    ]
                    n = [
                        _valor(m[m.periodo_id == p].valor.iloc[0])
                        if (m.periodo_id == p).any()
                        else None
                        for p in periodos
                    ]
                valor = _valor(ultimo.valor)
                if not dispara(a, valor, referencia, n, ignorar_muestra):
                    continue
                partes = []
                if referencia is not None:
                    signo = "+" if a.sentido == "por_encima" else "−"
                    partes.append(
                        f"referencia {periodos[1]} = {_numero(referencia)} {signo} margen "
                        f"{_numero(a.margen)}"
                    )
                if n is not None:
                    partes.append(
                        f"muestra {a.muestra_minima.metrica}: "
                        + ", ".join(
                            f"{p} = {'sin dato' if x is None else _numero(x)}"
                            for p, x in zip(periodos, n, strict=True)
                        )
                        + f" (mínimo {a.muestra_minima.minimo}"
                        + ("; ignorado: ALERTAS_SIN_MUESTRA_MINIMA" if ignorar_muestra else "")
                        + ")"
                    )
                disparos.append(
                    Disparo(
                        a.id,
                        a.kpi,
                        ambito,
                        ultimo.periodo_id,
                        valor,
                        umbral_efectivo(a, referencia),
                        a.accion,
                        a.destinatario,
                        "; ".join(partes) or None,
                    )
                )
        elif mes is None:
            f = anomalias[anomalias.kpi == a.kpi]
            if f.empty:
                continue
            fechas = pd.to_datetime(f.fecha)
            desde = fechas.max() - pd.Timedelta(days=DIAS_ANOMALIA - 1)
            f = _de_ambito(f[(fechas >= desde) & f.es_anomalia.astype(bool)], "ambito", a.ambito)
            for ambito, fecha in sorted(
                {(am, pd.Timestamp(fe)) for am, fe in zip(f.ambito, f.fecha, strict=True)}
            ):
                disparos.append(
                    Disparo(
                        a.id,
                        a.kpi,
                        ambito,
                        fecha.date().isoformat(),
                        None,
                        None,
                        a.accion,
                        a.destinatario,
                    )
                )
    return disparos


def historial(
    regla, kpis: pd.DataFrame, muestras: pd.DataFrame, ignorar_muestra: bool = False
) -> pd.DataFrame:
    """La regla en cada mes cerrado: la pieza alerta del laboratorio L11 (fatiga.historial),
    cargada al usarla; sin ella, PiezaNoDisponible. make alertas no la usa."""
    return piezas.llamar("alerta", "historial", regla, kpis, muestras, ignorar_muestra)


def fatiga(h: pd.DataFrame):
    """Cuántas veces salta y su aviso (fatiga.fatiga, de la pieza alerta)."""
    return piezas.llamar("alerta", "fatiga", h)


def comprobar_mes(mes: str, kpis: pd.DataFrame) -> None:
    """«mes» es un AAAA-MM cerrado (completo) en marts_kpi.kpi_periodo; si no, ErrorAccion."""
    from .errores import ErrorAccion

    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes or ""):
        raise ErrorAccion(f"MES debe tener la forma AAAA-MM (un mes cerrado), no {mes!r}.")
    cerrados = kpis[(kpis.tipo_periodo == "mes") & kpis.completo.astype(bool)]
    if not (cerrados.periodo_id == mes).any():
        raise ErrorAccion(
            f"El mes {mes} no está cerrado (o no tiene datos) en marts_kpi.kpi_periodo: elige un "
            "mes cerrado, anterior al último corte de madurez."
        )


def metricas_de_muestra(d) -> list[str]:
    return sorted({a.muestra_minima.metrica for a in d.alertas if a.muestra_minima})


def leer(
    url_lector: str, env: Mapping[str, str] = os.environ, metricas: list[str] | tuple = ()
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """KPI mensuales, las métricas base mensuales de «metricas» (muestras) y anomalías de los
    últimos DIAS_ANOMALIA días (rol bi_reader)."""
    with conectar(url_lector, "el DWH", "BI_READER_PASSWORD", env) as c:
        k = c.execute(
            "select periodo_id, tipo_periodo, completo, ambito, kpi, valor "
            "from marts_kpi.kpi_periodo where tipo_periodo = 'mes'"
        ).fetchall()
        a = c.execute(
            "select fecha, ambito, kpi, metodo, es_anomalia from ml.anomalia_kpi "
            "where fecha >= (select max(fecha) from ml.anomalia_kpi) - %s",
            (DIAS_ANOMALIA,),
        ).fetchall()
        m = []
        if metricas:
            m = c.execute(
                "select b.periodo_id, b.ambito, b.metrica, b.valor::double precision "
                "from marts_kpi.kpi_metricas_base b "
                "join (select distinct periodo_id from marts_kpi.kpi_periodo "
                "where tipo_periodo = 'mes') p using (periodo_id) "
                "where b.metrica = any(%s)",
                (list(metricas),),
            ).fetchall()
    kpis = pd.DataFrame(
        k, columns=["periodo_id", "tipo_periodo", "completo", "ambito", "kpi", "valor"]
    )
    kpis["valor"] = pd.to_numeric(kpis["valor"], errors="coerce")
    muestras = pd.DataFrame(m, columns=list(MUESTRAS_VACIAS.columns))
    anomalias = pd.DataFrame(a, columns=["fecha", "ambito", "kpi", "metodo", "es_anomalia"])
    return kpis, muestras, anomalias


def registrar(
    url_escritor: str,
    disparos: list[Disparo],
    aplicacion: str,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> list[tuple[int, Disparo, bool]]:
    """Inserta cada disparo en meta.alerta (rol loader, bajo el cerrojo del almacén) si no estaba
    ya: devuelve (id, disparo, si es nueva)."""
    salida = []
    with cerrojo_almacen(url_escritor, aplicacion, espera, avisar, env):
        with conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as c, c.transaction():
            for x in disparos:
                fila = c.execute(
                    "insert into meta.alerta (alerta_id, kpi, ambito, periodo_id, valor, umbral, "
                    "accion_id, destinatario, contexto) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "on conflict (alerta_id, ambito, periodo_id) do nothing returning id",
                    (
                        x.alerta_id,
                        x.kpi,
                        x.ambito,
                        x.periodo_id,
                        x.valor,
                        x.umbral,
                        x.accion_id,
                        x.destinatario,
                        x.contexto,
                    ),
                ).fetchone()
                if fila:
                    salida.append((fila[0], x, True))
                else:
                    (i,) = c.execute(
                        "select id from meta.alerta "
                        "where alerta_id = %s and ambito = %s and periodo_id = %s",
                        (x.alerta_id, x.ambito, x.periodo_id),
                    ).fetchone()
                    salida.append((i, x, False))
    return salida


def estados(
    url_escritor: str, ids: list[int], env: Mapping[str, str] = os.environ
) -> dict[int, str]:
    """Estado actual en meta.alerta de cada id (rol loader)."""
    if not ids:
        return {}
    with conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as c:
        return dict(
            c.execute(
                "select id, estado from meta.alerta where id = any(%s)", (list(ids),)
            ).fetchall()
        )


def marcar(
    url_escritor: str,
    id_alerta: int,
    estado: str,
    detalle: str,
    aplicacion: str = "atlantida-accion",
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> None:
    """Cambia el estado de una alerta con su motivo (bajo el cerrojo del almacén y sin rebajar un
    estado firme: una alerta con filas escritas en el PMS no pasa a «saltada»)."""
    with cerrojo_almacen(url_escritor, aplicacion, espera, avisar, env):
        with conectar(url_escritor, "el DWH", "LOADER_PASSWORD", env) as c, c.transaction():
            actualizar_estado(c, id_alerta, estado, detalle[:500])
