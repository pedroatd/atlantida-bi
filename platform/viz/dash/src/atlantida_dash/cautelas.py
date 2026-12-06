"""Pieza «informe» del laboratorio L10 (capítulo 19): el párrafo «Lo que no se puede afirmar
todavía», que cierra el informe para la dirección. Nombra lo provisional, lo que no tiene dato y
los objetivos cuyos criterios principales se cumplen con algún guardarraíl incumplido (eso no es un
logro), y recuerda que el informe no atribuye causas y que el what-if parte de un supuesto. Es
determinista y no usa vocabulario causal. informe.redactar la carga con
piezas.cargar("cautelas"): sin la pieza, el informe sigue como estaba, con una nota."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import pandas as pd

from .informe import Parrafo
from .scorecard import Tarjeta, _bool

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
    frases = [
        f"Los datos de {t.objetivo_id} son provisionales: el periodo aún no ha madurado o faltan "
        "datos, y su estado puede cambiar."
        for t in ts
        if not t.datos_completos
    ]
    sin_dato: list[str] = []
    for t in ts:
        for k in (k.strip() for k in (t.pendiente or "").split(",")):
            if k and nombres.get(k, k) not in sin_dato:
                sin_dato.append(nombres.get(k, k))
    if sin_dato:
        frases.append(
            f"Sin dato de {', '.join(sin_dato)}: lo que depende de ellos no tiene un estado "
            "definitivo."
        )
    c = criterios[(criterios.ambito == "CADENA") & (criterios.evaluacion == "anual")]
    for t in ts:
        propios = c[c.objetivo_id == t.objetivo_id].sort_values("orden")
        principales = [_bool(x) for x in propios[propios.papel == "principal"].cumple]
        incumplidos = [
            nombres.get(r.kpi, r.kpi)
            for r in propios[propios.papel == "guardarrail"].itertuples()
            if _bool(r.cumple) is False
        ]
        if principales and all(x is True for x in principales) and incumplidos:
            frases.append(
                f"{t.objetivo_id} cumple sus criterios principales, pero no el guardarraíl de "
                f"{', '.join(incumplidos)}: no es un logro."
            )
    frases += [FRASE_CAUSAS, FRASE_SUPUESTO]
    return Parrafo(TITULO, " ".join(frases))
