"""Comprobador del cierre del ciclo de tu proyecto (make comprobar). Lee lo que declaras en l11.yml
y recorre las tres partes del laboratorio, con una línea por comprobación (OK, AVISO o FALLO) que
dice la parte, el fichero, la línea, la función, la prueba y la regla, nunca un valor de tus datos
ni un secreto:

1. que l11.yml es válido y no le queda ningún COMPLETA, y que tu definicion.yml no tiene nada que
   el kit del L12 rechace (si lo tiene, un AVISO con su camino);
2. alerta: tu pieza (historial y fatiga de piezas.py) con sus pruebas de pruebas_piezas.py y, con
   tu base, tu regla en cada mes cerrado (make alerta, alerta_kit.py);
3. accion: tu pieza (planificar) con sus pruebas y, con tu base, el plan del lote de ejercicio,
   juzgado por la guarda del kit (make accion, accion_kit.py), siempre simulado;
4. impacto: tu pieza (estimar y solapes) con sus pruebas y, con tu base, la medida de tu acción
   con sus placebos (make impacto, impacto_kit.py);
5. tu nota (nota.md): sus cinco secciones y, en «Impacto», los solapes escritos;
6. que no hay secretos en los ficheros del kit: dice el fichero y la línea, nunca el valor.

Al final, un resumen con una línea por parte: OK, sin completar o FALLA. Sale con 0 si nada falla.
Solo lee: ninguna orden escribe en tu base ni fuera de esta carpeta (make comprobar no escribe en
salida/ ni en tu destino de prácticas; make alerta, make accion ESCRIBIR=1 y make impacto sí). Con
--sin-base no conecta: comprueba l11.yml, tu definicion.yml, tus piezas con sus pruebas, la nota
y los secretos."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from comun import (
    KIT,
    L11_YML,
    NOTA,
    PARTES,
    Conexion,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _ok,
    asegurar_ruta,
    comprobar_definicion_l12,
    comprobar_pieza,
    comprobar_secretos,
    de_problema,
    estado,
    imprimir,
    leer_l11,
    plano,
)

SECCIONES = {  # título (sin tildes ni mayúsculas) → qué es
    "regla y fatiga": "tu regla y su fatiga: el margen con el coste de cada error y lo que dice "
                      "su historial",
    "accion y reversion": "qué escribe tu acción, por qué es idempotente y qué deshace revertir y "
                          "qué no",
    "impacto": "el método, las ventanas, la tendencia previa, los placebos, los solapes, los "
               "guardarraíles y qué puedes afirmar",
    "goodhart": "cómo podría el responsable hacer callar la alerta sin mejorar nada",
    "atlantida (parte guiada)": "tus respuestas de la parte guiada",
}  # fmt: skip
IMPACTO = "impacto"
GUIADA = "atlantida (parte guiada)"
NO_APLICA = "no aplica"  # sin tildes ni mayúsculas, como los títulos
MINIMO_POR_QUE = 3  # palabras de la razón tras «No aplica»
MINIMO_PALABRAS = 15
SOLAPES = re.compile(r"^\W*solapes\W*:\s*(?P<texto>.*)$")
MINIMO_SOLAPES = 2  # palabras tras «Solapes:» (o «ninguno»)
# Un hueco de la plantilla: su marcador exacto (cómo empieza cada hueco de nota.md, <tu
# proyecto>, <El margen…>; lo vigila una prueba) hasta su «>», o «<…>». Un «<» suelto en la prosa
# (merma < 5 %), un autoenlace <https://…> o una etiqueta HTML no lo son, ni lo que va entre
# comillas invertidas (las instrucciones dicen «Sustituye cada `<…>`»): se quita antes.
HUECOS_DE_LA_PLANTILLA = ("tu proyecto", "El margen", "Qué escribe", "El método",
                          "Las otras acciones", "Cómo podría", "Tus respuestas")  # fmt: skip
HUECO_NOTA = re.compile(
    "<(?:" + "|".join(re.escape(h) for h in HUECOS_DE_LA_PLANTILLA) + ")[^<>]*>|<…>"
)
_CODIGO = re.compile(r"`[^`\n]*`")


def _sin_codigo(texto: str) -> str:
    return _CODIGO.sub(lambda m: " " * len(m[0]), texto)


def secciones(texto: str) -> dict[str, tuple[int, list[str]]]:
    """Sección de SECCIONES → (línea de su título, líneas de su cuerpo); si se repite, la
    primera."""
    titulos: dict[str, tuple[int, list[str]]] = {}
    actual = None
    for n, linea in enumerate(texto.splitlines(), 1):
        m = re.match(r"^#{2,3}\s+(.*?)\s*#*\s*$", linea)
        if m:
            titulo = plano(m.group(1)).strip()
            actual = next((s for s in SECCIONES if titulo.startswith(s)), None)
            if actual and actual not in titulos:
                titulos[actual] = (n, [])
            elif actual in titulos and titulos[actual][1]:
                actual = None  # repetida: cuenta la primera
            continue
        if actual:
            titulos[actual][1].append(linea)
    return titulos


def _palabras(cuerpo: list[str]) -> int:
    return len(re.findall(r"\w+", HUECO_NOTA.sub(" ", " ".join(cuerpo))))


def _no_aplica(cuerpo: list[str]) -> bool:
    """La sección de la parte guiada empieza por «No aplica» (sin la plataforma de Atlántida)."""
    return plano(" ".join(cuerpo)).strip().strip("*_ ").startswith(NO_APLICA)


def _solapes(ruta: Path, n: int, cuerpo: list[str]) -> list[Veredicto]:
    """«Solapes: …» en la sección del impacto: las otras acciones que coinciden con la tuya (o
    «ninguno»), escritas antes de mirar el efecto."""
    for i, linea in enumerate(cuerpo):
        m = SOLAPES.match(plano(linea))
        if not m:
            continue
        resto = linea.split(":", 1)[1]
        for siguiente in cuerpo[i + 1 :]:
            if not siguiente.strip():
                break
            resto += " " + siguiente
        palabras = re.findall(r"\w+", HUECO_NOTA.sub(" ", resto))
        if len(palabras) >= MINIMO_SOLAPES or plano(" ".join(palabras)).startswith("ningun"):
            return []
        texto = (f"{ruta.name}, línea {n + 1 + i}: «Solapes» está vacía: escribe las otras "
                 "acciones que coinciden con la tuya (o «ninguno»)")  # fmt: skip
        return [_fallo("nota", texto)]
    return [_fallo("nota", f"{ruta.name}, línea {n}: la sección «Impacto» lleva una línea "
                           "«Solapes: …» con las otras acciones que coinciden con la tuya (o "
                           "«ninguno»), escrita antes de mirar el efecto")]  # fmt: skip


def comprobar_nota(ruta: Path) -> list[Veredicto]:
    """Las cinco secciones de la nota, con su título, sin «<…>», con algo escrito y, en
    «Impacto», los solapes. La de la parte guiada puede decir solo «No aplica» (y por qué), si
    haces la transferencia sin la plataforma de Atlántida."""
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
            hallazgos.append(_fallo("nota", f"{ruta.name}: falta la sección «{que}»: añádela con "
                                            "un título ## como el de la plantilla"))  # fmt: skip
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
        if seccion == IMPACTO and not huecos:
            hallazgos += _solapes(ruta, n, cuerpo)
    if not hallazgos:
        hallazgos.append(_ok("nota", f"{ruta.name} tiene sus {len(SECCIONES)} secciones y los "
                                     "solapes escritos"))  # fmt: skip
    return hallazgos


def comprobar(ruta_l11: Path, con_base: bool) -> list[Veredicto]:
    """Todas las comprobaciones, en orden. Una sola conexión de solo lectura, abierta solo si
    alguna parte la necesita."""
    import accion_kit
    import alerta_kit
    import impacto_kit

    hallazgos: list[Veredicto] = []
    l11, problemas = leer_l11(ruta_l11)
    if l11 is not None and not problemas:
        hallazgos.append(_ok(ruta_l11.name, "declarado, sin ningún COMPLETA"))
    hallazgos += problemas
    tras_l11 = len(hallazgos)
    abrir = Conexion()
    try:
        if l11 is not None:
            hallazgos += alerta_kit.comprobar(l11, con_base, abrir)
            suyos, _ = accion_kit.comprobar(l11, con_base, abrir, escribir=None)
            hallazgos += suyos
            hallazgos += impacto_kit.comprobar(l11, con_base, abrir)
        else:
            for parte in PARTES:
                hallazgos += comprobar_pieza(parte)
    finally:
        abrir.cerrar()
    if l11 is not None and l11.definicion is not None:
        # Una vez, tras l11.yml: lo que el kit del L12 rechazaría (AVISO), sin repetir un camino
        # que ya tiene FALLO (la acción de l11.yml que accion_de rechazó, F18); si no se lee, su
        # FALLO, salvo que ya lo dé una parte.
        ya = [h.mensaje for h in hallazgos if h.nivel == "FALLO"]
        nombre = re.escape(l11.definicion.name)
        con_fallo = {c for m in ya for c in re.findall(rf"{nombre}: (acciones\[[^\]]*\]\.\w+)", m)}
        hallazgos[tras_l11:tras_l11] = [
            v for v in comprobar_definicion_l12(l11.definicion, l11.definicion_relativa, con_fallo)
            if not (v.nivel == "FALLO" and any(v.mensaje in m for m in ya))
        ]  # fmt: skip
    hallazgos += comprobar_nota(KIT / NOTA)
    hallazgos += comprobar_secretos(KIT)
    if not con_base:
        hallazgos.append(_aviso("base", "sin tu base (--sin-base): tus piezas con sus pruebas, sin "
                                        "tus datos"))  # fmt: skip
    return list(dict.fromkeys(hallazgos))


QUE_ES = {"alerta": "tu alerta", "accion": "tu acción", "impacto": "tu impacto",
          "nota": "tu nota"}  # fmt: skip


def _enumerar(cosas: list[str]) -> str:
    return cosas[0] if len(cosas) == 1 else f"{', '.join(cosas[:-1])} y {cosas[-1]}"


def linea_final(estados: dict[str, str]) -> str:
    """El OK final sin fallos: lo que está en OK se da por listo; lo demás, con su estado."""
    listas = [QUE_ES[p] for p, e in estados.items() if e == "OK"]
    otras = [f"{p}, {e}" for p, e in estados.items() if e != "OK"]
    if not listas:
        linea = "OK l11: nada falla"
    elif len(listas) == 1:
        genero = "lista" if listas[0] in ("tu nota", "tu alerta", "tu acción") else "listo"
        linea = f"OK l11: {listas[0]} está {genero}"
    else:
        linea = f"OK l11: {_enumerar(listas)} están listos"
    return linea + (f"; {'; '.join(otras)}" if otras else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l11", type=Path, default=KIT / L11_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta (no lee tus datos)")
    args = ap.parse_args(argv)
    asegurar_ruta()
    try:
        hallazgos = comprobar(args.l11, not args.sin_base)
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
        print(f"FALLO l11: {huecos} {'hueco' if huecos == 1 else 'huecos'} por completar")
        return 1
    if fallos:
        que = "comprobación falla" if fallos == 1 else "comprobaciones fallan"
        print(f"FALLO l11: {fallos} {que}")
        return 1
    if args.sin_base:
        print("OK l11: nada falla en lo que se comprueba sin la base (tus piezas con sus pruebas, "
              "l11.yml y tu nota)")  # fmt: skip
        return 0
    print(linea_final(estados))
    return 0


if __name__ == "__main__":
    sys.exit(main())
