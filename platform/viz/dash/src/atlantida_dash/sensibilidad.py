"""Pieza «sensibilidad» del laboratorio L10 (capítulo 17, «Simulación what-if»): el what-if usa una
elasticidad supuesta, no medida. Esta pieza repite el what-if para un rango de elasticidades
alrededor del supuesto (el supuesto ± un margen), dibuja el resultado como una banda y dice si la
conclusión (sube o baja el RevPAR) se mantiene en todo el rango o depende del supuesto. No
reimplementa el modelo: cada punto sale de whatif.proyectar. La pestaña what-if la carga con
piezas.cargar("sensibilidad"): sin la pieza, el what-if sigue como estaba, con una nota.

Ya están hechas las constantes, Conclusion, rejilla (el rango de elasticidades), variacion (el
what-if como función del cambio del ADR y de la elasticidad), figura_sensibilidad y
texto_conclusion. En la parte guiada completas dos funciones, marcadas con «COMPLETA»: banda (el
resultado del what-if en todo el rango) y conclusion (si sube, baja o depende del supuesto;
capítulo 17, «Simulación what-if»). Mientras tengan su marca, lanzan NotImplementedError: el
what-if sigue sin la sensibilidad y lo dice en una nota. Las pruebas de esta pieza
(test_sensibilidad_* de test_piezas_l10.py) dicen lo que se espera; compruébalas con
make -C platform l10-comprobar PIEZA=sensibilidad (para comprobar no hace falta make dash: el
comprobador monta tu código); para verla en la aplicación, sí: make -C platform dash."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import pandas as pd
import plotly.graph_objects as go

from . import whatif
from .paleta import contorno, plantilla
from .scorecard import _nulo, numero_es  # noqa: F401 (_nulo, para conclusion)

MARGEN = 0.3  # margen por omisión; en la transferencia eliges el tuyo y lo justificas en la nota
PASOS = 11
LIMITES = (-3.0, 0.0)  # los del deslizador de la elasticidad
KPI = "revpar"
DELTAS_ADR = tuple(d / 100 for d in range(-20, 21))  # los del deslizador del ADR, en tanto por uno
# Una variación relativa de menos de una millonésima se cuenta como sin cambio: un cero en un
# extremo del rango no es un signo.
TOLERANCIA_SIGNO = 1e-6
_TEXTO_SIGNO = {"sube": "sube", "baja": "baja", "sin_cambio": "no cambia"}


@dataclass(frozen=True)
class Conclusion:
    signo: str  # sube, baja, sin_cambio, depende o sin_dato
    minimo: float | None
    central: float | None
    maximo: float | None


def rejilla(
    central: float,
    margen: float = MARGEN,
    pasos: int = PASOS,
    limites: tuple[float, float] = LIMITES,
) -> list[float]:
    """pasos elasticidades equiespaciadas de central − margen a central + margen, acotadas a
    limites, sin repetidos, ordenadas y con central dentro."""
    bajo, alto = limites

    def acotar(x: float) -> float:
        return round(min(alto, max(bajo, x)), 10)

    valores = {acotar(central)}
    if pasos > 1 and margen > 0:
        paso = 2 * margen / (pasos - 1)
        valores |= {acotar(central - margen + i * paso) for i in range(pasos)}
    return sorted(valores)


def variacion(
    actual: dict[str, float | None], escenario: whatif.Escenario, kpi: str = KPI
) -> Callable[[float, float], float | None]:
    """La función (cambio del ADR, elasticidad) -> variación relativa del KPI frente a su valor
    actual, con whatif.proyectar sobre el escenario; None sin valor actual del KPI, del ADR o de
    la ocupación (sin ellos, el what-if no mueve el KPI: no es que no cambie)."""

    def f(delta_adr: float, elasticidad: float) -> float | None:
        antes = actual.get(kpi)
        if antes is None or antes == 0 or None in (actual.get("adr"), actual.get("ocupacion")):
            return None
        e = replace(escenario, delta_adr=delta_adr, elasticidad=elasticidad)
        despues = whatif.proyectar(actual, e).get(kpi)
        return None if despues is None else despues / antes - 1

    return f


def banda(
    proyectar: Callable[[float, float], float | None],
    central: float,
    elasticidades: Sequence[float],
    deltas: Sequence[float],
) -> pd.DataFrame:
    """Una fila por cambio del ADR (delta) con el mínimo, el central y el máximo del resultado
    del what-if sobre las elasticidades del rango; None en los tres si no hay resultado."""
    # COMPLETA: devuelve un DataFrame con las columnas delta, minimo, central y maximo y una fila
    # por cada cambio del ADR de «deltas», en su orden (cap. 17, «Simulación what-if»):
    # - minimo y maximo: el menor y el mayor resultado de proyectar(delta, e) para las
    #   elasticidades e de «elasticidades»;
    # - central: proyectar(delta, central), el del supuesto;
    # - None en las tres si proyectar devuelve None (no hay valor actual del KPI).
    # Cada resultado sale de llamar a «proyectar» (variacion ya lo calcula con el what-if): no
    # rehagas el modelo aquí.
    # Ejemplo de forma (Huerta Común: el ingreso del puesto si el precio por kilo cambia, con un
    # supuesto de −0,4 y el rango [−0,5, −0,4, −0,3]): con deltas [−0,1, 0, 0,1], tres filas,
    # la del 0 con 0 en las tres columnas y la del 0,1 con minimo ≤ central ≤ maximo, todos
    # positivos. Las pruebas test_sensibilidad_* dicen cada caso.
    raise NotImplementedError(
        "completa banda: el mínimo, el central y el máximo del what-if en el rango de "
        "elasticidades, por cambio del ADR (laboratorio L10, pieza sensibilidad)"
    )


def conclusion(b: pd.DataFrame, delta: float) -> Conclusion:
    """¿Sube o baja el resultado con ese cambio del ADR en todo el rango de elasticidades, o
    depende del supuesto? «depende» solo con resultados estrictamente positivos y estrictamente
    negativos (más allá de TOLERANCIA_SIGNO) dentro del rango."""
    # COMPLETA: devuelve la Conclusion de la fila de «b» (la banda) cuyo delta es «delta»
    # (compáralos con una tolerancia, son decimales), con su minimo, central y maximo como float
    # (cap. 17, «Simulación what-if»). Su signo:
    # - «depende» solo si en el rango hay resultados estrictamente positivos y estrictamente
    #   negativos, más allá de TOLERANCIA_SIGNO (un cero en un extremo no es un signo);
    # - si no, «sube» (alguno por encima de TOLERANCIA_SIGNO), «baja» (alguno por debajo de
    #   −TOLERANCIA_SIGNO) o «sin_cambio» (todos dentro de ±TOLERANCIA_SIGNO);
    # - «sin_dato», con None en los tres valores, si ese delta no está en la banda o su fila no
    #   tiene valores (_nulo lee los nulos de pandas).
    # Ejemplo de forma (Huerta Común): para una subida del precio por kilo cuya fila tiene el
    # mínimo, el central y el máximo positivos, Conclusion("sube", minimo, central, maximo) con
    # esos tres valores; si el mínimo es negativo y el máximo positivo (los dos más allá de
    # TOLERANCIA_SIGNO), «depende». Las pruebas test_sensibilidad_* dicen cada caso.
    raise NotImplementedError(
        "completa conclusion: si el resultado sube, baja, no cambia o depende del supuesto en "
        "todo el rango (laboratorio L10, pieza sensibilidad)"
    )


def _pct(x: float) -> str:
    """La variación en %, con su signo; la que se redondea a cero, sin signo."""
    texto = numero_es(100 * x, 1)
    if texto.lstrip("-") == "0,0":
        return "0,0 %"
    return f"{'+' if x >= 0 else ''}{texto} %"


def _elasticidad(x: float) -> str:
    """Una elasticidad con un decimal y el signo menos tipográfico."""
    return numero_es(x, 1).replace("-", "−")


def figura_sensibilidad(b: pd.DataFrame, c: Conclusion, delta: float, paleta: dict) -> go.Figure:
    """La banda mínimo–máximo de la variación del RevPAR frente al cambio del ADR, con la línea
    del supuesto central, el cambio del deslizador (raya vertical) y la línea de 0."""
    tinta = contorno(paleta)
    color = paleta["categorica"][0]
    fig = go.Figure()
    datos = b.dropna(subset=["minimo", "maximo"])
    titulo = "Variación del RevPAR con el rango de elasticidades (modelo simple)"
    if datos.empty:
        fig.add_annotation(
            text="Sin dato del RevPAR, el ADR o la ocupación actuales: no hay resultado",
            showarrow=False,
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
        )
        fig.update_layout(
            template=plantilla(paleta),
            title={"text": titulo},
            xaxis={"visible": False},
            yaxis={"visible": False},
        )
        return fig
    x = [100 * d for d in datos["delta"]]
    fig.add_trace(
        go.Scatter(
            x=x,
            y=[100 * v for v in datos["maximo"]],
            mode="lines",
            line={"width": 0, "color": color},
            name="máximo del rango",
            showlegend=False,
            hovertemplate="ADR %{x:+.0f} %: máximo %{y:+.1f} %<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x,
            y=[100 * v for v in datos["minimo"]],
            mode="lines",
            line={"width": 0, "color": color},
            fill="tonexty",
            fillcolor=color,
            opacity=0.35,
            name="rango de elasticidades supuesto (no es un intervalo de confianza)",
            hovertemplate="ADR %{x:+.0f} %: mínimo %{y:+.1f} %<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x,
            y=[100 * v for v in datos["central"]],
            mode="lines",
            line={"width": 2, "color": tinta},
            name="supuesto central",
            hovertemplate="ADR %{x:+.0f} %: supuesto central %{y:+.1f} %<extra></extra>",
        )
    )
    fig.add_hline(y=0, line={"color": tinta, "width": 1})
    fig.add_vline(x=100 * delta, line={"color": tinta, "width": 1, "dash": "dash"})
    fig.update_layout(
        template=plantilla(paleta),
        title={"text": titulo},
        xaxis={"title": "Cambio del ADR (%)"},
        yaxis={"title": "Variación del RevPAR (%)"},
        legend={"orientation": "h", "y": -0.25},
        margin={"t": 50, "b": 40, "l": 60, "r": 20},
    )
    return fig


def texto_conclusion(c: Conclusion, elasticidades: Sequence[float]) -> str:
    """La conclusión en una frase, con el rango de elasticidades que la sostiene."""
    if c.signo == "sin_dato" or not elasticidades:
        return (
            "Sin dato del RevPAR, el ADR o la ocupación actuales: no se sabe si la conclusión "
            "depende del supuesto."
        )
    a, b = _elasticidad(min(elasticidades)), _elasticidad(max(elasticidades))
    rango = f"Con elasticidades entre {a} y {b}, "
    if c.signo == "depende":
        return (
            rango + f"el RevPAR puede subir o bajar (de {_pct(c.minimo)} a {_pct(c.maximo)}): "
            "la conclusión depende del supuesto."
        )
    if c.signo == "sin_cambio":
        return rango + "el RevPAR no cambia."
    extremo = c.minimo if c.signo == "sube" else c.maximo
    matiz = " (o no cambia en un extremo del rango)" if abs(extremo) <= TOLERANCIA_SIGNO else ""
    return (
        rango + f"el RevPAR {_TEXTO_SIGNO[c.signo]}{matiz} (de {_pct(c.minimo)} a "
        f"{_pct(c.maximo)})."
    )
