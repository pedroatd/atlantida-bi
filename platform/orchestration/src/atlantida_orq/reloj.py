"""El reloj simulado y qué lanzar cuando avanza. Con el simulador acelerado (un día simulado
dura segundos), el sensor no puede guiarse por la hora real: mira el reloj del PMS y, cuando
cruza la hora de disponibilidad de una cadencia, pide su job. Con una corrida en marcha no lanza
nada y acumula los cruces sin repetirlos (diez días simulados dan una sola diaria después). La hora
de cada cadencia es la de su planificación (Cadencia.lanzamiento, la de su cron). Una
época nueva empieza de cero; un reloj parado o que retrocede no lanza nada.

Los instantes se comparan en UTC y los vencimientos se calculan en la hora local de Canarias:
el día de 25 horas (octubre) y el de 23 (marzo) dan una sola diaria, ni dos ni ninguna."""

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
    """Qué cadencias lanzar al ver el reloj en «corte», y el estado siguiente."""
    corte = _local(corte)
    if estado is None or estado.epoca != epoca:
        return [], EstadoReloj(epoca, corte)
    if _utc(corte) < _utc(estado.corte):
        return [], estado
    por_nombre = {c.nombre: c for c in cadencias}
    vencidas = (
        {c.nombre for c in cadencias if _utc(c.lanzamiento(_local(estado.corte))) <= _utc(corte)}
        if _utc(corte) > _utc(estado.corte)
        else set()
    )
    pendientes = {n for n in estado.pendientes if n in por_nombre} | vencidas
    if ocupado or not pendientes:
        return [], EstadoReloj(epoca, corte, tuple(sorted(pendientes)))
    orden = sorted(pendientes, key=lambda n: (por_nombre[n].periodo, n))
    marca = corte.isoformat(timespec="minutes")
    return [Peticion(por_nombre[n], f"{epoca}:{n}:{marca}") for n in orden], EstadoReloj(
        epoca, corte
    )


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
