"""Descargador de las fuentes externas de tu proyecto (laboratorio L2).

Lee el catálogo `fuentes.yml` y, por cada fuente, guarda una **instantánea**:

- `externas/crudo/<nombre>-<AAAAMMDDTHHMMSSZ>.<csv|json>`: la respuesta tal cual llegó, con la
  fecha y hora (UTC) de la descarga en el nombre. Nunca se sobrescribe: dos descargas en el
  mismo segundo dan dos ficheros (`…-2.csv`). Si la respuesta es idéntica (la misma huella) a la
  del crudo más reciente, no se guarda otra copia: la instantánea sigue siendo esa.
- `externas/<nombre>.csv`: la misma información en filas planas (UTF-8, separada por comas),
  la que copias al kit del L3 con `make a-l3`.
- su entrada en `externas/manifiesto.json`: la URL (sin la clave de API), el instante de la
  descarga, la huella SHA-256 de lo crudo y del CSV, las filas y la licencia.

Lo crudo y el manifiesto se versionan en el repositorio de tu proyecto: con ellos cualquiera
rehace los CSV sin red (`make reconstruir`) y comprueba que nadie los ha tocado
(`make comprobar`).

El hueco que completas es `registros(nombre, datos)`: pasar la respuesta de una fuente a filas
planas. Para CSV ya funciona; para JSON depende de la forma de cada respuesta.

Uso (lo hacen `make descargar [FUENTE=…]` y `make reconstruir`):

    python descargar.py [--fuente nombre]
    python descargar.py --reconstruir

Una línea OK o FALLO por fuente: un fallo en una no para las demás. Sale con 1 si hay algún
FALLO. La clave de API se lee de la variable que nombra `clave_api` (en `.env` o en el entorno)
y nunca se muestra ni se guarda: si el proveedor la repite en su respuesta, en lo crudo se
cambia por *** antes de escribirlo (y el manifiesto lo anota en `clave_retirada`).

Cada petición tiene un tiempo máximo por fase (conectar, enviar y cada lectura, 30 s), solo
reintenta si no puede conectar (dos veces) y no guarda respuestas de más de 200 MB.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, quote_plus

import httpx
import yaml

AQUI = Path(__file__).resolve().parent
FORMATO_INSTANTE = "%Y%m%dT%H%M%SZ"
PARAMETRO_CLAVE = "api_key"  # nombre del parámetro de la URL con la clave, si no dices otro
# Segundos por fase de la petición (conectar, enviar, cada lectura): una respuesta que llega
# despacio pero sin pausas largas puede tardar más en total.
TIEMPO_MAXIMO = 30
TAMANO_MAXIMO = 200 * 1024 * 1024  # bytes: una respuesta mayor no se guarda
CLAVE_MINIMA = 8  # caracteres: una clave más corta no se puede retirar de lo crudo sin riesgo
REINTENTOS = 2  # solo si no se puede conectar; un error HTTP no se reintenta


class HuecoSinCompletar(NotImplementedError):
    """Una pieza del kit que te toca escribir a ti."""

    def __init__(self, nombre: str, pista: str):
        super().__init__(f"hueco sin completar en {nombre}(): {pista}")
        self.nombre = nombre
        self.pista = pista


class ErrorDescarga(Exception):
    """Una fuente que no se ha podido descargar o convertir, con qué hacer."""


@dataclass(frozen=True)
class Instantanea:
    nombre: str
    crudo: Path
    csv: Path
    filas: int
    clave_retirada: bool = False  # la respuesta traía la clave de API y se ha cambiado por ***
    sin_cambios: bool = False  # la respuesta es la del crudo más reciente: no hay otra copia


# --- El hueco ---


def registros(nombre: str, datos: object) -> list[dict]:
    """Filas planas (un dict por fila, con valores de texto o números) de la respuesta de la
    fuente `nombre`. `datos` es el texto de la respuesta si la fuente es CSV y lo ya leído con
    `json.loads` (listas, dicts, números…) si es JSON."""
    if isinstance(datos, str):
        return _filas_csv(datos)
    raise HuecoSinCompletar(
        "registros",
        f"la fuente «{nombre}» responde en JSON: escribe en registros() de descargar.py cómo "
        "pasar su respuesta a una lista de filas planas (un dict por fila, sin listas ni dicts "
        f"dentro). Mira su forma en externas/crudo/{nombre}-….json; si tienes varias fuentes "
        "JSON, distínguelas por `nombre`. Después, make reconstruir la convierte sin descargarla "
        "otra vez.",
    )


def _filas_csv(texto: str) -> list[dict]:
    primera = texto.split("\n", 1)[0]
    separador = max(",;\t|", key=primera.count)
    return list(csv.DictReader(io.StringIO(texto, newline=""), delimiter=separador))


# --- Catálogo, entorno y manifiesto ---


def leer_catalogo(ruta: Path) -> dict:
    try:
        catalogo = yaml.safe_load(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErrorDescarga(f"no existe {ruta}: el catálogo de tus fuentes") from None
    except yaml.YAMLError as exc:
        raise ErrorDescarga(f"{ruta} no es YAML válido: {exc}") from None
    if not isinstance(catalogo, dict) or not isinstance(catalogo.get("fuentes"), list):
        raise ErrorDescarga(f"{ruta} debe tener «version: 1» y una lista «fuentes»")
    return catalogo


_AVISADOS: set[Path] = set()


def leer_env(ruta: Path) -> dict[str, str]:
    """Las variables NOMBRE=valor de un fichero .env (sin comentarios ni comillas). Con finales
    de línea de Windows (CRLF, el Bloc de notas) lo lee igual, pero avisa una vez."""
    variables: dict[str, str] = {}
    if not ruta.is_file():
        return variables
    texto = ruta.read_bytes().decode("utf-8")  # sin traducir los finales de línea
    if "\r" in texto and ruta not in _AVISADOS:
        _AVISADOS.add(ruta)
        print(
            f"AVISO {ruta}: tiene finales de línea de Windows (CRLF), quizá porque lo has "
            "guardado con el Bloc de notas. El kit lo lee, pero al cargarlo en la terminal cada "
            f"valor llevaría un retorno de carro. Arréglalo con: sed -i 's/\\r$//' {ruta} (y "
            "edítalo con nano o con VS Code desde WSL)",
            file=sys.stderr,
        )
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        nombre, valor = linea.removeprefix("export ").split("=", 1)
        variables[nombre.strip()] = valor.strip().strip("'\"")
    return variables


def _clave_api(fuente: dict, raiz: Path) -> str | None:
    variable = fuente.get("clave_api")
    if not variable:
        return None
    valor = os.environ.get(variable) or leer_env(raiz / ".env").get(variable)
    if not valor:
        raise ErrorDescarga(
            f"falta la clave de API: escríbela en la variable {variable} de .env (copia "
            ".env.ejemplo a .env si aún no lo tienes). La clave nunca se muestra ni se guarda."
        )
    return valor


def url_publica(fuente: dict) -> str:
    """La URL de la fuente con sus `parametros`, sin la clave de API (ni su parámetro, aunque
    alguien lo haya escrito en la url o en `parametros`)."""
    url = httpx.URL(fuente["url"]).copy_merge_params(fuente.get("parametros") or {})
    if fuente.get("clave_api"):
        url = url.copy_remove_param(fuente.get("parametro_clave", PARAMETRO_CLAVE))
    return str(url)


def retirar_clave(cuerpo: bytes, clave: str | None) -> tuple[bytes, bool]:
    """Lo crudo sin la clave de API: algunos proveedores repiten la petición en su respuesta
    (un campo «request» o «url»), y lo crudo se versiona. Cambia la clave, tal cual o escrita
    como en una URL, por ***; dice si la ha encontrado."""
    if not clave:
        return cuerpo, False
    formas_cortas = {clave, quote(clave, safe=""), quote_plus(clave), json.dumps(clave)[1:-1]}
    if len(clave) < CLAVE_MINIMA and any(f.encode() in cuerpo for f in formas_cortas if f):
        raise ErrorDescarga(
            f"la respuesta contiene el valor de tu clave de API, que tiene menos de {CLAVE_MINIMA} "
            "caracteres: cambiarlo por *** podría alterar datos legítimos que lo contengan, así "
            "que no se guarda nada. Pide al proveedor una clave más larga o quita de la petición "
            "lo que hace que la repita"
        )
    formas = {clave, quote(clave, safe=""), quote_plus(clave), json.dumps(clave)[1:-1]}
    retirada = False
    for forma in sorted(formas, key=len, reverse=True):
        b = forma.encode("utf-8")
        if b and b in cuerpo:
            cuerpo, retirada = cuerpo.replace(b, b"***"), True
    return cuerpo, retirada


def _manifiesto(raiz: Path) -> dict:
    ruta = raiz / "externas/manifiesto.json"
    if not ruta.is_file():
        return {"version": 1, "fuentes": {}}
    return json.loads(ruta.read_text(encoding="utf-8"))


def _guardar_manifiesto(raiz: Path, nombre: str, entrada: dict) -> None:
    m = _manifiesto(raiz)
    m.setdefault("fuentes", {})[nombre] = entrada
    ruta = raiz / "externas/manifiesto.json"
    temporal = ruta.with_suffix(".json.tmp")
    temporal.write_text(
        json.dumps(m, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporal.replace(ruta)


def huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


# --- Lo crudo ---


def _patron_crudo(nombre: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(nombre)}-(\d{{8}}T\d{{6}}Z)(?:-(\d+))?\.(csv|json)$")


def crudos(raiz: Path, nombre: str) -> list[Path]:
    """Las instantáneas crudas de una fuente, de la más antigua a la más reciente."""
    carpeta = raiz / "externas/crudo"
    patron = _patron_crudo(nombre)
    hallados = []
    for p in carpeta.glob(f"{nombre}-*") if carpeta.is_dir() else []:
        if m := patron.match(p.name):
            hallados.append(((m.group(1), int(m.group(2) or 1)), p))
    return [p for _, p in sorted(hallados)]


def _escribir_crudo(raiz: Path, nombre: str, formato: str, ahora: datetime, cuerpo: bytes) -> Path:
    carpeta = raiz / "externas/crudo"
    carpeta.mkdir(parents=True, exist_ok=True)
    instante = ahora.astimezone(UTC).strftime(FORMATO_INSTANTE)
    n = 1
    while True:
        sufijo = "" if n == 1 else f"-{n}"
        ruta = carpeta / f"{nombre}-{instante}{sufijo}.{formato}"
        try:
            with ruta.open("xb") as f:  # «x»: falla si ya existe, nunca sobrescribe
                f.write(cuerpo)
            return ruta
        except FileExistsError:
            n += 1


def _texto(cuerpo: bytes) -> str:
    try:
        return cuerpo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return cuerpo.decode("cp1252", errors="replace")


def _parece(cuerpo: bytes) -> str | None:
    inicio = _texto(cuerpo[:200]).lstrip()
    if inicio[:1] in ("{", "["):
        return "JSON"
    if inicio[:1] == "<":
        return "HTML o XML"
    return None


def _comprobar_formato(formato: str, cuerpo: bytes, tipo: str) -> None:
    """ErrorDescarga si lo recibido no es del formato que dice el catálogo."""
    tipo = tipo or "sin Content-Type"
    if not cuerpo.strip():
        raise ErrorDescarga(f"la respuesta llega vacía ({tipo}): revisa la url y sus parametros")
    if formato == "csv":
        llegado = _parece(cuerpo)
        if llegado:
            raise ErrorDescarga(
                f"se esperaba CSV (formato: csv) y ha llegado {llegado} ({tipo}): revisa la url "
                "o, si la fuente responde así, pon «formato: json» en fuentes.yml"
            )
        return
    try:
        json.loads(cuerpo)
    except ValueError:
        llegado = _parece(cuerpo) or "texto"
        raise ErrorDescarga(
            f"se esperaba JSON (formato: json) y ha llegado {llegado} ({tipo}): una página de "
            "error o de inicio de sesión suele llegar así; revisa la url, o pon «formato: csv»"
        ) from None


def _datos(formato: str, cuerpo: bytes) -> object:
    return _texto(cuerpo) if formato == "csv" else json.loads(cuerpo)


# --- Conversión a CSV ---


def _filas_planas(nombre: str, filas: object) -> list[dict]:
    if not isinstance(filas, list) or not all(isinstance(f, dict) for f in filas):
        raise ErrorDescarga(
            f"registros() debe devolver una lista de dicts (una fila plana por dict) y ha "
            f"devuelto {type(filas).__name__}"
        )
    if not filas:
        raise ErrorDescarga(
            "la respuesta no tiene filas: revisa la url, sus parametros o registros()"
        )
    for i, fila in enumerate(filas, start=1):
        for k, v in fila.items():
            if k is None:
                raise ErrorDescarga(f"la fila {i} trae más campos que la cabecera del CSV")
            if not isinstance(v, str | int | float | bool | None):
                raise ErrorDescarga(
                    f"registros() debe devolver filas planas: en la fila {i}, «{k}» es un "
                    f"{type(v).__name__}; sepáralo en columnas o en filas"
                )
    return filas


def _escribir_csv(ruta: Path, filas: list[dict]) -> None:
    columnas: dict[str, None] = {}
    for fila in filas:
        columnas.update(dict.fromkeys(fila))
    temporal = ruta.with_suffix(".csv.tmp")
    with temporal.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(columnas), lineterminator="\n", restval="")
        w.writeheader()
        w.writerows(filas)
    temporal.replace(ruta)


def _convertir(fuente: dict, raiz: Path, crudo: Path, entrada: dict) -> Instantanea:
    """Escribe externas/<nombre>.csv desde lo crudo y su entrada del manifiesto. Si registros()
    falla, la entrada queda sin CSV (lo crudo ya está guardado) y el error sigue."""
    nombre = fuente["nombre"]
    formato = fuente.get("formato")
    if formato not in ("csv", "json"):
        raise ErrorDescarga(f"«formato» {formato!r} no vale: usa csv o json en fuentes.yml")
    try:
        datos = _datos(formato, crudo.read_bytes())
    except ValueError:
        _guardar_manifiesto(raiz, nombre, {**entrada, "sha256_csv": None, "filas": None})
        raise ErrorDescarga(
            f"{crudo.name} no se puede leer como {formato}: ¿has cambiado «formato»?"
        ) from None
    try:
        filas = _filas_planas(nombre, registros(nombre, datos))
    except (HuecoSinCompletar, ErrorDescarga):
        _guardar_manifiesto(raiz, nombre, {**entrada, "sha256_csv": None, "filas": None})
        raise
    except Exception as exc:  # un fallo de tu registros() (KeyError, TypeError…) o un JSON roto
        _guardar_manifiesto(raiz, nombre, {**entrada, "sha256_csv": None, "filas": None})
        raise ErrorDescarga(
            f"registros() falla con {type(exc).__name__}: {exc}; corrígela y ejecuta make "
            "reconstruir (lo crudo ya está guardado)"
        ) from None
    destino = raiz / f"externas/{nombre}.csv"
    _escribir_csv(destino, filas)
    entrada = {**entrada, "sha256_csv": huella(destino), "filas": len(filas)}
    _guardar_manifiesto(raiz, nombre, entrada)
    return Instantanea(nombre, crudo, destino, len(filas), bool(entrada.get("clave_retirada")))


def _entrada(fuente: dict, crudo: Path, descargado: datetime) -> dict:
    return {
        "url": url_publica(fuente),
        "descargado": descargado.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "crudo": f"crudo/{crudo.name}",
        "sha256_crudo": huella(crudo),
        "licencia": fuente.get("licencia"),
        "atribucion": fuente.get("atribucion"),
    }


# --- Descarga ---


def _error_http(codigo: int, fuente: dict) -> str:
    if codigo in (401, 403):
        variable = fuente.get("clave_api")
        donde = (
            f"revisa la variable {variable} de .env"
            if variable
            else ("esta fuente pide clave: añade «clave_api» con el nombre de una variable de .env")
        )
        return f"HTTP {codigo}: el proveedor no acepta la petición sin una clave válida ({donde})"
    if codigo == 404:
        return "HTTP 404: no existe esa dirección; revisa la url y sus parametros en fuentes.yml"
    if codigo == 429:
        return "HTTP 429: demasiadas peticiones seguidas; espera unos minutos y repite"
    if codigo >= 500:
        return (
            f"HTTP {codigo}: falla el servidor del proveedor; reinténtalo más tarde (tu "
            "instantánea anterior, si la hay, sigue valiendo)"
        )
    return f"HTTP {codigo}: respuesta inesperada del proveedor; revisa la url y sus parametros"


def descargar(fuente: dict, cliente: httpx.Client, raiz: Path, ahora: datetime) -> Instantanea:
    """Descarga una fuente y guarda su instantánea (crudo, CSV y manifiesto) bajo raiz/externas.
    ErrorDescarga si no se puede; HuecoSinCompletar si falta completar registros() (lo crudo
    queda guardado)."""
    raiz = Path(raiz)
    for campo in ("nombre", "url", "formato"):
        if not fuente.get(campo):
            raise ErrorDescarga(
                f"falta «{campo}» en fuentes.yml (make comprobar revisa el catálogo)"
            )
    formato = fuente["formato"]
    if formato not in ("csv", "json"):
        raise ErrorDescarga(f"formato {formato!r} desconocido: usa csv o json")
    parametros = dict(fuente.get("parametros") or {})
    clave = _clave_api(fuente, raiz)
    if clave:
        parametros[fuente.get("parametro_clave", PARAMETRO_CLAVE)] = clave
    try:
        with cliente.stream("GET", fuente["url"], params=parametros) as r:
            if not r.is_success:
                raise ErrorDescarga(_error_http(r.status_code, fuente))
            tipo = r.headers.get("content-type", "")
            trozos, total = [], 0
            for trozo in r.iter_bytes():
                total += len(trozo)
                if total > TAMANO_MAXIMO:
                    raise ErrorDescarga(
                        f"la respuesta pasa de {TAMANO_MAXIMO // (1024 * 1024)} MB: pide menos "
                        "(parametros: un periodo o un ámbito más pequeño) o divídela en fuentes"
                    )
                trozos.append(trozo)
            contenido = b"".join(trozos)
    except httpx.TimeoutException:
        raise ErrorDescarga(
            f"el proveedor no responde en {TIEMPO_MAXIMO} s; reinténtalo más tarde"
        ) from None
    except httpx.TransportError as exc:
        raise ErrorDescarga(
            f"no se puede conectar con {httpx.URL(fuente['url']).host} ({type(exc).__name__}): "
            "¿tienes red? Sin red, make reconstruir rehace los CSV desde lo crudo"
        ) from None
    except (httpx.InvalidURL, httpx.UnsupportedProtocol):
        raise ErrorDescarga("la url no es válida: revísala en fuentes.yml") from None
    except httpx.TooManyRedirects:
        raise ErrorDescarga("la url redirige demasiadas veces: revísala en fuentes.yml") from None
    except httpx.HTTPError as exc:  # p. ej. DecodingError: respuesta comprimida rota
        raise ErrorDescarga(
            f"la respuesta del proveedor no se puede leer ({type(exc).__name__}); reinténtalo "
            "más tarde"
        ) from None
    _comprobar_formato(formato, contenido, tipo)
    cuerpo, retirada = retirar_clave(contenido, clave)
    anterior = _igual_al_ultimo(raiz, fuente["nombre"], formato, cuerpo)
    if anterior is not None:
        # La misma respuesta que la última: ni otra copia en git ni otra versión de los datos.
        crudo, descargado = anterior
        entrada = _entrada(fuente, crudo, descargado)
        previa = _manifiesto(raiz).get("fuentes", {}).get(fuente["nombre"]) or {}
        if retirada or previa.get("clave_retirada"):
            entrada["clave_retirada"] = True
        inst = _convertir(fuente, raiz, crudo, entrada)
        return Instantanea(inst.nombre, inst.crudo, inst.csv, inst.filas, inst.clave_retirada, True)
    crudo = _escribir_crudo(raiz, fuente["nombre"], formato, ahora, cuerpo)
    (raiz / "externas").mkdir(exist_ok=True)
    entrada = _entrada(fuente, crudo, ahora)
    if retirada:
        entrada["clave_retirada"] = True
    return _convertir(fuente, raiz, crudo, entrada)


def _igual_al_ultimo(raiz: Path, nombre: str, formato: str, cuerpo: bytes):
    """(crudo, instante de su descarga) si el crudo más reciente de la fuente tiene estos mismos
    bytes y su formato; None si no."""
    hallados = crudos(raiz, nombre)
    if not hallados or not hallados[-1].name.endswith(f".{formato}"):
        return None
    ultimo = hallados[-1]
    if huella(ultimo) != hashlib.sha256(cuerpo).hexdigest():
        return None
    previa = _manifiesto(raiz).get("fuentes", {}).get(nombre) or {}
    if previa.get("crudo") == f"crudo/{ultimo.name}" and previa.get("descargado"):
        instante = datetime.strptime(previa["descargado"], "%Y-%m-%dT%H:%M:%SZ")
    else:
        instante = datetime.strptime(_patron_crudo(nombre).match(ultimo.name).group(1),
                                     FORMATO_INSTANTE)  # fmt: skip
    return ultimo, instante.replace(tzinfo=UTC)


# --- Reconstrucción sin red ---


def _reconstruir_fuente(fuente: dict, raiz: Path, previa: dict | None) -> str:
    """Las líneas (OK, AVISO o FALLO) de reconstruir una fuente desde su crudo más reciente."""
    nombre = fuente["nombre"]
    hallados = crudos(raiz, nombre)
    if not hallados:
        return f"AVISO {nombre}: no hay nada en externas/crudo/ (make descargar FUENTE={nombre})"
    crudo = hallados[-1]
    lineas = []
    if previa and previa.get("crudo") == f"crudo/{crudo.name}":
        if previa.get("sha256_crudo") != huella(crudo):
            return (
                f"FALLO {nombre}: la huella de {crudo.name} no cuadra con la del manifiesto: "
                "lo crudo no se edita; recupera el versionado (git restore externas/crudo) "
                "o descarga otra instantánea"
            )
        descargado = datetime.strptime(previa["descargado"], "%Y-%m-%dT%H:%M:%SZ")
        retirada = bool(previa.get("clave_retirada"))
    else:
        lineas.append(
            f"AVISO {nombre}: instantánea sin entrada en el manifiesto ({crudo.name}): no la "
            "descargó el kit; se anota con la fecha de su nombre y la huella de hoy"
        )
        instante = _patron_crudo(nombre).match(crudo.name).group(1)
        descargado = datetime.strptime(instante, FORMATO_INSTANTE)
        retirada = False
    entrada = _entrada(fuente, crudo, descargado.replace(tzinfo=UTC))
    if retirada:
        entrada["clave_retirada"] = True
    inst = _convertir(fuente, raiz, crudo, entrada)
    lineas.append(f"OK {nombre}: {inst.filas} filas en externas/{nombre}.csv (desde {crudo.name})")
    return "\n".join(lineas)


def reconstruir(raiz: Path, catalogo: dict | None = None) -> int:
    """Rehace externas/<nombre>.csv de cada fuente desde su crudo más reciente, sin red. Un crudo
    cuya huella no cuadra con la del manifiesto no se convierte. Devuelve el número de FALLO."""
    raiz = Path(raiz)
    catalogo = catalogo or leer_catalogo(raiz / "fuentes.yml")
    manifiesto = _manifiesto(raiz).get("fuentes", {})
    fallos = 0
    for fuente in catalogo["fuentes"]:
        nombre = fuente.get("nombre", "?")
        try:
            linea = _reconstruir_fuente(fuente, raiz, manifiesto.get(nombre))
        except (HuecoSinCompletar, ErrorDescarga) as exc:
            linea = f"FALLO {nombre}: {exc}"
        except Exception as exc:  # catálogo mal escrito, manifiesto editado…
            linea = (
                f"FALLO {nombre}: no se puede reconstruir ({type(exc).__name__}: {exc}); "
                "make comprobar revisa el catálogo"
            )
        for parte in linea.split("\n"):
            print(_sin_clave(parte, fuente, raiz))
        fallos += sum(p.startswith("FALLO") for p in linea.split("\n"))
    return fallos


# --- Línea de órdenes ---


def _sin_clave(texto: str, fuente: dict, raiz: Path) -> str:
    variable = fuente.get("clave_api")
    valor = variable and (os.environ.get(variable) or leer_env(raiz / ".env").get(variable))
    if not valor:
        return texto
    for forma in sorted({valor, quote(valor, safe=""), quote_plus(valor)}, key=len, reverse=True):
        texto = texto.replace(forma, "***")
    return texto


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Descarga las fuentes externas de fuentes.yml.")
    ap.add_argument("--raiz", type=Path, default=Path("."), help="carpeta con externas/ y .env")
    ap.add_argument("--fuentes", type=Path, default=None, help="catálogo (raiz/fuentes.yml)")
    ap.add_argument("--fuente", help="descarga solo esta fuente")
    ap.add_argument("--reconstruir", action="store_true", help="rehace los CSV sin red")
    args = ap.parse_args(argv)
    # Una ruta con ~ que el shell no ha expandido (zsh no lo hace tras «=»): la de tu carpeta.
    args.raiz = args.raiz.expanduser()
    if args.fuentes is not None:
        args.fuentes = args.fuentes.expanduser()
    try:
        catalogo = leer_catalogo(args.fuentes or args.raiz / "fuentes.yml")
    except ErrorDescarga as exc:
        print(f"FALLO {exc}")
        return 1
    if args.reconstruir:
        return 1 if reconstruir(args.raiz, catalogo) else 0
    fuentes = catalogo["fuentes"]
    if args.fuente:
        fuentes = [f for f in fuentes if f.get("nombre") == args.fuente]
        if not fuentes:
            print(f"FALLO no hay ninguna fuente «{args.fuente}» en el catálogo")
            return 1
    fallos = 0
    ahora = datetime.now(UTC)
    cabeceras = {"User-Agent": "l02-kit (laboratorio de inteligencia de negocio)"}
    transporte = httpx.HTTPTransport(retries=REINTENTOS)
    with httpx.Client(
        timeout=TIEMPO_MAXIMO, follow_redirects=True, headers=cabeceras, transport=transporte
    ) as cliente:
        for fuente in fuentes:
            nombre = fuente.get("nombre", "?")
            try:
                inst = descargar(fuente, cliente, args.raiz, ahora)
            except (HuecoSinCompletar, ErrorDescarga) as exc:
                print(_sin_clave(f"FALLO {nombre}: {exc}", fuente, args.raiz))
                fallos += 1
                continue
            except Exception as exc:  # red de seguridad: una fuente nunca para a las demás
                print(
                    _sin_clave(
                        f"FALLO {nombre}: error inesperado ({type(exc).__name__}: {exc})",
                        fuente,
                        args.raiz,
                    )
                )
                fallos += 1
                continue
            if inst.sin_cambios:
                print(
                    f"OK {nombre}: sin cambios desde {inst.crudo.name} (la misma respuesta): no "
                    f"se guarda otra copia; {inst.filas} filas en externas/{nombre}.csv"
                )
            else:
                print(
                    f"OK {nombre}: {inst.filas} filas en externas/{nombre}.csv "
                    f"(crudo: {inst.crudo.name})"
                )
            if inst.clave_retirada:
                print(
                    f"AVISO {nombre}: la respuesta repetía tu clave de API; en lo crudo se ha "
                    "cambiado por *** (manifiesto: clave_retirada) para que no llegue a git"
                )
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
