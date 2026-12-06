"""Pieza «impacto» del laboratorio L11 (capítulo 20, «Diferencias en diferencias», «Placebos» y
«Contaminación»): el estimador de antes y después y de diferencias en diferencias, la limpieza de
las celdas placebo y la lista de acciones que pueden contaminar una comparación. Lo demás de la
medida (grupos, ventanas, placebos, tendencias previas y la regla de «concluyente») sigue en
impacto.py, que llama a estas funciones.

Ya está hecha limpia. En la parte guiada completas dos funciones, marcadas con «COMPLETA»:
estimar (antes y después y diferencias en diferencias; capítulo 20, «Diferencias en
diferencias») y solapes (las otras acciones que coinciden con una comparación; capítulo 20,
«Contaminación entre acciones y solapes»). Mientras tengan su marca, lanzan NotImplementedError:
make impacto publica cada fila como no_evaluable con una nota. Las pruebas de esta pieza
(test_impacto_* de test_piezas_l11.py) dicen lo que se espera; compruébalas con
make -C platform l11-comprobar PIEZA=impacto."""

from __future__ import annotations

from collections.abc import Iterable

from .impacto import DID, Tratamiento, Ventana, _extension, desplazar  # noqa: F401


def estimar(metodo: str, tipo: str, ap, dp, ac=None, dc=None) -> float | None:
    # COMPLETA: devuelve la estimación del efecto con los valores del KPI antes y después en el
    # piloto (ap, dp) y en el control (ac, dc) (cap. 20, «Diferencias en diferencias»):
    # - tipo «umbral»: el nivel después, sin comparación;
    # - metodo antes_despues: la variación del piloto, una diferencia (variacion_absoluta) o un
    #   cociente menos uno (variacion_relativa);
    # - metodo DID (diferencias en diferencias): la variación del piloto descontada la del
    #   control: en variacion_absoluta, la resta de las dos diferencias, (dp − ap) − (dc − ac);
    #   en variacion_relativa, el cociente de los dos cocientes menos uno, (dp/ap)/(dc/ac) − 1;
    # - None si falta un valor que hace falta (también el control en DID) o si un denominador
    #   es 0.
    # Ejemplo de forma (Huerta Común: los kilos por parcela del piloto con el riego nuevo y del
    # control sin él): con ap = 100, dp = 120, ac = 100 y dc = 110, antes y después absoluto da
    # 20 y diferencias en diferencias absoluto, 10; con ac = 50 y dc = 55, diferencias en
    # diferencias absoluto da 15 y relativo, 1,2 / 1,1 − 1 (un 9 % más que el control). Las
    # pruebas test_impacto_* dicen cada caso.
    raise NotImplementedError(
        "completa estimar: el efecto por antes y después o por diferencias en diferencias "
        "(laboratorio L11, pieza impacto)"
    )


def limpia(
    trat: list[Tratamiento], hoteles: Iterable[str], v: Ventana, kpi: str | None = None
) -> bool:
    """Ninguna acción de atlantida.yml trata a esos hoteles en esa ventana (con «kpi», ninguna
    que pueda mover ese KPI)."""
    hs = list(hoteles)
    return not any(t.toca(hs, *_extension(v), kpi) for t in trat)


def solapes(
    d, a, kpi: str, hoteles: Iterable[str], trat: list[Tratamiento]
) -> tuple[list[str], list[str]]:
    """Otras acciones activas en algún día de la ventana evaluada de «a» o de su ventana de
    comparación un año antes (según atlantida.yml), separadas en (1) las que además tratan a
    alguno de los hoteles comparados y pueden mover el KPI evaluado (con la misma regla que
    excluye las celdas placebo): su efecto puede mezclarse con el de «a»; y (2) las que solo
    coinciden en el tiempo (otro ámbito u otros KPI)."""
    # COMPLETA: devuelve dos listas de ids de acción, ordenadas (cap. 20, «Contaminación entre
    # acciones y solapes»):
    # - los tramos: la ventana evaluada de a.evaluacion (una Ventana, con sus días según
    #   _extension) y la misma un año antes (desplazar);
    # - cada Tratamiento de «trat» que no sea el de «a» y esté en marcha en algún tramo
    #   (en_el_tiempo) va a la primera lista si además toca a alguno de «hoteles» con ese
    #   «kpi» en algún tramo (toca, la misma regla que limpia), y a la segunda si no;
    # - nunca «a» en ninguna de las dos.
    # Ejemplo de forma (Huerta Común: la evaluación del riego nuevo en las parcelas P1 y P2):
    # un taller de compostaje en P2 durante la ventana, que puede mover los kilos, va a la
    # primera lista; una feria en el mercadillo esos días, que no trata a ninguna parcela, a la
    # segunda: (["X2"], ["X5"]). Las pruebas test_impacto_solapes_* dicen cada caso.
    raise NotImplementedError(
        "completa solapes: las otras acciones que coinciden con la comparación, las que pueden "
        "mezclarse con su efecto y las que solo coinciden en el tiempo (laboratorio L11, pieza "
        "impacto)"
    )
