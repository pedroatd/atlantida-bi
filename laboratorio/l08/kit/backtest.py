"""Backtest de tu método de previsión frente al estacional ingenuo (make prevision).

Lee tu serie (prevision.sql de l8.yml, en una sesión de solo lectura) y elige los últimos 24
orígenes (MAX_ORIGENES), de uno en uno hasta el último que deja ver el horizonte entero, con al
menos dos temporadas de historia antes del primero: así caen en todas las fases del ciclo, no
siempre en el mismo mes o día. En cada origen llama a prever, de tu metodo.py, SOLO con la
historia anterior al origen (una copia), y compara su previsión con lo que pasó después, tramo a
tramo del horizonte (los «tramos» de l8.yml), y con la del estacional ingenuo: repetir el último
ciclo observado (con los huecos rellenados con el último valor).

Da, por tramo, el error absoluto medio (MAE) de tu método y del ingenuo sobre los mismos periodos
(los que tienen valor) y el MAE relativo (el tuyo entre el del ingenuo: por debajo de 1, tu método
lo bate; sin calcular si el ingenuo no se equivoca nada). Un MAE de 0 no es un FALLO; un MAE
relativo casi 0 (por debajo de 1e-6) es un AVISO: sospechosamente perfecto.

Es FALLO, y no mide, si prever devuelve algo que no es una Series con las «horizonte» fechas
siguientes a la historia como índice, algún NaN, tarda más de 10 s en un origen, no es
determinista (dos llamadas con la misma historia dan previsiones distintas) o cambia cuando
cambia el futuro de la serie del kit: el backtest se repite con los valores posteriores a cada
origen cambiados en la serie del kit (en memoria) y, si cambia alguna previsión, tu método los
lee por otra vía que la historia que recibe. Lo que no puede ver: un prever que lee el futuro de
fuera (tu base, un fichero, otra copia de la serie) no cambia con eso; también es mirar el futuro,
y solo el AVISO del MAE relativo casi 0 lo delata.
La salida da errores agregados y recuentos, nunca un valor ni una fecha de tu serie."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd
from comprobar_l8 import (
    METODO,
    Problema,
    SerieL8,
    Veredicto,
    _aviso,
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

PARTE = "prevision"
# Los últimos 24 orígenes, consecutivos: dos ciclos enteros de una serie mensual (temporada 12) y
# más de tres de una diaria con ciclo semanal; prever se llama 2 × 24 + 1 veces.
MAX_ORIGENES = 24
CASI_CERO = 1e-6  # un MAE relativo por debajo es sospechosamente perfecto
MIN_TEMPORADAS = 2  # de historia antes del primer origen
LIMITE_S = 10.0  # por origen
SEMILLA = 2031
TOLERANCIA = 1e-9


@dataclass(frozen=True)
class Tramo:
    nombre: str
    desde: int
    hasta: int
    mae: float | None
    mae_ingenuo: float | None
    relativo: float | None  # None: sin periodos o el ingenuo no se equivoca (MAE 0)
    n: int  # previsiones comparadas


@dataclass(frozen=True)
class Resultado:
    origenes: tuple[int, ...]  # posición de cada origen (el primer periodo previsto)
    tramos: tuple[Tramo, ...]
    previsiones: dict  # origen → array con la previsión de tu método
    segundos: float  # lo que más tardó prever en un origen


def origenes(n: int, horizonte: int, temporada: int) -> list[int]:
    """Las posiciones de los orígenes, en orden: los últimos MAX_ORIGENES, de uno en uno, hasta
    n − horizonte (así caen en todas las fases del ciclo, no siempre en la misma), con
    MIN_TEMPORADAS de historia antes del primero."""
    ultimo = n - horizonte
    primero = max(MIN_TEMPORADAS * temporada, ultimo - MAX_ORIGENES + 1)
    return list(range(primero, ultimo + 1))


def ingenuo(historia: pd.Series, horizonte: int, temporada: int) -> np.ndarray:
    """El estacional ingenuo: el último ciclo observado de la historia, repetido."""
    valores = historia.ffill().bfill().to_numpy(dtype=float)
    ciclo = valores[-temporada:]
    return np.resize(ciclo, horizonte) if len(ciclo) else np.full(horizonte, np.nan)


def _prever(prever, serie: pd.Series, origen: int, horizonte: int, temporada: int, i: int):
    """La previsión de tu método en un origen, validada: (valores, segundos)."""
    historia = serie.iloc[:origen].copy()
    indice = serie.index[origen : origen + horizonte]
    inicio = time.perf_counter()
    r = llamar(prever, historia, horizonte, temporada)
    segundos = time.perf_counter() - inicio
    if segundos > LIMITE_S:
        raise Problema(f"prever tarda {num(segundos, 1)} s en el origen n.º {i}: como mucho "
                       f"{num(LIMITE_S, 0)} s por origen")  # fmt: skip
    if not isinstance(r, pd.Series):
        raise Problema(f"prever devuelve {type(r).__name__}: hace falta una pandas Series con las "
                       f"{horizonte} fechas siguientes a la historia como índice")  # fmt: skip
    if not r.index.equals(indice):
        raise Problema(f"prever devuelve otro índice en el origen n.º {i} ({len(r)} fechas): "
                       f"hacen falta las {horizonte} fechas siguientes a la última de la historia, "
                       "con su frecuencia (historia.index.freq)")  # fmt: skip
    valores = pd.to_numeric(r, errors="coerce").to_numpy(dtype=float)
    nulos = int(np.isnan(valores).sum())
    if nulos:
        raise Problema(f"prever devuelve NaN en {nulos} de las {horizonte} previsiones del origen "
                       f"n.º {i}: rellena los huecos de la historia antes de prever")  # fmt: skip
    return valores, segundos


def backtest(prever, serie: pd.Series, temporada: int, horizonte: int,
             tramos: tuple[tuple[str, int, int], ...]) -> Resultado:  # fmt: skip
    """El backtest con origen móvil, o el Problema que lo impide."""
    n = len(serie)
    lista = origenes(n, horizonte, temporada)
    if not lista:
        minimo = MIN_TEMPORADAS * temporada + horizonte
        raise Problema(f"la serie es corta: {n} periodos; hacen falta al menos {minimo} "
                       f"({MIN_TEMPORADAS} temporadas de historia y el horizonte)")  # fmt: skip
    previsiones, lento = {}, 0.0
    for i, o in enumerate(lista, 1):
        previsiones[o], segundos = _prever(prever, serie, o, horizonte, temporada, i)
        lento = max(lento, segundos)
    # ¿Es determinista? Otra vez el primer origen, con la serie sin tocar: si cambia, el método
    # usa azar sin semilla (y la comprobación del futuro no sabría distinguirlo).
    otra, _ = _prever(prever, serie, lista[0], horizonte, temporada, 1)
    if not np.allclose(otra, previsiones[lista[0]], rtol=TOLERANCIA, atol=1e-12):
        raise Problema("prever no es determinista: dos llamadas con la misma historia dan "
                       "previsiones distintas (¿azar sin semilla?)")  # fmt: skip
    # ¿Mira el futuro? Los valores posteriores a cada origen, cambiados en la propia serie del
    # kit (y restaurados después): la historia que recibe prever es la misma.
    originales = serie.to_numpy(dtype=float).copy()
    escala = float(np.nanstd(originales)) or 1.0
    rng = np.random.default_rng(SEMILLA)
    for i, o in enumerate(lista, 1):
        resto = n - o
        try:
            serie.iloc[o:] = originales[o:] * rng.uniform(0.5, 1.5, resto) + rng.normal(
                0, escala, resto
            )
            otra, _ = _prever(prever, serie, o, horizonte, temporada, i)
        finally:
            serie.iloc[:] = originales
        if not np.allclose(otra, previsiones[o], rtol=TOLERANCIA, atol=1e-12):
            raise Problema(f"prever mira el futuro: con los valores posteriores al origen n.º {i} "
                           "cambiados, su previsión cambia, aunque la historia que recibe es la "
                           "misma; usa solo esa historia")  # fmt: skip
    salida = []
    for nombre, a, b in tramos:
        mio, ref = [], []
        for o in lista:
            real = originales[o : o + horizonte][a - 1 : b]
            suyo = previsiones[o][a - 1 : b]
            base = ingenuo(serie.iloc[:o], horizonte, temporada)[a - 1 : b]
            validos = ~np.isnan(real) & ~np.isnan(base)
            mio += list(np.abs(suyo[validos] - real[validos]))
            ref += list(np.abs(base[validos] - real[validos]))
        if not mio:
            salida.append(Tramo(nombre, a, b, None, None, None, 0))
            continue
        mae, mae_ref = float(np.mean(mio)), float(np.mean(ref))
        salida.append(
            Tramo(nombre, a, b, mae, mae_ref, mae / mae_ref if mae_ref > 0 else None, len(mio))
        )
    return Resultado(tuple(lista), tuple(salida), previsiones, lento)


def evaluar(prever, serie: pd.Series, temporada: int, horizonte: int,
            tramos: tuple[tuple[str, int, int], ...]) -> list[Veredicto]:  # fmt: skip
    """Los veredictos del backtest (OK con los errores por tramo, o el FALLO que lo impide)."""
    try:
        r = backtest(prever, serie, temporada, horizonte, tramos)
    except Problema as exc:
        return [de_problema(PARTE, exc)]
    salida = [
        _ok(
            PARTE,
            f"{len(r.origenes)} orígenes consecutivos (horizonte {horizonte}): prever devuelve "
            "el índice pedido, sin NaN, es determinista, no cambia si cambia el futuro de la "
            f"serie del kit y tarda como mucho {num(r.segundos, 2)} s por origen",
        )  # fmt: skip
    ]
    for t in r.tramos:
        if t.n == 0:
            salida.append(_aviso(PARTE, f"tramo {t.nombre}: ningún periodo con valor en los "
                                        "orígenes: sin error que medir"))  # fmt: skip
        elif t.relativo is not None and t.relativo < CASI_CERO:
            salida.append(_aviso(PARTE, f"tramo {t.nombre}: MAE relativo {num(t.relativo)}: "
                                        "sospechosamente perfecto: ¿lee valores futuros de fuera "
                                        "de la serie? (la base o un fichero: el kit no lo puede "
                                        f"ver; {t.n} previsiones)"))  # fmt: skip
        elif t.relativo is None:
            salida.append(_ok(PARTE, f"tramo {t.nombre}: MAE {num(t.mae)}; MAE relativo sin "
                                     "calcular: el estacional ingenuo no se equivoca en este "
                                     f"tramo ({t.n} previsiones)"))  # fmt: skip
        else:
            salida.append(_ok(PARTE, f"tramo {t.nombre}: MAE {num(t.mae)} y MAE relativo "
                                     f"{num(t.relativo)} frente al estacional ingenuo (MAE "
                                     f"{num(t.mae_ingenuo)}; {t.n} previsiones)"))  # fmt: skip
    return salida


def comprobar(declarada: SerieL8, con, con_base: bool) -> list[Veredicto]:
    """La parte prevision: con la base, sobre tu serie; sin ella, una llamada a prever con una
    serie inventada (para decir si está sin completar o si devuelve otra cosa)."""
    try:
        prever = cargar_funcion(METODO, "prever")
        if not con_base:
            serie = serie_inventada(declarada.temporada)
            _prever(prever, serie, len(serie) - declarada.horizonte, declarada.horizonte,
                    declarada.temporada, 1)  # fmt: skip
            return [_ok(PARTE, "prever responde con una serie inventada (sin tu base, sin "
                               "evaluar)")]  # fmt: skip
        if con is None:
            return []
        leida = leer_serie(con, declarada)
    except Problema as exc:
        return [de_problema(PARTE, exc)]
    return [*leida.avisos, *evaluar(prever, leida.serie, declarada.temporada,
                                    declarada.horizonte, declarada.tramos)]  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    def parte(l8, con, con_base):
        if l8.prevision is None:
            return [_fallo(PARTE, "l8.yml no declara la serie de prevision")]
        return comprobar(l8.prevision, con, con_base)

    return main_parte(PARTE, argv, __doc__.splitlines()[0], parte)


if __name__ == "__main__":
    sys.exit(main())
