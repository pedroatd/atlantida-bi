"""Cadencias de disponibilidad de los datos, leídas de la latencia de cada KPI en atlantida.yml
(«D-1, a las 07:00», «Semanal, con el informe del compset de cada lunes»…). Con ellas se
planifican los jobs, se sigue el reloj simulado y se fija la ventana de frescura de cada tabla.
Es el único módulo que interpreta esos textos: uno nuevo que no encaje falla aquí."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from atlantida_def import cargar_definicion
from atlantida_def.modelos import Definicion

ZONA = "Atlantic/Canary"
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_DIAS_ASCII = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_PERIODO = {
    "diaria": timedelta(days=1),
    "semanal": timedelta(days=7),
    "mensual": timedelta(days=31),
}
_DIARIA = re.compile(r"^D-1, a las (\d{2}):(\d{2})\b")
_SEMANAL = re.compile(r"^Semanal\b.*\bcada (" + "|".join(DIAS) + r")\b")
_MENSUAL_DIA = re.compile(r"^Mensual\b.*\(día (\d{1,2}) del mes siguiente\)")
_MENSUAL = re.compile(r"^Mensual\b")


class LatenciaNoReconocida(ValueError): ...


# Antelación del lanzamiento respecto a la hora de disponibilidad. Las semanales y mensuales salen
# diez minutos después de la diaria: así ven su corrida (que ya las contiene) y no la repiten.
ANTELACION = {
    "diaria": timedelta(hours=1),
    "semanal": timedelta(minutes=50),
    "mensual": timedelta(minutes=50),
}


@dataclass(frozen=True)
class Cadencia:
    tipo: Literal["diaria", "semanal", "mensual"]
    dia: int = 0  # semanal: 0 = lunes; mensual: día del mes (1-28); diaria: 0
    hora: time = time(7, 0)

    @property
    def periodo(self) -> timedelta:
        return _PERIODO[self.tipo]

    @property
    def nombre(self) -> str:
        h = f"{self.hora:%H%M}"
        if self.tipo == "diaria":
            return f"diaria_{h}"
        if self.tipo == "semanal":
            return f"semanal_{_DIAS_ASCII[self.dia]}_{h}"
        return f"mensual_dia{self.dia}_{h}"

    def toca(self, d: date) -> bool:
        return (
            self.tipo == "diaria"
            or (self.tipo == "semanal" and d.weekday() == self.dia)
            or (self.tipo == "mensual" and d.day == self.dia)
        )

    def siguiente(self, despues_de: datetime) -> datetime:
        """Primer instante estrictamente posterior en que el dato está disponible (misma zona)."""
        d = despues_de.date()
        for _ in range(63):
            instante = datetime.combine(d, self.hora, tzinfo=despues_de.tzinfo)
            if instante > despues_de and self.toca(d):
                return instante
            d += timedelta(days=1)
        raise AssertionError(f"{self.nombre}: sin vencimiento en 63 días")

    @property
    def antelacion(self) -> timedelta:
        return ANTELACION[self.tipo]

    def lanzamiento(self, despues_de: datetime) -> datetime:
        """Primer lanzamiento estrictamente posterior (la misma hora de reloj que su cron): lo
        usa el sensor, para lanzar a la misma hora que las planificaciones."""
        return self.siguiente(despues_de + self.antelacion) - self.antelacion

    def cron(self, antelacion: timedelta | None = None) -> str:
        """Expresión cron del lanzamiento: la hora de disponibilidad menos la antelación."""
        antelacion = self.antelacion if antelacion is None else antelacion
        lunes = date(2030, 1, 7)
        lanzar = datetime.combine(lunes, self.hora) - antelacion
        if lanzar.date() != lunes:
            raise ValueError(f"{self.nombre}: la antelación no puede cambiar de día")
        m, h = lanzar.minute, lanzar.hour
        if self.tipo == "diaria":
            return f"{m} {h} * * *"
        if self.tipo == "semanal":
            return f"{m} {h} * * {(self.dia + 1) % 7}"  # en cron, 0 = domingo
        return f"{m} {h} {self.dia} * *"


DIARIA = Cadencia("diaria")


def cadencia_de(latencia: str) -> Cadencia:
    texto = latencia.strip()
    if m := _DIARIA.match(texto):
        return Cadencia("diaria", 0, time(int(m[1]), int(m[2])))
    if m := _SEMANAL.match(texto):
        return Cadencia("semanal", DIAS.index(m[1]))
    if m := _MENSUAL_DIA.match(texto):
        if not 1 <= int(m[1]) <= 28:
            raise LatenciaNoReconocida(f"«{latencia}»: el día del mes debe estar entre 1 y 28")
        return Cadencia("mensual", int(m[1]))
    if _MENSUAL.match(texto):
        return Cadencia("mensual", 1)
    raise LatenciaNoReconocida(
        f"Latencia no reconocida en atlantida.yml: «{latencia}». Formatos: «D-1, a las HH:MM…», "
        "«Semanal, … cada <día>…», «Mensual, … (día N del mes siguiente)» o «Mensual, …»."
    )


def _cadencia_kpi(k) -> Cadencia:
    try:
        return cadencia_de(k.latencia)
    except LatenciaNoReconocida as e:
        raise LatenciaNoReconocida(f"KPI {k.id}: {e}") from e


def cadencias_por_kpi(d: Definicion | None = None) -> dict[str, Cadencia]:
    d = d or cargar_definicion()
    return {k.id: _cadencia_kpi(k) for k in d.kpis}


def cadencias_definicion(d: Definicion | None = None) -> list[Cadencia]:
    return sorted(set(cadencias_por_kpi(d).values()), key=lambda c: (c.periodo, c.dia, c.hora))


def cadencia_por_tabla(d: Definicion | None = None) -> dict[str, Cadencia]:
    """Tabla raw → la cadencia más exigente de los KPI que la usan (KPI → métricas base →
    medidas raw). Las tablas que no alimentan ningún KPI no aparecen (se usa DIARIA)."""
    d = d or cargar_definicion()
    tabla_de = {m.id: m.tabla for m in d.medidas_raw}
    medidas_de = {m.id: m.medidas for m in d.metricas_base}
    resultado: dict[str, Cadencia] = {}
    for k in d.kpis:
        c = _cadencia_kpi(k)
        for metrica in k.metricas:
            if metrica not in medidas_de:
                raise ValueError(
                    f"El KPI «{k.id}» usa la métrica «{metrica}», que no existe en atlantida.yml"
                )
            for medida in medidas_de[metrica]:
                if medida not in tabla_de:
                    raise ValueError(
                        f"La métrica «{metrica}» usa la medida «{medida}», "
                        "que no existe en atlantida.yml"
                    )
                t = tabla_de[medida]
                if t not in resultado or c.periodo < resultado[t].periodo:
                    resultado[t] = c
    return resultado
