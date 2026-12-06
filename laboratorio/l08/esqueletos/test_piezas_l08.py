"""Pruebas de las piezas de la parte guiada del laboratorio L8, en platform/ai/src/atlantida_ia/:

- «anomalias» (anomalias.py, test_anomalias_*): sus dos huecos, _escala_movil y puntuar_serie;
- «prevision» (prevision.py, test_prevision_*): su hueco, errores, la previsión frente a lo
  observado en los orígenes del backtest.

Pasan cuando la pieza está completa. Cada prueba es una función test_… con assert, sin fixtures:
las ejecuta make -C platform l8-comprobar PIEZA=anomalias (o PIEZA=prevision) en el contenedor de
la plataforma, y también pytest. No leen la base de datos: las series son sintéticas, con semilla
fija, de «Huerta Común», una red de huertos urbanos inventada (kilos cosechados al día en una
parcela, por ejemplo); en la previsión, la ocupación de sus dos albergues de voluntariado."""

import numpy as np
import pandas as pd
from atlantida_ia.anomalias import (
    _MIN_ESCALA_DIAS,
    MIN_HISTORIA,
    SEMANAS,
    UMBRAL,
    VENTANA_ESCALA,
    _escala_movil,
    puntuar_serie,
)
from atlantida_ia.prevision import NIVEL, REFERENCIA, TRAMOS, errores, metricas_del_metodo

COLUMNAS = ["valor", "esperado", "puntuacion", "es_anomalia"]
# Kilos cosechados por día de la semana (lunes a domingo): el sábado es el día de cosecha común.
CICLO = np.array([20.0, 25.0, 30.0, 35.0, 40.0, 80.0, 50.0])


def _cosecha(dias: int = 420, semilla: int = 7, ruido: float = 1.0) -> pd.Series:
    """Kilos cosechados al día en una parcela: ciclo semanal más un ruido acotado."""
    rng = np.random.default_rng(semilla)
    fechas = pd.date_range("2031-03-03", periods=dias, freq="D")  # empieza en lunes
    return pd.Series(
        100.0 + CICLO[fechas.dayofweek] + rng.uniform(-ruido, ruido, dias), index=fechas
    )


def _iguales(a: pd.Series, b: pd.Series) -> bool:
    return bool(np.allclose(a.to_numpy(float), b.to_numpy(float), equal_nan=True))


# --- anomalias: puntuar cada día frente a su propia historia (cap. 17) -------------------------


def test_anomalias_ciclo_semanal_no_alerta():
    # El esperado es la mediana del mismo día de la semana en las SEMANAS anteriores (con al menos
    # la mitad con valor): un ciclo semanal sin ruido se espera exacto y no da ninguna alerta.
    limpia = _cosecha(ruido=0.0)
    r = puntuar_serie(limpia)
    minimo = 7 * (SEMANAS // 2)
    assert r.esperado.iloc[:minimo].isna().all()
    assert _iguales(r.esperado.iloc[minimo:], limpia.iloc[minimo:])
    assert not r.es_anomalia.any()
    # Con un ruido pequeño, tampoco.
    for semilla in range(5):
        r = puntuar_serie(_cosecha(semilla=semilla))
        assert not r.es_anomalia.any(), semilla
        assert np.nanmax(np.abs(r.puntuacion)) < UMBRAL, semilla


def test_anomalias_pico_inyectado_alerta():
    s = _cosecha()
    con = s.copy()
    arriba, abajo = s.index[300], s.index[371]
    con[arriba] += 30.0
    con[abajo] -= 30.0
    r = puntuar_serie(con)
    assert r.es_anomalia[arriba] and r.puntuacion[arriba] > UMBRAL
    assert r.es_anomalia[abajo] and r.puntuacion[abajo] < -UMBRAL
    assert r.es_anomalia.sum() == 2, "solo los dos picos"


def test_anomalias_primeras_semanas_sin_puntuar():
    s = _cosecha()
    s.iloc[10] += 500.0  # un pico en las primeras semanas: aún no hay historia para juzgarlo
    r = puntuar_serie(s)
    assert r.puntuacion.iloc[:MIN_HISTORIA].isna().all()
    assert not r.es_anomalia.iloc[:MIN_HISTORIA].any()
    assert r.puntuacion.iloc[MIN_HISTORIA:].notna().all()


def test_anomalias_huecos_sin_puntuar():
    s = _cosecha()
    sin = s.drop(s.index[[100, 101, 102, 103, 104, 250]])
    r = puntuar_serie(sin)
    assert len(r) == len(s) and r.index.equals(s.index), "una fila por día, también los huecos"
    huecos = s.index[[100, 101, 102, 103, 104, 250]]
    assert r.valor[huecos].isna().all() and r.puntuacion[huecos].isna().all()
    assert not r.es_anomalia[huecos].any()
    assert r.puntuacion.drop(huecos).iloc[MIN_HISTORIA:].notna().all()


def test_anomalias_no_mira_el_futuro():
    s = _cosecha()
    corte = s.index[250]
    otra = s.copy()
    despues = otra.index > corte
    otra[despues] = otra[despues] * 3.0 + np.random.default_rng(1).normal(0, 50, despues.sum())
    a, b = puntuar_serie(s).loc[:corte], puntuar_serie(otra).loc[:corte]
    for columna in ("esperado", "puntuacion"):
        assert _iguales(a[columna], b[columna]), columna
    assert a.es_anomalia.equals(b.es_anomalia)


def test_anomalias_escala_sin_el_propio_dia():
    rng = np.random.default_rng(3)
    residuo = rng.normal(0, 2, 220)
    residuo[[30, 31, 140]] = np.nan
    escala = _escala_movil(residuo)
    assert len(escala) == len(residuo)
    # Sin bastantes residuos con valor en la ventana, sin escala.
    assert np.isnan(escala[:_MIN_ESCALA_DIAS]).all()
    assert np.isfinite(escala[_MIN_ESCALA_DIAS])
    # 1,4826 × MAD de los VENTANA_ESCALA días anteriores, sin el propio día y sin los NaN.
    for i in (_MIN_ESCALA_DIAS, 60, VENTANA_ESCALA, 141, 219):
        v = residuo[max(0, i - VENTANA_ESCALA) : i]
        v = v[~np.isnan(v)]
        assert np.isclose(escala[i], 1.4826 * np.median(np.abs(v - np.median(v)))), i
    # El propio día no cuenta.
    otro = residuo.copy()
    otro[150] = 1e6
    assert np.isclose(_escala_movil(otro)[150], escala[150])


def test_anomalias_serie_constante_finita():
    fechas = pd.date_range("2031-03-03", periods=200, freq="D")
    constante = pd.Series(50.0, index=fechas)
    r = puntuar_serie(constante)
    puntuadas = r.puntuacion.iloc[MIN_HISTORIA:]
    assert np.isfinite(puntuadas).all() and (puntuadas == 0).all()
    assert not r.es_anomalia.any()
    salto = constante.copy()
    salto.iloc[150] = 51.0
    r = puntuar_serie(salto)
    assert np.isfinite(r.puntuacion.iloc[150]) and r.puntuacion.iloc[150] > UMBRAL
    assert r.es_anomalia.iloc[150]


def test_anomalias_columnas_e_indice():
    s = _cosecha(dias=120)
    r = puntuar_serie(s)
    assert list(r.columns) == COLUMNAS
    assert isinstance(r.index, pd.DatetimeIndex) and r.index.equals(s.index)
    assert r.es_anomalia.dtype == bool
    assert _iguales(r.valor, s)
    # El orden de entrada no importa: se ordena por fecha.
    desordenada = s.sample(frac=1.0, random_state=5)
    otra = puntuar_serie(desordenada)
    assert otra.index.equals(r.index)
    for columna in COLUMNAS:
        assert _iguales(otra[columna].astype(float), r[columna].astype(float)), columna


# --- prevision: la previsión frente a lo observado (cap. 17, validar con el tiempo) -------------


def _noches(albergue: int, horizontes, origen: str = "2031-06-01") -> pd.DataFrame:
    o = pd.Timestamp(origen)
    h = np.array(list(horizontes))
    return pd.DataFrame(
        {"hotel_id": albergue, "fecha": o + pd.to_timedelta(h, unit="D"), "horizonte_dias": h}
    )


def _prevista(metodo: str, noches: pd.DataFrame, real: pd.DataFrame, error) -> pd.DataFrame:
    """La previsión de un método con el error (con signo alterno) que se le pide por noche."""
    p = noches.merge(real, on=["hotel_id", "fecha"])
    e = np.broadcast_to(np.asarray(error, float), (len(p),))
    signo = np.where(np.arange(len(p)) % 2 == 0, 1.0, -1.0)
    return p.assign(metodo=metodo, ocupacion=p.ocupacion + signo * e)


def _real(*albergues: int, dias: int = 200, origen: str = "2031-06-01") -> pd.DataFrame:
    rng = np.random.default_rng(11)
    partes = [
        _noches(a, range(1, dias + 1), origen).assign(ocupacion=rng.uniform(0.3, 0.7, dias))
        for a in albergues
    ]
    return pd.concat(partes, ignore_index=True)[["hotel_id", "fecha", "ocupacion"]]


def _por_tramo(h: np.ndarray, valores: dict[str, float]) -> np.ndarray:
    salida = np.full(len(h), np.nan)
    for tramo, (a, b) in TRAMOS.items():
        salida[(h >= a) & (h <= b)] = valores[tramo]
    return salida


def _metrica(metricas, nombre: str, corte: str):
    (m,) = [m for m in metricas if m.metrica == nombre and m.corte == corte]
    return m


def test_prevision_mae_por_tramo():
    real = _real(1, 2)
    noches = pd.concat([_noches(1, range(1, 91)), _noches(2, range(1, 91))], ignore_index=True)
    tramos = {"1-7": 0.01, "8-30": 0.02, "31-90": 0.04}
    p = _prevista("pickup", noches, real, _por_tramo(noches.horizonte_dias.to_numpy(), tramos))
    metricas = errores(p, real)
    for tramo, (a, b) in TRAMOS.items():
        m = _metrica(metricas, "mae_pickup", tramo)
        assert np.isclose(m.valor, tramos[tramo]) and m.n == 2 * (b - a + 1), tramo
    total = _metrica(metricas, "mae_pickup", "total")
    assert np.isclose(total.valor, (7 * 0.01 + 23 * 0.02 + 60 * 0.04) / 90) and total.n == 180


def test_prevision_relativo_sobre_las_mismas_noches():
    # El método prevé las noches 1-30; la referencia, las 1-20 y las 31-60. El relativo se mide
    # solo en las noches que prevén los dos (1-20), no con el MAE de cada uno por su lado.
    real = _real(1)
    pickup = _prevista("pickup", _noches(1, range(1, 31)), real, [0.02] * 20 + [0.10] * 10)
    ref = pd.concat(
        [
            _prevista(REFERENCIA, _noches(1, range(1, 21)), real, 0.04),
            _prevista(REFERENCIA, _noches(1, range(31, 61)), real, 0.40),
        ],
        ignore_index=True,
    )
    metricas = errores(pd.concat([pickup, ref], ignore_index=True), real)
    m = _metrica(metricas, "mae_relativo_pickup", "total")
    assert np.isclose(m.valor, 0.02 / 0.04) and m.n == 20
    assert np.isclose(_metrica(metricas, "mae_relativo_pickup", "1-7").valor, 0.5)
    assert np.isclose(_metrica(metricas, "mae_pickup", "total").valor, (20 * 0.02 + 10 * 0.1) / 30)


def test_prevision_bate_a_la_referencia_menor_que_uno():
    real = _real(1, 2)
    noches = pd.concat([_noches(1, range(1, 91)), _noches(2, range(1, 91))], ignore_index=True)
    p = pd.concat(
        [
            _prevista("pickup", noches, real, 0.03),
            _prevista("autoets", noches, real, 0.09),
            _prevista(REFERENCIA, noches, real, 0.06),
        ],
        ignore_index=True,
    )
    metricas = errores(p, real)
    for tramo in ("total", *TRAMOS):
        assert np.isclose(_metrica(metricas, "mae_relativo_pickup", tramo).valor, 0.5), tramo
        assert np.isclose(_metrica(metricas, "mae_relativo_autoets", tramo).valor, 1.5), tramo
        referencia = _metrica(metricas, f"mae_relativo_{REFERENCIA}", tramo)
        assert np.isclose(referencia.valor, 1.0), tramo


def test_prevision_cobertura_del_intervalo():
    real = _real(1)
    p = _prevista("pickup", _noches(1, range(1, 9)), real, 0.05)
    # El intervalo contiene lo observado en 6 de las 8 noches.
    fuera = np.array([False, True, False, False, False, True, False, False])
    p = p.merge(real.rename(columns={"ocupacion": "observada"}), on=["hotel_id", "fecha"])
    p = p.assign(
        inferior=np.where(fuera, p.observada + 0.01, p.observada - 0.1),
        superior=p.observada + 0.1,
    ).drop(columns="observada")
    m = _metrica(errores(p, real), f"cobertura{NIVEL}_pickup", "total")
    assert np.isclose(m.valor, 6 / 8) and m.n == 8
    # Sin intervalos, sin cobertura.
    sin = errores(p.drop(columns=["inferior", "superior"]), real)
    assert not [m for m in sin if m.metrica.startswith("cobertura")]


def _con_origenes(n: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    """n orígenes cada 28 días, cada uno con sus 90 noches y su propio nivel de error."""
    real = _real(1, 2, dias=n * 28 + 120, origen="2031-01-01")
    partes = []
    for k in range(n):
        origen = pd.Timestamp("2031-01-01") + pd.Timedelta(days=28 * k)
        noches = pd.concat(
            [_noches(a, range(1, 91), str(origen.date())) for a in (1, 2)], ignore_index=True
        )
        for metodo, base in (("pickup", 0.02), (REFERENCIA, 0.05)):
            partes.append(_prevista(metodo, noches, real, base * (1 + k % 3)).assign(origen=origen))
    return pd.concat(partes, ignore_index=True), real


def test_prevision_ic_con_origenes():
    p, real = _con_origenes()
    metricas = errores(p, real)
    for nombre in ("mae_pickup", "mae_relativo_pickup"):
        total = _metrica(metricas, nombre, "total").valor
        inf = _metrica(metricas, nombre, "total_ic95_inf")
        sup = _metrica(metricas, nombre, "total_ic95_sup")
        assert inf.valor <= total <= sup.valor and inf.valor < sup.valor, nombre
        assert inf.n == sup.n == 6, "n del intervalo: los orígenes"
    # Con la semilla fija, el mismo intervalo cada vez.
    assert [(m.metrica, m.corte, m.valor) for m in errores(p, real)] == [
        (m.metrica, m.corte, m.valor) for m in metricas
    ]
    # Sin origen, sin intervalo.
    sin = errores(p.drop(columns="origen").drop_duplicates(["metodo", "hotel_id", "fecha"]), real)
    assert not [m for m in sin if m.corte.startswith("total_ic95")]


def test_prevision_sin_referencia_sin_relativo():
    real = _real(1)
    p = _prevista("pickup", _noches(1, range(1, 91)), real, 0.03)
    metricas = errores(p, real)
    assert metricas, "sin referencia sigue habiendo MAE"
    assert not [m for m in metricas if m.metrica.startswith("mae_relativo")]


def test_prevision_tramo_vacio_sin_fila():
    real = _real(1)
    noches = _noches(1, range(1, 8))
    p = pd.concat(
        [_prevista("pickup", noches, real, 0.03), _prevista(REFERENCIA, noches, real, 0.06)],
        ignore_index=True,
    )
    metricas = errores(p, real)
    for nombre in ("mae_pickup", "mae_relativo_pickup", f"mae_{REFERENCIA}"):
        cortes = {m.corte for m in metricas if m.metrica == nombre}
        assert cortes == {"total", "1-7"}, (nombre, cortes)


def test_prevision_nombres_de_metricas():
    # Los nombres que leen metricas_del_metodo (la ficha del método oficial) y los paneles.
    p, real = _con_origenes(3)
    p = p.assign(inferior=p.ocupacion - 0.05, superior=p.ocupacion + 0.05)
    metricas = errores(p, real)
    metodos = ("pickup", REFERENCIA)
    nombres = {f"{x}_{m}" for x in ("mae", "mae_relativo", f"cobertura{NIVEL}") for m in metodos}
    assert {m.metrica for m in metricas} == nombres
    cortes = {"total", *TRAMOS, "total_ic95_inf", "total_ic95_sup"}
    assert {m.corte for m in metricas} == cortes
    for m in metricas:
        assert isinstance(m.valor, float) and np.isfinite(m.valor), m
        assert isinstance(m.n, int) and m.n > 0, m
    oficial = metricas_del_metodo(metricas, "pickup")
    assert {m.metrica for m in oficial} == {"mae", "mae_relativo", f"cobertura{NIVEL}"}
    assert {(m.metrica, m.corte) for m in oficial} >= {("mae", "total"), ("mae_relativo", "total")}
