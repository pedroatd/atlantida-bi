"""Paquete de idioma español de Superset 6.1 para la imagen de Atlántida. La imagen oficial trae
las traducciones solo como messages.po (sin compilar): la interfaz pide /language_pack/es/, que
lee translations/es/LC_MESSAGES/messages.json, y como no existe se queda en inglés. Este guion
compila el .po en ese messages.json (formato Jed 1.x, el de po2json en el repositorio de
Superset) y en messages.mo (los textos del servidor). Las traducciones «fuzzy» (dudosas) y las
vacías se omiten: esos textos se quedan en inglés, salvo los de CORRECCIONES (traducciones
propias de textos que se ven en los paneles y que el .po trae dudosos o mal traducidos).

Hay textos que la interfaz escribe sin pasar por la traducción: PARCHES los cambia en los
ficheros estáticos de la imagen (por digest: siempre los mismos). Si alguno ya no está (otra
versión de Superset), la construcción falla y hay que revisarlos.

Uso (en la construcción de la imagen):
  python idioma.py /app/superset/translations/es/LC_MESSAGES [/app/superset/static/assets]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

# Textos de la interfaz que se ven en los paneles (y en las capturas del libro) con su traducción
# propia: en el .po de 6.1 están marcados como dudosos y con otro sentido.
CORRECCIONES = {
    "Filters and controls": "Filtros y controles",
    "Choose...": "Elige…",  # en el .po, dudosa: «Elige una base de datos...»
}

# Plurales que la interfaz pide y el .po no trae (o trae dudosos y mal traducidos): se añaden o se
# reemplazan. Clave: (singular, plural); valor: [singular, plural] en español.
PLURALES = {
    ("%s record...", "%s records..."): ["%s registro…", "%s registros…"],  # buscador de tablas
    ("%s record", "%s records..."): ["%s registro", "%s registros…"],
}

# Textos fijos de los ficheros estáticos de Superset 6.1 (los que se ven en los paneles), con su
# texto en español: (patrón de fichero, texto, sustituto). Cada uno debe aparecer al menos una vez.
PARCHES = (
    # celda nula de una tabla (un día sin ventas o sin reseñas)
    ("*.js", '[!1,"N/A"]', '[!1,"Sin dato"]'),
    # paginación de las tablas: «1-2 of 2»
    ("*.js", "${t[0]}-${t[1]} of ${e}`", "${t[0]}-${t[1]} de ${e}`"),
    ("*.js", "Math.min((G+1)*W,r)} of ${r}`", "Math.min((G+1)*W,r)} de ${r}`"),
    # el filtro de periodo: «AAAA-MM-DD ≤ col < AAAA-MM-DD»
    ("*.js", '(e,t="col")=>{', '(e,t="fecha")=>{'),
    ("*.js", '(e,t="col",n)=>{', '(e,t="fecha",n)=>{'),
    # la página de un panel que no existe o que no puedes ver
    ("404.html", '<html lang="en">', '<html lang="es">'),
    (
        "404.html",
        "<title>404: Not found | Superset</title>",
        "<title>Página no encontrada | Superset</title>",
    ),
    ("404.html", "<h1>Page not found</h1>", "<h1>Página no encontrada</h1>"),
    (
        "404.html",
        "<p>Sorry, we cannot find the page you are looking for. You may have mistyped the address "
        "or the page may have moved.</p>",
        "<p>Esta página no existe o no tienes permiso para verla. Comprueba la dirección.</p>",
    ),
    ("404.html", ">Back to home</a>", ">Volver al inicio</a>"),
)  # fmt: skip


def parchear(directorio: Path, parches=PARCHES) -> list[str]:
    """Aplica los parches a los ficheros de «directorio». Devuelve los textos que no aparecen."""
    faltan = []
    for patron, texto, sustituto in parches:
        cambios = 0
        for f in sorted(Path(directorio).glob(patron)):
            contenido = f.read_text(encoding="utf-8")
            if texto in contenido:
                cambios += contenido.count(texto)
                f.write_text(contenido.replace(texto, sustituto), encoding="utf-8")
        if not cambios:
            faltan.append(texto)
    return faltan


def corregir(catalogo, correcciones: dict[str, str]) -> list[str]:
    """Aplica las correcciones (traducción y sin marca de dudosa). Devuelve las que no existen."""
    faltan = []
    for msgid, texto in correcciones.items():
        m = catalogo.get(msgid)
        if m is None:
            faltan.append(msgid)
            continue
        m.string = texto
        m.flags.discard("fuzzy")
    return faltan


def _traducida(m) -> bool:
    if not m.id or m.fuzzy:
        return False
    textos = m.string if isinstance(m.string, (list, tuple)) else [m.string]
    return all(textos)


def jed(catalogo, dominio: str = "superset") -> dict:
    """Catálogo de babel → paquete Jed 1.x: {clave: [traducción, plurales…]}; la clave de un
    mensaje con contexto es «contexto\\x04id» y la de un plural, su forma singular."""
    datos: dict = {
        "": {
            "domain": dominio,
            "plural_forms": catalogo.plural_forms.rstrip(";"),
            "lang": str(catalogo.locale),
        }
    }
    for m in catalogo:
        if not _traducida(m):
            continue
        clave = m.id[0] if isinstance(m.id, (list, tuple)) else m.id
        if m.context:
            clave = f"{m.context}\x04{clave}"
        datos[clave] = list(m.string) if isinstance(m.string, (list, tuple)) else [m.string]
    return {"domain": dominio, "locale_data": {dominio: datos}}


def compilar(directorio: Path, correcciones: dict[str, str] | None = None) -> int:
    """Escribe messages.json y messages.mo junto a messages.po. Devuelve los textos traducidos."""
    with (directorio / "messages.po").open("rb") as f:
        catalogo = read_po(f)
    for msgid in corregir(catalogo, CORRECCIONES if correcciones is None else correcciones):
        print(f"AVISO: «{msgid}» no está en messages.po; no se corrige.")
    for ids, textos in PLURALES.items():
        if ids[0] in catalogo:
            catalogo.delete(ids[0])
        catalogo.add(ids, tuple(textos))
    paquete = jed(catalogo)
    (directorio / "messages.json").write_text(
        json.dumps(paquete, ensure_ascii=False), encoding="utf-8"
    )
    for m in list(catalogo):
        if m.id and not _traducida(m):
            catalogo.delete(m.id, m.context)
    with (directorio / "messages.mo").open("wb") as f:
        write_mo(f, catalogo)
    return len(paquete["locale_data"]["superset"]) - 1


def main(argv=None) -> int:
    args = argv or sys.argv[1:]
    directorio = Path(args[0])
    traducidos = compilar(directorio)
    print(f"Paquete de idioma {directorio}: {traducidos} textos traducidos.")
    if len(args) > 1:
        faltan = parchear(Path(args[1]))
        if faltan:
            print(f"ERROR: textos fijos que ya no están en {args[1]}: {faltan}")
            return 1
        print(f"Textos fijos de la interfaz en español: {len(PARCHES)}.")
    return 0 if traducidos else 1


if __name__ == "__main__":
    sys.exit(main())
