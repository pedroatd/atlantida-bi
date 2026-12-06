"""Pieza «alerta» del laboratorio L11 (capítulo 18, «Alertas y umbrales»): el historial de una
regla en cada mes cerrado y su fatiga. Una regla de alertas_propias.yml se evalúa como las de
atlantida.yml (atlantida_def.dispara decide si salta; aquí no se reimplementa) en todos los meses
cerrados, y la fatiga resume cuántas veces saltaría. make alertas-historial REGLA=<id> solo dice
«salta en k de n», nunca en qué mes ni en qué ámbito."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from atlantida_def import dispara
from atlantida_def.alertas import muestra_suficiente, umbral_efectivo
from atlantida_def.modelos import Alerta

from .alertas import _de_ambito, _valor, anio_anterior

MAX_PROPORCION = 0.2
"""Una buena alerta calla casi siempre: si salta en más de una de cada cinco evaluaciones,
revísala."""

COLUMNAS = ["ambito", "periodo_id", "valor", "referencia", "umbral", "muestra_ok", "salta"]


@dataclass(frozen=True)
class Fatiga:
    evaluaciones: int
    saltos: int
    sin_referencia: int
    muestra_insuficiente: int
    sin_dato: int
    """Meses sin valor del KPI: no son evaluaciones (ni cuentan en la n ni en el aviso)."""
    aviso: str | None
    """None, «nunca salta» o «salta demasiado»."""


def historial(
    regla: Alerta, kpis: pd.DataFrame, muestras: pd.DataFrame, ignorar_muestra: bool = False
) -> pd.DataFrame:
    """Una fila por ámbito y mes cerrado (completo) del KPI de la regla, en orden de ámbito y mes:
    su valor, la referencia (el mismo mes del año anterior, en deterioro), el umbral efectivo, si
    la muestra llega al mínimo y si la regla salta. Sin referencia, referencia y umbral nulos."""
    todos = kpis[(kpis.kpi == regla.kpi) & (kpis.tipo_periodo == regla.periodo)]
    cerrados = _de_ambito(todos[todos.completo.astype(bool)], "ambito", regla.ambito)
    filas = []
    for (ambito, periodo), g in cerrados.groupby(["ambito", "periodo_id"], sort=True):
        valor = _valor(g.valor.iloc[0])
        periodos = [periodo]
        referencia = None
        if regla.tipo == "deterioro":
            periodos.append(anio_anterior(periodo))
            r = cerrados[(cerrados.ambito == ambito) & (cerrados.periodo_id == periodos[1])]
            referencia = _valor(r.valor.iloc[0]) if len(r) else None
        n = None
        if regla.muestra_minima is not None:
            m = muestras[
                (muestras.ambito == ambito) & (muestras.metrica == regla.muestra_minima.metrica)
            ]
            n = [
                _valor(m[m.periodo_id == p].valor.iloc[0]) if (m.periodo_id == p).any() else None
                for p in periodos
            ]
        filas.append(
            {
                "ambito": ambito,
                "periodo_id": periodo,
                "valor": valor,
                "referencia": referencia,
                "umbral": umbral_efectivo(regla, referencia),
                "muestra_ok": ignorar_muestra or muestra_suficiente(regla, n),
                "salta": dispara(regla, valor, referencia, n, ignorar_muestra),
            }
        )
    return pd.DataFrame(filas, columns=COLUMNAS)


def fatiga(h: pd.DataFrame) -> Fatiga:
    """Cuántas evaluaciones hay (las filas con valor del KPI; las que no lo tienen se cuentan
    aparte, sin dato), cuántas saltan, cuántas no tienen con qué compararse (sin umbral) y cuántas
    no llegan a la muestra mínima. El aviso se decide sobre las evaluaciones con umbral y muestra
    suficiente: ninguna o ningún salto, «nunca salta»; más de MAX_PROPORCION, «salta
    demasiado»."""
    sin_dato = h.valor.isna()
    con_dato = h[~sin_dato]
    sin_umbral = con_dato.umbral.isna()
    sin_muestra = ~sin_umbral & ~con_dato.muestra_ok.astype(bool)
    validas = int((~sin_umbral & ~sin_muestra).sum())
    saltos = int(con_dato.salta.astype(bool).sum())
    aviso = None
    if not validas or not saltos:
        aviso = "nunca salta"
    elif saltos / validas > MAX_PROPORCION:
        aviso = "salta demasiado"
    return Fatiga(
        len(con_dato),
        saltos,
        int(sin_umbral.sum()),
        int(sin_muestra.sum()),
        int(sin_dato.sum()),
        aviso,
    )
