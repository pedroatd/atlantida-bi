"""Previsión de ocupación por hotel y noche para los próximos 90 días (revenue management), con
tres métodos que se comparan en un backtest:

- pickup aditivo (el clásico del revenue manager): lo que ya está en cartera para cada noche
  más lo que suele entrar desde esa antelación hasta la noche (media del último año por hotel,
  día de la semana y antelación, interpolada); acotado por la cartera y por el inventario;
- AutoETS (statsforecast) sobre la serie diaria de ocupación realizada, sin mirar la cartera;
- estacional ingenuo (la misma noche de la semana anterior), la referencia que hay que batir.

«Hoy» es la última fecha de reserva del almacén (el reloj simulado). La primera noche prevista es
la siguiente al origen (horizonte 1).

Backtest con origen móvil: cada origen pasado se prevé solo con lo que se sabía ese día. La
cartera se reconstruye con las fechas de reserva y de cancelación (una reserva está en cartera en
el día d si se hizo como tarde en d y no se había cancelado en d; las fechas de estancia de una
reserva no cambian, solo su estado), las series terminan en el origen y el inventario es el
último conocido en el origen. Métricas: error absoluto medio (MAE, en puntos de ocupación) por
método y tramo de horizonte, MAE relativo a la referencia estacional ingenua (< 1: la bate),
cobertura del intervalo del 80 % e intervalo del 95 % del MAE remuestreando orígenes."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
import psycopg

from .evaluacion import Metrica
from .modo import Modo
from .registro import SIN_LLM, FichaModelo, publicar_metricas, registrar_modelo

ANTELACIONES = (0, 7, 14, 30, 60, 90)
HORIZONTE = 90
MIN_HISTORIA_DIAS = 365
METODOS = ("pickup", "autoets", "estacional_ingenuo")
REFERENCIA = "estacional_ingenuo"
TRAMOS = {"1-7": (1, 7), "8-30": (8, 30), "31-90": (31, 90)}
NIVEL = 80  # intervalos de previsión del 80 % (p10–p90)
PASO_BACKTEST = 28  # días entre orígenes del backtest (múltiplo de 7: mismos días de la semana)
REMUESTREOS = 2000
SEMILLA = 20311


class HistoriaCorta(ValueError):
    """No hay bastante historia realizada para prever (se dice y no se escribe nada)."""


def curva_pickup(historia: pd.DataFrame, origen: pd.Timestamp, dias: int = 364) -> pd.DataFrame:
    h = historia[(historia.fecha < origen) & (historia.fecha >= origen - pd.Timedelta(days=dias))]
    if h.empty or (h.fecha.max() - h.fecha.min()).days + 1 < min(dias, MIN_HISTORIA_DIAS) - 1:
        raise HistoriaCorta(
            f"Historia corta: hacen falta al menos {MIN_HISTORIA_DIAS} días de noches realizadas "
            "antes del origen para la curva de pickup."
        )
    h = h.assign(pickup=h.vendidas - h.en_cartera, dia_semana=h.fecha.dt.dayofweek)
    g = h.groupby(["hotel_id", "dia_semana", "antelacion"]).pickup
    return pd.DataFrame(
        {"medio": g.mean(), "p10": g.quantile(0.1), "p90": g.quantile(0.9)}
    ).reset_index()


def prever_pickup(
    cartera: pd.DataFrame, curva: pd.DataFrame, disponibles: pd.Series, origen: pd.Timestamp
) -> pd.DataFrame:
    c = cartera.assign(
        horizonte_dias=(cartera.fecha - origen).dt.days, dia_semana=cartera.fecha.dt.dayofweek
    )
    salida = []
    for (hotel, dia), g in c.groupby(["hotel_id", "dia_semana"]):
        k = curva[(curva.hotel_id == hotel) & (curva.dia_semana == dia)].sort_values("antelacion")
        x = np.clip(g.horizonte_dias.to_numpy(), ANTELACIONES[0], ANTELACIONES[-1])
        if k.empty:  # hotel sin noches en el último año: solo lo que ya está en cartera
            medio = p10 = p90 = np.zeros(len(g))
        else:
            medio, p10, p90 = (
                np.interp(x, k.antelacion, k[col]) for col in ("medio", "p10", "p90")
            )
        inv = float(disponibles.get(hotel, np.nan))
        cart = g.en_cartera.to_numpy(float)

        def acotar(v, cart=cart, inv=inv):
            return np.clip(cart + v, cart, inv) / inv

        salida.append(
            g[["hotel_id", "fecha", "horizonte_dias"]].assign(
                ocupacion=acotar(medio), inferior=acotar(p10), superior=acotar(p90)
            )
        )
    return (
        pd.concat(salida, ignore_index=True)
        .sort_values(["hotel_id", "fecha"])
        .reset_index(drop=True)
    )


def prever_series(
    ocupacion: pd.DataFrame, origen: pd.Timestamp, horizonte: int = HORIZONTE
) -> pd.DataFrame:
    """AutoETS y estacional ingenuo (temporada semanal) con la serie hasta el origen incluido.
    Los días sin fila de un hotel (sin inventario) se rellenan con el día anterior para que la
    serie sea diaria y termine en el origen. Configuración fija: un proceso, sin aleatoriedad."""
    from statsforecast import StatsForecast
    from statsforecast.models import AutoETS, SeasonalNaive

    o = ocupacion[ocupacion.fecha <= origen]
    series = []
    for hotel, g in o.groupby("hotel_id"):
        s = g.set_index("fecha").ocupacion.sort_index()
        s = s.reindex(pd.date_range(s.index.min(), origen, name="ds")).ffill()
        series.append(s.rename("y").reset_index().assign(unique_id=hotel))
    df = pd.concat(series, ignore_index=True)[["unique_id", "ds", "y"]]
    sf = StatsForecast(
        models=[AutoETS(season_length=7), SeasonalNaive(season_length=7)], freq="D", n_jobs=1
    )
    fc = sf.forecast(df=df, h=horizonte, level=[NIVEL]).reset_index(drop=True)
    salida = []
    for metodo, col in (("autoets", "AutoETS"), (REFERENCIA, "SeasonalNaive")):
        salida.append(
            pd.DataFrame(
                {
                    "hotel_id": fc.unique_id.astype("int64"),
                    "fecha": fc.ds,
                    "metodo": metodo,
                    "horizonte_dias": (fc.ds - origen).dt.days,
                    "ocupacion": fc[col].clip(0, 1),
                    "inferior": fc[f"{col}-lo-{NIVEL}"].clip(0, 1),
                    "superior": fc[f"{col}-hi-{NIVEL}"].clip(0, 1),
                }
            )
        )
    return pd.concat(salida, ignore_index=True)


def _intervalo_por_origen(
    g: pd.DataFrame, numerador: str, denominador: str | None, rng: np.random.Generator
) -> tuple[float, float] | None:
    """Intervalo percentil del 95 % de Σnumerador / Σdenominador (o la media del numerador)
    remuestreando orígenes enteros: las noches de un mismo origen comparten cartera y estado del
    mercado, no son independientes. Vectorizado sobre las sumas por origen."""
    sumas = g.assign(_uno=1.0).groupby("origen")[[numerador, denominador or "_uno"]].sum()
    if len(sumas) < 2:
        return None
    num, den = (sumas.iloc[:, i].to_numpy(float) for i in (0, 1))
    elegidos = rng.integers(0, len(sumas), size=(REMUESTREOS, len(sumas)))
    muestras = num[elegidos].sum(axis=1) / den[elegidos].sum(axis=1)
    return float(np.percentile(muestras, 2.5)), float(np.percentile(muestras, 97.5))


def errores(prevision: pd.DataFrame, real: pd.DataFrame) -> list[Metrica]:
    """MAE por método y tramo (1-7, 8-30, 31-90, total). Si están la referencia, los intervalos
    o el origen: MAE relativo a la referencia sobre las mismas noches, cobertura del intervalo
    del 80 % e intervalo del 95 % del MAE total por remuestreo de orígenes."""
    m = prevision.merge(real.rename(columns={"ocupacion": "real"}), on=["hotel_id", "fecha"])
    m = m.assign(error=(m.ocupacion - m.real).abs())
    claves = ["hotel_id", "fecha", "horizonte_dias"] + (["origen"] if "origen" in m else [])
    ref = m[m.metodo == REFERENCIA][claves + ["error"]].rename(columns={"error": "error_ref"})
    rng = np.random.default_rng(SEMILLA)
    salida = []
    for metodo, g in m.groupby("metodo"):
        salida.append(Metrica(f"mae_{metodo}", "total", float(g.error.mean()), len(g)))
        for tramo, (a, b) in TRAMOS.items():
            t = g[g.horizonte_dias.between(a, b)]
            if len(t):
                salida.append(Metrica(f"mae_{metodo}", tramo, float(t.error.mean()), len(t)))
        if "origen" in g:
            ic = _intervalo_por_origen(g, "error", None, rng)
            if ic:
                n = g.origen.nunique()
                salida += [
                    Metrica(f"mae_{metodo}", "total_ic95_inf", ic[0], n),
                    Metrica(f"mae_{metodo}", "total_ic95_sup", ic[1], n),
                ]
        if {"inferior", "superior"} <= set(g.columns):
            dentro = (g.real >= g.inferior - 1e-9) & (g.real <= g.superior + 1e-9)
            salida.append(
                Metrica(f"cobertura{NIVEL}_{metodo}", "total", float(dentro.mean()), len(g))
            )
        if len(ref):
            p = g.merge(ref, on=claves)
            if len(p) and p.error_ref.mean() > 0:

                def relativo(x):
                    return x.error.mean() / x.error_ref.mean()

                salida.append(
                    Metrica(f"mae_relativo_{metodo}", "total", float(relativo(p)), len(p))
                )
                for tramo, (a, b) in TRAMOS.items():
                    t = p[p.horizonte_dias.between(a, b)]
                    if len(t) and t.error_ref.mean() > 0:
                        salida.append(
                            Metrica(f"mae_relativo_{metodo}", tramo, float(relativo(t)), len(t))
                        )
                if "origen" in p:
                    ic = _intervalo_por_origen(p, "error", "error_ref", rng)
                    if ic:
                        n = p.origen.nunique()
                        salida += [
                            Metrica(f"mae_relativo_{metodo}", "total_ic95_inf", ic[0], n),
                            Metrica(f"mae_relativo_{metodo}", "total_ic95_sup", ic[1], n),
                        ]
    return salida


# Cartera al cierre del día de origen para las noches del horizonte: reservas hechas como tarde
# el origen y no canceladas en el origen (lo que el PMS mostraba ese día).
_CARTERA = """
select r.hotel_id, d::date as fecha, count(*)::float as en_cartera
from marts_core.fct_reserva as r
cross join lateral generate_series(greatest(r.fecha_llegada, %(origen)s::date + 1),
                                   r.fecha_salida - 1, interval '1 day') as d
where r.fecha_reserva <= %(origen)s
  and (r.fecha_cancelacion is null or r.fecha_cancelacion > %(origen)s)
  and r.fecha_salida > %(origen)s::date + 1 and r.fecha_llegada <= %(origen)s::date + %(h)s
  and d::date <= %(origen)s::date + %(h)s
group by 1, 2
"""
# Cartera de cada noche pasada a cada antelación ℓ (en el día noche − ℓ, siempre anterior a la
# noche): no depende del origen, así que se lee una vez para todo el backtest.
_HISTORIA = """
with noches as (
    select r.hotel_id, d::date as fecha, r.fecha_reserva, r.fecha_cancelacion
    from marts_core.fct_reserva as r
    cross join lateral generate_series(r.fecha_llegada, r.fecha_salida - 1, interval '1 day') as d
    where r.fecha_salida > %(desde)s and r.fecha_llegada < %(hasta)s
)
select n.hotel_id, n.fecha, l.antelacion,
       count(*) filter (where n.fecha_reserva <= n.fecha - l.antelacion
                        and (n.fecha_cancelacion is null
                             or n.fecha_cancelacion > n.fecha - l.antelacion))::float
           as en_cartera
from noches as n cross join unnest(%(antelaciones)s::int[]) as l(antelacion)
where n.fecha >= %(desde)s and n.fecha < %(hasta)s
group by 1, 2, 3
"""


def metricas_del_metodo(metricas: list[Metrica], metodo: str) -> list[Metrica]:
    """Las métricas de un método de la comparación (sufijo «_<metodo>»), sin el sufijo."""
    sufijo = f"_{metodo}"
    return [
        Metrica(m.metrica.removesuffix(sufijo), m.corte, m.valor, m.n)
        for m in metricas
        if m.metrica.endswith(sufijo)
    ]


@dataclass
class InformePrevision:
    origen: date | None
    filas: int
    metricas: list[Metrica]
    motivo: str | None = None


def _leer(c, sql: str, params: dict, columnas: list[str]) -> pd.DataFrame:
    df = pd.DataFrame(c.execute(sql, params).fetchall(), columns=columnas)
    return df.assign(fecha=pd.to_datetime(df.fecha)) if "fecha" in df else df


def _leer_ocupacion(c, corte: date) -> pd.DataFrame:
    o = _leer(
        c,
        "select hotel_id, fecha, disponibles, noches_vendidas "
        "from marts_core.fct_ocupacion_diaria where disponibles > 0 and fecha <= %(o)s",
        {"o": corte},
        ["hotel_id", "fecha", "disponibles", "vendidas"],
    ).astype({"hotel_id": "int64", "disponibles": float, "vendidas": float})
    return o.assign(ocupacion=(o.vendidas / o.disponibles).clip(0, 1))


def _leer_historia(c, primer_origen: pd.Timestamp, hasta: date) -> pd.DataFrame:
    """Cartera por noche y antelación de las noches que usan las curvas de todos los orígenes."""
    return _leer(
        c,
        _HISTORIA,
        {
            "desde": (primer_origen - pd.Timedelta(days=364)).date(),
            "hasta": hasta,
            "antelaciones": list(ANTELACIONES),
        },
        ["hotel_id", "fecha", "antelacion", "en_cartera"],
    ).astype({"hotel_id": "int64", "antelacion": "int64"})


def _prevision_en(
    c, origen: pd.Timestamp, ocupacion: pd.DataFrame, historia: pd.DataFrame
) -> pd.DataFrame:
    """Previsión de los tres métodos en un origen, solo con lo que se sabía ese día."""
    conocida = ocupacion[ocupacion.fecha <= origen]
    disponibles = conocida.sort_values("fecha").groupby("hotel_id").disponibles.last()
    # Rejilla completa de noches con inventario × antelaciones: una noche sin ninguna reserva en
    # cartera también cuenta (si no, la curva de pickup saldría sesgada hacia arriba en hoteles
    # pequeños).
    ventana = conocida[
        (conocida.fecha < origen) & (conocida.fecha >= origen - pd.Timedelta(days=364))
    ]
    rejilla = ventana[["hotel_id", "fecha", "vendidas"]].merge(
        pd.DataFrame({"antelacion": list(ANTELACIONES)}), how="cross"
    )
    hist = rejilla.merge(historia, on=["hotel_id", "fecha", "antelacion"], how="left").fillna(
        {"en_cartera": 0.0}
    )
    curva = curva_pickup(hist, origen)
    noches = pd.MultiIndex.from_product(
        [disponibles.index, pd.date_range(origen + pd.Timedelta(days=1), periods=HORIZONTE)],
        names=["hotel_id", "fecha"],
    )
    cartera = _leer(
        c, _CARTERA, {"origen": origen.date(), "h": HORIZONTE}, ["hotel_id", "fecha", "en_cartera"]
    ).astype({"hotel_id": "int64"})
    cartera = cartera.set_index(["hotel_id", "fecha"]).reindex(noches, fill_value=0.0).reset_index()
    pickup = prever_pickup(cartera, curva, disponibles, origen).assign(metodo="pickup")
    return (
        pd.concat([pickup, prever_series(conocida, origen)], ignore_index=True)
        .assign(origen=origen)[
            [
                "hotel_id",
                "fecha",
                "origen",
                "metodo",
                "horizonte_dias",
                "ocupacion",
                "inferior",
                "superior",
            ]
        ]
        .sort_values(["metodo", "hotel_id", "fecha"])
        .reset_index(drop=True)
    )


def _origenes_pasados(origen: pd.Timestamp, n: int) -> list[pd.Timestamp]:
    """Orígenes pasados cada PASO_BACKTEST días con sus 90 noches ya realizadas."""
    return [
        origen - pd.Timedelta(days=HORIZONTE + PASO_BACKTEST * (k - 1)) for k in range(n, 0, -1)
    ]


def metricas_del_backtest(
    backtest: list[pd.DataFrame], ocupacion: pd.DataFrame
) -> tuple[list, str | None]:
    """(métricas, motivo) de `errores` con las previsiones del backtest. Laboratorio L8: si
    `errores` es el hueco del esqueleto («completa …»), sin métricas y con el motivo «sin
    completar: …» (la previsión y la ficha se publican igual); cualquier otro error se
    propaga."""
    from .huecos import SIN_COMPLETAR, hueco_sin_completar

    if not backtest:
        return [], None
    try:
        return (
            errores(
                pd.concat(backtest, ignore_index=True),
                ocupacion[["hotel_id", "fecha", "ocupacion"]],
            ),
            None,
        )
    except NotImplementedError as exc:
        linea = hueco_sin_completar(exc)
        if linea is None:
            raise
        return [], SIN_COMPLETAR + linea


def ejecutar_prevision(url_ml: str, modo: Modo, origenes_backtest: int = 12) -> InformePrevision:
    """Sin cerrojo: lo toma quien llama (rol ml_writer)."""
    from atlantida_el.secretos import enmascarar

    from .resenas import ErrorIA

    try:
        with psycopg.connect(url_ml, application_name="atlantida-ia prever") as c:
            corte = c.execute("select max(fecha_reserva) from marts_core.fct_reserva").fetchone()[0]
            if corte is None:
                return InformePrevision(None, 0, [], "el almacén no tiene reservas")
            origen = pd.Timestamp(corte)
            pasados = _origenes_pasados(origen, origenes_backtest)
            ocupacion = _leer_ocupacion(c, corte)
            historia = _leer_historia(c, min([origen, *pasados]), corte)
            try:
                prev = _prevision_en(c, origen, ocupacion, historia)
                backtest = [_prevision_en(c, o, ocupacion, historia) for o in pasados]
            except HistoriaCorta as exc:
                return InformePrevision(corte, 0, [], str(exc))
            metricas, motivo = metricas_del_backtest(backtest, ocupacion)
            with c.transaction():
                c.execute("delete from ml.prevision_ocupacion where origen = %s", (corte,))
                with (
                    c.cursor() as cur,
                    cur.copy(
                        "copy ml.prevision_ocupacion (hotel_id, fecha, origen, metodo, "
                        "horizonte_dias, ocupacion, inferior, superior) from stdin"
                    ) as cp,
                ):
                    for f in prev.itertuples(index=False):
                        cp.write_row(
                            (
                                int(f.hotel_id),
                                f.fecha.date(),
                                corte,
                                f.metodo,
                                int(f.horizonte_dias),
                                float(f.ocupacion),
                                float(f.inferior),
                                float(f.superior),
                            )
                        )
            conjunto = f"backtest_{origenes_backtest}"
            publicar_metricas(
                c, "prevision_ocupacion", "comparacion", conjunto, metricas, version="1"
            )
            # Las del método oficial, también con el nombre de su ficha (pickup_aditivo).
            publicar_metricas(
                c,
                "prevision_ocupacion",
                "pickup_aditivo",
                conjunto,
                metricas_del_metodo(metricas, "pickup"),
                version="1",
            )
            resumen = {m.metrica: round(m.valor, 4) for m in metricas if m.corte == "total"}
            registrar_modelo(
                c,
                FichaModelo(
                    "pickup_aditivo",
                    "prevision_ocupacion",
                    "1",
                    "atlantida_ia",
                    SIN_LLM,
                    True,
                    False,
                    "reservas del almacén (último año antes de cada origen)",
                    {
                        "metodo": "pickup",  # valor de ml.prevision_ocupacion.metodo que publica
                        "antelaciones": list(ANTELACIONES),
                        "horizonte": HORIZONTE,
                        "nivel_intervalo": NIVEL,
                        "series": "AutoETS y SeasonalNaive (statsforecast), temporada 7",
                        "backtest": {"origenes": origenes_backtest, "paso_dias": PASO_BACKTEST},
                    },
                    resumen,
                    "Supone que el ritmo de reservas del último año se repite: no anticipa "
                    "eventos nuevos, campañas ni cambios de precio. Con el simulador vivo, «hoy» "
                    "es el reloj simulado. Cuenta reservas en cartera (no las no presentadas ni "
                    "las reubicaciones por separado): el pickup aprendido absorbe esa diferencia.",
                ),
            )
    except psycopg.Error as exc:
        raise ErrorIA(f"Previsión: el almacén falló: {enmascarar(str(exc), os.environ)}") from None
    return InformePrevision(corte, len(prev), metricas, motivo)
