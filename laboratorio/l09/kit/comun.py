"""Lo común del kit del laboratorio L9: rutas de los otros kits, la conexión de solo lectura a tu
base, l9.yml, las consultas que admite el kit, los veredictos (OK, AVISO o FALLO) y la búsqueda de
secretos. Lo usan comprobar_l9.py (make comprobar), panel_kit.py (make panel), rls_kit.py (make
rls) y alerta_kit.py (make alerta).

Ningún mensaje muestra un valor de tus datos (tampoco los valores de la dimensión de tu RLS, los
de «roles» en l9.yml) ni un secreto: nombran la parte, el fichero, la línea, la clave del YAML, la
tabla, el rol y la regla."""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
L4_POR_OMISION = "../l04-kit"
# Toda conexión del kit es de solo lectura, y ninguna consulta tarda más de 60 s (salvo la de make
# rls, que trabaja dentro de una transacción que siempre se revierte: rls_kit.py).
SOLO_LECTURA = "-c default_transaction_read_only=on -c statement_timeout=60000"
PARTES = ("panel", "rls", "alerta")
MARCA = "COMPLETA"
L9_YML = "l9.yml"
NOTA = "nota.md"
CLAVES_SECRETAS = re.compile(r"(_CLAVE|_SAL|PASSWORD|TOKEN|SECRET|API_KEY)", re.I)
MINIMO_SECRETO = 8
URL_CON_CREDENCIALES = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]+@", re.I)
NO_REVISAR = {".venv", "target", "logs", "__pycache__", ".git"}
# Un nombre de tu base: tabla (o esquema.tabla), columna o rol, sin comillas.
NOMBRE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]{0,62}")
TABLA = re.compile(rf"{NOMBRE.pattern}(?:\.{NOMBRE.pattern})?")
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
# aunque vayan dentro de un select; también con el nombre entre comillas ("pg_sleep"(1)).
FUNCIONES_PROHIBIDAS = re.compile(
    r"\b(set_config|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile"
    r"|pg_advisory\w*|pg_try_advisory\w*|pg_sleep\w*|setval|nextval|lo_\w+|dblink\w*|pg_file_write|pg_notify)"
    r"\"?\s*\(",
    re.I,
)


# --- Errores que se explican sin traza ------------------------------------------------------------


class Problema(ValueError):
    """Algo que el kit explica en una línea (sin traza): qué falta y qué hacer."""


class HuecoSinCompletar(Problema):
    """Un «COMPLETA» de l9.yml, panel.yml o alerta.yml, un «-- COMPLETA:» de rls.sql o un «<…>»
    de la nota: lo que aún tienes que escribir."""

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
    """El kit del L4 (L4_KIT; por omisión, ../l04-kit): solo los nombres de las métricas de su
    capa semántica (models/semantic/, la del L7), si las tiene."""
    return _kit("L4_KIT", L4_POR_OMISION)


def metricas_semanticas(l4: Path) -> set[str] | None:
    """Los nombres de las métricas («metrics: - name: …») de los YAML de models/semantic/ del
    kit del L4, o None si no hay capa semántica (sin ella, el kit no compara tus kpi)."""
    carpeta = Path(l4) / "models" / "semantic"
    if not carpeta.is_dir():
        return None
    nombres: set[str] = set()
    for ruta in sorted(carpeta.rglob("*.y*ml")):
        try:
            datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        metricas = datos.get("metrics") if isinstance(datos, dict) else None
        for m in metricas if isinstance(metricas, list) else []:
            if isinstance(m, dict) and isinstance(m.get("name"), str):
                nombres.add(m["name"])
    return nombres


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException | str) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


PISTA_COMILLAS = 'escribe entre comillas los operadores (">=", "!="…) y los textos con «: »'


def no_es_yaml(nombre: str, texto: str, exc: BaseException) -> str:
    """«<nombre>: no es YAML válido (motivo)» y, si el error está en una línea con un operador o
    con «: » dentro de un texto, la línea y que van entre comillas (T11, alumno I3)."""
    mensaje = f"{nombre}: no es YAML válido ({sin_literales(_primera(exc))})"
    marca = getattr(exc, "problem_mark", None)
    if marca is None:
        return mensaje
    lineas = texto.splitlines()
    linea = lineas[marca.line] if marca.line < len(lineas) else ""
    if re.search(r":\s+[<>!=]", linea) or "mapping values" in str(getattr(exc, "problem", "")):
        mensaje += f" en la línea {marca.line + 1}: {PISTA_COMILLAS}"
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
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("rls", "roles",
    "huerta_norte")."""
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
    n = next((lineas[ruta[:i]] for i in range(len(ruta), 0, -1) if ruta[:i] in lineas), None)
    return f"{nombre}, línea {n}" if n else nombre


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


# --- Las consultas del kit ----------------------------------------------------------------------


def validar_sql(sql: str) -> str | None:
    """Por qué una consulta no vale para el kit, o None: una sola sentencia select o with, sin
    nada que escriba. Parte el texto con el mismo analizador que la RLS (rls_kit._partir, el de
    la parte guiada), que lee como PostgreSQL los cuerpos $etiqueta$, los comentarios anidados y
    los literales con escapes (E'…', U&'…' y UESCAPE no se admiten). En la base, además, cada
    consulta va por el protocolo extendido (varias sentencias, rechazadas) y en una transacción
    de solo lectura."""
    from rls_kit import _UESCAPE, FUNCIONES_PROHIBIDAS_RLS, DolarSuelto, SinCerrar, _partir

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
    # La misma lista que la RLS: lo que deja efectos fuera de la transacción de solo lectura
    # (ranuras de replicación, estadísticas…) o ejecuta SQL de un texto. Como llamada: una
    # columna que empieza igual (lo_vendido) no cuenta.
    for nombre in FUNCIONES_PROHIBIDAS_RLS:
        base = r"\w*".join(re.escape(p) for p in nombre.split("*"))
        if re.search(rf"\b{base}\w*\"?\s*\(", limpio, re.IGNORECASE):
            return (
                f"llama a «{nombre.lower()}»: deja efectos que no se deshacen o ejecuta SQL de un "
                "texto; el kit solo lee, con una consulta select o with"
            )
    return None


# --- l9.yml -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TablaRls:
    """Una tabla de tablas en l9.yml: con la columna de la dimensión (columna) o sin ella, con la
    clave que la lleva a la dimensión (via_tabla y via_clave)."""

    tabla: str
    linea: int
    columna: str | None = None
    via_tabla: str | None = None
    via_clave: str | None = None


@dataclass(frozen=True)
class RlsL9:
    fichero: Path
    dimension: str
    columna: str
    tablas: tuple[TablaRls, ...]
    roles: dict = field(compare=False)  # rol → valor (nunca se imprime el valor)
    lector: str = ""
    donde_lector: str = field(default=L9_YML, compare=False)  # «l9.yml, línea N» del lector
    donde_roles: dict = field(default_factory=dict, compare=False)  # rol → «l9.yml, línea N»


@dataclass(frozen=True)
class L9:
    panel: Path | None
    rls: RlsL9 | None
    alerta: Path | None
    lineas: dict = field(default_factory=dict, compare=False)


def _fichero(seccion, ruta: Path) -> Path | None:
    valor = seccion.get("fichero") if isinstance(seccion, dict) else None
    if not isinstance(valor, str) or not valor.strip():
        return None
    p = Path(valor.strip())
    return p if p.is_absolute() else ruta.parent / p


def _escalar(valor) -> bool:
    return (
        isinstance(valor, (str, int, float))
        and not isinstance(valor, bool)
        and str(valor).strip() != ""
    )


def leer_l9(ruta: Path) -> tuple[L9 | None, list[Veredicto]]:
    """l9.yml validado: lo declarado de cada parte (None si esa parte tiene problemas), o los
    problemas, cada uno con su parte y su línea. Un COMPLETA da «sin completar» en su parte."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_fallo(nombre, f"no encuentro {ruta}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(nombre, f"no es YAML válido ({sin_literales(_primera(exc))})")]
    if not isinstance(datos, dict):
        return None, [_fallo(nombre, "es un mapa: version, panel, rls y alerta")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def en(*r) -> str:
        return donde(nombre, lineas, *r)

    # Los COMPLETA, cada uno en la parte de la sección donde está.
    inicios = sorted((n, k[0]) for k, n in lineas.items() if len(k) == 1)
    con_marca = set()
    for n, pista in marcas(texto):
        parte = next((p for i, p in reversed(inicios) if i <= n), nombre)
        parte = parte if parte in PARTES else nombre
        con_marca.add(parte)
        problemas.append(_hueco(parte, f"{nombre}, línea {n}", pista))
    ficheros: dict[str, Path | None] = {}
    for parte, omision in (("panel", "panel.yml"), ("alerta", "alerta.yml")):
        ficheros[parte] = None
        if parte in con_marca:
            continue
        ficheros[parte] = _fichero(datos.get(parte), ruta)
        if ficheros[parte] is None:
            problemas.append(_fallo(parte, f"{en(parte)}: falta «{parte}» con «fichero: "
                                           f"{omision}»"))  # fmt: skip
    rls = None
    if "rls" not in con_marca:
        rls, malos = _leer_rls(datos.get("rls"), ruta, en)
        problemas += [_fallo("rls", m) for m in malos]
    return L9(ficheros["panel"], rls, ficheros["alerta"], lineas), problemas


def _leer_rls(seccion, ruta: Path, en: Callable[..., str]) -> tuple[RlsL9 | None, list[str]]:
    if not isinstance(seccion, dict):
        return None, [f"{en('rls')}: falta «rls» con fichero, dimension, tablas, roles y lector "
                      "(mira la plantilla del kit)"]  # fmt: skip
    malos: list[str] = []
    fichero = _fichero(seccion, ruta)
    if fichero is None:
        malos.append(f"{en('rls', 'fichero')}: falta «fichero: rls.sql»")
    dim = seccion.get("dimension")
    tabla_dim = dim.get("tabla") if isinstance(dim, dict) else None
    columna = dim.get("columna") if isinstance(dim, dict) else None
    if not (isinstance(tabla_dim, str) and TABLA.fullmatch(tabla_dim)
            and isinstance(columna, str) and NOMBRE.fullmatch(columna)):  # fmt: skip
        malos.append(f"{en('rls', 'dimension')}: «dimension» lleva «tabla» y «columna»: nombres "
                     "de tu base (esquema.tabla y columna), sin comillas")  # fmt: skip
    tablas: list[TablaRls] = []
    declaradas = seccion.get("tablas")
    if not isinstance(declaradas, dict) or not declaradas:
        malos.append(f"{en('rls', 'tablas')}: «tablas» es un mapa de tus tablas (esquema.tabla), "
                     "cada una con «columna» o «via: {clave, tabla}»")  # fmt: skip
        declaradas = {}
    for tabla, como in declaradas.items():
        aqui = en("rls", "tablas", tabla)
        n = int(aqui.rsplit(" ", 1)[1]) if "línea" in aqui else 0
        if not isinstance(tabla, str) or not TABLA.fullmatch(tabla):
            malos.append(f"{aqui}: una tabla de «tablas» es un nombre de tu base (esquema.tabla), "
                         "sin comillas")  # fmt: skip
            continue
        via = como.get("via") if isinstance(como, dict) else None
        col = como.get("columna") if isinstance(como, dict) else None
        if (
            isinstance(como, dict)
            and set(como) == {"columna"}
            and isinstance(col, str)
            and NOMBRE.fullmatch(col)
        ):
            tablas.append(TablaRls(tabla, n, columna=col))
        elif (isinstance(como, dict) and set(como) == {"via"} and isinstance(via, dict)
              and set(via) == {"tabla", "clave"} and isinstance(via["tabla"], str)
              and TABLA.fullmatch(via["tabla"]) and isinstance(via["clave"], str)
              and NOMBRE.fullmatch(via["clave"])):  # fmt: skip
            tablas.append(TablaRls(tabla, n, via_tabla=via["tabla"], via_clave=via["clave"]))
        else:
            malos.append(f"{aqui}: la tabla {tabla} lleva «columna» o «via: {{clave, tabla}}» "
                         "(la clave que las une y la tabla de la dimensión)")  # fmt: skip
    roles = seccion.get("roles")
    if not isinstance(roles, dict) or len(roles) < 2:
        malos.append(f"{en('rls', 'roles')}: «roles» declara al menos dos roles, cada uno con su "
                     "valor de la dimensión (con uno solo, la RLS no separa nada)")  # fmt: skip
        roles = roles if isinstance(roles, dict) else {}
    for rol, valor in roles.items():
        aqui = en("rls", "roles", rol)
        if not isinstance(rol, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", rol):
            malos.append(f"{aqui}: un rol es un nombre en minúsculas, sin comillas (letras, "
                         "cifras y _)")  # fmt: skip
        elif not _escalar(valor):
            malos.append(f"{aqui}: el rol {rol} lleva un solo valor de la dimensión (un texto o "
                         "un número)")  # fmt: skip
    lector = seccion.get("lector")
    if not isinstance(lector, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", lector):
        malos.append(f"{en('rls', 'lector')}: «lector» es el rol con el que lee tu herramienta de "
                     "paneles (en minúsculas, sin comillas)")  # fmt: skip
    elif lector in roles:
        malos.append(f"{en('rls', 'lector')}: el lector no es uno de «roles»: lo ve todo")
    if malos:
        return None, malos
    return RlsL9(fichero, tabla_dim, columna, tuple(tablas), dict(roles), lector,
                 en("rls", "lector"), {r: en("rls", "roles", r) for r in roles}), []  # fmt: skip


# --- La nota ------------------------------------------------------------------------------------


def plano(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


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
# Lo mismo dentro de un texto (una sql de panel.yml o de alerta.yml, entera): «password=…»,
# «pwd:…», «contraseña = …» o «clave: …» seguidos de un valor. Con «=», cualquier valor salvo una
# unión entre columnas en código SQL (a.clave = b.clave, columna_igual_a_columna); con «:» y un
# espacio detrás, solo uno que lleva una cifra o un signo, sin contar el guion bajo («la métrica
# clave: kilos_cosechados» es prosa, no un secreto).
CLAVE_SECRETA_EN_TEXTO = re.compile(
    r"(?<![\w-])(?P<clave>password|passwd|pwd|contraseña|contrasena|clave|secret|secreto|token"
    r"|api[_-]?key)\s*(?P<signo>[:=])(?P<espacio>\s*)(?P<valor>[^\s'\"`,;)\]}]{3,})",
    re.I,
)
# Lo mismo en prosa (nota.md, los comentarios de rls.sql), también con el valor entre comillas.
CLAVE_SECRETA_EN_PROSA = re.compile(
    CLAVE_SECRETA_EN_TEXTO.pattern.replace("(?P<valor>", "[\"'`«“‘]?(?P<valor>"), re.I
)
COLUMNA_CUALIFICADA = re.compile(r"[^\W\d]\w{0,62}(?:\.[^\W\d]\w{0,62}){1,2}")


def en_codigo_sql(texto: str, posicion: int) -> bool:
    """Si «posicion» de un texto SQL está en código: fuera de un comentario (-- hasta el fin de la
    línea, /* … */) y de un literal ('…', $$…$$)."""
    return estado_sql(texto, posicion) is None


def estado_sql(texto: str, posicion: int) -> str | None:
    """Dónde está «posicion» de un texto SQL: None (en código), «--» o «/*» (en un comentario),
    «'» o «$$» (en un literal)."""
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
    return estado_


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
    """(posición, clave) de cada secreto escrito dentro de un texto (CLAVE_SECRETA_EN_TEXTO). No
    cuentan una variable de entorno (${…}, env_var(…)), un nulo, prosa tras «: » (solo letras y
    guion bajo) ni una unión entre columnas en código SQL (columna_igual_a_columna). Con
    «prosa» (nota.md, los comentarios de rls.sql: texto sin código), el valor también cuenta
    entre comillas, y la prosa tras «: » puede acabar en un signo de puntuación."""
    hallados = []
    patron = CLAVE_SECRETA_EN_PROSA if prosa else CLAVE_SECRETA_EN_TEXTO
    for m in patron.finditer(texto):
        valor = m["valor"]
        if valor.startswith(("${", "env_var(", "<")) or valor.lower() in SIN_VALOR:
            continue
        palabra = valor.rstrip(".,:;!?»”’") if prosa else valor
        if m["signo"] == ":" and m["espacio"] and re.fullmatch(r"[^\W\d]+", palabra):
            continue
        if columna_igual_a_columna(texto, m):
            continue
        hallados.append((m.start(), m["clave"]))
    return hallados


def secreto_en_texto(texto: str, prosa: bool = False) -> str | None:
    """La clave del primer secreto escrito dentro de un texto (secretos_en_texto), o None."""
    hallados = secretos_en_texto(texto, prosa)
    return hallados[0][1] if hallados else None


CLAVE_SQL = re.compile(r"^(?P<antes>\s*(?:-\s+)?)(?P<clave>sql\w*|periodos)\s*:")


def secretos_en_bloques_sql(lineas: list[str]) -> dict[int, str]:
    """Línea (1, 2…) → clave de cada secreto escrito en un bloque sql de un YAML (sql,
    sql_periodo, periodos): la línea de la clave y las que la continúan (en blanco o con más
    sangría que la columna de la clave), juntas, escaneadas enteras."""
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
        if ruta.suffix == ".sql":  # los comentarios de rls.sql (el código no: «clave = x»)
            en_sql = {
                texto.count("\n", 0, p) + 1: clave
                for p, clave in reversed(secretos_en_texto(texto, prosa=True))
                if estado_sql(texto, p) in ("--", "/*")
            }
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
            elif ruta.suffix in (".sql", ".md") and not ya_dicho:
                # Los comentarios de un .sql (en_sql) y el texto de un .md (nota.md), en prosa.
                clave = en_sql.get(n) if ruta.suffix == ".sql" else secreto_en_texto(linea, True)
                if clave:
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
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))


def main_parte(parte: str, argv: list[str] | None, descripcion: str, comprobar_parte) -> int:
    """La orden de una parte (make panel, make rls o make alerta): l9.yml y
    comprobar_parte(l9, con_base), que conecta solo si lo necesita. Sale con 1 si algo falla."""
    ap = argparse.ArgumentParser(description=descripcion)
    ap.add_argument("--l9", type=Path, default=KIT / L9_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta: solo la forma")
    args = ap.parse_args(argv)
    asegurar_ruta()
    l9, problemas = leer_l9(args.l9)
    hallazgos = [p for p in problemas if p.que in (parte, args.l9.name)]
    if l9 is not None and not hallazgos:
        try:
            hallazgos += comprobar_parte(l9, not args.sin_base)
        except Problema as exc:
            hallazgos.append(de_problema(parte, exc))
    imprimir(hallazgos)
    print(f"{parte}: {estado(parte, hallazgos)}")
    return 1 if any(h.nivel == "FALLO" for h in hallazgos) else 0
