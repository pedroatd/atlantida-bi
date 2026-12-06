"""Comprobador del cuadro de mando de tu proyecto (make comprobar). Lee lo que declaras en l9.yml
y recorre las tres partes del laboratorio, con una línea por comprobación (OK, AVISO o FALLO) que
dice la parte, el fichero y la línea, nunca un valor de tus datos ni un secreto:

1. que l9.yml es válido y no le queda ningún COMPLETA;
2. panel: tu panel.yml con las reglas de diseño y sus consultas en solo lectura (make panel,
   panel_kit.py);
3. rls: tu rls.sql aplicado dos veces dentro de una transacción que siempre se revierte, con lo
   que ve cada rol, el lector y el dueño, y que no queda nada (make rls, rls_kit.py);
4. alerta: tu alerta.yml, con el último dato y en tus periodos cerrados (make alerta,
   alerta_kit.py);
5. tu nota (nota.md): el actor y la decisión, el diseño del panel, tus respuestas sobre la RLS y
   el umbral de la alerta con el coste de cada error;
6. que no hay secretos en los ficheros del kit: dice el fichero y la línea, nunca el valor.

Al final, un resumen con una línea por parte: OK, sin completar o FALLA. Sale con 0 si nada falla.

Solo lee, salvo make rls, que trabaja en una transacción que siempre se revierte y comprueba
después que no queda nada; ninguna orden escribe fuera de esta carpeta. Con --sin-base no
conecta: comprueba l9.yml, la forma de las tres partes, la nota y los secretos."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from comun import (
    KIT,
    L9_YML,
    NOTA,
    PARTES,
    Conexion,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _ok,
    asegurar_ruta,
    comprobar_secretos,
    de_problema,
    estado,
    imprimir,
    leer_l9,
    plano,
)

SECCIONES = {  # título (sin tildes ni mayúsculas) → qué es
    "actor y decision": "el actor y la decisión que apoya tu panel",
    "diseno del panel": "el diseño de tu panel",
    "rls": "tus respuestas sobre la seguridad a nivel de fila",
    "alerta": "el umbral de tu alerta y el coste de cada error",
}
MINIMO_PALABRAS = 15
# Un hueco de la plantilla: su marcador exacto (cómo empieza cada hueco de nota.md, <Quién mira…>,
# <tu proyecto>; lo vigila una prueba) hasta su «>», o «<…>». Un «<» suelto en la prosa (NPS <
# 45), un autoenlace <https://…> o una etiqueta HTML no lo son, ni lo que va entre comillas
# invertidas (las instrucciones dicen «Sustituye cada `<…>`»): se quita antes (_sin_codigo).
HUECOS_DE_LA_PLANTILLA = ("tu proyecto", "Quién mira", "Qué pregunta", "Tus respuestas",
                          "Qué vigila")  # fmt: skip
HUECO_NOTA = re.compile(
    "<(?:" + "|".join(re.escape(h) for h in HUECOS_DE_LA_PLANTILLA) + ")[^<>]*>|<…>"
)
_CODIGO = re.compile(r"`[^`\n]*`")


def _sin_codigo(texto: str) -> str:
    return _CODIGO.sub(lambda m: " " * len(m[0]), texto)


def comprobar_nota(ruta: Path) -> list[Veredicto]:
    """Las cuatro secciones de la nota, con su título, sin «<…>» y con algo escrito."""
    if not ruta.is_file():
        return [_fallo("nota", f"no encuentro {ruta.name}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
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
        palabras = len(re.findall(r"\w+", HUECO_NOTA.sub(" ", " ".join(cuerpo))))
        if palabras < MINIMO_PALABRAS and not huecos:
            hallazgos.append(_fallo("nota", f"{ruta.name}, línea {n}: la sección «{que}» tiene "
                                            f"{palabras} palabras: escríbela"))  # fmt: skip
    if not hallazgos:
        hallazgos.append(_ok("nota", f"{ruta.name} tiene sus {len(SECCIONES)} secciones"))
    return hallazgos


def comprobar(ruta_l9: Path, con_base: bool) -> list[Veredicto]:
    """Todas las comprobaciones, en orden. Una sola conexión de solo lectura (para el panel y la
    alerta), abierta solo si alguna parte la necesita; la de la RLS es la suya."""
    import alerta_kit
    import panel_kit
    import rls_kit

    hallazgos: list[Veredicto] = []
    l9, problemas = leer_l9(ruta_l9)
    if l9 is not None and not problemas:
        hallazgos.append(_ok(ruta_l9.name, "las tres partes declaradas, sin ningún COMPLETA"))
    hallazgos += problemas
    abrir = Conexion()
    try:
        if l9 is not None:
            if l9.panel is not None:
                hallazgos += panel_kit.comprobar(l9, con_base, abrir)
            if l9.rls is not None:
                hallazgos += rls_kit.comprobar(l9, con_base)
            if l9.alerta is not None:
                hallazgos += alerta_kit.comprobar(l9, con_base, abrir)
    finally:
        abrir.cerrar()
    hallazgos += comprobar_nota(KIT / NOTA)
    hallazgos += comprobar_secretos(KIT)
    if not con_base:
        mensaje = (
            "sin tu base (--sin-base): la forma de tu panel, tu RLS y tu alerta; sin ejecutar sus "
            "consultas"
        )
        hallazgos.append(_aviso("base", mensaje))
    # Una base que no responde se dice una vez, no una por parte.
    return list(dict.fromkeys(hallazgos))


QUE_ES = {"panel": "tu panel", "rls": "tu RLS", "alerta": "tu alerta", "nota": "tu nota"}


def _enumerar(cosas: list[str]) -> str:
    return cosas[0] if len(cosas) == 1 else f"{', '.join(cosas[:-1])} y {cosas[-1]}"


def linea_final(estados: dict[str, str]) -> str:
    """El OK final sin fallos: solo lo que está en OK se da por listo; lo demás, con su estado."""
    listas = [QUE_ES[p] for p, e in estados.items() if e == "OK"]
    otras = [f"{p}, {e}" for p, e in estados.items() if e != "OK"]
    if not listas:
        linea = "OK l9: nada falla"
    elif len(listas) == 1:
        linea = f"OK l9: {listas[0]} está {'listo' if listas[0] == 'tu panel' else 'lista'}"
    else:
        linea = f"OK l9: {_enumerar(listas)} están listos"
    return linea + (f"; {'; '.join(otras)}" if otras else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l9", type=Path, default=KIT / L9_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta (no ejecuta consultas)")
    args = ap.parse_args(argv)
    asegurar_ruta()
    try:
        hallazgos = comprobar(args.l9, not args.sin_base)
    except Problema as exc:
        hallazgos = [de_problema("kits", exc)]
    imprimir(hallazgos)
    print("Resumen:")
    estados = {p: estado(p, hallazgos) for p in (*PARTES, "nota")}
    for parte, e in estados.items():
        print(f"  {parte:<7} {e}")
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO l9: {fallos} comprobaciones fallan")
        return 1
    if args.sin_base:
        print("OK l9: nada falla en lo que se comprueba sin la base (tu panel, tu RLS y tu "
              "alerta, sin ejecutar)")  # fmt: skip
        return 0
    print(linea_final(estados))
    return 0


if __name__ == "__main__":
    sys.exit(main())
