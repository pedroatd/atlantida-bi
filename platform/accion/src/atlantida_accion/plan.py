"""Pieza «accion» del laboratorio L11 (capítulos 13 y 20): el plan de un lote del reverse ETL, las
filas que la acción de una alerta escribiría en el PMS, sin las que ya están y sin tocar los
hoteles de control con su evaluación abierta. Escribir, auditar y revertir siguen en
reverse_etl.py; antes de escribir, la guarda de la referencia (reverse_etl.validar_plan) juzga el
plan con sus propias reglas."""

from __future__ import annotations

import pandas as pd

from .alertas import Disparo
from .reverse_etl import (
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
    accion = next(a for a in d.acciones if a.id == x.accion_id)
    regla, lote = accion.regla_pms, nombre_lote(x)
    marca_tiempo = ctx.instante.isoformat()
    comunes = {
        "set_at": marca_tiempo,
        "set_by": set_by(lote),
        "created_at": marca_tiempo,
        "updated_at": marca_tiempo,
    }
    filas, omitidas, excluidos = [], 0, []
    if regla.tabla == "rate_restriction":
        codigos = sorted(ctx.hoteles) if x.ambito == "CADENA" else [x.ambito]
        protegidos = controles_protegidos(d, accion, ctx.hoy)
        excluidos = [f"{c} ({protegidos[c]})" for c in codigos if c in protegidos]
        libres = [c for c in codigos if c not in protegidos]
        hoteles = [ctx.hoteles[c] for c in libres]
        for h in sorted(hoteles):
            for canal in ctx.canales_ota:
                if (h, canal, regla.valor) in ctx.reglas_vigentes:
                    omitidas += 1
                    continue
                clave = {
                    "hotel_id": h,
                    "channel_id": canal,
                    "rate_plan_id": None,
                    "from_date": ctx.hoy.isoformat(),
                    "rule": regla.valor,
                }
                extra = {"to_date": None, "parametro": regla.parametro}
                filas.append(FilaPms("rate_restriction", clave, clave | extra | comunes))
    else:
        elegidos = cand[cand.es_alto_valor.astype(bool) & (cand.grupo == "tratamiento")]
        for guest_id, ya_vip in sorted(
            (int(g), bool(v)) for g, v in zip(elegidos.huesped_id, elegidos.ya_vip, strict=True)
        ):
            if ya_vip or (guest_id, regla.valor) in ctx.marcados:
                omitidas += 1
                continue
            clave = {"guest_id": guest_id, "flag": regla.valor}
            motivo = f"Alto valor ({x.alerta_id}, {x.periodo_id})"
            filas.append(FilaPms("guest_flag", clave, clave | {"reason": motivo} | comunes))
    escritos = {f.clave["hotel_id"] for f in filas if f.tabla == "rate_restriction"}
    extendidos = (
        [c for c in extensiones(accion, ctx.hoy, libres) if ctx.hoteles[c] in escritos]
        if regla.tabla == "rate_restriction"
        else []
    )
    return Plan(
        lote,
        accion.id,
        alerta_ref,
        filas,
        omitidas,
        regla.tabla,
        tuple(excluidos),
        tuple(extendidos),
    )
