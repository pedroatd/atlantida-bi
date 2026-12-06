"""La bala de tu proyecto (make bala): tu pieza «bala» (filas_bala y figura_bala de piezas.py)
con sus pruebas de pruebas_piezas.py y, después, con tus datos:

- una fila por criterio principal de tus objetivos, en el orden de los objetivos y de sus
  criterios, con la meta y las bandas de progreso en las unidades de su KPI, coherentes con la
  regla del índice de logro (logro_kit.py);
- una subfigura por fila.

Escribe salida/scorecard.html (la bala y su vista de tabla; se abre sin red) y dice OK o FALLO
con la regla, el objetivo y el KPI que fallan, nunca un valor."""

from __future__ import annotations

import sys
from collections.abc import Callable

from comun import (
    PALETA,
    UNIDAD_LEGIBLE,
    Conexion,
    HuecoSinCompletar,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _nulo,
    _ok,
    argumentos,
    asegurar_ruta,
    cifra,
    comprobar_pieza,
    de_problema,
    estado,
    guardar,
    imprimir,
    leer_l10,
    llamar_pieza,
    nombres_kpi,
    orden_objetivo,
    pagina_html,
    sin_traza,
    tabla_html,
    unidades_kpi,
)

PARTE = "bala"
TOLERANCIA = 1e-6
HTML = "scorecard.html"


def _cerca(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= TOLERANCIA * max(1.0, abs(a), abs(b))


def _meta_kpi(c) -> float | None:
    base, meta = _nulo(c["base"]), _nulo(c["meta"])
    if base is None or meta is None or bool(c["base_cero"]):
        return None
    if c["tipo"] == "variacion_relativa":
        return base * (1 + meta)
    if c["tipo"] == "variacion_absoluta":
        return base + meta
    return meta


def _progresa(c, meta_kpi: float) -> bool:
    """Si la meta está por delante de la base en el sentido del criterio (si no, el progreso
    desde la base no está definido y no hay tramos)."""
    base = _nulo(c["base"])
    return meta_kpi > base if c["sentido"] == "al_menos" else meta_kpi < base


def reglas(filas, criterios, semaforo: dict) -> list[str]:
    """Lo que falla en las filas de tu bala con tus datos (vacío si nada): la regla, el objetivo
    y el KPI, nunca un valor."""
    from piezas import FilaBala, valor_en_progreso

    principales = criterios[
        (criterios["papel"] == "principal")
        & (criterios["ambito"] == "CADENA")
        & (criterios["evaluacion"] == "anual")
    ].to_dict("records")
    principales.sort(key=lambda c: (orden_objetivo(c["objetivo_id"]), c["orden"]))
    if not isinstance(filas, list) or not all(isinstance(f, FilaBala) for f in filas):
        return ["filas_bala devuelve una lista de FilaBala (comun.FilaBala)"]
    esperadas = [(c["objetivo_id"], c["kpi"]) for c in principales]
    if [(f.objetivo_id, f.kpi) for f in filas] != esperadas:
        return [f"filas_bala da {len(filas)} filas: espera una por criterio principal "
                f"({len(esperadas)}), en el orden de los objetivos y de sus criterios"]  # fmt: skip
    problemas = []
    for f, c in zip(filas, principales, strict=True):
        que = f"objetivo {f.objetivo_id}, kpi {f.kpi}"
        meta_kpi = _meta_kpi(c)
        if not _cerca(f.meta_kpi, meta_kpi):
            problemas.append(f"{que}: meta_kpi no es la meta en las unidades del KPI según su tipo")
            continue
        tramos = None
        if meta_kpi is not None and _progresa(c, meta_kpi):
            base = _nulo(c["base"])
            tramos = tuple(
                valor_en_progreso(base, meta_kpi, semaforo[k]) for k in ("ambar", "verde")
            )
        if (f.tramos is None) != (tramos is None) or (
            tramos is not None and not all(map(_cerca, f.tramos, tramos))
        ):
            problemas.append(f"{que}: los tramos (las bandas de progreso) no son los umbrales del "
                             "semáforo de l10.yml traducidos con valor_en_progreso (o sobran: la "
                             "meta no progresa desde la base)")  # fmt: skip
        if not _cerca(f.actual, _nulo(c["actual"])) or f.cumple != (
            None if _nulo(c["cumple"]) is None else bool(c["cumple"])
        ):
            problemas.append(f"{que}: actual y cumple son los del criterio")
        if f.provisional != (c["completo"] is False):
            problemas.append(f"{que}: provisional es True solo si el criterio no está completo")
    return problemas


def tabla(filas) -> str:
    """Vista de tabla de la bala, con las cifras en la unidad de cada KPI (HTML)."""
    return tabla_html(*vista_de_tabla(filas))


def vista_de_tabla(filas) -> tuple[str, tuple[str, ...], list[list[str]]]:
    """(título, cabeceras, filas) de la vista de tabla de la bala."""

    def valor(x, f) -> str:
        return "—" if x is None else cifra(x, "umbral", f.unidad)

    cuerpo = []
    for f in filas:
        ambar, verde = f.tramos or (None, None)
        cuerpo.append(
            [
                f.objetivo_id,
                f"{f.nombre} ({UNIDAD_LEGIBLE.get(f.unidad, f.unidad)})",
                ("sin dato" if f.actual is None else valor(f.actual, f))
                + (" (provisional)" if f.provisional else ""),
                valor(f.meta_kpi, f),
                valor(ambar, f),
                valor(verde, f),
                "Sin dato" if f.cumple is None else ("Cumple" if f.cumple else "No cumple"),
            ]
        )
    return (
        "Cada criterio principal frente a su meta, en las unidades de su KPI",
        (
            "Objetivo",
            "KPI",
            "Valor",
            "Meta",
            "Progreso ámbar desde",
            "Progreso verde desde",
            "¿Cumple?",
        ),
        cuerpo,
    )


def comprobar(l10, con_base: bool, abrir: Callable, datos=None, escribir=False) -> list[Veredicto]:
    """Tu pieza (sus pruebas) y, con tu base, la bala con tus datos (y, con «escribir»,
    salida/scorecard.html). «datos»: una función que da los de logro_kit.datos
    (comprobar_l10 los lee una sola vez para la bala y el informe)."""
    import logro_kit

    hallazgos = comprobar_pieza(PARTE)
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or not l10.datos:
        return hallazgos
    try:
        d = datos() if datos is not None else logro_kit.datos(l10, abrir)
        hallazgos += [_aviso(PARTE, a) for a in d.avisos]
        nombres, unidades = nombres_kpi(d.definicion), unidades_kpi(d.definicion)
        filas = llamar_pieza(PARTE, "filas_bala", d.criterios, l10.semaforo, nombres, unidades)
        problemas = sin_traza(reglas, filas, d.criterios, l10.semaforo)
        if problemas:
            return hallazgos + [_fallo(PARTE, f"con tus datos: {p}") for p in problemas]
        fig = llamar_pieza(PARTE, "figura_bala", filas, PALETA)
        ejes = [k for k in fig.to_plotly_json()["layout"] if k.startswith("xaxis")]
        if filas and len(ejes) != len(filas):
            return hallazgos + [_fallo(PARTE, f"con tus datos: figura_bala da {len(ejes)} ejes x: "
                                              f"espera uno por fila ({len(filas)})")]  # fmt: skip
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    cuantos = "1 criterio principal" if len(filas) == 1 else f"{len(filas)} criterios principales"
    incompletas = sum(f.meta_kpi is None or f.tramos is None for f in filas)
    if incompletas:  # sin base, sin dato o sin progreso: no se afirma lo que la bala no dibuja
        que = (f"{cuantos} con su bala; {incompletas} sin la meta o las bandas de progreso (sin "
               "base, o con una meta que no progresa desde ella)")  # fmt: skip
    else:
        que = (f"{cuantos} con su bala, con la meta y las bandas de progreso en las unidades de "
               "su KPI")  # fmt: skip
    hallazgos.append(_ok(PARTE, f"con tus datos: {que}"))
    if escribir:
        ruta = guardar(HTML, pagina_html("Scorecard: la bala de tu proyecto", [fig, tabla(filas)]))
        hallazgos.append(_ok(PARTE, f"escrito {ruta.parent.name}/{ruta.name} (ábrelo en tu "
                                    "navegador; no necesita red)"))  # fmt: skip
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
