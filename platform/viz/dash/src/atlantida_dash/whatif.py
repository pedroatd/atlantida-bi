"""Simulador what-if (capítulos 17 y 20): ¿qué pasaría con los objetivos si cambia el precio, la
cuota directa o la cancelación OTA? Modelo didáctico y explícito, no una previsión: la ocupación
responde al precio con una elasticidad constante supuesta (ocupación × (1 + ΔADR)^ε, acotada a 1);
el RevPAR cambia como ocupación × ADR; el ingreso de habitaciones adicional llega entero al
TRevPAR y al GOPPAR (sin coste variable); la cuota directa y la cancelación OTA se mueven en
puntos (acotadas entre 0 y 1). La cuota directa ganada sale de los canales intermediados: sus
comisiones bajan en proporción (coste constante por noche intermediada) y, como atlantida.yml
suma las comisiones al CAC y a los costes operativos del GOPPAR, los dos cambian (con el reparto
de comisiones, marketing y habitaciones del almacén; sin él, no cambian). El resto de KPI no
cambia. El logro NO se reimplementa: lo
calcula atlantida_def.evaluar_objetivo_parcial con la base y el valor medido de cada criterio del
almacén (marts_kpi.objetivo_criterio), como el scorecard: sin cambios, el what-if da el mismo
índice y semáforo. La línea base de atlantida.yml solo se usa si el almacén no trae el objetivo.
La elasticidad inicial es un supuesto (no estimado); el alumnado la sustituye por la que estime
con los datos."""

from __future__ import annotations

from dataclasses import dataclass

from atlantida_def import evaluar_objetivo_parcial

from .scorecard import _nulo

ELASTICIDAD_INICIAL = -0.5  # supuesto (no estimado)

AVISO = (
    "Modelo simple, no es una previsión: supone una elasticidad precio-ocupación constante (la "
    "que elijas), que el ingreso extra de habitaciones llega entero al GOPPAR, y que la cuota "
    "directa ganada sale de los canales intermediados, cuyas comisiones bajan en proporción: "
    "eso baja el CAC y sube el GOPPAR (las comisiones están en los dos según atlantida.yml); el "
    "marketing, las reservas netas y el resto de KPI no cambian. Sirve para razonar sobre las "
    "metas, no para anticipar resultados."
)


@dataclass(frozen=True)
class Escenario:
    delta_adr: float = 0.0
    elasticidad: float = ELASTICIDAD_INICIAL
    delta_cuota_directa: float = 0.0
    delta_cancelacion_ota: float = 0.0


def _mas(x: float | None, d: float) -> float | None:
    return None if x is None else x + d


def _proporcion(x: float | None, d: float) -> float | None:
    return None if x is None else min(1.0, max(0.0, x + d))


def proyectar(
    actual: dict[str, float | None], e: Escenario, canal: dict[str, float | None] | None = None
) -> dict[str, float | None]:
    """KPI del escenario. ``canal``: comisiones, marketing atribuido y habitaciones disponibles
    del año evaluado (meses con cierre, del almacén) para llevar la cuota directa al CAC y al
    GOPPAR; sin él, esos dos solo cambian por el precio."""
    if 1 + e.delta_adr <= 0:
        raise ValueError("el cambio del ADR debe ser mayor que -100 %")
    p = dict(actual)
    occ, adr, revpar = actual.get("ocupacion"), actual.get("adr"), actual.get("revpar")
    if occ is not None and adr is not None and revpar is not None:
        p["ocupacion"] = min(1.0, occ * (1 + e.delta_adr) ** e.elasticidad)
        p["adr"] = adr * (1 + e.delta_adr)
        # RevPAR = ocupación × ADR, escalado sobre el RevPAR medido: sin cambios, el mismo valor
        p["revpar"] = revpar * (p["ocupacion"] / occ if occ else 1.0) * (1 + e.delta_adr)
        extra = p["revpar"] - revpar
        p["trevpar"] = _mas(actual.get("trevpar"), extra)
        p["goppar"] = _mas(actual.get("goppar"), extra)
    p["cuota_directa"] = _proporcion(actual.get("cuota_directa"), e.delta_cuota_directa)
    ahorro = _ahorro_comisiones(actual.get("cuota_directa"), p["cuota_directa"], canal)
    if ahorro:
        com, mkt, hab = (
            (canal or {}).get("comisiones"),
            canal.get("marketing"),
            canal.get("habitaciones"),
        )
        if actual.get("cac_reserva_neta") is not None and (com or 0) + (mkt or 0) > 0:
            p["cac_reserva_neta"] = actual["cac_reserva_neta"] * (
                1 - ahorro / ((com or 0) + (mkt or 0))
            )
        if p.get("goppar") is not None and hab:
            p["goppar"] = p["goppar"] + ahorro / hab
    p["tasa_cancelacion_ota"] = _proporcion(
        actual.get("tasa_cancelacion_ota"), e.delta_cancelacion_ota
    )
    return p


def _ahorro_comisiones(antes, despues, canal) -> float:
    """Comisiones que se dejan de pagar si la cuota directa pasa de «antes» a «despues»: las
    noches intermediadas bajan de (1 − antes) a (1 − despues) y sus comisiones, en proporción."""
    com = (canal or {}).get("comisiones")
    if antes is None or despues is None or not com or antes >= 1:
        return 0.0
    return com * (1 - (1 - despues) / (1 - antes))


def evaluar(
    d,
    actual: dict[str, float | None],
    e: Escenario,
    base: dict[str, dict[str, float | None]] | None = None,
    canal: dict[str, float | None] | None = None,
):
    """Logro de cada objetivo en el escenario. ``base[objetivo][kpi]`` es la base del almacén;
    si el almacén no trae el objetivo, la línea base de atlantida.yml."""
    p = proyectar(actual, e, canal)
    out = []
    for o in d.objetivos:
        b = (base or {}).get(o.id)
        if b is None:
            b = o.linea_base or {}
        out.append(
            evaluar_objetivo_parcial(
                o, {c.kpi: (b.get(c.kpi), p.get(c.kpi)) for c in o.criterios}, d.semaforo
            )
        )
    return out


def _float(v) -> float | None:
    v = _nulo(v)
    return None if v is None else float(v)


def _criterios_anuales(datos, ambito: str):
    c = datos.criterios
    return c[(c.ambito == ambito) & (c.evaluacion == "anual")]


def bases(datos, ambito: str = "CADENA") -> dict[str, dict[str, float | None]]:
    """Base de cada criterio por objetivo, la misma con la que el almacén calcula el logro."""
    out: dict[str, dict[str, float | None]] = {}
    for r in _criterios_anuales(datos, ambito).itertuples():
        out.setdefault(r.objetivo_id, {})[r.kpi] = _float(r.base)
    return out


def actuales(datos, ambito: str = "CADENA") -> dict[str, float | None]:
    """Valor medido de cada KPI en el año evaluado: el de los criterios del almacén (el que usa
    el logro) y, para el resto (p. ej. TRevPAR), el de kpi_periodo."""
    f = datos.kpis_anuales[datos.kpis_anuales.ambito == ambito]
    out = {r.kpi: _float(r.valor) for r in f.itertuples()}
    for r in _criterios_anuales(datos, ambito).itertuples():
        out[r.kpi] = _float(r.actual)
    return out
