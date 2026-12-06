"""Pieza 3 del laboratorio L5: el sensor sobre el reloj simulado.

Con el simulador acelerado (un día simulado dura segundos), el sensor no puede guiarse por la hora
real: mira el reloj del PMS (en la edición del alumnado, el de la API del profesor) y, cuando ese
reloj cruza la hora de lanzamiento de una cadencia, pide su job (cap. 13, el reloj simulado y la
hora de disponibilidad de los datos; L5, paso 5, el sensor y su cursor). El sensor
reloj_simulado (planificacion.py) lee el reloj, llama a evaluar con el estado guardado en su
cursor (EstadoReloj) y guarda el estado que evaluar devuelve. Lo que falta es evaluar, que decide
qué lanzar. Sus reglas:

- primera lectura (sin estado) o época nueva (el PMS se ha vuelto a generar): se fija la
  referencia y no se lanza nada;
- reloj que retrocede: no se lanza nada y el estado no cambia;
- reloj parado (el mismo corte): no vence ninguna cadencia nueva;
- reloj que avanza: vence cada cadencia cuyo próximo lanzamiento después del corte anterior
  (Cadencia.lanzamiento, la misma hora de reloj que su planificación) ya ha llegado. Diez días
  simulados de golpe dan una sola petición por cadencia, no diez;
- con una corrida en marcha (ocupado) no se lanza nada: las vencidas se acumulan en «pendientes»,
  sin repetirse, y salen en cuanto deja de estar ocupado. Un pendiente de una cadencia que ya no
  existe se descarta;
- cada petición lleva una run_key única, «<época>:<cadencia>:<corte en minutos>»: el mismo
  sensor no lanza dos veces la misma clave. Van ordenadas por periodo (la diaria antes que la
  semanal).

Los instantes se comparan en UTC y los vencimientos se calculan en la hora local de Canarias: el
día de 25 horas (octubre) y el de 23 (marzo) dan una sola diaria, ni dos ni ninguna.

Mientras evaluar tenga su marca «COMPLETA», lanza NotImplementedError: las definiciones cargan,
pero el tic del sensor falla con «completa …» y fallan las pruebas de la pieza
(make -C platform l5-comprobar PIEZA=reloj). Al completarla, borra su marca."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
from atlantida_el.config import ConfigEL
from atlantida_el.reloj_origen import leer_reloj_origen

from .cadencias import ZONA, Cadencia

_ZONA = ZoneInfo(ZONA)


def _local(instante: datetime) -> datetime:
    """El instante en la zona de Canarias (una hora sin zona se toma como hora local)."""
    if instante.tzinfo is None:
        return instante.replace(tzinfo=_ZONA)
    return instante.astimezone(_ZONA)


def _utc(instante: datetime) -> datetime:
    # entre fechas con la misma zona, Python compara la hora de reloj; en UTC no hay ambigüedad
    return instante.astimezone(UTC)


@dataclass(frozen=True)
class EstadoReloj:
    epoca: str
    corte: datetime
    pendientes: tuple[str, ...] = ()

    def a_cursor(self) -> str:
        return json.dumps(
            {
                "epoca": self.epoca,
                "corte": self.corte.isoformat(),
                "pendientes": list(self.pendientes),
            }
        )

    @classmethod
    def de_cursor(cls, texto: str | None) -> EstadoReloj | None:
        """El estado guardado, o None si no hay cursor o no se entiende (se empieza de cero sin
        lanzar nada, como en la primera lectura)."""
        if not texto:
            return None
        try:
            d = json.loads(texto)
            corte = datetime.fromisoformat(d["corte"])
            if corte.tzinfo is None:
                return None
            return cls(str(d["epoca"]), _local(corte), tuple(str(n) for n in d["pendientes"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            return None


@dataclass(frozen=True)
class Peticion:
    cadencia: Cadencia
    run_key: str


def evaluar(
    estado: EstadoReloj | None,
    epoca: str,
    corte: datetime,
    cadencias: Sequence[Cadencia],
    ocupado: bool,
) -> tuple[list[Peticion], EstadoReloj]:
    """Qué cadencias lanzar al ver el reloj en «corte», y el estado siguiente (con «corte» en la
    hora de Canarias y, si se lanza, sin pendientes)."""
    # COMPLETA: aplica las reglas del docstring del módulo, en ese orden. Pasa «corte» a la hora
    # de Canarias con _local y compara instantes con _utc; Cadencia.lanzamiento(después_de) da el
    # próximo lanzamiento de una cadencia y Cadencia.periodo, su orden.
    raise NotImplementedError("completa reloj.evaluar (laboratorio L5, pieza reloj)")


def leer_reloj(
    config: ConfigEL, cliente_api: httpx.Client | None = None
) -> tuple[str, datetime] | None:
    """(época, instante) del reloj del PMS, o None si el PMS aún no tiene reloj. Origen pms:
    sim.reloj (rol pms_el); origen api: GET /v1/salud del servicio del profesor (una sola
    petición: con la API caída, el tick del sensor no se queda esperando reintentos). No necesita
    el simulador."""
    r = leer_reloj_origen(config, cliente_api)
    if r is None:
        return None
    return r.epoca or r.huella, _local(r.corte)
