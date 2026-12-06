"""Tu cuadro de mando en Dash (make app, opcional): una aplicación de tres pestañas con lo que dan
tus piezas sobre tus datos, como la de la parte guiada:

- Scorecard: tu bala (figura_bala) y su vista de tabla;
- What-if: la banda de la sensibilidad de tu what-if y su conclusión para una subida y una
  bajada del 10 % de tu palanca;
- Informe: el borrador del informe para la dirección, con tus cautelas.

Escucha solo en tu equipo (127.0.0.1), en el puerto de «app» de l10.yml (8051 por omisión) o en
el de make app PUERTO=…; nunca en los de la plataforma (3000, 8050 y 8088). Una pieza sin
completar o que falla no tumba la aplicación: su pestaña lo dice en una nota. Ctrl+C la para."""

from __future__ import annotations

import argparse
import socket
import sys
from collections.abc import Callable
from pathlib import Path

from comun import (
    KIT,
    L10_YML,
    PALETA,
    PUERTOS_RESERVADOS,
    Conexion,
    HuecoSinCompletar,
    Problema,
    asegurar_ruta,
    leer_l10,
    llamar_pieza,
    nombres_kpi,
    sin_secretos,
    unidades_kpi,
)

HOST = "127.0.0.1"  # solo tu equipo: nunca todas las interfaces de red
PESTANAS = (("scorecard", "Scorecard"), ("whatif", "What-if"), ("informe", "Informe"))


def nota(texto: str):
    """La nota que ocupa el sitio de lo que no se puede mostrar (role="note", sin traza)."""
    from dash import html

    return html.P(sin_secretos(texto), className="pieza-pendiente", role="note")


def tabla(titulo: str, cabeceras, filas):
    from dash import html

    return html.Table(
        [
            html.Caption(titulo),
            html.Thead(html.Tr([html.Th(c) for c in cabeceras])),
            html.Tbody([html.Tr([html.Td(c) for c in f]) for f in filas]),
        ]
    )


def _pestana(parte: str, construir: Callable[[], list]) -> list:
    try:
        return construir()
    except HuecoSinCompletar as exc:
        return [nota(f"La pieza {parte} {exc}: completa piezas.py y comprueba con make comprobar")]
    except Problema as exc:
        return [nota(f"La pieza {parte} no se puede mostrar: {exc}")]
    except Exception as exc:  # noqa: BLE001 - una pieza rota no tumba la aplicación
        return [nota(f"La pieza {parte} falla ({type(exc).__name__}): make comprobar dice dónde")]


def contenido(l10, abrir: Callable) -> dict[str, list]:
    """Los hijos de cada pestaña, con tus piezas sobre tus datos (o una nota)."""
    import bala_kit
    import informe_kit
    import logro_kit
    import sensibilidad_kit
    from dash import dcc, html

    cache: dict = {}

    def datos():
        if "d" not in cache:
            if not l10.datos:
                raise Problema(
                    "l10.yml no tiene aún definicion, semaforo y valores: make comprobar"
                )
            cache["d"] = logro_kit.datos(l10, abrir)
        return cache["d"]

    def scorecard():
        d = datos()
        nombres, unidades = nombres_kpi(d.definicion), unidades_kpi(d.definicion)
        filas = llamar_pieza("bala", "filas_bala", d.criterios, l10.semaforo, nombres, unidades)
        fig = llamar_pieza("bala", "figura_bala", filas, PALETA)
        return [dcc.Graph(id="grafico-bala", figure=fig), tabla(*bala_kit.vista_de_tabla(filas))]

    def whatif():
        if l10.sin_whatif:
            return [nota("Tu proyecto no tiene una palanca para el what-if (whatif: null): lo "
                         "justificas en tu nota")]  # fmt: skip
        w = l10.whatif
        if w is None:
            raise Problema("l10.yml no tiene aún su whatif: make comprobar")
        columnas, filas = sensibilidad_kit.ejecutar(abrir(), w.sql)
        palanca, resultado = sensibilidad_kit.whatif_de(columnas, filas, w.donde_sql)
        f = sensibilidad_kit.variacion(palanca, resultado)
        elasticidades = sensibilidad_kit.rejilla(w.supuesto, w.margen)
        b = llamar_pieza("sensibilidad", "banda", f, w.supuesto, elasticidades,
                         sensibilidad_kit.DELTAS)  # fmt: skip
        frases = []
        for d in (sensibilidad_kit.DELTA_CONCLUSION, -sensibilidad_kit.DELTA_CONCLUSION):
            c = llamar_pieza("sensibilidad", "conclusion", b, d)
            frases.append(html.P(sensibilidad_kit.texto_conclusion(c, elasticidades, w.palanca,
                                                                   w.resultado, d)))  # fmt: skip
        fig = sensibilidad_kit.figura(b, w.palanca, w.resultado)
        return [*frases, dcc.Graph(id="grafico-sensibilidad", figure=fig),
                tabla(*sensibilidad_kit.vista_de_tabla(b))]  # fmt: skip

    def informe():
        d = datos()
        ts = logro_kit.tarjetas(d.definicion, d.criterios, l10.semaforo)
        p = llamar_pieza("informe", "cautelas", ts, d.criterios, nombres_kpi(d.definicion))
        return [dcc.Markdown(informe_kit.informe_md(ts, d.criterios, d.definicion, p,
                                                    not l10.sin_whatif))]  # fmt: skip

    return {
        "scorecard": _pestana("bala", scorecard),
        "whatif": _pestana("sensibilidad", whatif),
        "informe": _pestana("informe", informe),
    }


def crear_app(hijos: dict[str, list]):
    """La aplicación Dash con sus tres pestañas (sin servidor: app.run la sirve)."""
    from dash import Dash, dcc, html

    app = Dash(__name__, title="Cuadro de mando de tu proyecto", serve_locally=True)
    app.layout = html.Div(
        [
            html.H1("Cuadro de mando de tu proyecto"),
            dcc.Tabs(
                id="pestanas",
                value=PESTANAS[0][0],
                children=[
                    dcc.Tab(label=titulo, value=clave, children=hijos.get(clave, []))
                    for clave, titulo in PESTANAS
                ],
            ),
        ]
    )
    return app


def puerto_libre(puerto: int) -> bool:
    """Si se puede escuchar en HOST:puerto (nadie lo usa)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, puerto))
        except OSError:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l10", type=Path, default=KIT / L10_YML)
    ap.add_argument("--puerto", type=int, default=None, help="por omisión, el de l10.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta: solo las notas")
    ap.add_argument("--sin-servidor", action="store_true", help="construye la aplicación y sale")
    args = ap.parse_args(argv)
    asegurar_ruta()
    l10, problemas = leer_l10(args.l10)
    if l10 is None:
        for p in problemas:
            print(p)
        print("app: arregla l10.yml (make comprobar dice qué)")
        return 1
    puerto = args.puerto or l10.puerto
    if puerto in PUERTOS_RESERVADOS:
        print(f"FALLO app: el puerto {puerto} es el de {PUERTOS_RESERVADOS[puerto]} en la "
              "plataforma: usa otro, como make app PUERTO=8051")  # fmt: skip
        return 1
    if not 1024 < puerto < 65536:
        print(f"FALLO app: el puerto {puerto} no vale: uno entre 1025 y 65535, como 8051")
        return 1
    if not puerto_libre(puerto):
        print(f"FALLO app: el puerto {puerto} está ocupado (otra aplicación escucha en él, quizá "
              f"otro make app): ciérrala o elige otro, make app PUERTO={puerto + 1}")  # fmt: skip
        return 1
    abrir = Conexion() if not args.sin_base else _sin_base
    try:
        app = crear_app(contenido(l10, abrir))
    finally:
        if isinstance(abrir, Conexion):
            abrir.cerrar()
    if args.sin_servidor:
        print("OK app: la aplicación se construye con sus tres pestañas")
        return 0
    print(f"OK app: tu cuadro de mando en http://{HOST}:{puerto} (Ctrl+C para pararlo)")
    app.run(host=HOST, port=puerto, debug=False)
    return 0


def _sin_base():
    raise Problema("sin tu base (--sin-base)")


if __name__ == "__main__":
    sys.exit(main())
