"""Impacto de las acciones de atlantida.yml (capítulo 20) con grupos de hoteles: antes/después y
diferencias en diferencias. Los grupos, la ventana evaluada y el método salen de atlantida.yml (o
de los datos, si la acción elige sus hoteles con un criterio público); «antes» es la misma ventana
un año antes (estacionalidad doble).

Honestidad del método (con seis hoteles, la inferencia es frágil y se dice):

- Tendencias previas (columna ``placebo``): el mismo estimador con los mismos grupos entre dos
  años sin acción (la ventana dos años antes frente a la de un año antes). Si los grupos ya se
  separaban antes, la comparación no es creíble.
- Distribución placebo (``diagnostico.placebos``): el mismo estimador donde no hay acción, como en
  el análisis de precios previo: (1) en la fecha real, con grupos del mismo tamaño formados solo
  por hoteles que ninguna acción trata, y (2) en fechas ficticias (la ventana trasladada de
  PASO_PLACEBO_DIAS en PASO_PLACEBO_DIAS días, con su año de comparación dentro del histórico),
  con todos los grupos del mismo tamaño. Se descarta toda celda (hoteles × ventana) que trate
  una acción de atlantida.yml relacionada con el KPI evaluado (kpis_relacionados: su KPI de
  éxito, sus guardarraíles, los criterios de sus objetivos y los KPI que comparten métricas base
  con ellos; las de huéspedes tratan a toda la cadena, pero solo cuentan para esos KPI) y toda
  celda con menos de MIN_MUESTRA unidades muestrales. Su raíz del error cuadrático medio es el
  error honesto (``error_placebo``): recoge el ruido y las diferencias persistentes entre
  hoteles. Las combinaciones comparten hoteles y ventanas solapadas, así que no son
  independientes: el error es orientativo. En DiD cada partición y su complementaria dan
  valores opuestos, así que la media de la distribución es ~0 por construcción y no se publica.
- Los KPI de grupo son cocientes de sumas: el DiD pondera los hoteles por su volumen (reservas,
  habitaciones), como la definición del KPI, no da a cada hotel el mismo peso.
- Concluyente: el efecto supera FACTOR veces tanto las tendencias previas como el error placebo
  (regla práctica, no una prueba de significación). Es None (no se decide) con menos de
  MIN_PLACEBOS placebos, con error placebo nulo o con muestra insuficiente; el motivo queda en
  ``diagnostico.sin_conclusion``.

Nada de lo estimado se escribe en un fichero: se calcula en cada ejecución y se publica en
meta.accion_evaluacion."""

from __future__ import annotations

import math
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from itertools import combinations
from typing import Protocol

from atlantida_def import cumple_guardarrail
from atlantida_def.modelos import Comparacion, Criterio

from . import piezas, practicas
from .conexiones import conectar
from .errores import PiezaNoDisponible
from .formulas import denominadores, evaluar

DID = "diferencias_en_diferencias"
ANTES_DESPUES = "antes_despues"
PASO_PLACEBO_DIAS = 28
"""Paso entre fechas ficticias: cuatro semanas, para conservar la mezcla de días de la semana."""
FACTOR = 2.0
MIN_PLACEBOS = 20
"""Con menos placebos no se decide (concluyente = None): la raíz del error cuadrático medio de n
placebos tiene un error relativo de ~1/√(2n), más del 15 % con n < 20, y una regla de «el doble
del error» (en torno a una cola del 5 %) necesita al menos veinte placebos para que un solo
placebo más extremo que el efecto signifique algo."""
MIN_MUESTRA = 50
"""Mínimo de unidades muestrales (reservas, reseñas o huéspedes) en cada celda comparada."""
UNIDADES_MUESTRALES = {"reservas", "reseñas", "huéspedes"}
POCOS_HOTELES = 10
"""Con menos hoteles en la comparación, se avisa de que la inferencia es frágil."""
_COMPSET = ("ocupacion_compset", "adr_compset", "revpar_compset")
_OTA = ("reservas_llegada_ota", "reservas_canceladas_llegada_ota")


@dataclass(frozen=True)
class Ventana:
    desde: date
    hasta: date
    corte: date
    reservas_desde: date | None = None


def _anios_antes(d: date | None, anios: int) -> date | None:
    if d is None:
        return None
    try:
        return d.replace(year=d.year - anios)
    except ValueError:  # 29 de febrero
        return d.replace(year=d.year - anios, day=28)


def desplazar(v: Ventana, anios: int) -> Ventana:
    """La misma ventana ``anios`` años antes (mismas fechas del calendario)."""
    return Ventana(*(_anios_antes(x, anios) for x in (v.desde, v.hasta, v.corte, v.reservas_desde)))


def trasladar(v: Ventana, dias: int) -> Ventana:
    """La ventana movida ``dias`` días (negativo: hacia atrás), con su corte y su filtro."""
    d = timedelta(days=dias)
    return Ventana(
        v.desde + d,
        v.hasta + d,
        v.corte + d,
        None if v.reservas_desde is None else v.reservas_desde + d,
    )


@dataclass
class FilaEvaluacion:
    accion_id: str
    kpi: str
    papel: str
    metodo: str
    grupos: dict = field(default_factory=dict)
    antes_piloto: float | None = None
    despues_piloto: float | None = None
    antes_control: float | None = None
    despues_control: float | None = None
    efecto: float | None = None
    placebo: float | None = None
    meta: float | None = None
    cumple: bool | None = None
    concluyente: bool | None = None
    estado: str = "evaluada"
    motivo: str | None = None
    desde: date | None = None
    hasta: date | None = None
    error_placebo: float | None = None
    diagnostico: dict = field(default_factory=dict)

    def como_dict(self) -> dict:
        return asdict(self)


def estimar(metodo: str, tipo: str, ap, dp, ac=None, dc=None) -> float | None:
    """Antes/después o diferencias en diferencias: la pieza impacto del laboratorio L11
    (contraste.estimar), cargada al usarla; sin ella, PiezaNoDisponible."""
    x = piezas.llamar("impacto", "estimar", metodo, tipo, ap, dp, ac, dc)
    if x is not None and (isinstance(x, bool) or not isinstance(x, (int, float))):
        raise PiezaNoDisponible("impacto", "devuelve en estimar algo que no es un número ni None")
    return x


def cumple(c: Comparacion, efecto: float | None) -> bool | None:
    """Misma regla (y tolerancia) que el índice de logro: se construye el par (base, actual) cuya
    magnitud es el efecto estimado."""
    if efecto is None:
        return None
    base, actual = {
        "variacion_absoluta": (0.0, efecto),
        "variacion_relativa": (1.0, 1.0 + efecto),
    }.get(c.tipo, (efecto, efecto))
    return cumple_guardarrail(Criterio(kpi="x", papel="guardarrail", comparacion=c), base, actual)


def decidir(
    efecto: float | None,
    placebo: float | None,
    error: float | None,
    n_placebos: int | None = None,
    muestra_suficiente: bool = True,
) -> tuple[bool | None, str | None]:
    """¿Es concluyente el efecto? True o False solo si hay con qué decidirlo; si no, None y el
    motivo. Regla: el efecto supera FACTOR veces las tendencias previas (``placebo``) y el error
    placebo."""
    if efecto is None:
        return None, "sin efecto estimado"
    if not muestra_suficiente:
        return None, f"muestra insuficiente (menos de {MIN_MUESTRA} unidades en alguna celda)"
    if n_placebos is not None and n_placebos < MIN_PLACEBOS:
        return None, f"solo {n_placebos} placebos (mínimo {MIN_PLACEBOS})"
    if error is None or error <= 0:
        return None, "error placebo nulo o ausente: no hay ruido con el que comparar"
    referencia = max(abs(placebo) if placebo is not None else 0.0, error)
    return abs(efecto) > FACTOR * referencia, None


def concluyente(
    efecto: float | None,
    placebo: float | None,
    error: float | None = None,
    n_placebos: int | None = None,
    muestra_suficiente: bool = True,
) -> bool | None:
    return decidir(efecto, placebo, error, n_placebos, muestra_suficiente)[0]


def error_placebo(valores: Sequence[float]) -> float | None:
    """Raíz del error cuadrático medio de una distribución placebo (sin efecto, centrada en 0)."""
    if not valores:
        return None
    return math.sqrt(sum(x * x for x in valores) / len(valores))


class Lector(Protocol):
    def valores(self, hoteles: list[str], v: Ventana, metricas: list[str]) -> dict[str, float]: ...
    def racha_maxima(self, hoteles: list[str], v: Ventana) -> float | None: ...
    def hotel_afectado(self, inicio: date) -> str | None: ...
    def hoteles_por_indices(self, inicio: date) -> list[str]: ...
    def ultimo_dia(self) -> date: ...


class Medidor:
    """KPI de un grupo de hoteles en una ventana y su muestra, con memoria (los placebos repiten
    celdas). La muestra es el denominador del KPI cuando cuenta unidades muestrales (reservas,
    reseñas o huéspedes); con inventario, importes o noches no hay muestra que limitar (None)."""

    def __init__(self, d, lector: Lector):
        self.d, self.lector, self._memo, self._valores = d, lector, {}, {}
        self._kpis = {k.id: k for k in d.kpis}
        unidades = {m.id: m.unidad for m in d.metricas_base}
        self._muestrales = {
            k.id: sorted(
                m for m in denominadores(k.formula) if unidades.get(m) in UNIDADES_MUESTRALES
            )
            for k in d.kpis
        }

    def _leer(self, kpi_id: str, hs: tuple[str, ...], v: Ventana) -> dict:
        clave = (kpi_id, hs, v)
        if clave not in self._valores:
            k = self._kpis[kpi_id]
            self._valores[clave] = self.lector.valores(list(hs), v, list(k.metricas))
        return self._valores[clave]

    def kpi(self, kpi_id: str, hoteles: Iterable[str], v: Ventana) -> float | None:
        hs = tuple(sorted(hoteles))
        clave = (kpi_id, hs, v)
        if clave not in self._memo:
            if kpi_id == "dias_max_aspecto_en_rojo":
                self._memo[clave] = self.lector.racha_maxima(list(hs), v)
            else:
                self._memo[clave] = evaluar(self._kpis[kpi_id].formula, self._leer(kpi_id, hs, v))
        return self._memo[clave]

    def muestra(self, kpi_id: str, hoteles: Iterable[str], v: Ventana) -> float | None:
        muestrales = self._muestrales.get(kpi_id)
        if not muestrales:
            return None
        x = self._leer(kpi_id, tuple(sorted(hoteles)), v)
        return min(float(x.get(m) or 0.0) for m in muestrales)

    def suficiente(self, kpi_id: str, celdas: Iterable[tuple[Iterable[str], Ventana]]) -> bool:
        for hs, v in celdas:
            n = self.muestra(kpi_id, hs, v)
            if n is not None and n < MIN_MUESTRA:
                return False
        return True


def _kpi(d, kpi_id: str, lector: Lector, hoteles: list[str], v: Ventana) -> float | None:
    return Medidor(d, lector).kpi(kpi_id, hoteles, v)


def _grupos(d, a, lector: Lector) -> tuple[list[str], list[str] | None, str | None]:
    if a.hoteles_piloto:
        control = sorted(a.hoteles_control) if a.hoteles_control else None
        return sorted(a.hoteles_piloto), control, None
    if a.kpi_exito == "dias_max_aspecto_en_rojo":  # el hotel lo identifican los datos
        h = lector.hotel_afectado(a.inicio)
        return (
            ([h], None, None)
            if h
            else ([], None, "ningún hotel con aspectos en rojo antes del inicio")
        )
    if a.kpi_exito == "rgi":  # ARI > 100 y MPI < 100 en el trimestre previo
        hs = lector.hoteles_por_indices(a.inicio)
        if not hs:
            return [], None, "ningún hotel con ARI > 100 y MPI < 100 en el trimestre previo"
        return sorted(hs), None, None
    return sorted(h.codigo for h in d.hoteles), None, None


def kpis_declarados(d, accion) -> frozenset[str]:
    """KPI que atlantida.yml asocia a una acción: su KPI de éxito, sus guardarraíles y los
    criterios (principales y guardarraíles) de los objetivos a los que sirve."""
    objetivos = {o.id: o for o in d.objetivos}
    out = {accion.kpi_exito, *(g.kpi for g in accion.guardarrailes)}
    for o in accion.objetivos:
        out |= {c.kpi for c in objetivos[o].criterios}
    return frozenset(out)


def kpis_relacionados(d, accion) -> frozenset[str]:
    """KPI que una acción puede mover: los declarados (kpis_declarados) y todo KPI que se calcula
    con alguna de las mismas métricas base de atlantida.yml que uno declarado (el grafo de
    dependencias de la definición). Si la acción puede mover el ADR (ingreso de habitaciones /
    noches vendidas), puede mover también el RevPAR, el RGI o la ocupación, que comparten esas
    cifras. No cuentan las métricas publicadas por fuentes externas (el compset): ninguna acción
    de la cadena las mueve. Ante la duda se incluye: un placebo de menos deja los de otras
    fechas; una celda contaminada sesga el error placebo."""
    externas = {m.id for m in d.metricas_base if m.agregacion == "publicado"}
    declarados = kpis_declarados(d, accion)
    metricas = {m for k in d.kpis if k.id in declarados for m in k.metricas} - externas
    return declarados | frozenset(k.id for k in d.kpis if metricas & set(k.metricas))


@dataclass(frozen=True)
class Tratamiento:
    """Hoteles que trata una acción, los KPI que puede mover (kpis_relacionados) y desde/hasta
    cuándo puede notarse su efecto: del inicio al final de la acción o de su ventana de evaluación
    (lo que llegue más tarde); sin fin, sin límite. Las acciones de huéspedes (sin hoteles piloto
    ni criterio de hotel) tratan a toda la cadena, pero solo en los KPI que pueden mover."""

    accion_id: str
    hoteles: frozenset
    desde: date
    hasta: date | None
    kpis: frozenset = frozenset()

    def en_el_tiempo(self, desde: date, hasta: date) -> bool:
        return self.desde <= hasta and (self.hasta is None or self.hasta >= desde)

    def toca(
        self, hoteles: Iterable[str], desde: date, hasta: date, kpi: str | None = None
    ) -> bool:
        """¿Trata a alguno de esos hoteles en esos días? Con «kpi», solo si puede moverlo."""
        return (
            (kpi is None or kpi in self.kpis)
            and bool(self.hoteles & set(hoteles))
            and self.en_el_tiempo(desde, hasta)
        )


def tratamientos(d, lector: Lector) -> list[Tratamiento]:
    """Qué trata cada acción de atlantida.yml (los hoteles elegidos con datos, con el lector) y,
    si el lector los conoce (tratamientos_escritos), los hoteles en los que el reverse ETL
    escribió de verdad la regla de una acción (por ejemplo, A1 extendida a sus antiguos controles
    tras su evaluación): desde la fecha de la regla hasta su cierre (sin cerrar, sin límite), para
    los mismos KPI que la acción puede mover. Lo que trata la realidad cuenta aunque atlantida.yml
    no lo diga."""
    out = []
    for x in d.acciones:
        piloto, _, _ = _grupos(d, x, lector)
        hasta = None if x.fin is None else max(x.fin, x.evaluacion.corte)
        out.append(Tratamiento(x.id, frozenset(piloto), x.inicio, hasta, kpis_relacionados(d, x)))
    acciones = {x.id: x for x in d.acciones}
    escritos = getattr(lector, "tratamientos_escritos", None)
    for accion_id, hotel, desde, hasta in escritos() if escritos else []:
        if accion_id in acciones:
            kpis = kpis_relacionados(d, acciones[accion_id])
            nombre = f"{accion_id} (escrita en el PMS)"
            out.append(Tratamiento(nombre, frozenset({hotel}), desde, hasta, kpis))
    return out


def _extension(v: Ventana) -> tuple[date, date]:
    """Días que cuentan para una celda: de la primera reserva admitida al corte."""
    return min(v.desde, v.reservas_desde or v.desde), max(v.hasta, v.corte)


def limpia(
    trat: list[Tratamiento], hoteles: Iterable[str], v: Ventana, kpi: str | None = None
) -> bool:
    """Ninguna acción de atlantida.yml trata a esos hoteles en esa ventana (contraste.limpia)."""
    x = piezas.llamar("impacto", "limpia", trat, list(hoteles), v, kpi)
    if not isinstance(x, bool):
        raise PiezaNoDisponible("impacto", "devuelve en limpia algo que no es True ni False")
    return x


def solapes(
    d, a, kpi: str, hoteles: Iterable[str], trat: list[Tratamiento]
) -> tuple[list[str], list[str]]:
    """Otras acciones que coinciden con la comparación de «a», en dos listas: las que pueden
    mezclarse con su efecto y las que solo coinciden en el tiempo (contraste.solapes)."""
    x = piezas.llamar("impacto", "solapes", d, a, kpi, list(hoteles), trat)
    if (
        not isinstance(x, tuple)
        or len(x) != 2
        or not all(
            isinstance(lista, list) and all(isinstance(i, str) for i in lista) for lista in x
        )
    ):
        raise PiezaNoDisponible("impacto", "devuelve en solapes algo que no son dos listas de ids")
    return x


def _dentro_del_historico(d, v: Ventana) -> bool:
    inicio = d.horizonte_simulado.inicio
    return v.desde >= inicio and (v.reservas_desde is None or v.reservas_desde >= inicio)


def _fechas_ficticias(d, v: Ventana) -> list[Ventana]:
    """Ventanas trasladadas hacia atrás de PASO_PLACEBO_DIAS en PASO_PLACEBO_DIAS días cuyo año
    de comparación está dentro del histórico (la limpieza se comprueba por grupo)."""
    out, n = [], 1
    while _dentro_del_historico(d, desplazar(w := trasladar(v, -n * PASO_PLACEBO_DIAS), 1)):
        out.append(w)
        n += 1
    return out


def _did_o_ad(m: Medidor, kpi, metodo, tipo, piloto, control, antes, despues):
    """Estimación y si su muestra basta en las cuatro (o dos) celdas."""
    celdas = [(piloto, antes), (piloto, despues)]
    if metodo == DID:
        celdas += [(control, antes), (control, despues)]
    if not m.suficiente(kpi, celdas):
        return None
    ap, dp = m.kpi(kpi, piloto, antes), m.kpi(kpi, piloto, despues)
    if metodo != DID:
        return estimar(metodo, tipo, ap, dp)
    return estimar(metodo, tipo, ap, dp, m.kpi(kpi, control, antes), m.kpi(kpi, control, despues))


def _placebos(d, m: Medidor, trat, kpi, tipo, metodo, piloto, control, v: Ventana):
    """Distribución placebo: (fecha real, fechas ficticias con los grupos reales, con los grupos
    reales intercambiados y con el resto de grupos). Solo celdas que ninguna acción de
    atlantida.yml trata, con muestra suficiente: estimaciones sin acción."""
    k = len(piloto)
    implicados = sorted(set(piloto) | set(control or []))
    cadena = sorted(h.codigo for h in d.hoteles)
    real, propios, espejo, otros = [], [], [], []
    antes = desplazar(v, 1)

    def sin_accion(hoteles, *ventanas):
        return all(limpia(trat, hoteles, w, kpi) for w in ventanas)

    # (1) Fecha real: grupos del mismo tamaño solo con hoteles que ninguna acción relacionada con
    # el KPI trata en la ventana ni en su año de comparación.
    libres = [h for h in cadena if h not in piloto and sin_accion([h], v, antes)]
    for g in combinations(libres, k):
        resto = [h for h in libres if h not in g]
        if metodo == DID and not resto:
            continue
        x = _did_o_ad(m, kpi, metodo, tipo, g, resto, antes, v)
        if x is not None:
            real.append(x)
    # (2) Fechas ficticias: todos los grupos del mismo tamaño (en DiD, entre los hoteles del
    # piloto y del control; en antes/después, en toda la cadena) cuyas celdas están limpias.
    universo = implicados if metodo == DID else cadena
    for w in _fechas_ficticias(d, v):
        w0 = desplazar(w, 1)
        for g in combinations(universo, k):
            resto = [h for h in universo if h not in g]
            if metodo == DID and not resto:
                continue
            if not sin_accion(list(g) + (resto if metodo == DID else []), w, w0):
                continue
            x = _did_o_ad(m, kpi, metodo, tipo, g, resto, w0, w)
            if x is None:
                continue
            if list(g) == sorted(piloto):
                propios.append(x)
            elif control and list(g) == sorted(control):
                espejo.append(x)  # los grupos reales intercambiados: no es «otro» grupo
            else:
                otros.append(x)
    return real, propios, espejo, otros


def evaluar_criterio(
    d, a, m: Medidor, f: FilaEvaluacion, c: Comparacion, piloto, control, v: Ventana, trat=None
):
    """Rellena la fila «f» (KPI f.kpi, método f.metodo) para los grupos dados."""
    trat = tratamientos(d, m.lector) if trat is None else trat
    did = f.metodo == DID
    kpi = f.kpi
    antes, antes2 = desplazar(v, 1), desplazar(v, 2)
    f.grupos = {"piloto": list(piloto)} | ({"control": list(control)} if did else {})
    f.antes_piloto, f.despues_piloto = m.kpi(kpi, piloto, antes), m.kpi(kpi, piloto, v)
    celdas = [("piloto_antes", piloto, antes), ("piloto_despues", piloto, v)]
    if did:
        f.antes_control, f.despues_control = m.kpi(kpi, control, antes), m.kpi(kpi, control, v)
        celdas += [("control_antes", control, antes), ("control_despues", control, v)]
    f.efecto = estimar(
        f.metodo, c.tipo, f.antes_piloto, f.despues_piloto, f.antes_control, f.despues_control
    )
    avisos: list[str] = []
    mezclan, tiempo = solapes(d, a, kpi, list(piloto) + list(control or []), trat)
    diag: dict = {"avisos": avisos, "solapes": mezclan, "solapes_en_el_tiempo": tiempo}
    muestra = {n: m.muestra(kpi, hs, w) for n, hs, w in celdas}
    if any(x is not None for x in muestra.values()):
        diag["muestra"] = muestra
    suficiente = all(x is None or x >= MIN_MUESTRA for x in muestra.values())
    n_placebos = None
    if c.tipo == "umbral":
        avisos.append("umbral: se mide el nivel del KPI en la ventana, sin comparación ni placebo")
    else:
        if _dentro_del_historico(d, antes2):
            f.placebo = _did_o_ad(m, kpi, f.metodo, c.tipo, piloto, control, antes2, antes)
        real, propios, espejo, otros = _placebos(
            d, m, trat, kpi, c.tipo, f.metodo, piloto, control, v
        )
        todos = real + propios + espejo + otros
        n_placebos = len(todos)
        f.error_placebo = error_placebo(todos)
        z = None
        if f.efecto is not None and f.error_placebo:
            z = f.efecto / f.error_placebo
        extremos = None
        if f.efecto is not None and todos:
            extremos = sum(abs(x) >= abs(f.efecto) for x in todos) / len(todos)
        diag["placebos"] = {
            "n": n_placebos,
            "fecha_real": len(real),
            "fechas_ficticias": len(propios) + len(espejo) + len(otros),
            "error": f.error_placebo,
            "z": z,
            "proporcion_igual_o_mas_extremos": extremos,
            "valores": [round(x, 6) for x in todos],
        }
        # Comprobación previa: los grupos reales en ventanas sin acción deberían dar ~0; se mide
        # frente al error de los demás grupos (no el de los reales ni su espejo, que lo
        # contaminarían).
        previos = propios + ([f.placebo] if f.placebo is not None else [])
        ref = error_placebo(otros + real)
        media = sum(previos) / len(previos) if previos else None
        diag["tendencias_previas"] = {
            "anio_anterior": f.placebo,
            "media_grupos_reales": media,
            "n": len(previos),
            "referencia": None if ref is None else FACTOR * ref,
            "paralelas": None if media is None or ref is None else abs(media) <= FACTOR * ref,
        }
        n_hoteles = len(piloto) + len(control or [])
        if n_hoteles < POCOS_HOTELES:
            detalle = (
                f"{len(piloto)} piloto y {len(control)} de control"
                if did
                else f"{len(piloto)} hoteles"
            )
            avisos.append(
                f"pocos hoteles ({detalle}): los placebos combinan los mismos hoteles y ventanas "
                "solapadas, así que el error placebo es orientativo"
            )
        if not did:
            avisos.append(
                "antes/después: la variación incluye todo lo que cambió ese año; compárela con "
                "los placebos en la fecha real (hoteles sin ninguna acción)"
            )
    f.cumple = cumple(c, f.efecto)
    if c.tipo == "umbral":
        f.concluyente, sin = None, "umbral: no hay contraste que decidir"
    else:
        f.concluyente, sin = decidir(f.efecto, f.placebo, f.error_placebo, n_placebos, suficiente)
    if sin:
        diag["sin_conclusion"] = sin
    f.diagnostico = diag
    if f.efecto is None:
        f.estado, f.motivo = "no_evaluable", "faltan datos en alguna ventana o grupo"
    elif not suficiente:
        f.estado = "no_evaluable"
        f.motivo = f"muestra insuficiente: menos de {MIN_MUESTRA} unidades en alguna celda"


def no_madura(lector: Lector, v: Ventana) -> str | None:
    ultimo = lector.ultimo_dia()
    if ultimo is None or ultimo < v.corte:
        return f"la ventana de evaluación no ha madurado (corte {v.corte})"
    return None


def _criterios(a) -> list[tuple[str, str, Comparacion]]:
    return [(a.kpi_exito, "exito", a.criterio_exito)] + [
        (g.kpi, "guardarrail", g.comparacion) for g in a.guardarrailes
    ]


def filas_base(a) -> list[FilaEvaluacion]:
    """Las filas de una acción (KPI de éxito y guardarraíles) antes de medir nada."""
    ev = a.evaluacion
    return [
        FilaEvaluacion(a.id, k, p, a.metodo_evaluacion, meta=c.meta, desde=ev.desde, hasta=ev.hasta)
        for k, p, c in _criterios(a)
    ]


def no_evaluables(filas: list[FilaEvaluacion], motivo: str) -> list[FilaEvaluacion]:
    for f in filas:
        f.estado, f.motivo = "no_evaluable", motivo
    return filas


def evaluar_accion(d, a, lector: Lector) -> list[FilaEvaluacion]:
    """Sin la pieza impacto del laboratorio L11 (consultada una vez, al empezar), todas las filas
    salen no_evaluable con su nota, sin llamarla; si falla a mitad, también."""
    pieza = piezas.disponible("impacto")
    if pieza:
        return no_evaluables(filas_base(a), piezas.nota("impacto", pieza))
    try:
        return _evaluar_accion(d, a, lector)
    except PiezaNoDisponible as e:
        return no_evaluables(filas_base(a), str(e))


def _evaluar_accion(d, a, lector: Lector) -> list[FilaEvaluacion]:
    ev = a.evaluacion
    v = Ventana(ev.desde, ev.hasta, ev.corte, ev.reservas_desde)
    criterios = _criterios(a)
    filas = filas_base(a)
    motivo = no_madura(lector, v)
    if motivo is None:
        piloto, control, motivo = _grupos(d, a, lector)
        if motivo is None and a.metodo_evaluacion == DID and not control:
            motivo = "diferencias en diferencias sin hoteles de control"
    if motivo:
        for f in filas:
            f.estado, f.motivo = "no_evaluable", motivo
        return filas
    m = Medidor(d, lector)
    trat = tratamientos(d, lector)
    for f, (_, _, c) in zip(filas, criterios, strict=True):
        evaluar_criterio(d, a, m, f, c, piloto, control, v, trat)
    return filas


_SQL_OTA = """
select h.codigo,
       count(*) filter (where r.es_ota)::double precision,
       count(*) filter (where r.es_ota and r.es_cancelacion_cliente)::double precision
from marts_core.fct_reserva r
join marts_core.dim_hotel_actual h on r.hotel_id = h.hotel_id
where r.fecha_llegada between %s and %s and r.fecha_reserva >= %s
group by h.codigo
"""

# ADR del compset ponderado por las noches vendidas (ocupación × inventario), como
# kpi_metricas_base: el ARI es el KPI canónico. Componentes aditivos por hotel.
_SQL_COMPSET = """
select h.codigo,
       sum(c.ocupacion_compset * c.habitaciones_str),
       sum(c.habitaciones_str),
       sum(c.adr_compset * c.ocupacion_compset * c.habitaciones_str),
       sum(c.revpar_compset * c.habitaciones_str)
from marts_core.fct_compset_diario c
join marts_core.dim_hotel_actual h on c.hotel_id = h.hotel_id
where c.tiene_dato and c.fecha between %s and %s
group by h.codigo
"""


_SQL_ESCRITOS = """
select a.accion_id, h.codigo, (a.clave ->> 'from_date')::date, c.hasta
from meta.accion_pms a
join marts_core.dim_hotel_actual h on h.hotel_id = (a.clave ->> 'hotel_id')::bigint
left join lateral (
    select min((x.fila ->> 'to_date')::date) as hasta
    from meta.accion_pms x
    where x.lote = a.lote and x.tabla = a.tabla and x.clave = a.clave
      and x.operacion = 'cierre' and x.estado = 'aplicada'
) c on true
where a.tabla = 'rate_restriction' and a.operacion = 'insert' and a.estado = 'aplicada'
  and not starts_with(a.lote, 'EJERCICIO-')
"""
"""Los lotes del disparo de ejercicio del laboratorio L11 (EJERCICIO-…) nunca cuentan."""


class LectorDwh:
    """Lee el almacén con bi_reader (solo lectura, 60 s por sentencia): marts y la vista
    kpi_aportaciones; las reservas netas cuentan con su estado en la fecha de corte. Guarda por
    ventana los componentes aditivos de cada hotel y suma los del grupo pedido: los placebos
    piden muchos grupos de las mismas ventanas."""

    def __init__(self, url: str, env: Mapping[str, str] = os.environ):
        self.url, self.env = url, env
        self._aport: dict = {}
        self._ota: dict = {}
        self._compset: dict = {}
        self._ultimo: date | None = None
        self._escritos: list | None = None

    def _q(self, sql: str, params: tuple = ()):
        with conectar(self.url, "el DWH", "BI_READER_PASSWORD") as c:
            return c.execute(sql, params).fetchall()

    def _aportaciones(self, v: Ventana, metricas: set[str]) -> None:
        faltan = sorted(m for m in metricas if (v.desde, v.hasta, v.corte, m) not in self._aport)
        if not faltan:
            return
        for m in faltan:
            self._aport[(v.desde, v.hasta, v.corte, m)] = {}
        for hotel, m, valor in self._q(
            "select hotel, metrica, sum(valor)::double precision from marts_kpi.kpi_aportaciones "
            "where fecha between %s and %s and metrica = any(%s) "
            "and (valida_hasta is null or valida_hasta > %s) group by hotel, metrica",
            (v.desde, v.hasta, faltan, v.corte),
        ):
            self._aport[(v.desde, v.hasta, v.corte, m)][hotel] = valor or 0.0

    def _reservas_ota(self, v: Ventana) -> dict:
        clave = (v.desde, v.hasta, v.reservas_desde)
        if clave not in self._ota:
            self._ota[clave] = {
                h: (n, c)
                for h, n, c in self._q(
                    _SQL_OTA,
                    (v.desde, v.hasta, v.reservas_desde),
                )
            }
        return self._ota[clave]

    def _indices_compset(self, v: Ventana) -> dict:
        clave = (v.desde, v.hasta)
        if clave not in self._compset:
            self._compset[clave] = {
                h: tuple(x or 0.0 for x in resto)
                for h, *resto in self._q(
                    _SQL_COMPSET,
                    (v.desde, v.hasta),
                )
            }
        return self._compset[clave]

    def valores(self, hoteles, v, metricas):
        metricas = set(metricas)
        pedidas = (metricas - {"costes_operativos", *_COMPSET}) | (
            {"coste_total", "comisiones"} if "costes_operativos" in metricas else set()
        )
        self._aportaciones(v, pedidas)
        out = {
            m: sum(self._aport[(v.desde, v.hasta, v.corte, m)].get(h, 0.0) for h in hoteles)
            for m in pedidas
        }
        if "costes_operativos" in metricas:
            out["costes_operativos"] = out["coste_total"] + out["comisiones"]
        if v.reservas_desde is not None and set(_OTA) & metricas:
            ota = self._reservas_ota(v)
            out["reservas_llegada_ota"] = sum(ota.get(h, (0.0, 0.0))[0] for h in hoteles)
            out["reservas_canceladas_llegada_ota"] = sum(ota.get(h, (0.0, 0.0))[1] for h in hoteles)
        if set(_COMPSET) & metricas:
            cs = self._indices_compset(v)
            oh, hs, aoh, rph = (sum(cs.get(h, (0.0,) * 4)[i] for h in hoteles) for i in range(4))
            out |= {
                "ocupacion_compset": oh / hs if hs else None,
                "adr_compset": aoh / oh if oh else None,
                "revpar_compset": rph / hs if hs else None,
            }
        return out

    def racha_maxima(self, hoteles, v):
        filas = self._q(
            "select hotel, aspecto, fecha, en_rojo from marts_experiencia.exp_aspectos_diario "
            "where hotel = any(%s) and fecha between %s and %s order by hotel, aspecto, fecha",
            (list(hoteles), v.desde, v.hasta),
        )
        if not filas:
            return None
        mejor, actual, previa = 0, 0, None
        for hotel, aspecto, fecha, rojo in filas:
            seguido = (
                previa is not None
                and previa[:2] == (hotel, aspecto)
                and fecha == previa[2] + timedelta(days=1)
            )
            actual = (actual + 1 if seguido else 1) if rojo else 0
            mejor, previa = max(mejor, actual), (hotel, aspecto, fecha)
        return float(mejor)

    def hotel_afectado(self, inicio):
        filas = self._q(
            "select hotel from marts_experiencia.exp_aspectos_diario "
            "where en_rojo and fecha between %s and %s "
            "group by hotel order by count(*) desc, hotel limit 1",
            (inicio - timedelta(days=90), inicio - timedelta(days=1)),
        )
        return filas[0][0] if filas else None

    def hoteles_por_indices(self, inicio):
        """Hoteles con ARI > 100 y MPI < 100 en el último trimestre cerrado antes de «inicio»."""
        fin = inicio - timedelta(days=1)
        desde = date(fin.year, fin.month, 1)
        for _ in range(2):
            desde = date(desde.year - (desde.month == 1), (desde.month - 2) % 12 + 1, 1)
        v = Ventana(desde, fin, fin)
        elegidos = []
        metricas = [
            "noches_vendidas",
            "habitaciones_disponibles_str",
            "ingreso_habitaciones",
            "ocupacion_compset",
            "adr_compset",
        ]
        for (h,) in self._q("select codigo from marts_core.dim_hotel_actual order by codigo"):
            x = self.valores([h], v, metricas)
            mpi = evaluar(
                "100 * (noches_vendidas / habitaciones_disponibles_str) / ocupacion_compset", x
            )
            ari = evaluar("100 * (ingreso_habitaciones / noches_vendidas) / adr_compset", x)
            if mpi is not None and ari is not None and ari > 100 and mpi < 100:
                elegidos.append(h)
        return elegidos

    def tratamientos_escritos(self):
        """Reglas de hotel que el reverse ETL escribió en el PMS (meta.accion_pms, aplicadas):
        acción, hotel, fecha de la regla y, si se revirtió, fecha de cierre. Con ORIGEN_PMS=api,
        ninguna: lo escrito en tu PMS de prácticas nunca llega a los datos, así que no trata a
        nadie (make impacto es el mismo para toda la clase)."""
        if practicas.origen(self.env) == "api":
            return []
        if self._escritos is None:
            self._escritos = [tuple(x) for x in self._q(_SQL_ESCRITOS)]
        return self._escritos

    def ultimo_dia(self):
        # el último día con ocupación registrada (sin fechas futuras de cohortes ni reservas)
        if self._ultimo is None:
            self._ultimo = self._q("select max(fecha) from marts_core.fct_ocupacion_diaria")[0][0]
        return self._ultimo
