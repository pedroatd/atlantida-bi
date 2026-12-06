"""Comprobador del cuadro de mando narrativo de tu proyecto (make comprobar). Lee lo que declaras
en l10.yml y recorre las tres partes del laboratorio, con una línea por comprobación (OK, AVISO o
FALLO) que dice la parte, el fichero, la línea, la función, la prueba y la regla, nunca un valor
de tus datos ni un secreto:

1. que l10.yml es válido y no le queda ningún COMPLETA, y que tu definicion.yml no tiene nada que
   el kit del L12 rechace (si lo tiene, un AVISO con su camino);
2. bala: tu pieza (filas_bala y figura_bala de piezas.py) con sus pruebas de pruebas_piezas.py y,
   con tu base, con tus datos (make bala, bala_kit.py);
3. sensibilidad: tu pieza (banda y conclusion) con sus pruebas y, con tu base, con tu what-if
   (make sensibilidad, sensibilidad_kit.py); con «whatif: null», un AVISO para que lo justifiques
   en tu nota;
4. informe: tu pieza (cautelas) con sus pruebas y, con tu base, con tus datos (make informe,
   informe_kit.py);
5. tu nota (nota.md): sus cinco secciones y la idea principal del informe en una sola frase;
6. que no hay secretos en los ficheros del kit: dice el fichero y la línea, nunca el valor.

Al final, un resumen con una línea por parte: OK, sin completar o FALLA. Sale con 0 si nada falla.
Solo lee: ninguna orden escribe en tu base ni fuera de esta carpeta (make comprobar no escribe en
salida/; make bala, make sensibilidad y make informe sí). Con --sin-base no conecta: comprueba
l10.yml, tu definicion.yml, tus piezas con sus pruebas, la nota y los secretos."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from comun import (
    HUECO_NOTA,
    HUECOS_DE_LA_PLANTILLA,  # noqa: F401 (se importan aquí con su nombre de siempre)
    KIT,
    L10_YML,
    MINIMO_PALABRAS,
    NOTA,
    PARTES,
    SECCIONES,
    Conexion,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _ok,
    _palabras,
    _sin_codigo,
    asegurar_ruta,
    comprobar_definicion_l12,
    comprobar_secretos,
    de_problema,
    estado,
    imprimir,
    leer_l10,
    plano,
    seccion_escrita,  # noqa: F401 (sensibilidad_kit la importa de aquí)
    secciones,
)

# SECCIONES, secciones y seccion_escrita (con lo que usan) viven en comun.py:
# sensibilidad_kit pregunta por la nota sin importar este comprobador.
INFORME = "informe para la direccion"
SUPUESTO = "supuesto del what-if"
GUIADA = "atlantida (parte guiada)"
NO_APLICA = "no aplica"  # sin tildes ni mayúsculas, como los títulos
MINIMO_POR_QUE = 3  # palabras de la razón tras «No aplica»
IDEA = re.compile(r"^\W*idea principal\W*:\s*(?P<texto>.*)$")
# Dónde empieza otra frase: tras . ! ? o …, un espacio y una mayúscula (o ¿ ¡ «).
OTRA_FRASE = re.compile(r"[.!?…]\s+(?=[¿¡«\"A-ZÁÉÍÓÚÑ])")


def frases(texto: str) -> int:
    """Cuántas frases tiene un texto (las que separa un punto seguido de mayúscula)."""
    texto = " ".join(texto.split())
    return len(OTRA_FRASE.findall(texto)) + 1 if texto else 0


def _idea_principal(ruta: Path, n: int, cuerpo: list[str]) -> list[Veredicto]:
    """«Idea principal: …» en la sección del informe, una sola frase acabada en punto."""
    for i, linea in enumerate(cuerpo):
        m = IDEA.match(plano(linea))
        if not m:
            continue
        resto = linea.split(":", 1)[1]
        for siguiente in cuerpo[i + 1 :]:
            if not siguiente.strip():
                break
            resto += " " + siguiente
        resto = resto.strip().strip("*_ ").strip()
        aqui = f"{ruta.name}, línea {n + 1 + i}"
        if not resto:
            return [_fallo("nota", f"{aqui}: «Idea principal» está vacía: escríbela en una frase")]
        cuantas = frases(resto)
        if cuantas != 1 or not re.search(r"[.!?…]$", resto):
            mensaje = (f"{aqui}: «Idea principal» tiene {cuantas} frases: escribe una sola, "
                       "acabada en punto (la que la dirección debe recordar)")  # fmt: skip
            return [_fallo("nota", mensaje)]
        return []
    return [_fallo("nota", f"{ruta.name}, línea {n}: la sección «Informe para la dirección» "
                           "lleva una línea «Idea principal: …», una sola frase")]  # fmt: skip


def _no_aplica(cuerpo: list[str]) -> bool:
    """La sección de la parte guiada empieza por «No aplica» (sin la plataforma de Atlántida)."""
    return plano(" ".join(cuerpo)).strip().strip("*_ ").startswith(NO_APLICA)


def comprobar_nota(ruta: Path) -> list[Veredicto]:
    """Las cinco secciones de la nota, con su título, sin «<…>», con algo escrito y con la idea
    principal del informe en una sola frase. La de la parte guiada puede decir solo «No aplica»
    (y por qué), si haces la transferencia sin la plataforma de Atlántida."""
    if not ruta.is_file():
        return [_fallo("nota", f"no encuentro {ruta.name}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    titulos = secciones(texto)
    hallazgos = []
    # Un «<…>» puede ocupar varias líneas: cuenta la línea donde empieza.
    huecos = [texto.count("\n", 0, m.start()) + 1 for m in HUECO_NOTA.finditer(_sin_codigo(texto))]
    if huecos:
        hallazgos.append(
            Veredicto(
                "FALLO",
                "nota",
                f"sin completar: {ruta.name}, línea {huecos[0]}: quedan "
                f"{len(huecos)} huecos «<…>» de la plantilla: cambia cada uno por tu texto, sin "
                "los «<» y «>»",
                sin_completar=True,
            )  # fmt: skip
        )
    for seccion, que in SECCIONES.items():
        if seccion not in titulos:
            hallazgos.append(_fallo("nota", f"{ruta.name}: falta la sección «{que}» (un título "
                                            "## como el de la plantilla)"))  # fmt: skip
            continue
        n, cuerpo = titulos[seccion]
        palabras = _palabras(cuerpo)
        if seccion == GUIADA and _no_aplica(cuerpo):
            if palabras < len(NO_APLICA.split()) + MINIMO_POR_QUE:
                hallazgos.append(_fallo("nota", f"{ruta.name}, línea {n}: la sección «{que}» "
                                                "dice «No aplica» sin decir por qué: añade la "
                                                "razón en una frase"))  # fmt: skip
            continue
        if palabras < MINIMO_PALABRAS and not huecos:
            hallazgos.append(_fallo("nota", f"{ruta.name}, línea {n}: la sección «{que}» tiene "
                                            f"{palabras} palabras: escríbela"))  # fmt: skip
        if seccion == INFORME and not huecos:
            hallazgos += _idea_principal(ruta, n, cuerpo)
    if not hallazgos:
        hallazgos.append(_ok("nota", f"{ruta.name} tiene sus {len(SECCIONES)} secciones y la idea "
                                     "principal en una frase"))  # fmt: skip
    return hallazgos


def comprobar(ruta_l10: Path, con_base: bool) -> list[Veredicto]:
    """Todas las comprobaciones, en orden. Una sola conexión de solo lectura, abierta solo si
    alguna parte la necesita, y tus datos leídos una sola vez para la bala y el informe."""
    import bala_kit
    import informe_kit
    import logro_kit
    import sensibilidad_kit

    hallazgos: list[Veredicto] = []
    l10, problemas = leer_l10(ruta_l10)
    if l10 is not None and not problemas:
        hallazgos.append(_ok(ruta_l10.name, "declarado, sin ningún COMPLETA"))
    hallazgos += problemas
    tras_l10 = len(hallazgos)
    abrir = Conexion()
    memoria: dict = {}

    def datos():
        if "error" in memoria:
            raise memoria["error"]
        if "d" not in memoria:
            try:
                memoria["d"] = logro_kit.datos(l10, abrir)
            except Problema as exc:
                memoria["error"] = exc
                raise
        return memoria["d"]

    try:
        if l10 is not None:
            hallazgos += bala_kit.comprobar(l10, con_base, abrir, datos=datos)
            hallazgos += sensibilidad_kit.comprobar(l10, con_base, abrir)
            hallazgos += informe_kit.comprobar(l10, con_base, abrir, datos=datos)
        else:
            from comun import comprobar_pieza

            for parte in PARTES:
                hallazgos += comprobar_pieza(parte)
    finally:
        abrir.cerrar()
    if l10 is not None and l10.definicion is not None:
        # Una vez, tras l10.yml: lo que el kit del L12 rechazaría (AVISO); si no se lee, su
        # FALLO, salvo que ya lo dé una parte (bala o informe, con tu base).
        ya = [h.mensaje for h in hallazgos if h.nivel == "FALLO"]
        hallazgos[tras_l10:tras_l10] = [
            v for v in comprobar_definicion_l12(l10.definicion, l10.definicion_relativa)
            if not (v.nivel == "FALLO" and any(v.mensaje in m for m in ya))
        ]  # fmt: skip
    hallazgos += comprobar_nota(KIT / NOTA)
    hallazgos += comprobar_secretos(KIT)
    if not con_base:
        hallazgos.append(_aviso("base", "sin tu base (--sin-base): tus piezas con sus pruebas, sin "
                                        "tus datos"))  # fmt: skip
    return list(dict.fromkeys(hallazgos))


QUE_ES = {"bala": "tu bala", "sensibilidad": "tu sensibilidad", "informe": "tu informe",
          "nota": "tu nota"}  # fmt: skip


def _enumerar(cosas: list[str]) -> str:
    return cosas[0] if len(cosas) == 1 else f"{', '.join(cosas[:-1])} y {cosas[-1]}"


def linea_final(estados: dict[str, str]) -> str:
    """El OK final sin fallos: lo que está en OK se da por listo; lo demás, con su estado."""
    listas = [QUE_ES[p] for p, e in estados.items() if e == "OK"]
    otras = [f"{p}, {e}" for p, e in estados.items() if e != "OK"]
    if not listas:
        linea = "OK l10: nada falla"
    elif len(listas) == 1:
        genero = "lista" if listas[0] in ("tu nota", "tu bala") else "listo"
        linea = f"OK l10: {listas[0]} está {genero}"
    else:
        linea = f"OK l10: {_enumerar(listas)} están listos"
    return linea + (f"; {'; '.join(otras)}" if otras else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l10", type=Path, default=KIT / L10_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta (no lee tus datos)")
    args = ap.parse_args(argv)
    asegurar_ruta()
    try:
        hallazgos = comprobar(args.l10, not args.sin_base)
    except Problema as exc:
        hallazgos = [de_problema("kits", exc)]
    imprimir(hallazgos)
    print("Resumen:")
    estados = {p: estado(p, hallazgos) for p in (*PARTES, "nota")}
    for parte, e in estados.items():
        print(f"  {parte:<12} {e}")
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    huecos = sum(h.nivel == "FALLO" and h.sin_completar for h in hallazgos)
    if fallos and fallos == huecos:  # todo es «sin completar»: aún no falla nada
        print(f"FALLO l10: {huecos} huecos por completar")
        return 1
    if fallos:
        print(f"FALLO l10: {fallos} comprobaciones fallan")
        return 1
    if args.sin_base:
        print("OK l10: nada falla en lo que se comprueba sin la base (tus piezas con sus pruebas, "
              "l10.yml y tu nota)")  # fmt: skip
        return 0
    print(linea_final(estados))
    return 0


if __name__ == "__main__":
    sys.exit(main())
