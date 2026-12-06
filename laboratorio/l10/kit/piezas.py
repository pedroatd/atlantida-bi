"""Tus piezas del laboratorio L10, para tu proyecto: las mismas cinco funciones, con las mismas
firmas, que las de la parte guiada (bala.py, sensibilidad.py y cautelas.py de la plataforma),
sobre los tipos del kit (FilaBala, Conclusion, Tarjeta y Parrafo de comun.py, con los mismos
campos). Puedes partir de tu solución de la parte guiada: cambia los import (las utilidades del
kit están en comun.py) y nada más.

- bala (capítulo 18, «Gráfico de bala»): filas_bala y figura_bala;
- sensibilidad (capítulo 17, «Simulación what-if»): banda y conclusion;
- informe (capítulo 19): cautelas.

Cada función lleva su marca «# COMPLETA» y lanza HuecoSinCompletar mientras no la completes:
make comprobar dice entonces «sin completar» en su parte, con el fichero y la línea. Cuando la
completes, borra su marca. Las pruebas de pruebas_piezas.py (test_bala_*, test_sensibilidad_* y
test_informe_*, las mismas reglas que las de la parte guiada) dicen lo que se espera; make
comprobar las ejecuta, y make bala, make sensibilidad y make informe, las de su parte."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import pandas as pd
import plotly.graph_objects as go
from comun import (  # noqa: F401 (para tus piezas)
    UNIDAD_LEGIBLE,
    Conclusion,
    FilaBala,
    HuecoSinCompletar,
    Parrafo,
    Tarjeta,
    _bool,
    _nulo,
    cifra,
    contorno,
    orden_objetivo,
    plantilla,
)
from plotly.subplots import make_subplots  # noqa: F401 (para figura_bala)

# --- bala -----------------------------------------------------------------------------------------

# Opacidades de la tinta en las tres bandas de progreso (grises, nunca los colores del semáforo):
# cada una contrasta 1,5:1 o más con su vecina, y el texto de tinta se lee sobre la más oscura.
OPACIDADES = (0.05, 0.28, 0.47)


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
    """Una FilaBala por criterio principal de la evaluación anual de tu proyecto, en el orden de
    los objetivos y, dentro de cada uno, en el de sus criterios."""
    # COMPLETA: devuelve una FilaBala por criterio de «criterios» (la tabla de logro_kit.criterios,
    # con las columnas de la parte guiada: objetivo_id, orden, kpi, papel —principal o
    # guardarrail—, peso, tipo —variacion_relativa, variacion_absoluta o umbral—, sentido
    # —al_menos o como_maximo—, meta —con su signo: −0.1 en una variación relativa que debe bajar
    # un 10 %—, evaluacion, ambito, base, actual, magnitud, cumple, progreso, base_cero y
    # completo; el kit pone ambito CADENA, todo tu proyecto, y evaluacion anual, tu periodo
    # evaluado) con ambito CADENA, evaluacion anual y papel principal, en el orden de los
    # objetivos (orden_objetivo: O2 antes que O10) y, dentro de cada uno, en el de su columna
    # «orden» (cap. 18, «Gráfico de bala»):
    # - objetivo_id, kpi, base, actual y cumple, los del criterio (None sin dato: _nulo y _bool
    #   leen los nulos de pandas); nombre y unidad, los de «nombres» y «unidades» (si no están,
    #   el id del KPI y ""); provisional, True solo si la columna «completo» es False;
    # - meta_kpi: la meta en las unidades de su KPI, según su tipo (lo dice el docstring de
    #   valor_en_progreso); None sin base, sin meta o con base_cero;
    # - tramos: las bandas de progreso, los valores del KPI con los que el progreso del criterio
    #   llega a los umbrales ámbar y verde, con valor_en_progreso y los umbrales recibidos; None
    #   sin meta_kpi o si la meta no progresa desde la base en el sentido del criterio
    #   (logro_kit.progreso da entonces 0).
    # Ejemplo de forma (Huerta Común, umbrales {"verde": 0.8, "ambar": 0.5}): «el ingreso del
    # puesto sube al menos un 10 %», con base 200 € y actual 212 €, da FilaBala("H1",
    # "ingreso_puesto", "Ingreso del puesto", "eur", 200.0, 212.0, 220.0, (210.0, 216.0), False,
    # False). Las pruebas test_bala_* de pruebas_piezas.py dicen cada caso.
    raise HuecoSinCompletar("piezas.py, filas_bala", "una fila por criterio principal, con la "
                                                     "meta y las bandas de progreso en las "
                                                     "unidades de su KPI (pieza bala)")  # fmt: skip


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
    # seis rect grises, dos rayas de meta y el eje de la merma invertido.
    raise HuecoSinCompletar("piezas.py, figura_bala", "una bala por fila, con su barra, sus "
                                                      "bandas grises y su raya de meta (pieza "
                                                      "bala)")  # fmt: skip


# --- sensibilidad ---------------------------------------------------------------------------------

# Una variación relativa de menos de una millonésima se cuenta como sin cambio: un cero en un
# extremo del rango no es un signo.
TOLERANCIA_SIGNO = 1e-6


def banda(
    proyectar: Callable[[float, float], float | None],
    central: float,
    elasticidades: Sequence[float],
    deltas: Sequence[float],
) -> pd.DataFrame:
    """Una fila por cambio de la palanca (delta) con el mínimo, el central y el máximo del
    resultado del what-if sobre las elasticidades del rango; None en los tres si no hay
    resultado."""
    # COMPLETA: devuelve un DataFrame con las columnas delta, minimo, central y maximo y una fila
    # por cada cambio de la palanca de «deltas», en su orden (cap. 17, «Simulación what-if»):
    # - minimo y maximo: el menor y el mayor resultado de proyectar(delta, e) para las
    #   elasticidades e de «elasticidades»;
    # - central: proyectar(delta, central), el de tu supuesto;
    # - None en las tres si proyectar devuelve None.
    # Cada resultado sale de llamar a «proyectar» (sensibilidad_kit.variacion ya lo calcula con
    # el what-if de tu proyecto): no rehagas el modelo aquí.
    # Ejemplo de forma (Huerta Común: el ingreso del puesto si el precio por kilo cambia, con un
    # supuesto de −0,4 y el rango [−0,5, −0,4, −0,3]): con deltas [−0,1, 0, 0,1], tres filas,
    # la del 0 con 0 en las tres columnas y la del 0,1 con minimo ≤ central ≤ maximo, todos
    # positivos. Las pruebas test_sensibilidad_* de pruebas_piezas.py dicen cada caso.
    raise HuecoSinCompletar("piezas.py, banda", "el mínimo, el central y el máximo del what-if en "
                                                "el rango de elasticidades, por cambio de la "
                                                "palanca (pieza sensibilidad)")  # fmt: skip


def conclusion(b: pd.DataFrame, delta: float) -> Conclusion:
    """¿Sube o baja el resultado con ese cambio de la palanca en todo el rango de elasticidades,
    o depende del supuesto? «depende» solo con resultados estrictamente positivos y
    estrictamente negativos (más allá de TOLERANCIA_SIGNO) dentro del rango."""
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
    # TOLERANCIA_SIGNO), «depende».
    raise HuecoSinCompletar("piezas.py, conclusion", "si el resultado sube, baja, no cambia o "
                                                     "depende del supuesto en todo el rango "
                                                     "(pieza sensibilidad)")  # fmt: skip


# --- informe --------------------------------------------------------------------------------------

TITULO = "Lo que no se puede afirmar todavía"
FRASE_CAUSAS = (
    "Este informe no atribuye las variaciones a ninguna causa: medir el efecto de una acción pide "
    "compararla con un grupo de control (capítulo 20)."
)
FRASE_SUPUESTO = (
    "El what-if usa una elasticidad supuesta, no medida: su pestaña enseña cuánto depende la "
    "conclusión de ese supuesto."
)
# Expresiones que atribuyen causas; se buscan sin mayúsculas y con límites de palabra (\b…\b),
# así que cada contracción (al, del), género y número va aparte.
VOCABULARIO_CAUSAL = (
    "debido a",
    "debido al",
    "debida a",
    "debida al",
    "debidos a",
    "debidos al",
    "debidas a",
    "debidas al",
    "gracias a",
    "gracias al",
    "a causa de",
    "a causa del",
    "por culpa de",
    "por culpa del",
    "se debe a",
    "se debe al",
    "se deben a",
    "se deben al",
    "provocó",
    "provocaron",
    "provocado",
    "provocada",
    "provocados",
    "provocadas",
    "causó",
    "causaron",
    "causado",
    "causada",
    "causados",
    "causadas",
    "impulsado por",
    "impulsada por",
    "impulsados por",
    "impulsadas por",
    "porque",
)


def cautelas(ts: Sequence[Tarjeta], criterios: pd.DataFrame, nombres: Mapping[str, str]) -> Parrafo:
    """El párrafo de cautelas: una frase por objetivo provisional (en el orden de ts), una con los
    KPI sin dato, una por objetivo con sus principales cumplidos y algún guardarraíl incumplido,
    y las frases de las causas y del supuesto."""
    # COMPLETA: devuelve Parrafo(TITULO, texto), con estas frases en este orden (cap. 19):
    # - una por cada tarjeta de «ts» sin datos completos (datos_completos False), en el orden de
    #   «ts», que nombre su objetivo (objetivo_id) y diga que sus datos son provisionales;
    # - una con los KPI sin dato de todas las tarjetas (su campo «pendiente», ids separados por
    #   comas), con su nombre legible de «nombres» (el id si no está) y sin repetir ninguno;
    # - una por cada objetivo cuyos criterios principales se cumplen todos y algún guardarraíl
    #   no (criterios con ambito CADENA y evaluacion anual; cumple False, no sin dato), que
    #   nombre el objetivo y esos guardarraíles y diga que no es un logro;
    # - FRASE_CAUSAS y FRASE_SUPUESTO, siempre, al final.
    # Siempre el mismo texto con los mismos datos, y ninguna expresión de VOCABULARIO_CAUSAL (ni
    # en tus frases ni en las de los datos). La redacción de tus frases es tuya.
    # Ejemplo de forma (Huerta Común): con H2 provisional, la merma sin dato y H3, que cumple el
    # ingreso del puesto pero no su guardarraíl de socios activos, un Parrafo titulado
    # «Lo que no se puede afirmar todavía» con una frase sobre H2, otra sobre la merma, otra que
    # diga que H3 no es un logro por los socios activos, y las dos frases fijas. Las pruebas
    # test_informe_* de pruebas_piezas.py dicen cada caso.
    raise HuecoSinCompletar("piezas.py, cautelas", "el párrafo con lo provisional, lo que no "
                                                   "tiene dato, los guardarraíles incumplidos y "
                                                   "las frases de causas y del supuesto (pieza "
                                                   "informe)")  # fmt: skip
