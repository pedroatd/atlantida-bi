"""Anomalías en los KPI diarios (marts_kpi.kpi_diario).

El valor esperado de un día es la mediana del mismo día de la semana en las 8 semanas anteriores
(quita el ciclo semanal y resiste a los picos). La puntuación es el residuo dividido por la
escala robusta: 1,4826 × MAD de los residuos de los 90 días anteriores, sin el propio día.
|puntuación| > 3,5 es anomalía (Iglewicz y Hoaglin). Los parámetros están fijados de antemano
(constantes de este módulo, copiadas en la ficha del modelo): no se ajustan con los datos.

Sin entrenamiento, así que cada serie es una serie de evaluación: se inyectan picos de tamaño
conocido (k veces la escala robusta de la serie) en días puntuables y se mide qué fracción
encuentra (recall), qué fracción de sus alertas son picos inyectados (precisión; las anomalías
naturales cuentan como falsas alarmas, así que es una cota inferior) y cuántas alertas da en las
series sin tocar (alertas por cada 1000 días).

Una serie constante tiene MAD 0: la escala tiene un mínimo relativo al nivel de la serie, así que
un salto da una puntuación grande y finita (anomalía) y la ausencia de cambio, 0.

Pieza «anomalias» de la parte guiada del laboratorio L8. Casi todo está hecho: las constantes,
_mad, _suelo, la inyección de picos, la evaluación y la escritura en el almacén. Te faltan dos
funciones, marcadas con «COMPLETA»:

- _escala_movil: la escala robusta de cada día con los residuos de los días anteriores;
- puntuar_serie: el esperado, el residuo, la puntuación y la alerta de cada día.

El método está arriba y, paso a paso, en el ejemplo del capítulo 17 (@sec-ia-en-bi-ejemplo, tres
alertas en una serie inventada) y en su detección de anomalías (@sec-ia-en-bi-anomalias): el
hueco es traducirlo a código vectorizado (con numpy o pandas, sin un bucle de Python por día) y
sin mirar el futuro. Mientras tengan su marca, lanzan NotImplementedError: make -C platform ia y
el asset anomalias_kpi lo dicen en una línea «sin completar: …» y el resto sigue. Las pruebas de
esta pieza (test_anomalias_* de test_piezas_l08.py) dicen lo que se espera; compruébalas con
make -C platform l8-comprobar PIEZA=anomalias."""

from __future__ import annotations

import os
import warnings  # noqa: F401 (para _escala_movil y puntuar_serie)
from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg
from numpy.lib.stride_tricks import sliding_window_view  # noqa: F401 (para _escala_movil)

from .evaluacion import Metrica
from .modo import Modo
from .registro import SIN_LLM, FichaModelo, publicar_metricas, registrar_modelo

SEMANAS = 8
VENTANA_ESCALA = 90
UMBRAL = 3.5
MIN_HISTORIA = 56  # 8 semanas
METODO = "robusto_semanal"
TAREA = "anomalias_kpi"
FRACCION_INYECTADA = 0.02
_MIN_ESCALA_DIAS = 20  # residuos con valor necesarios en la ventana para tener escala
_ESCALA_MIN = 1e-6


def _mad(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    return float(np.median(np.abs(x - np.median(x)))) if len(x) else np.nan


def _escala_movil(residuo: np.ndarray) -> np.ndarray:
    """1,4826 × MAD de los residuos de los VENTANA_ESCALA días anteriores (sin el propio día)."""
    # COMPLETA: devuelve un array del mismo largo que residuo cuyo elemento i es la escala
    # robusta (1,4826 × MAD, como en _mad) de los residuos con valor de los VENTANA_ESCALA días
    # anteriores a i: el propio día no cuenta (cap. 17, @sec-ia-en-bi-anomalias: si contara, un
    # pico agrandaría su propia escala y se taparía). Con menos de _MIN_ESCALA_DIAS residuos con
    # valor en la ventana, NaN. Los NaN de residuo no cuentan. Sin bucle por día: piensa en una
    # ventana deslizante sobre el array con NaN delante (sliding_window_view ya está importado)
    # y en las funciones de numpy que ignoran los NaN. Las pruebas test_anomalias_* dicen cada
    # caso, y test_anomalias_escala_sin_el_propio_dia, este.
    raise NotImplementedError(
        "completa _escala_movil: la escala robusta de los días anteriores "
        "(laboratorio L8, pieza anomalias)"
    )


def _suelo(nivel) -> np.ndarray:
    return _ESCALA_MIN * np.maximum(1.0, np.abs(nivel))


def puntuar_serie(serie: pd.Series) -> pd.DataFrame:
    """Índice: cada fecha diaria entre la primera y la última de la serie (los huecos quedan con
    valor NaN y no se puntúan). Las primeras MIN_HISTORIA fechas no se puntúan."""
    # COMPLETA: sigue el método del docstring del módulo, el mismo del ejemplo del cap. 17
    # (@sec-ia-en-bi-ejemplo), en este orden:
    # 1. la serie ordenada por fecha y con frecuencia diaria (los días que faltan, con NaN);
    # 2. el esperado de cada día: la mediana del mismo día de la semana en las SEMANAS semanas
    #    anteriores, solo si al menos SEMANAS // 2 de ellas tienen valor (si no, NaN);
    # 3. el residuo (valor − esperado) y su escala con _escala_movil, con el mínimo _suelo del
    #    esperado para que una serie constante no divida por cero;
    # 4. la puntuación (residuo / escala), sin puntuar las primeras MIN_HISTORIA fechas, y la
    #    alerta cuando |puntuación| > UMBRAL (un día sin puntuación nunca alerta).
    # Devuelve un DataFrame con el índice diario y las columnas valor, esperado, puntuacion y
    # es_anomalia (booleana). Nada de un día puede depender de los días siguientes. Sin bucle por
    # día: desplazar la serie semana a semana da los días anteriores de cada fecha. Las pruebas
    # test_anomalias_* dicen cada caso.
    raise NotImplementedError(
        "completa puntuar_serie: el esperado, la puntuación y la alerta de cada día "
        "(laboratorio L8, pieza anomalias)"
    )


def inyectar(
    serie: pd.Series, k: float, fraccion: float = FRACCION_INYECTADA, semilla: int = 0
) -> tuple[pd.Series, pd.DatetimeIndex]:
    """Suma ±k × escala robusta de la serie (MAD de las diferencias semanales) a una fracción de
    los días con valor que ya se pueden puntuar. Sin días puntuables no inyecta nada."""
    rng = np.random.default_rng(semilla)
    candidatos = serie.dropna().index
    candidatos = candidatos[candidatos >= serie.index.min() + pd.Timedelta(days=MIN_HISTORIA)]
    n = min(len(candidatos), max(1, round(fraccion * len(serie))))
    if len(candidatos) == 0:
        return serie.copy(), pd.DatetimeIndex([])
    donde = pd.DatetimeIndex(sorted(rng.choice(candidatos, size=n, replace=False)))
    escala = 1.4826 * _mad(serie.asfreq("D").diff(7).to_numpy())
    suelo = float(_suelo(np.nanmedian(serie.to_numpy())))
    escala = suelo if np.isnan(escala) else max(escala, suelo)
    signo = rng.choice([-1.0, 1.0], size=n)
    con = serie.copy()
    con.loc[donde] = con.loc[donde] + signo * k * escala
    return con, donde


def evaluar_deteccion(
    series: dict[tuple[str, str], pd.Series], ks=(4.0, 6.0), fraccion: float = FRACCION_INYECTADA
) -> list[Metrica]:
    """alertas_por_1000 (series sin tocar) y, por cada k, recall_k (n: picos inyectados) y
    precision_k (n: alertas en las series con picos; sin alertas vale 1 con n = 0)."""
    dias = sum(int(s.notna().sum()) for s in series.values())
    alertas = sum(int(puntuar_serie(s).es_anomalia.sum()) for s in series.values())
    salida = [Metrica("alertas_por_1000", "total", 1000 * alertas / max(dias, 1), dias)]
    for k in ks:
        encontradas = total = avisos = 0
        for i, s in enumerate(series.values()):
            con, donde = inyectar(s, k, fraccion=fraccion, semilla=i)
            r = puntuar_serie(con)
            encontradas += int(r.es_anomalia.reindex(donde, fill_value=False).sum())
            total += len(donde)
            avisos += int(r.es_anomalia.sum())
        salida.append(Metrica(f"recall_k{k:g}", "total", encontradas / max(total, 1), total))
        salida.append(
            Metrica(f"precision_k{k:g}", "total", encontradas / avisos if avisos else 1.0, avisos)
        )
    return salida


@dataclass
class InformeAnomalias:
    series: int
    anomalias: int
    metricas: list[Metrica]


def _f(x) -> float | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)


def ejecutar_anomalias(url_ml: str, modo: Modo) -> InformeAnomalias:
    """Sin cerrojo: lo toma quien llama (rol ml_writer). Reescribe las filas del método."""
    from atlantida_el.secretos import enmascarar

    from .resenas import ErrorIA

    try:
        with psycopg.connect(url_ml, application_name="atlantida-ia anomalias") as c:
            df = pd.DataFrame(
                c.execute(
                    "select fecha, ambito, kpi, valor from marts_kpi.kpi_diario "
                    "where valor is not null"
                ).fetchall(),
                columns=["fecha", "ambito", "kpi", "valor"],
            )
            df["fecha"] = pd.to_datetime(df.fecha)
            series = {
                (a, k): g.set_index("fecha").valor.astype(float).sort_index()
                for (a, k), g in df.groupby(["ambito", "kpi"])
            }
            filas = []
            for (ambito, kpi), s in series.items():
                r = puntuar_serie(s).reindex(s.index)
                filas += [
                    (f.date(), ambito, kpi, METODO, float(v), _f(e), _f(p), bool(a))
                    for f, v, e, p, a in zip(
                        r.index, r.valor, r.esperado, r.puntuacion, r.es_anomalia, strict=True
                    )
                ]
            metricas = evaluar_deteccion(series)
            with c.transaction():
                c.execute("delete from ml.anomalia_kpi where metodo = %s", (METODO,))
                with (
                    c.cursor() as cur,
                    cur.copy(
                        "copy ml.anomalia_kpi (fecha, ambito, kpi, metodo, valor, esperado, "
                        "puntuacion, es_anomalia) from stdin"
                    ) as cp,
                ):
                    for f in filas:
                        cp.write_row(f)
            publicar_metricas(c, TAREA, METODO, "inyeccion", metricas, version="1")
            registrar_modelo(
                c,
                FichaModelo(
                    METODO,
                    TAREA,
                    "1",
                    "atlantida_ia",
                    SIN_LLM,
                    True,
                    False,
                    None,
                    {
                        "semanas": SEMANAS,
                        "ventana_escala": VENTANA_ESCALA,
                        "umbral": UMBRAL,
                        "min_historia": MIN_HISTORIA,
                        "evaluacion": {"fraccion_inyectada": FRACCION_INYECTADA, "k": [4, 6]},
                    },
                    {m.metrica: round(m.valor, 4) for m in metricas},
                    "Mira cada KPI por separado y frente a su propia historia: no ve cambios "
                    "lentos (tendencias) ni anomalías que solo aparecen al combinar KPI; las "
                    "primeras 8 semanas no se puntúan. Un cambio de nivel duradero da alertas "
                    "unos días y después pasa a ser lo normal. La precisión cuenta las anomalías "
                    "naturales como falsas alarmas (cota inferior).",
                ),
            )
    except psycopg.Error as exc:
        raise ErrorIA(f"Anomalías: el almacén falló: {enmascarar(str(exc), os.environ)}") from None
    return InformeAnomalias(len(series), sum(1 for f in filas if f[-1]), metricas)
