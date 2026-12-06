"""Tu detector de anomalías (laboratorio L8, transferencia). Cópialo a detector.py, junto a l8.yml,
y completa puntuar.

make anomalias lee tu serie (anomalias.sql de l8.yml), la pasa a puntuar y lo evalúa por
inyección: suma picos de tamaño conocido (4 y 6 veces una escala robusta de tu serie) en periodos
que tu detector puntúa y mide qué fracción encuentra (recall_k4 y recall_k6), qué fracción de
sus alertas son picos inyectados (precision_k6, una cota inferior: las anomalías naturales de tu
serie cuentan como falsas alarmas) y cuántas alertas da en la serie sin tocar
(alertas_por_1000_dias). Antes comprueba dos cosas, y si fallan, no mide:

- que no mira el futuro: cambiar los valores posteriores a un periodo no cambia ni su puntuación
  ni la de los anteriores;
- que es determinista: dos llamadas con la misma serie dan lo mismo.

Puedes partir de tu pieza de la parte guiada (puntuar_serie, con su método robusto: esperado por
la mediana del mismo periodo del ciclo en los anteriores y escala por la MAD de los residuos
anteriores), pero aquí el ciclo es el de tu serie (temporada) y la serie puede ser mensual.

Un ejemplo de otro dominio, «Huerta Común» (una red de huertos urbanos inventada): los litros de
riego por día de toda la red, con un ciclo semanal (temporada 7: los fines de semana se riega
menos). Un día con el triple de lo esperado (una fuga) debería dar una puntuación alta; un
domingo normal, no."""

from __future__ import annotations

import numpy as np  # noqa: F401 (para puntuar)
import pandas as pd


def puntuar(serie: pd.Series, temporada: int) -> pd.DataFrame:
    """La puntuación de anomalía de cada periodo de la serie.

    serie: los valores de tu serie, con un índice de fechas ordenado y regular (un periodo tras
    otro, con su frecuencia en serie.index.freq); los huecos vienen como NaN.
    temporada: los periodos de un ciclo (7 en una serie diaria con ciclo semanal; 12 en una
    mensual con ciclo anual).

    Devuelve un DataFrame con el mismo índice que la serie y tres columnas: esperado (el valor
    que esperabas en ese periodo), puntuacion (cuánto se aparta de lo esperado, en unidades de una
    escala; NaN si aún no hay historia para puntuarlo o si el periodo es un hueco) y es_anomalia
    (booleana: True si la puntuación pasa tu umbral; un periodo sin puntuación nunca lo es)."""
    # COMPLETA: calcula, para cada periodo y solo con los periodos anteriores:
    # 1. el esperado (por ejemplo, la mediana del mismo periodo del ciclo en las últimas
    #    temporadas: serie.shift(temporada), serie.shift(2 * temporada)…);
    # 2. el residuo (valor − esperado) y una escala robusta de los residuos anteriores, sin el
    #    propio periodo (si contara, un pico agrandaría su propia escala), con un mínimo para que
    #    una serie constante no divida por cero;
    # 3. la puntuación (residuo / escala) y la alerta (|puntuación| > tu umbral, fijado de
    #    antemano y escrito en la ficha de tu nota).
    # Nada de un periodo puede depender de los siguientes: cuidado con rolling(center=True) y con
    # estadísticos de la serie entera. Sin azar (o con semilla fija). Mejor sin un bucle de Python
    # por periodo: shift y rolling de pandas lo hacen por ti.
    raise NotImplementedError(
        "completa puntuar: el esperado, la puntuación y la alerta de cada periodo "
        "(laboratorio L8, detector.py)"
    )
