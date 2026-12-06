"""El informe para la dirección de tu proyecto (make informe): tu pieza «informe» (cautelas de
piezas.py) con sus pruebas de pruebas_piezas.py y, después, con tus datos, las reglas del
párrafo «Lo que no se puede afirmar todavía» (capítulo 19):

- el título y, al final, la frase de las causas y la del supuesto;
- cada objetivo provisional, nombrado; cada KPI sin dato, con su nombre legible;
- cada objetivo con sus principales cumplidos y algún guardarraíl incumplido, nombrado con esos
  guardarraíles (no es un logro);
- ninguna expresión que atribuya causas, y siempre el mismo texto con los mismos datos.

Escribe salida/informe.md: el resumen, un párrafo por objetivo y tus cautelas. Es el borrador del
informe para la dirección de tu nota (con la idea principal en una frase). Los mensajes dicen la
regla que falla, nunca el texto ni un valor."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable

from comun import (
    CONSTANTES_PIEZAS,
    Conexion,
    HuecoSinCompletar,
    Parrafo,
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
    numero_es,
    orden_objetivo,
    sin_traza,
    unidades_kpi,
)

PARTE = "informe"
MD = "informe.md"
# Las de la plantilla de piezas.py: el kit juzga con estas, no con las de tu piezas.py.
TITULO, FRASE_CAUSAS, FRASE_SUPUESTO, VOCABULARIO_CAUSAL = (
    CONSTANTES_PIEZAS[PARTE][c]
    for c in ("TITULO", "FRASE_CAUSAS", "FRASE_SUPUESTO", "VOCABULARIO_CAUSAL")
)


def causales(texto: str) -> list[str]:
    """Las expresiones de VOCABULARIO_CAUSAL del texto (sin mayúsculas, con límites de
    palabra)."""
    return [
        v for v in VOCABULARIO_CAUSAL if re.search(rf"\b{re.escape(v)}\b", texto, re.IGNORECASE)
    ]


def con_guardarrail_incumplido(criterios) -> dict[str, list[str]]:
    """Objetivo → sus guardarraíles incumplidos, si todos sus principales se cumplen."""
    anual = criterios[(criterios["ambito"] == "CADENA") & (criterios["evaluacion"] == "anual")]
    salida = {}
    for oid in sorted(dict.fromkeys(anual["objetivo_id"]), key=orden_objetivo):
        filas = anual[anual["objetivo_id"] == oid].sort_values("orden").to_dict("records")
        principales = [_nulo(r["cumple"]) for r in filas if r["papel"] == "principal"]
        rotos = [r["kpi"] for r in filas
                 if r["papel"] == "guardarrail" and _nulo(r["cumple"]) is False]  # fmt: skip
        if principales and all(c is True for c in principales) and rotos:
            salida[oid] = rotos
    return salida


def sin_frase_del_supuesto(texto: str) -> str:
    """El texto sin FRASE_SUPUESTO al final: sin what-if (whatif: null), esa frase hablaría de
    uno que no existe."""
    return texto.rstrip().removesuffix(FRASE_SUPUESTO).rstrip()


def reglas(p, ts, criterios, nombres, con_whatif: bool = True) -> list[str]:
    """Lo que falla en el párrafo de cautelas con tus datos (vacío si nada): la regla y, si
    acaso, el objetivo o el KPI, nunca el texto. Sin what-if (con_whatif False), FRASE_SUPUESTO
    no hace falta: basta con que acabe con FRASE_CAUSAS (o con las dos, como en la guiada)."""
    if not isinstance(p, Parrafo):
        return ["cautelas devuelve un Parrafo (comun.Parrafo)"]
    problemas = []
    if p.titulo != TITULO:
        problemas.append("el título es TITULO")
    texto = p.texto or ""
    if not con_whatif:
        if not sin_frase_del_supuesto(texto).endswith(FRASE_CAUSAS):
            problemas.append("acaba con FRASE_CAUSAS (sin what-if, FRASE_SUPUESTO no hace falta)")
    elif not (texto.rstrip().endswith(FRASE_SUPUESTO) and FRASE_CAUSAS in texto
              and texto.index(FRASE_CAUSAS) < texto.rindex(FRASE_SUPUESTO)):  # fmt: skip
        problemas.append("acaba con FRASE_CAUSAS y FRASE_SUPUESTO, en ese orden")
    for t in ts:
        if not t.datos_completos and t.objetivo_id not in texto:
            problemas.append(f"el objetivo provisional {t.objetivo_id} no se nombra")
    sin_dato = dict.fromkeys(k.strip() for t in ts for k in t.pendiente.split(",") if k.strip())
    for k in sin_dato:
        if nombres.get(k, k) not in texto:
            problemas.append(f"el KPI sin dato {k} no se nombra con su nombre legible")
    for oid, rotos in con_guardarrail_incumplido(criterios).items():
        if oid not in texto or not all(nombres.get(k, k) in texto for k in rotos):
            problemas.append(f"el objetivo {oid} (principales cumplidos, algún guardarraíl no) no "
                             "se nombra con sus guardarraíles incumplidos")  # fmt: skip
    if causales(f"{p.titulo} {texto}"):
        problemas.append("usa una expresión de VOCABULARIO_CAUSAL (atribuye una causa)")
    if llamar_pieza(PARTE, "cautelas", ts, criterios, nombres) != p:
        problemas.append("no es determinista: con los mismos datos da otro texto")
    return problemas


def informe_md(ts, criterios, definicion, p: Parrafo, con_whatif: bool = True) -> str:
    """El borrador del informe: resumen, un párrafo por objetivo y tus cautelas (sin
    FRASE_SUPUESTO si tu proyecto no tiene what-if)."""
    nombres, unidades = nombres_kpi(definicion), unidades_kpi(definicion)
    cuenta = {s: sum(t.semaforo == s for t in ts) for s in ("verde", "ambar", "rojo", "sin_datos")}
    logrados = sum(t.logrado is True for t in ts)
    lineas = [
        "# Informe para la dirección (borrador del kit)",
        "",
        "## Resumen",
        "",
        f"{len(ts)} objetivos: {cuenta['verde']} en verde, {cuenta['ambar']} en ámbar, "
        f"{cuenta['rojo']} en rojo y {cuenta['sin_datos']} sin datos; {logrados} logrados.",
        "",
        "## Objetivos",
    ]
    for t in ts:
        indice = "sin datos" if t.indice is None else numero_es(t.indice)
        gr = {None: "sin dato", True: "se cumplen", False: "no se cumplen"}[t.guardarrailes_ok]
        lineas += ["", f"### {t.objetivo_id} · {t.enunciado}", "",
                   f"Índice de logro {indice} ({t.texto}); guardarraíles: {gr}; datos "
                   f"{'definitivos' if t.datos_completos else 'provisionales'}.", ""]  # fmt: skip
        filas = criterios[criterios["objetivo_id"] == t.objetivo_id].sort_values("orden")
        for r in filas.to_dict("records"):
            unidad = unidades.get(r["kpi"], "")
            cumple = {None: "sin dato", True: "cumple", False: "no cumple"}[_nulo(r["cumple"])]
            lineas.append(
                f"- {nombres.get(r['kpi'], r['kpi'])} ({r['papel']}): base "
                f"{cifra(r['base'], 'umbral', unidad)}, actual "
                f"{cifra(r['actual'], 'umbral', unidad)}, meta "
                f"{cifra(r['meta'], r['tipo'], unidad)}: {cumple}."
            )
    cautelas = p.texto if con_whatif else sin_frase_del_supuesto(p.texto)
    lineas += ["", f"## {p.titulo}", "", cautelas, ""]
    return "\n".join(lineas)


def comprobar(l10, con_base: bool, abrir: Callable, datos=None, escribir=False) -> list[Veredicto]:
    """Tu pieza (sus pruebas) y, con tu base, el párrafo de cautelas con tus datos (y, con
    «escribir», salida/informe.md)."""
    import logro_kit

    hallazgos = comprobar_pieza(PARTE)
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or not l10.datos:
        return hallazgos
    try:
        d = datos() if datos is not None else logro_kit.datos(l10, abrir)
        hallazgos += [_aviso(PARTE, a) for a in d.avisos]
        nombres = nombres_kpi(d.definicion)
        ts = logro_kit.tarjetas(d.definicion, d.criterios, l10.semaforo)
        p = llamar_pieza(PARTE, "cautelas", ts, d.criterios, nombres)
        problemas = sin_traza(reglas, p, ts, d.criterios, nombres, not l10.sin_whatif)
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    if problemas:
        return hallazgos + [_fallo(PARTE, f"con tus datos: {x}") for x in problemas]
    de = "tu objetivo" if len(ts) == 1 else f"tus {len(ts)} objetivos"
    hallazgos.append(_ok(PARTE, f"con tus datos: el párrafo de cautelas de {de} cumple sus "
                                "reglas"))  # fmt: skip
    if escribir:
        ruta = guardar(MD, informe_md(ts, d.criterios, d.definicion, p, not l10.sin_whatif))
        hallazgos.append(_ok(PARTE, f"escrito {ruta.parent.name}/{ruta.name}: el borrador para tu "
                                    "nota (sección «Informe para la dirección»)"))  # fmt: skip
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
