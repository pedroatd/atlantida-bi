"""Aplicación Dash de Atlántida (puerto 8050): scorecard, what-if e informe. Lee el almacén con
bi_reader en cada carga de página (no al importar: el almacén puede no estar listo, y entonces la
página lo dice en vez de fallar). gunicorn sirve atlantida_dash.app:server."""

from __future__ import annotations

import math

import dash
import plotly.graph_objects as go
from atlantida_def import cargar_definicion
from dash import Input, Output, dcc, html

from . import datos as datos_mod
from . import informe, piezas, scorecard, whatif
from .paleta import (
    FUENTE,
    TEXTO_SEMAFORO,
    PaletaNoDisponible,
    cargar_paleta,
    colores_semaforo,
)

TITULO = "Atlántida Hoteles — dirección"

INDICE = (
    """<!DOCTYPE html>
<html lang="es"><head>{%metas%}<title>Atlántida — dirección</title>{%favicon%}{%css%}
<style>body { font-family: """
    + FUENTE
    + """; }</style></head>
<body>{%app_entry%}<footer>{%config%}{%scripts%}{%renderer%}</footer></body></html>"""
)

# Deslizadores en unidades legibles (%, puntos porcentuales); el escenario usa tanto por uno.
# (id, etiqueta, mínimo, máximo, paso, valor inicial, marcas). El servidor acota a estos rangos.
DESLIZADORES = (
    ("wi-adr", "Cambio del ADR (%)", -20, 20, 1, 0, {-20: "-20 %", 0: "0 %", 20: "+20 %"}),
    (
        "wi-elasticidad",
        "Elasticidad precio-ocupación: supuesto (no estimado); cámbiala por la que estimes",
        -3.0,
        0.0,
        0.1,
        whatif.ELASTICIDAD_INICIAL,
        {-3: "-3", -2: "-2", -1: "-1", 0: "0"},
    ),
    (
        "wi-cuota",
        "Cambio de la cuota directa (puntos porcentuales)",
        -10,
        15,
        1,
        0,
        {-10: "-10 p. p.", 0: "0", 15: "+15 p. p."},
    ),
    (
        "wi-cancelacion",
        "Cambio de la cancelación OTA (puntos porcentuales)",
        -15,
        10,
        1,
        0,
        {-15: "-15 p. p.", 0: "0", 10: "+10 p. p."},
    ),
)
RANGOS = {x[0]: (x[2], x[3]) for x in DESLIZADORES}
# Margen del supuesto de la elasticidad (pieza «sensibilidad» del laboratorio L10): fuera de
# DESLIZADORES y de su callback; su valor inicial es sensibilidad.MARGEN, que se lee al usarla.
MARGEN_DEL_SUPUESTO = ("wi-margen", "Margen del supuesto (±)", 0.0, 1.5, 0.1)
RANGOS[MARGEN_DEL_SUPUESTO[0]] = MARGEN_DEL_SUPUESTO[2:4]
MARCAS_MARGEN = {0: "0", 0.5: "0,5", 1: "1", 1.5: "1,5"}


class EntradaNoValida(ValueError):
    pass


def acotar(i: str, v) -> float:
    """Valor de un control convertido a número y acotado a su rango (lo que llegue del
    navegador no se da por bueno). None, textos, NaN o infinitos: EntradaNoValida."""
    if v is None or isinstance(v, bool):
        raise EntradaNoValida(i)
    if isinstance(v, str):  # la caja: coma decimal y signo menos tipográfico
        v = v.strip().replace(",", ".").replace("\u2212", "-")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise EntradaNoValida(i) from None
    if not math.isfinite(x):
        raise EntradaNoValida(i)
    minimo, maximo = RANGOS[i]
    return min(maximo, max(minimo, x))


def texto_caja(x: float) -> str:
    """Valor de una caja en español: «-0,5», «20» (sin «-0»)."""
    return "0" if x == 0 else f"{x:g}".replace(".", ",")


def _deslizador(i, etiqueta, minimo, maximo, paso, valor, marcas) -> html.Div:
    # El tirador del deslizador no admite aria-label en Dash 4: el grupo lleva el nombre
    # accesible (aria-labelledby). Para escribir el valor hay una caja numérica con su propia
    # etiqueta (la caja interna del deslizador no se puede etiquetar y se desactiva).
    return html.Div(
        [
            html.Div(etiqueta, id=f"{i}-etiqueta", className="etiqueta"),
            # margen lateral: las marcas de los extremos se centran en el borde y, sin él, se
            # cortaba su signo («20 %» donde pone «-20 %»)
            html.Div(
                dcc.Slider(
                    id=i,
                    min=minimo,
                    max=maximo,
                    step=paso,
                    value=valor,
                    marks=marcas,
                    updatemode="mouseup",
                    allow_direct_input=False,
                ),
                className="deslizador-pista",
                style={"padding": "0 3rem"},
            ),
            html.Label(f"{etiqueta}: valor", htmlFor=f"{i}-caja"),
            # caja de texto (no type=number): el navegador mostraría «-0.5» con punto decimal
            dcc.Input(
                id=f"{i}-caja",
                type="text",
                inputMode="decimal",
                value=texto_caja(valor),
                debounce=True,
            ),
        ],
        role="group",
        className="deslizador",
        **{"aria-labelledby": f"{i}-etiqueta"},
    )


def datos_whatif(x) -> dict:
    """Lo que la pestaña what-if necesita del almacén (va al navegador en un dcc.Store)."""
    return {
        "actual": whatif.actuales(x),
        "base": whatif.bases(x),
        "canal": dict(getattr(x, "canal", None) or {}),
        "completo": {t.objetivo_id: t.datos_completos for t in scorecard.tarjetas(x.logro)},
    }


def _pestana_whatif(datos: dict) -> html.Div:
    return html.Div(
        [
            html.H2("¿Qué pasaría si…? (what-if)"),
            html.P(whatif.AVISO, className="aviso", role="note"),
            html.P(
                "Mueve el precio, la elasticidad, la cuota directa o la cancelación OTA: el índice "
                "de logro se recalcula con las mismas reglas de atlantida.yml que el scorecard, "
                "frente al periodo base del almacén (sin cambios, coincide con el scorecard)."
            ),
            *[_deslizador(*x) for x in DESLIZADORES],
            dcc.Store(id="wi-actuales", data=datos),
            dcc.Graph(id="grafico-whatif", config={"displaylogo": False}),
            # vista de tabla del gráfico (tabla-whatif) y valores de los KPI del escenario
            html.Div(id="tabla-whatif"),
            html.Div(id="tabla-whatif-kpis"),
            *_seccion_sensibilidad(),
        ]
    )


def _seccion_sensibilidad() -> list:
    """La sensibilidad al supuesto de la elasticidad (pieza «sensibilidad» del laboratorio L10,
    cargada al usarla). Si la pieza no se carga, la nota en su sitio y sin deslizador."""
    titulo = html.H3("¿Depende la conclusión del supuesto? (sensibilidad)")
    modulo, motivo = piezas.cargar("sensibilidad")
    margen = getattr(modulo, "MARGEN", None)
    if modulo is None or isinstance(margen, bool) or not isinstance(margen, int | float):
        return [titulo, piezas.nota("sensibilidad", motivo or "falló: no tiene MARGEN")]
    i, etiqueta, minimo, maximo, paso = MARGEN_DEL_SUPUESTO
    return [
        titulo,
        html.P(
            "El what-if repetido con elasticidades alrededor del supuesto (el supuesto ± el "
            "margen): si el RevPAR sube en todo el rango, o baja en todo el rango, la conclusión "
            "no depende del supuesto; si sube con unas y baja con otras, sí."
        ),
        _deslizador(i, etiqueta, minimo, maximo, paso, margen, MARCAS_MARGEN),
        dcc.Graph(id="grafico-sensibilidad", config={"displaylogo": False}),
        html.Div(id="tabla-sensibilidad"),
        html.P(id="wi-conclusion", **{"aria-live": "polite"}),
    ]


def _tabla_sensibilidad(b) -> html.Table:
    def pct(x) -> str:
        x = scorecard._nulo(x)
        return "sin dato" if x is None else scorecard.cifra(x, "variacion_relativa", "", True)

    return html.Table(
        [
            html.Caption("Variación del RevPAR con el rango de elasticidades, por cambio del ADR"),
            html.Thead(
                html.Tr(
                    [
                        html.Th(x, scope="col")
                        for x in ("Cambio del ADR", "Mínimo", "Supuesto central", "Máximo")
                    ]
                )
            ),
            html.Tbody(
                [
                    html.Tr(
                        [
                            html.Td(scorecard.cifra(r.delta, "variacion_relativa", "", True)),
                            html.Td(pct(r.minimo)),
                            html.Td(pct(r.central)),
                            html.Td(pct(r.maximo)),
                        ]
                    )
                    for r in b.itertuples()
                ]
            ),
        ],
        className="tabla-accesible",
    )


def sensibilidad_whatif(paleta: dict, datos, adr, elasticidad, cuota, cancelacion, margen):
    """Figura, tabla y conclusión de la sensibilidad (pieza del laboratorio L10). Sin la pieza, o
    si falla, una figura vacía y la nota; nunca un aviso (role="alert") ni una traza."""
    vacio = go.Figure()
    s, motivo = piezas.cargar("sensibilidad")
    if s is None:
        return vacio, html.Div(), piezas.nota("sensibilidad", motivo)
    if not datos or not isinstance(datos, dict) or not datos.get("actual"):
        return vacio, html.Div(), "Sin datos del año evaluado: ejecuta make pipeline."
    try:
        e = whatif.Escenario(
            acotar("wi-adr", adr) / 100,
            acotar("wi-elasticidad", elasticidad),
            acotar("wi-cuota", cuota) / 100,
            acotar("wi-cancelacion", cancelacion) / 100,
        )
        m = acotar(MARGEN_DEL_SUPUESTO[0], margen)
        actuales = _numeros(datos["actual"])
    except EntradaNoValida:
        return vacio, html.Div(), "Algún valor no es un número: usa los deslizadores."
    deltas = getattr(s, "DELTAS_ADR", None)
    try:
        # El cambio elegido en la caja puede no ser un entero (5,5 %): la banda lo incluye tal
        # cual, para que la conclusión sea la de ese cambio.
        deltas = sorted({*deltas, e.delta_adr})
    except TypeError:
        deltas = None
    elasticidades, motivo = piezas.llamar("sensibilidad", "rejilla", e.elasticidad, m)
    if not motivo and deltas is None:
        motivo = "falló: no tiene DELTAS_ADR"
    if not motivo:
        proyectar, motivo = piezas.llamar("sensibilidad", "variacion", actuales, e)
    if not motivo:
        b, motivo = piezas.llamar(
            "sensibilidad", "banda", proyectar, e.elasticidad, elasticidades, deltas
        )
    if not motivo and len(getattr(b, "index", ())) != len(deltas):
        # una banda sin sus filas es la pieza, no un «sin dato» del RevPAR
        motivo = "falló: la banda no da una fila por cambio del ADR"
    if not motivo:
        c, motivo = piezas.llamar("sensibilidad", "conclusion", b, e.delta_adr)
    if not motivo:
        fig, motivo = piezas.llamar(
            "sensibilidad", "figura_sensibilidad", b, c, e.delta_adr, paleta
        )
    if not motivo:
        texto, motivo = piezas.llamar("sensibilidad", "texto_conclusion", c, elasticidades)
    if not motivo and not (isinstance(fig, go.Figure) and isinstance(texto, str)):
        motivo = "falló: no devuelve una figura y un texto"
    if not motivo:
        try:
            tabla = _tabla_sensibilidad(b)
        except Exception as ex:  # noqa: BLE001 - una banda con otra forma no tumba la app
            motivo = f"falló: {type(ex).__name__}"
    if motivo:
        return vacio, html.Div(), piezas.nota("sensibilidad", motivo)
    return fig, tabla, texto


def _tabla(titulo, cabecera, filas, estilos=None) -> html.Table:
    estilos = estilos or [None] * len(filas)
    return html.Table(
        [
            html.Caption(titulo),
            html.Thead(html.Tr([html.Th(x, scope="col") for x in cabecera])),
            html.Tbody(
                [
                    html.Tr([html.Td(c) for c in fila[:-1]] + [html.Td(fila[-1], style=e)])
                    for fila, e in zip(filas, estilos, strict=True)
                ]
            ),
        ],
        className="tabla-accesible",
    )


def _kpis_escenario(d) -> list[str]:
    vistos: list[str] = []
    for o in d.objetivos:
        for c in o.criterios:
            if c.kpi not in vistos:
                vistos.append(c.kpi)
    return vistos


def _numeros(m) -> dict:
    """Diccionario {clave: número o None} del navegador; cualquier otra cosa, EntradaNoValida."""
    if not isinstance(m, dict):
        raise EntradaNoValida("datos")
    out = {}
    for k, v in m.items():
        if v is None:
            out[str(k)] = None
        elif isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
            raise EntradaNoValida("datos")
        else:
            out[str(k)] = float(v)
    return out


def _sin_escenario(texto: str):
    return go.Figure(), html.P(texto, role="alert"), html.Div()


def escenario_whatif(d, paleta: dict, datos, adr, elasticidad, cuota, cancelacion):
    """Figura, tabla de objetivos y tabla de KPI de un escenario (deslizadores en % y p. p.).
    Nunca falla por lo que mande el navegador: valores fuera de rango se acotan y los no
    numéricos dan un aviso."""
    if not datos or not isinstance(datos, dict) or not datos.get("actual"):
        return _sin_escenario(
            "Sin datos del año evaluado: ejecuta make pipeline y recarga la página."
        )
    try:
        e = whatif.Escenario(
            acotar("wi-adr", adr) / 100,
            acotar("wi-elasticidad", elasticidad),
            acotar("wi-cuota", cuota) / 100,
            acotar("wi-cancelacion", cancelacion) / 100,
        )
    except EntradaNoValida:
        return _sin_escenario(
            "Algún valor del escenario no es un número: usa los deslizadores o escribe una cifra."
        )
    try:
        actuales = _numeros(datos["actual"])
        base = {str(o): _numeros(b) for o, b in (datos.get("base") or {}).items()}
        completo = datos.get("completo") or {}
        if not isinstance(completo, dict):
            raise EntradaNoValida("datos")
        canal = _numeros(datos.get("canal") or {})
        res = whatif.evaluar(d, actuales, e, base, canal)
        proyectado = whatif.proyectar(actuales, e, canal)
    except (EntradaNoValida, ValueError, TypeError, ZeroDivisionError, AttributeError):
        return _sin_escenario("Los datos del escenario no son válidos: recarga la página.")
    enunciados = {o.id: o.enunciado for o in d.objetivos}
    ts = [
        scorecard.Tarjeta(
            r.objetivo,
            enunciados.get(r.objetivo, ""),
            r.indice,
            r.semaforo,
            TEXTO_SEMAFORO[r.semaforo],
            r.guardarrailes_ok,
            r.logrado,
            ", ".join(r.kpis_sin_dato),
            completo.get(r.objetivo) is not False,
            ", ".join(scorecard._nombre(k) for k in r.kpis_sin_dato),
        )
        for r in res
    ]
    fig = scorecard.figura_indices(ts, paleta)
    fig.update_layout(title={"text": "Índice de logro en el escenario (modelo simple)"})
    colores = colores_semaforo(paleta)
    tabla = _tabla(
        "Índice de logro y semáforo por objetivo en el escenario",
        ("Objetivo", "Índice", "Guardarraíles", "Sin dato", "Estado", "Semáforo"),
        [
            [
                t.objetivo_id,
                scorecard._indice_es(t.indice),
                scorecard._guardarrailes(t).removeprefix("Guardarraíles: "),
                t.sin_dato or "—",
                scorecard._estado(t),
                t.texto,
            ]
            for t in ts
        ],
        [{"borderLeft": f"6px solid {colores[t.semaforo]}"} for t in ts],
    )
    unidades, decimales = scorecard.unidades_kpi(), scorecard.decimales_kpis()
    kpis = _tabla(
        "Valor de cada KPI medido y en el escenario",
        ("KPI", "Medido", "Escenario"),
        [
            [
                scorecard._nombre(k),
                scorecard.cifra(
                    actuales.get(k), "umbral", unidades.get(k, ""), False, decimales.get(k)
                ),
                scorecard.cifra(
                    proyectado.get(k), "umbral", unidades.get(k, ""), False, decimales.get(k)
                ),
            ]
            for k in _kpis_escenario(d)
        ],
    )
    return fig, tabla, kpis


def _sincronizar(i: str):
    """Deslizador y caja numérica muestran el mismo valor, acotado al rango del deslizador."""

    def sincronizar(deslizador, caja):
        v = caja if dash.ctx.triggered_id == f"{i}-caja" else deslizador
        try:
            x = acotar(i, v)
        except EntradaNoValida:
            return dash.no_update, dash.no_update
        return x, texto_caja(x)

    sincronizar.__name__ = f"sincronizar_{i.replace('-', '_')}"
    return sincronizar


PESTANAS = (("Scorecard", "scorecard"), ("What-if", "whatif"), ("Informe", "informe"))


def _pestanas(contenido: dict) -> html.Div:
    # Las pestañas de Dash 4.4 no llevan role="tab": cada una tiene id y texto únicos
    # (capturas.py hace clic por el texto).
    return html.Div(
        [
            html.H1(TITULO),
            dcc.Tabs(
                id="pestanas",
                value="scorecard",
                children=[
                    dcc.Tab(label=t, value=v, id=f"pestana-{v}", children=contenido[v])
                    for t, v in PESTANAS
                ],
            ),
        ]
    )


def _aviso(texto: str) -> html.Div:
    """Sin almacén, sin marts o sin paleta: las tres pestañas, cada una con la nota que dice qué
    hacer (role="note", como las de las piezas; la clase aviso-datos la buscan la prueba de humo
    y capturas.py)."""
    return _pestanas({v: html.P(texto, className="aviso-datos", role="note") for _, v in PESTANAS})


def crear_app(cargar=datos_mod.cargar) -> dash.Dash:
    d = cargar_definicion()
    app = dash.Dash(
        __name__,
        title="Atlántida — dirección",
        index_string=INDICE,
        suppress_callback_exceptions=True,
    )

    def disposicion():
        try:
            paleta = cargar_paleta()
            x = cargar()
        except (datos_mod.DatosNoDisponibles, PaletaNoDisponible) as e:
            return _aviso(str(e))
        return _pestanas(
            {
                "scorecard": scorecard.layout(x, paleta),
                "whatif": _pestana_whatif(datos_whatif(x)),
                "informe": informe.layout(d, x),
            }
        )

    app.layout = disposicion

    @app.callback(
        Output("grafico-whatif", "figure"),
        Output("tabla-whatif", "children"),
        Output("tabla-whatif-kpis", "children"),
        Input("wi-actuales", "data"),
        Input("wi-adr", "value"),
        Input("wi-elasticidad", "value"),
        Input("wi-cuota", "value"),
        Input("wi-cancelacion", "value"),
    )
    def actualizar_whatif(datos, adr, elasticidad, cuota, cancelacion):
        try:
            paleta = cargar_paleta()
        except PaletaNoDisponible as e:
            return _sin_escenario(str(e))
        return escenario_whatif(d, paleta, datos, adr, elasticidad, cuota, cancelacion)

    # Sensibilidad (laboratorio L10): su propio callback, con sus propias salidas.
    @app.callback(
        Output("grafico-sensibilidad", "figure"),
        Output("tabla-sensibilidad", "children"),
        Output("wi-conclusion", "children"),
        Input("wi-actuales", "data"),
        Input("wi-adr", "value"),
        Input("wi-elasticidad", "value"),
        Input("wi-cuota", "value"),
        Input("wi-cancelacion", "value"),
        Input(MARGEN_DEL_SUPUESTO[0], "value"),
    )
    def actualizar_sensibilidad(datos, adr, elasticidad, cuota, cancelacion, margen):
        try:
            paleta = cargar_paleta()
        except PaletaNoDisponible as e:
            return go.Figure(), html.Div(), str(e)
        return sensibilidad_whatif(paleta, datos, adr, elasticidad, cuota, cancelacion, margen)

    for i in [x[0] for x in DESLIZADORES] + [MARGEN_DEL_SUPUESTO[0]]:
        app.callback(
            Output(i, "value"),
            Output(f"{i}-caja", "value"),
            Input(i, "value"),
            Input(f"{i}-caja", "value"),
            prevent_initial_call=True,
        )(_sincronizar(i))

    return app


app = crear_app()
server = app.server
