"""Evaluación de tu detector de anomalías por inyección (make anomalias).

Lee tu serie (anomalias.sql de l8.yml, en una sesión de solo lectura) y la pasa a puntuar, de tu
detector.py. Antes de medir comprueba que:

- puntuar devuelve un DataFrame con el mismo índice que la serie y las columnas esperado,
  puntuacion y es_anomalia;
- es determinista: dos llamadas con la misma serie dan lo mismo;
- no mira el futuro: con los valores posteriores a un periodo cambiados (en tres cortes), la
  puntuación de ese periodo y de los anteriores no cambia.

Después suma picos de tamaño conocido, k = 4 y 6 veces una escala robusta de tu serie (1,4826 ×
la MAD de sus diferencias de una temporada), en un 2 % de los periodos que tu detector puntúa
(cinco repeticiones con semilla fija), y da:

- recall_k4 y recall_k6: la fracción de picos que encuentra;
- precision_k6: la fracción de sus alertas que son picos inyectados (una cota inferior: las
  anomalías naturales de tu serie cuentan como falsas alarmas);
- alertas_por_1000_dias: cuántas alertas da en la serie sin tocar por cada 1 000 periodos con
  valor (días en una serie diaria).

No hay umbral: medir no es aprobar. Lo que esperas de cada métrica va en la ficha de tu nota. La
salida da recuentos y proporciones, nunca un valor ni una fecha de tu serie."""

from __future__ import annotations

import sys
from dataclasses import dataclass

import numpy as np
import pandas as pd
from comprobar_l8 import (
    DETECTOR,
    Problema,
    SerieL8,
    Veredicto,
    _fallo,
    _ok,
    cargar_funcion,
    de_problema,
    leer_serie,
    llamar,
    main_parte,
    num,
    serie_inventada,
)

PARTE = "anomalias"
COLUMNAS = ("esperado", "puntuacion", "es_anomalia")
KS = (4.0, 6.0)
FRACCION = 0.02
REPETICIONES = 5
SEMILLA = 2031
MIN_TEMPORADAS = 4
MIN_PUNTUADOS = 30
CORTES = (0.25, 0.5, 0.75)  # dónde se cambia el futuro, en proporción de los periodos puntuados
TOLERANCIA = 1e-9


@dataclass(frozen=True)
class Evaluacion:
    puntuados: int  # periodos con valor que tu detector puntúa
    con_valor: int
    alertas: int  # en la serie sin tocar
    alertas_por_1000_dias: float
    recall: dict[float, tuple[float, int]]  # k → (recall, picos inyectados)
    # k → (precisión, alertas en la serie con picos); sin alertas, None (sin calcular)
    precision: dict[float, tuple[float | None, int]]


def resultado(puntuar, serie: pd.Series, temporada: int) -> pd.DataFrame:
    """puntuar sobre una copia de la serie, validado: esperado y puntuacion como float y
    es_anomalia como bool (NaN → False), con el mismo índice que la serie."""
    r = llamar(puntuar, serie.copy(), temporada)
    if not isinstance(r, pd.DataFrame):
        raise Problema(f"puntuar devuelve {type(r).__name__}: hace falta un DataFrame con las "
                       "columnas esperado, puntuacion y es_anomalia")  # fmt: skip
    faltan = [c for c in COLUMNAS if c not in r.columns]
    if faltan:
        raise Problema(f"puntuar devuelve un DataFrame sin {', '.join(faltan)}: hacen falta las "
                       "columnas esperado, puntuacion y es_anomalia")  # fmt: skip
    if not r.index.equals(serie.index):
        raise Problema(f"puntuar devuelve otro índice ({len(r)} filas; la serie tiene "
                       f"{len(serie)}): el mismo índice que la serie que recibe")  # fmt: skip
    try:
        esperado = pd.to_numeric(r["esperado"], errors="raise").astype(float)
        puntuacion = pd.to_numeric(r["puntuacion"], errors="raise").astype(float)
        alerta = r["es_anomalia"].astype(object).where(r["es_anomalia"].notna(), False)
        alerta = alerta.astype(bool)
    except (TypeError, ValueError):
        raise Problema("puntuar devuelve columnas que no son números (esperado y puntuacion) o "
                       "booleanas (es_anomalia)") from None  # fmt: skip
    salida = pd.DataFrame(
        {"esperado": esperado.to_numpy(), "puntuacion": puntuacion.to_numpy(),
         "es_anomalia": alerta.to_numpy()},
        index=serie.index,
    )  # fmt: skip
    # Un periodo sin puntuación o sin valor nunca es una alerta.
    salida.loc[salida["puntuacion"].isna() | serie.isna(), "es_anomalia"] = False
    return salida


def _distintos(a: pd.DataFrame, b: pd.DataFrame) -> np.ndarray:
    """Las posiciones donde dos resultados difieren (NaN igual a NaN)."""
    distinto = np.zeros(len(a), dtype=bool)
    for c in ("esperado", "puntuacion"):
        x, y = a[c].to_numpy(), b[c].to_numpy()
        iguales = np.isclose(x, y, rtol=TOLERANCIA, atol=1e-12) | (np.isnan(x) & np.isnan(y))
        distinto |= ~iguales
    distinto |= a["es_anomalia"].to_numpy() != b["es_anomalia"].to_numpy()
    return distinto


def escala_robusta(serie: pd.Series, temporada: int) -> float:
    """1,4826 × la MAD de las diferencias de una temporada; en una serie sin variación, un 1 % de
    su nivel (o 0,01)."""
    d = serie.diff(temporada).dropna().to_numpy()
    escala = 1.4826 * float(np.median(np.abs(d - np.median(d)))) if len(d) else 0.0
    nivel = float(np.nanmedian(np.abs(serie.to_numpy()))) if serie.notna().any() else 0.0
    return escala if escala > 0 else 0.01 * max(nivel, 1.0)


def medir(puntuar, serie: pd.Series, temporada: int) -> Evaluacion:
    """La evaluación completa, o el Problema que la impide (sin completar, índice, futuro…)."""
    minimo = MIN_TEMPORADAS * temporada
    if len(serie) < minimo:
        raise Problema(f"la serie es corta: {len(serie)} periodos; hacen falta al menos {minimo} "
                       f"({MIN_TEMPORADAS} temporadas de {temporada})")  # fmt: skip
    base = resultado(puntuar, serie, temporada)
    con_valor = serie.notna().to_numpy()
    puntuable = base["puntuacion"].notna().to_numpy() & con_valor
    posiciones = np.flatnonzero(puntuable)
    if len(posiciones) < MIN_PUNTUADOS:
        raise Problema(f"tu detector puntúa {len(posiciones)} periodos de {len(serie)}: hacen "
                       f"falta al menos {MIN_PUNTUADOS} para inyectar picos (¿pides demasiada "
                       "historia antes de puntuar?)")  # fmt: skip
    if _distintos(base, resultado(puntuar, serie, temporada)).any():
        raise Problema("puntuar no es determinista: dos llamadas con la misma serie dan "
                       "resultados distintos (¿azar sin semilla?)")  # fmt: skip
    escala = escala_robusta(serie, temporada)
    rng = np.random.default_rng(SEMILLA)
    for q in CORTES:
        corte = int(posiciones[int(q * (len(posiciones) - 1))])
        cambiada = serie.copy()
        resto = len(serie) - corte - 1
        if resto <= 0:
            continue
        nuevos = serie.to_numpy()[corte + 1 :] * rng.uniform(0.5, 1.5, resto)
        cambiada.iloc[corte + 1 :] = nuevos + rng.normal(0, 3 * escala, resto)
        cambios = _distintos(base, resultado(puntuar, cambiada, temporada))[: corte + 1]
        if cambios.any():
            raise Problema(f"puntuar mira el futuro: al cambiar los valores posteriores al periodo "
                           f"n.º {corte + 1} cambia el resultado de {int(cambios.sum())} periodos "
                           f"anteriores o de ese mismo (el primero, el n.º "
                           f"{int(np.flatnonzero(cambios)[0]) + 1}); usa solo los periodos "
                           "anteriores")  # fmt: skip
    alertas = int(base["es_anomalia"].to_numpy()[con_valor].sum())
    recall, precision = {}, {}
    n = max(1, round(FRACCION * len(posiciones)))
    for k in KS:
        encontrados = total = avisos = 0
        for r in range(REPETICIONES):
            rng = np.random.default_rng(SEMILLA + 100 * int(k) + r)
            donde = np.sort(rng.choice(posiciones, size=n, replace=False))
            arriba_o_abajo = np.where(rng.random(n) < 0.5, -1.0, 1.0)
            con_picos = serie.copy()
            con_picos.iloc[donde] = serie.to_numpy()[donde] + arriba_o_abajo * k * escala
            res = resultado(puntuar, con_picos, temporada)["es_anomalia"].to_numpy()
            encontrados += int(res[donde].sum())
            total += n
            avisos += int(res.sum())
        recall[k] = (encontrados / total, total)
        precision[k] = (encontrados / avisos if avisos else None, avisos)
    dias = int(con_valor.sum())
    return Evaluacion(int(len(posiciones)), dias, alertas, 1000 * alertas / max(dias, 1), recall,
                      precision)  # fmt: skip


def evaluar(puntuar, serie: pd.Series, temporada: int) -> list[Veredicto]:
    """Los veredictos de la evaluación (OK con las métricas, o el FALLO que la impide)."""
    try:
        e = medir(puntuar, serie, temporada)
    except Problema as exc:
        return [de_problema(PARTE, exc)]
    r4, n4 = e.recall[4.0]
    r6, n6 = e.recall[6.0]
    p6, a6 = e.precision[6.0]
    return [
        _ok(
            PARTE,
            f"puntuar no mira el futuro y es determinista ({e.puntuados} periodos "
            f"puntuados de {len(serie)})",
        ),  # fmt: skip
        _ok(
            PARTE,
            f"recall_k4 {num(r4)} ({n4} picos), recall_k6 {num(r6)} ({n6} picos), "
            f"precision_k6 {'sin calcular' if p6 is None else num(p6)} (cota inferior; {a6} "
            "alertas), alertas_por_1000_dias "
            f"{num(e.alertas_por_1000_dias, 1)} ({e.alertas} alertas en {e.con_valor} "
            "periodos sin tocar)",
        ),  # fmt: skip
    ]


def comprobar(declarada: SerieL8, con, con_base: bool) -> list[Veredicto]:
    """La parte anomalias: con la base, sobre tu serie; sin ella, una llamada a puntuar con una
    serie inventada (para decir si está sin completar o si su resultado no tiene la forma)."""
    try:
        puntuar = cargar_funcion(DETECTOR, "puntuar")
        if not con_base:
            resultado(puntuar, serie_inventada(declarada.temporada), declarada.temporada)
            return [_ok(PARTE, "puntuar responde con una serie inventada (sin tu base, sin "
                               "evaluar)")]  # fmt: skip
        if con is None:
            return []
        leida = leer_serie(con, declarada)
    except Problema as exc:
        return [de_problema(PARTE, exc)]
    return [*leida.avisos, *evaluar(puntuar, leida.serie, declarada.temporada)]


def main(argv: list[str] | None = None) -> int:
    def parte(l8, con, con_base):
        if l8.anomalias is None:
            return [_fallo(PARTE, "l8.yml no declara la serie de anomalias")]
        return comprobar(l8.anomalias, con, con_base)

    return main_parte(PARTE, argv, __doc__.splitlines()[0], parte)


if __name__ == "__main__":
    sys.exit(main())
