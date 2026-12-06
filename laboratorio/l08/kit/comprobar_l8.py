"""Comprobador de la IA aplicada a tu proyecto (make comprobar). Lee lo que declaras en l8.yml y
recorre las tres partes del laboratorio, con una línea por comprobación (OK, AVISO o FALLO) que
dice la parte, el fichero y la línea, nunca un valor de tus datos ni un secreto:

1. que l8.yml es válido y no le queda ningún COMPLETA, y que cada consulta es una sola sentencia
   select o with (el kit solo lee);
2. anomalias: tu detector.py sobre tu serie (make anomalias, evaluar_detector.py): que no mira el
   futuro, que es determinista y su recall, precisión y alertas con picos inyectados;
3. prevision: tu metodo.py en un backtest con origen móvil frente al estacional ingenuo (make
   prevision, backtest.py);
4. texto_sql: tu conjunto de evaluación de texto a SQL, preguntas.yml, con doble referencia: la
   consulta semántica (MetricFlow, sobre la capa semántica del L7 de tu proyecto) y tu sql dan lo
   mismo (make texto-sql, texto_sql_kit.py). Sin el kit del L7 ni models/semantic/ en tu proyecto
   del L4, AVISO y esta parte se salta;
5. tu nota (nota.md): la ficha del detector, la del método, la regla de decisión del texto a SQL
   (escrita antes de medir), la base jurídica y la clasificación por el Reglamento de IA;
6. que no hay secretos en los ficheros del kit: dice el fichero y la línea, nunca el valor.

Al final, un resumen con una línea por parte: OK, sin completar o FALLA. Sale con 0 si nada falla.

Solo lee: cada conexión a la base es de solo lectura y con un tiempo máximo por consulta, y dbt
parse y mf trabajan sobre una copia del proyecto del L4 en target/ de este kit, que se borra al
terminar. Con --sin-base no conecta: comprueba l8.yml, tus funciones con una serie inventada, el
conjunto de preguntas, la nota y los secretos. Los demás módulos del kit usan lo que da este."""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import unicodedata
import warnings
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
L4_POR_OMISION = "../l04-kit"
L7_POR_OMISION = "../l07-kit"
# Toda conexión del kit es de solo lectura, y ninguna consulta tarda más de 60 s.
SOLO_LECTURA = "-c default_transaction_read_only=on -c statement_timeout=60000"
PARTES = ("anomalias", "prevision", "texto_sql")
MARCA = "COMPLETA"
DETECTOR = "detector.py"
METODO = "metodo.py"
NOTA = "nota.md"
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET|API_KEY)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
NO_REVISAR = {".venv", "target", "logs", "__pycache__", ".git"}
# dbt_packages/ sí se copia (los paquetes que instaló dbt deps): sin él, un proyecto con
# packages.yml no se lee.
NO_COPIAR = shutil.ignore_patterns(".venv", "target", "logs", ".env", "__pycache__", ".git",
                                   ".user.yml")  # fmt: skip
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Lo que una consulta del kit no puede llevar: solo lee (la sesión de solo lectura lo impide
# además en la base).
# Como palabras clave, no como nombres: «comment» o «lock» pueden ser columnas («select comment
# from t», «where lock = 1»); detrás de un nombre de columna viene una coma, un operador, from,
# as… Las órdenes que escriben con una forma fija (delete from, insert into, update … set, for
# update) se buscan con esa forma.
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
# aunque vayan dentro de un select.
FUNCIONES_PROHIBIDAS = re.compile(
    r"\b(set_config|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile"
    r"|pg_advisory\w*|pg_sleep\w*|setval|nextval|lo_\w+|dblink\w*|pg_file_write|pg_notify)\s*\(",
    re.I,
)
# Las temporadas habituales de cada frecuencia (otra da un AVISO, no un FALLO).
FRECUENCIAS = {"D": ("diaria", (7, 365)), "W": ("semanal", (52,)), "MS": ("mensual", (12,))}


# --- Errores que se explican sin traza ------------------------------------------------------------


class Problema(ValueError):
    """Algo que el kit explica en una línea (sin traza): qué falta y qué hacer."""


class HuecoSinCompletar(Problema):
    """Un «COMPLETA» de l8.yml, preguntas.yml o la nota, o una función de detector.py o metodo.py
    que aún lanza NotImplementedError("completa …")."""

    def __init__(self, donde: str, pista: str):
        super().__init__(f"sin completar: {donde}: {pista}")


# --- Rutas de los otros kits --------------------------------------------------------------------


def casa(ruta: str) -> Path:
    """Una ruta con ~ al principio que el shell no ha expandido (zsh no lo hace tras «=»)."""
    if ruta == "~" or ruta.startswith("~/"):
        ruta = str(Path.home()) + ruta[1:]
    return Path(ruta)


def _kit(variable: str, omision: str) -> Path:
    ruta = casa(os.environ.get(variable) or omision)
    return ruta if ruta.is_absolute() else (KIT / ruta).resolve()


def kit_l3() -> Path:
    """El kit del L3 (L3_KIT; por omisión, ../l03-kit): solo se lee su .env, la conexión."""
    return _kit("L3_KIT", L3_POR_OMISION)


def kit_l4() -> Path:
    """El kit del L4 (L4_KIT; por omisión, ../l04-kit): tu proyecto dbt."""
    return _kit("L4_KIT", L4_POR_OMISION)


def kit_l7() -> Path | None:
    """El kit del L7 (L7_KIT; por omisión, ../l07-kit), si está: solo dice si hiciste su
    transferencia (la capa semántica vive en tu proyecto del L4)."""
    ruta = _kit("L7_KIT", L7_POR_OMISION)
    return ruta if (ruta / "l7.yml").is_file() else None


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException | str) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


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
    """Valor → de dónde viene («PROYECTO_CLAVE del .env del L3»): las claves secretas de los .env
    del L3 y del L4 y las del entorno (contraseñas, sales, tokens, claves de API)."""
    encontrados = {}
    for kit, etiqueta in ((kit_l3(), "L3"), (kit_l4(), "L4")):
        for nombre, valor in leer_env(kit / ".env").items():
            if CLAVES_SECRETAS.search(nombre) and len(valor) >= MINIMO_SECRETO:
                encontrados.setdefault(valor, f"{nombre} del .env del {etiqueta}")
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


def error_de_base(exc: BaseException) -> str:
    """Un error de la base en una línea, sin secretos ni literales."""
    import psycopg

    texto = sin_secretos(_primera(exc))
    if isinstance(exc, (Problema, psycopg.OperationalError)):
        return f"no se pudo conectar: {texto}: ¿está levantada la base (make base en el L3)?"
    return f"la base respondió con un error ({type(exc).__name__}): {sin_literales(texto)}"


def num(x: float, decimales: int = 2) -> str:
    """Un número con coma decimal."""
    return f"{x:.{decimales}f}".replace(".", ",")


def lineas_yaml(texto: str) -> dict[tuple, int]:
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("prevision",
    "tramos", "1-7")."""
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


def marcas(texto: str) -> list[tuple[int, str]]:
    """(línea, pista) de cada COMPLETA fuera de un comentario."""
    salida = []
    for n, linea in enumerate(texto.splitlines(), 1):
        if MARCA in linea and not linea.lstrip().startswith("#"):
            pista = linea.split(MARCA, 1)[1].lstrip(":").strip().rstrip("\"'").strip()
            salida.append((n, pista or "cámbialo por lo tuyo"))
    return salida


# --- Veredictos ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Veredicto:
    nivel: str  # OK, AVISO o FALLO
    que: str
    mensaje: str
    sin_completar: bool = field(default=False, compare=False)
    saltada: bool = field(default=False, compare=False)

    def __str__(self) -> str:
        return f"{self.nivel} {self.que}: {self.mensaje}"


def _ok(que, mensaje):
    return Veredicto("OK", que, mensaje)


def _aviso(que, mensaje, saltada=False):
    return Veredicto("AVISO", que, mensaje, saltada=saltada)


def _fallo(que, mensaje):
    return Veredicto("FALLO", que, mensaje)


def de_problema(que: str, exc: Problema) -> Veredicto:
    """El FALLO de un Problema; «sin completar» si es un hueco."""
    return Veredicto(
        "FALLO", que, sin_secretos(str(exc)), sin_completar=isinstance(exc, HuecoSinCompletar)
    )


# --- 1. l8.yml ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class SerieL8:
    """Una serie declarada en l8.yml (anomalias o prevision)."""

    parte: str
    sql: str
    temporada: int
    donde: str  # «l8.yml, línea N», la de su sql
    horizonte: int = 0
    tramos: tuple[tuple[str, int, int], ...] = ()


@dataclass(frozen=True)
class L8:
    anomalias: SerieL8 | None
    prevision: SerieL8 | None
    preguntas: Path | None
    lineas: dict = field(default_factory=dict, compare=False)


def _entero(valor) -> int | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, str) and re.fullmatch(r"\s*\d+\s*", valor):
        return int(valor)
    return None


def leer_l8(ruta: Path) -> tuple[L8 | None, list[Veredicto]]:
    """l8.yml validado: lo declarado de cada parte (None si esa parte tiene problemas), o los
    problemas, cada uno con su parte y su línea. Un COMPLETA da «sin completar» en su parte."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_fallo(nombre, f"no encuentro {ruta}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(nombre, f"no es YAML válido ({_primera(exc)})")]
    if not isinstance(datos, dict):
        return None, [_fallo(nombre, "es un mapa: version, anomalias, prevision y texto_sql")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def donde(*ruta_yaml) -> str:
        n = next((lineas[ruta_yaml[:i]] for i in range(len(ruta_yaml), 0, -1)
                  if ruta_yaml[:i] in lineas), None)  # fmt: skip
        return f"{nombre}, línea {n}" if n else nombre

    # Los COMPLETA, cada uno en la parte de la sección donde está.
    inicios = sorted((n, k[0]) for k, n in lineas.items() if len(k) == 1)
    con_marca = set()
    for n, pista in marcas(texto):
        parte = next((p for i, p in reversed(inicios) if i <= n), nombre)
        parte = parte if parte in PARTES else nombre
        con_marca.add(parte)
        problemas.append(
            Veredicto(
                "FALLO", parte, f"sin completar: {nombre}, línea {n}: {pista}", sin_completar=True
            )  # fmt: skip
        )
    series: dict[str, SerieL8 | None] = {}
    for parte in ("anomalias", "prevision"):
        series[parte] = None
        if parte in con_marca:
            continue
        seccion = datos.get(parte)
        if not isinstance(seccion, dict):
            problemas.append(_fallo(parte, f"{donde(parte)}: falta «{parte}» (mira la plantilla "
                                           "del kit: sql y temporada)"))  # fmt: skip
            continue
        antes = len(problemas)
        sql = seccion.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            problemas.append(_fallo(parte, f"{donde(parte, 'sql')}: falta «sql»: la consulta de "
                                           "tu serie (columnas fecha y valor)"))  # fmt: skip
        else:
            motivo = validar_sql(sql)
            if motivo:
                problemas.append(_fallo(parte, f"{donde(parte, 'sql')}: {motivo}"))
        temporada = _entero(seccion.get("temporada"))
        if temporada is None or temporada < 2:
            problemas.append(_fallo(parte, f"{donde(parte, 'temporada')}: «temporada» es un "
                                           "entero de 2 o más: 7 si tu serie es diaria, 12 si es "
                                           "mensual"))  # fmt: skip
        horizonte, tramos = 0, ()
        if parte == "prevision":
            horizonte = _entero(seccion.get("horizonte")) or 0
            if horizonte < 1:
                problemas.append(
                    _fallo(
                        parte,
                        f"{donde(parte, 'horizonte')}: «horizonte» es "
                        "un entero de 1 o más: los periodos que prevés",
                    )
                )
            tramos, malos = _leer_tramos(seccion.get("tramos"), horizonte)
            problemas += [_fallo(parte, f"{donde(parte, 'tramos')}: {m}") for m in malos]
        if len(problemas) == antes:
            series[parte] = SerieL8(parte, sql.strip(), temporada, donde(parte, "sql"),
                                    horizonte, tramos)  # fmt: skip
    preguntas = None
    if "texto_sql" not in con_marca:
        seccion = datos.get("texto_sql")
        valor = seccion.get("preguntas") if isinstance(seccion, dict) else None
        if not isinstance(valor, str) or not valor.strip():
            problemas.append(_fallo("texto_sql", f"{donde('texto_sql')}: falta «texto_sql» con "
                                                 "«preguntas: preguntas.yml»"))  # fmt: skip
        else:
            preguntas = Path(valor.strip())
            preguntas = preguntas if preguntas.is_absolute() else (ruta.parent / preguntas)
    return L8(series["anomalias"], series["prevision"], preguntas, lineas), problemas


def _leer_tramos(valor, horizonte: int) -> tuple[tuple[tuple[str, int, int], ...], list[str]]:
    """Los tramos del horizonte ({"1-7": [1, 7], …}), validados."""
    if not isinstance(valor, dict) or not valor:
        return (), ['«tramos» es un mapa de tramos del horizonte, como {"1-7": [1, 7], '
                    '"8-28": [8, 28]}']  # fmt: skip
    tramos, malos = [], []
    for nombre, limites in valor.items():
        a, b = (limites + [None, None])[:2] if isinstance(limites, list) else (None, None)
        a, b = _entero(a), _entero(b)
        if a is None or b is None or not 1 <= a <= b or (horizonte and b > horizonte):
            malos.append(f"el tramo «{nombre}» va de un periodo a otro, [primero, último], entre "
                         f"1 y el horizonte ({horizonte})")  # fmt: skip
            continue
        tramos.append((str(nombre), a, b))
    return tuple(tramos), malos


def _sin_comentarios_ni_literales(sql: str) -> str:
    """La consulta sin comentarios y con cada literal o identificador entre comillas vacío."""
    salida, i = [], 0
    while i < len(sql):
        c = sql[i]
        if sql.startswith("--", i):
            fin = sql.find("\n", i)
            i = len(sql) if fin < 0 else fin
        elif sql.startswith("/*", i):
            fin = sql.find("*/", i + 2)
            i = len(sql) if fin < 0 else fin + 2
            salida.append(" ")
        elif c in "'\"":
            fin = i + 1
            while fin < len(sql):
                if sql[fin] == c and sql[fin + 1 : fin + 2] == c:
                    fin += 2
                    continue
                if sql[fin] == c:
                    break
                fin += 1
            salida.append(c + c)
            i = fin + 1
        else:
            salida.append(c)
            i += 1
    return "".join(salida)


def validar_sql(sql: str) -> str | None:
    """Por qué una consulta no vale para el kit, o None: una sola sentencia select o with, sin
    nada que escriba. La sesión de solo lectura lo impide además en la base."""
    limpio = _sin_comentarios_ni_literales(sql).strip().rstrip(";").strip()
    if not limpio:
        return "la consulta está vacía"
    if ";" in limpio:
        return "lleva más de una sentencia (un «;» en medio): una sola consulta select o with"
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
    return None


# --- Las series, de tu base -----------------------------------------------------------------------


def _frecuencia(fechas) -> str:
    """D, W-<día> o MS: la frecuencia de unas fechas ordenadas y sin repetir."""
    import numpy as np

    if len(fechas) < 2:
        raise Problema("devuelve una sola fecha: hace falta una fila por periodo")
    if (fechas != fechas.normalize()).any():
        raise Problema(
            "hay fechas con hora: agrupa por día, semana o mes (date_trunc('day', …)::date)"
        )
    dias = np.asarray((fechas[1:] - fechas[:-1]).days)
    if (fechas.day == 1).all() and dias.min() >= 28:
        return "MS"
    if dias.min() >= 7 and (dias % 7 == 0).all():
        return "W-" + ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")[fechas[0].weekday()]
    if (fechas.day == 1).all() and dias.min() >= 1 and dias.max() > 1:
        raise Problema(
            "las fechas son primeros de mes con saltos irregulares: agrupa por mes "
            "(date_trunc('month', …)::date)"
        )
    return "D"


@dataclass(frozen=True)
class SerieLeida:
    serie: object  # pd.Series con índice regular (freq) y NaN en los huecos
    avisos: tuple[Veredicto, ...]


def serie_de_filas(columnas: list[str], filas: list[tuple], parte: str, temporada: int):
    """La serie de una consulta (columnas fecha y valor): índice regular con su frecuencia y NaN
    en los huecos; los AVISO de huecos y de temporada. Los problemas, sin valores."""
    import numpy as np
    import pandas as pd

    if [c.lower() for c in columnas] != ["fecha", "valor"]:
        raise Problema(
            f"la consulta devuelve {len(columnas)} columnas ({', '.join(columnas)}): hacen falta "
            "exactamente dos, fecha y valor"
        )
    if not filas:
        raise Problema("la consulta no devuelve ninguna fila")
    tabla = pd.DataFrame(filas, columns=["fecha", "valor"])
    if tabla["fecha"].isna().any():
        raise Problema(f"{int(tabla['fecha'].isna().sum())} filas con la fecha nula")
    try:
        fechas = pd.to_datetime(tabla["fecha"], utc=False)
        if getattr(fechas.dt, "tz", None) is not None:
            fechas = fechas.dt.tz_localize(None)
    except (TypeError, ValueError):
        raise Problema("la columna fecha no es una fecha (date o timestamp)") from None
    repetidas = int(fechas.duplicated().sum())
    if repetidas:
        raise Problema(
            f"{repetidas} fechas repetidas: una fila por periodo (group by la fecha del periodo)"
        )
    valores = pd.to_numeric(tabla["valor"].map(lambda v: v if v is not None else np.nan),
                            errors="coerce")  # fmt: skip
    if valores.isna().sum() > tabla["valor"].isna().sum():
        raise Problema("la columna valor no es numérica")
    serie = pd.Series(valores.astype(float).to_numpy(), index=pd.DatetimeIndex(fechas))
    serie = serie.sort_index()
    frecuencia = _frecuencia(serie.index)
    indice = pd.date_range(serie.index[0], serie.index[-1], freq=frecuencia, name="fecha")
    if not serie.index.isin(indice).all():
        raise Problema("las fechas no siguen una frecuencia regular (día, semana o mes)")
    serie = serie.reindex(indice).rename("valor")
    avisos = []
    huecos = int(serie.isna().sum())
    if huecos:
        avisos.append(
            _aviso(
                parte,
                f"la serie tiene {huecos} huecos de {len(serie)} periodos (sin fila o con valor "
                "nulo): llegan como NaN a tu función",
            )
        )
    nombre, habituales = FRECUENCIAS["W" if frecuencia.startswith("W") else frecuencia]
    if temporada not in habituales:
        avisos.append(
            _aviso(
                parte,
                f"tu serie es {nombre} y temporada es {temporada}: lo habitual es "
                f"{' o '.join(str(h) for h in habituales)}; revisa l8.yml",
            )
        )
    return SerieLeida(serie, tuple(avisos))


def leer_serie(con, declarada: SerieL8) -> SerieLeida:
    """La serie de l8.yml, leída en la sesión de solo lectura."""
    import psycopg

    motivo = validar_sql(declarada.sql)
    if motivo:
        raise Problema(f"{declarada.donde}: {motivo}")
    try:
        cur = con.execute(declarada.sql)
        columnas = [d.name for d in cur.description or []]
        filas = cur.fetchall()
    except psycopg.Error as exc:
        raise Problema(f"{declarada.donde}: la consulta falla: {error_de_base(exc)}") from None
    try:
        return serie_de_filas(columnas, filas, declarada.parte, declarada.temporada)
    except Problema as exc:
        raise Problema(f"{declarada.donde}: {exc}") from None


def serie_inventada(temporada: int, periodos: int | None = None):
    """Una serie inventada (ciclo, tendencia suave y ruido, semilla fija) para probar tus
    funciones sin la base (--sin-base): diaria, o mensual si la temporada es 12."""
    import numpy as np
    import pandas as pd

    periodos = periodos or max(20 * temporada, 140)
    rng = np.random.default_rng(8)
    t = np.arange(periodos)
    valores = 100 + 0.05 * t + 10 * np.sin(2 * np.pi * t / temporada) + rng.normal(0, 2, periodos)
    frecuencia = "MS" if temporada == 12 else "D"
    indice = pd.date_range("2031-01-01", periods=periodos, freq=frecuencia, name="fecha")
    return pd.Series(valores, index=indice, name="valor")


# --- Tus funciones (detector.py y metodo.py) ----------------------------------------------------


def cargar_funcion(fichero: str, funcion: str, carpeta: Path = KIT) -> Callable:
    """La función de tu fichero, o un Problema que dice qué hacer (sin completar si no existe)."""
    ruta = carpeta / fichero
    if not ruta.is_file():
        raise HuecoSinCompletar(
            fichero, f"no lo encuentro: cópialo de plantillas/{fichero} y completa {funcion}"
        )
    nombre = f"_l8_{Path(fichero).stem}_{abs(hash(os.fspath(ruta)))}"
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = modulo
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            spec.loader.exec_module(modulo)
    except SyntaxError as exc:
        raise Problema(f"{fichero}, línea {exc.lineno}: error de sintaxis: {exc.msg}") from None
    except Exception as exc:
        raise Problema(
            f"{fichero}{_linea_en(exc, ruta)}: no se importa: {type(exc).__name__}: "
            f"{sin_literales(sin_secretos(_primera(exc)))[:200]}"
        ) from None
    f = getattr(modulo, funcion, None)
    if not callable(f):
        raise Problema(f"{fichero} no define la función {funcion} (mira la plantilla)")
    f.__l8_fichero__ = (fichero, ruta)
    return f


def _linea_en(exc: BaseException, ruta: Path | None) -> str:
    """«, línea N» del último punto de tu fichero en la traza, o nada."""
    if ruta is None:
        return ""
    marcos = [m for m in traceback.extract_tb(exc.__traceback__) if Path(m.filename) == ruta]
    return f", línea {marcos[-1].lineno}" if marcos else ""


def llamar(f: Callable, *args):
    """Tu función con sus argumentos, sin avisos de numpy ni trazas: un NotImplementedError
    («completa …») es un hueco; cualquier otro error, un Problema con el tipo y la línea, nunca el
    mensaje (puede llevar un valor de tus datos)."""
    fichero, ruta = getattr(f, "__l8_fichero__", (getattr(f, "__name__", "tu función"), None))
    nombre = getattr(f, "__name__", "tu función")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return f(*args)
    except NotImplementedError as exc:
        if str(exc).strip().startswith("completa"):
            raise HuecoSinCompletar(fichero, sin_secretos(_primera(exc))[:300]) from None
        raise Problema(
            f"{fichero}{_linea_en(exc, ruta)}: {nombre} lanza NotImplementedError"
        ) from None
    except Exception as exc:
        raise Problema(
            f"{fichero}{_linea_en(exc, ruta)}: {nombre} lanza {type(exc).__name__}: pruébala a "
            "mano (uv run python) para ver el detalle"
        ) from None


# --- El proyecto dbt del L4, en una copia ---------------------------------------------------------


def dbt_ejecutable() -> str:
    """El dbt del mismo entorno que este Python (el de uv.lock del kit)."""
    junto = Path(sys.executable).with_name("dbt")
    if junto.is_file():
        return os.fspath(junto)
    encontrado = shutil.which("dbt")
    if not encontrado:
        raise Problema("no encuentro dbt: ejecuta las órdenes con make (uv run --locked)")
    return encontrado


def entorno_dbt(extra: dict[str, str] | None = None) -> dict[str, str]:
    quitar = {"PGOPTIONS", "DBT_PROFILES_DIR", "DBT_PROJECT_DIR", "DBT_TARGET_PATH"}
    entorno = {k: v for k, v in os.environ.items() if k not in quitar}
    entorno.update(DO_NOT_TRACK="1", DBT_SEND_ANONYMOUS_USAGE_STATS="False")
    return {**entorno, **(extra or {})}


@contextlib.contextmanager
def copia_del_proyecto(l4: Path) -> Iterator[Path]:
    """Una copia del proyecto del L4 (sin .env, target/ ni logs/) en target/ de este kit, que se
    borra al salir: dbt parse y mf trabajan en ella, nunca en el kit del L4."""
    if not (l4 / "dbt_project.yml").is_file():
        raise Problema(
            f"no encuentro {l4}/dbt_project.yml, el del kit del L4 (tu proyecto dbt): "
            "L4_KIT=$HOME/ruta/al/l04-kit"
        )
    (KIT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="copia-", dir=KIT / "target") as carpeta:
        copia = Path(carpeta) / "proyecto"
        shutil.copytree(l4, copia, ignore=NO_COPIAR, symlinks=False)
        yield copia


def ejecutar_dbt(copia: Path, argumentos: list[str]):
    """dbt con la copia como proyecto y como carpeta de perfiles; target/ y logs/ dentro de ella."""
    orden = [
        dbt_ejecutable(), *argumentos, "--project-dir", os.fspath(copia), "--profiles-dir",
        os.fspath(copia), "--target-path", os.fspath(copia / "target"), "--log-path",
        os.fspath(copia / "logs"), "--no-use-colors", "--no-partial-parse",
    ]  # fmt: skip
    try:
        return subprocess.run(
            orden, cwd=copia, env=entorno_dbt(), capture_output=True, text=True, timeout=1800
        )
    except subprocess.TimeoutExpired:
        raise Problema(f"dbt {argumentos[0]} no terminó en 30 min: revisa tu proyecto del L4 "
                       "(make dbt en su kit)") from None  # fmt: skip


def explicar_dbt(salida: str, copia: Path | None = None) -> str:
    """Lo que importa de un error de dbt, en una línea, con las rutas de tu proyecto (no las de la
    copia), sin secretos ni literales de la base."""
    lineas = [ANSI.sub("", x).strip() for x in salida.splitlines()]
    lineas = [re.sub(r"^\d\d:\d\d:\d\d\s+", "", x) for x in lineas if x.strip()]
    if copia is not None:
        lineas = [x.replace(os.fspath(copia) + "/", "").replace(os.fspath(copia), ".")
                  for x in lineas]  # fmt: skip
    errores = [
        x for x in lineas
        if re.search(r"error|not found|could not", x, re.I)
        and not re.search(r"^(Encountered an error|Done\.|Finished running)", x)
    ]  # fmt: skip
    utiles = [
        x for x in (errores or lineas) if not x.startswith(("Running with dbt", "Registered"))
    ]
    texto = " ".join(dict.fromkeys(utiles[:4]))[:600] or "dbt falló sin decir por qué"
    return sin_literales(sin_secretos(texto))


@dataclass(frozen=True)
class Parse:
    manifest: dict
    semantica: dict  # semantic_manifest.json


def parse(copia: Path) -> Parse | str:
    """dbt parse de la copia (no conecta): sus artefactos, o el error en una línea."""
    r = ejecutar_dbt(copia, ["parse", "--quiet"])
    manifest = copia / "target" / "manifest.json"
    if r.returncode != 0 or not manifest.is_file():
        return explicar_dbt(r.stdout + r.stderr, copia)
    semantica = copia / "target" / "semantic_manifest.json"
    return Parse(
        json.loads(manifest.read_text(encoding="utf-8")),
        json.loads(semantica.read_text(encoding="utf-8")) if semantica.is_file() else {},
    )


def entorno_mf(copia: Path) -> dict[str, str]:
    """El de mf: la copia como proyecto y como carpeta de perfiles, y la sesión de solo lectura
    con su tiempo máximo por consulta."""
    return entorno_dbt({"DBT_PROFILES_DIR": os.fspath(copia), "PGOPTIONS": SOLO_LECTURA})


def mf(copia: Path, argumentos: list[str], timeout: int = 600):
    """mf (MetricFlow) por mf_sin_red.py, que no pregunta a PyPI, en la copia del proyecto."""
    orden = [sys.executable, os.fspath(KIT / "mf_sin_red.py"), *argumentos]
    try:
        return subprocess.run(
            orden, cwd=copia, env=entorno_mf(copia), capture_output=True, text=True,
            timeout=timeout,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise Problema(f"MetricFlow no terminó en {timeout // 60} min: prueba esa consulta con "
                       "make consultar del kit del L7") from None  # fmt: skip


def explicar_mf(texto: str) -> str:
    """Una línea con lo que importa de un error de MetricFlow (sin la traza de Python)."""
    lineas = [ANSI.sub("", x).strip() for x in texto.splitlines()]
    utiles = [
        x for x in lineas
        if x and not x.startswith(("Traceback", 'File "', "^", "~", "During handling", "The above"))
    ]  # fmt: skip
    errores = [x for x in utiles if re.search(r"error|exception|invalid|not found", x, re.I)]
    linea = (errores or utiles or ["MetricFlow ha fallado sin mensaje"])[0]
    return sin_literales(sin_secretos(linea[:400]))


# --- 5. La nota -----------------------------------------------------------------------------------


def _plano(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


SECCIONES = {  # título (sin tildes ni mayúsculas) → qué es
    "ficha del detector": "la ficha de tu detector",
    "ficha del metodo": "la ficha de tu método de previsión",
    "regla de decision del texto a sql": "la regla de decisión del texto a SQL, escrita antes de "
    "medir",
    "base juridica": "la base jurídica del uso que propones (art. 6 del RGPD)",
    "reglamento de ia": "la clasificación de tu uso por el Reglamento de IA",
}
MINIMO_PALABRAS = 15
HUECO_NOTA = re.compile(r"<[^<>\n]*(?:\s|…)[^<>\n]*>|<…>")
NIVELES_RIA = ("prohibid", "alto riesgo", "transparencia", "sin obligaciones", "riesgo minimo",
               "riesgo limitado", "no es un sistema de ia")  # fmt: skip


def comprobar_nota(ruta: Path) -> list[Veredicto]:
    """Las cinco secciones de la nota, con su título, sin «<…>» y con algo escrito."""
    if not ruta.is_file():
        return [_fallo("nota", f"no encuentro {ruta.name}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    titulos: dict[str, tuple[int, list[str]]] = {}
    actual = None
    for n, linea in enumerate(texto.splitlines(), 1):
        m = re.match(r"^#{2,3}\s+(.*?)\s*#*\s*$", linea)
        if m:
            plano = _plano(m.group(1)).strip()
            actual = next((s for s in SECCIONES if plano.startswith(s)), None)
            if actual and actual not in titulos:
                titulos[actual] = (n, [])
            elif actual in titulos and titulos[actual][1]:
                actual = None  # repetida: cuenta la primera
            continue
        if actual:
            titulos[actual][1].append(linea)
    hallazgos = []
    huecos = [n for n, linea in enumerate(texto.splitlines(), 1) if HUECO_NOTA.search(linea)]
    if huecos:
        hallazgos.append(
            Veredicto(
                "FALLO",
                "nota",
                f"sin completar: {ruta.name}, línea {huecos[0]}: quedan "
                f"{len(huecos)} líneas con «<…>»: cámbialas por lo tuyo",
                sin_completar=True,
            )  # fmt: skip
        )
    for seccion, que in SECCIONES.items():
        if seccion not in titulos:
            hallazgos.append(_fallo("nota", f"{ruta.name}: falta la sección «{que}» (un título "
                                            "## como el de la plantilla)"))  # fmt: skip
            continue
        n, cuerpo = titulos[seccion]
        contenido = " ".join(cuerpo)
        palabras = len(re.findall(r"\w+", HUECO_NOTA.sub(" ", contenido)))
        if palabras < MINIMO_PALABRAS and not huecos:
            hallazgos.append(_fallo("nota", f"{ruta.name}, línea {n}: la sección «{que}» tiene "
                                            f"{palabras} palabras: escríbela"))  # fmt: skip
            continue
        plano = _plano(contenido)
        if (
            seccion == "base juridica"
            and not huecos
            and not re.search(r"\bart(?:iculo|\.)?\s*6\b|\b6\.1\b", plano)
        ):
            hallazgos.append(_fallo("nota", f"{ruta.name}, línea {n}: la base jurídica cita el "
                                            "artículo 6 del RGPD (qué letra del 6.1, o el fin "
                                            "compatible del 6.4, y por qué)"))  # fmt: skip
        if (
            seccion == "reglamento de ia"
            and not huecos
            and not any(x in plano for x in NIVELES_RIA)
        ):
            hallazgos.append(
                _fallo(
                    "nota",
                    f"{ruta.name}, línea {n}: di cómo clasificas tu uso "
                    "(práctica prohibida, alto riesgo, obligaciones de "
                    "transparencia o sin obligaciones específicas), o que "
                    "no es un sistema de IA (art. 3.1)",
                )
            )
    if not hallazgos:
        hallazgos.append(_ok("nota", f"{ruta.name} tiene sus {len(SECCIONES)} secciones"))
    return hallazgos


# --- 6. Secretos ----------------------------------------------------------------------------------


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
# Lo mismo dentro de un texto (la pregunta de preguntas.yml o la sql de l8.yml, entera):
# «password=…», «pwd:…», «contraseña = …» o «clave: …» seguidos de un valor. Con «=», cualquier
# valor salvo una unión entre columnas en código SQL (a.clave = b.clave, columna_igual_a_columna);
# con «:» y
# un espacio detrás, solo uno que lleva una cifra o un signo, sin contar el guion bajo («la
# métrica clave: kilos_cosechados» es prosa, no un secreto).
CLAVE_SECRETA_EN_TEXTO = re.compile(
    r"(?<![\w-])(?P<clave>password|passwd|pwd|contraseña|contrasena|clave|secret|secreto|token"
    r"|api[_-]?key)\s*(?P<signo>[:=])(?P<espacio>\s*)(?P<valor>[^\s'\"`,;)\]}]{3,})",
    re.I,
)


COLUMNA_CUALIFICADA = re.compile(r"[^\W\d]\w{0,62}(?:\.[^\W\d]\w{0,62}){1,2}")


def en_codigo_sql(texto: str, posicion: int) -> bool:
    """Si «posicion» de un texto SQL está en código: fuera de un comentario (-- hasta el fin de la
    línea, /* … */) y de un literal ('…', $$…$$)."""
    i, estado = 0, None
    while i < posicion:
        dos = texto[i : i + 2]
        if estado is None:
            if dos in ("--", "/*", "$$"):
                estado, i = dos, i + 2
                continue
            if texto[i] == "'":
                estado = "'"
        elif estado == "--" and texto[i] == "\n":
            estado = None
        elif (estado == "/*" and dos == "*/") or (estado == "$$" and dos == "$$"):
            estado, i = None, i + 2
            continue
        elif estado == "'" and texto[i] == "'":
            estado = None
        i += 1
    return estado is None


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


def secretos_en_texto(texto: str) -> list[tuple[int, str]]:
    """(posición, clave) de cada secreto escrito dentro de un texto (CLAVE_SECRETA_EN_TEXTO). No
    cuentan una variable de entorno (${…}, env_var(…)), un nulo, prosa tras «: » (solo letras y
    guion bajo) ni una unión entre columnas en código SQL (columna_igual_a_columna)."""
    hallados = []
    for m in CLAVE_SECRETA_EN_TEXTO.finditer(texto):
        valor = m["valor"]
        if valor.startswith(("${", "env_var(", "<")) or valor.lower() in SIN_VALOR:
            continue
        if m["signo"] == ":" and m["espacio"] and re.fullmatch(r"[^\W\d]+", valor):
            continue
        if columna_igual_a_columna(texto, m):
            continue
        hallados.append((m.start(), m["clave"]))
    return hallados


def secreto_en_texto(texto: str) -> str | None:
    """La clave del primer secreto escrito dentro de un texto (secretos_en_texto), o None."""
    hallados = secretos_en_texto(texto)
    return hallados[0][1] if hallados else None


CLAVE_SQL = re.compile(r"^(?P<antes>\s*(?:-\s+)?)(?P<clave>sql)\s*:")


def secretos_en_bloques_sql(lineas: list[str]) -> dict[int, str]:
    """Línea (1, 2…) → clave de cada secreto escrito en un bloque «sql» de un YAML: la línea de la
    clave y las que la continúan (en blanco o con más sangría que la columna de «sql»), juntas,
    escaneadas enteras (comentarios, literales de varias líneas, $$…$$)."""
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
    en línea y no una variable de entorno: env_var(…) de dbt o ${…})."""
    valor = re.sub(r"\s+#.*$", "", valor).strip()
    if valor.startswith(("|", ">")):
        return True
    if valor.lower() in SIN_VALOR or valor.startswith(("&", "*", "{", "[")):
        return False
    return "env_var(" not in valor and not re.fullmatch(r"[\"']?\$\{\w+\}[\"']?", valor)


def comprobar_secretos(raiz: Path = KIT) -> list[Veredicto]:
    """Los ficheros de este kit: los valores secretos de los .env y del entorno, una URL con
    credenciales y, en los YAML, una clave secreta con un valor escrito. Dice el fichero y la
    línea, nunca el valor."""
    valores = secretos()
    hallazgos = []
    revisados = 0
    prefijo = f"{raiz.name}/"
    for ruta in ficheros(raiz):
        try:
            texto = ruta.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        revisados += 1
        nombre = prefijo + ruta.relative_to(raiz).as_posix()
        en_sql = secretos_en_bloques_sql(texto.splitlines())
        for n, linea in enumerate(texto.splitlines(), 1):
            for valor, origen in valores.items():
                if valor in linea:
                    mensaje = f"{nombre}, línea {n}: el valor de {origen}: quítalo del fichero"
                    hallazgos.append(_fallo("secretos", mensaje))
            s = CLAVE_SECRETA_YAML.match(linea)
            ya_dicho = any(v in linea for v in valores)
            if (ruta.suffix in (".yml", ".yaml") and s and valor_escrito(s["valor"])
                    and not ya_dicho):  # fmt: skip
                hallazgos.append(_fallo("secretos", f"{nombre}, línea {n}: «{s['clave']}» tiene "
                                                    "un valor escrito en el fichero: léelo del "
                                                    "entorno, nunca en un fichero"))  # fmt: skip
            elif ruta.suffix in (".yml", ".yaml") and not ya_dicho:
                # Dentro de un texto o de una sql: en el valor de la clave, en su bloque sql (que
                # puede seguir en otras líneas) o en la línea entera.
                if clave := en_sql.get(n) or secreto_en_texto(s["valor"] if s else linea):
                    hallazgos.append(_fallo("secretos", f"{nombre}, línea {n}: «{clave}» lleva "
                                                        "un valor escrito dentro del texto: "
                                                        "quítalo del fichero"))  # fmt: skip
            if URL_CON_CREDENCIALES.search(linea):
                hallazgos.append(
                    _fallo("secretos", f"{nombre}, línea {n}: una URL con usuario y contraseña")
                )
    if not hallazgos:
        hallazgos.append(
            _ok(
                "secretos",
                f"ninguno en {revisados} ficheros de este kit ({len(valores)} valores "
                "secretos de los .env y del entorno buscados)",
            )  # fmt: skip
        )
    return hallazgos


# --- Orden ----------------------------------------------------------------------------------------


def estado(parte: str, hallazgos: list[Veredicto]) -> str:
    """OK, sin completar, saltada o FALLA de una parte, por sus veredictos."""
    suyos = [h for h in hallazgos if h.que == parte]
    if any(h.sin_completar for h in suyos):
        return "sin completar"
    fallos = sum(h.nivel == "FALLO" for h in suyos)
    if fallos:
        return f"FALLA: {fallos} {'cosa' if fallos == 1 else 'cosas'} que arreglar"
    if any(h.saltada for h in suyos):
        return "saltada (mira el AVISO)"
    if not suyos:
        return "sin comprobar"
    return "OK"


def comprobar(ruta_l8: Path, con_base: bool) -> list[Veredicto]:
    """Todas las comprobaciones, en orden."""
    import backtest
    import evaluar_detector
    import texto_sql_kit

    hallazgos: list[Veredicto] = []
    l8, problemas = leer_l8(ruta_l8)
    if l8 is not None and not problemas:
        hallazgos.append(_ok(ruta_l8.name, "las tres partes declaradas, sin ningún COMPLETA"))
    hallazgos += problemas
    l4 = kit_l4()
    con = None
    if con_base and l8 is not None and (l8.anomalias or l8.prevision or l8.preguntas):
        import psycopg

        try:
            con = conectar()
        except (Problema, psycopg.Error) as exc:
            hallazgos.append(_fallo("base", error_de_base(exc)))
    try:
        if l8 is not None:
            if l8.anomalias is not None:
                hallazgos += evaluar_detector.comprobar(l8.anomalias, con, con_base)
            if l8.prevision is not None:
                hallazgos += backtest.comprobar(l8.prevision, con, con_base)
            hallazgos += texto_sql_kit.comprobar(l8.preguntas, l4, con, con_base)
    finally:
        if con is not None:
            con.close()
    hallazgos += comprobar_nota(KIT / NOTA)
    hallazgos += comprobar_secretos(KIT)
    if not con_base:
        hallazgos.append(
            _aviso(
                "base",
                "sin tu base (--sin-base): tus funciones, probadas con "
                "una serie inventada; sin MetricFlow ni tus sql",
            )
        )
    return hallazgos


def imprimir(hallazgos: Iterable[Veredicto]) -> None:
    valores = secretos()
    for h in hallazgos:
        print(sin_secretos(str(h), valores))


def main_parte(parte: str, argv: list[str] | None, descripcion: str, comprobar_parte) -> int:
    """La orden de una parte (make anomalias, make prevision o make texto-sql): l8.yml, la
    conexión de solo lectura y comprobar_parte(l8, con, con_base). Sale con 1 si algo falla."""
    import psycopg

    ap = argparse.ArgumentParser(description=descripcion)
    ap.add_argument("--l8", type=Path, default=KIT / "l8.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta: prueba tus funciones "
                                                            "con una serie inventada")  # fmt: skip
    args = ap.parse_args(argv)
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))
    l8, problemas = leer_l8(args.l8)
    hallazgos = [p for p in problemas if p.que in (parte, args.l8.name)]
    if l8 is not None and not hallazgos:
        con = None
        if not args.sin_base:
            try:
                con = conectar()
            except (Problema, psycopg.Error) as exc:
                hallazgos.append(_fallo("base", error_de_base(exc)))
        try:
            hallazgos += comprobar_parte(l8, con, not args.sin_base)
        except Problema as exc:
            hallazgos.append(de_problema(parte, exc))
        finally:
            if con is not None:
                con.close()
    imprimir(hallazgos)
    print(f"{parte}: {estado(parte, hallazgos)}")
    return 1 if any(h.nivel == "FALLO" for h in hallazgos) else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l8", type=Path, default=KIT / "l8.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta (ni MetricFlow ni sql)")
    args = ap.parse_args(argv)
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))
    try:
        hallazgos = comprobar(args.l8, not args.sin_base)
    except Problema as exc:
        hallazgos = [de_problema("kits", exc)]
    imprimir(hallazgos)
    print("Resumen:")
    for parte in (*PARTES, "nota"):
        print(f"  {parte:<10} {estado(parte, hallazgos)}")
    fallos = sum(h.nivel == "FALLO" for h in hallazgos)
    if fallos:
        print(f"FALLO l8: {fallos} comprobaciones fallan")
        return 1
    if args.sin_base:
        print("OK l8: nada falla en lo que se comprueba sin la base (tus series, sin comprobar)")
        return 0
    print(linea_final({p: estado(p, hallazgos) for p in (*PARTES, "nota")}))
    return 0


QUE_ES = {
    "anomalias": "tu detector",
    "prevision": "tu método",
    "texto_sql": "tu conjunto de texto a SQL",
    "nota": "tu nota",
}


def _enumerar(cosas: list[str]) -> str:
    return cosas[0] if len(cosas) == 1 else f"{', '.join(cosas[:-1])} y {cosas[-1]}"


def linea_final(estados: dict[str, str]) -> str:
    """El OK final sin fallos: solo lo que está en OK se da por listo; lo demás, con su estado
    (una parte saltada no está lista)."""
    listas = [QUE_ES[p] for p, e in estados.items() if e == "OK"]
    otras = [f"{p}, {e}" for p, e in estados.items() if e != "OK"]
    linea = "OK l8: " + (
        f"{_enumerar(listas)} {'está listo' if len(listas) == 1 else 'están listos'}"
        if listas
        else "nada falla"
    )
    if len(listas) == 1 and listas[0] == QUE_ES["nota"]:
        linea = linea.replace("está listo", "está lista")
    return linea + (f"; {'; '.join(otras)}" if otras else "")


if __name__ == "__main__":
    # Por su nombre, como lo importan los demás módulos del kit: una sola copia de Problema.
    sys.path.insert(0, str(KIT))
    import comprobar_l8

    sys.exit(comprobar_l8.main())
