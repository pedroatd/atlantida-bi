"""Pieza 1 del laboratorio L6: el esquema de cada tabla cargada frente al contrato de la fuente.

Es la señal «esquema» de la observabilidad de los datos y el contrato de datos de la fuente
(cap. 15): antes de mirar los valores, se comprueba que llegan las columnas acordadas. El check
esquema_cargas_pms (checks_gobierno.py) lee, para cada tabla de raw_pms, sus columnas en
information_schema y las del contrato (platform/definicion/contrato_pms.yml), llama a
comparar_esquema y publica el resultado en Dagster, un check «esquema» por tabla. Lo que falta es
comparar_esquema. Sus reglas, solo con nombres de columnas (nunca valores):

- una tabla sin cargar todavía (observadas es None) no incumple el contrato: se comprobará tras
  la primera carga, y la descripción lo dice («sin cargar»);
- las columnas técnicas que añade la carga (TECNICAS: todo nombre que empiece por «_») no
  cuentan, ni en la tabla ni en el contrato;
- si falta una columna del contrato, ERROR: lo que la usa después se quedará sin ella;
- si solo sobra una columna, WARN: la fuente ha cambiado y el contrato aún no lo recoge;
- con faltas y sobras a la vez, ERROR;
- si coinciden (en cualquier orden), correcto y sin severidad.

La descripción nombra la tabla y las columnas que faltan o sobran. Ningún resultado es
bloqueante: el check avisa y la corrida sigue.

Mientras comparar_esquema tenga su marca «COMPLETA», lanza NotImplementedError: las definiciones
cargan y el check aparece en aviso «sin completar: completa …», y fallan las pruebas de la pieza
(make -C platform l6-comprobar PIEZA=esquema). Al completarla, borra su marca."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

TECNICAS = "_"  # prefijo de las columnas técnicas de la carga: _dlt_*, _loaded_at, _origen


@dataclass(frozen=True)
class ResultadoEsquema:
    tabla: str
    correcto: bool
    severidad: Literal["ERROR", "WARN"] | None
    descripcion: str
    faltan: tuple[str, ...]
    sobran: tuple[str, ...]


def _lista(columnas: Sequence[str]) -> str:
    return ", ".join(columnas)


def comparar_esquema(
    tabla: str, esperadas: Sequence[str], observadas: Sequence[str] | None
) -> ResultadoEsquema:
    """esperadas: las columnas del contrato; observadas: las de la tabla cargada, o None si la
    tabla aún no existe («sin cargar»)."""
    # COMPLETA: ¿qué columnas no cuentan para la comparación, y qué dice el docstring del módulo
    # de una tabla que aún no existe? ¿Qué diferencia hay entre lo que falta y lo que sobra? ¿Qué
    # ayuda ya hecha sirve para escribir la descripción?
    raise NotImplementedError("completa esquema.comparar_esquema (laboratorio L6, pieza esquema)")
