"""Huecos del laboratorio L8: una pieza del esqueleto sin completar lanza
NotImplementedError("completa <función>: …"). Solo ese mensaje cuenta como «sin completar»; un
NotImplementedError de otro origen (una biblioteca, por ejemplo) sigue siendo un error."""

from __future__ import annotations

import os

PREFIJO_HUECO = "completa "
SIN_COMPLETAR = "sin completar: "


def hueco_sin_completar(exc: BaseException) -> str | None:
    """Primera línea (enmascarada) del mensaje si `exc` es el hueco de una pieza; si no, None."""
    texto = str(exc) if isinstance(exc, NotImplementedError) else ""
    if not texto.startswith(PREFIJO_HUECO):
        return None
    from atlantida_el.secretos import enmascarar

    return enmascarar(texto.splitlines()[0], os.environ)
