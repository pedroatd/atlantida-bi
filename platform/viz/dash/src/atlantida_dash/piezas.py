"""Carga perezosa de las piezas del laboratorio L10 (bala, sensibilidad y cautelas), cada una en su
módulo de atlantida_dash. La aplicación nunca importa una pieza al cargarse: la pide aquí, en el
sitio que la usa, y una pieza sin completar (NotImplementedError), rota (cualquier otra excepción)
o que no importa (SyntaxError, NameError al cargar el módulo) no tumba Dash. La pestaña muestra lo
de antes y una nota (role="note", nunca "alert") que nombra la pieza y la orden que la comprueba,
sin traza."""

from __future__ import annotations

import importlib
import traceback
from pathlib import Path
from types import ModuleType

from dash import html

PIEZAS = ("bala", "sensibilidad", "cautelas")  # los módulos
# Nombre público de cada pieza, el de make -C platform l10-comprobar PIEZA=…: la del informe vive
# en cautelas.py.
PIEZA_PUBLICA = {"bala": "bala", "sensibilidad": "sensibilidad", "cautelas": "informe"}


def _linea(e: BaseException, nombre: str) -> int | None:
    """Línea del fichero de la pieza donde falló su carga (la del error de sintaxis o la de la
    última llamada dentro del fichero)."""
    if isinstance(e, SyntaxError) and Path(e.filename or "").stem == nombre:
        return e.lineno
    marcos = [m for m in traceback.extract_tb(e.__traceback__) if Path(m.filename).stem == nombre]
    return marcos[-1].lineno if marcos else None


def cargar(nombre: str) -> tuple[ModuleType | None, str]:
    """(módulo, "") si la pieza se importa; (None, motivo) si no."""
    try:
        return importlib.import_module(f"{__package__}.{nombre}"), ""
    except (Exception, SystemExit) as e:  # noqa: BLE001 - SyntaxError, exit(): nunca tumba la app
        linea = _linea(e, nombre)
        donde = f" en la línea {linea}" if linea else ""
        return None, f"no se puede cargar ({type(e).__name__}{donde})"


def llamar(nombre: str, funcion: str, *args) -> tuple[object | None, str]:
    """(resultado, "") si la función de la pieza responde; (None, motivo) si la pieza no se carga,
    está sin completar o falla. El motivo nunca lleva la traza ni el mensaje de la excepción."""
    modulo, motivo = cargar(nombre)
    if modulo is None:
        return None, motivo
    try:
        return getattr(modulo, funcion)(*args), ""
    except NotImplementedError:
        return None, "está sin completar"
    except (Exception, SystemExit) as e:  # noqa: BLE001 - una pieza rota no tumba la aplicación
        return None, f"falló: {type(e).__name__}"


def nota(nombre: str, motivo: str) -> html.P:
    """La nota que ocupa el sitio de una pieza que no responde (``nombre``, el de su módulo; la
    nota da el nombre público de la pieza)."""
    pieza = PIEZA_PUBLICA.get(nombre, nombre)
    return html.P(
        f"La pieza {pieza} del laboratorio L10 {motivo}: "
        f"make -C platform l10-comprobar PIEZA={pieza}",
        className="pieza-pendiente",
        role="note",
    )
