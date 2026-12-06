"""Comprobador del repositorio de tu proyecto (laboratorio L0).

Mira que el repositorio está listo para versionar tu trabajo sin filtrar nada que no debe:

- es la raíz de un repositorio git;
- `.gitignore` ignora `.env` y `datos/`, y ningún `.env`, `.env.*` (salvo `.env.ejemplo` y
  `.env.example`) ni nada de `datos/` está en seguimiento;
- ninguna línea en seguimiento (añadida con `git add` o ya en un commit) parece una contraseña,
  un *token* o una clave de API escrita tal cual (el aviso da el fichero y la línea, nunca el
  valor). Se mira el índice de git, lo que entrará en el commit, no la copia de trabajo. En la
  prosa (Markdown, texto), una variable con su valor escrito (`PASSWORD=…`) da un AVISO;
- `proyecto.yml`, la ficha del proyecto, es válida (ver la plantilla);
- y avisa si aún no está el documento de definición en `docs/definicion.*`.

Uso (lo hace `make comprobar PROYECTO=…`):

    python comprobar_proyecto.py RUTA_DEL_PROYECTO

Una línea FALLO o AVISO por problema y, al final, una OK si no hay fallos. Sale con 1 si hay algún
FALLO y con 0 si no.

Una línea como `password: ${CLAVE}`, `clave: [id]` o `token = os.environ["TOKEN"]` no es un
secreto: nombra dónde está, no lo contiene. En el código solo cuenta una cadena literal sin
espacios, no una tupla, una lista ni un texto como los del código de los kits del curso. Si una
línea en seguimiento da un falso positivo, añade al final un comentario con «no-es-secreto».
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

# La palabra, con comillas o corchete detrás si es una clave ({"password": …, cfg["token"] = …).
SECRETO = re.compile(
    r"""(?i)(password|passwd|clave|token|secret|api_key)(?:["']\]?)?\s*[:=]\s*\S+"""
)
# Valores que nombran dónde está el secreto en lugar de contenerlo, solo en formas inequívocas:
# ${X}, $X (en mayúsculas y como valor entero), {{ … }}, <X>, %X%, llamadas e índices
# (os.environ["X"], leer()), anotaciones de tipo (clave: str = …) y listas de nombres ([id]).
REFERENCIA = re.compile(
    r"""^(?:\$\{[^}]*\}|\{\{.*?\}\}|<[^<>\s]+>|%[A-Za-z_]\w*%"""
    r"""|[A-Za-z_][\w.]*\s*[(\[]|[A-Za-z_][\w\[\], .|]*?\s=\s|\[[\w\s,.'"-]*\])"""
)
VARIABLE_DE_ENTORNO = re.compile(r"^\$[A-Z_][A-Z0-9_]*$")
# Una asignación de configuración empieza la línea (PASSWORD=…, password: …, API_KEY = …); en
# medio de una línea («sin clave: solo…», connect(password=…)) o en la prosa (Markdown, texto),
# «clave: …» es casi siempre una palabra, y solo cuenta un valor que parece un secreto: 8 o más
# caracteres seguidos, con alguna cifra o símbolo.
# También una clave de diccionario o un índice al principio ({"password": …, cfg["token"] = …).
ASIGNACION = re.compile(r"""^\s*(?:export\s+)?(?:[\w.]*\[|\{)?\s*["']?[\w.-]*$""")
PROSA = (".md", ".qmd", ".txt", ".rst")
# En el código, un valor sin comillas es una variable o un número (token=config.token, CLAVE = 7),
# no un secreto escrito tal cual.
CODIGO = (".py", ".r", ".js", ".ts", ".java", ".go", ".rs", ".scala", ".kt")
VARIABLE = re.compile(r"^(?:[A-Za-z_][\w.]*|[\d_.]+),?$")
# En el código, un secreto escrito tal cual es una cadena literal ("…" o '…', con prefijo r, b o u)
# sin espacios; lo demás (tuplas, listas por comprensión, f-strings, textos con espacios) es código.
LITERAL = re.compile(r"""^[rRbBuU]{0,2}(["'])(.*?)\1""")
# Al principio de una asignación, cualquier cadena de 8 o más caracteres o con algo que no sea una
# letra o «_» («tok-9f8e7d6c», «hunter2»); no un nombre corto como «api_key» o «clave».
LITERAL_SECRETO = re.compile(r"^\S*(?:[^A-Za-z_\s]\S*|\S{8,})$")
PARECE_SECRETO = re.compile(r"^(?=\S*[\d\W])\S{8,}$")
# En la prosa, una variable de entorno con su valor escrito (PASSWORD=…, PROYECTO_CLAVE=…, también
# tras «export»): lo que va antes de la palabra, con la palabra en mayúsculas. Da un AVISO si el
# valor no parece un secreto (si lo parece, ya es un FALLO).
ASIGNACION_ENV = re.compile(r"^\s*(?:export\s+)?[A-Z0-9_]*$")
MARCADOR = re.compile(r"^<[^<>]*>")
TIPOS_DE_FUENTE = ("original", "sintetica", "externa")
CAMPOS = {"version", "nombre", "dominio", "responsable", "preguntas", "actores", "fuentes"}
CAMPOS_ACTOR = {"nombre", "decisiones"}
CAMPOS_FUENTE = {"nombre", "tipo", "formato", "procedencia", "licencia", "personales"}
EJEMPLOS = (".ejemplo", ".example")
# Lo mismo que SECRETO en ERE para git grep, que preselecciona las líneas del índice.
PREFILTRO = (
    r"(password|passwd|clave|token|secret|api_key)([\"']\]?)?"
    r"[[:space:]]*[:=][[:space:]]*[^[:space:]]"
)


@dataclass(frozen=True)
class Problema:
    nivel: Literal["FALLO", "AVISO"]
    mensaje: str


GIT_NEUTRO = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", "/dev/null"),
    ("protocol.file.allow", "never"),
)
"""Configuración que se impone a git al leer una entrega ajena: su .git/config podría ejecutar un
programa (core.fsmonitor, ganchos) o leer otros repositorios del equipo."""


GIT_LOCALES = frozenset({
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CEILING_DIRECTORIES", "GIT_COMMON_DIR",
    "GIT_DIR", "GIT_GRAFT_FILE", "GIT_IMPLICIT_WORK_TREE", "GIT_INDEX_FILE",
    "GIT_INTERNAL_SUPER_PREFIX", "GIT_NAMESPACE", "GIT_NO_REPLACE_OBJECTS",
    "GIT_OBJECT_DIRECTORY", "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE",
    "GIT_WORK_TREE",
})  # fmt: skip
"""Variables que dicen a git qué repositorio leer (las de git rev-parse --local-env-vars y
GIT_CEILING_DIRECTORIES). Un gancho de git las exporta: make comprobar desde un pre-commit leería
el índice o el repositorio del gancho, no el de la entrega."""


def entorno_git() -> dict[str, str]:
    """El entorno con el que se ejecuta git (o el comprobador del L0, que lo ejecuta) sobre una
    entrega: el de ahora, sin las variables que eligen otro repositorio (GIT_LOCALES) ni la
    configuración del sistema, y con GIT_NEUTRO impuesta, que pesa más que la del repositorio."""
    e = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_CONFIG_") and k not in GIT_LOCALES
    }
    e["GIT_CONFIG_NOSYSTEM"] = "1"
    e["GIT_CONFIG_COUNT"] = str(len(GIT_NEUTRO))
    for n, (clave, valor) in enumerate(GIT_NEUTRO):
        e[f"GIT_CONFIG_KEY_{n}"] = clave
        e[f"GIT_CONFIG_VALUE_{n}"] = valor
    return e


def _git(raiz: Path, *args: str) -> subprocess.CompletedProcess:
    """``git -C raiz args…`` con la configuración neutra (GIT_NEUTRO): la entrega no ejecuta nada
    ni elige otro repositorio (GIT_DIR de un gancho)."""
    neutro = [x for clave, valor in GIT_NEUTRO for x in ("-c", f"{clave}={valor}")]
    return subprocess.run(
        ["git", *neutro, "-C", str(raiz), *args],
        capture_output=True,
        text=True,
        env=entorno_git(),
    )


def _es_secreto(ruta: str, linea: str) -> bool:
    m = SECRETO.search(linea)
    if not m or "no-es-secreto" in linea:
        return False
    tras = linea[m.end(1) :].lstrip("\"']").lstrip()
    resto = tras[1:].strip()  # lo que va tras «:» o «=»
    valor = resto.split()[0] if resto else ""
    if valor.startswith("#"):
        return False  # solo un comentario: el valor está vacío
    # Sin comillas, puntuación ni llaves: «clave: hotel_id}» de un mapa en línea es un nombre.
    sin_comillas = valor.strip("\"'`,;*(){}[]")
    if not re.search(r"\w", sin_comillas):
        return False  # «""», «)», «.+'»…: no hay valor
    if REFERENCIA.match(resto.lstrip("\"'`")) or VARIABLE_DE_ENTORNO.match(sin_comillas):
        return False
    sufijo = Path(ruta).suffix.lower()
    if sufijo in CODIGO + PROSA and VARIABLE.match(valor.strip("`;()")):
        return False
    if sufijo in CODIGO:
        literal = LITERAL.match(resto)
        if not literal or not literal.group(2) or re.search(r"\s|\{", literal.group(2)):
            return False
        if not ASIGNACION.match(linea[: m.start()]):
            return bool(PARECE_SECRETO.match(literal.group(2)))
        return bool(LITERAL_SECRETO.match(literal.group(2)))
    if sufijo in PROSA or not ASIGNACION.match(linea[: m.start()]):
        return bool(PARECE_SECRETO.match(sin_comillas))
    return True


def _asignacion_en_la_prosa(ruta: str, linea: str) -> str | None:
    """El nombre de la variable si la línea, en un fichero de prosa, asigna un valor escrito a una
    variable de entorno con la palabra en mayúsculas (PASSWORD=…, export PROYECTO_CLAVE=…); None
    si no, si el valor es una referencia (${X}, $X, <tu clave>) o lleva «no-es-secreto»."""
    m = SECRETO.search(linea)
    if not m or "no-es-secreto" in linea or Path(ruta).suffix.lower() not in PROSA:
        return None
    antes, palabra = linea[: m.start(1)], m.group(1)
    if not palabra.isupper() or not ASIGNACION_ENV.match(antes):
        return None
    igual = re.match(r"\s*=\s*", linea[m.end(1) :])
    if not igual:
        return None
    resto = linea[m.end(1) + igual.end() :].strip()
    valor = resto.split()[0] if resto else ""
    sin_comillas = valor.strip("\"'`")
    if not re.search(r"\w", sin_comillas) or valor.startswith("#"):
        return None
    if REFERENCIA.match(resto.lstrip("\"'`")) or VARIABLE_DE_ENTORNO.match(sin_comillas):
        return None
    if MARCADOR.match(resto.lstrip("\"'`")):
        return None
    return re.sub(r"^\s*(?:export\s+)?", "", antes) + palabra


def _seguimiento(raiz: Path) -> list[str]:
    salida = _git(raiz, "ls-files", "-z").stdout
    return [r for r in salida.split("\0") if r]


def _repositorio(raiz: Path) -> list[Problema]:
    r = _git(raiz, "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        motivo = next((x.strip() for x in r.stderr.splitlines() if x.strip()), "")
        if motivo and "not a git repository" not in motivo:
            # Otro motivo (p. ej. «dubious ownership», frecuente en /mnt/c o tras usar sudo):
            # git init no lo arregla; lo dice git.
            return [Problema("FALLO", f"git no puede leer el repositorio {raiz}: {motivo}")]
        return [
            Problema("FALLO", f"{raiz} no es un repositorio git: ejecuta git init -b main en él")
        ]
    if Path(r.stdout.strip()).resolve() != raiz.resolve():
        return [
            Problema(
                "FALLO",
                f"{raiz} no es la raíz de un repositorio git (está dentro de {r.stdout.strip()}): "
                "tu proyecto debe ser un repositorio propio, fuera de otros",
            )
        ]
    ps = []
    for ruta in (".env", "datos/"):
        if _git(raiz, "check-ignore", "-q", "--no-index", ruta).returncode != 0:
            ps.append(Problema("FALLO", f".gitignore no ignora {ruta}: añade una línea «{ruta}»"))
    por_nombre = set()
    for ruta in _seguimiento(raiz):
        nombre = Path(ruta).name
        env = nombre == ".env" or (nombre.startswith(".env.") and not nombre.endswith(EJEMPLOS))
        if env or ruta.startswith("datos/"):
            por_nombre.add(ruta)
            ps.append(
                Problema(
                    "FALLO",
                    f"{ruta} está en seguimiento y no debe estar en git: git rm --cached {ruta} "
                    "(y, si ya está en un commit con datos reales o contraseñas, cámbialas)",
                )
            )
    # Lo que se mira es el índice de git (lo que entrará en el commit), no la copia de trabajo.
    candidatas = _git(raiz, "grep", "--cached", "-I", "-n", "-z", "-i", "-E", PREFILTRO).stdout
    for fila in candidatas.splitlines():
        ruta, n, linea = (fila.split("\0", 2) + ["", ""])[:3]
        if ruta in por_nombre:
            continue
        if _es_secreto(ruta, linea):
            ps.append(
                Problema(
                    "FALLO",
                    f"{ruta}:{n} parece una contraseña, un token o una clave escrita tal cual; "
                    "llévala a .env (ignorado) y lee aquí la variable",
                )
            )
        elif variable := _asignacion_en_la_prosa(ruta, linea):
            ps.append(
                Problema(
                    "AVISO",
                    f"{ruta}:{n} parece una variable con su valor escrito ({variable}=…): si es "
                    "un secreto, sácalo del repositorio; si no, añade «no-es-secreto» en la línea",
                )
            )
    return ps


def _texto(v) -> bool:
    return isinstance(v, str) and bool(v.strip()) and "COMPLETA" not in v


def _lista_de_textos(v, minimo: int) -> bool:
    return isinstance(v, list) and len(v) >= minimo and all(_texto(x) for x in v)


def _ficha(raiz: Path) -> list[str]:
    """Errores de proyecto.yml (vacío si es válido), cada uno con su campo."""
    f = raiz / "proyecto.yml"
    if not f.is_file():
        return ["falta proyecto.yml en la raíz: cópialo de la plantilla del kit"]
    try:
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        marca = getattr(e, "problem_mark", None)
        donde = f" (línea {marca.line + 1})" if marca else ""
        return [f"no es YAML válido{donde}: revisa la sangría y los «:»"]
    except UnicodeDecodeError:
        return ["no está en UTF-8: guárdalo con esa codificación"]
    if not isinstance(d, dict):
        return ["debe ser un diccionario con version, nombre, dominio, responsable, preguntas, …"]
    errores = [f"clave desconocida «{k}»" for k in d if k not in CAMPOS]
    if d.get("version") != 1:
        errores.append("«version» debe ser 1")
    for campo in ("nombre", "dominio", "responsable"):
        if campo not in d:
            errores.append(f"falta «{campo}»")
        elif not _texto(d[campo]):
            errores.append(f"completa «{campo}» (un texto)")
    if not _lista_de_textos(d.get("preguntas"), 3):
        errores.append("«preguntas»: escribe al menos 3 preguntas de negocio, cada una un texto")
    actores = d.get("actores")
    if not isinstance(actores, list) or not actores:
        errores.append("«actores»: al menos un actor, con su nombre y sus decisiones")
    else:
        for i, a in enumerate(actores, 1):
            donde = f"actores[{i}]"
            if not isinstance(a, dict):
                errores.append(f"{donde}: debe tener nombre y decisiones")
                continue
            errores += [f"{donde}: clave desconocida «{k}»" for k in a if k not in CAMPOS_ACTOR]
            if not _texto(a.get("nombre")):
                errores.append(f"{donde}: completa «nombre»")
            if not _lista_de_textos(a.get("decisiones"), 1):
                errores.append(f"{donde}: «decisiones», al menos una (lo que decide con tu BI)")
    fuentes = d.get("fuentes")
    if not isinstance(fuentes, list) or not fuentes:
        errores.append("«fuentes»: al menos una fuente de datos")
    else:
        for i, fu in enumerate(fuentes, 1):
            donde = f"fuentes[{i}]"
            if not isinstance(fu, dict):
                errores.append(f"{donde}: debe tener {', '.join(sorted(CAMPOS_FUENTE))}")
                continue
            errores += [f"{donde}: clave desconocida «{k}»" for k in fu if k not in CAMPOS_FUENTE]
            for campo in ("nombre", "formato", "procedencia", "licencia"):
                if not _texto(fu.get(campo)):
                    errores.append(f"{donde}: completa «{campo}»")
            if fu.get("tipo") not in TIPOS_DE_FUENTE:
                errores.append(f"{donde}: «tipo» debe ser original, sintetica o externa")
            if not isinstance(fu.get("personales"), bool):
                errores.append(f"{donde}: «personales» debe ser true o false")
    return errores


def problemas(raiz: Path) -> list[Problema]:
    raiz = Path(raiz)
    ps = _repositorio(raiz)
    ps += [Problema("FALLO", f"proyecto.yml: {e}") for e in _ficha(raiz)]
    if not list((raiz / "docs").glob("definicion.*")):
        ps.append(
            Problema(
                "AVISO",
                "falta docs/definicion.* (el documento de definición de tu sistema, con la "
                "plantilla del anexo del libro)",
            )
        )
    return ps


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("proyecto", type=Path, help="carpeta de tu proyecto (la raíz de su repositorio)")
    a = p.parse_args(argv)
    a.proyecto = a.proyecto.expanduser()  # ~ sin expandir (zsh no lo hace tras «=»)
    if not a.proyecto.is_dir():
        print(f"FALLO proyecto: no existe la carpeta {a.proyecto}")
        return 1
    ps = problemas(a.proyecto)
    for x in ps:
        print(f"{x.nivel} {x.mensaje}")
    fallos = sum(x.nivel == "FALLO" for x in ps)
    if fallos:
        sys.stdout.flush()  # el resumen, después de las líneas, también por una tubería (| tee)
        print(f"\n{fallos} fallos: corrígelos y vuelve a ejecutar make comprobar", file=sys.stderr)
        return 1
    print(f"OK proyecto: {a.proyecto} listo ({len(ps)} aviso{'' if len(ps) == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
