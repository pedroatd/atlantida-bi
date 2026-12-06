"""La distribución placebo de tu medida (la usa make impacto; completa, no es un hueco): el mismo
estimador que mide tu acción, aplicado donde no hay acción, en fechas ficticias, como hace la
plataforma (capítulo 20, «Placebos»):

- la ventana evaluada se traslada hacia atrás de PASO_PLACEBO_DIAS en PASO_PLACEBO_DIAS días
  (cuatro semanas: se conserva la mezcla de días de la semana), mientras su año de comparación
  (la misma ventana un año antes) siga dentro de tus datos; solo cuentan las ventanas que terminan
  antes del inicio de la acción;
- en cada una, con todos los grupos del mismo tamaño que tu piloto (en antes y después, entre
  todas las unidades de tu serie; con control, entre las de tu piloto y tu control, y el resto
  hace de control), hasta MAX_GRUPOS por fecha (si hay más, una muestra fija, siempre la misma);
- solo celdas limpias: se salta el grupo si otra acción de tu definicion.yml que puede mover el
  KPI (su KPI de éxito o un guardarraíl) está en marcha en esa ventana o en su año de
  comparación (el kit la cuenta en todas tus unidades: lo prudente);
- cada estimación que no es None es un placebo. Su raíz del error cuadrático medio es el error
  placebo: el ruido con el que se compara tu efecto.

El KPI de un grupo en una ventana es la media de valor en sus filas (unidad y día o mes) o, si tu
serie trae peso (el denominador de un cociente), su media ponderada: un cociente de sumas."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from datetime import date
from itertools import combinations

import pandas as pd
from comun import ANTES_DESPUES, Ventana, _extension, desplazar, trasladar

PASO_PLACEBO_DIAS = 28
"""Paso entre fechas ficticias: cuatro semanas, el de la plataforma."""
MAX_GRUPOS = 200
"""Grupos por fecha ficticia, como mucho (con muchas unidades, las combinaciones se disparan)."""
SEMILLA = 11


class Serie:
    """La serie de tu KPI (unidad, fecha, valor y peso), con el KPI de un grupo en una ventana:
    suma(valor · peso) / suma(peso), con peso 1 si tu serie no lo trae. Guarda cada ventana."""

    def __init__(self, df: pd.DataFrame):
        df = df.dropna(subset=["valor"])
        if "peso" not in df.columns:
            df = df.assign(peso=1.0)
        df = df.dropna(subset=["peso"])
        self.df = df.assign(producto=df.valor * df.peso)
        self.unidades = sorted(set(self.df.unidad))
        self.primera: date | None = min(self.df.fecha) if len(self.df) else None
        self._ventanas: dict[tuple[date, date], dict[str, tuple[float, float]]] = {}

    def _sumas(self, desde: date, hasta: date) -> dict[str, tuple[float, float]]:
        clave = (desde, hasta)
        if clave not in self._ventanas:
            f = self.df[(self.df.fecha >= desde) & (self.df.fecha <= hasta)]
            g = f.groupby("unidad")[["producto", "peso"]].sum()
            self._ventanas[clave] = {u: (float(p), float(w)) for u, p, w in
                                     zip(g.index, g.producto, g.peso, strict=True)}  # fmt: skip
        return self._ventanas[clave]

    def kpi(self, unidades: Sequence[str], v: Ventana) -> float | None:
        """El KPI del grupo en los días de la ventana (de desde a hasta); None sin filas o con
        peso total 0."""
        sumas = self._sumas(v.desde, v.hasta)
        num = sum(sumas[u][0] for u in unidades if u in sumas)
        den = sum(sumas[u][1] for u in unidades if u in sumas)
        return num / den if den else None


def fechas_ficticias(v: Ventana, primera: date | None) -> list[Ventana]:
    """Las ventanas trasladadas hacia atrás de PASO_PLACEBO_DIAS en PASO_PLACEBO_DIAS días cuyo
    año de comparación empieza dentro de tus datos (desde «primera»), sin las que se solapan con
    la ventana evaluada."""
    if primera is None:
        return []
    out, n = [], 1
    while desplazar(w := trasladar(v, -n * PASO_PLACEBO_DIAS), 1).desde >= primera:
        if w.hasta < v.desde:
            out.append(w)
        n += 1
    return out


def _grupos(universo: list[str], k: int) -> list[tuple[str, ...]]:
    """Los grupos de tamaño k del universo, en orden; si son más de MAX_GRUPOS, una muestra fija."""
    if k <= 0 or k > len(universo):
        return []
    if math.comb(len(universo), k) <= MAX_GRUPOS:
        return list(combinations(universo, k))
    azar = random.Random(SEMILLA)
    elegidos: set[tuple[str, ...]] = set()
    while len(elegidos) < MAX_GRUPOS:
        elegidos.add(tuple(sorted(azar.sample(universo, k))))
    return sorted(elegidos)


def limpia(trat: Sequence, unidades: Sequence[str], v: Ventana, accion) -> bool:
    """Ninguna acción distinta de la medida trata a esas unidades en los días de la ventana (del
    primero admitido al corte) con el KPI de éxito de la medida (Tratamiento.toca), como
    impacto.limpia de la plataforma: una celda tratada no es ruido y sesgaría el error placebo."""
    de, hasta = _extension(v)
    return not any(
        t.accion_id != accion.id and t.toca(unidades, de, hasta, accion.kpi_exito) for t in trat
    )


def placebos(serie, accion, grupos: dict, estimar: Callable, trat: Sequence = ()) -> list[float]:
    """Los placebos de la acción: el mismo estimador («estimar», tu pieza) con su método y su tipo
    en cada fecha ficticia y cada grupo del tamaño del piloto, solo en celdas limpias (ninguna
    otra acción de «trat», tus Tratamiento, trata a esas unidades con ese KPI en la ventana ni en
    su año de comparación). «serie», un DataFrame (unidad, fecha, valor y, si quieres, peso) o una
    Serie; «grupos», {"piloto": […], "control": […]}."""
    s = serie if isinstance(serie, Serie) else Serie(serie)
    metodo, tipo = accion.metodo_evaluacion, accion.tipo
    piloto, control = list(grupos.get("piloto") or []), list(grupos.get("control") or [])
    con_control = metodo != ANTES_DESPUES
    universo = sorted(set(piloto) | set(control)) if con_control else list(s.unidades)
    valores: list[float] = []
    for w in fechas_ficticias(accion.evaluacion, s.primera):
        w0 = desplazar(w, 1)
        for g in _grupos(universo, len(piloto)):
            resto = [u for u in universo if u not in g]
            if con_control and not resto:
                continue
            usadas = list(g) + (resto if con_control else [])
            if not (limpia(trat, usadas, w, accion) and limpia(trat, usadas, w0, accion)):
                continue
            ap, dp = s.kpi(g, w0), s.kpi(g, w)
            if con_control:
                x = estimar(metodo, tipo, ap, dp, s.kpi(resto, w0), s.kpi(resto, w))
            else:
                x = estimar(metodo, tipo, ap, dp)
            if x is not None:
                valores.append(float(x))
    return valores
