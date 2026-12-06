"""Pieza «informe» del laboratorio L10 (capítulo 19): el párrafo «Lo que no se puede afirmar
todavía», que cierra el informe para la dirección. Nombra lo provisional, lo que no tiene dato y
los objetivos cuyos criterios principales se cumplen con algún guardarraíl incumplido (eso no es un
logro), y recuerda que el informe no atribuye causas y que el what-if parte de un supuesto. Es
determinista y no usa vocabulario causal. informe.redactar la carga con
piezas.cargar("cautelas"): sin la pieza, el informe sigue como estaba, con una nota.

La pieza se llama informe y vive en este módulo, cautelas.py. Ya están hechos el título, las dos
frases fijas y el vocabulario causal. En la parte guiada completas una función, marcada con
«COMPLETA»: cautelas, el párrafo que cierra el informe (capítulo 19). Mientras tenga su marca,
lanza NotImplementedError: el informe sigue sin el párrafo y lo dice en una nota. Las pruebas de
esta pieza (test_informe_* de test_piezas_l10.py) dicen lo que se espera; compruébalas con
make -C platform l10-comprobar PIEZA=informe (para comprobar no hace falta make dash: el
comprobador monta tu código); para verla en la aplicación, sí: make -C platform dash."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import pandas as pd

from .informe import Parrafo
from .scorecard import Tarjeta, _bool  # noqa: F401 (_bool, para cautelas)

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
    # test_informe_* dicen cada caso.
    raise NotImplementedError(
        "completa cautelas: el párrafo con lo provisional, lo que no tiene dato, los guardarraíles "
        "incumplidos y las frases de causas y del supuesto (laboratorio L10, pieza informe)"
    )
