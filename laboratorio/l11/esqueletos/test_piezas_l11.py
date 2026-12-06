"""Pruebas de las tres piezas del laboratorio L11 (alerta: fatiga.py; accion: plan.py; impacto:
contraste.py). Viajan con los esqueletos: cada prueba es una función test_<pieza>_… sin fixtures,
con datos sintéticos de «Huerta Común» (parcelas P1…P6, la merma de la cosecha, un turno mínimo de
riego y los socios referentes), nunca con los de Atlántida. make -C platform l11-comprobar las
ejecuta sin pytest; aquí también se ejecutan con pytest."""

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pandas as pd
from atlantida_accion import contraste, fatiga, plan
from atlantida_accion.alertas import Disparo
from atlantida_accion.impacto import Tratamiento
from atlantida_accion.reverse_etl import COLUMNAS_PLAN, ContextoPms, validar_plan
from atlantida_def.modelos import Alerta

PARCELAS = ("P1", "P2", "P3", "P4", "P5", "P6")
DID = "diferencias_en_diferencias"
AD = "antes_despues"

# --- alerta -------------------------------------------------------------------------------------


def _regla(**cambios) -> Alerta:
    """La merma de la cosecha de una parcela que empeora más de 3 puntos frente al mismo mes del
    año anterior, con al menos 40 cajas recogidas en los dos meses."""
    base = dict(
        id="AL9",
        nombre="Merma de la cosecha de una parcela",
        tipo="deterioro",
        kpi="merma",
        ambito="hotel",
        periodo="mes",
        sentido="por_encima",
        margen=0.03,
        muestra_minima={"metrica": "cajas", "minimo": 40},
        destinatario="coordinacion",
        accion=None,
    )
    return Alerta(**(base | cambios))


def _kpis(valores: dict, completo: dict | None = None) -> pd.DataFrame:
    """{(ámbito, mes): valor} → filas de kpi_periodo de la merma (y de otro KPI que no cuenta)."""
    filas = []
    for (ambito, mes), v in valores.items():
        c = True if completo is None else completo.get((ambito, mes), True)
        filas.append((mes, "mes", c, ambito, "merma", v))
        filas.append((mes, "mes", c, ambito, "riego", 99.0))
    filas.append(("2031", "anio", True, "P1", "merma", 0.5))
    return pd.DataFrame(
        filas, columns=["periodo_id", "tipo_periodo", "completo", "ambito", "kpi", "valor"]
    )


def _muestras(valores: dict, n: float = 100.0) -> pd.DataFrame:
    filas = [(mes, ambito, "cajas", n) for (ambito, mes) in valores]
    return pd.DataFrame(filas, columns=["periodo_id", "ambito", "metrica", "valor"])


def _fila(h: pd.DataFrame, ambito: str, mes: str) -> dict:
    x = h[(h.ambito == ambito) & (h.periodo_id == mes)]
    assert len(x) == 1, (ambito, mes, len(x))
    return x.iloc[0].to_dict()


def _dos_anios(ambitos=("P1", "P2"), meses=("01", "02", "03")) -> dict:
    return {(a, f"{anio}-{m}"): 0.10 for a in ambitos for anio in (2030, 2031) for m in meses}


def test_alerta_una_fila_por_ambito_y_mes_cerrado():
    valores = _dos_anios()
    valores[("CADENA", "2031-01")] = 0.10
    valores[("-1", "2031-01")] = 0.10
    h = fatiga.historial(_regla(), _kpis(valores), _muestras(valores))
    assert list(h.columns[:7]) == [
        "ambito", "periodo_id", "valor", "referencia", "umbral", "muestra_ok", "salta",
    ]  # fmt: skip
    claves = list(zip(h.ambito, h.periodo_id, strict=True))
    esperadas = sorted(
        (a, f"{y}-{m}") for a in ("P1", "P2") for y in (2030, 2031) for m in ("01", "02", "03")
    )
    assert claves == esperadas  # una por ámbito y mes, en orden de ámbito y mes; sin CADENA ni -1


def test_alerta_ignora_meses_incompletos():
    valores = _dos_anios()
    valores[("P1", "2031-04")] = 0.90
    h = fatiga.historial(_regla(), _kpis(valores, {("P1", "2031-04"): False}), _muestras(valores))
    assert "2031-04" not in set(h.periodo_id)
    assert len(h) == 12


def test_alerta_referencia_del_anio_anterior():
    valores = _dos_anios()
    valores[("P2", "2030-02")] = 0.12
    valores[("P2", "2031-02")] = 0.20
    h = fatiga.historial(_regla(), _kpis(valores), _muestras(valores))
    f = _fila(h, "P2", "2031-02")
    assert f["referencia"] == 0.12 and abs(f["umbral"] - 0.15) < 1e-9
    assert bool(f["salta"]) is True
    assert bool(_fila(h, "P1", "2031-02")["salta"]) is False


def test_alerta_sin_referencia_no_salta():
    valores = _dos_anios()
    valores[("P1", "2030-01")] = 0.95  # el primer año no tiene con qué compararse
    h = fatiga.historial(_regla(), _kpis(valores), _muestras(valores))
    f = _fila(h, "P1", "2030-01")
    # nulos (None o NaN, según el tipo de la columna)
    assert pd.isna(f["referencia"]) and pd.isna(f["umbral"]) and bool(f["salta"]) is False


def test_alerta_muestra_insuficiente_no_salta():
    valores = _dos_anios()
    valores[("P1", "2031-03")] = 0.40
    muestras = _muestras(valores)
    muestras.loc[(muestras.ambito == "P1") & (muestras.periodo_id == "2030-03"), "valor"] = 12.0
    f = _fila(fatiga.historial(_regla(), _kpis(valores), muestras), "P1", "2031-03")
    assert bool(f["muestra_ok"]) is False and bool(f["salta"]) is False
    sin_dato = muestras[~((muestras.ambito == "P1") & (muestras.periodo_id == "2031-03"))]
    g = _fila(fatiga.historial(_regla(), _kpis(valores), sin_dato), "P1", "2031-03")
    assert bool(g["muestra_ok"]) is False and bool(g["salta"]) is False


def test_alerta_ignorar_muestra():
    valores = _dos_anios()
    valores[("P1", "2031-03")] = 0.40
    pocas = _muestras(valores, n=5.0)
    f = _fila(fatiga.historial(_regla(), _kpis(valores), pocas, True), "P1", "2031-03")
    assert bool(f["muestra_ok"]) is True and bool(f["salta"]) is True
    g = _fila(fatiga.historial(_regla(), _kpis(valores), pocas), "P1", "2031-03")
    assert bool(g["salta"]) is False


def test_alerta_umbral_efectivo_por_sentido():
    valores = _dos_anios()
    valores[("P1", "2030-02")] = 0.50
    valores[("P1", "2031-02")] = 0.40  # baja 10 puntos
    regla = _regla(sentido="por_debajo", margen=0.05)
    f = _fila(fatiga.historial(regla, _kpis(valores), _muestras(valores)), "P1", "2031-02")
    assert abs(f["umbral"] - 0.45) < 1e-9 and bool(f["salta"]) is True
    g = _fila(fatiga.historial(_regla(), _kpis(valores), _muestras(valores)), "P1", "2031-02")
    assert abs(g["umbral"] - 0.53) < 1e-9 and bool(g["salta"]) is False
    fijo = _regla(tipo="umbral", margen=None, umbral=0.30)
    u = _fila(fatiga.historial(fijo, _kpis(valores), _muestras(valores)), "P1", "2031-02")
    assert u["umbral"] == 0.30 and bool(u["salta"]) is True


def test_alerta_igual_al_umbral_no_salta():
    valores = _dos_anios()
    valores[("P2", "2030-03")] = 0.10
    valores[("P2", "2031-03")] = 0.13  # justo la referencia más el margen
    f = _fila(fatiga.historial(_regla(), _kpis(valores), _muestras(valores)), "P2", "2031-03")
    assert bool(f["salta"]) is False


def test_alerta_ambito_cadena_y_hotel():
    valores = _dos_anios(ambitos=("P1", "CADENA"))
    valores[("-1", "2031-01")] = 0.10
    de_cadena = fatiga.historial(_regla(ambito="cadena"), _kpis(valores), _muestras(valores))
    assert set(de_cadena.ambito) == {"CADENA"} and len(de_cadena) == 6
    de_parcela = fatiga.historial(_regla(), _kpis(valores), _muestras(valores))
    assert set(de_parcela.ambito) == {"P1"}


def test_alerta_mes_sin_dato_no_es_evaluacion():
    valores = _dos_anios()
    valores[("P1", "2031-02")] = None  # el KPI no tiene valor ese mes (p. ej., sin cosecha)
    valores[("P2", "2030-03")] = float("nan")
    h = fatiga.historial(_regla(), _kpis(valores), _muestras(valores))
    f = _fila(h, "P1", "2031-02")
    assert pd.isna(f["valor"]) and bool(f["salta"]) is False
    x = fatiga.fatiga(h)
    assert x.sin_dato == 2
    assert x.evaluaciones == len(h) - 2  # un mes sin dato no cuenta en la n
    # P2 2031-03 pierde su referencia (el mes de 2030 no tiene dato): cuenta como sin referencia
    assert x.sin_referencia == 6 - 1 + 1 and x.muestra_insuficiente == 0


def test_alerta_fatiga_sin_dato_fuera_del_aviso():
    # 1 salto en 5 evaluaciones con dato: no es demasiado, aunque haya meses sin dato
    filas = [(0.2, True, True)] + [(0.2, True, False)] * 4
    h = _h(filas)
    sin_dato = _h([(0.2, True, False)] * 6).assign(valor=None)
    x = fatiga.fatiga(pd.concat([h, sin_dato], ignore_index=True))
    assert (x.evaluaciones, x.saltos, x.sin_dato, x.aviso) == (5, 1, 6, None)
    todo_sin_dato = fatiga.fatiga(sin_dato)
    assert (todo_sin_dato.evaluaciones, todo_sin_dato.aviso) == (0, "nunca salta")


def _h(filas) -> pd.DataFrame:
    """(umbral, muestra_ok, salta) → un historial mínimo."""
    return pd.DataFrame(
        [("P1", f"2031-{i + 1:02d}", 0.1, None if u is None else 0.1, u, m, s)
         for i, (u, m, s) in enumerate(filas)],
        columns=["ambito", "periodo_id", "valor", "referencia", "umbral", "muestra_ok", "salta"],
    )  # fmt: skip


def test_alerta_fatiga_cuenta():
    f = fatiga.fatiga(
        _h([(None, True, False), (0.2, False, False), (0.2, True, True)] + [(0.2, True, False)] * 7)
    )
    assert (f.evaluaciones, f.saltos, f.sin_referencia, f.muestra_insuficiente) == (10, 1, 1, 1)
    assert f.aviso is None  # 1 de 8 evaluaciones con umbral y muestra


def test_alerta_fatiga_nunca_salta():
    assert fatiga.fatiga(_h([(0.2, True, False)] * 6)).aviso == "nunca salta"
    assert fatiga.fatiga(_h([(None, True, False)] * 6)).aviso == "nunca salta"
    assert fatiga.fatiga(_h([])).aviso == "nunca salta"


def test_alerta_fatiga_salta_demasiado():
    assert fatiga.fatiga(_h([(0.2, True, True)] * 2 + [(0.2, True, False)] * 3)).aviso == (
        "salta demasiado"
    )
    # una de cada cinco todavía no es demasiado
    assert fatiga.fatiga(_h([(0.2, True, True)] + [(0.2, True, False)] * 4)).aviso is None


# --- accion -------------------------------------------------------------------------------------

HOY = date(2031, 3, 2)
INSTANTE = datetime(2031, 3, 2, 8, tzinfo=UTC)
CODIGOS = {p: 10 + i for i, p in enumerate(PARCELAS, start=1)}  # P1 → 11 … P6 → 16


def _evaluacion(corte: date):
    return SimpleNamespace(corte=corte)


def _huerta(corte_turno=date(2031, 6, 30)):
    """Dos acciones: un turno mínimo de riego por parcela (regla, con P5 de control) y marcar a
    los socios con más horas como referentes (marca); y una tercera, con P6 de control abierto."""
    turno = SimpleNamespace(
        id="R1",
        regla_pms=SimpleNamespace(tabla="rate_restriction", valor="estancia_minima", parametro=2),
        hoteles_control=["P5"],
        metodo_evaluacion=DID,
        evaluacion=_evaluacion(corte_turno),
    )
    referentes = SimpleNamespace(
        id="R2",
        regla_pms=SimpleNamespace(tabla="guest_flag", valor="referente", parametro=None),
        hoteles_control=None,
        metodo_evaluacion="grupo_control",
        evaluacion=_evaluacion(date(2031, 9, 30)),
    )
    otra = SimpleNamespace(
        id="R3",
        regla_pms=None,
        hoteles_control=["P6"],
        metodo_evaluacion=DID,
        evaluacion=_evaluacion(date(2031, 12, 31)),
    )
    return SimpleNamespace(acciones=[turno, referentes, otra])


def _ctx(**cambios) -> ContextoPms:
    base = dict(
        epoca="practicas:2031-03-02T08:00:00+00:00",
        instante=INSTANTE,
        hoy=HOY,
        hoteles=dict(CODIGOS),
        canales_ota=[3, 4],
        reglas_vigentes=set(),
        marcados=set(),
    )
    return ContextoPms(**(base | cambios))


def _turno(ambito="P2") -> Disparo:
    return Disparo("AL9", "merma", ambito, "2031-02", 0.2, 0.15, "R1", "coordinacion")


def _marca() -> Disparo:
    return Disparo("AL8", "horas", "CADENA", "2031-02", 3.0, 4.0, "R2", "coordinacion")


def _socios(filas=None) -> pd.DataFrame:
    return pd.DataFrame(
        filas
        or [
            (205, 50, True, "tratamiento", False),
            (201, 50, True, "tratamiento", False),
            (202, 51, True, "control", False),
            (203, 52, False, "tratamiento", False),
            (204, 53, True, "tratamiento", True),
        ],
        columns=["huesped_id", "huesped_golden_id", "es_alto_valor", "grupo", "ya_vip"],
    )


VACIO = pd.DataFrame(
    columns=["huesped_id", "huesped_golden_id", "es_alto_valor", "grupo", "ya_vip"]
)


def test_accion_regla_un_hotel_por_canal_ota():
    p = plan.planificar(_huerta(), _turno(), 7, _ctx(), VACIO)
    assert p.lote == "AL9-P2-2031-02" and p.accion_id == "R1" and p.alerta_ref == 7
    assert p.tabla == "rate_restriction" and p.omitidas == 0
    assert [f.clave for f in p.filas] == [
        {"hotel_id": 12, "channel_id": c, "rate_plan_id": None, "from_date": "2031-03-02",
         "rule": "estancia_minima"}
        for c in (3, 4)
    ]  # fmt: skip
    for f in p.filas:
        assert f.tabla == "rate_restriction" and set(f.fila) == COLUMNAS_PLAN["rate_restriction"]
        assert f.fila["parametro"] == 2 and f.fila["to_date"] is None


def test_accion_regla_cadena_todos_los_hoteles():
    p = plan.planificar(_huerta(), _turno("CADENA"), 7, _ctx(), VACIO)
    hoteles = sorted({f.clave["hotel_id"] for f in p.filas})
    assert hoteles == [11, 12, 13, 14]  # P5 y P6, de control con la evaluación abierta
    assert len(p.filas) == 4 * 2 and p.lote == "AL9-CADENA-2031-02"


def test_accion_omite_reglas_vigentes():
    vigentes = {(12, 3, "estancia_minima"), (12, 4, "otra_regla")}
    p = plan.planificar(_huerta(), _turno(), 7, _ctx(reglas_vigentes=vigentes), VACIO)
    assert [f.clave["channel_id"] for f in p.filas] == [4] and p.omitidas == 1


def test_accion_no_toca_controles_con_evaluacion_abierta():
    p = plan.planificar(_huerta(), _turno("P5"), 7, _ctx(), VACIO)
    assert p.filas == [] and len(p.excluidos) == 1 and p.excluidos[0].startswith("P5 (")
    q = plan.planificar(_huerta(), _turno("P6"), 7, _ctx(), VACIO)  # control de otra acción
    assert q.filas == [] and q.excluidos[0].startswith("P6 (")


def test_accion_extiende_tras_cerrar_la_evaluacion():
    p = plan.planificar(_huerta(corte_turno=date(2031, 3, 1)), _turno("P5"), 7, _ctx(), VACIO)
    assert {f.clave["hotel_id"] for f in p.filas} == {15}
    assert p.extendidos == ("P5",) and p.excluidos == ()


def test_accion_marca_solo_alto_valor_de_tratamiento():
    p = plan.planificar(_huerta(), _marca(), 8, _ctx(), _socios())
    assert p.tabla == "guest_flag" and p.lote == "AL8-CADENA-2031-02"
    assert [f.clave for f in p.filas] == [
        {"guest_id": 201, "flag": "referente"},
        {"guest_id": 205, "flag": "referente"},
    ], "marca solo a los de alto valor del grupo tratamiento que no son VIP, ordenados por guest_id"
    assert all(set(f.fila) == COLUMNAS_PLAN["guest_flag"] for f in p.filas)
    assert all(isinstance(f.fila["reason"], str) and f.fila["reason"] for f in p.filas)


def test_accion_omite_ya_vip_y_marcados():
    p = plan.planificar(_huerta(), _marca(), 8, _ctx(marcados={(205, "referente")}), _socios())
    assert [f.clave["guest_id"] for f in p.filas] == [201]
    assert p.omitidas == 2  # 204 ya lo era en el almacén y 205 ya estaba marcado


def test_accion_set_by_del_lote():
    for x, cand in ((_turno("CADENA"), VACIO), (_marca(), _socios())):
        p = plan.planificar(_huerta(), x, 7, _ctx(), cand)
        assert p.filas and {f.fila["set_by"] for f in p.filas} == {f"almacen:{p.lote}"}


def test_accion_instante_del_reloj():
    p = plan.planificar(_huerta(), _turno(), 7, _ctx(), VACIO)
    for f in p.filas:
        assert {f.fila[k] for k in ("set_at", "created_at", "updated_at")} == {INSTANTE.isoformat()}
        assert f.clave["from_date"] == HOY.isoformat()


def test_accion_orden_determinista():
    ctx = _ctx(hoteles=dict(reversed(list(CODIGOS.items()))), canales_ota=[3, 4])
    p = plan.planificar(_huerta(), _turno("CADENA"), 7, ctx, VACIO)
    claves = [(f.clave["hotel_id"], f.clave["channel_id"]) for f in p.filas]
    assert claves == sorted(claves), (
        "ordena las filas de rate_restriction por (hotel_id, channel_id), aunque ctx.hoteles "
        "venga en otro orden"
    )
    socios = _socios().sample(frac=1.0, random_state=3)
    q = plan.planificar(_huerta(), _marca(), 8, _ctx(), socios)
    assert [f.clave["guest_id"] for f in q.filas] == [201, 205], (
        "ordena las filas de guest_flag por guest_id, aunque los candidatos vengan barajados"
    )
    assert plan.planificar(_huerta(), _marca(), 8, _ctx(), _socios()) == q


def test_accion_plan_vacio_sin_candidatos():
    p = plan.planificar(_huerta(), _marca(), 8, _ctx(), VACIO)
    assert p.filas == [] and p.omitidas == 0
    todas = {(12, c, "estancia_minima") for c in (3, 4)}
    q = plan.planificar(_huerta(), _turno(), 7, _ctx(reglas_vigentes=todas), VACIO)
    assert q.filas == [] and q.omitidas == 2


def test_accion_plan_pasa_la_guarda():
    d = _huerta()
    for x, ref, cand in (
        (_turno(), 7, VACIO),
        (_turno("CADENA"), 7, VACIO),
        (_marca(), 8, _socios()),
    ):
        p = plan.planificar(d, x, ref, _ctx(), cand)
        assert validar_plan(d, x, ref, p, _ctx(), cand, 1000) == [], x


# --- impacto ------------------------------------------------------------------------------------


def test_impacto_antes_despues_relativa():
    assert abs(contraste.estimar(AD, "variacion_relativa", 200.0, 230.0) - 0.15) < 1e-9


def test_impacto_antes_despues_absoluta():
    # Huerta Común, kilos por parcela: 12,0 → 15,5
    assert abs(contraste.estimar(AD, "variacion_absoluta", 12.0, 15.5) - 3.5) < 1e-9


def test_impacto_did_relativa_cociente():
    # piloto ×1,2 y control ×1,1: (1,2 / 1,1) − 1
    x = contraste.estimar(DID, "variacion_relativa", 100.0, 120.0, 50.0, 55.0)
    assert abs(x - (1.2 / 1.1 - 1)) < 1e-9


def test_impacto_did_absoluta():
    # kilos por parcela: piloto 12,0 → 15,5 (+3,5) y control 11,0 → 12,0 (+1,0)
    x = contraste.estimar(DID, "variacion_absoluta", 12.0, 15.5, 11.0, 12.0)
    assert abs(x - 2.5) < 1e-9


def test_impacto_umbral_es_el_nivel():
    assert contraste.estimar(AD, "umbral", 40.0, 25.0) == 25.0
    assert contraste.estimar(DID, "umbral", None, 7.0, None, None) == 7.0


def test_impacto_sin_datos_none():
    assert contraste.estimar(AD, "variacion_absoluta", None, 0.2) is None
    assert contraste.estimar(AD, "variacion_relativa", 0.2, None) is None
    assert contraste.estimar(DID, "variacion_absoluta", None, 0.2, 0.1, 0.1) is None


def test_impacto_denominador_cero_none():
    assert contraste.estimar(AD, "variacion_relativa", 0.0, 5.0) is None
    assert contraste.estimar(DID, "variacion_relativa", 0.0, 5.0, 2.0, 3.0) is None
    assert contraste.estimar(DID, "variacion_relativa", 2.0, 5.0, 0.0, 3.0) is None
    assert contraste.estimar(DID, "variacion_relativa", 2.0, 5.0, 2.0, 0.0) is None
    assert contraste.estimar(DID, "variacion_absoluta", 0.0, 5.0, 0.0, 3.0) == 2.0


def test_impacto_did_sin_control_none():
    assert contraste.estimar(DID, "variacion_absoluta", 0.3, 0.2) is None
    assert contraste.estimar(DID, "variacion_relativa", 0.3, 0.2, 0.3, None) is None


def _riego():
    """El turno mínimo de riego con su ventana evaluada, su corte y el día desde el que cuentan sus
    «reservas»: compara P1 y P2 con P3 y P4."""
    ev = SimpleNamespace(
        desde=date(2031, 4, 1),
        hasta=date(2031, 6, 30),
        corte=date(2031, 7, 31),
        reservas_desde=date(2031, 3, 1),
    )
    return SimpleNamespace(id="R1", evaluacion=ev)


def _t(ident, parcelas, desde, hasta, kpis=("merma",)):
    return Tratamiento(ident, frozenset(parcelas), desde, hasta, frozenset(kpis))


COMPARADAS = ["P1", "P2", "P3", "P4"]


def test_impacto_solapes_sin_la_propia():
    trat = [_t("R1", ["P1", "P2"], date(2031, 4, 1), date(2031, 7, 31))]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == ([], [])


def test_impacto_solapes_mezclan_y_tiempo():
    trat = [
        _t("R1", ["P1", "P2"], date(2031, 4, 1), date(2031, 7, 31)),
        _t("R2", ["P3"], date(2031, 5, 1), date(2031, 5, 31)),
        _t("R3", ["P6"], date(2031, 6, 1), date(2031, 6, 15)),
        _t("R4", ["P1"], date(2032, 1, 1), date(2032, 2, 1)),  # después: no coincide
    ]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == (["R2"], ["R3"])


def test_impacto_solapes_ventana_del_anio_anterior():
    trat = [
        _t("R5", ["P2"], date(2030, 4, 15), date(2030, 5, 15)),
        _t("R6", ["P5"], date(2030, 7, 20), date(2030, 7, 25)),  # dentro del corte de 2030
        _t("R7", ["P2"], date(2029, 1, 1), date(2029, 12, 31)),  # dos años antes: no cuenta
    ]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == (["R5"], ["R6"])


def test_impacto_solapes_accion_sin_fin():
    trat = [
        _t("R8", ["P4"], date(2028, 1, 1), None),
        _t("R9", ["P6"], date(2028, 1, 1), None),
        _t("R10", ["P4"], date(2031, 8, 1), None),  # empieza después del corte
    ]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == (["R8"], ["R9"])


def test_impacto_solapes_otro_kpi_solo_tiempo():
    trat = [_t("R2", ["P1"], date(2031, 5, 1), date(2031, 5, 31), kpis=("horas",))]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == ([], ["R2"])


def test_impacto_solapes_ordenados():
    trat = [
        _t(i, ["P1"] if i.startswith("M") else ["P6"], date(2031, 5, 1), date(2031, 5, 2))
        for i in ("MZ", "TB", "MA", "TA", "MK")
    ]
    assert contraste.solapes(None, _riego(), "merma", COMPARADAS, trat) == (
        ["MA", "MK", "MZ"],
        ["TA", "TB"],
    )
