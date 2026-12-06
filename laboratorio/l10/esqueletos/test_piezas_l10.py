"""Pruebas de las piezas de la parte guiada del laboratorio L10, en
platform/viz/dash/src/atlantida_dash/:

- «bala» (bala.py, test_bala_*): sus dos huecos, filas_bala y figura_bala;
- «sensibilidad» (sensibilidad.py, test_sensibilidad_*): sus dos huecos, banda y conclusion;
- «informe» (cautelas.py, test_informe_*): su hueco, cautelas.

Pasan cuando la pieza está completa. Cada prueba es una función test_… con assert, sin fixtures:
las ejecuta make -C platform l10-comprobar PIEZA=bala (o sensibilidad, o informe) en el contenedor
de Dash, y también pytest. No leen la base de datos: los datos son sintéticos, de «Huerta Común»,
una red de huertos urbanos inventada (el ingreso de su puesto en el mercadillo, la merma de la
cosecha, los socios activos…), con unos umbrales del semáforo inventados."""

import re

import pandas as pd
import plotly.graph_objects as go
from atlantida_dash.bala import OPACIDADES, FilaBala, figura_bala, filas_bala, valor_en_progreso
from atlantida_dash.cautelas import (
    FRASE_CAUSAS,
    FRASE_SUPUESTO,
    TITULO,
    VOCABULARIO_CAUSAL,
    cautelas,
)
from atlantida_dash.paleta import colores_semaforo
from atlantida_dash.scorecard import Tarjeta
from atlantida_dash.sensibilidad import TOLERANCIA_SIGNO, Conclusion, banda, conclusion, rejilla

# Umbrales del semáforo de Huerta Común (no son los de ningún caso real).
UMBRALES = {"verde": 0.8, "ambar": 0.5}
NOMBRES = {
    "ingreso_puesto": "Ingreso del puesto",
    "merma": "Merma de la cosecha",
    "socios_activos": "Socios activos",
    "kg_cosecha": "Kilos cosechados",
    "precio_kilo": "Precio por kilo",
}
UNIDADES = {
    "ingreso_puesto": "eur",
    "merma": "ratio",
    "socios_activos": "conteo",
    "kg_cosecha": "conteo",
    "precio_kilo": "eur",
}
# Paleta inventada (las mismas claves que paleta.json).
PALETA = {
    "tinta": "#1b1b1b",
    "bruma": "#f6f4ef",
    "oceano": "#1f5f8b",
    "laurisilva": "#2f7d32",
    "arena": "#c99a2e",
    "volcan": "#b3412c",
    "categorica": ["#1f5f8b", "#d0752b", "#3c8f7c", "#c9a227", "#9b3d78"],
}
COLUMNAS = [
    "objetivo_id",
    "orden",
    "kpi",
    "papel",
    "tipo",
    "sentido",
    "meta",
    "evaluacion",
    "ambito",
    "base",
    "actual",
    "cumple",
    "base_cero",
    "completo",
]


def _criterio(objetivo_id="H1", orden=1, kpi="ingreso_puesto", **otros) -> dict:
    """Un criterio de Huerta Común; por omisión, el ingreso del puesto sube al menos un 10 %."""
    c = {
        "objetivo_id": objetivo_id,
        "orden": orden,
        "kpi": kpi,
        "papel": "principal",
        "tipo": "variacion_relativa",
        "sentido": "al_menos",
        "meta": 0.10,
        "evaluacion": "anual",
        "ambito": "CADENA",
        "base": 200.0,
        "actual": 212.0,
        "cumple": False,
        "base_cero": False,
        "completo": True,
    }
    c.update(otros)
    return c


def _criterios(*filas: dict) -> pd.DataFrame:
    return pd.DataFrame(list(filas), columns=COLUMNAS)


def _filas(*criterios: dict) -> list[FilaBala]:
    return filas_bala(_criterios(*criterios), UMBRALES, NOMBRES, UNIDADES)


def _cerca(a, b) -> bool:
    return abs(a - b) < 1e-9


# Tres criterios, uno de cada tipo: relativa (al menos), umbral (como máximo) y absoluta.
VARIADOS = (
    _criterio("H1", 1, "ingreso_puesto", actual=212.0, cumple=False),
    _criterio(
        "H2", 1, "merma", tipo="umbral", sentido="como_maximo", meta=0.10, base=0.20, actual=0.14
    ),
    _criterio(
        "H3", 1, "socios_activos", tipo="variacion_absoluta", meta=20.0, base=100.0, actual=125.0
    ),
)


# --- bala: cada criterio principal frente a su meta, en las unidades de su KPI (cap. 18) -------


def test_bala_una_fila_por_criterio_principal_en_orden():
    filas = _filas(
        _criterio("H10", 2, "precio_kilo"),
        _criterio("H2", 1, "kg_cosecha"),
        _criterio("H10", 1, "ingreso_puesto"),
        _criterio("H1", 2, "merma", papel="guardarrail"),  # un guardarraíl no lleva bala
        _criterio("H1", 1, "socios_activos"),
    )
    assert [(f.objetivo_id, f.kpi) for f in filas] == [
        ("H1", "socios_activos"),
        ("H2", "kg_cosecha"),
        ("H10", "ingreso_puesto"),
        ("H10", "precio_kilo"),
    ]
    assert filas[0].nombre == "Socios activos" and filas[0].unidad == "conteo"


def test_bala_solo_cadena_y_anual():
    filas = _filas(
        _criterio("H1", 1),
        _criterio("H1", 1, ambito="HUERTO_ESTE"),
        _criterio("H1", 1, evaluacion="mensual"),
    )
    assert len(filas) == 1


def test_bala_meta_en_unidades_del_kpi_por_tipo():
    relativa, umbral, absoluta = _filas(*VARIADOS)
    assert _cerca(relativa.meta_kpi, 220.0)  # 200 × (1 + 10 %)
    assert _cerca(umbral.meta_kpi, 0.10)  # la meta misma
    assert _cerca(absoluta.meta_kpi, 120.0)  # 100 + 20
    assert relativa.base == 200.0 and relativa.actual == 212.0


def test_bala_tramos_con_los_umbrales_recibidos():
    relativa, umbral, absoluta = _filas(*VARIADOS)
    # ámbar desde la mitad del camino de la base a la meta; verde, desde el 80 %
    assert all(map(_cerca, relativa.tramos, (210.0, 216.0)))
    assert all(map(_cerca, umbral.tramos, (0.15, 0.12)))  # menos es mejor: los tramos bajan
    assert all(map(_cerca, absoluta.tramos, (110.0, 116.0)))
    assert _cerca(valor_en_progreso(200.0, 220.0, 0.5), 210.0)
    otros = filas_bala(_criterios(VARIADOS[0]), {"verde": 0.9, "ambar": 0.3}, NOMBRES, UNIDADES)
    assert all(map(_cerca, otros[0].tramos, (206.0, 218.0)))


def test_bala_sin_tramos_si_la_meta_no_progresa():
    # Un umbral «al menos» por debajo de la base y una variación con meta 0: el progreso desde la
    # base no está definido, así que no hay tramos (la meta sí se dibuja).
    umbral, cero = _filas(
        _criterio("H1", 1, "merma", tipo="umbral", meta=0.30, base=0.40, actual=0.35),
        _criterio("H2", 1, meta=0.0),
    )
    assert umbral.tramos is None and _cerca(umbral.meta_kpi, 0.30)
    assert cero.tramos is None and _cerca(cero.meta_kpi, 200.0)


def test_bala_base_cero_sin_meta_ni_tramos():
    base_cero, sin_base = _filas(
        _criterio("H1", 1, base=0.0, base_cero=True, cumple=None),
        _criterio("H2", 1, base=None, cumple=None),
    )
    for f in (base_cero, sin_base):
        assert f.meta_kpi is None and f.tramos is None and f.cumple is None
    assert base_cero.actual == 212.0


def test_bala_provisional_marcada():
    definitiva, provisional = _filas(_criterio("H1", 1), _criterio("H2", 1, completo=False))
    assert definitiva.provisional is False and provisional.provisional is True


def _figura(*criterios: dict) -> tuple[list[FilaBala], dict]:
    filas = _filas(*criterios)
    fig = figura_bala(filas, PALETA)
    assert isinstance(fig, go.Figure)
    return filas, fig.to_plotly_json()


def _sufijo(i: int) -> str:
    return "" if i == 0 else str(i + 1)


def test_bala_una_subfigura_por_fila():
    filas, fig = _figura(*VARIADOS)
    ejes_x = [k for k in fig["layout"] if re.fullmatch(r"xaxis\d*", k)]
    assert len(ejes_x) == len(filas) == 3
    titulos = " ".join(a.get("text", "") for a in fig["layout"].get("annotations", []))
    for f in filas:
        assert f.objetivo_id in titulos and f.nombre in titulos, f


def _barras(fig: dict) -> list[dict]:
    return [t for t in fig["data"] if t.get("type") == "bar"]


def test_bala_barra_horizontal_desde_cero():
    filas, fig = _figura(*VARIADOS)
    barras = _barras(fig)
    assert len(barras) == len(filas)
    for i, (f, b) in enumerate(zip(filas, barras, strict=True)):
        assert b["orientation"] == "h" and b.get("base", 0) == 0
        assert list(b["x"]) == [f.actual] and b.get("xaxis", "x") == f"x{_sufijo(i)}"
        rango = fig["layout"][f"xaxis{_sufijo(i)}"]["range"]
        assert min(rango) == 0  # el eje empieza en 0: la longitud de la barra se puede comparar


def _formas(fig: dict, tipo: str) -> list[dict]:
    return [s for s in fig["layout"].get("shapes", []) if s.get("type") == tipo]


def test_bala_raya_de_meta_por_fila():
    filas, fig = _figura(*VARIADOS, _criterio("H4", 1, base=None, cumple=None))
    rayas = _formas(fig, "line")
    con_meta = [(i, f) for i, f in enumerate(filas) if f.meta_kpi is not None]
    assert len(rayas) == len(con_meta) == 3
    for (i, f), r in zip(con_meta, rayas, strict=True):
        assert _cerca(r["x0"], f.meta_kpi) and _cerca(r["x1"], f.meta_kpi)
        assert r["xref"] == f"x{_sufijo(i)}"


def test_bala_bandas_grises_sin_colores_del_semaforo():
    filas, fig = _figura(*VARIADOS, _criterio("H4", 1, meta=0.0))  # H4, sin bandas de progreso
    bandas = _formas(fig, "rect")
    assert len(bandas) == 3 * sum(f.tramos is not None for f in filas) == 9
    semaforo = {c.lower() for c in colores_semaforo(PALETA).values()}
    for b in bandas:
        assert b["fillcolor"].lower() not in semaforo
        assert b["opacity"] in OPACIDADES
        assert b.get("layer") == "below"
    # Las tres bandas de una fila cortan en los tramos: ámbar y verde.
    primera = sorted((min(b["x0"], b["x1"]), max(b["x0"], b["x1"])) for b in bandas[:3])
    cortes = sorted({x for par in primera for x in par})
    assert any(_cerca(x, 210.0) for x in cortes) and any(_cerca(x, 216.0) for x in cortes)
    anotaciones = " ".join(a.get("text", "") for a in fig["layout"].get("annotations", []))
    assert "sin bandas de progreso" in anotaciones


def test_bala_eje_invertido_si_menos_es_mejor():
    _, fig = _figura(*VARIADOS)
    al_menos, como_maximo = fig["layout"]["xaxis"], fig["layout"]["xaxis2"]
    assert al_menos["range"][0] < al_menos["range"][1]
    assert como_maximo["range"][0] > como_maximo["range"][1]  # menos es mejor: hacia la derecha


def test_bala_texto_dice_si_cumple():
    _, fig = _figura(
        _criterio("H1", 1, cumple=False),
        _criterio("H2", 1, actual=230.0, cumple=True),
    )
    no_cumple, cumple = (" ".join(b["text"]) for b in _barras(fig))
    assert "no cumple" in no_cumple
    assert "cumple" in cumple and "no cumple" not in cumple


def test_bala_sin_dato_anotada_sin_barra():
    filas, fig = _figura(_criterio("H1", 1), _criterio("H2", 1, actual=None, cumple=None))
    assert filas[1].actual is None and filas[1].cumple is None
    barras = _barras(fig)
    assert len(barras) == 1 and barras[0].get("xaxis", "x") == "x"
    anotaciones = [a for a in fig["layout"].get("annotations", []) if a.get("text") == "sin dato"]
    assert anotaciones and anotaciones[0]["xref"].startswith("x2")


# --- sensibilidad: ¿depende la conclusión del supuesto? (cap. 17) -------------------------------
# Supuestos de Huerta Común: la elasticidad del precio por kilo es −0,4 o −2,5 según el puesto
# (son de este ejemplo inventado, no de ningún caso real).


def _ingreso(delta: float, elasticidad: float) -> float:
    """Variación del ingreso del puesto si el precio por kilo cambia delta (en tanto por uno)."""
    return (1 + delta) ** (1 + elasticidad) - 1


def test_sensibilidad_banda_una_fila_por_delta():
    b = banda(_ingreso, -0.4, [-0.5, -0.4, -0.3], [-0.1, 0.0, 0.1])
    assert list(b.columns) == ["delta", "minimo", "central", "maximo"]
    assert list(b["delta"]) == [-0.1, 0.0, 0.1]


def test_sensibilidad_minimo_central_maximo():
    def lineal(delta, e):
        return delta * (1 + e)

    b = banda(lineal, -0.4, [-0.5, -0.4, -0.3], [0.1])
    fila = b.iloc[0]
    assert _cerca(fila["minimo"], 0.05) and _cerca(fila["maximo"], 0.07)
    assert _cerca(fila["central"], 0.06)
    # Con una elasticidad muy alta en el rango, el máximo y el mínimo se dan la vuelta.
    fila = banda(_ingreso, -0.4, [-2.5, -0.4], [0.1]).iloc[0]
    assert fila["minimo"] < 0 < fila["maximo"]


def test_sensibilidad_sin_valor_da_nulos():
    b = banda(lambda delta, e: None, -0.4, [-0.5, -0.4, -0.3], [0.0, 0.1])
    assert len(b) == 2
    assert b[["minimo", "central", "maximo"]].isna().all().all()


def _una(minimo, central, maximo, delta=0.1) -> pd.DataFrame:
    return pd.DataFrame(
        [{"delta": delta, "minimo": minimo, "central": central, "maximo": maximo}],
        columns=["delta", "minimo", "central", "maximo"],
    )


def test_sensibilidad_conclusion_sube():
    c = conclusion(_una(0.01, 0.03, 0.05), 0.1)
    assert c == Conclusion("sube", 0.01, 0.03, 0.05)


def test_sensibilidad_conclusion_baja():
    assert conclusion(_una(-0.05, -0.03, -0.01), 0.1).signo == "baja"


def test_sensibilidad_conclusion_sin_cambio_con_delta_cero():
    b = banda(_ingreso, -0.4, [-2.5, -0.4], [-0.1, 0.0, 0.1])
    assert conclusion(b, 0.0).signo == "sin_cambio"


def test_sensibilidad_conclusion_depende_si_cambia_de_signo():
    assert conclusion(_una(-0.02, 0.01, 0.03), 0.1).signo == "depende"
    b = banda(_ingreso, -0.4, [-2.5, -0.4], [0.1])
    assert conclusion(b, 0.1).signo == "depende"
    assert conclusion(banda(_ingreso, -0.4, [-0.5, -0.4], [0.1]), 0.1).signo == "sube"


def test_sensibilidad_conclusion_sin_dato():
    assert conclusion(_una(None, None, None), 0.1) == Conclusion("sin_dato", None, None, None)
    sin_valor = banda(lambda delta, e: None, -0.4, [-0.4], [0.1])
    assert conclusion(sin_valor, 0.1).signo == "sin_dato"
    assert conclusion(_una(0.01, 0.03, 0.05), 0.2).signo == "sin_dato"  # ese cambio no está


def test_sensibilidad_cero_en_un_extremo_no_es_depende():
    assert conclusion(_una(0.0, 0.02, 0.04), 0.1).signo == "sube"
    assert conclusion(_una(-0.03, -0.01, 0.0), 0.1).signo == "baja"


def test_sensibilidad_depende_solo_con_signos_estrictos():
    poco = TOLERANCIA_SIGNO / 2
    assert conclusion(_una(-poco, 0.01, 0.02), 0.1).signo == "sube"
    assert conclusion(_una(-0.02, -0.01, poco), 0.1).signo == "baja"
    assert conclusion(_una(-poco, 0.0, poco), 0.1).signo == "sin_cambio"
    assert conclusion(_una(-3 * TOLERANCIA_SIGNO, 0.0, 0.02), 0.1).signo == "depende"


def test_sensibilidad_margen_cero_banda_estrecha():
    elasticidades = rejilla(-0.4, 0.0)
    assert elasticidades == [-0.4]
    fila = banda(_ingreso, -0.4, elasticidades, [0.1]).iloc[0]
    assert _cerca(fila["minimo"], fila["maximo"]) and _cerca(fila["central"], fila["maximo"])


def test_sensibilidad_no_reimplementa_el_modelo():
    """Cada valor de la banda sale de la función del what-if que recibe, sin rehacer el modelo:
    una función falsa, con valores que ningún modelo daría, se ve tal cual en la banda."""
    llamadas = []

    def falsa(delta, e):
        llamadas.append((delta, e))
        return 1000 * delta + e

    elasticidades, deltas = [-0.5, -0.4, -0.3], [-0.1, 0.0, 0.1]
    b = banda(falsa, -0.4, elasticidades, deltas)
    assert {(d, e) for d in deltas for e in elasticidades} <= set(llamadas)
    for fila in b.itertuples():
        assert _cerca(fila.minimo, 1000 * fila.delta - 0.5)
        assert _cerca(fila.maximo, 1000 * fila.delta - 0.3)
        assert _cerca(fila.central, 1000 * fila.delta - 0.4)


# --- informe: lo que no se puede afirmar todavía (cap. 19) --------------------------------------


def _tarjeta(objetivo_id, completo=True, pendiente="") -> Tarjeta:
    return Tarjeta(
        objetivo_id=objetivo_id,
        enunciado=f"Objetivo {objetivo_id} de Huerta Común",
        indice=None if pendiente else 0.7,
        semaforo="sin_datos" if pendiente else "ambar",
        texto="Sin datos" if pendiente else "Ámbar",
        guardarrailes_ok=None if pendiente else True,
        logrado=None if pendiente else False,
        pendiente=pendiente,
        datos_completos=completo,
        sin_dato=", ".join(NOMBRES.get(k, k) for k in pendiente.split(",") if k),
    )


def _causales(texto: str) -> list[str]:
    return [
        v for v in VOCABULARIO_CAUSAL if re.search(rf"\b{re.escape(v)}\b", texto, re.IGNORECASE)
    ]


def test_informe_cautelas_titulo():
    p = cautelas([_tarjeta("H1")], _criterios(_criterio("H1", 1)), NOMBRES)
    assert p.titulo == TITULO and p.texto


def test_informe_nombra_cada_provisional_en_orden():
    ts = [_tarjeta("H2", completo=False), _tarjeta("H1"), _tarjeta("H3", completo=False)]
    texto = cautelas(ts, _criterios(), NOMBRES).texto
    assert "provisional" in texto.lower()
    assert "H2" in texto and "H3" in texto and texto.index("H2") < texto.index("H3")
    assert "H1" not in texto  # H1 no tiene nada que no se pueda afirmar


def test_informe_nombra_kpis_sin_dato_sin_repetir():
    ts = [_tarjeta("H1", pendiente="kg_cosecha,merma"), _tarjeta("H2", pendiente="kg_cosecha")]
    texto = cautelas(ts, _criterios(), NOMBRES).texto
    assert texto.count("Kilos cosechados") == 1 and "Merma de la cosecha" in texto
    assert "kg_cosecha" not in texto  # el nombre legible, no el identificador


def test_informe_guardarrail_incumplido_no_es_logro():
    criterios = _criterios(
        _criterio("H1", 1, cumple=True),
        _criterio("H1", 2, "socios_activos", papel="guardarrail", cumple=False),
        _criterio("H1", 3, "merma", papel="guardarrail", cumple=True),
        _criterio("H2", 1, cumple=False),  # sus principales no se cumplen: no se nombra
        _criterio("H2", 2, "kg_cosecha", papel="guardarrail", cumple=False),
    )
    texto = cautelas([_tarjeta("H1"), _tarjeta("H2")], criterios, NOMBRES).texto
    assert "H1" in texto and "Socios activos" in texto and "no es un logro" in texto
    assert "Merma de la cosecha" not in texto
    assert "H2" not in texto and "Kilos cosechados" not in texto


def test_informe_solo_cadena_y_anual():
    criterios = _criterios(
        _criterio("H1", 1, cumple=True),
        _criterio("H1", 2, "merma", papel="guardarrail", cumple=True),
        _criterio("H1", 2, "merma", papel="guardarrail", cumple=False, ambito="HUERTO_ESTE"),
        _criterio("H1", 2, "merma", papel="guardarrail", cumple=False, evaluacion="mensual"),
    )
    texto = cautelas([_tarjeta("H1")], criterios, NOMBRES).texto
    assert "H1" not in texto and "Merma de la cosecha" not in texto


def test_informe_siempre_frase_de_causas_y_de_supuesto():
    for ts, criterios in (
        ([], _criterios()),
        ([_tarjeta("H1", completo=False, pendiente="merma")], _criterios(_criterio("H1", 1))),
    ):
        texto = cautelas(ts, criterios, NOMBRES).texto
        assert FRASE_CAUSAS in texto and FRASE_SUPUESTO in texto
        assert texto.index(FRASE_CAUSAS) < texto.index(FRASE_SUPUESTO)
        assert texto.rstrip().endswith(FRASE_SUPUESTO)
    assert texto.index("H1") < texto.index(FRASE_CAUSAS)


def test_informe_sin_vocabulario_causal():
    assert _causales("Un socio encausado y un riego encauzado") == []  # límites de palabra
    assert _causales("Sube PORQUE llueve") == ["porque"]
    criterios = _criterios(
        _criterio("H1", 1, cumple=True),
        _criterio("H1", 2, "socios_activos", papel="guardarrail", cumple=False),
    )
    ts = [_tarjeta("H1", completo=False), _tarjeta("H2", pendiente="kg_cosecha")]
    p = cautelas(ts, criterios, NOMBRES)
    assert _causales(p.titulo + " " + p.texto) == []


def test_informe_determinista():
    criterios = _criterios(
        _criterio("H1", 1, cumple=True),
        _criterio("H1", 2, "socios_activos", papel="guardarrail", cumple=False),
    )
    ts = [_tarjeta("H1", completo=False), _tarjeta("H2", pendiente="kg_cosecha,merma")]
    assert cautelas(ts, criterios, NOMBRES) == cautelas(ts, criterios, NOMBRES)
