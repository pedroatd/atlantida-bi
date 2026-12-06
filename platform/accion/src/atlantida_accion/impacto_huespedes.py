"""Impacto de las acciones con grupo de control de huéspedes (A3 y A7). Los grupos se forman con
criterios públicos (atlantida.yml y el contrato del PMS) y datos anteriores a la acción o de la
propia ventana; nunca con información del simulador.

A7 (NPS, intención de tratar): huéspedes de alto valor al inicio de la acción con la selección
pública de atlantida.yml (regla_pms.seleccion: percentil, fracción de control y meses de valor
antes del inicio), repartidos en tratamiento y control con el mismo grupo que usa el reverse ETL
(marts_marketing.mkt_grupo_a7: un hash del golden record con la sal secreta del almacén). Se
excluye a quien ya era VIP antes del inicio. Se comparan las
reseñas de estancias que empiezan en la ventana; la muestra es el número de respuestas a la
pregunta de recomendación de cada grupo. Estar en un grupo no garantiza tener (o no tener) la
marca: ``cumplimiento`` cuenta, por grupo, quién la tiene de verdad en la ventana.

A3 (retorno), con la regla pública del programa (contrato del PMS): el día 1 de cada mes desde el
inicio es elegible quien tiene una estancia terminada en los ELEGIBLE_DIAS días anteriores, y se
le ofrece el alta la primera vez que lo es (en el lanzamiento, todos los que ya tenían una
estancia en ese plazo). La base son los huéspedes identificables (documento o contacto) cuya
primera fecha de elegibilidad cae en la ventana, con margen para el seguimiento; la fecha de
referencia es esa fecha para los dos grupos, también para quienes entran el día del lanzamiento.
Tratamiento = se dio de alta en los ALTA_DIAS siguientes; control = nunca se dio de alta; quien
se dio de alta fuera de la regla no entra en ningún grupo. Retorno = una estancia (terminada o
en curso) que llega DESPUÉS de la referencia, dentro de SEGUIMIENTO_DIAS: la estancia que hace
elegible nunca cuenta como retorno.

Alta voluntaria: depende de aceptar las comunicaciones, así que los grupos no se forman al azar.
La comprobación previa aplica las mismas definiciones con el lanzamiento y la ventana desplazados
un año atrás (los grupos son los de la decisión real; se mide su retorno antes del programa). Es
una prueba de falsación sobre otra población (quienes ya eran huéspedes un año antes) y se
publica aparte del efecto (columna placebo). La distribución placebo repite
esa comprobación con lanzamientos ficticios cada PASO_PLACEBO_DIAS días. En A7, la comprobación
previa es la diferencia de NPS entre los mismos grupos un año antes y la distribución placebo, la
de ventanas anteriores al inicio.

Ventanas placebo: ninguna toca el periodo de una acción de atlantida.yml (para el resultado de un
huésped, cualquier acción cuenta). Cada celda necesita al menos MIN_GRUPO unidades de muestra por
grupo. Sin comprobación previa, con menos de MIN_PLACEBOS placebos o con error nulo, el efecto no
se declara concluyente ni no concluyente (None, con el motivo en ``diagnostico``). Guardarraíles
en la cadena, antes/después (con su distribución placebo)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Protocol

import pandas as pd

from . import piezas
from .conexiones import conectar
from .errores import PiezaNoDisponible
from .impacto import (
    ANTES_DESPUES,
    MIN_PLACEBOS,
    PASO_PLACEBO_DIAS,
    FilaEvaluacion,
    Lector,
    Medidor,
    Ventana,
    cumple,
    decidir,
    desplazar,
    error_placebo,
    evaluar_criterio,
    kpis_relacionados,
    no_evaluables,
    no_madura,
    solapes,
    trasladar,
    tratamientos,
)

MIN_GRUPO = 50
"""Mínimo de unidades de muestra por grupo en cada celda: respuestas de recomendación (NPS) o
huéspedes de la base (retorno)."""
SEGUIMIENTO_DIAS = 180
ALTA_DIAS = 31
"""Hasta un mes tras la fecha de elegibilidad: las altas se tramitan el día 1 de cada mes."""
ELEGIBLE_DIAS = 730
"""Plazo de la regla de elegibilidad del programa (contrato del PMS en
platform/definicion/README.md)."""
GRUPOS = ("tratamiento", "control")
METODO = "grupo_control"


class LectorHuespedes(Protocol):
    def tamanos(self, accion) -> dict[str, int]: ...
    def nps(self, grupo: str, accion, medida: Ventana) -> tuple[float | None, int]: ...
    def retorno(self, grupo: str, accion, dias_antes: int = 0) -> tuple[float | None, int]: ...


def _contraste(tipo: str, t: float | None, c: float | None) -> float | None:
    if t is None or c is None:
        return None
    if tipo == "variacion_absoluta":
        return t - c
    return t / c - 1 if c else None


def _sin_acciones(d, desde: date, hasta: date, kpi: str) -> bool:
    """Ningún día de [desde, hasta] está en el periodo de una acción de atlantida.yml que pueda
    mover «kpi» (kpis_relacionados; los huéspedes son de toda la cadena, así que cualquier hotel
    tratado cuenta)."""
    for x in d.acciones:
        fin = None if x.fin is None else max(x.fin, x.evaluacion.corte)
        if kpi in kpis_relacionados(d, x) and x.inicio <= hasta and (fin is None or fin >= desde):
            return False
    return True


def _medir(lh, a, tipo, medir) -> tuple[float | None, float | None, float | None, int]:
    """(tratamiento, control, contraste, muestra mínima) de una celda; el contraste es None si
    algún grupo no llega a MIN_GRUPO."""
    (t, nt), (c, nc) = medir("tratamiento"), medir("control")
    n = min(nt, nc)
    return t, c, (_contraste(tipo, t, c) if n >= MIN_GRUPO else None), n


def _nps(d, a, lh, f, v: Ventana, avisos: list[str]):
    def en(w):
        return lambda g: lh.nps(g, a, w)

    t, c, efecto, n = _medir(lh, a, "variacion_absoluta", en(v))
    f.despues_piloto, f.despues_control = t, c
    antes = desplazar(v, 1)
    ta, ca, f.placebo, n_antes = _medir(lh, a, "variacion_absoluta", en(antes))
    f.antes_piloto, f.antes_control = ta, ca
    if not _sin_acciones(d, antes.desde, antes.hasta, a.kpi_exito):
        f.placebo = None
    previos = []
    n_ventana = 1
    while (w := trasladar(v, -n_ventana * PASO_PLACEBO_DIAS)).desde >= d.horizonte_simulado.inicio:
        if _sin_acciones(d, w.desde, w.hasta, a.kpi_exito):
            x = _medir(lh, a, "variacion_absoluta", en(w))[2]
            if x is not None:
                previos.append(x)
        n_ventana += 1
    avisos.append(
        "intención de tratar: grupos de la selección pública al inicio (sin quien ya era VIP); "
        "cuántos de cada grupo tienen de verdad una marca VIP en la ventana: ver cumplimiento"
    )
    avisos.append("NPS de reseñas: opinan más los muy satisfechos y los muy insatisfechos")
    return efecto, n, n_antes, previos, "respuestas"


def _retorno(d, a, lh, f, tipo: str, avisos: list[str]):
    def con(dias):
        return lambda g: lh.retorno(g, a, dias)

    t, c, efecto, n = _medir(lh, a, tipo, con(0))
    f.despues_piloto, f.despues_control = t, c
    ev = a.evaluacion
    anio = (ev.desde - desplazar(Ventana(ev.desde, ev.hasta, ev.hasta), 1).desde).days
    ta, ca, f.placebo, n_antes = _medir(lh, a, tipo, con(anio))
    f.antes_piloto, f.antes_control = ta, ca
    if not _sin_acciones(
        d, ev.desde - timedelta(days=anio), ev.hasta - timedelta(days=anio), a.kpi_exito
    ):
        f.placebo = None
    previos = []
    paso = 1
    historia = d.horizonte_simulado.historia_huespedes_desde
    while a.inicio - timedelta(days=(dias := paso * PASO_PLACEBO_DIAS)) >= historia:
        if _sin_acciones(
            d, ev.desde - timedelta(days=dias), ev.hasta - timedelta(days=dias), a.kpi_exito
        ):
            x = _medir(lh, a, tipo, con(dias))[2]
            if x is not None:
                previos.append(x)
        paso += 1
    avisos.append(
        "alta voluntaria (depende de aceptar las comunicaciones): los grupos no se forman al "
        "azar; la comprobación previa (mismas definiciones un año antes, sin programa) se mide "
        "sobre otra población y se muestra aparte, como tendencia previa"
    )
    return efecto, n, n_antes, previos, "huespedes"


def filas_base(a) -> list[FilaEvaluacion]:
    """Las filas de una acción de huéspedes (éxito con grupo de control y guardarraíles en la
    cadena, antes/después) antes de medir nada."""
    ev = a.evaluacion
    exito = FilaEvaluacion(
        a.id,
        a.kpi_exito,
        "exito",
        METODO,
        meta=a.criterio_exito.meta,
        desde=ev.desde,
        hasta=ev.hasta,
    )
    guardas = [
        FilaEvaluacion(
            a.id,
            g.kpi,
            "guardarrail",
            ANTES_DESPUES,
            meta=g.comparacion.meta,
            desde=ev.desde,
            hasta=ev.hasta,
        )
        for g in a.guardarrailes
    ]
    return [exito, *guardas]


def evaluar_accion(d, a, lh: LectorHuespedes, lector: Lector) -> list[FilaEvaluacion]:
    """Sin la pieza impacto del laboratorio L11 (consultada una vez, al empezar), todas las filas
    salen no_evaluable con su nota, sin llamarla; si falla a mitad, también."""
    pieza = piezas.disponible("impacto")
    if pieza:
        return no_evaluables(filas_base(a), piezas.nota("impacto", pieza))
    try:
        return _evaluar_accion(d, a, lh, lector)
    except PiezaNoDisponible as e:
        return no_evaluables(filas_base(a), str(e))


def _evaluar_accion(d, a, lh: LectorHuespedes, lector: Lector) -> list[FilaEvaluacion]:
    ev = a.evaluacion
    v = Ventana(ev.desde, ev.hasta, ev.corte)
    exito, *guardas = filas_base(a)
    motivo = no_madura(lector, v)
    if motivo:
        for f in (exito, *guardas):
            f.estado, f.motivo = "no_evaluable", motivo
        return [exito, *guardas]
    tam = lh.tamanos(a)
    exito.grupos = {g: int(tam.get(g, 0)) for g in GRUPOS}
    avisos: list[str] = []
    cadena = sorted(h.codigo for h in d.hoteles)
    trat = tratamientos(d, lector)
    mezclan, tiempo = solapes(d, a, a.kpi_exito, cadena, trat)
    diag: dict = {"avisos": avisos, "solapes": mezclan, "solapes_en_el_tiempo": tiempo}
    exito.diagnostico = diag
    if hasattr(lh, "cumplimiento"):
        diag["cumplimiento"] = lh.cumplimiento(a)
    tipo = a.criterio_exito.tipo
    if a.kpi_exito == "nps":
        efecto, n, n_antes, previos, unidad = _nps(d, a, lh, exito, v, avisos)
    else:
        efecto, n, n_antes, previos, unidad = _retorno(d, a, lh, exito, tipo, avisos)
    diag["muestra"] = {"unidad": unidad, "minimo_por_grupo": n, "anio_anterior": n_antes}
    exito.efecto = efecto
    exito.error_placebo = error_placebo(previos)
    diag["placebos"] = {
        "n": len(previos),
        "error": exito.error_placebo,
        "z": efecto / exito.error_placebo if efecto is not None and exito.error_placebo else None,
        "valores": [round(x, 6) for x in previos],
    }
    diag["tendencias_previas"] = {"anio_anterior": exito.placebo}
    exito.cumple = cumple(a.criterio_exito, efecto)
    if n < MIN_GRUPO:
        exito.estado = "no_evaluable"
        exito.motivo = f"algún grupo tiene menos de {MIN_GRUPO} {unidad} en la ventana"
        exito.concluyente, sin = None, exito.motivo
    elif efecto is None:
        exito.estado, exito.motivo = "no_evaluable", "faltan datos en algún grupo"
        exito.concluyente, sin = None, exito.motivo
    elif exito.placebo is None:
        exito.concluyente = None
        sin = (
            f"sin comprobación del año anterior (ventana con otras acciones o menos de "
            f"{MIN_GRUPO} {unidad} por grupo)"
        )
    else:
        exito.concluyente, sin = decidir(efecto, exito.placebo, exito.error_placebo, len(previos))
    if sin:
        diag["sin_conclusion"] = sin
    if len(previos) < MIN_PLACEBOS:
        avisos.append(f"solo {len(previos)} placebos: no se decide si es concluyente")
    m = Medidor(d, lector)
    for f, g in zip(guardas, a.guardarrailes, strict=True):
        evaluar_criterio(d, a, m, f, g.comparacion, cadena, None, v, trat)
    return [exito, *guardas]


# --- A3: base y grupos con la regla pública del programa -------------------------------------


def primera_elegibilidad(salidas: pd.DataFrame, lanzamiento) -> pd.Series:
    """Primera fecha (día 1 de un mes, desde «lanzamiento») en que cada huésped es elegible:
    tiene una salida en los ELEGIBLE_DIAS días anteriores. salidas: huesped, salida."""
    lanz = pd.Timestamp(lanzamiento)
    s = salidas[salidas.salida >= lanz - pd.Timedelta(days=ELEGIBLE_DIAS)]
    siguiente = (s.salida.dt.to_period("M") + 1).dt.to_timestamp()
    e = siguiente.where(s.salida >= lanz, lanz)
    return e.groupby(s.huesped).min()


def grupos_a3(
    estancias: pd.DataFrame,
    altas: pd.Series,
    identificables: set,
    inicio,
    desde,
    hasta,
    dias_antes: int = 0,
) -> pd.DataFrame:
    """Base de A3 (huesped, referencia, g). La decisión (tratamiento o control) es la del programa
    real; la base y la referencia salen del lanzamiento y la ventana desplazados «dias_antes».
    estancias: huesped, llegada, salida, estado; altas: fecha de alta por huésped."""
    salidas = estancias.loc[estancias.estado == "finalizada", ["huesped", "salida"]]
    real = primera_elegibilidad(salidas, inicio)
    real = real[(real >= pd.Timestamp(desde)) & (real <= pd.Timestamp(hasta))]
    alta = altas.reindex(real.index)
    g = pd.Series(None, index=real.index, dtype="object")
    g[(alta >= real) & (alta <= real + pd.Timedelta(days=ALTA_DIAS))] = "tratamiento"
    g[alta.isna()] = "control"
    d = pd.Timedelta(days=dias_antes)
    ref = primera_elegibilidad(salidas, pd.Timestamp(inicio) - d)
    ref = ref[
        (ref >= pd.Timestamp(desde) - d)
        & (ref <= pd.Timestamp(hasta) - d - pd.Timedelta(days=SEGUIMIENTO_DIAS))
    ]
    base = pd.DataFrame({"referencia": ref, "g": g.reindex(ref.index)}).dropna()
    base = base[base.index.isin(identificables)]
    return base.rename_axis("huesped").reset_index()


def retornos_a3(estancias: pd.DataFrame, base: pd.DataFrame) -> dict[str, tuple[float | None, int]]:
    """Proporción de cada grupo con una llegada (estancia terminada o en curso) posterior a su
    referencia y dentro de SEGUIMIENTO_DIAS, y su tamaño."""
    llegadas = estancias[["huesped", "llegada"]]
    x = base.merge(llegadas, on="huesped", how="left")
    x["vuelve"] = (x.llegada > x.referencia) & (
        x.llegada <= x.referencia + pd.Timedelta(days=SEGUIMIENTO_DIAS)
    )
    por = x.groupby(["huesped", "g"]).vuelve.any().reset_index()
    out = {}
    for g in GRUPOS:
        sub = por[por.g == g]
        out[g] = (float(sub.vuelve.mean()) if len(sub) else None, int(len(sub)))
    return out


# Los parámetros de A7 llegan de atlantida.yml (regla_pms.seleccion) como parámetros de la
# consulta: bi_reader no lee staging.def_parametro. El grupo (control o tratamiento) es el de
# mkt_grupo_a7, que lo asigna con la sal secreta del almacén: el mismo que usa el reverse ETL.
_A7 = """
with valor as (
    select r.huesped_golden_id, sum(r.importe_total_eur) as valor
    from marts_core.fct_reserva r
    where not r.es_cancelada and r.huesped_golden_id <> -1
      and r.fecha_llegada < %(inicio)s
      and r.fecha_llegada >= %(inicio)s::date - make_interval(months => %(meses)s)
    group by 1
),
rango as (
    select huesped_golden_id, percent_rank() over (order by valor) as p from valor
),
ya_vip as (
    select distinct huesped_golden_id from marts_marketing.mkt_marca_huesped
    where lower(marca) = 'vip' and marcada_en < %(inicio)s and huesped_golden_id is not null
),
grupo as (
    select r.huesped_golden_id, a.grupo as g
    from rango r
    join marts_marketing.mkt_grupo_a7 a on a.huesped_golden_id = r.huesped_golden_id
    where r.p >= %(percentil)s
      and r.huesped_golden_id not in (select huesped_golden_id from ya_vip)
)
"""

_RESENAS = """
select grupo.g, s.fecha_publicacion, r.fecha_llegada,
       coalesce(s.es_promotor, false), coalesce(s.es_detractor, false),
       coalesce(s.tiene_recomendacion, false)
from marts_core.fct_resena s
join marts_core.fct_reserva r on s.reserva_id = r.reserva_id
join grupo on grupo.huesped_golden_id = r.huesped_golden_id
"""

_CUMPLIMIENTO = """,
marcas as (
    select huesped_golden_id, bool_or(marcada_por like 'almacen:%%') as del_almacen
    from marts_marketing.mkt_marca_huesped
    where lower(marca) = 'vip' and marcada_en::date between %(desde)s and %(hasta)s
    group by 1
)
select grupo.g, count(m.huesped_golden_id), count(m.huesped_golden_id) filter (where m.del_almacen)
from grupo left join marcas m on m.huesped_golden_id = grupo.huesped_golden_id
group by grupo.g
"""


class LectorHuespedesDwh:
    """Grupos de huéspedes y sus medidas con bi_reader (solo marts)."""

    def __init__(self, url: str):
        self.url = url
        self._resenas: dict = {}
        self._a3: tuple | None = None
        self._retornos: dict = {}

    def _q(self, sql, params=None):
        with conectar(self.url, "el DWH", "BI_READER_PASSWORD") as c:
            return c.execute(sql, params).fetchall()

    @staticmethod
    def _parametros_a7(a) -> dict:
        s = a.regla_pms.seleccion
        return {
            "desde": a.evaluacion.desde,
            "hasta": a.evaluacion.hasta,
            "inicio": a.inicio,
            "percentil": s.percentil_valor,
            "meses": s.meses_valor,
        }

    def _datos_a3(self):
        if self._a3 is None:
            estancias = pd.DataFrame(
                self._q(
                    "select huesped_golden_id, fecha_llegada, fecha_salida, estado "
                    "from marts_core.fct_reserva where huesped_golden_id <> -1 "
                    "and estado in ('finalizada', 'en_casa')"
                ),
                columns=["huesped", "llegada", "salida", "estado"],
            )
            for col in ("llegada", "salida"):
                estancias[col] = pd.to_datetime(estancias[col])
            altas = pd.Series(
                dict(
                    self._q(
                        "select huesped_golden_id, min(alta_en)::date "
                        "from marts_marketing.mkt_fidelizacion "
                        "where huesped_golden_id is not null group by 1"
                    )
                ),
                dtype="object",
            )
            altas = pd.to_datetime(altas)
            identificables = {
                x
                for (x,) in self._q(
                    "select distinct huesped_golden_id from marts_core.dim_huesped "
                    "where es_actual and (tiene_documento or es_contactable)"
                )
            }
            self._a3 = (estancias, altas, identificables)
        return self._a3

    def _base_a3(self, a, dias_antes: int) -> pd.DataFrame:
        estancias, altas, identificables = self._datos_a3()
        ev = a.evaluacion
        return grupos_a3(estancias, altas, identificables, a.inicio, ev.desde, ev.hasta, dias_antes)

    def tamanos(self, a):
        if a.kpi_exito == "nps":
            filas = self._q(
                _A7 + "select g, count(distinct huesped_golden_id) from grupo group by g",
                self._parametros_a7(a),
            )
            return {g: int(n) for g, n in filas}
        return self._base_a3(a, 0).g.value_counts().astype(int).to_dict()

    def cumplimiento(self, a) -> dict:
        """Cuántos huéspedes de cada grupo tienen una marca VIP puesta en la ventana (de cualquier
        origen y del almacén): el cumplimiento de la comparación por intención de tratar."""
        if a.kpi_exito != "nps":
            return {}
        out = {}
        for g, n, almacen in self._q(_A7 + _CUMPLIMIENTO, self._parametros_a7(a)):
            out[f"marcados_{g}"], out[f"marcados_almacen_{g}"] = int(n), int(almacen)
        return out

    def nps(self, grupo, a, medida):
        clave = (a.id, a.evaluacion.desde, a.evaluacion.hasta)
        if clave not in self._resenas:
            self._resenas[clave] = self._q(_A7 + _RESENAS, self._parametros_a7(a))
        p = dt = r = 0
        for g, publicada, llegada, promotor, detractor, recomienda in self._resenas[clave]:
            if g == grupo and medida.desde <= publicada <= medida.hasta and llegada >= medida.desde:
                p, dt, r = p + promotor, dt + detractor, r + recomienda
        return (100.0 * (p - dt) / r if r else None), int(r)

    def retorno(self, grupo, a, dias_antes=0):
        clave = (a.id, a.evaluacion.desde, a.evaluacion.hasta, dias_antes)
        if clave not in self._retornos:
            estancias = self._datos_a3()[0]
            self._retornos[clave] = retornos_a3(estancias, self._base_a3(a, dias_antes))
        return self._retornos[clave][grupo]
