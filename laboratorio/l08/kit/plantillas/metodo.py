"""Tu método de previsión (laboratorio L8, transferencia). Cópialo a metodo.py, junto a l8.yml, y
completa prever.

make prevision lee tu serie (prevision.sql de l8.yml) y hace un backtest con origen móvil: elige
los últimos 24 orígenes, de uno en uno (así caen en todas las fases del ciclo), y en cada uno
llama a prever SOLO con la historia anterior al origen; compara tus previsiones con lo que pasó
después, tramo a tramo del horizonte (los «tramos» de l8.yml), y con lo que habría previsto el
estacional ingenuo (repetir el último ciclo observado). Da el error absoluto medio (MAE) de cada
tramo y el MAE relativo (el tuyo entre el del ingenuo: por debajo de 1, tu método lo bate).

Es FALLO, y no mide, si prever devuelve otro índice que las «horizonte» fechas siguientes a la
historia, algún NaN, tarda más de 10 s en un origen, no es determinista (con azar, fija la
semilla) o cambia cuando cambian los valores posteriores a cada origen en la serie del kit (los
estás leyendo por otra vía). Leer el futuro de tu base o de un fichero también es mirar el
futuro, y el kit no puede verlo: solo avisa si el MAE relativo sale casi 0. Usa solo la historia.

Un ejemplo de otro dominio, «Huerta Común» (una red de huertos urbanos inventada): los kilos
cosechados por mes en toda la red (temporada 12, horizonte 6). Un método sencillo que suele batir
al ingenuo: el mismo mes del año anterior corregido por cómo va este año frente al anterior."""

from __future__ import annotations

import numpy as np  # noqa: F401 (para prever)
import pandas as pd


def prever(historia: pd.Series, horizonte: int, temporada: int) -> pd.Series:
    """La previsión de los «horizonte» periodos siguientes a la historia.

    historia: los valores hasta el origen (sin incluirlo), con un índice de fechas ordenado y
    regular (su frecuencia, en historia.index.freq); los huecos vienen como NaN.
    horizonte: cuántos periodos prever. temporada: los periodos de un ciclo (7 o 12).

    Devuelve una Series sin NaN cuyo índice son las «horizonte» fechas siguientes a la última de
    la historia, con la misma frecuencia: pd.date_range(historia.index[-1],
    periods=horizonte + 1, freq=historia.index.freq)[1:]."""
    # COMPLETA: prevé cada periodo del horizonte solo con la historia que recibes (nada de leer
    # tu base ni un fichero con la serie entera). Decide qué haces con los huecos (NaN) de la
    # historia: la previsión no puede tener ninguno. Escribe en la ficha de tu nota qué hace el
    # método y por qué esperas que bata al estacional ingenuo.
    raise NotImplementedError(
        "completa prever: la previsión de los periodos siguientes a la historia "
        "(laboratorio L8, metodo.py)"
    )
