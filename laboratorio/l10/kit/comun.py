"""Lo común del kit del laboratorio L10: la ruta del kit del L3, la conexión de solo lectura a tu
base, l10.yml, tu definicion.yml, las consultas que admite el kit, los tipos de las piezas
(FilaBala, Conclusion, Tarjeta y Parrafo, con los mismos campos que en la parte guiada), las cifras
en español, la paleta, los veredictos (OK, AVISO o FALLO) y la búsqueda de secretos. Lo usan
comprobar_l10.py (make comprobar), bala_kit.py (make bala), sensibilidad_kit.py (make
sensibilidad), informe_kit.py (make informe) y cuadro.py (make app).

Ningún mensaje muestra un valor de tus datos ni un secreto: nombran la parte, el fichero, la
línea, la clave del YAML, la función, la prueba y la regla. Lo que sale de tus datos (la bala, la
banda, la conclusión, el informe) va a tus ficheros de salida/, y la conclusión de tu what-if, a
tu terminal con make sensibilidad."""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import NamedTuple

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
# Toda conexión del kit es de solo lectura, y ninguna consulta tarda más de 60 s.
SOLO_LECTURA = "-c default_transaction_read_only=on -c statement_timeout=60000"
TIEMPO_MAX_S = 60
PARTES = ("bala", "sensibilidad", "informe")
MARCA = "COMPLETA"
L10_YML = "l10.yml"
NOTA = "nota.md"
PIEZAS_PY = "piezas.py"
PRUEBAS_PY = "pruebas_piezas.py"
SALIDA = "salida"
PUERTO_POR_OMISION = 8051
# Los de la plataforma (Dash, Superset y Dagster): make app nunca los usa.
PUERTOS_RESERVADOS = {3000: "Dagster", 8050: "Dash", 8088: "Superset"}
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET|API_KEY)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
NO_REVISAR = {".venv", "target", "logs", "__pycache__", ".git", SALIDA}
# Lo que una consulta del kit no puede llevar: solo lee (la sesión de solo lectura lo impide
# además en la base). Como palabras clave, no como nombres: «comment» o «lock» pueden ser
# columnas («select comment from t», «where lock = 1»); detrás de un nombre de columna viene una
# coma, un operador, from, as… Las órdenes que escriben con una forma fija (delete from, insert
# into, update … set, for update) se buscan con esa forma.
_COMO_NOMBRE = (
    r"(?!\s*(?:$|[,)=<>+\-*/|.:]|::|from\b|as\b|is\b|and\b|or\b|in\b|not\b|between\b|like\b"
    r"|ilike\b|asc\b|desc\b|order\b|group\b|where\b|having\b|limit\b|then\b|else\b|end\b"
    r"|when\b|on\b|join\b|union\b|nulls\b))"
)
ESCRIBE = re.compile(
    r"\b(delete)\s+from\b|\b(insert)\s+into\b|\b(merge)\s+into\b"
    r"|\b(update)\s+(?!from\b|as\b|is\b)[\w.\"]+\s+(?:as\s+\w+\s+)?set\b"
    r"|\bfor\s+(?:no\s+key\s+)?(update)\b|\bfor\s+(?:key\s+)?(share)\b"
    r"|(?<![.\w])(drop|alter|create|truncate|grant|revoke|copy|call|vacuum|lock|refresh|comment"
    r"|reindex|cluster|security|listen|notify|prepare|execute|discard)\b" + _COMO_NOMBRE,
    re.I,
)
# Funciones que cambian la sesión (podrían apagar la solo lectura o el tiempo máximo) o escriben
# aunque vayan dentro de un select; también con el nombre entre comillas ("pg_sleep"(1)).
FUNCIONES_PROHIBIDAS = re.compile(
    r"\b(set_config|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile"
    r"|pg_advisory\w*|pg_try_advisory\w*|pg_sleep\w*|setval|nextval|lo_\w+|dblink\w*|pg_file_write|pg_notify)"
    r"\"?\s*\(",
    re.I,
)
# Lo que deja efectos fuera de la transacción de solo lectura (ranuras de replicación,
# estadísticas…) o ejecuta SQL de un texto, por su comienzo («*» es cualquier trozo del nombre):
# la misma lista que el kit del L9.
FUNCIONES_CON_EFECTOS: tuple[str, ...] = (
    "DBLINK", "PG_READ", "LO_", "NEXTVAL", "SETVAL", "PG_TERMINATE_BACKEND", "PG_CANCEL_BACKEND",
    "PG_ADVISORY", "PG_TRY_ADVISORY",
    "QUERY_TO_XML*", "TABLE_TO_XML*", "CURSOR_TO_XML*", "DATABASE_TO_XML*", "SCHEMA_TO_XML*",
    "TS_STAT", "TS_REWRITE",
    "PG_CREATE_*_SLOT", "PG_DROP_REPLICATION_SLOT", "PG_COPY_*_SLOT", "PG_REPLICATION_ORIGIN_*",
    "PG_LOGICAL_*", "PG_REPLICATION_SLOT_*", "PG_CREATE_RESTORE_POINT",
    "PG_STAT_RESET*", "PG_RELOAD_CONF", "PG_ROTATE_LOGFILE", "PG_SWITCH_WAL", "PG_PROMOTE",
    "PG_BACKUP_*", "SET_CONFIG", "PG_NOTIFY", "PG_LS_*", "PG_FILE_*",
)  # fmt: skip


# --- Errores que se explican sin traza ------------------------------------------------------------


class Problema(ValueError):
    """Algo que el kit explica en una línea (sin traza): qué falta y qué hacer."""


class HuecoSinCompletar(Problema):
    """Un «COMPLETA» de l10.yml, una marca «# COMPLETA:» de piezas.py o un «<…>» de la nota: lo
    que aún tienes que escribir."""

    def __init__(self, donde: str, pista: str):
        super().__init__(f"sin completar: {donde}: {pista}")


# --- Los tipos de las piezas (los mismos campos que en la parte guiada) --------------------------


@dataclass(frozen=True)
class FilaBala:
    objetivo_id: str
    kpi: str
    nombre: str
    unidad: str
    base: float | None
    actual: float | None
    meta_kpi: float | None
    tramos: tuple[float, float] | None  # valores del KPI donde empiezan el ámbar y el verde
    cumple: bool | None
    provisional: bool


@dataclass(frozen=True)
class Conclusion:
    signo: str  # sube, baja, sin_cambio, depende o sin_dato
    minimo: float | None
    central: float | None
    maximo: float | None


@dataclass(frozen=True)
class Tarjeta:
    objetivo_id: str
    enunciado: str
    indice: float | None
    semaforo: str
    texto: str
    guardarrailes_ok: bool | None
    logrado: bool | None
    pendiente: str  # los id de los KPI sin dato, separados por comas
    datos_completos: bool = True
    sin_dato: str = ""  # los nombres legibles de esos KPI


@dataclass(frozen=True)
class Parrafo:
    titulo: str
    texto: str


# Las constantes de piezas.py, como en la plantilla: el kit juzga con estas, no con las tuyas (si
# cambias una, comprobar_pieza da FALLO: «no cambies …»).
CONSTANTES_PIEZAS: dict[str, dict[str, object]] = {
    "bala": {"OPACIDADES": (0.05, 0.28, 0.47)},
    "sensibilidad": {"TOLERANCIA_SIGNO": 1e-6},
    "informe": {
        "TITULO": "Lo que no se puede afirmar todavía",
        "FRASE_CAUSAS": (
            "Este informe no atribuye las variaciones a ninguna causa: medir el efecto de una "
            "acción pide compararla con un grupo de control (capítulo 20)."
        ),
        "FRASE_SUPUESTO": (
            "El what-if usa una elasticidad supuesta, no medida: su pestaña enseña cuánto depende "
            "la conclusión de ese supuesto."
        ),
        "VOCABULARIO_CAUSAL": (
            "debido a",
            "debido al",
            "debida a",
            "debida al",
            "debidos a",
            "debidos al",
            "debidas a",
            "debidas al",
            "gracias a",
            "gracias al",
            "a causa de",
            "a causa del",
            "por culpa de",
            "por culpa del",
            "se debe a",
            "se debe al",
            "se deben a",
            "se deben al",
            "provocó",
            "provocaron",
            "provocado",
            "provocada",
            "provocados",
            "provocadas",
            "causó",
            "causaron",
            "causado",
            "causada",
            "causados",
            "causadas",
            "impulsado por",
            "impulsada por",
            "impulsados por",
            "impulsadas por",
            "porque",
        ),
    },
}


# --- Cifras, orden y paleta -----------------------------------------------------------------------

TEXTO_SEMAFORO = {"verde": "Verde", "ambar": "Ámbar", "rojo": "Rojo", "sin_datos": "Sin datos"}
# Decimales por unidad (la de cada KPI en tu definicion.yml): euros con dos, el resto con uno
# salvo los recuentos; una unidad que el kit no conoce, con dos.
DECIMALES_UNIDAD = {"eur": 2, "puntos": 1, "dias": 1, "conteo": 0}
# Unidad de cada KPI como se escribe en el título de su bala; las demás, tal cual.
UNIDAD_LEGIBLE = {"eur": "€", "ratio": "%", "dias": "días", "puntos": "puntos", "conteo": "número"}


def _nulo(v):
    """None si v es un nulo (None, NaN o pd.NA): las columnas de pandas los traen así."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    try:
        import pandas as pd

        if v is pd.NA or v is pd.NaT:
            return None
    except ImportError:  # pragma: no cover - el kit trae pandas
        pass
    return v


def _bool(v):
    v = _nulo(v)
    return None if v is None else bool(v)


def orden_objetivo(oid: str):
    """Clave de orden de un id de objetivo: H2 antes que H10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(oid))]


def redondear(x: float, decimales: int) -> float:
    """Redondeo comercial (0,5 hacia arriba) y sin «-0»."""
    q = Decimal(1).scaleb(-decimales)
    v = float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))
    return 0.0 if v == 0 else v


def numero_es(x: float, decimales: int = 2) -> str:
    """Un número con separador de miles «.» y coma decimal: 1.234,50."""
    texto = f"{x:,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def cifra(x, tipo: str, unidad: str, con_signo: bool = False, decimales: int | None = None) -> str:
    """Cifra de un criterio según su tipo y la unidad del KPI: variaciones relativas y unidades
    «ratio» en % (en puntos porcentuales si es una variación absoluta de un ratio); euros con dos
    decimales; el resto con los de DECIMALES_UNIDAD."""
    x = _nulo(x)
    if x is None:
        return "sin dato"
    x = float(x)
    if tipo == "variacion_relativa" or unidad == "ratio":
        dec, valor = 1, 100 * x
        sufijo = " p. p." if tipo == "variacion_absoluta" else " %"
    else:
        dec = decimales if decimales is not None else DECIMALES_UNIDAD.get(unidad, 2)
        valor = x
        sufijo = " €" if unidad == "eur" else ""
    valor = redondear(valor, dec)
    signo = "+" if con_signo and valor >= 0 else ""
    return f"{signo}{numero_es(valor, dec)}{sufijo}"


# La paleta del libro, validada para daltonismo: el semáforo usa colores con nombre y siempre su
# texto (el color nunca es la única señal).
PALETA = {
    "oceano": "#0b4f6c",
    "arena": "#e9c46a",
    "volcan": "#9b2226",
    "laurisilva": "#2a9d8f",
    "bruma": "#f4f1ea",
    "tinta": "#1c2b33",
    "categorica": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#4a3aa7"],
}
_CLAVE_SEMAFORO = {"verde": "laurisilva", "ambar": "arena", "rojo": "volcan", "sin_datos": "bruma"}
FUENTE = '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'


def colores_semaforo(p: dict) -> dict[str, str]:
    """Colores del semáforo de la paleta recibida."""
    return {estado_: p[clave] for estado_, clave in _CLAVE_SEMAFORO.items()}


def contorno(p: dict) -> str:
    """Color de las marcas y los contornos: la tinta, que contrasta con el fondo."""
    return p["tinta"]


def plantilla(p: dict) -> dict:
    """Plantilla de Plotly con la paleta: colores, fuente, fondo y coma decimal."""
    return {
        "layout": {
            "colorway": p["categorica"],
            "font": {"family": FUENTE, "color": p["tinta"]},
            "paper_bgcolor": p["bruma"],
            "plot_bgcolor": p["bruma"],
            "separators": ", ",
        }
    }


# --- Rutas ----------------------------------------------------------------------------------------


_CASA = re.compile(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)")


def casa(ruta: str) -> Path:
    """Una ruta con ~, $HOME o ${HOME} al principio, que el shell no ha expandido (zsh no lo hace
    tras «=»; en l10.yml no pasa por ningún shell): tu carpeta personal."""
    return Path(_CASA.sub(lambda _: str(Path.home()), ruta, count=1))


def kit_l3() -> Path:
    """El kit del L3 (L3_KIT; por omisión, ../l03-kit): solo se lee su .env, la conexión."""
    ruta = casa(os.environ.get("L3_KIT") or L3_POR_OMISION)
    return ruta if ruta.is_absolute() else (KIT / ruta).resolve()


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException | str) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


PISTA_COMILLAS = 'escribe entre comillas los textos con «: » ("precio: por kilo")'


def no_es_yaml(nombre: str, texto: str, exc: BaseException) -> str:
    """«<nombre>: no es YAML válido (motivo)» y, si el error está en una línea con «: » dentro de
    un texto, la línea y que va entre comillas."""
    mensaje = f"{nombre}: no es YAML válido ({sin_literales(_primera(exc))})"
    marca = getattr(exc, "problem_mark", None)
    if marca is None:
        return mensaje
    lineas = texto.splitlines()
    linea = lineas[marca.line] if marca.line < len(lineas) else ""
    if re.search(r":\s+[<>!=]", linea) or "mapping values" in str(getattr(exc, "problem", "")):
        mensaje += f" en la línea {marca.line + 1}: {PISTA_COMILLAS}"
    else:
        mensaje += f" en la línea {marca.line + 1}"
    return mensaje


def leer_env(ruta: Path) -> dict[str, str]:
    """Variables NOMBRE=valor de un .env (sin expandir nada)."""
    if not ruta.is_file():
        return {}
    variables = {}
    for linea in ruta.read_bytes().decode("utf-8", errors="replace").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        nombre, valor = linea.removeprefix("export ").split("=", 1)
        variables[nombre.strip()] = valor.strip().strip("'\"")
    return variables


def secretos() -> dict[str, str]:
    """Valor → de dónde viene («PROYECTO_CLAVE del .env del L3»): las claves secretas del .env
    del L3 y las del entorno (contraseñas, sales, tokens, claves de API)."""
    encontrados = {}
    for nombre, valor in leer_env(kit_l3() / ".env").items():
        if CLAVES_SECRETAS.search(nombre) and len(valor) >= MINIMO_SECRETO:
            encontrados.setdefault(valor, f"{nombre} del .env del L3")
    for nombre, valor in os.environ.items():
        if CLAVES_SECRETAS.search(nombre) and len(valor) >= MINIMO_SECRETO:
            encontrados.setdefault(valor, f"{nombre} del entorno")
    return encontrados


def sin_secretos(texto: str, valores: Iterable[str] | None = None) -> str:
    valores = secretos() if valores is None else valores
    for v in sorted(valores, key=len, reverse=True):
        texto = texto.replace(v, "***")
    return URL_CON_CREDENCIALES.sub(lambda m: m.group(0).split("://")[0] + "://***@", texto)


LITERAL = re.compile(r"\"[^\"]*\"|'[^']*'|«[^»]*»")


def sin_literales(texto: str) -> str:
    """Un mensaje sin los literales entre comillas (pueden ser valores de tus datos)."""
    return LITERAL.sub("…", texto)


def parametros_conexion() -> dict[str, str]:
    """La base «proyecto» del kit del L3 (las variables PROYECTO_* de su .env, que make lee)."""
    if not os.environ.get("PROYECTO_CLAVE"):
        raise Problema(
            "falta la variable PROYECTO_CLAVE: está en el .env del kit del L3; ejecuta las órdenes "
            "con make, que lo lee de L3_KIT (por omisión, ../l03-kit)"
        )
    return {
        "host": os.environ.get("PROYECTO_HOST", "127.0.0.1"),
        "port": os.environ.get("PROYECTO_PUERTO", "5440"),
        "user": os.environ.get("PROYECTO_USUARIO", "proyecto"),
        "password": os.environ["PROYECTO_CLAVE"],
        "dbname": os.environ.get("PROYECTO_BASE", "proyecto"),
    }


def conectar():
    """Una conexión de solo lectura a tu base, con 60 s como mucho por consulta: cualquier
    escritura falla. Lleva una sal al azar (no la tuya, que el kit no lee) para que las vistas de
    staging que la piden se puedan leer: sus seudónimos no son los reales."""
    import secrets as azar

    import psycopg

    con = psycopg.connect(
        **parametros_conexion(), connect_timeout=10, options=SOLO_LECTURA, autocommit=True
    )
    con.execute("select set_config('proyecto.sal', %s, false)", (azar.token_hex(32),))
    return con


class SinBase(Problema):
    """No se pudo conectar con tu base (el mensaje ya dice por qué, sin secretos)."""


class Conexion:
    """La conexión de solo lectura de conectar(), abierta la primera vez que una parte la pide
    (y no antes: una parte sin completar no conecta) y una sola vez para todas. Si no se puede
    abrir, SinBase, también en las llamadas siguientes."""

    def __init__(self, abrir: Callable | None = None):
        self._abrir = abrir or conectar
        self.con = None
        self.error: SinBase | None = None

    def __call__(self):
        import psycopg

        if self.error is not None:
            raise self.error
        if self.con is None:
            try:
                self.con = self._abrir()
            except (Problema, psycopg.Error) as exc:
                self.error = SinBase(error_de_base(exc))
                raise self.error from None
        return self.con

    def cerrar(self) -> None:
        if self.con is not None:
            self.con.close()
            self.con = None


def error_de_base(exc: BaseException) -> str:
    """Un error de la base en una línea, sin secretos ni literales."""
    import psycopg

    texto = sin_secretos(_primera(exc))
    if isinstance(exc, (Problema, psycopg.OperationalError)):
        return f"no se pudo conectar: {texto}: ¿está levantada la base (make base en el L3)?"
    return f"la base respondió con un error ({type(exc).__name__}): {sin_literales(texto)}"


def num(x: float) -> str:
    """Un número con coma decimal y sin ceros de más (0,3; 60)."""
    return f"{x:g}".replace(".", ",")


def lineas_yaml(texto: str) -> dict[tuple, int]:
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("whatif", "sql")."""
    lineas: dict[tuple, int] = {}

    def recorrer(nodo, ruta):
        if isinstance(nodo, yaml.MappingNode):
            for clave, valor in nodo.value:
                sub = (*ruta, clave.value)
                lineas[sub] = clave.start_mark.line + 1
                recorrer(valor, sub)
        elif isinstance(nodo, yaml.SequenceNode):
            for i, valor in enumerate(nodo.value):
                lineas[(*ruta, i)] = valor.start_mark.line + 1
                recorrer(valor, (*ruta, i))

    try:
        recorrer(yaml.compose(texto), ())
    except yaml.YAMLError:
        pass
    return lineas


def donde(nombre: str, lineas: dict[tuple, int], *ruta) -> str:
    """«fichero, línea N» de la clave más cercana a «ruta» que tiene línea, o solo el fichero."""
    n = next((lineas[ruta[:i]] for i in reversed(range(1, len(ruta) + 1)) if ruta[:i] in lineas),
             None)  # fmt: skip
    return f"{nombre}, línea {n}" if n else nombre


# El marcador de la plantilla: un valor que es «COMPLETA» o empieza por «COMPLETA:» (con o sin
# comillas), no un dato que lo lleva dentro (un estado 'COMPLETADO', una «INCOMPLETA», un literal
# 'COMPLETA', de una lista de SQL partida en líneas).
MARCADOR = re.compile(r"(?:^\s*(?:-\s+)?|:\s+)[\"']?" + MARCA + r"(?=:|[\"']\s*(?:$|#)|\s*$|\s+#)")


def es_marcador(valor) -> bool:
    """Si un valor de un YAML es el marcador de la plantilla («COMPLETA» o «COMPLETA: …»)."""
    if not isinstance(valor, str):
        return False
    v = valor.strip()
    return v == MARCA or v.startswith(f"{MARCA}:")


def marcas(texto: str) -> list[tuple[int, str]]:
    """(línea, pista en imperativo) de cada marcador de la plantilla fuera de un comentario."""
    salida = []
    for n, linea in enumerate(texto.splitlines(), 1):
        m = MARCADOR.search(linea)
        if m and not linea.lstrip().startswith("#"):
            pista = re.sub(r"\s+#.*$", "", linea[m.end() :]).lstrip(":").strip()
            pista = pista.rstrip("\"'").strip()
            salida.append((n, f"escribe {pista}" if pista else "cambia el COMPLETA por lo tuyo"))
    return salida


def con_marcador(nodo) -> bool:
    """Si a un árbol de YAML (mapas, listas, claves y valores) le queda un marcador."""
    if isinstance(nodo, dict):
        return any(es_marcador(k) or con_marcador(v) for k, v in nodo.items())
    if isinstance(nodo, list):
        return any(con_marcador(v) for v in nodo)
    return es_marcador(nodo)


# --- Veredictos ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Veredicto:
    nivel: str  # OK, AVISO o FALLO
    que: str
    mensaje: str
    sin_completar: bool = field(default=False, compare=False)

    def __str__(self) -> str:
        return f"{self.nivel} {self.que}: {self.mensaje}"


def _ok(que, mensaje):
    return Veredicto("OK", que, mensaje)


def _aviso(que, mensaje):
    return Veredicto("AVISO", que, mensaje)


def _fallo(que, mensaje):
    return Veredicto("FALLO", que, mensaje)


def _hueco(que, donde_: str, pista: str):
    return Veredicto("FALLO", que, str(HuecoSinCompletar(donde_, pista)), sin_completar=True)


def de_problema(que: str, exc: Problema) -> Veredicto:
    """El FALLO de un Problema; «sin completar» si es un hueco."""
    return Veredicto(
        "FALLO", que, sin_secretos(str(exc)), sin_completar=isinstance(exc, HuecoSinCompletar)
    )


# --- Las consultas del kit (el analizador del kit del L9, copiado) -------------------------------


class SinCerrar(ValueError):
    def __init__(self, linea: int):
        super().__init__(f"literal o comentario sin cerrar (desde la línea {linea})")
        self.linea = linea


class DolarSuelto(SinCerrar):
    """Un «$» que empieza algo que no es una etiqueta $…$ (p. ej., $1): no se admite."""

    def __init__(self, linea: int):
        ValueError.__init__(self, f"un «$» suelto (línea {linea})")
        self.linea = linea


# Etiqueta de un cuerpo $…$, como en PostgreSQL: letras (también ≥ U+0080), «_» y, salvo la
# primera, cifras.
_DOLAR = re.compile(r"\$([A-Za-z_\u0080-\U0010ffff][A-Za-z0-9_\u0080-\U0010ffff]*)?\$")
_UESCAPE = re.compile(r"\bUESCAPE\b", re.IGNORECASE)


def _ident(c: str) -> bool:
    return c.isalnum() or c in "_$" or ord(c) >= 0x80


class Sentencia(NamedTuple):
    linea: int  # donde empieza
    texto: str  # sin comentarios, cada cadena como '' y cada cuerpo $…$ como $$
    escapes: list[str]  # E'…', U&'…' o U&"…" fuera de comentarios (no se admiten)


def _partir(sql: str) -> list[Sentencia]:
    """Las sentencias del texto, como las lee PostgreSQL: parte por «;» fuera de comentarios
    (los /* */ se anidan), cadenas ('…', E'…', "…") y cuerpos $etiqueta$…$etiqueta$, y anota los
    literales con escapes. SinCerrar si algo queda abierto."""
    n, i = len(sql), 0
    sentencias: list[Sentencia] = []
    actual: list[str] = []
    escapes: list[str] = []
    inicio: int | None = None

    def linea(pos: int) -> int:
        return sql.count("\n", 0, pos) + 1

    def empieza(pos: int) -> None:
        nonlocal inicio
        if inicio is None:
            inicio = linea(pos)

    while i < n:
        c = sql[i]
        if c in "uU" and sql[i + 1 : i + 3] in ("&'", '&"') and (i == 0 or not _ident(sql[i - 1])):
            escapes.append(f"U&{sql[i + 2]}…{sql[i + 2]}")
            empieza(i)
            actual.append(" ")
            i += 2
        elif c == "-" and sql.startswith("--", i):
            while i < n and sql[i] not in "\r\n":
                i += 1
            actual.append(" ")
        elif c == "/" and sql.startswith("/*", i):
            desde, nivel, i = i, 1, i + 2
            while nivel:
                if i >= n:
                    raise SinCerrar(linea(desde))
                if sql.startswith("*/", i):
                    nivel, i = nivel - 1, i + 2
                elif sql.startswith("/*", i):
                    nivel, i = nivel + 1, i + 2
                else:
                    i += 1
            actual.append(" ")
        elif c == "'":
            empieza(i)
            barra = i > 0 and sql[i - 1] in "eE" and (i < 2 or not _ident(sql[i - 2]))
            desde, i = i, i + 1
            while True:
                if i >= n:
                    raise SinCerrar(linea(desde))
                if barra and sql[i] == "\\":
                    i += 2
                elif sql[i] == "'" and sql.startswith("''", i):
                    i += 2
                elif sql[i] == "'":
                    i += 1
                    break
                else:
                    i += 1
            if barra and actual and actual[-1] in "eE":
                actual.pop()
                escapes.append("E'…'")
            actual.append("''")
        elif c == '"':
            empieza(i)
            desde, i = i, i + 1
            while True:
                if i >= n:
                    raise SinCerrar(linea(desde))
                if sql.startswith('""', i):
                    i += 2
                elif sql[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
            actual.append(sql[desde:i])
        elif c == "$" and (i == 0 or not _ident(sql[i - 1])) and (m := _DOLAR.match(sql, i)):
            empieza(i)
            etiqueta = m.group(0)
            fin = sql.find(etiqueta, m.end())
            if fin < 0:
                raise SinCerrar(linea(i))
            actual.append("$$")
            i = fin + len(etiqueta)
        elif c == "$" and (i == 0 or not _ident(sql[i - 1])):
            raise DolarSuelto(linea(i))
        elif c == ";":
            texto = "".join(actual).strip()
            if texto:
                sentencias.append(Sentencia(inicio or linea(i), texto, escapes))
            actual, escapes, inicio = [], [], None
            i += 1
        else:
            if not c.isspace():
                empieza(i)
            actual.append(c)
            i += 1
    texto = "".join(actual).strip()
    if texto:
        sentencias.append(Sentencia(inicio or 1, texto, escapes))
    return sentencias


def validar_sql(sql: str) -> str | None:
    """Por qué una consulta no vale para el kit, o None: una sola sentencia select o with, sin
    nada que escriba. En la base, además, cada consulta va por el protocolo extendido (varias
    sentencias, rechazadas) y en una transacción de solo lectura."""
    try:
        sentencias = _partir(sql)
    except DolarSuelto:
        return "lleva un «$» suelto (que no empieza un cuerpo $etiqueta$ … $etiqueta$)"
    except SinCerrar:
        return "lleva un literal o un comentario sin cerrar"
    if not sentencias:
        return "la consulta está vacía"
    if len(sentencias) > 1:
        return "lleva más de una sentencia (un «;» en medio): una sola consulta select o with"
    if sentencias[0].escapes or _UESCAPE.search(sentencias[0].texto):
        return "lleva literales con escapes (E'…', U&'…', U&\"…\" o UESCAPE): escríbelos sin ellos"
    limpio = sentencias[0].texto.strip()
    primera = limpio.split(None, 1)[0].lower().lstrip("(")
    if primera not in ("select", "with"):
        return f"empieza por «{primera[:20]}»: una sola consulta select o with (el kit solo lee)"
    m = ESCRIBE.search(limpio)
    if m:
        palabra = next(g for g in m.groups() if g).lower()
        return f"lleva «{palabra}»: el kit solo lee, con una consulta select o with"
    f = FUNCIONES_PROHIBIDAS.search(limpio)
    if f:
        return (f"llama a «{f.group(1).lower()}»: cambia la sesión o escribe; el kit solo lee, "
                "con una consulta select o with")  # fmt: skip
    for nombre in FUNCIONES_CON_EFECTOS:
        base = r"\w*".join(re.escape(p) for p in nombre.split("*"))
        if re.search(rf"\b{base}\w*\"?\s*\(", limpio, re.IGNORECASE):
            return (
                f"llama a «{nombre.lower()}»: deja efectos que no se deshacen o ejecuta SQL de un "
                "texto; el kit solo lee, con una consulta select o with"
            )
    return None


def ejecutar(con, sql: str) -> tuple[list[str], list[tuple]]:
    """(columnas, filas) de una consulta, en una transacción de solo lectura que se revierte, con
    TIEMPO_MAX_S segundos como mucho. Problema si tarda más o la base da un error."""
    import psycopg

    try:
        with con.transaction(force_rollback=True), con.cursor() as cur:
            cur.execute("set transaction read only")  # además de la sesión
            cur.execute(f"set local statement_timeout = {int(TIEMPO_MAX_S * 1000)}")
            # Protocolo extendido: el servidor rechaza varias sentencias en una.
            cur.execute(sql, prepare=True)
            columnas = [d.name for d in cur.description or []]
            filas = cur.fetchmany(10_000) if cur.description else []
    except psycopg.errors.QueryCanceled:
        raise Problema(f"la consulta tarda más de {TIEMPO_MAX_S} s: agrega en tus marts") from None
    except psycopg.Error as exc:
        raise Problema(error_de_base(exc)) from None
    return columnas, filas


def _numero(v) -> float | None:
    """Un número de la base (int, float o Decimal) como float; None si es nulo; Problema si no es
    un número (sin decir el valor)."""
    v = _nulo(v)
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError
    x = float(v)
    if not math.isfinite(x):
        raise ValueError
    return x


def valores_de(columnas: list[str], filas: list[tuple], aqui: str) -> dict:
    """{kpi: (base, actual)} del resultado de valores.sql: columnas kpi, base y actual, una fila
    por KPI. Los mensajes nombran la columna y la fila (su número), nunca un valor."""
    faltan = [c for c in ("kpi", "base", "actual") if c not in columnas]
    if faltan:
        raise Problema(
            f"{aqui}: a la consulta le faltan las columnas {', '.join(faltan)}: devuelve kpi (el "
            "id de definicion.yml), base y actual (usa «as» para nombrarlas)"
        )
    i = {c: columnas.index(c) for c in ("kpi", "base", "actual")}
    valores: dict[str, tuple[float | None, float | None]] = {}
    for n, fila in enumerate(filas, 1):
        kpi = fila[i["kpi"]]
        if not isinstance(kpi, str) or not kpi.strip():
            raise Problema(f"{aqui}: la fila {n} no trae el kpi (su id, un texto)")
        if kpi in valores:
            raise Problema(f"{aqui}: el kpi {kpi} sale en más de una fila: una por KPI")
        try:
            valores[kpi] = (_numero(fila[i["base"]]), _numero(fila[i["actual"]]))
        except (TypeError, ValueError):
            raise Problema(
                f"{aqui}: en la fila del kpi {kpi}, base y actual son números (o null)"
            ) from None
    return valores


def provisionales_de(columnas: list[str], filas: list[tuple]) -> set[str]:
    """Los KPI cuyo actual aún no es definitivo: los de la columna opcional «completo» de
    valores.sql en false (sin la columna, ninguno)."""
    if "completo" not in columnas or "kpi" not in columnas:
        return set()
    i, k = columnas.index("completo"), columnas.index("kpi")
    return {f[k] for f in filas if _nulo(f[i]) is not None and not f[i]}


def whatif_de(columnas: list[str], filas: list[tuple], aqui: str) -> tuple[float, float]:
    """(palanca, resultado) del resultado de whatif.sql: una fila con esas dos columnas."""
    faltan = [c for c in ("palanca", "resultado") if c not in columnas]
    if faltan:
        raise Problema(
            f"{aqui}: a la consulta le faltan las columnas {', '.join(faltan)}: devuelve una fila "
            "con palanca y resultado (usa «as» para nombrarlas)"
        )
    if len(filas) != 1:  # sin el recuento: sale de tus datos
        cuantas = "no devuelve ninguna fila" if not filas else "devuelve más de una fila"
        raise Problema(f"{aqui}: la consulta {cuantas}: una sola, la actual")
    try:
        palanca = _numero(filas[0][columnas.index("palanca")])
        resultado = _numero(filas[0][columnas.index("resultado")])
    except (TypeError, ValueError):
        raise Problema(f"{aqui}: palanca y resultado son números") from None
    if palanca is None or resultado is None or palanca <= 0 or resultado <= 0:
        raise Problema(
            f"{aqui}: palanca y resultado son números positivos (con un cero o un nulo, el "
            "what-if no tiene de dónde partir)"
        )
    return palanca, resultado


# --- l10.yml ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Whatif:
    palanca: str
    resultado: str
    sql: str
    supuesto: float
    margen: float
    donde_sql: str = field(default=L10_YML, compare=False)


@dataclass(frozen=True)
class L10:
    definicion: Path | None
    semaforo: dict | None  # {"verde": …, "ambar": …}
    valores_sql: str | None
    whatif: Whatif | None
    sin_whatif: bool  # whatif: null (tu proyecto no tiene una palanca)
    puerto: int = PUERTO_POR_OMISION
    lineas: dict = field(default_factory=dict, compare=False)
    donde_valores: str = field(default=L10_YML, compare=False)
    definicion_relativa: bool = field(default=False, compare=False)  # relativa a esta carpeta

    @property
    def datos(self) -> bool:
        """Si están la definición, el semáforo y los valores (lo que piden la bala y el
        informe)."""
        return None not in (self.definicion, self.semaforo, self.valores_sql)


# Qué partes necesita cada sección de l10.yml: un COMPLETA en ella las deja sin completar.
SECCIONES_L10 = {
    "definicion": ("bala", "informe"),
    "semaforo": ("bala", "informe"),
    "valores": ("bala", "informe"),
    "whatif": ("sensibilidad",),
    "app": (),
}


def _es_numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def leer_l10(ruta: Path) -> tuple[L10 | None, list[Veredicto]]:
    """l10.yml validado: lo declarado (None en lo que tiene problemas) y los problemas, cada uno
    con su parte y su línea. Un COMPLETA da «sin completar» en las partes que lo necesitan."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_fallo(nombre, f"no encuentro {ruta.name}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(nombre, no_es_yaml(nombre, texto, exc))]
    if not isinstance(datos, dict):
        return None, [_fallo(nombre, "es un mapa: definicion, semaforo, valores, whatif y app")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def en(*r) -> str:
        return donde(nombre, lineas, *r)

    inicios = sorted((n, k[0]) for k, n in lineas.items() if len(k) == 1)
    con_marca: set[str] = set()
    for n, pista in marcas(texto):
        seccion = next((s for i, s in reversed(inicios) if i <= n), None)
        partes = SECCIONES_L10.get(seccion, PARTES) or (nombre,)
        con_marca.add(seccion)
        for parte in partes:
            problemas.append(_hueco(parte, f"{nombre}, línea {n}", pista))

    def falla(partes, mensaje):
        for parte in partes:
            problemas.append(_fallo(parte, mensaje))

    definicion = semaforo = valores_sql = whatif = None
    relativa = False
    if "definicion" not in con_marca:
        valor = datos.get("definicion")
        if not isinstance(valor, str) or not valor.strip():
            falla(("bala", "informe"), f"{en('definicion')}: «definicion» es la ruta de la "
                                       "definicion.yml de tu proyecto (la del L12)")  # fmt: skip
        else:
            p = casa(valor.strip())
            relativa = not p.is_absolute()
            definicion = ruta.parent / p if relativa else p
    if "semaforo" not in con_marca:
        s = datos.get("semaforo")
        verde = s.get("verde") if isinstance(s, dict) else None
        ambar = s.get("ambar") if isinstance(s, dict) else None
        if not (_es_numero(verde) and _es_numero(ambar) and 0 < ambar < verde <= 1):
            falla(("bala", "informe"), f"{en('semaforo')}: «semaforo» lleva «verde» y «ambar», "
                                       "dos números con 0 < ambar < verde <= 1")  # fmt: skip
        else:
            semaforo = {"verde": float(verde), "ambar": float(ambar)}
    if "valores" not in con_marca:
        v = datos.get("valores")
        sql = v.get("sql") if isinstance(v, dict) else None
        if not isinstance(sql, str) or not sql.strip():
            falla(("bala", "informe"), f"{en('valores')}: «valores» lleva «sql», la consulta que "
                                       "devuelve kpi, base y actual")  # fmt: skip
        elif motivo := validar_sql(sql):
            falla(("bala", "informe"), f"{en('valores', 'sql')}: «valores.sql»: {motivo}")
        else:
            valores_sql = sql
    sin_whatif = "whatif" in datos and datos["whatif"] is None
    if "whatif" not in con_marca and not sin_whatif:
        whatif, malos = _leer_whatif(datos.get("whatif"), en)
        problemas += [_fallo("sensibilidad", m) for m in malos]
    puerto = PUERTO_POR_OMISION
    app = datos.get("app")
    if app is not None:
        p = app.get("puerto") if isinstance(app, dict) else None
        if not (isinstance(p, int) and not isinstance(p, bool) and 1024 < p < 65536):
            problemas.append(_fallo(nombre, f"{en('app')}: «app» lleva «puerto», un número entre "
                                            "1025 y 65535 (por omisión, 8051)"))  # fmt: skip
        elif p in PUERTOS_RESERVADOS:
            problemas.append(_fallo(nombre, f"{en('app', 'puerto')}: el puerto {p} es el de "
                                            f"{PUERTOS_RESERVADOS[p]} en la plataforma: usa otro, "
                                            "como 8051"))  # fmt: skip
        else:
            puerto = p
    l10 = L10(definicion, semaforo, valores_sql, whatif, sin_whatif, puerto, lineas,
              en("valores", "sql"), relativa)  # fmt: skip
    return l10, problemas


def _leer_whatif(seccion, en: Callable[..., str]) -> tuple[Whatif | None, list[str]]:
    if not isinstance(seccion, dict):
        return None, [f"{en('whatif')}: «whatif» lleva palanca, resultado, sql, supuesto y margen "
                      "(o whatif: null si tu proyecto no tiene una palanca)"]  # fmt: skip
    malos = []
    for clave, que in (("palanca", "el nombre de la palanca"),
                       ("resultado", "el nombre del resultado")):  # fmt: skip
        v = seccion.get(clave)
        if not isinstance(v, str) or not v.strip():
            malos.append(f"{en('whatif', clave)}: «{clave}» está vacío o no es un texto: escribe "
                         f"{que} (entre comillas si lleva «: »)")  # fmt: skip
    sql = seccion.get("sql")
    if not isinstance(sql, str) or not sql.strip():
        malos.append(f"{en('whatif', 'sql')}: «sql» es la consulta que devuelve una fila con "
                     "palanca y resultado")  # fmt: skip
    elif motivo := validar_sql(sql):
        malos.append(f"{en('whatif', 'sql')}: «whatif.sql»: {motivo}")
    supuesto, margen = seccion.get("supuesto"), seccion.get("margen")
    if not (_es_numero(supuesto) and supuesto < 0):
        malos.append(f"{en('whatif', 'supuesto')}: «supuesto» es tu elasticidad supuesta, un "
                     "número negativo (el volumen baja si la palanca sube); justifícalo en tu "
                     "nota")  # fmt: skip
    if not (_es_numero(margen) and 0 <= margen <= 1.5):
        malos.append(f"{en('whatif', 'margen')}: «margen» es un número entre 0 y 1,5, a cada lado "
                     "del supuesto; justifícalo en tu nota")  # fmt: skip
    if malos:
        return None, malos
    w = Whatif(seccion["palanca"].strip(), seccion["resultado"].strip(), sql, float(supuesto),
               float(margen), en("whatif", "sql"))  # fmt: skip
    return w, []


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


# --- Tu definicion.yml (la del L12) ---------------------------------------------------------------

TIPOS = ("variacion_relativa", "variacion_absoluta", "umbral")
SENTIDOS = ("al_menos", "como_maximo")
PAPELES = ("principal", "guardarrail")


def leer_definicion(ruta: Path, relativa: bool = False) -> dict:
    """Lo que el kit usa de tu definicion.yml: los KPI (id, nombre y unidad) y los objetivos (id,
    enunciado, línea base y criterios con kpi, papel, peso y comparacion). Problema con el camino
    en el fichero («objetivos[O1].criterios[2].comparacion»), nunca un valor; si no la encuentra,
    la ruta tal como se leyó («relativa»: si en l10.yml era relativa a esta carpeta). La valida
    entera el kit del L12: lo que este rechazaría y aquí no se usa va a «avisos», sin ningún
    FALLO nuevo."""
    nombre = ruta.name
    if not ruta.is_file():
        raise Problema(
            f"no encuentro {nombre} en la ruta de «definicion» de l10.yml, que se lee como "
            f"{os.path.normpath(ruta)}: pon la ruta de la definicion.yml de tu proyecto (la del "
            "L12)" + (", relativa a esta carpeta" if relativa else "")
        )
    texto, avisos = _texto_y_avisos(ruta)
    try:
        try:
            datos, repetidas = cargar_yaml(texto)
        except AliasesDeMas:  # el kit del L12 no lo lee; este, sí (F12)
            datos, repetidas = yaml.safe_load(texto), []
            avisos.append(f"{nombre}: usa más de {MAX_ALIAS} alias YAML (el kit del L12 lo "
                          "rechaza)")  # fmt: skip
    except yaml.YAMLError as exc:
        raise Problema(no_es_yaml(nombre, texto, exc)) from None
    avisos += [f"{nombre}: {r}; {FALLO_EN_L12}" for r in repetidas]
    if not isinstance(datos, dict):
        raise Problema(f"{nombre}: es un mapa con kpis y objetivos (el formato del L12)")
    if con_marcador(datos.get("objetivos")) or con_marcador(datos.get("kpis")):
        raise HuecoSinCompletar(nombre, "a tus kpis u objetivos les queda algún COMPLETA: "
                                        "complétalos con el kit del L12")  # fmt: skip
    kpis = {}
    for i, k in enumerate(datos.get("kpis") or [], 1):
        if not isinstance(k, dict) or not isinstance(k.get("id"), str):
            raise Problema(f"{nombre}: kpis[{i}]: cada KPI lleva su id")
        kpis[k["id"]] = {"nombre": str(k.get("nombre") or k["id"]), "unidad": str(k.get("unidad")
                                                                              or "")}  # fmt: skip
    objetivos = []
    lista = datos.get("objetivos")
    if not isinstance(lista, list) or not lista:
        raise Problema(f"{nombre}: objetivos: declara al menos un objetivo con sus criterios")
    for i, o in enumerate(lista, 1):
        oid = o.get("id") if isinstance(o, dict) else None
        if not isinstance(oid, str) or not oid.strip():
            raise Problema(f"{nombre}: objetivos[{i}]: cada objetivo lleva su id")
        camino = f"{nombre}: objetivos[{oid}]"
        linea_base = o.get("linea_base") or {}
        if not isinstance(linea_base, dict):
            raise Problema(f"{camino}.linea_base: es un mapa kpi: valor")
        criterios = []
        for j, c in enumerate(o.get("criterios") or [], 1):
            aqui = f"{camino}.criterios[{j}]"
            comp = c.get("comparacion") if isinstance(c, dict) else None
            if not (isinstance(c, dict) and isinstance(c.get("kpi"), str)
                    and c.get("papel") in PAPELES and isinstance(comp, dict)):  # fmt: skip
                raise Problema(f"{aqui}: lleva kpi, papel (principal o guardarrail) y comparacion")
            if not (comp.get("tipo") in TIPOS and comp.get("sentido") in SENTIDOS
                    and _es_numero(comp.get("meta"))):  # fmt: skip
                raise Problema(f"{aqui}.comparacion: lleva tipo ({', '.join(TIPOS)}), sentido "
                               "(al_menos o como_maximo) y meta (un número)")  # fmt: skip
            peso = c.get("peso")
            if c["papel"] == "principal" and not (_es_numero(peso) and 0 < peso <= 1):
                raise Problema(f"{aqui}.peso: un criterio principal lleva un peso en (0, 1]")
            base = linea_base.get(c["kpi"])
            if base is not None and not _es_numero(base):
                raise Problema(f"{camino}.linea_base.{c['kpi']}: es un número")
            criterios.append(
                {
                    "kpi": c["kpi"],
                    "papel": c["papel"],
                    "peso": float(peso) if c["papel"] == "principal" else None,
                    "tipo": comp["tipo"],
                    "sentido": comp["sentido"],
                    "meta": float(comp["meta"]),
                    "linea_base": None if base is None else float(base),
                }
            )
        if not criterios:
            raise Problema(f"{camino}.criterios: declara al menos un criterio principal")
        principales = [c["peso"] for c in criterios if c["papel"] == "principal"]
        if not principales or not math.isclose(sum(principales), 1.0, abs_tol=1e-9):
            raise Problema(f"{camino}.criterios: los pesos de los principales suman 1")
        objetivos.append(
            {"id": oid, "enunciado": str(o.get("enunciado") or oid), "criterios": criterios}
        )
    return {"kpis": kpis, "objetivos": objetivos, "avisos": avisos + avisos_del_l12(datos, nombre)}


# --- lo que rechaza el kit del L12 ---
# Copiado igual en los kits del L10 y el L11 (lo vigila una prueba). Este kit lee solo su parte de
# tu definicion.yml; lo que el kit del L12 da como FALLO y este no usa sale como AVISO, con su
# camino y nunca con un valor (D-lista de la aceptación del L12).
SECCIONES_L12 = ("actores", "kpis", "metricas_base", "objetivos", "acciones")
METODOS_L12 = ("antes_despues", "grupo_control", "diferencias_en_diferencias")
FALLO_EN_L12 = "el kit del L12 lo da como FALLO: make comprobar SOLO=definicion"


def _texto_y_avisos(ruta: Path) -> tuple[str, list[str]]:
    """El texto de tu definicion.yml (sin BOM) y, si no está en UTF-8, su aviso: se lee igual,
    con reemplazo."""
    crudo = ruta.read_bytes()
    try:
        return crudo.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        aviso = f"{ruta.name}: no está en UTF-8: guárdalo en UTF-8 (el kit del L12 lo rechaza)"
        return crudo.decode("utf-8", errors="replace"), [aviso]


def _sin_hacer_l12(v) -> bool:
    """Un COMPLETA (sin completar): el kit del L12 lo dice aparte, no es un valor que avisar."""
    return isinstance(v, str) and "COMPLETA" in v


def _numero_l12(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fecha_l12(v) -> bool:
    """Una fecha AAAA-MM-DD, como la lee el kit del L12 (una fecha de YAML o un texto ISO)."""
    from datetime import date

    if isinstance(v, date):
        return True
    try:
        date.fromisoformat(v.strip())
    except (AttributeError, ValueError):
        return False
    return True


def _elementos_l12(datos: dict, seccion: str):
    """(camino, elemento) de cada mapa de una sección: «acciones[A1]» por su id o, sin id, por su
    posición (desde 1), como los nombra el kit del L12."""
    lista = datos.get(seccion)
    for i, x in enumerate(lista if isinstance(lista, list) else [], 1):
        if isinstance(x, dict):
            ident = x.get("id")
            bueno = isinstance(ident, str) and ident.strip() and not _sin_hacer_l12(ident)
            yield f"{seccion}[{ident if bueno else i}]", x


def avisos_del_l12(datos: dict, nombre: str) -> list[str]:
    """Lo que el kit del L12 rechaza de tu definicion.yml («datos», ya leída) y este kit no usa:
    secciones que faltan, la unidad de cada KPI, el método de cada acción, la meta, la línea base
    y el peso de cada objetivo, el inicio, la ventana y el KPI de éxito de cada acción, e ids
    repetidos. Cada aviso: «<nombre>: <camino>: <qué> (el kit del L12 lo da como FALLO…)»."""
    avisos: list[str] = []

    def aviso(camino: str, que: str) -> None:
        avisos.append(f"{nombre}: {camino}: {que} ({FALLO_EN_L12})")

    faltan = [s for s in SECCIONES_L12 if not (isinstance(datos.get(s), list) and datos[s])]
    if faltan:
        aviso(", ".join(faltan), "falta o está vacía" if len(faltan) == 1 else
              "faltan o están vacías")  # fmt: skip
    for c, k in _elementos_l12(datos, "kpis"):
        u = k.get("unidad")
        if not (isinstance(u, str) and u.strip()):
            aviso(f"{c}.unidad", "falta: escribe la unidad del KPI")
    for c, a in _elementos_l12(datos, "acciones"):
        m = a.get("metodo_evaluacion")
        if m is not None and not _sin_hacer_l12(m) and m not in METODOS_L12:
            aviso(f"{c}.metodo_evaluacion", f"es {', '.join(METODOS_L12)}")
    for c, o in _elementos_l12(datos, "objetivos"):
        criterios = o.get("criterios")
        for j, cr in enumerate(criterios if isinstance(criterios, list) else [], 1):
            if not isinstance(cr, dict):
                continue
            comp = cr.get("comparacion")
            meta = comp.get("meta") if isinstance(comp, dict) else None
            if not (_numero_l12(meta) or _sin_hacer_l12(meta)):
                aviso(f"{c}.criterios[{j}].comparacion.meta", "es un número")
        base = o.get("linea_base")
        if base is None:
            aviso(f"{c}.linea_base", "falta: el valor en periodo_base de cada KPI de sus criterios")
        elif isinstance(base, dict):
            for kpi, v in base.items():
                if not (_numero_l12(v) or _sin_hacer_l12(v)):
                    aviso(f"{c}.linea_base.{kpi}", "es un número")
        elif not _sin_hacer_l12(base):
            aviso(f"{c}.linea_base", "es un mapa kpi: valor")
        for j, cr in enumerate(criterios if isinstance(criterios, list) else [], 1):
            if not isinstance(cr, dict) or cr.get("papel") != "principal":
                continue
            peso = cr.get("peso")
            if not (_sin_hacer_l12(peso) or (_numero_l12(peso) and 0 < peso <= 1)):
                aviso(f"{c}.criterios[{j}].peso", "es un número en (0, 1]")
    kpis = {k.get("id") for _, k in _elementos_l12(datos, "kpis")}
    for c, a in _elementos_l12(datos, "acciones"):
        inicio, ventana = a.get("inicio"), a.get("ventana_dias")
        if not (_fecha_l12(inicio) or _sin_hacer_l12(inicio)):
            aviso(f"{c}.inicio", "es una fecha AAAA-MM-DD")
        bien = isinstance(ventana, int) and not isinstance(ventana, bool) and ventana > 0
        if not (bien or _sin_hacer_l12(ventana)):
            aviso(f"{c}.ventana_dias", "es un entero mayor que 0")
    for c, a in _elementos_l12(datos, "acciones"):
        kpi = a.get("kpi_exito")
        if not (_sin_hacer_l12(kpi) or (isinstance(kpi, str) and kpi in kpis)):
            aviso(f"{c}.kpi_exito", "no es el id de ninguno de tus kpis")
    for seccion in ("objetivos", "acciones"):
        vistos: set[str] = set()
        for c, x in _elementos_l12(datos, seccion):
            ident = x.get("id")
            if isinstance(ident, str) and ident in vistos:
                aviso(f"{c}.id", "repetido: dale otro id")
            vistos.add(ident)
    return avisos


OK_DEFINICION_L12 = (
    "pasa lo que este kit comparte con el del L12; el del L12 comprueba más: make comprobar "
    "SOLO=definicion en su kit"
)


def comprobar_definicion_l12(
    ruta: Path, relativa: bool, con_fallo: Iterable[str] = ()
) -> list[Veredicto]:
    """make comprobar: OK si tu definicion.yml se lee y pasa lo que este kit comparte con el del
    L12 (avisos_del_l12; el del L12 comprueba más, así que el OK no promete el suyo); si no, un
    AVISO por cada aviso de leer_definicion (una sola vez, aunque la lean varias partes),
    salvo los de un camino que ya tiene FALLO en esta corrida («con_fallo»: «acciones[A1].inicio»).
    Si no se lee, su FALLO de siempre."""
    try:
        d = leer_definicion(ruta, relativa)
    except Problema as exc:
        return [de_problema("definicion", exc)]
    if not d["avisos"]:
        return [_ok("definicion", f"{ruta.name} se lee y {OK_DEFINICION_L12}")]
    ya = tuple(f"{ruta.name}: {c}" for c in con_fallo)
    return [_aviso("definicion", a) for a in d["avisos"] if not a.startswith(ya)]


# --- fin ---


def nombres_kpi(definicion: dict) -> dict[str, str]:
    return {k: v["nombre"] for k, v in definicion["kpis"].items()}


def unidades_kpi(definicion: dict) -> dict[str, str]:
    return {k: v["unidad"] for k, v in definicion["kpis"].items()}


# --- La nota ------------------------------------------------------------------------------------
# Sus secciones viven aquí (antes, en comprobar_l10): comprobar_l10 y sensibilidad_kit las
# usan con los mismos nombres.

SECCIONES = {  # título (sin tildes ni mayúsculas) → qué es
    "actor y decision": "el actor y la decisión que apoya tu cuadro de mando",
    "scorecard y bala": (
        "por qué la bala, con la meta y las bandas de progreso en las unidades de tus KPI"
    ),
    "supuesto del what-if": "tu supuesto del what-if, su margen y su justificación",
    "informe para la direccion": "el informe para la dirección de tu proyecto",
    "atlantida (parte guiada)": "tus respuestas de la parte guiada",
}
MINIMO_PALABRAS = 15
# Un hueco de la plantilla: su marcador exacto (cómo empieza cada hueco de nota.md, <Quién lee…>,
# <tu proyecto>; lo vigila una prueba) hasta su «>», o «<…>». Un «<» suelto en la prosa (merma <
# 5 %), un autoenlace <https://…> o una etiqueta HTML no lo son, ni lo que va entre comillas
# invertidas (las instrucciones dicen «Sustituye cada `<…>`»): se quita antes (_sin_codigo).
HUECOS_DE_LA_PLANTILLA = ("tu proyecto", "Quién lee", "Por qué una bala", "Tu supuesto",
                          "La idea principal", "Hasta tres gráficos", "Tus respuestas")  # fmt: skip
HUECO_NOTA = re.compile(
    "<(?:" + "|".join(re.escape(h) for h in HUECOS_DE_LA_PLANTILLA) + ")[^<>]*>|<…>"
)
_CODIGO = re.compile(r"`[^`\n]*`")


def plano(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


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


def seccion_escrita(ruta: Path, seccion: str) -> bool:
    """Si la nota tiene la sección escrita: sin los huecos de la plantilla y con al menos
    MINIMO_PALABRAS palabras (lo que pide comprobar_nota)."""
    if not ruta.is_file():
        return False
    cuerpo = secciones(ruta.read_bytes().decode("utf-8", errors="replace")).get(seccion)
    if cuerpo is None or HUECO_NOTA.search(_sin_codigo("\n".join(cuerpo[1]))):
        return False
    return _palabras(cuerpo[1]) >= MINIMO_PALABRAS


# --- Secretos -------------------------------------------------------------------------------------


def ficheros(raiz: Path) -> list[Path]:
    encontrados = []
    for carpeta, subcarpetas, nombres in os.walk(raiz):
        subcarpetas[:] = [d for d in subcarpetas if d not in NO_REVISAR]
        for nombre in nombres:
            ruta = Path(carpeta) / nombre
            if nombre != ".env" and ruta.is_file() and ruta.stat().st_size <= 2_000_000:
                encontrados.append(ruta)
    return sorted(encontrados)


# Una clave de YAML que nombra un secreto (password, contraseña, token, clave, secret, api_key…),
# sola, al final de un nombre (PROYECTO_CLAVE) o con _key/_value detrás, con su valor en la misma
# línea.
CLAVE_SECRETA_YAML = re.compile(
    r"^\s*(?:-\s*)?[\"']?(?P<clave>(?:[\w-]*[_-])?(?:password|passwd|contraseña|contrasena|token"
    r"|clave|secret|secreto|api[_-]?key)(?:[_-](?:key|value|valor))?)[\"']?\s*:\s*(?P<valor>.*)$",
    re.I,
)
SIN_VALOR = ("", "~", "null", '""', "''")
# Lo mismo dentro de un texto (una sql de l10.yml, entera): «password=…», «pwd:…», «contraseña =
# …» o «clave: …» seguidos de un valor. Con «=», cualquier valor salvo una unión entre columnas en
# código SQL (a.clave = b.clave, columna_igual_a_columna); con «:» y un espacio detrás, solo uno
# que lleva una cifra o un signo, sin contar el guion bajo («la métrica clave: kilos_cosechados»
# es prosa, no un secreto), y que no es una cifra («la métrica clave: 3 parcelas», «token: 42.»).
# La clave también con un prefijo de variable de entorno (PROYECTO_PASSWORD, MI_PASS, API_TOKEN).
CLAVE_SECRETA_EN_TEXTO = re.compile(
    r"(?<![\w-])(?P<clave>(?:[a-z0-9]+_)+(?:password|passwd|pass|pwd|clave|secret|secreto|token"
    r"|api[_-]?key)|password|passwd|pwd|contraseña|contrasena|clave|secret|secreto|token|pin"
    r"|api[_-]?key)\s*(?P<signo>[:=])(?P<espacio>\s*)(?P<valor>[^\s'\"`,;)\]}]{3,})",
    re.I,
)
# Una cifra tras «: » no es un secreto (H9b-9), salvo un PIN (M-2): tras cualquiera de las claves
# del detector (password, contraseña, pwd, clave, token, pin…), 4 o más dígitos sin decimales ni
# «%» siguen siendo un secreto.
CIFRA = re.compile(r"[+-]?\d{1,6}(?:[.,]\d+)?\s?%?")
PIN = re.compile(r"\d{4,}")
CLAVE_DE_PIN = re.compile(
    r"(?:^|_)(?:password|passwd|pass|pwd|contraseña|contrasena|clave|secret|secreto|token|pin"
    r"|api[_-]?key)$",
    re.I,
)
# Lo mismo en prosa (nota.md, los comentarios de piezas.py), también con el valor entre comillas.
CLAVE_SECRETA_EN_PROSA = re.compile(
    CLAVE_SECRETA_EN_TEXTO.pattern.replace("(?P<valor>", "[\"'`«“‘]?(?P<valor>"), re.I
)
COLUMNA_CUALIFICADA = re.compile(r"[^\W\d]\w{0,62}(?:\.[^\W\d]\w{0,62}){1,2}")


def en_codigo_sql(texto: str, posicion: int) -> bool:
    """Si «posicion» de un texto SQL está en código: fuera de un comentario (-- hasta el fin de la
    línea, /* … */) y de un literal ('…', $$…$$)."""
    i, estado_ = 0, None
    while i < posicion:
        dos = texto[i : i + 2]
        if estado_ is None:
            if dos in ("--", "/*", "$$"):
                estado_, i = dos, i + 2
                continue
            if texto[i] == "'":
                estado_ = "'"
        elif estado_ == "--" and texto[i] == "\n":
            estado_ = None
        elif (estado_ == "/*" and dos == "*/") or (estado_ == "$$" and dos == "$$"):
            estado_, i = None, i + 2
            continue
        elif estado_ == "'" and texto[i] == "'":
            estado_ = None
        i += 1
    return estado_ is None


def columna_igual_a_columna(texto: str, m: re.Match) -> bool:
    """Una unión, no un secreto: alias y punto delante de la clave, una columna cualificada de 2 o
    3 identificadores tras el «=» y el «=» en código SQL."""
    return (
        m["signo"] == "="
        and m.start() >= 2
        and texto[m.start() - 1] == "."
        and re.match(r"\w", texto[m.start() - 2]) is not None
        and COLUMNA_CUALIFICADA.fullmatch(m["valor"]) is not None
        and en_codigo_sql(texto, m.start("signo"))
    )


def secretos_en_texto(texto: str, prosa: bool = False) -> list[tuple[int, str]]:
    """(posición, clave) de cada secreto escrito dentro de un texto. No cuentan una variable de
    entorno (${…}, env_var(…)), un nulo, prosa tras «: » (solo letras y guion bajo, o una cifra
    salvo un PIN: CIFRA, CLAVE_DE_PIN) ni una unión entre columnas en código SQL. Con «prosa»
    (nota.md, los comentarios de los .py), el valor también cuenta entre comillas, y la prosa tras
    «: » puede acabar en un signo de puntuación."""
    hallados = []
    patron = CLAVE_SECRETA_EN_PROSA if prosa else CLAVE_SECRETA_EN_TEXTO
    for m in patron.finditer(texto):
        valor = m["valor"]
        if valor.startswith(("${", "env_var(", "<")) or valor.lower() in SIN_VALOR:
            continue
        palabra = valor.rstrip(".,:;!?»”’") if prosa else valor
        if m["signo"] == ":" and m["espacio"]:
            if re.fullmatch(r"[^\W\d]+", palabra):
                continue
            pin = CLAVE_DE_PIN.search(m["clave"]) and PIN.fullmatch(palabra)
            if CIFRA.fullmatch(palabra) and not pin:
                continue
        if columna_igual_a_columna(texto, m):
            continue
        hallados.append((m.start(), m["clave"]))
    return hallados


def secreto_en_texto(texto: str, prosa: bool = False) -> str | None:
    """La clave del primer secreto escrito dentro de un texto (secretos_en_texto), o None."""
    hallados = secretos_en_texto(texto, prosa)
    return hallados[0][1] if hallados else None


CLAVE_SQL = re.compile(r"^(?P<antes>\s*(?:-\s+)?)(?P<clave>sql\w*)\s*:")


def secretos_en_bloques_sql(lineas: list[str]) -> dict[int, str]:
    """Línea (1, 2…) → clave de cada secreto escrito en un bloque sql de un YAML: la línea de la
    clave y las que la continúan (en blanco o con más sangría), juntas, escaneadas enteras."""
    hallados: dict[int, str] = {}
    i = 0
    while i < len(lineas):
        m = CLAVE_SQL.match(lineas[i])
        if not m:
            i += 1
            continue
        columna = m.start("clave")
        fin = i + 1
        while fin < len(lineas) and (
            not lineas[fin].strip() or len(lineas[fin]) - len(lineas[fin].lstrip()) > columna
        ):
            fin += 1
        bloque = "\n".join(lineas[i:fin])
        for posicion, clave in secretos_en_texto(bloque):
            hallados.setdefault(i + 1 + bloque.count("\n", 0, posicion), clave)
        i = fin
    return hallados


def valor_escrito(valor: str) -> bool:
    """Si el valor de una clave de YAML es un literal (no vacío, no nulo, no un mapa ni una lista
    en línea y no una variable de entorno: env_var(…) o ${…})."""
    valor = re.sub(r"\s+#.*$", "", valor).strip()
    if valor.startswith(("|", ">")):
        return True
    if valor.lower() in SIN_VALOR or valor.startswith(("&", "*", "{", "[")):
        return False
    return "env_var(" not in valor and not re.fullmatch(r"[\"']?\$\{\w+\}[\"']?", valor)


def _comentarios_py(texto: str) -> dict[int, str]:
    """Línea → texto de cada comentario de un .py (la prosa del fichero)."""
    import io
    import tokenize

    salida: dict[int, str] = {}
    try:
        for t in tokenize.generate_tokens(io.StringIO(texto).readline):
            if t.type == tokenize.COMMENT:
                salida[t.start[0]] = t.string
    except (tokenize.TokenError, SyntaxError):
        pass
    return salida


def comprobar_secretos(raiz: Path = KIT) -> list[Veredicto]:
    """Los ficheros de este kit (salvo salida/, lo generado): los valores secretos del .env del
    L3 y del entorno, una URL con credenciales, en los YAML una clave secreta con un valor escrito
    (también dentro de una sql), y en la nota y en los comentarios de los .py, una contraseña
    escrita, con «:» o «=» y con o sin comillas. Dice el fichero y la línea, nunca el valor."""
    valores = secretos()
    hallazgos = []
    revisados = 0
    prefijo = f"{raiz.name}/"

    def fallo(nombre: str, n: int, clave: str) -> Veredicto:
        return _fallo("secretos", f"{nombre}, línea {n}: «{clave}» lleva un valor escrito dentro "
                                  "del texto: quítalo del fichero")  # fmt: skip

    for ruta in ficheros(raiz):
        try:
            texto = ruta.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        revisados += 1
        nombre = prefijo + ruta.relative_to(raiz).as_posix()
        en_sql = secretos_en_bloques_sql(texto.splitlines())
        comentarios = _comentarios_py(texto) if ruta.suffix == ".py" else {}
        for n, linea in enumerate(texto.splitlines(), 1):
            for valor, origen in valores.items():
                if valor in linea:
                    mensaje = f"{nombre}, línea {n}: el valor de {origen}: quítalo del fichero"
                    hallazgos.append(_fallo("secretos", mensaje))
            ya_dicho = any(v in linea for v in valores)
            s = CLAVE_SECRETA_YAML.match(linea)
            if ruta.suffix in (".yml", ".yaml") and not ya_dicho:
                if s and valor_escrito(s["valor"]):
                    hallazgos.append(_fallo("secretos", f"{nombre}, línea {n}: «{s['clave']}» "
                                                        "tiene un valor escrito en el fichero: "
                                                        "léelo del entorno, nunca en un "
                                                        "fichero"))  # fmt: skip
                elif clave := en_sql.get(n) or secreto_en_texto(s["valor"] if s else linea):
                    hallazgos.append(fallo(nombre, n, clave))
            elif ruta.suffix == ".md" and not ya_dicho:
                if clave := secreto_en_texto(linea, prosa=True):
                    hallazgos.append(fallo(nombre, n, clave))
            elif n in comentarios and not ya_dicho:
                if clave := secreto_en_texto(comentarios[n], prosa=True):
                    hallazgos.append(fallo(nombre, n, clave))
            if URL_CON_CREDENCIALES.search(linea):
                hallazgos.append(
                    _fallo("secretos", f"{nombre}, línea {n}: una URL con usuario y contraseña")
                )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "secretos",
                f"ninguno en {revisados} ficheros de este kit ({len(valores)} valores "
                "secretos del .env y del entorno buscados)",
            )  # fmt: skip
        )
    return hallazgos


# --- Tus piezas y sus pruebas ---------------------------------------------------------------------

# Los huecos de cada parte (las funciones de piezas.py con «# COMPLETA:»); sus pruebas, las
# test_<parte>_… de pruebas_piezas.py.
FUNCIONES = {
    "bala": ("filas_bala", "figura_bala"),
    "sensibilidad": ("banda", "conclusion"),
    "informe": ("cautelas",),
}
MARCA_PIEZA = "# COMPLETA:"
MAX_ERROR = 300


def cargar_modulo(nombre: str):
    """Un módulo del kit (piezas, pruebas_piezas) leído de nuevo de su fichero: lo que acabas de
    cambiar, no lo que se cargó antes."""
    import importlib

    asegurar_ruta()
    for m in ("pruebas_piezas", nombre):
        sys.modules.pop(m, None)
    return importlib.import_module(nombre)


def _ubicacion(exc: BaseException, preferido: str, funcion: str | None = None) -> str:
    """«fichero:línea» de la traza: la de la función «funcion» si está en ella; si no, el marco
    más profundo del fichero preferido o, si no hay ninguno, el último."""
    import traceback

    if isinstance(exc, SyntaxError) and exc.filename:
        return f"{Path(exc.filename).name}:{exc.lineno}"
    marcos = traceback.extract_tb(exc.__traceback__)
    if not marcos:
        return ""
    propios = [m for m in marcos if m.name == funcion] if funcion else []
    del_fichero = [m for m in marcos if Path(m.filename).name == preferido]
    m = (propios or del_fichero or marcos)[-1]
    return f"{Path(m.filename).name}:{m.lineno}"


def _en_piezas(exc: BaseException) -> str:
    """«piezas.py:línea, función» del último marco de la traza en piezas.py (donde hay que
    arreglar), o "" si la excepción no pasa por tu pieza (una prueba que no se cumple)."""
    import traceback

    suyos = [m for m in traceback.extract_tb(exc.__traceback__)
             if Path(m.filename).name == PIEZAS_PY]  # fmt: skip
    return f"{PIEZAS_PY}:{suyos[-1].lineno}, {suyos[-1].name}" if suyos else ""


def resumen_error(exc: BaseException, donde_: str = "") -> str:
    """El tipo y la primera línea del mensaje, sin secretos ni la traza."""
    if isinstance(exc, SyntaxError):
        texto = f"{type(exc).__name__}: {exc.msg}"
    else:
        lineas = str(exc).strip().splitlines()
        texto = type(exc).__name__ + (f": {lineas[0]}" if lineas else "")
    if len(texto) > MAX_ERROR:
        texto = texto[: MAX_ERROR - 1] + "…"
    return sin_secretos(texto) + (f" ({donde_})" if donde_ else "")


def _hueco_abierto(funcion) -> bool:
    """Si la función aún lanza el error del hueco: raise HuecoSinCompletar(…)."""
    import ast

    return any(
        isinstance(n, ast.Raise)
        and isinstance(n.exc, ast.Call)
        and isinstance(n.exc.func, ast.Name)
        and n.exc.func.id == "HuecoSinCompletar"
        for n in ast.walk(funcion)
    )


def marcas_de_piezas(texto: str) -> dict[str, list[tuple[int, str]]]:
    """Parte → (línea, qué hacer) de cada marca «# COMPLETA:» de piezas.py: «completa
    filas_bala (y borra su marca)» o, si la función ya no lanza el error del hueco, que la marca
    sobra. Una marca fuera de las funciones de los huecos cuenta en las tres partes."""
    import ast

    try:
        funciones = [n for n in ast.walk(ast.parse(texto)) if isinstance(n, ast.FunctionDef)]
    except SyntaxError:
        funciones = []
    salida: dict[str, list[tuple[int, str]]] = {p: [] for p in PARTES}
    for n, linea in enumerate(texto.splitlines(), 1):
        if MARCA_PIEZA not in linea:
            continue
        dentro = [f for f in funciones if f.lineno <= n <= (f.end_lineno or f.lineno)]
        f = max(dentro, key=lambda x: x.lineno) if dentro else None
        parte = next((p for p, fs in FUNCIONES.items() if f is not None and f.name in fs), None)
        if parte is None:
            for p in PARTES:
                salida[p].append((n, f"queda la marca «{MARCA_PIEZA}»: bórrala si ya está hecho"))
        elif _hueco_abierto(f):
            salida[parte].append((n, f"completa {f.name} (y borra su marca)"))
        else:
            que = (f"queda la marca «{MARCA_PIEZA}» en {f.name}, que ya no lanza el error del "
                   "hueco: bórrala si la terminaste")  # fmt: skip
            salida[parte].append((n, que))
    return salida


def ejecutar_pruebas(modulo, parte: str) -> dict[str, BaseException | None]:
    """Cada función test_<parte>_… del módulo, en orden: su nombre → None si pasa o la excepción
    si falla (una prueba que falla no para las demás)."""
    resultados: dict[str, BaseException | None] = {}
    for nombre, funcion in vars(modulo).items():
        if not callable(funcion) or not nombre.startswith(f"test_{parte}_"):
            continue
        try:
            funcion()
        except Exception as exc:  # noqa: BLE001 - se resume sin traza
            resultados[nombre] = exc
        else:
            resultados[nombre] = None
    return resultados


def comprobar_pieza(parte: str, kit: Path = KIT) -> list[Veredicto]:
    """Tu pieza de una parte: «sin completar» si le queda una marca, el fichero y la línea si
    piezas.py no carga, y sus pruebas de pruebas_piezas.py, con la prueba y la línea de la que
    falla. Ningún valor de tus datos: las pruebas son sintéticas."""
    ruta = kit / PIEZAS_PY
    if not ruta.is_file():
        return [_fallo(parte, f"no encuentro {PIEZAS_PY}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    pendientes = marcas_de_piezas(texto)[parte]
    if pendientes:
        return [_hueco(parte, f"{PIEZAS_PY}, línea {n}", que) for n, que in pendientes]
    import warnings

    warnings.filterwarnings("ignore")  # los avisos de las bibliotecas no son del laboratorio
    try:
        piezas = cargar_modulo("piezas")
    except Exception as exc:  # noqa: BLE001 - SyntaxError, NameError…: sin traza
        donde_ = _ubicacion(exc, PIEZAS_PY)
        return [_fallo(parte, f"{PIEZAS_PY} no carga: {resumen_error(exc, donde_)}: arréglalo "
                              "(ninguna parte se puede comprobar sin él)")]  # fmt: skip
    cambiadas = [n for n, v in CONSTANTES_PIEZAS[parte].items() if getattr(piezas, n, None) != v]
    if cambiadas:
        return [_fallo(parte, f"{PIEZAS_PY}: no cambies {n}: déjala como en la plantilla (el kit "
                              "juzga con ese valor)") for n in cambiadas]  # fmt: skip
    try:
        pruebas = cargar_modulo("pruebas_piezas")
    except Exception as exc:  # noqa: BLE001
        donde_ = _ubicacion(exc, PRUEBAS_PY)
        return [_fallo(parte, f"{PRUEBAS_PY} no carga: {resumen_error(exc, donde_)} (importa tus "
                              "tres piezas: arregla ese fichero)")]  # fmt: skip
    resultados = ejecutar_pruebas(pruebas, parte)
    if not resultados:
        return [_fallo(parte, f"{PRUEBAS_PY}: no hay ninguna prueba test_{parte}_…: vuelve a "
                              "copiarlo del kit")]  # fmt: skip
    hallazgos = []
    for nombre, exc in resultados.items():
        if isinstance(exc, HuecoSinCompletar):
            hallazgos.append(Veredicto("FALLO", parte, f"{PRUEBAS_PY}: {nombre}: {exc}",
                                       sin_completar=True))  # fmt: skip
        elif exc is not None:
            donde_ = _en_piezas(exc) or _ubicacion(exc, PRUEBAS_PY, nombre)
            hallazgos.append(_fallo(parte, f"{PRUEBAS_PY}: {nombre} falla: "
                                           f"{resumen_error(exc, donde_)}"))  # fmt: skip
    if not hallazgos:
        hallazgos.append(_ok(parte, f"{PIEZAS_PY}: las {len(resultados)} pruebas test_{parte}_… "
                                    f"de {PRUEBAS_PY} pasan"))  # fmt: skip
    return list(dict.fromkeys(hallazgos))


def llamar_pieza(parte: str, funcion: str, *args):
    """Una función de tu pieza con tus datos: Problema (sin traza) si falla, con el fichero y la
    línea; HuecoSinCompletar si aún lo es."""
    import piezas

    try:
        return getattr(piezas, funcion)(*args)
    except HuecoSinCompletar:
        raise
    except Exception as exc:  # noqa: BLE001
        # Sin los literales: el mensaje de un error con tus datos puede llevar uno de ellos.
        error = sin_literales(resumen_error(exc, _ubicacion(exc, PIEZAS_PY)))
        raise Problema(f"{funcion} falla con tus datos: {error}") from None


def sin_traza(reglas: Callable[..., list[str]], *args) -> list[str]:
    """Las reglas de una parte sobre lo que da tu pieza con tus datos; si lo que da no se puede
    comprobar (None, otro tipo…), una línea que lo dice, sin traza ni literales."""
    try:
        return reglas(*args)
    except Exception as exc:  # noqa: BLE001
        return [f"lo que da tu pieza no se puede comprobar ({sin_literales(resumen_error(exc))}): "
                "mira qué devuelve con tus datos"]  # fmt: skip


# --- Salida ---------------------------------------------------------------------------------------


def guardar(nombre: str, texto: str, kit: Path = KIT) -> Path:
    """Escribe salida/<nombre> dentro del kit (nunca fuera) y devuelve su ruta."""
    carpeta = kit / SALIDA
    carpeta.mkdir(exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def pagina_html(titulo: str, partes: list) -> str:
    """Una página HTML que se abre sin red: cada figura de Plotly con su JavaScript dentro (la
    primera; las demás lo reutilizan) y los textos y tablas tal cual."""
    import html as h

    import plotly.io as pio

    cuerpo, con_js = [], False
    for p in partes:
        if isinstance(p, str):
            cuerpo.append(p)
        else:
            cuerpo.append(pio.to_html(p, include_plotlyjs=not con_js, full_html=False))
            con_js = True
    return (
        f'<!doctype html>\n<html lang="es">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{h.escape(titulo)}</title>\n</head>\n<body>\n<h1>{h.escape(titulo)}</h1>\n"
        + "\n".join(cuerpo)
        + "\n</body>\n</html>\n"
    )


def tabla_html(titulo: str, cabeceras: Iterable[str], filas: Iterable[Iterable]) -> str:
    """Una tabla HTML con su título (la vista de tabla de un gráfico)."""
    import html as h

    cab = "".join(f"<th>{h.escape(str(c))}</th>" for c in cabeceras)
    cuerpo = "".join(
        "<tr>" + "".join(f"<td>{h.escape(str(c))}</td>" for c in f) + "</tr>" for f in filas
    )
    return (f"<table><caption>{h.escape(titulo)}</caption><thead><tr>{cab}</tr></thead>"
            f"<tbody>{cuerpo}</tbody></table>")  # fmt: skip


# --- Orden ----------------------------------------------------------------------------------------


def estado(parte: str, hallazgos: list[Veredicto]) -> str:
    """OK, sin completar o FALLA de una parte, por sus veredictos."""
    suyos = [h for h in hallazgos if h.que == parte]
    if any(h.sin_completar for h in suyos):
        return "sin completar"
    fallos = sum(h.nivel == "FALLO" for h in suyos)
    if fallos:
        return f"FALLA: {fallos} {'cosa' if fallos == 1 else 'cosas'} que arreglar"
    if not suyos:
        return "sin comprobar"
    return "OK"


def imprimir(hallazgos: Iterable[Veredicto]) -> None:
    valores = secretos()
    for h in hallazgos:
        print(sin_secretos(str(h), valores))


def asegurar_ruta() -> None:
    """Los módulos del kit se importan por su nombre (una sola copia de Problema)."""
    sys.dont_write_bytecode = True  # piezas.py se vuelve a leer cada vez: sin cachés viejas
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))


def argumentos(descripcion: str, argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=descripcion)
    ap.add_argument("--l10", type=Path, default=KIT / L10_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta: solo la forma")
    return ap.parse_args(argv)
