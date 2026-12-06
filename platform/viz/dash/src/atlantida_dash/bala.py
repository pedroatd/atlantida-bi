"""Pieza «bala» del laboratorio L10 (capítulo 18, «Gráfico de bala» y su ejercicio 6): una bala por
criterio principal de la evaluación anual de la cadena, en las unidades de su KPI. La barra es el
valor medido; la raya, la meta traducida a esas unidades; las bandas de progreso, los valores del
KPI con los que el progreso del criterio llega a los umbrales ámbar y verde. El semáforo es del
objetivo (la suma ponderada de sus criterios y sus guardarraíles): que un criterio llegue a su
banda verde no pone en verde el objetivo. La pestaña scorecard la carga con
piezas.cargar("bala"): sin la pieza, el scorecard sigue como estaba, con una nota."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go
from dash import html
from plotly.subplots import make_subplots

from .paleta import contorno, plantilla
from .scorecard import _bool, _nulo, _orden_objetivo, _tabla, cifra, decimales_kpis

# Opacidades de la tinta en las tres bandas de progreso (grises, nunca los colores del semáforo):
# cada una contrasta 1,5:1 o más con su vecina, y el texto de tinta se lee sobre la más oscura.
OPACIDADES = (0.05, 0.28, 0.47)
# Unidad de cada KPI (atlantida.yml) como se escribe en el título de su fila.
UNIDAD_LEGIBLE = {"eur": "€", "ratio": "%", "dias": "días", "puntos": "puntos", "conteo": "número"}


@dataclass(frozen=True)
class FilaBala:
    objetivo_id: str
    kpi: str
    nombre: str
    unidad: str
    base: float | None
    actual: float | None
    meta_kpi: float | None
    tramos: tuple[float, float] | None  # dónde el progreso del criterio llega al ámbar y al verde
    cumple: bool | None
    provisional: bool


def umbrales(d) -> dict[str, float]:
    """Los umbrales del semáforo de la definición (progreso desde el que empieza cada color)."""
    return {"verde": d.semaforo.verde, "ambar": d.semaforo.ambar}


def valor_en_progreso(base: float, meta_kpi: float, p: float) -> float:
    """Valor del KPI con el que el progreso hacia la meta vale p. Sirve para los tres tipos de
    criterio porque meta_kpi ya está en unidades del KPI: base·(1 + meta) en variación relativa,
    base + meta en variación absoluta y la meta misma en un umbral."""
    return base + p * (meta_kpi - base)


def filas_bala(
    criterios: pd.DataFrame,
    umbrales: Mapping[str, float],
    nombres: Mapping[str, str],
    unidades: Mapping[str, str],
) -> list[FilaBala]:
    """Una FilaBala por criterio principal de la evaluación anual de la cadena, en el orden de los
    objetivos y, dentro de cada uno, en el de sus criterios."""
    c = criterios[
        (criterios.ambito == "CADENA")
        & (criterios.evaluacion == "anual")
        & (criterios.papel == "principal")
    ]
    filas = []
    for r in sorted(c.itertuples(), key=lambda r: (_orden_objetivo(r.objetivo_id), r.orden)):
        base, actual, meta = (_nulo(v) for v in (r.base, r.actual, r.meta))
        base = None if base is None else float(base)
        actual = None if actual is None else float(actual)
        meta_kpi = tramos = None
        if base is not None and meta is not None and not _bool(getattr(r, "base_cero", False)):
            meta = float(meta)
            if r.tipo == "variacion_relativa":
                meta_kpi = base * (1 + meta)
            elif r.tipo == "variacion_absoluta":
                meta_kpi = base + meta
            else:
                meta_kpi = meta
            # La meta progresa desde la base en el sentido pedido (si no, el progreso es 0).
            avance = meta_kpi - base if r.tipo == "umbral" else meta
            if avance > 0 if r.sentido == "al_menos" else avance < 0:
                tramos = (
                    valor_en_progreso(base, meta_kpi, umbrales["ambar"]),
                    valor_en_progreso(base, meta_kpi, umbrales["verde"]),
                )
        filas.append(
            FilaBala(
                objetivo_id=r.objetivo_id,
                kpi=r.kpi,
                nombre=nombres.get(r.kpi, r.kpi),
                unidad=unidades.get(r.kpi, ""),
                base=base,
                actual=actual,
                meta_kpi=meta_kpi,
                tramos=tramos,
                cumple=_bool(r.cumple),
                provisional=_bool(getattr(r, "completo", True)) is False,
            )
        )
    return filas


def figura_bala(filas: list[FilaBala], paleta: dict) -> go.Figure:
    """Una bala por fila, apiladas, cada una con su propio eje en las unidades de su KPI (desde
    0; invertido si menos es mejor): las longitudes no se comparan entre filas."""
    tinta = contorno(paleta)
    titulo = {"text": "Cada criterio principal frente a su meta (gráfico de bala)"}
    if not filas:
        fig = go.Figure()
        fig.add_annotation(
            text="Sin criterios principales que mostrar", showarrow=False, x=0.5, y=0.5
        )
        fig.update_layout(
            template=plantilla(paleta),
            title=titulo,
            xaxis={"visible": False},
            yaxis={"visible": False},
            height=180,
        )
        return fig
    fig = make_subplots(
        rows=len(filas),
        cols=1,
        subplot_titles=[
            f"{f.objetivo_id} · {f.nombre} ({UNIDAD_LEGIBLE.get(f.unidad, f.unidad)})"
            for f in filas
        ],
        vertical_spacing=0.45 / len(filas),
    )
    decimales = decimales_kpis()
    for i, f in enumerate(filas):
        n = "" if i == 0 else str(i + 1)
        eje_x, dominio_y = f"x{n}", f"y{n} domain"
        valores = [0.0] + [
            v for v in (f.actual, f.base, f.meta_kpi, *(f.tramos or ())) if v is not None
        ]
        # Desde 0 (o desde el valor más negativo) hasta el mayor, con aire para el texto.
        bajo, alto = 1.35 * min(valores), 1.35 * max(valores)
        if bajo == alto:
            alto = 1.0
        invertido = f.meta_kpi is not None and f.base is not None and f.meta_kpi < f.base
        inicio, final = (alto, bajo) if invertido else (bajo, alto)
        if f.tramos is not None:
            ambar, verde = f.tramos
            # De la peor banda (más oscura) a la mejor (más clara), como propone Few.
            bandas = ((inicio, ambar), (ambar, verde), (verde, final))
            for (x0, x1), opacidad in zip(bandas, reversed(OPACIDADES), strict=True):
                fig.add_shape(
                    type="rect",
                    xref=eje_x,
                    yref=dominio_y,
                    x0=x0,
                    x1=x1,
                    y0=0,
                    y1=1,
                    fillcolor=tinta,
                    opacity=opacidad,
                    line={"width": 0},
                    layer="below",
                )
        else:
            fig.add_annotation(
                text="sin bandas de progreso",
                xref=f"{eje_x} domain",
                yref=dominio_y,
                x=1,
                y=1,
                xanchor="right",
                yanchor="top",
                showarrow=False,
            )
        if f.meta_kpi is not None:
            fig.add_shape(
                type="line",
                xref=eje_x,
                yref=dominio_y,
                x0=f.meta_kpi,
                x1=f.meta_kpi,
                y0=0.1,
                y1=0.9,
                line={"color": tinta, "width": 3},
            )
        if f.actual is not None:
            estado = "sin dato" if f.cumple is None else ("cumple" if f.cumple else "no cumple")
            texto = (
                f"{cifra(f.actual, 'umbral', f.unidad, False, decimales.get(f.kpi))} · {estado}"
                + (" (provisional)" if f.provisional else "")
            )
            fig.add_trace(
                go.Bar(
                    x=[f.actual],
                    y=[f.objetivo_id],
                    base=0,
                    orientation="h",
                    width=0.3,
                    marker={"color": tinta},
                    text=[texto],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=texto + "<extra></extra>",
                ),
                row=i + 1,
                col=1,
            )
        else:
            fig.add_annotation(
                text="sin dato",
                xref=f"{eje_x} domain",
                yref=dominio_y,
                x=0.5,
                y=0.5,
                showarrow=False,
            )
        fig.update_xaxes(
            range=[inicio, final],
            tickformat=".0%" if f.unidad == "ratio" else None,
            zeroline=False,
            row=i + 1,
            col=1,
        )
        fig.update_yaxes(showticklabels=False, row=i + 1, col=1)
    fig.update_layout(
        template=plantilla(paleta),
        title=titulo,
        showlegend=False,
        height=80 + 110 * len(filas),
        margin={"t": 70, "b": 30, "l": 30, "r": 30},
    )
    return fig


def tabla_bala(filas: list[FilaBala]) -> html.Table:
    """Vista de tabla del gráfico de bala, con las cifras en la unidad de cada KPI."""
    decimales = decimales_kpis()

    def valor(x, f: FilaBala) -> str:
        return "—" if x is None else cifra(x, "umbral", f.unidad, False, decimales.get(f.kpi))

    filas_tabla = []
    for f in filas:
        ambar, verde = f.tramos or (None, None)
        filas_tabla.append(
            [
                f.objetivo_id,
                f.nombre,
                ("sin dato" if f.actual is None else valor(f.actual, f))
                + (" (provisional)" if f.provisional else ""),
                valor(f.meta_kpi, f),
                valor(ambar, f),
                valor(verde, f),
                "Sin dato" if f.cumple is None else ("Cumple" if f.cumple else "No cumple"),
            ]
        )
    return _tabla(
        "tabla-bala",
        "Cada criterio principal frente a su meta, en las unidades de su KPI",
        (
            "Objetivo",
            "KPI",
            "Valor",
            "Meta",
            "Progreso ámbar desde",
            "Progreso verde desde",
            "¿Cumple?",
        ),
        filas_tabla,
    )
