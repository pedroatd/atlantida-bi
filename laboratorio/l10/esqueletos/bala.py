"""Pieza «bala» del laboratorio L10 (capítulo 18, «Gráfico de bala» y su ejercicio 6): una bala por
criterio principal de la evaluación anual de la cadena, en las unidades de su KPI. La barra es el
valor medido; la raya, la meta traducida a esas unidades; las bandas de progreso, los valores del
KPI con los que el progreso del criterio llega a los umbrales ámbar y verde. El semáforo es del
objetivo (la suma ponderada de sus criterios y sus guardarraíles): que un criterio llegue a su
banda verde no pone en verde el objetivo. La pestaña scorecard la carga con
piezas.cargar("bala"): sin la pieza, el scorecard sigue como estaba, con una nota.

Ya están hechas FilaBala, umbrales, valor_en_progreso y tabla_bala. En la parte guiada completas
dos funciones, marcadas con «COMPLETA»: filas_bala (una fila por criterio principal, con la meta
y las bandas de progreso en las unidades de su KPI) y figura_bala (una bala por fila, apiladas;
capítulo 18, «Gráfico de bala»). Mientras tengan su marca, lanzan NotImplementedError: el
scorecard sigue sin la bala y lo dice en una nota. Las pruebas de esta pieza (test_bala_* de
test_piezas_l10.py) dicen lo que se espera; compruébalas con
make -C platform l10-comprobar PIEZA=bala (para comprobar no hace falta make dash: el comprobador
monta tu código); para verla en la aplicación, sí: make -C platform dash."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go
from dash import html
from plotly.subplots import make_subplots  # noqa: F401 (para figura_bala)

from .paleta import contorno, plantilla  # noqa: F401 (para figura_bala)
from .scorecard import _bool, _nulo, _orden_objetivo, _tabla, cifra, decimales_kpis  # noqa: F401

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
    # COMPLETA: devuelve una FilaBala por criterio de «criterios» (las columnas de la tabla
    # objetivo_criterio: objetivo_id, orden, kpi, papel —principal o guardarrail—, tipo
    # —variacion_relativa, variacion_absoluta o umbral—, sentido —al_menos o como_maximo—, meta
    # —con su signo: −0.1 en una variación relativa que debe bajar un 10 %—, evaluacion, ambito,
    # base, actual, cumple, base_cero y completo) con ambito CADENA, evaluacion anual y papel
    # principal, en el orden de los objetivos (el de _orden_objetivo: H2 antes que H10) y,
    # dentro de cada uno, en el de su columna «orden» (cap. 18, «Gráfico de bala»):
    # - objetivo_id, kpi, base, actual y cumple, los del criterio (None sin dato: _nulo y _bool
    #   leen los nulos de pandas); nombre y unidad, los de «nombres» y «unidades» (si no están,
    #   el id del KPI y ""); provisional, True solo si la columna «completo» es False;
    # - meta_kpi: la meta del criterio en las unidades de su KPI, según su tipo (el docstring de
    #   valor_en_progreso lo dice para los tres); None sin base, sin meta o con base_cero;
    # - tramos: las bandas de progreso, los valores del KPI con los que el progreso del criterio
    #   llega a los umbrales ámbar y verde, con valor_en_progreso y los umbrales recibidos; None
    #   sin meta_kpi o si la meta no progresa desde la base en el sentido del criterio
    #   (atlantida_def.logro da entonces un progreso 0).
    # Ejemplo de forma (Huerta Común, con umbrales {"verde": 0.8, "ambar": 0.5}): el criterio
    # «el ingreso del puesto sube al menos un 10 %», con base 200 € y actual 212 €, da
    # FilaBala("H1", "ingreso_puesto", "Ingreso del puesto", "eur", 200.0, 212.0, 220.0,
    # (210.0, 216.0), False, False). Las pruebas test_bala_* dicen cada caso.
    raise NotImplementedError(
        "completa filas_bala: una fila por criterio principal, con la meta y las bandas de "
        "progreso en las unidades de su KPI (laboratorio L10, pieza bala)"
    )


def figura_bala(filas: list[FilaBala], paleta: dict) -> go.Figure:
    """Una bala por fila, apiladas, cada una con su propio eje en las unidades de su KPI (desde
    0; invertido si menos es mejor): las longitudes no se comparan entre filas."""
    # COMPLETA: devuelve una figura con una bala por fila de «filas», apiladas, cada una con su
    # propio eje x en las unidades de su KPI (make_subplots con una fila por bala y una columna;
    # cap. 18, «Gráfico de bala»):
    # - una barra fina horizontal (go.Bar con orientation="h"), de tinta (contorno(paleta)),
    #   desde 0 hasta «actual», con un texto con la cifra (cifra, en la unidad del KPI) y
    #   «cumple», «no cumple» o «sin dato» (el color nunca es la única señal), más
    #   «(provisional)» si la fila lo es;
    # - tres bandas de progreso grises (formas rect con layer="below", de tinta con las
    #   opacidades de OPACIDADES, nunca los colores del semáforo): desde el inicio del eje hasta
    #   el primer valor de tramos (ámbar), de ahí al segundo (verde) y de este al final del eje;
    # - una raya vertical (forma line) en meta_kpi;
    # - el eje x invertido si meta_kpi es menor que la base (menos es mejor);
    # - el título de cada fila, «<objetivo> · <nombre> (<unidad>)», con UNIDAD_LEGIBLE;
    # - sin actual, sin barra y con una anotación «sin dato»; sin tramos (None), sin bandas y
    #   con una anotación «sin bandas de progreso»; sin filas, una figura vacía que lo diga;
    # - la plantilla de la paleta, en el layout como template=plantilla(paleta) (es una plantilla
    #   de Plotly, con su propio «layout»: no va suelta en update_layout).
    # Ejemplo de forma (Huerta Común): con dos filas, el ingreso del puesto (en €) y la merma de
    # la cosecha (en %, mejor cuanto menor), una figura con xaxis y xaxis2, una barra en cada eje,
    # seis rect grises, dos rayas de meta y el eje de la merma invertido. Las pruebas test_bala_*
    # dicen cada caso.
    raise NotImplementedError(
        "completa figura_bala: una bala por fila, con su barra, sus bandas grises y su raya de "
        "meta (laboratorio L10, pieza bala)"
    )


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
