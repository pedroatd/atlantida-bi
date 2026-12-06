"""Informe narrativo para la dirección (capítulo 19): texto generado de los datos —nunca cifras
escritas a mano—, determinista y neutral: describe los valores de los KPI y el estado de cada
objetivo frente a su meta, sin atribuir causas. Un párrafo de resumen y uno por objetivo con sus
criterios frente a la meta y el estado de los guardarraíles. Formato español (coma decimal,
«p. p.» para variaciones de proporciones), con el mismo formato de cifras que el scorecard."""

from __future__ import annotations

from dataclasses import dataclass

from dash import html

from . import piezas
from .scorecard import _bool, _nulo, cifra, decimales_kpis, numero_es, tarjetas

NOTA = (
    "Este informe describe los valores medidos y el estado de cada objetivo frente a su meta; "
    "no atribuye causas a las variaciones."
)


@dataclass(frozen=True)
class Parrafo:
    titulo: str
    texto: str


def _frase_criterio(r, nombre: str, unidad: str) -> str:
    if _nulo(r.magnitud) is None:
        return f"{nombre}: sin dato"
    variacion = r.tipo != "umbral"
    dec = decimales_kpis().get(getattr(r, "kpi", None))
    texto = f"{nombre} {cifra(r.magnitud, r.tipo, unidad, variacion, dec)}"
    if _nulo(r.meta) is not None:
        hacia = "o más" if r.sentido == "al_menos" else "o menos"
        texto += f" (meta: {cifra(r.meta, r.tipo, unidad, variacion, dec)} {hacia})"
    c = _bool(r.cumple)  # todos los criterios, principales y guardarraíles
    texto += "" if c is None else (", cumple" if c else ", no cumple")
    if _bool(getattr(r, "completo", True)) is False:
        texto += ", provisional"
    return texto


def redactar(d, datos) -> list[Parrafo]:
    ts = tarjetas(datos.logro)
    cuenta = {s: sum(t.semaforo == s for t in ts) for s in ("verde", "ambar", "rojo", "sin_datos")}
    resumen = (
        f"De los {len(ts)} objetivos de {datos.anio_evaluado} (cadena), "
        f"{cuenta['verde']} en verde, {cuenta['ambar']} en ámbar, {cuenta['rojo']} en rojo "
        f"y {cuenta['sin_datos']} sin datos. "
        f"{sum(bool(t.logrado) for t in ts)} logrados (índice 1 y guardarraíles cumplidos). {NOTA}"
    )
    parrafos = [Parrafo(f"Resumen de {datos.anio_evaluado}", resumen)]
    nombres = {k.id: (k.nombre, k.unidad) for k in d.kpis}
    c = datos.criterios
    for t in ts:
        crit = c[
            (c.objetivo_id == t.objetivo_id) & (c.ambito == "CADENA") & (c.evaluacion == "anual")
        ].sort_values("orden")
        frases = [_frase_criterio(r, *nombres.get(r.kpi, (r.kpi, ""))) for r in crit.itertuples()]
        if t.indice is not None:
            cabeza = f"índice de logro {numero_es(t.indice)}, semáforo {t.texto.lower()}"
        else:
            falta = t.sin_dato or t.pendiente
            cabeza = "aún sin índice de logro; " + (
                f"falta el dato de {falta}" if falta else "faltan datos del periodo"
            )
        if not t.datos_completos:
            cabeza += " (provisional)"
        texto = f"{t.objetivo_id} — {t.enunciado}: {cabeza}."
        if frases:
            texto += " " + "; ".join(frases) + "."
        parrafos.append(Parrafo(t.objetivo_id, texto))
    parrafos.append(_cautelas(ts, c, {k.id: k.nombre for k in d.kpis}))
    return parrafos


@dataclass(frozen=True)
class ParrafoPendiente(Parrafo):
    """El sitio de una pieza del laboratorio L10 que no responde: layout lo muestra como nota."""

    pieza: str = ""


def _cautelas(ts, criterios, nombres) -> Parrafo:
    """Las cautelas que cierran el informe (pieza «cautelas», cargada al usarla)."""
    p, motivo = piezas.llamar("cautelas", "cautelas", ts, criterios, nombres)
    if motivo or not isinstance(p, Parrafo) or not p.texto:
        motivo = motivo or "falló: no devuelve un párrafo con texto"
        return ParrafoPendiente(
            "Lo que no se puede afirmar todavía",
            piezas.nota("cautelas", motivo).children,
            "cautelas",
        )
    return p


def _parrafo(p: Parrafo) -> html.Section:
    if isinstance(p, ParrafoPendiente):
        cuerpo = html.P(p.texto, className="pieza-pendiente", role="note")
    else:
        cuerpo = html.P(p.texto)
    return html.Section([html.H3(p.titulo), cuerpo])


def layout(d, datos) -> html.Div:
    ps = redactar(d, datos)
    return html.Div(
        [
            html.H2("Informe para la dirección"),
            *[_parrafo(p) for p in ps],
        ],
        className="informe",
        role="article",
    )
