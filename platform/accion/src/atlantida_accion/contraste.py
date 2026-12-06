"""Pieza «impacto» del laboratorio L11 (capítulo 20, «Diferencias en diferencias», «Placebos» y
«Contaminación»): el estimador de antes y después y de diferencias en diferencias, la limpieza de
las celdas placebo y la lista de acciones que pueden contaminar una comparación. Lo demás de la
medida (grupos, ventanas, placebos, tendencias previas y la regla de «concluyente») sigue en
impacto.py, que llama a estas funciones."""

from __future__ import annotations

from collections.abc import Iterable

from .impacto import DID, Tratamiento, Ventana, _extension, desplazar


def estimar(metodo: str, tipo: str, ap, dp, ac=None, dc=None) -> float | None:
    if tipo == "umbral":
        return dp
    if ap is None or dp is None:
        return None
    if metodo == DID:
        if ac is None or dc is None:
            return None
        if tipo == "variacion_absoluta":
            return (dp - ap) - (dc - ac)
        if ap == 0 or ac == 0 or dc == 0:
            return None
        return (dp / ap) / (dc / ac) - 1
    if tipo == "variacion_absoluta":
        return dp - ap
    return None if ap == 0 else dp / ap - 1


def limpia(
    trat: list[Tratamiento], hoteles: Iterable[str], v: Ventana, kpi: str | None = None
) -> bool:
    """Ninguna acción de atlantida.yml trata a esos hoteles en esa ventana (con «kpi», ninguna
    que pueda mover ese KPI)."""
    hs = list(hoteles)
    return not any(t.toca(hs, *_extension(v), kpi) for t in trat)


def solapes(
    d, a, kpi: str, hoteles: Iterable[str], trat: list[Tratamiento]
) -> tuple[list[str], list[str]]:
    """Otras acciones activas en algún día de la ventana evaluada de «a» o de su ventana de
    comparación un año antes (según atlantida.yml), separadas en (1) las que además tratan a
    alguno de los hoteles comparados y pueden mover el KPI evaluado (con la misma regla que
    excluye las celdas placebo): su efecto puede mezclarse con el de «a»; y (2) las que solo
    coinciden en el tiempo (otro ámbito u otros KPI)."""
    ev = a.evaluacion
    v = Ventana(ev.desde, ev.hasta, ev.corte, ev.reservas_desde)
    tramos = [_extension(v), _extension(desplazar(v, 1))]
    hs = list(hoteles)
    mezclan, tiempo = [], []
    for t in trat:
        if t.accion_id == a.id or not any(t.en_el_tiempo(de, h) for de, h in tramos):
            continue
        if any(t.toca(hs, de, h, kpi) for de, h in tramos):
            mezclan.append(t.accion_id)
        else:
            tiempo.append(t.accion_id)
    return sorted(mezclan), sorted(tiempo)
