"""Imputación de la recomendación (0–10) de las reseñas que no la tienen, a partir de la
puntuación y del tono que extrae el modelo oficial (regresión ridge, redondeada). Es una
aumentación del dato con su riesgo medido: se publica cuánto se equivoca y el sesgo del imputador
(el NPS de las recomendaciones imputadas frente al real, en una reserva aleatoria). Esa medida
solo vale si las recomendaciones faltan al azar (MCAR), algo que no se puede comprobar con los
datos. Nunca entra en el NPS oficial (que, según la definición de KPIs, solo cuenta respuestas
reales): queda en ml.resena_sentimiento.recomendacion_imputada, aparte de la observada, para
análisis."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg
from sklearn.linear_model import Ridge
from sklearn.model_selection import train_test_split

from .evaluacion import Metrica
from .modo import Modo
from .registro import SIN_LLM, FichaModelo, publicar_metricas, registrar_modelo
from .resenas import nombre_oficial

VARIABLES = ["puntuacion", "sentimiento"]
MINIMO_CON_RECOMENDACION = 50
PARAMETROS = {
    "variables": VARIABLES,
    "alpha": 1.0,
    "supuesto": "MCAR: las recomendaciones faltan al azar (no se puede comprobar)",
}
LIMITACIONES_IMPUTACION = (
    "Imputa con puntuación y tono: subestima los extremos (la recomendación 0–10 no es lineal). "
    "sesgo_nps_imputador compara, en el 20 % reservado al azar, el NPS imputado con el real: es "
    "el sesgo del imputador si se imputaran todas, no cuánto cambia el NPS publicado (solo falta "
    "una fracción de las recomendaciones). Supone que faltan al azar (MCAR): si quien no responde "
    "es distinto de quien responde, el error real puede ser mayor y no se ve en estas métricas. "
    "No se usa en el NPS oficial."
)


def nps(recomendacion: pd.Series) -> float:
    r = recomendacion.dropna().astype(float)
    return float(100 * ((r >= 9).mean() - (r <= 6).mean())) if len(r) else float("nan")


def ajustar(df: pd.DataFrame) -> Ridge:
    return Ridge(alpha=1.0).fit(df[VARIABLES].to_numpy(float), df.recomendacion.to_numpy(float))


def predecir_recomendacion(modelo: Ridge, df: pd.DataFrame) -> np.ndarray:
    return np.clip(np.rint(modelo.predict(df[VARIABLES].to_numpy(float))), 0, 10).astype(int)


def evaluar_imputacion(df: pd.DataFrame, semilla: int = 0) -> list[Metrica]:
    """Reserva el 20 % de las reseñas con recomendación conocida, las imputa sin mirarlas y
    compara con lo real: error medio y sesgo del imputador en el NPS (imputado − real, como si
    se imputaran todas las reservadas)."""
    entrena, prueba = train_test_split(df, test_size=0.2, random_state=semilla)
    p = predecir_recomendacion(ajustar(entrena), prueba)
    real, imputado = nps(prueba.recomendacion), nps(pd.Series(p))
    n = len(prueba)
    return [
        Metrica("mae", "total", float(np.abs(p - prueba.recomendacion.to_numpy()).mean()), n),
        Metrica("nps_real", "total", real, n),
        Metrica("nps_imputado", "total", imputado, n),
        Metrica("sesgo_nps_imputador", "total", imputado - real, n),
    ]


@dataclass
class InformeImputacion:
    imputadas: int
    metricas: list[Metrica]


def imputar(url_ml: str, modo: Modo) -> InformeImputacion:
    """Sin cerrojo: lo toma quien llama."""
    oficial = nombre_oficial()
    with psycopg.connect(url_ml, application_name="atlantida-ia imputar") as c:
        filas = c.execute(
            "select s.review_id, r.puntuacion::float, s.sentimiento, r.recomendacion "
            "from ml.resena_sentimiento s join staging.stg_pms__resenas r "
            "on r.resena_id = s.review_id "
            "where s.modelo = %s and r.puntuacion is not null",
            (oficial,),
        ).fetchall()
        df = pd.DataFrame(
            filas, columns=["review_id", "puntuacion", "sentimiento", "recomendacion"]
        )
        con = df[df.recomendacion.notna()].astype({"recomendacion": int})
        sin = df[df.recomendacion.isna()]
        if len(con) < MINIMO_CON_RECOMENDACION:
            return InformeImputacion(0, [])  # pocas reseñas: no se ajusta nada (y se dice)
        metricas = evaluar_imputacion(con)
        valores = predecir_recomendacion(ajustar(con), sin) if len(sin) else np.array([], dtype=int)
        with c.transaction():
            c.execute(
                "update ml.resena_sentimiento set recomendacion_imputada = null "
                "where modelo = %s and recomendacion_imputada is not null",
                (oficial,),
            )
            c.execute(
                "update ml.resena_sentimiento s set recomendacion_imputada = u.r "
                "from unnest(%s::bigint[], %s::smallint[]) as u(id, r) "
                "where s.review_id = u.id and s.modelo = %s",
                ([int(x) for x in sin.review_id], [int(x) for x in valores], oficial),
            )
        publicar_metricas(
            c, "imputacion_recomendacion", "ridge", "reserva_20", metricas, version="1"
        )
        registrar_modelo(
            c,
            FichaModelo(
                "ridge",
                "imputacion_recomendacion",
                "1",
                "scikit-learn",
                SIN_LLM,
                False,
                False,
                "reseñas del almacén con recomendación",
                PARAMETROS,
                {m.metrica: round(m.valor, 3) for m in metricas},
                LIMITACIONES_IMPUTACION,
            ),
        )
    return InformeImputacion(len(sin), metricas)
