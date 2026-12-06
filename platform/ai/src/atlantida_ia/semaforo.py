"""Réplica en pandas del semáforo de aspectos de dbt (int_aspectos_rojo_diario): la usa la
calibración del umbral para probar muchas combinaciones sin reconstruir el almacén. Una prueba
pg comprueba que da lo mismo que dbt.

Igual que en dbt: la serie de cada hotel y aspecto va de su primera a su última mención; la
ventana de un día cuenta las menciones de `fecha − ventana < m.fecha ≤ fecha` (`rolling` sobre
días naturales); un día está en rojo si tiene al menos `menciones_min` menciones y su media es
estrictamente menor que el umbral; un día sin muestra suficiente conserva el estado del último
día con muestra como mucho `hueco_max_dias` días."""

from __future__ import annotations

import numpy as np
import pandas as pd

COLUMNAS = ["hotel_id", "aspecto", "fecha", "menciones", "sentimiento_medio", "en_rojo"]


def serie_rojo(
    menciones: pd.DataFrame,
    ventana_dias: int,
    umbral: float,
    menciones_min: int,
    hueco_max_dias: int,
) -> pd.DataFrame:
    """menciones: hotel_id, aspecto, fecha (datetime64, día), polaridad (−1, 0, 1)."""
    salida = []
    for (hotel, aspecto), g in menciones.groupby(["hotel_id", "aspecto"], sort=True):
        dias = pd.date_range(g.fecha.min(), g.fecha.max(), freq="D")
        por_dia = g.groupby("fecha").polaridad
        suma = por_dia.sum().reindex(dias, fill_value=0)
        cuenta = por_dia.size().reindex(dias, fill_value=0)
        # Sumas de enteros en coma flotante: exactas, y la división redondea como la media
        # exacta de dbt (una media igual al umbral no queda por debajo).
        n = cuenta.rolling(ventana_dias, min_periods=1).sum().to_numpy()
        media = np.divide(
            suma.rolling(ventana_dias, min_periods=1).sum().to_numpy(),
            n,
            out=np.full(len(n), np.nan),
            where=n > 0,
        )
        con = n >= menciones_min
        rojo = np.zeros(len(dias), dtype=bool)
        estado, ultima = False, None
        for i in range(len(dias)):
            if con[i]:
                estado, ultima = bool(media[i] < umbral), i
            rojo[i] = estado if ultima is not None and i - ultima <= hueco_max_dias else False
        salida.append(
            pd.DataFrame(
                {
                    "hotel_id": hotel,
                    "aspecto": aspecto,
                    "fecha": dias,
                    "menciones": n.astype(int),
                    "sentimiento_medio": media,
                    "en_rojo": rojo,
                }
            )
        )
    return pd.concat(salida, ignore_index=True) if salida else pd.DataFrame(columns=COLUMNAS)


def rachas(semaforo: pd.DataFrame) -> pd.DataFrame:
    """Rachas de días seguidos en rojo: hotel_id, aspecto, inicio, fin, dias."""
    rojo = semaforo[semaforo.en_rojo.astype(bool)].sort_values(["hotel_id", "aspecto", "fecha"])
    if rojo.empty:
        return pd.DataFrame(columns=["hotel_id", "aspecto", "inicio", "fin", "dias"])
    isla = rojo.fecha - pd.to_timedelta(rojo.groupby(["hotel_id", "aspecto"]).cumcount(), unit="D")
    g = rojo.assign(isla=isla).groupby(["hotel_id", "aspecto", "isla"])
    return g.fecha.agg(inicio="min", fin="max", dias="count").reset_index().drop(columns="isla")
