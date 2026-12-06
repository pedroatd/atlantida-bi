"""Pieza «alerta» del laboratorio L11 (capítulo 18, «Alertas y umbrales»): el historial de una
regla en cada mes cerrado y su fatiga. Una regla de alertas_propias.yml se evalúa como las de
atlantida.yml (atlantida_def.dispara decide si salta; aquí no se reimplementa) en todos los meses
cerrados, y la fatiga resume cuántas veces saltaría. make alertas-historial REGLA=<id> solo dice
«salta en k de n», nunca en qué mes ni en qué ámbito.

Ya están hechas MAX_PROPORCION, COLUMNAS y Fatiga. En la parte guiada completas dos funciones,
marcadas con «COMPLETA»: historial (la regla en cada ámbito y mes cerrado) y fatiga (cuántas
veces salta y su aviso). Mientras tengan su marca, lanzan NotImplementedError: make alertas
evalúa las reglas oficiales como siempre y make alertas-historial lo dice en una nota. Las pruebas
de esta pieza (test_alerta_* de test_piezas_l11.py) dicen lo que se espera; compruébalas con
make -C platform l11-comprobar PIEZA=alerta, que también revisa tu alertas_propias.yml (copia la
plantilla laboratorio/l11/plantillas/alertas_propias.yml en platform/accion/)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from atlantida_def import dispara  # noqa: F401 (para historial)
from atlantida_def.alertas import muestra_suficiente, umbral_efectivo  # noqa: F401
from atlantida_def.modelos import Alerta

from .alertas import _de_ambito, _valor, anio_anterior  # noqa: F401 (para historial)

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
    # COMPLETA: devuelve un DataFrame con las columnas de COLUMNAS y una fila por ámbito y mes
    # cerrado del KPI de la regla (cap. 18, «Alertas y umbrales»):
    # - solo las filas de kpis de regla.kpi y regla.periodo con completo verdadero, y solo los
    #   ámbitos de la regla (_de_ambito: la fila CADENA o la de cada hotel);
    # - referencia: en deterioro, el valor del mismo ámbito en anio_anterior(mes); si no hay,
    #   None (y el umbral también); en umbral, None;
    # - umbral: umbral_efectivo(regla, referencia); muestra_ok: muestra_suficiente con los
    #   valores de regla.muestra_minima.metrica en «muestras» para el mes y su referencia (o True
    #   con ignorar_muestra);
    # - salta: lo que diga dispara(regla, valor, referencia, muestras, ignorar_muestra). No
    #   reimplementes la regla: una fila que salta aquí es un disparo de make alertas MES=<mes>.
    # Ejemplo de forma (Huerta Común: la merma de la cosecha de las parcelas P1 y P2, con margen
    # 0,03 por encima): con la merma de P1 en 2031-01 a 0,15 y en 2030-01 a 0,10, su fila es
    # («P1», «2031-01», 0,15, 0,10, 0,13, True, True); la de 2030-01, sin año anterior, lleva
    # referencia y umbral None y salta False. Las pruebas test_alerta_* dicen cada caso.
    raise NotImplementedError(
        "completa historial: la regla en cada ámbito y mes cerrado, con su referencia, su umbral "
        "y si salta (laboratorio L11, pieza alerta)"
    )


def fatiga(h: pd.DataFrame) -> Fatiga:
    """Cuántas evaluaciones hay (las filas con valor del KPI; las que no lo tienen se cuentan
    aparte, sin dato), cuántas saltan, cuántas no tienen con qué compararse (sin umbral) y cuántas
    no llegan a la muestra mínima. El aviso se decide sobre las evaluaciones con umbral y muestra
    suficiente: ninguna o ningún salto, «nunca salta»; más de MAX_PROPORCION, «salta
    demasiado»."""
    # COMPLETA: devuelve una Fatiga con los recuentos del historial «h» (cap. 18, «Alertas y
    # umbrales»):
    # - sin_dato: las filas sin valor del KPI; las demás son las evaluaciones;
    # - de las evaluaciones: saltos (salta), sin_referencia (sin umbral) y muestra_insuficiente
    #   (con umbral pero sin muestra_ok);
    # - aviso: sobre las evaluaciones con umbral y muestra suficiente, «nunca salta» si no hay
    #   ninguna o ninguna salta, «salta demasiado» si la proporción de saltos pasa de
    #   MAX_PROPORCION y None si no.
    # Ejemplo de forma (Huerta Común): un historial de 12 meses de la parcela P1, uno sin dato,
    # dos sin el año anterior, ninguno con poca muestra y tres saltos da Fatiga(11, 3, 2, 0, 1,
    # «salta demasiado»). Las pruebas test_alerta_fatiga_* dicen cada caso.
    raise NotImplementedError(
        "completa fatiga: cuántas veces salta la regla en su historial y su aviso (laboratorio "
        "L11, pieza alerta)"
    )
