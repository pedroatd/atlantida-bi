"""Pieza «accion» del laboratorio L11 (capítulos 13 y 20): el plan de un lote del reverse ETL, las
filas que la acción de una alerta escribiría en el PMS, sin las que ya están y sin tocar los
hoteles de control con su evaluación abierta. Escribir, auditar y revertir siguen en
reverse_etl.py; antes de escribir, la guarda de la referencia (reverse_etl.validar_plan) juzga el
plan con sus propias reglas.

En la parte guiada completas una función, marcada con «COMPLETA»: planificar (las filas del lote;
capítulo 13, «Reverse ETL», y el apartado 3 de platform/accion/README.md). Mientras tenga su
marca, lanza NotImplementedError: make accion y make accion-ejercicio saltan cada lote con una
nota, sin escribir nada. Las pruebas de esta pieza (test_accion_* de test_piezas_l11.py) dicen lo
que se espera; compruébalas con make -C platform l11-comprobar PIEZA=accion."""

from __future__ import annotations

import pandas as pd

from .alertas import Disparo
from .reverse_etl import (  # noqa: F401 (para planificar)
    ContextoPms,
    FilaPms,
    Plan,
    controles_protegidos,
    extensiones,
    nombre_lote,
    set_by,
)


def planificar(d, x: Disparo, alerta_ref: int | None, ctx: ContextoPms, cand: pd.DataFrame) -> Plan:
    """Filas que la acción de la alerta escribiría en el PMS, sin las que ya están."""
    # COMPLETA: devuelve el Plan del lote del disparo «x» (cap. 13, «Reverse ETL»): su lote
    # (nombre_lote), la acción de x.accion_id, alerta_ref, las filas, cuántas omites, la tabla de
    # su regla_pms (tabla, valor y parametro; la acción está en d.acciones) y los hoteles excluidos
    # y extendidos. Qué filas lleva cada tabla (rate_restriction y guest_flag), qué se omite por
    # estar ya en el PMS y qué hoteles no se tocan lo dice el README de platform/accion (apartado
    # 3, también «La guarda del plan»); las columnas y claves exactas,
    # reverse_etl.COLUMNAS_PLAN y CLAVES_PLAN. Usa lo que ya importa
    # este módulo y el reloj del PMS (ctx.hoy, ctx.instante), nunca el del sistema. El plan es
    # determinista: las filas de rate_restriction, ordenadas por (hotel_id, channel_id) aunque
    # ctx.hoteles venga en otro orden; las de guest_flag, por guest_id aunque cand venga barajado.
    # Ejemplo de forma (Huerta Común: un turno mínimo de riego por parcela y canal de reparto):
    # para la parcela P2 con los canales 7 y 9 y el turno ya vigente en el 9, el plan lleva una
    # fila (P2, canal 7) y omitidas 1; si P3 es de control con su evaluación abierta, un disparo
    # de toda la huerta la deja en excluidos y no escribe en ella. Las pruebas test_accion_* dicen
    # cada caso, y la guarda (validar_plan) rechaza un plan que no siga las reglas.
    raise NotImplementedError(
        "completa planificar: las filas del lote que la acción escribiría en el PMS, sin las que "
        "ya están ni los hoteles de control (laboratorio L11, pieza accion)"
    )
