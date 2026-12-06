"""Scorecard de objetivos (capítulo 3 y 18): índice de logro y semáforo de cada objetivo con la
misma regla de atlantida_def.logro (los calcula marts_kpi.objetivo_logro). Jerarquía: tarjetas
arriba el resumen (barras del índice con su valor escrito y su tabla) y debajo una tarjeta por
objetivo, en rejilla y con los colores de la paleta, con la tabla de sus criterios."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

import pandas as pd
import plotly.graph_objects as go
from atlantida_def import cargar_definicion, decimales_kpi
from atlantida_def import numero_es as numero_es  # el formato compartido con Superset
from atlantida_def.formato import DECIMALES_UNIDAD, redondear
from dash import dcc, html

from . import piezas
from .paleta import TEXTO_SEMAFORO, colores_semaforo, contorno, plantilla


@dataclass(frozen=True)
class Tarjeta:
    objetivo_id: str
    enunciado: str
    indice: float | None
    semaforo: str
    texto: str
    guardarrailes_ok: bool | None
    logrado: bool | None
    pendiente: str
    datos_completos: bool = True
    sin_dato: str = ""  # nombres legibles de los KPI sin dato (pendiente lleva los identificadores)


def _nulo(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA else v


def _bool(v):
    v = _nulo(v)
    return None if v is None else bool(v)


@lru_cache(maxsize=1)
def nombres_kpi() -> dict[str, str]:
    """Nombre legible de cada KPI, de atlantida.yml (si falla, el identificador)."""
    try:
        return {k.id: k.nombre for k in cargar_definicion().kpis}
    except Exception:  # noqa: BLE001 - el nombre es un adorno: nunca debe tumbar el panel
        return {}


@lru_cache(maxsize=1)
def decimales_kpis() -> dict[str, int]:
    """Decimales de cada KPI (atlantida_def.decimales_kpi: las medias de días llevan uno)."""
    try:
        return {k.id: decimales_kpi(k.unidad, k.formula) for k in cargar_definicion().kpis}
    except Exception:  # noqa: BLE001 - sin definición, los decimales de la unidad
        return {}


@lru_cache(maxsize=1)
def unidades_kpi() -> dict[str, str]:
    """Unidad de cada KPI, de atlantida.yml (ratio, eur, dias, puntos o conteo)."""
    try:
        return {k.id: k.unidad for k in cargar_definicion().kpis}
    except Exception:  # noqa: BLE001 - sin unidad se muestra el número con dos decimales
        return {}


def _nombre(kpi: str) -> str:
    return nombres_kpi().get(kpi, kpi)


def _orden_objetivo(oid: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", oid)]


def tarjetas(
    logro: pd.DataFrame, ambito: str = "CADENA", evaluacion: str = "anual"
) -> list[Tarjeta]:
    f = logro[(logro.ambito == ambito) & (logro.evaluacion == evaluacion)]
    f = f.sort_values("objetivo_id", key=lambda s: s.map(_orden_objetivo))
    out = []
    for r in f.itertuples():
        pendiente = _nulo(r.kpis_sin_dato) or ""
        completos = _bool(getattr(r, "datos_completos", True))
        out.append(
            Tarjeta(
                r.objetivo_id,
                r.enunciado,
                _nulo(r.indice),
                r.semaforo,
                TEXTO_SEMAFORO[r.semaforo],
                _bool(r.guardarrailes_ok),
                _bool(r.logrado),
                pendiente,
                completos is not False,
                ", ".join(_nombre(k.strip()) for k in pendiente.split(",") if k.strip()),
            )
        )
    return out


def _indice_es(i: float | None) -> str:
    return numero_es(i) if i is not None else "sin datos"


def _estado(t: Tarjeta) -> str:
    return "Definitivo" if t.datos_completos else "Provisional"


def _guardarrailes(t: Tarjeta) -> str:
    if t.guardarrailes_ok is None:
        return "Guardarraíles: sin dato"
    return "Guardarraíles: se cumplen" if t.guardarrailes_ok else "Guardarraíles: no se cumplen"


def figura_indices(ts: list[Tarjeta], paleta: dict) -> go.Figure:
    con = [t for t in ts if t.indice is not None]
    colores = colores_semaforo(paleta)
    fig = go.Figure(
        go.Bar(
            x=[t.objetivo_id for t in con],
            y=[t.indice for t in con],
            marker={
                "color": [colores[t.semaforo] for t in con],
                # contorno de tinta: la marca se distingue del fondo (3:1) aunque el relleno no
                "line": {"color": contorno(paleta), "width": 2},
            },
            text=[f"{numero_es(t.indice)} · {t.texto}" for t in con],
            textposition="outside",
            hovertemplate="%{x}: índice %{y:.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        template=plantilla(paleta),
        yaxis={"range": [0, 1.15], "title": "Índice de logro (0 a 1)"},
        xaxis={"title": "Objetivo"},
        showlegend=False,
        margin={"t": 30, "b": 40, "l": 60, "r": 20},
        title={"text": "Índice de logro por objetivo"},
    )
    return fig


_DECIMALES = DECIMALES_UNIDAD  # los de atlantida_def.formato, compartidos con Superset


def cifra(x, tipo: str, unidad: str, con_signo: bool = False, decimales: int | None = None) -> str:
    """Cifra de un criterio según su tipo y la unidad del KPI (formato español): variaciones
    relativas en %; proporciones en % (niveles) o en puntos porcentuales (variaciones absolutas);
    euros con dos decimales; puntos con uno; días y recuentos sin decimales salvo que el KPI sea
    una media (`decimales`, de decimales_kpis())."""
    x = _nulo(x)
    if x is None:
        return "sin dato"
    x = float(x)
    if tipo == "variacion_relativa" or unidad == "ratio":
        dec, valor = 1, 100 * x
        sufijo = " p. p." if tipo == "variacion_absoluta" else " %"
    else:
        dec = decimales if decimales is not None else _DECIMALES.get(unidad, 2)
        valor = x
        sufijo = " €" if unidad == "eur" else ""
    valor = redondear(valor, dec)  # comercial y sin «-0,0», como Superset
    signo = "+" if con_signo and valor >= 0 else ""
    return f"{signo}{numero_es(valor, dec)}{sufijo}"


def texto_meta(tipo: str, sentido: str, meta, unidad: str, decimales: int | None = None) -> str:
    """Meta con su sentido: «≥ +8,0 %», «≤ 18,0 %», «≥ -2,0 p. p.»."""
    if _nulo(meta) is None:
        return "—"
    simbolo = "≥" if sentido == "al_menos" else "≤"
    return f"{simbolo} {cifra(meta, tipo, unidad, tipo != 'umbral', decimales)}"


def _meta(r) -> str:
    return texto_meta(
        r.tipo, r.sentido, r.meta, unidades_kpi().get(r.kpi, ""), decimales_kpis().get(r.kpi)
    )


def _cumple(r) -> str:
    c = _bool(r.cumple)
    return "Sin dato" if c is None else ("Cumple" if c else "No cumple")


def _tabla(id_: str, titulo: str, cabecera: tuple[str, ...], filas: list[list[str]]) -> html.Table:
    return html.Table(
        [
            html.Caption(titulo),
            html.Thead(html.Tr([html.Th(x, scope="col") for x in cabecera])),
            html.Tbody([html.Tr([html.Td(c) for c in fila]) for fila in filas]),
        ],
        id=id_,
        className="tabla-accesible",
    )


def tabla_criterios(criterios: pd.DataFrame, objetivo_id: str, ambito: str) -> html.Table:
    f = criterios[
        (criterios.objetivo_id == objetivo_id)
        & (criterios.ambito == ambito)
        & (criterios.evaluacion == "anual")
    ]
    filas = []
    for r in f.sort_values("orden").itertuples():
        provisional = _bool(getattr(r, "completo", True)) is False
        filas.append(
            [
                f"{_nombre(r.kpi)} ({r.kpi})" if _nombre(r.kpi) != r.kpi else r.kpi,
                r.papel,
                cifra(
                    r.magnitud,
                    r.tipo,
                    unidades_kpi().get(r.kpi, ""),
                    r.tipo != "umbral",
                    decimales_kpis().get(r.kpi),
                )
                + (" (provisional)" if provisional else ""),
                _meta(r),
                _cumple(r),
            ]
        )
    return _tabla(
        f"tabla-criterios-{objetivo_id}",
        f"Criterios del objetivo {objetivo_id}",
        ("KPI", "Papel", "Variación o valor", "Meta", "¿Cumple?"),
        filas,
    )


def seccion_bala(datos, paleta: dict) -> list:
    """El gráfico de bala y su tabla (pieza «bala» del laboratorio L10, cargada al usarla); sin
    la pieza, una nota en su sitio."""
    titulo = html.H3("Cada criterio principal frente a su meta")
    try:
        d = cargar_definicion()
    except Exception:  # noqa: BLE001 - sin definición no hay umbrales: la bala no se dibuja
        return [titulo, piezas.nota("bala", "no tiene los umbrales del semáforo")]
    u, motivo = piezas.llamar("bala", "umbrales", d)
    if not motivo:
        filas, motivo = piezas.llamar(
            "bala", "filas_bala", datos.criterios, u, nombres_kpi(), unidades_kpi()
        )
    if not motivo:
        figura, motivo = piezas.llamar("bala", "figura_bala", filas, paleta)
    if not motivo:
        tabla, motivo = piezas.llamar("bala", "tabla_bala", filas)
    if not motivo and not (isinstance(figura, go.Figure) and isinstance(tabla, html.Table)):
        motivo = "falló: no devuelve una figura y una tabla"
    # con algún actual que dibujar, un gráfico en blanco es la pieza; sin ninguno, son los datos
    if not motivo and any(f.actual is not None for f in filas) and not figura.data:
        motivo = "falló: la figura no dibuja ninguna barra"
    if motivo:
        return [titulo, piezas.nota("bala", motivo)]
    return [
        titulo,
        dcc.Graph(id="grafico-bala", figure=figura, config={"displaylogo": False}),
        tabla,
    ]


def layout(datos, paleta: dict) -> html.Div:
    ts = tarjetas(datos.logro)
    colores = colores_semaforo(paleta)
    tinta = contorno(paleta)
    tarjetas_html = [
        html.Div(
            [
                html.H3(f"{t.objetivo_id}: {t.enunciado}"),
                html.P(f"Índice de logro: {_indice_es(t.indice)}"),
                html.P(
                    f"Semáforo: {t.texto}",
                    className=f"semaforo semaforo-{t.semaforo}",
                    style={
                        "borderLeft": f"8px solid {colores[t.semaforo]}",
                        "outline": f"1px solid {tinta}",
                        "paddingLeft": "8px",
                    },
                ),
                *(
                    []
                    if t.datos_completos
                    else [html.P("Provisional: el periodo aún no ha madurado o faltan datos.")]
                ),
                html.P(_guardarrailes(t)),
                html.P(
                    f"Sin dato: {t.sin_dato}" if t.sin_dato else ("Logrado" if t.logrado else "")
                ),
                tabla_criterios(datos.criterios, t.objetivo_id, "CADENA"),
            ],
            className="tarjeta",
            style={
                "background": paleta["bruma"],
                "border": f"1px solid {tinta}",
                "borderTop": f"6px solid {colores[t.semaforo]}",
                "borderRadius": "6px",
                "padding": "0.75rem 1rem",
                "overflowX": "auto",
            },
            role="region",
            **{"aria-label": f"Objetivo {t.objetivo_id}"},
        )
        for t in ts
    ]
    resumen = _tabla(
        "tabla-indices",
        "Índice de logro y semáforo por objetivo",
        ("Objetivo", "Índice", "Semáforo", "Estado"),
        [[t.objetivo_id, _indice_es(t.indice), t.texto, _estado(t)] for t in ts],
    )
    # Jerarquía: el resumen (gráfico y su tabla) arriba, la bala de cada criterio principal (con
    # su tabla) y el detalle de cada objetivo, debajo
    return html.Div(
        [
            html.H2(f"Scorecard de objetivos — {datos.anio_evaluado} (cadena)"),
            dcc.Graph(
                id="grafico-indices",
                figure=figura_indices(ts, paleta),
                config={"displaylogo": False},
            ),
            resumen,
            *seccion_bala(datos, paleta),
            html.H3("Detalle de cada objetivo"),
            html.Div(
                tarjetas_html,
                className="tarjetas",
                style={
                    "display": "grid",
                    "gridTemplateColumns": "repeat(auto-fit, minmax(28rem, 1fr))",
                    "gap": "1rem",
                },
            ),
        ]
    )
