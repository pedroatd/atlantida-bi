"""Piezas comunes del kit del L12: el problema que se informa y la lectura de YAML y JSON.

Leer un fichero nunca lanza una traza: devuelve el documento o un error de una línea que dice qué
arreglar. Se aceptan la marca BOM (la que añaden algunos editores de Windows) y los finales de
línea CRLF; los tabuladores en la sangría, no, porque YAML no los admite.

Solo se leen ficheros normales: ni enlaces simbólicos ni ficheros especiales (una tubería, un
dispositivo), y con un tope de tamaño leído de verdad, no el que diga el sistema de ficheros. Con
``raiz``, además, el fichero tiene que quedar dentro de ella. Así, una entrega ajena no puede
hacer que el kit lea algo de fuera ni que se quede esperando. `git` ejecuta git sobre la entrega
sin la configuración que la propia entrega pudiera traer (core.fsmonitor, ganchos…).

`dentro` convierte una ruta de un fichero de configuración (entrega.yml, evaluacion.yml) en una
ruta de la entrega, sin salir de ella. `direccion` da de una URL solo el servidor y la ruta, para
no imprimir nunca un usuario, un token o una clave que vaya dentro."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

import yaml


@dataclass(frozen=True)
class Problema:
    nivel: Literal["FALLO", "AVISO"]
    mensaje: str


LIMITE_LECTURA = 8 * 1024 * 1024
"""Lo más que el kit lee de un fichero de tu entrega (8 MB)."""
_ABRIR = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
_ABRIR |= getattr(os, "O_BINARY", 0)


def abrir(ruta: Path, raiz: Path | None = None) -> tuple[int | None, str | None]:
    """El descriptor de ``ruta``, abierto para leer, si es un fichero normal (sin seguir enlaces
    simbólicos y, con ``raiz``, dentro de ella), o el error. Quien lo recibe lo cierra."""
    ruta = Path(ruta)
    try:
        info = ruta.lstat()
    except OSError:
        return None, f"no existe {ruta}"
    if stat.S_ISLNK(info.st_mode):
        return None, "es un enlace simbólico: el kit solo lee ficheros normales de tu entrega"
    if stat.S_ISDIR(info.st_mode):
        return None, f"no existe {ruta}"
    if not stat.S_ISREG(info.st_mode):
        return None, "no es un fichero normal"
    if raiz is not None:
        try:
            ruta.resolve().relative_to(Path(raiz).resolve())
        except (OSError, ValueError):
            return None, "queda fuera de tu entrega (por un enlace simbólico)"
    try:
        fd = os.open(ruta, _ABRIR)
    except OSError as exc:
        return None, f"no se puede leer ({exc.strerror})"
    if not stat.S_ISREG(os.fstat(fd).st_mode):  # cambiado entre lstat y open
        os.close(fd)
        return None, "no es un fichero normal"
    return fd, None


def leer_bytes(
    ruta: Path, raiz: Path | None = None, limite: int = LIMITE_LECTURA
) -> tuple[bytes | None, str | None]:
    """Hasta ``limite`` bytes de ``ruta`` (ver ``abrir``), o el error si no es un fichero normal
    o pasa del límite."""
    fd, error = abrir(ruta, raiz)
    if error:
        return None, error
    try:
        with os.fdopen(fd, "rb") as f:
            datos = f.read(limite + 1)
    except OSError as exc:
        return None, f"no se puede leer ({exc.strerror})"
    if len(datos) > limite:
        return None, f"pasa de {limite // (1024 * 1024)} MB: el kit no lo lee"
    return datos, None


def _texto(ruta: Path, raiz: Path | None = None) -> tuple[str | None, str | None]:
    """El texto del fichero, sin BOM y con finales de línea LF, o el error."""
    datos, error = leer_bytes(ruta, raiz)
    if error:
        return None, error
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "no está en UTF-8"
    return texto.replace("\r\n", "\n").replace("\r", "\n"), None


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


def git(raiz: Path, *args: str) -> subprocess.CompletedProcess:
    """``git -C raiz args…`` con la configuración neutra (GIT_NEUTRO), en texto."""
    neutro = [x for clave, valor in GIT_NEUTRO for x in ("-c", f"{clave}={valor}")]
    return subprocess.run(
        ["git", *neutro, "-C", str(raiz), *args],
        capture_output=True,
        text=True,
        env=entorno_git(),
    )


def _una_linea(texto: object) -> str:
    return " ".join(str(texto).split())


# --- cargador YAML común ---
# Copiado igual en los kits del L10, el L11 y el L12 (lo vigila una prueba).
MAX_ALIAS = 100


class AliasesDeMas(yaml.YAMLError):
    """El documento usa más de MAX_ALIAS alias (&/*): unos pocos alias anidados bastan para que
    leerlo cueste minutos y toda la memoria, así que no se lee."""


class _CargadorKit(yaml.SafeLoader):
    """El cargador seguro de YAML que, además, anota las claves repetidas de cada mapa (con la
    línea de su segunda aparición) y cuenta los alias."""

    def __init__(self, texto: str):
        super().__init__(texto)
        self.repetidas: list[str] = []
        self.alias = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            self.alias += 1
            if self.alias > MAX_ALIAS:
                raise AliasesDeMas(f"usa más de {MAX_ALIAS} alias YAML (&/*): escríbelo sin alias")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        # Antes de fusionar: una clave que sustituye a una de <<: *ancla no está repetida.
        if isinstance(node, yaml.MappingNode):
            vistas: set[str] = set()
            for clave, _ in node.value:
                if clave.tag == "tag:yaml.org,2002:merge" or not isinstance(clave, yaml.ScalarNode):
                    continue
                if clave.value in vistas:
                    self.repetidas.append(
                        f"clave «{clave.value}» repetida en la línea {clave.start_mark.line + 1} "
                        "(gana la última: deja solo una)"
                    )
                vistas.add(clave.value)
        return super().construct_mapping(node, deep=deep)


def cargar_yaml(texto: str) -> tuple[object, list[str]]:
    """El documento de ``texto`` (como yaml.safe_load: con una clave repetida, gana la última) y
    las claves repetidas, en orden («clave «unidad» repetida en la línea 12 (gana la última: deja
    solo una)»). Lanza yaml.YAMLError si no es YAML, y AliasesDeMas con más de MAX_ALIAS alias."""
    cargador = _CargadorKit(texto)
    try:
        return cargador.get_single_data(), list(cargador.repetidas)
    finally:
        cargador.dispose()


# --- fin del cargador YAML común ---


def leer_yaml(
    ruta: Path,
    raiz: Path | None = None,
    repetidas: Literal["fallo", "aviso"] = "aviso",
    avisos: list[str] | None = None,
) -> tuple[object | None, str | None]:
    """El documento YAML de ``ruta`` o un error de una línea («no es YAML válido (línea N): …»,
    «tiene tabuladores en la línea N», «no está en UTF-8» o «no existe …»). Una clave repetida
    (cargar_yaml) es el error con ``repetidas="fallo"`` (definicion.yml y entrega.yml); si no, se
    añade a ``avisos``, si se pasa, para darla como AVISO. Más de MAX_ALIAS alias YAML es un
    error («no es YAML válido: usa más de 100 alias…»)."""
    texto, error = _texto(ruta, raiz)
    if error:
        return None, error
    # Un tabulador en un comentario o dentro de un bloque literal es YAML válido: solo se explica
    # cuando el análisis falla en una línea que lo tiene (en la sangría, YAML no lo admite).
    try:
        d, dobles = cargar_yaml(texto)
    except AliasesDeMas as exc:
        return None, f"no es YAML válido: {exc}"
    except yaml.YAMLError as exc:
        marca = getattr(exc, "problem_mark", None)
        if marca is not None and "\t" in texto.split("\n")[marca.line]:
            return None, f"tiene tabuladores en la línea {marca.line + 1}"
        donde = f" (línea {marca.line + 1})" if marca is not None else ""
        motivo = getattr(exc, "problem", None) or exc
        return None, f"no es YAML válido{donde}: {_una_linea(motivo)}"
    if dobles and repetidas == "fallo":
        return None, dobles[0]
    if avisos is not None:
        avisos.extend(dobles)
    return d, None


def leer_json(ruta: Path, raiz: Path | None = None) -> tuple[object | None, str | None]:
    """El documento JSON de ``ruta`` o un error de una línea («no es JSON válido (línea N): …»,
    «no está en UTF-8» o «no existe …»)."""
    texto, error = _texto(ruta, raiz)
    if error:
        return None, error
    try:
        return json.loads(texto), None
    except json.JSONDecodeError as exc:
        return None, f"no es JSON válido (línea {exc.lineno}): {_una_linea(exc.msg)}"


def dentro(raiz: Path, ruta: object) -> Path | None:
    """``raiz / ruta`` si ``ruta`` es un texto con una ruta relativa que no sale de ``raiz`` (sin
    «..», «~» ni una ruta absoluta); None si no lo es."""
    if not isinstance(ruta, str) or not ruta.strip():
        return None
    texto = ruta.strip().replace("\\", "/")
    relativa = PurePosixPath(texto)
    if texto.startswith("~") or relativa.is_absolute() or ".." in relativa.parts:
        return None
    if re.match(r"^[A-Za-z]:", texto):  # C:/… de Windows
        return None
    return Path(raiz) / relativa


def sin_credenciales(texto: str) -> str:
    """``texto`` con el usuario y la contraseña (o el *token*) de cada URL quitados, y lo demás
    igual: git+https://ana:tok@git.ejemplo.org/x → git+https://git.ejemplo.org/x. Para repetir
    una línea entera (de requirements.txt) sin sus credenciales; de una URL sola, direccion.
    Hasta la última @ antes de la primera / (como pip): una contraseña con @ sin codificar no
    asoma; una @ de la ruta (la revisión de git+…@v1) se queda."""
    return re.sub(r"([a-z][a-z0-9+.-]*://)[^/\s]*@", r"\1", texto, flags=re.I)


def direccion(url: object) -> str:
    """El servidor y la ruta de ``url``, sin usuario, contraseña, *token*, consulta ni fragmento:
    https://ana:tok@git.ejemplo.org/ana/repo?x=1 → git.ejemplo.org/ana/repo. También la forma
    de scp (ana@git.ejemplo.org:ana/repo.git → git.ejemplo.org:ana/repo.git)."""
    texto = str(url).strip()
    if "://" in texto:
        try:
            partes = urlsplit(texto)
            servidor = partes.hostname or ""
            if partes.port is not None:
                servidor += f":{partes.port}"
        except ValueError:
            return "(dirección no válida)"
        return servidor + partes.path
    return texto.rsplit("@", 1)[-1].split("?", 1)[0].split("#", 1)[0]
