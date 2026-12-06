"""Las piezas del laboratorio L11, cargadas solo cuando se usan. Cada pieza vive en su módulo
(alerta → fatiga.py, accion → plan.py, impacto → contraste.py) y ningún módulo de la referencia la
importa al cargarse: una pieza sin completar, rota o que no importa nunca tumba make up, make
pipeline, make alertas, make accion-estado, make revertir ni Dagster. Lo que la usa lo dice en una
línea (nota) y se salta: el lote queda «saltada» y la fila de impacto, «no_evaluable».

El fallo al cargar se guarda por proceso: no se reintenta el import en cada llamada."""

from __future__ import annotations

import importlib
import sys
import traceback
from types import ModuleType

from .errores import PiezaNoDisponible

MODULOS = {"alerta": "fatiga", "accion": "plan", "impacto": "contraste"}
PREFIJO_NOTA = "La pieza "
SIN_COMPLETAR = "está sin completar"

_CARGADAS: dict[str, tuple[ModuleType | None, str]] = {}


def _linea(e: BaseException, fichero: str) -> int | None:
    """La línea del fallo dentro del fichero de la pieza (la del error de sintaxis o la del último
    marco de la traza que es de la pieza)."""
    if isinstance(e, SyntaxError) and e.lineno and (e.filename or "").endswith(fichero):
        return e.lineno
    lineas = [
        m.lineno for m in traceback.extract_tb(e.__traceback__) if m.filename.endswith(fichero)
    ]
    return lineas[-1] if lineas else None


def cargar(nombre: str) -> tuple[ModuleType | None, str]:
    """El módulo de la pieza y "" o, si no se puede importar (también un SyntaxError), None y el
    motivo («no se puede cargar (SyntaxError en plan.py, línea N)»). El resultado se guarda."""
    if nombre in _CARGADAS:
        return _CARGADAS[nombre]
    modulo = f"atlantida_accion.{MODULOS[nombre]}"
    try:
        resultado: tuple[ModuleType | None, str] = (importlib.import_module(modulo), "")
    except Exception as e:  # SyntaxError, NameError, ImportError…: nunca una traza
        sys.modules.pop(modulo, None)
        fichero = f"{MODULOS[nombre]}.py"
        n = _linea(e, fichero)
        donde = f" en {fichero}, línea {n}" if n else f" en {fichero}"
        resultado = (None, f"no se puede cargar ({type(e).__name__}{donde})")
    _CARGADAS[nombre] = resultado
    return resultado


def olvidar() -> None:
    """Vuelve a cargar las piezas la próxima vez (las pruebas cambian una pieza en el proceso)."""
    _CARGADAS.clear()


def disponible(nombre: str) -> str | None:
    """None si la pieza se carga; si no, el motivo. Se consulta una vez al empezar."""
    return cargar(nombre)[1] or None


def nota(nombre: str, motivo: str) -> str:
    return (
        f"{PREFIJO_NOTA}{nombre} del laboratorio L11 {motivo}: "
        f"make -C platform l11-comprobar PIEZA={nombre}"
    )


def es_nota(texto: str | None) -> bool:
    return bool(texto) and texto.startswith(PREFIJO_NOTA) and "del laboratorio L11" in texto


def llamar(nombre: str, funcion: str, *args) -> object:
    """Llama a una función de la pieza. Sin completar (NotImplementedError), con cualquier otro
    fallo o sin cargar, PiezaNoDisponible con el motivo (sin traza ni el texto del error)."""
    m, motivo = cargar(nombre)
    if m is None:
        raise PiezaNoDisponible(nombre, motivo)
    f = getattr(m, funcion, None)
    if not callable(f):
        raise PiezaNoDisponible(nombre, f"no define la función {funcion}")
    try:
        return f(*args)
    except NotImplementedError:
        raise PiezaNoDisponible(nombre, f"{SIN_COMPLETAR} ({funcion})") from None
    except Exception as e:
        raise PiezaNoDisponible(nombre, f"falló en {funcion}: {type(e).__name__}") from None
