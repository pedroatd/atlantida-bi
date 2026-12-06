"""Las piezas de tu entrega: entrega.yml dice dónde está cada una.

Tu entrega es el repositorio git de tu proyecto (el del L0). En su raíz, entrega.yml da la ruta de
cada pieza (documento, transparencias, definición, sintéticos, originales, resultados y código),
así que da igual cómo organices las carpetas: las del guion del aula (carga/, dbt/,
orquestacion/), los kits de los laboratorios (laboratorios/l03-kit…) o una carga solo con Airbyte.
Cada pieza es una ruta relativa a la raíz, null (si es opcional) o una pieza externa
{externo: <url>, carpeta: <ruta>, version: <texto>}, que el kit no puede comprobar (AVISO).

Cada función devuelve una lista de problemas con la clave de entrega.yml o el fichero que hay que
arreglar. Las contraseñas y el .env no se buscan aquí: los busca el comprobador del L0.
"""

from __future__ import annotations

import ast
import os
import re
import tomllib
import unicodedata
from pathlib import Path, PurePosixPath

from comun import Problema, abrir, dentro, direccion, leer_bytes, leer_yaml, sin_credenciales
from definicion import _TABLA_COLUMNA, _elementos, _Informe, _sin_completar, _unir, pendiente

RUTA = "entrega.yml"
PIEZAS = {
    "documento": True,
    "transparencias": True,
    "definicion": True,
    "sinteticos": False,
    "originales": True,
    "evaluacion": True,
}
"""Pieza → si es obligatoria."""
SUBPIEZAS = {
    "carga": True,
    "transformacion": True,
    "orquestacion": False,
    "ia": False,
    "cuadro_de_mando": False,
}
"""Subpieza de codigo → si es obligatoria."""
MINIMO = {
    "carga": "la carpeta con lo que lleva tus datos a tu base: la configuración de Airbyte "
    "exportada, el código de dlt o tu script de carga",
    "transformacion": "tu proyecto dbt, con su dbt_project.yml y sus modelos",
}
"""Lo mínimo que vale en las subpiezas obligatorias, también si trabajas sin la plataforma."""
EN_DATOS = {
    "sinteticos": "el generador, su README.md y verdad.json van en sinteticos/ (los SQL "
    "generados siguen en datos/sinteticos/): pon sinteticos: sinteticos",
    "originales": "descríbelos en fuentes/LEEME.md (enlace, fecha y licencia) y pon originales: "
    "fuentes/LEEME.md",
}
"""Qué hacer con una pieza que está en datos/, que el L0 obliga a ignorar."""
SOLO_RUTA = frozenset({"definicion", "evaluacion"})
"""Piezas que el kit lee: tienen que estar en tu repositorio, no pueden ser externas."""
RESPUESTA = ("respuesta", "evidencia")
SECCIONES_README = ("Qué hay", "Requisitos", "Cómo reproducirlo", "Cifras de control")
BASURA = frozenset({"target", "logs", ".venv", "node_modules"})
"""Carpetas generadas que no van en seguimiento."""
SQL_GRANDE = 5 * 1024 * 1024
EJEMPLOS_ENV = frozenset({".env.ejemplo", ".env.example"})
_PREGUNTA = re.compile(r"P[1-9][0-9]*")
_VERSION_EXACTA = re.compile(r"[0-9]+(\.[0-9]+)*")
_REQUISITOS = re.compile(r"requirements.*\.txt")
_COMPOSE = re.compile(r"(docker-)?compose.*\.ya?ml")
_LIMITE_LECTURA = 1024 * 1024


# --- entrega.yml ------------------------------------------------------------------------------


def _pieza(inf: _Informe, obj: dict, camino: str, clave: str, obligatoria: bool) -> None:
    c = _unir(camino, clave)
    v = obj.get(clave)
    if v is None:
        if obligatoria:
            minimo = MINIMO.get(clave)
            minimo = f"; aunque trabajes sin la plataforma: {minimo}" if minimo else ""
            inf.fallo(
                c,
                "falta: es obligatoria (su ruta en tu repositorio o, si está en otro, "
                f"{{externo, carpeta, version}}){minimo}",
            )
        return
    if pendiente(v):
        return
    if isinstance(v, str):
        if dentro(Path("."), v) is None:
            inf.fallo(
                c, f"«{v}» debe ser una ruta relativa a la raíz de tu repositorio, sin .. ni ~"
            )
        return
    if isinstance(v, dict) and clave not in SOLO_RUTA:
        url = inf.campo(v, c, "externo", "texto")
        if url is not None and not url.startswith(("https://", "http://")):
            inf.fallo(_unir(c, "externo"), "debe ser una dirección web (https://…)")
        inf.campo(v, c, "carpeta", "texto")
        if v.get("version") is None or str(v["version"]).strip() == "":
            inf.fallo(_unir(c, "version"), "falta: di qué versión (texto libre)")
        return
    if clave in SOLO_RUTA:
        inf.fallo(c, "debe ser la ruta de un fichero de tu repositorio")
    else:
        inf.fallo(c, "debe ser una ruta, null o {externo, carpeta, version}")


def cargar_entrega(raiz: Path) -> tuple[dict | None, list[Problema]]:
    """entrega.yml de la raíz de la entrega y sus problemas de formato (R11): version, autor,
    proyecto y la forma de cada pieza. Las preguntas se comprueban en preguntas() y respuestas();
    que cada pieza exista, en documentos() y codigo()."""
    fichero = Path(raiz) / RUTA
    if not fichero.is_file():
        return None, [
            Problema(
                "FALLO",
                f"{RUTA}: no existe en la raíz de tu entrega: cópialo de la "
                "plantilla con make preparar y completa cada COMPLETA",
            )
        ]
    d, error = leer_yaml(fichero, raiz, repetidas="fallo")  # una clave repetida, FALLO (F11)
    if error:
        return None, [Problema("FALLO", f"{RUTA}: {error}")]
    if not isinstance(d, dict):
        return None, [
            Problema(
                "FALLO",
                f"{RUTA}: debe ser un diccionario con version, autor, proyecto, piezas y preguntas",
            )
        ]
    inf = _Informe(RUTA)
    _sin_completar({k: v for k, v in d.items() if k != "preguntas"}, "", inf)
    version = d.get("version")
    if version is None:
        inf.fallo("version", "falta: escribe version: 1")
    elif version is True or version != 1:
        inf.fallo("version", "debe ser 1")
    inf.campo(d, "", "autor", "texto")
    inf.campo(d, "", "proyecto", "texto")
    piezas = inf.campo(d, "", "piezas", "dict")
    if piezas is not None:
        for clave, obligatoria in PIEZAS.items():
            _pieza(inf, piezas, "piezas", clave, obligatoria)
        codigo = inf.campo(piezas, "piezas", "codigo", "dict")
        if codigo is not None:
            for clave, obligatoria in SUBPIEZAS.items():
                _pieza(inf, codigo, "piezas.codigo", clave, obligatoria)
    return d, inf.problemas


def ruta_de(raiz: Path, entrega: object, clave: str) -> Path | dict | None:
    """Dónde está la pieza ``clave`` («documento», «codigo.carga»…): su ruta dentro de la
    entrega, el mapa de una pieza externa, o None (null, ausente o mal escrita)."""
    v = entrega.get("piezas") if isinstance(entrega, dict) else None
    for tramo in clave.split("."):
        v = v.get(tramo) if isinstance(v, dict) else None
    if isinstance(v, str) and not pendiente(v):
        return dentro(Path(raiz), v)
    if isinstance(v, dict) and "externo" in v:
        return v
    return None


def _relativa(raiz: Path, ruta: Path) -> str:
    return ruta.relative_to(raiz).as_posix()


def _presente(
    inf: _Informe, raiz: Path, entrega: object, clave: str, seguimiento: list[str] | None
) -> Path | None:
    """La ruta de una pieza si existe (y, con ``seguimiento``, si está en git); si no, informa y
    devuelve None. Una pieza externa da un AVISO."""
    c = f"piezas.{clave}"
    r = ruta_de(raiz, entrega, clave)
    if r is None:
        return None
    if isinstance(r, dict):
        inf.aviso(
            c,
            f"pieza externa ({direccion(r.get('externo'))}, carpeta {r.get('carpeta')}): no "
            "comprobada por el kit",
        )
        return None
    rel = _relativa(raiz, r)
    if not r.exists():
        inf.fallo(c, f"no existe {rel} (la ruta se lee desde la raíz de tu entrega)")
        return None
    if r.is_dir():
        prefijo = "" if rel == "." else f"{rel}/"
        if seguimiento is None:
            hay = any(p.is_file() for p in r.rglob("*"))
        else:
            hay = any(s.startswith(prefijo) for s in seguimiento)
    else:
        hay = seguimiento is None or rel in seguimiento
    if not hay and rel.split("/")[0] == "datos":
        que = EN_DATOS.get(clave, "llévala a otra carpeta y cambia su ruta en entrega.yml")
        inf.fallo(c, f"{rel} está en datos/, que git ignora (lo exige el L0): {que}")
        return None
    if not hay:
        if seguimiento is None:
            inf.fallo(c, f"{rel} está vacía")
        else:
            inf.fallo(
                c,
                f"{rel} no está en seguimiento de git: añádelo con git add {rel} (y "
                "revisa .gitignore)",
            )
        return None
    return r


# --- Preguntas y respuestas ------------------------------------------------------------------


def _lista_de_preguntas(entrega: object) -> list:
    v = entrega.get("preguntas") if isinstance(entrega, dict) else None
    return v if isinstance(v, list) else []


def preguntas(entrega: object, ids_def: dict[str, set[str]]) -> list[Problema]:
    """Entre 3 y 5 preguntas (cap. 2), cada una trazable: su actor, su objetivo y sus KPI existen
    en definicion.yml, y sus columnas son tabla.columna. Si la definición no tiene ids de un tipo
    (no se pudo leer), esa referencia no se comprueba."""
    inf = _Informe(RUTA)
    if not isinstance(entrega, dict):
        return []
    lista = entrega.get("preguntas")
    if lista is None:
        inf.fallo("preguntas", "falta: escribe entre 3 y 5 (P1, P2…)")
        return inf.problemas
    if not isinstance(lista, list):
        inf.fallo("preguntas", "debe ser una lista de preguntas (P1, P2…)")
        return inf.problemas
    for c, x in _elementos(lista, "preguntas"):
        if isinstance(x, dict):
            _sin_completar({k: v for k, v in x.items() if k not in RESPUESTA}, c, inf)
        else:
            _sin_completar(x, c, inf)
    if not 3 <= len(lista) <= 5:
        inf.fallo("preguntas", f"hay {len(lista)}; deben ser entre 3 y 5")
    vistos: set[str] = set()

    def existe(v: object, camino: str, tipo: str, que: str) -> None:
        conjunto = ids_def.get(tipo) or set()
        if conjunto and not pendiente(v) and (not isinstance(v, str) or v not in conjunto):
            inf.fallo(camino, f"«{v}» no es ningún {que} de definicion.yml")

    for c, p in _elementos(lista, "preguntas"):
        if pendiente(p):
            continue
        if not isinstance(p, dict):
            inf.fallo(
                c,
                "debe ser un diccionario con id, texto, actor, decision, objetivo, kpis, "
                "columnas, respuesta y evidencia",
            )
            continue
        ident = inf.campo(p, c, "id", "texto")
        if ident is not None:
            if not _PREGUNTA.fullmatch(ident):
                inf.fallo(_unir(c, "id"), f"«{ident}» debe ser P1, P2…")
            elif ident in vistos:
                inf.fallo(_unir(c, "id"), f"«{ident}» repetido")
            vistos.add(ident)
        inf.campo(p, c, "texto", "texto")
        inf.campo(p, c, "decision", "texto")
        actor = inf.campo(p, c, "actor", "texto")
        if actor is not None:
            existe(actor, _unir(c, "actor"), "actores", "actor")
        objetivo = inf.campo(p, c, "objetivo", "texto")
        if objetivo is not None:
            existe(objetivo, _unir(c, "objetivo"), "objetivos", "objetivo")
        for k in inf.campo(p, c, "kpis", "lista") or []:
            existe(k, _unir(c, "kpis"), "kpis", "KPI")
        for j, col in enumerate(inf.campo(p, c, "columnas", "lista") or [], 1):
            if not pendiente(col) and not (
                isinstance(col, str) and _TABLA_COLUMNA.match(col.strip())
            ):
                inf.fallo(f"{c}.columnas[{j}]", f"«{col}» no es tabla.columna")
    return inf.problemas


def _normal(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def respuestas(entrega: object, raiz: Path) -> list[Problema]:
    """Cada pregunta tiene su respuesta y su evidencia (dónde se ve: sección, figura…). Una
    pregunta que no está en proyecto.yml (tu ficha del L0) da un AVISO."""
    inf = _Informe(RUTA)
    lista = _lista_de_preguntas(entrega)
    for c, p in _elementos(lista, "preguntas"):
        if not isinstance(p, dict):
            continue
        _sin_completar({k: v for k, v in p.items() if k in RESPUESTA}, c, inf)
        for clave in RESPUESTA:
            inf.campo(p, c, clave, "texto")
    repetidas: list[str] = []  # en proyecto.yml, una clave repetida es un AVISO (F11)
    ficha, error = leer_yaml(Path(raiz) / "proyecto.yml", raiz, avisos=repetidas)
    textos = ficha.get("preguntas") if not error and isinstance(ficha, dict) else None
    if isinstance(textos, list):
        conocidas = {_normal(t) for t in textos if isinstance(t, str)}
        for c, p in _elementos(lista, "preguntas"):
            texto = p.get("texto") if isinstance(p, dict) else None
            if isinstance(texto, str) and not pendiente(texto) and _normal(texto) not in conocidas:
                inf.aviso(
                    _unir(c, "texto"),
                    "no está entre las preguntas de proyecto.yml (tu ficha del L0): copia "
                    "este texto, tal cual, a la lista preguntas: de proyecto.yml (si la "
                    "pregunta cambió, sustituye allí la antigua)",
                )
    return inf.problemas + [Problema("AVISO", f"proyecto.yml: {a}") for a in repetidas]


# --- README y documentos ---------------------------------------------------------------------


def _sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(ch for ch in descompuesto if not unicodedata.combining(ch)).casefold()


def readme(raiz: Path) -> list[Problema]:
    """El README.md de la raíz, con las secciones ## Qué hay, ## Requisitos, ## Cómo reproducirlo
    (con un bloque de código con las órdenes) y ## Cifras de control."""
    fichero = Path(raiz) / "README.md"
    datos, error = leer_bytes(fichero, raiz, _LIMITE_LECTURA)
    if error and error.startswith("no existe"):
        return [
            Problema(
                "FALLO",
                "README.md: no existe: escribe en la raíz qué hay, los requisitos, "
                "cómo reproducirlo y las cifras de control",
            )
        ]
    if error:
        return [Problema("FALLO", f"README.md: {error}")]
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [Problema("FALLO", "README.md: no se puede leer en UTF-8")]
    secciones: dict[str, list[str]] = {}
    actual: list[str] | None = None
    for linea in texto.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", linea)
        if m:
            actual = (
                secciones.setdefault(_sin_tildes(m.group(2)), []) if m.group(1) == "##" else None
            )
            continue
        if actual is not None:
            actual.append(linea)
    problemas = []
    for nombre in SECCIONES_README:
        clave = next((s for s in secciones if s.startswith(_sin_tildes(nombre))), None)
        if clave is None:
            problemas.append(Problema("FALLO", f"README.md: falta la sección «## {nombre}»"))
        elif nombre == "Cómo reproducirlo" and not any(
            linea.lstrip().startswith(("```", "~~~")) for linea in secciones[clave]
        ):
            problemas.append(
                Problema(
                    "FALLO",
                    "README.md: «## Cómo reproducirlo» sin un bloque de código con "
                    "las órdenes literales",
                )
            )
    return problemas


def _empieza_por_pdf(ruta: Path, raiz: Path) -> bool:
    fd, error = abrir(ruta, raiz)
    if error:
        return False
    try:
        with os.fdopen(fd, "rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def documentos(raiz: Path, entrega: object, seguimiento: list[str] | None = None) -> list[Problema]:
    """Un PDF de verdad (cabecera %PDF-) en documento y en transparencias, y a su lado su fuente
    o su original (.qmd, .tex, .docx, .pptx…): sin ella, AVISO. Con ``seguimiento`` (git
    ls-files), cada PDF tiene que estar en git, y la fuente solo cuenta si también lo está."""
    raiz = Path(raiz)
    inf = _Informe(RUTA)
    seguidos = None if seguimiento is None else set(seguimiento)
    for clave in ("documento", "transparencias"):
        c = f"piezas.{clave}"
        r = _presente(inf, raiz, entrega, clave, seguimiento)
        if r is None:
            continue
        rel = _relativa(raiz, r)
        if r.is_file():
            if r.suffix.lower() != ".pdf":
                inf.fallo(c, f"{rel} no es un PDF: entrega el PDF y, a su lado, su fuente")
                continue
            pdfs, carpeta = [r], r.parent
        else:
            pdfs = sorted(p for p in r.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
            carpeta = r
            if not pdfs:
                inf.fallo(c, f"no hay ningún PDF en {rel}/")
                continue
        for pdf in pdfs:
            rel_pdf = _relativa(raiz, pdf)
            if seguidos is not None and rel_pdf not in seguidos:
                inf.fallo(
                    c,
                    f"{rel_pdf} no está en seguimiento de git: añádelo con git add -f {rel_pdf} "
                    "(y revisa .gitignore)",
                )
                continue
            if not _empieza_por_pdf(pdf, raiz):
                inf.fallo(
                    c,
                    f"{rel_pdf} no es un PDF (no empieza por %PDF-): expórtalo de nuevo a PDF",
                )
        fuentes = [
            p
            for p in carpeta.iterdir()
            if p.is_file()
            and p.suffix.lower() != ".pdf"
            and not p.name.startswith(".")
            and p.name.casefold() not in {"leeme.md", "readme.md"}
            and (seguidos is None or _relativa(raiz, p) in seguidos)
        ]
        if not fuentes:
            donde = _relativa(raiz, carpeta)
            inf.aviso(
                c,
                f"sin la fuente o el original junto al PDF en {donde}/ (.qmd, .tex, .docx, .pptx…)",
            )
    return inf.problemas


# --- Código y versiones ----------------------------------------------------------------------


def _texto(ruta: Path, raiz: Path) -> str | None:
    """El texto de un fichero normal de la entrega (ni enlace simbólico ni fuera de ``raiz``) de
    hasta _LIMITE_LECTURA bytes leídos; None si no lo es o no está en UTF-8."""
    datos, error = leer_bytes(ruta, raiz, _LIMITE_LECTURA)
    if error:
        return None
    try:
        return datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _lee_entorno(ruta: Path, raiz: Path) -> bool:
    """Si el fichero lee variables de entorno: en Python, os.environ, os.getenv o dotenv (en el
    código, no en un comentario ni en un docstring); en dbt, env_var; en un compose, ${…}."""
    nombre = ruta.name.casefold()
    texto = _texto(ruta, raiz)
    if texto is None:
        return False
    if nombre.endswith(".py"):
        try:
            arbol = ast.parse(texto)
        except (SyntaxError, ValueError):
            return False
        for nodo in ast.walk(arbol):
            if (
                isinstance(nodo, ast.Attribute)
                and isinstance(nodo.value, ast.Name)
                and nodo.value.id == "os"
                and nodo.attr in ("environ", "getenv")
            ):
                return True
            if isinstance(nodo, ast.ImportFrom) and (
                nodo.module == "dotenv"
                or (nodo.module == "os" and {a.name for a in nodo.names} & {"environ", "getenv"})
            ):
                return True
            if isinstance(nodo, ast.Import) and any(a.name == "dotenv" for a in nodo.names):
                return True
        return False
    if _COMPOSE.fullmatch(nombre):
        marca = "${"
    elif nombre.endswith((".yml", ".yaml", ".sql")):
        marca = "env_var("
    else:
        return False
    for linea in texto.splitlines():
        sin_comentario = linea.split("--", 1)[0] if nombre.endswith(".sql") else linea
        if not sin_comentario.lstrip().startswith("#") and marca in sin_comentario:
            return True
    return False


def codigo(raiz: Path, entrega: object, seguimiento: list[str]) -> list[Problema]:
    """Las piezas de datos y de código (originales, sinteticos y codigo.*) existen y están en
    seguimiento; la transformación es un proyecto dbt (dbt_project.yml); no hay carpetas
    generadas en seguimiento (target/, logs/, .venv/, node_modules/); hay .env.ejemplo si el
    código lee el entorno; y avisa de un SQL de más de 5 MB o de un volcado .dump.
    No busca contraseñas ni .env: eso lo hace el comprobador del L0."""
    raiz = Path(raiz)
    inf = _Informe(RUTA)
    claves = ["originales", "sinteticos"] + [f"codigo.{k}" for k in SUBPIEZAS]
    for clave in claves:
        r = _presente(inf, raiz, entrega, clave, seguimiento)
        if clave != "codigo.transformacion" or r is None:
            continue
        c, rel = f"piezas.{clave}", _relativa(raiz, r)
        if r.is_file():
            inf.fallo(c, f"{rel} debe ser la carpeta de tu proyecto dbt")
            continue
        prefijo = "" if rel == "." else f"{rel}/"
        if not any(
            s.startswith(prefijo)
            and PurePosixPath(s).name == "dbt_project.yml"
            and "dbt_packages" not in PurePosixPath(s).parts
            for s in seguimiento
        ):
            inf.fallo(
                c,
                f"no hay ningún dbt_project.yml en {rel}/: la transformación es un "
                "proyecto dbt completo (cap. 14)",
            )

    problemas = inf.problemas
    basura: set[str] = set()
    for s in seguimiento:
        partes = PurePosixPath(s).parts
        for n, parte in enumerate(partes[:-1]):
            if parte in BASURA:
                basura.add("/".join(partes[: n + 1]))
                break
    for carpeta in sorted(basura):
        problemas.append(
            Problema(
                "FALLO",
                f"{carpeta}/: está en seguimiento de git (se genera al ejecutar): "
                f"quítalo con git rm -r --cached {carpeta} y añádelo a .gitignore",
            )
        )

    for s in sorted(seguimiento):
        ruta = raiz / s
        if s.casefold().endswith(".dump"):
            problemas.append(
                Problema(
                    "AVISO",
                    f"{s}: un volcado de la base no se entrega (puede llevar datos "
                    "personales): entrega el SQL de esquemas y el generador",
                )
            )
        elif s.casefold().endswith(".sql") and ruta.is_file():
            tamano = ruta.stat().st_size
            if tamano > SQL_GRANDE:
                problemas.append(
                    Problema(
                        "AVISO",
                        f"{s}: {tamano / 1024 / 1024:.0f} MB de SQL: si es "
                        "generado, no lo entregues, se regenera con el generador",
                    )
                )

    nombres = {PurePosixPath(s).name for s in seguimiento}
    if not nombres & EJEMPLOS_ENV:
        lectores = [
            s
            for s in sorted(seguimiento)
            if not BASURA & set(PurePosixPath(s).parts) and _lee_entorno(raiz / s, raiz)
        ]
        if lectores:
            otros = f" (y {len(lectores) - 1} ficheros más)" if len(lectores) > 1 else ""
            problemas.append(
                Problema(
                    "FALLO",
                    f"{lectores[0]}{otros}: lee variables de entorno, pero no hay "
                    ".env.ejemplo (ni .env.example) en seguimiento: añádelo con "
                    "los nombres de las variables, sin valores",
                )
            )
    return problemas


def _requisitos(s: str, texto: str) -> list[Problema]:
    problemas = []
    for n, linea in enumerate(texto.splitlines(), 1):
        limpia = re.sub(r"(^|\s)#.*$", "", linea).strip().rstrip("\\").strip()
        if not limpia or limpia.startswith("-"):
            continue
        if "==" not in limpia and " @ " not in limpia:
            problemas.append(
                Problema(
                    "FALLO",
                    f"{s}: línea {n}: «{sin_credenciales(limpia)}» sin versión fijada: usa == (por "
                    "ejemplo, pandas==2.2.3)",
                )
            )
    return problemas


def _pyproject(s: str, texto: str, seguimiento: set[str]) -> list[Problema]:
    try:
        datos = tomllib.loads(texto)
    except tomllib.TOMLDecodeError as exc:
        return [Problema("FALLO", f"{s}: no es TOML válido ({exc})")]
    proyecto = datos.get("project") if isinstance(datos.get("project"), dict) else {}
    poetry = datos.get("tool", {}).get("poetry", {}) if isinstance(datos.get("tool"), dict) else {}
    dependencias = (
        proyecto.get("dependencies")
        or datos.get("dependency-groups")
        or (poetry.get("dependencies") if isinstance(poetry, dict) else None)
    )
    if not dependencias:
        return []
    carpeta = PurePosixPath(s).parent
    if not {(carpeta / lock).as_posix() for lock in ("uv.lock", "poetry.lock")} & seguimiento:
        return [
            Problema(
                "FALLO",
                f"{s}: tiene dependencias, pero no hay uv.lock a su lado en "
                "seguimiento: ejecuta uv lock y añádelo",
            )
        ]
    return []


def _paquetes(s: str, ruta: Path, raiz: Path) -> list[Problema]:
    repetidas: list[str] = []  # una clave repetida en packages.yml es un AVISO (F11)
    d, error = leer_yaml(ruta, raiz, avisos=repetidas)
    if error:
        return [Problema("FALLO", f"{s}: {error}")]
    lista = d.get("packages") if isinstance(d, dict) else None
    problemas = [Problema("AVISO", f"{s}: {a}") for a in repetidas]
    for j, p in enumerate(lista if isinstance(lista, list) else [], 1):
        if not isinstance(p, dict):
            continue
        c = f"{s}: packages[{j}]"
        if "package" in p:
            version = p.get("version")
            if version is None:
                problemas.append(
                    Problema(
                        "FALLO", f"{c}: «{p['package']}» sin version: fija una exacta, como 1.3.0"
                    )
                )
            elif isinstance(version, list) or not _VERSION_EXACTA.fullmatch(str(version).strip()):
                problemas.append(
                    Problema(
                        "FALLO",
                        f"{c}: «{p['package']}» con un rango de versiones: fija "
                        "una exacta, como 1.3.0",
                    )
                )
        elif "git" in p and not p.get("revision"):
            problemas.append(
                Problema(
                    "FALLO",
                    f"{c}: «{direccion(p['git'])}» sin revision: fija una etiqueta o un commit",
                )
            )
    return problemas


def versiones(raiz: Path, seguimiento: list[str]) -> list[Problema]:
    """Versiones fijadas: requirements*.txt con ==, pyproject.toml con su uv.lock y packages.yml
    (dbt) sin rangos."""
    raiz = Path(raiz)
    problemas: list[Problema] = []
    en_seguimiento = set(seguimiento)
    for s in sorted(seguimiento):
        partes = PurePosixPath(s).parts
        nombre = partes[-1]
        ruta = raiz / s
        if BASURA & set(partes) or not ruta.is_file():
            continue
        if _REQUISITOS.fullmatch(nombre):
            texto = _texto(ruta, raiz)
            if texto is not None:
                problemas += _requisitos(s, texto)
        elif nombre == "pyproject.toml":
            texto = _texto(ruta, raiz)
            if texto is not None:
                problemas += _pyproject(s, texto, en_seguimiento)
        elif nombre in ("packages.yml", "dependencies.yml"):
            problemas += _paquetes(s, ruta, raiz)
    return problemas
