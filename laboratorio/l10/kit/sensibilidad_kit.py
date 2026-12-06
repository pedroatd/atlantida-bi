"""La sensibilidad del what-if de tu proyecto (make sensibilidad): tu pieza «sensibilidad» (banda
y conclusion de piezas.py) con sus pruebas de pruebas_piezas.py y, después, con tu what-if.

El what-if del kit tiene la misma forma que el de la parte guiada: el volumen responde a la
palanca con una elasticidad constante (volumen × (1 + Δ)^ε) y el resultado es palanca × volumen.
La palanca, el resultado (sus valores actuales salen de whatif.sql), tu elasticidad supuesta y
su margen los declaras en l10.yml y los justificas en tu nota. La sensibilidad repite el what-if
para cada elasticidad del rango (tu supuesto ± el margen), para cada cambio de la palanca de −20 %
a +20 %, y dice si la conclusión (sube o baja el resultado) se mantiene en todo el rango o depende
del supuesto.

Escribe salida/sensibilidad.html (la banda y su vista de tabla; se abre sin red) y dice en tu
terminal la conclusión para una subida y una bajada del 10 % de tu palanca. Con «whatif: null»
en l10.yml, solo comprueba tu pieza y te pide que justifiques en tu nota por qué tu proyecto no
tiene una palanca."""

from __future__ import annotations

import html
import sys
import time
from collections.abc import Callable, Sequence

import plotly.graph_objects as go
from comun import (
    CONSTANTES_PIEZAS,
    KIT,
    L10_YML,
    NOTA,
    PALETA,
    Conexion,
    HuecoSinCompletar,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _ok,
    argumentos,
    asegurar_ruta,
    comprobar_pieza,
    contorno,
    de_problema,
    donde,
    ejecutar,
    estado,
    guardar,
    imprimir,
    leer_l10,
    llamar_pieza,
    numero_es,
    pagina_html,
    plantilla,
    sin_traza,
    tabla_html,
    whatif_de,
)

PARTE = "sensibilidad"
MARGEN = 0.3  # el margen de la plantilla de l10.yml (el de la parte guiada)
PASOS = 11
LIMITES = (-3.0, 0.0)  # los del deslizador de la elasticidad de la parte guiada
DELTAS = tuple(d / 100 for d in range(-20, 21))  # cambios de la palanca, en tanto por uno
DELTA_CONCLUSION = 0.10  # la conclusión que se dice: una subida y una bajada del 10 %
TIEMPO_MAX_S = 10.0  # lo más que pueden tardar banda y conclusion con tu what-if
TOLERANCIA = 1e-9
HTML = "sensibilidad.html"
_TEXTO_SIGNO = {"sube": "sube", "baja": "baja", "sin_cambio": "no cambia"}


def rejilla(
    central: float,
    margen: float = MARGEN,
    pasos: int = PASOS,
    limites: tuple[float, float] = LIMITES,
) -> list[float]:
    """pasos elasticidades equiespaciadas de central − margen a central + margen, acotadas a
    limites, sin repetidos, ordenadas y con central dentro."""
    bajo, alto = limites

    def acotar(x: float) -> float:
        return round(min(alto, max(bajo, x)), 10)

    valores = {acotar(central)}
    if pasos > 1 and margen > 0:
        paso = 2 * margen / (pasos - 1)
        valores |= {acotar(central - margen + i * paso) for i in range(pasos)}
    return sorted(valores)


def variacion(
    actual_palanca: float, actual_resultado: float
) -> Callable[[float, float], float | None]:
    """La función (cambio de la palanca, elasticidad) -> variación relativa del resultado frente a
    su valor actual: el volumen (resultado / palanca) responde con elasticidad constante y el
    resultado nuevo es palanca × volumen nuevos. None sin valores actuales positivos o si la
    palanca bajara un 100 % o más."""

    def f(delta: float, elasticidad: float) -> float | None:
        if (
            not actual_palanca
            or not actual_resultado
            or actual_palanca <= 0
            or actual_resultado <= 0
        ):
            return None
        if 1 + delta <= 0:
            return None
        volumen = actual_resultado / actual_palanca
        palanca = actual_palanca * (1 + delta)
        nuevo = palanca * volumen * (1 + delta) ** elasticidad
        return nuevo / actual_resultado - 1

    return f


def _pct(x: float) -> str:
    """La variación en %, con su signo; la que se redondea a cero, sin signo."""
    texto = numero_es(100 * x, 1)
    if texto.lstrip("-") == "0,0":
        return "0,0 %"
    return f"{'+' if x >= 0 else ''}{texto} %"


def _elasticidad(x: float) -> str:
    """Una elasticidad con dos decimales y el signo menos tipográfico."""
    return numero_es(x, 2).replace("-", "−")


def texto_conclusion(c, elasticidades: Sequence[float], palanca: str, resultado: str,
                     delta: float) -> str:  # fmt: skip
    """La conclusión en una frase, con el cambio de la palanca y el rango que la sostiene."""
    cambio = (
        f"Si {palanca} {'sube' if delta >= 0 else 'baja'} un {numero_es(100 * abs(delta), 0)} %"
    )
    if c.signo == "sin_dato" or not elasticidades:
        return f"{cambio}: sin dato, no se sabe si la conclusión depende del supuesto."
    a, b = _elasticidad(min(elasticidades)), _elasticidad(max(elasticidades))
    rango = f"{cambio}, con elasticidades entre {a} y {b}, "
    if c.signo == "depende":
        return (rango + f"{resultado} puede subir o bajar (de {_pct(c.minimo)} a "
                f"{_pct(c.maximo)}): la conclusión depende del supuesto.")  # fmt: skip
    if c.signo == "sin_cambio":
        return rango + f"{resultado} no cambia."
    extremo = c.minimo if c.signo == "sube" else c.maximo
    tolerancia = CONSTANTES_PIEZAS[PARTE]["TOLERANCIA_SIGNO"]
    matiz = " (o no cambia en un extremo del rango)" if abs(extremo) <= tolerancia else ""
    return (rango + f"{resultado} {_TEXTO_SIGNO[c.signo]}{matiz} (de {_pct(c.minimo)} a "
            f"{_pct(c.maximo)}).")  # fmt: skip


def figura(b, palanca: str, resultado: str, paleta: dict = PALETA) -> go.Figure:
    """La banda mínimo–máximo de la variación del resultado frente al cambio de la palanca, con
    la línea del supuesto central y la de 0."""
    tinta, color = contorno(paleta), paleta["categorica"][0]
    datos = b.dropna(subset=["minimo", "maximo"])
    x = [100 * d for d in datos["delta"]]
    fig = go.Figure()
    for columna, nombre, linea, relleno in (
        ("maximo", "máximo del rango", {"width": 0, "color": color}, {"showlegend": False}),
        ("minimo", "rango de elasticidades supuesto (no es un intervalo de confianza)",
         {"width": 0, "color": color}, {"fill": "tonexty", "fillcolor": color, "opacity": 0.35}),
        ("central", "supuesto central", {"width": 2, "color": tinta}, {}),
    ):  # fmt: skip
        y = [100 * v for v in datos[columna]]
        fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=linea, name=nombre, **relleno))
    fig.add_hline(y=0, line={"color": tinta, "width": 1})
    fig.update_layout(
        template=plantilla(paleta),
        title={"text": f"Variación de {resultado} con el rango de elasticidades (modelo simple)"},
        xaxis={"title": f"Cambio de {palanca} (%)"},
        yaxis={"title": f"Variación de {resultado} (%)"},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


def tabla(b) -> str:
    """Vista de tabla de la banda (HTML)."""
    return tabla_html(*vista_de_tabla(b))


def vista_de_tabla(b) -> tuple[str, tuple[str, ...], list[list[str]]]:
    """(título, cabeceras, filas) de la vista de tabla de la banda."""
    filas = [
        [_pct(r.delta)] + ["—" if v is None or v != v else _pct(v)
                           for v in (r.minimo, r.central, r.maximo)]
        for r in b.itertuples()
    ]  # fmt: skip
    return ("La banda en tabla: variación del resultado por cambio de la palanca",
            ("Cambio", "Mínimo", "Supuesto central", "Máximo"), filas)  # fmt: skip


def _signo(minimo: float, maximo: float) -> str:
    """El signo que pide la regla de conclusion, para comparar con el de tu pieza."""
    tolerancia = CONSTANTES_PIEZAS[PARTE]["TOLERANCIA_SIGNO"]  # la de la plantilla, no la tuya
    positivo, negativo = maximo > tolerancia, minimo < -tolerancia
    if positivo and negativo:
        return "depende"
    return "sube" if positivo else ("baja" if negativo else "sin_cambio")


def _distinto(a, e) -> bool:
    """Si un valor de la banda no es el esperado (un nulo, NaN o algo que no es un número
    también cuenta como distinto)."""
    if a is None or e is None or not isinstance(a, (int, float)) or a != a:
        return a is not e
    return abs(a - e) > 1e-9


def reglas(b, f: Callable, supuesto: float, elasticidades: list[float]) -> list[str]:
    """Lo que falla en la banda y la conclusión de tu what-if (vacío si nada): la regla y el
    cambio de la palanca, nunca un valor."""
    from piezas import conclusion

    if list(getattr(b, "columns", [])) != ["delta", "minimo", "central", "maximo"]:
        return ["banda devuelve un DataFrame con las columnas delta, minimo, central y maximo"]
    if len(b) != len(DELTAS) or any(
        abs(d - e) > TOLERANCIA for d, e in zip(b["delta"], DELTAS, strict=True)
    ):
        return [f"banda da {len(b)} filas: espera una por cambio de la palanca ({len(DELTAS)}), "
                "en su orden"]  # fmt: skip
    problemas = []
    for fila in b.itertuples():
        valores = [f(fila.delta, e) for e in elasticidades]
        que = f"cambio {_pct(fila.delta)}"
        esperado = (min(valores), f(fila.delta, supuesto), max(valores))
        if any(
            _distinto(a, e)
            for a, e in zip((fila.minimo, fila.central, fila.maximo), esperado, strict=True)
        ):
            problemas.append(f"{que}: minimo, central y maximo no son los del what-if en el rango")
            continue
        c = conclusion(b, fila.delta)
        if c.signo != _signo(esperado[0], esperado[2]):
            problemas.append(f"{que}: conclusion no da el signo de la regla (depende solo con "
                             "valores estrictamente positivos y negativos)")  # fmt: skip
    cero = b[b["delta"].abs() < TOLERANCIA]
    if not cero.empty and any(
        abs(v) > 1e-12 for v in cero.iloc[0][["minimo", "central", "maximo"]]
    ):
        problemas.append("sin cambios (cambio 0) la banda está en 0")
    return problemas


def comprobar(l10, con_base: bool, abrir: Callable, escribir=False) -> list[Veredicto]:
    """Tu pieza (sus pruebas) y, con tu base y tu what-if, la banda y la conclusión (y, con
    «escribir», salida/sensibilidad.html y la conclusión en tu terminal)."""
    hallazgos = comprobar_pieza(PARTE)
    if l10.sin_whatif:
        from comprobar_l10 import SUPUESTO, seccion_escrita

        aqui = donde(L10_YML, l10.lineas, "whatif")
        if seccion_escrita(KIT / NOTA, SUPUESTO):  # no se puede leer si la razón es buena
            que = ("tu nota lo explica en «Supuesto del what-if»: sin sensibilidad que comprobar; "
                   "revisa que diga por qué no hay una palanca que mueva un volumen")  # fmt: skip
        else:
            que = ("justifica en tu nota (sección «Supuesto del what-if») por qué tu proyecto no "
                   "tiene una palanca para el what-if")  # fmt: skip
        hallazgos.append(_aviso(PARTE, f"{aqui}: whatif: null: {que}"))
        return hallazgos
    w = l10.whatif
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or w is None:
        return hallazgos
    try:
        columnas, filas = ejecutar(abrir(), w.sql)
        palanca, resultado = whatif_de(columnas, filas, w.donde_sql)
        f = variacion(palanca, resultado)
        elasticidades = rejilla(w.supuesto, w.margen)
        inicio = time.monotonic()
        b = llamar_pieza(PARTE, "banda", f, w.supuesto, elasticidades, DELTAS)
        problemas = sin_traza(reglas, b, f, w.supuesto, elasticidades)
        conclusiones = {d: llamar_pieza(PARTE, "conclusion", b, d)
                        for d in (DELTA_CONCLUSION, -DELTA_CONCLUSION)}  # fmt: skip
        if time.monotonic() - inicio > TIEMPO_MAX_S:
            problemas.append(f"banda y conclusion tardan más de {numero_es(TIEMPO_MAX_S, 0)} s")
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    if problemas:
        return hallazgos + [_fallo(PARTE, f"con tu what-if: {p}") for p in problemas]
    hallazgos.append(_ok(PARTE, f"con tu what-if: la banda y la conclusión para {len(DELTAS)} "
                                f"cambios de la palanca, con {len(elasticidades)} elasticidades "
                                "del rango"))  # fmt: skip
    if (min(elasticidades) > w.supuesto - w.margen + TOLERANCIA
            or max(elasticidades) < w.supuesto + w.margen - TOLERANCIA):  # fmt: skip
        aqui = donde(L10_YML, l10.lineas, "whatif", "supuesto")
        hallazgos.append(_aviso(PARTE, f"{aqui}: tu supuesto ± el margen se sale de [−3, 0]: el "
                                       "rango se recorta a esos límites (la conclusión dice el "
                                       "rango con el que calcula)"))  # fmt: skip
    if escribir:
        frases = [texto_conclusion(c, elasticidades, w.palanca, w.resultado, d)
                  for d, c in conclusiones.items()]  # fmt: skip
        html_frases = "".join(f"<p>{html.escape(x)}</p>" for x in frases)
        ruta = guardar(HTML, pagina_html(f"Sensibilidad del what-if: {w.resultado}",
                                         [html_frases, figura(b, w.palanca, w.resultado),
                                          tabla(b)]))  # fmt: skip
        hallazgos.append(_ok(PARTE, f"escrito {ruta.parent.name}/{ruta.name} (ábrelo en tu "
                                    "navegador; no necesita red)"))  # fmt: skip
        for x in frases:
            print(f"Tu conclusión (solo en tu terminal): {x}")
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    args = argumentos(__doc__.splitlines()[0], argv)
    asegurar_ruta()
    l10, problemas = leer_l10(args.l10)
    hallazgos = [p for p in problemas if p.que in (PARTE, args.l10.name)]
    abrir = Conexion()
    try:
        if l10 is not None and not any(p.sin_completar for p in hallazgos):
            hallazgos += comprobar(l10, not args.sin_base, abrir, escribir=not args.sin_base)
        elif l10 is not None:
            hallazgos += comprobar_pieza(PARTE)
    except Problema as exc:
        hallazgos.append(de_problema(PARTE, exc))
    finally:
        abrir.cerrar()
    imprimir(list(dict.fromkeys(hallazgos)))
    print(f"{PARTE}: {estado(PARTE, hallazgos)}")
    return 1 if any(h.nivel == "FALLO" for h in hallazgos) else 0


if __name__ == "__main__":
    sys.exit(main())
