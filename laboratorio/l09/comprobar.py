"""Comprobador de la parte guiada del laboratorio L9 (make -C platform l9-comprobar).

Comprueba las tres piezas que construyes en el laboratorio y resume, por pieza, una línea:

    panel   OK
    rls     sin completar
    alerta  FALLA: 2 cosas que arreglar

- panel: tu platform/viz/superset/paneles_propios.yml (plantilla en laboratorio/l09/plantillas/).
  Lo une a paneles.yml con construir.py de tu clon (cargar_spec) y lo valida con sus reglas
  (validar); además, que tenga el actor experiencia, un panel suyo cuya descripción empieza por
  DESCRIPCION y los mínimos (MINIMOS_PANEL). Esta es la parte estática; la receta de make hace
  después, si está bien, la parte viva con Superset (aplicar_superset.sh --comprobar y --medir
  como experiencia) y este comprobador solo deja pasar su veredicto (--vivo).
- rls: tu platform/db/dwh/laboratorio/rls_hotel.sql. Primero el texto: solo las sentencias de
  LISTA_BLANCA_RLS y ninguna de PROHIBIDO_RLS (sin contar comentarios ni cadenas), con su línea y
  sin ejecutar nada. Después, con el administrador del almacén (DWH_USER y DWH_PASSWORD), lo aplica
  dos veces dentro de una transacción que siempre se revierte y comprueba con SET LOCAL ROLE que
  cada rol rls_hotel_<hotel> ve lo mismo que Superset le deja ver en cada tabla del panel de
  dirección de hotel, que el lector de Superset y el propietario lo siguen viendo todo y que los
  demás roles que leían cada tabla (de los permisos) siguen viendo lo que veían. Al final, que no
  queda nada.
- alerta: la alerta nueva de la sección informes de tu paneles_propios.yml. Su forma, con las
  reglas de construir.py; después ejecuta su consulta como bi_reader en una sesión de solo lectura
  y dice solo «saltaría», «no saltaría con el último dato» o «no se puede evaluar (sin dato)».

Sale con 0 si todas las piezas comprobadas están en OK y con 1 si no. La salida nombra la pieza,
el fichero, la línea, la clave del YAML, la tabla, el rol y la regla; nunca un valor ni un
recuento de filas del almacén, ni un secreto del entorno. De la RLS, como mucho, cuántos hoteles
distintos ve cada rol.

Uso: python comprobar.py [--pieza PIEZA] [--viz DIR] [--dwh DIR] (PIEZA también en la variable
L9_PIEZA; DIR, las carpetas platform/viz/superset y platform/db/dwh del clon, por omisión /viz y
/dwh, las del contenedor). python comprobar.py --vivo lee de la entrada la salida de
aplicar_superset.sh y deja solo su veredicto. Lo que comparte con los comprobadores de otros
laboratorios (resumir, secretos) va copiado aquí, con sus propias constantes."""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import NamedTuple
from urllib.parse import quote, quote_plus

PIEZAS = ("panel", "rls", "alerta")  # en el orden del laboratorio
PREFIJOS: dict[str, tuple[str, ...]] = {}  # el L9 no tiene pruebas de piezas (sin esqueletos)
PROPIOS = "paneles_propios.yml"
RLS = "laboratorio/rls_hotel.sql"
ACTOR = "experiencia"
DESCRIPCION = "Táctico, semanal."
SIN_TOCAR = "CAMBIA"  # lo que marca la plantilla del panel en lo que hay que cambiar
MARCA_RLS = "-- COMPLETA:"  # la de cada hueco de la plantilla de la RLS
MINIMOS_PANEL = {"numero_nps": 1, "repeticion": 1, "aspectos_en_rojo": 1}
MINIMO_TEXTO = {
    "numero_nps": "números de NPS (tipo numero con la métrica nps)",
    "repeticion": (
        "gráficos de la tasa de repetición (kpi_periodo filtrado por kpi tasa_repeticion, o un "
        "dataset sobre exp_repeticion_mensual)"
    ),
    "aspectos_en_rojo": (
        "gráficos de los días en rojo de los aspectos (dias_en_rojo de exp_aspectos_diario)"
    ),
}
# Los nombres de los informes de paneles.yml (lo vigila test_constantes_iguales_a_la_referencia):
# la alerta del laboratorio es nueva.
INFORMES_DE_REFERENCIA: tuple[str, ...] = (
    "Seguimiento de la meta de O3 (cancelación OTA mensual por hotel)",
    "KPI de dirección por hotel (semanal)",
)
# R7: las sentencias que admite rls_hotel.sql, por su comienzo (DO, solo para crear un rol si no
# existe), y lo que se rechaza en cualquier parte del texto sin comentarios ni cadenas. Mismos
# nombres en el kit (F29).
LISTA_BLANCA_RLS: tuple[str, ...] = (
    "CREATE ROLE", "GRANT", "REVOKE", "ALTER TABLE", "CREATE POLICY", "ALTER POLICY",
    "DROP POLICY IF EXISTS", "COMMENT ON", "DO",
)  # fmt: skip
# Funciones con efectos que el ROLLBACK no deshace o que salen de la transacción, por su
# comienzo («*» es cualquier trozo del nombre): las expresiones de USING se ejecutan al consultar
# como cada rol. Ficheros y objetos grandes, otras bases, secuencias, otras sesiones y bloqueos
# consultivos; lo que ejecuta SQL de un texto (donde no se vería lo demás); ranuras y orígenes de
# replicación; y el servidor (estadísticas, configuración, WAL, copias, notificaciones).
FUNCIONES_PROHIBIDAS_RLS: tuple[str, ...] = (
    "DBLINK", "PG_READ", "LO_", "NEXTVAL", "SETVAL", "PG_TERMINATE_BACKEND", "PG_CANCEL_BACKEND",
    "PG_ADVISORY", "PG_TRY_ADVISORY",
    "QUERY_TO_XML*", "TABLE_TO_XML*", "CURSOR_TO_XML*", "DATABASE_TO_XML*", "SCHEMA_TO_XML*",
    "TS_STAT", "TS_REWRITE",
    "PG_CREATE_*_SLOT", "PG_DROP_REPLICATION_SLOT", "PG_COPY_*_SLOT", "PG_REPLICATION_ORIGIN_*",
    "PG_LOGICAL_*", "PG_REPLICATION_SLOT_*", "PG_CREATE_RESTORE_POINT",
    "PG_STAT_RESET*", "PG_RELOAD_CONF", "PG_ROTATE_LOGFILE", "PG_SWITCH_WAL", "PG_PROMOTE",
    "PG_BACKUP_*", "SET_CONFIG", "PG_NOTIFY", "PG_LS_*", "PG_FILE_*",
)  # fmt: skip
PROHIBIDO_RLS: tuple[str, ...] = (
    "COMMIT", "ROLLBACK", "PROGRAM", "ALTER SYSTEM", "SET ROLE", "EXECUTE", "\\",
    *FUNCIONES_PROHIBIDAS_RLS,
)  # fmt: skip
# Las opciones que admite CREATE ROLE (también en el DO); VALID UNTIL, con su cadena, y PASSWORD
# solo NULL: una contraseña escrita en el fichero sería un secreto en lo que entregas.
OPCIONES_ROL: tuple[str, ...] = (
    "LOGIN", "NOLOGIN", "INHERIT", "NOINHERIT", "PASSWORD NULL", "VALID UNTIL",
)  # fmt: skip
PREFIJO_ROL = "rls_hotel_"
ACTOR_HOTEL = "dir_hotel"
CADENA = "CADENA"
ESPERA_BLOQUEO = "5s"  # lock_timeout: un panel abierto o make pipeline no la bloquean más
ESPERA_SENTENCIA = "60s"  # statement_timeout
ANCHO = max(len(p) for p in PIEZAS)
MAX_ERROR = 300
CLON_VIZ = "platform/viz/superset"
PROPIOS_CLON = f"{CLON_VIZ}/{PROPIOS}"
RLS_CLON = f"platform/db/dwh/{RLS}"
PLANTILLA_PANEL = f"laboratorio/l09/plantillas/{PROPIOS}"
PLANTILLA_RLS = "laboratorio/l09/plantillas/rls_hotel.sql"
SIN_PANEL = f"sin panel propio: copia {PLANTILLA_PANEL} a {PROPIOS_CLON} y cambia cada {SIN_TOCAR}"
SIN_RLS = f"sin RLS: copia {PLANTILLA_RLS} a {RLS_CLON} y completa cada «{MARCA_RLS}»"
SIN_ALERTA = (
    f"sin alerta nueva: añade una de tipo alerta en «informes» de {PROPIOS_CLON} (el final de la "
    "plantilla)"
)
SIN_SUPERSET = (
    f"esta copia no tiene Superset ({CLON_VIZ}/construir.py): actualiza tu clon a la etapa L9"
)
SIN_VIVO = "Superset no ha dado su veredicto: repite make -C platform l9-comprobar PIEZA=panel"
IDEMPOTENTE = (
    "hazlo repetible: DROP POLICY IF EXISTS antes de cada CREATE POLICY y cada CREATE ROLE dentro "
    "de su DO"
)


def con_remedio(problema: str) -> str:
    """El motivo de _aplicar y, si falla la segunda pasada, qué hacer (T11, alumno I1)."""
    return f"{problema}: {IDEMPOTENTE}" if problema.startswith("no es idempotente") else problema


BLOQUEO = (
    "otra sesión usa la tabla (make orquestar, make pipeline o un panel abierto): repite cuando "
    "termine"
)
EVALUACIONES = ("saltaría", "no saltaría con el último dato", "no se puede evaluar (sin dato)")
OPERADORES: dict[str, Callable] = {
    ">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
}  # fmt: skip

_NOMBRE_SECRETO = re.compile(r"PASSWORD|(^|_)(TOKEN|SECRET|SAL|KEY)(_|$)", re.IGNORECASE)


# --- Lo común: secretos y resumir ----------------------------------------------------------------


def _limpio(texto: str, env: Mapping[str, str] | None = None) -> str:
    """Sustituye por *** los valores secretos del entorno (claves, tokens, contraseñas, la sal) y
    sus formas codificadas para URL."""
    formas: set[str] = set()
    for nombre, valor in (os.environ if env is None else env).items():
        if len(valor) >= 4 and _NOMBRE_SECRETO.search(nombre):
            formas |= {valor, quote(valor, safe=""), quote(valor), quote_plus(valor)}
    for forma in sorted(formas, key=len, reverse=True):
        texto = texto.replace(forma, "***")
    return texto


def _corto(texto: str) -> str:
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= MAX_ERROR else texto[: MAX_ERROR - 1] + "…"


def _primera(exc: BaseException) -> str:
    """La primera línea del mensaje de un error (de PostgreSQL: sin DETAIL ni CONTEXT)."""
    lineas = str(exc).strip().splitlines()
    return _corto(_limpio(lineas[0] if lineas else type(exc).__name__))


def veredicto(problemas: Sequence[str], vacio: str) -> str:
    """ "OK", "sin completar" (si el único problema es «vacio») o "FALLA: N cosas que arreglar"."""
    if not problemas:
        return "OK"
    if list(problemas) == [vacio]:
        return "sin completar"
    n = len(problemas)
    return f"FALLA: {n} cosa{'s' if n != 1 else ''} que arreglar"


def _suyas(pieza: str, nombre: str) -> bool:
    return any(nombre.startswith(f"test_{p}_") for p in PREFIJOS.get(pieza, (pieza,)))


def resumir(resultados: dict[str, str | None], marcas: dict[str, bool]) -> list[tuple[str, str]]:
    """(pieza, veredicto) por cada pieza de «marcas» (pieza → aún tiene huecos), en el orden del
    laboratorio. Las pruebas de una pieza son las de sus prefijos (PREFIJOS; por omisión, su
    nombre). Veredicto: "OK", "sin completar" o "FALLA: <prueba>, <prueba>…"."""
    salida = []
    for pieza in sorted(marcas, key=lambda p: PIEZAS.index(p) if p in PIEZAS else 99):
        suyas = {n: e for n, e in resultados.items() if _suyas(pieza, n)}
        fallan = [n for n, e in suyas.items() if e is not None]
        if marcas[pieza]:
            salida.append((pieza, "sin completar"))
        elif not suyas:
            salida.append((pieza, f"FALLA: no se ha ejecutado ninguna prueba de {pieza}"))
        elif fallan:
            salida.append((pieza, "FALLA: " + ", ".join(fallan)))
        else:
            salida.append((pieza, "OK"))
    return salida


# --- construir.py del clon y paneles_propios.yml --------------------------------------------------

_CONSTRUIR: ModuleType | None = None


def cargar_construir(viz: Path) -> ModuleType:
    """construir.py de la carpeta platform/viz/superset del clon (solo biblioteca estándar y
    PyYAML; carga sql_prohibido.py de su lado). FileNotFoundError si la copia no tiene Superset."""
    global _CONSTRUIR
    ruta = Path(viz) / "construir.py"
    if not ruta.is_file():
        raise FileNotFoundError(SIN_SUPERSET)
    spec = importlib.util.spec_from_file_location(f"construir_l09_{abs(hash(ruta))}", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    _CONSTRUIR = modulo
    return modulo


def _construir() -> ModuleType:
    if _CONSTRUIR is None:  # p. ej., las pruebas que llaman a tablas_rls sin cargarlo antes
        for viz in (Path(os.environ.get("L9_VIZ", "/viz")),
                    Path(__file__).resolve().parents[2] / CLON_VIZ):  # fmt: skip
            if (viz / "construir.py").is_file():
                return cargar_construir(viz)
        raise FileNotFoundError(SIN_SUPERSET)
    return _CONSTRUIR


def _cambia_que_quedan(texto: str) -> tuple[list[int], list[int]]:
    """(líneas con CAMBIA fuera de «informes», las de dentro), sin contar los comentarios."""
    fuera, dentro, en_informes = [], [], False
    for n, linea in enumerate(texto.splitlines(), 1):
        if linea and not linea[0].isspace() and not linea.startswith("#"):
            en_informes = linea.startswith("informes:")
        sin_comentario = linea.split(" #")[0] if not linea.lstrip().startswith("#") else ""
        if SIN_TOCAR in sin_comentario:
            (dentro if en_informes else fuera).append(n)
    return fuera, dentro


def _cargar(viz: Path, construir: ModuleType) -> tuple[dict | None, str, list[str]]:
    """(spec unida, texto del propio, problemas al unir). Sin propio: (None, "", [])."""
    propios = Path(viz) / PROPIOS
    if not propios.is_file():
        return None, "", []
    try:
        texto = propios.read_text(encoding="utf-8")
        spec = construir.cargar_spec(Path(viz) / "paneles.yml", propios)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return None, "", [_corto(_limpio(x)) for x in str(exc).splitlines() if x.strip()]
    return spec, texto, []


# --- panel -------------------------------------------------------------------------------------


def _filtra_kpi(g: dict, kpi: str) -> bool:
    for f in g.get("filtros") or []:
        if not isinstance(f, dict) or f.get("columna") != "kpi":
            continue
        valor = f.get("valor")
        if f.get("op", "==") == "==" and valor == kpi:
            return True
        if f.get("op") == "IN" and isinstance(valor, list) and kpi in valor:
            return True
    return False


def _cuenta(spec: dict, graficos: list[str]) -> dict[str, int]:
    cuenta = dict.fromkeys(MINIMOS_PANEL, 0)
    for k in graficos:
        g = spec["graficos"].get(k)
        if not isinstance(g, dict):
            continue
        ds = (spec.get("datasets") or {}).get(g.get("dataset")) or {}
        tabla = ds.get("tabla") if isinstance(ds, dict) else None
        metricas = g.get("metricas") or []
        if g.get("tipo") == "numero" and "nps" in metricas:
            cuenta["numero_nps"] += 1
        if (tabla == "kpi_periodo" and _filtra_kpi(g, "tasa_repeticion")) or (
            tabla == "exp_repeticion_mensual"
        ):
            cuenta["repeticion"] += 1
        if tabla == "exp_aspectos_diario" and "dias_en_rojo" in metricas:
            cuenta["aspectos_en_rojo"] += 1
    return cuenta


def revisar_panel(spec: dict, sem: dict) -> list[str]:
    """Las reglas de construir.validar (sin las de los informes: son de la pieza alerta), el actor,
    el panel de experiencia con su nivel y frecuencia, y los mínimos."""
    construir = _construir()
    try:
        errores = construir.validar(spec, sem)
    except Exception as exc:  # una forma que validar no espera: una línea, sin traza
        errores = [f"paneles_propios.yml no tiene la forma de paneles.yml ({_primera(exc)})"]
    problemas = [e for e in errores if not e.startswith(("informe ", "informes "))]
    if ACTOR not in (spec.get("actores") or []):
        problemas.append(f"falta el actor {ACTOR} en actores")
    paneles = spec.get("paneles") or {}
    suyos = [k for k, p in paneles.items() if isinstance(p, dict) and p.get("actor") == ACTOR]
    if not suyos:
        if isinstance(paneles.get(ACTOR), dict):
            otro = paneles[ACTOR].get("actor")
            problemas.append(f"panel {ACTOR}: es de {otro}; su actor es {ACTOR}")
        else:
            problemas.append(f"no hay ningún panel del actor {ACTOR}")
        return problemas
    for k in suyos:
        if not str(paneles[k].get("descripcion") or "").startswith(DESCRIPCION):
            problemas.append(
                f"panel {k}: la descripción debe empezar por «{DESCRIPCION}» (nivel y "
                "frecuencia): escríbelo al principio"
            )
    graficos = [g for k in suyos for fila in paneles[k].get("filas") or [] for g in fila]
    cuenta = _cuenta(spec, graficos)
    for clave, minimo in MINIMOS_PANEL.items():
        if cuenta[clave] < minimo:
            problemas.append(
                f"faltan {MINIMO_TEXTO[clave]}: hay {cuenta[clave]}, como mínimo {minimo}"
            )
    return problemas


def comprobar_panel(viz: Path, construir: ModuleType, plantilla: Path) -> tuple[str, list[str]]:
    """(veredicto, problemas) de la parte estática del panel."""
    spec, texto, problemas = _cargar(viz, construir)
    if problemas:
        return veredicto(problemas, SIN_PANEL), problemas
    if spec is None:
        return "sin completar", [SIN_PANEL]
    quedan, _ = _cambia_que_quedan(texto)
    if quedan:
        try:
            en_plantilla, _ = _cambia_que_quedan(Path(plantilla).read_text(encoding="utf-8"))
        except OSError:
            en_plantilla = []
        if len(quedan) >= len(en_plantilla) > 0:
            return "sin completar", [SIN_PANEL]
        problemas = [f"{PROPIOS_CLON}, línea {n}: queda un {SIN_TOCAR}" for n in quedan]
        return veredicto(problemas, SIN_PANEL), problemas
    try:
        sem = construir.cargar(Path(viz) / "generado" / "semantica.yml")
    except Exception as exc:
        problemas = [f"{CLON_VIZ}/generado/semantica.yml: no se puede leer ({_primera(exc)})"]
        return veredicto(problemas, SIN_PANEL), problemas
    problemas = revisar_panel(spec, sem)
    return veredicto(problemas, SIN_PANEL), problemas


VIVO_RLS = "Superset: cada dirección de hotel solo ve su hotel y cada usuario solo sus paneles."
VIVO_MEDIR = re.compile(rf"^Superset: \d+ gráficos de {ACTOR} por debajo de ([\d.,]+) s")
_VIVO_INFORMATIVAS = ("Superset al día", "Superset: paneles y gráficos de otro dueño")
_VE_OTROS = re.compile(r" ve \[[^\]]*\] en ")


def filtrar_salida_viva(salida: str) -> tuple[str, list[str]]:
    """(veredicto, líneas) de la salida de aplicar_superset.sh --comprobar y --medir como
    experiencia (F21): solo el veredicto. Fuera los AVISO (qué dirección de hotel no tiene filas en
    un dataset opcional), las líneas informativas y los tiempos; de un fallo, el motivo, sin los
    hoteles que ve una dirección («ve filas de otro hotel»)."""
    rls, medir = False, ""
    problemas: list[str] = []
    saltar = False
    for linea in salida.splitlines():
        if not linea.strip():
            continue
        sangrada = linea[0].isspace()
        if sangrada and saltar:
            continue
        saltar = False
        texto = linea.strip()
        if texto == VIVO_RLS:
            rls = True
        elif m := VIVO_MEDIR.match(texto):
            medir = m.group(1)
        elif texto.startswith(("AVISO", "Superset: AVISO")) or texto.startswith(_VIVO_INFORMATIVAS):
            saltar = True
        elif texto.endswith(":") and not sangrada:
            continue  # la cabecera de una lista de motivos («… NO se cumple:»)
        else:
            problemas.append(_corto(_limpio(_VE_OTROS.sub(" ve filas de otro hotel en ", texto))))
    if not problemas and not (rls and medir):
        problemas = [SIN_VIVO]
    if problemas:
        return veredicto(problemas, ""), problemas
    return "OK", [
        f"cada usuario, {ACTOR} incluido, ve solo sus paneles y cada dirección de hotel, su hotel",
        f"los gráficos de los paneles de {ACTOR} responden en menos de {medir} s",
    ]


# --- rls: el texto ----------------------------------------------------------------------------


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


def _ident(c: str) -> bool:
    return c.isalnum() or c in "_$" or ord(c) >= 0x80


class Sentencia(NamedTuple):
    linea: int  # donde empieza
    texto: str  # sin comentarios, cada cadena como '' y cada cuerpo $…$ como $$
    cuerpos: list[str]  # los cuerpos $…$, tal cual
    crudo: str  # el texto original, sin el «;» (lo que se ejecuta)
    escapes: list[str]  # E'…', U&'…' o U&"…" fuera de comentarios (no se admiten)


def _partir(sql: str) -> list[Sentencia]:
    """Las sentencias del texto. Parte por «;» fuera de comentarios, cadenas ('…', E'…', "…") y
    cuerpos $etiqueta$…$etiqueta$ (los comentarios /* */ se anidan, como en PostgreSQL), y anota
    los literales con escapes (E'…', U&'…', U&"…"). SinCerrar si algo queda abierto: con la línea
    del primer literal que parece mal emparejado, si lo hay (una cadena con «;» y salto de línea
    dentro, que se tragó el fin de una sentencia; un COMMENT de varias líneas sin «;» no; o un
    cuerpo $…$ que no va tras DO, IS o AS, o que se cierra en un comentario o ante un DO), porque
    ahí empieza el error; si no, con la del que queda abierto."""
    n, i = len(sql), 0
    sentencias: list[Sentencia] = []
    actual: list[str] = []
    cuerpos: list[str] = []
    escapes: list[str] = []
    inicio: int | None = None
    desde_crudo = 0
    sospecha: int | None = None

    def linea(pos: int) -> int:
        return sql.count("\n", 0, pos) + 1

    def empieza(pos: int) -> None:
        nonlocal inicio, desde_crudo
        if inicio is None:
            inicio, desde_crudo = linea(pos), pos

    def sospechar(pos: int) -> None:
        nonlocal sospecha
        if sospecha is None:
            sospecha = linea(pos)

    def sin_cerrar(pos: int) -> SinCerrar:
        return SinCerrar(linea(pos) if sospecha is None else sospecha)

    while i < n:
        c = sql[i]
        if c in "uU" and sql[i + 1 : i + 3] in ("&'", '&"') and (i == 0 or not _ident(sql[i - 1])):
            escapes.append(f"U&{sql[i + 2]}…{sql[i + 2]}")
            empieza(i)
            actual.append(" ")
            i += 2  # el literal o el identificador, en la vuelta siguiente
        elif c == "-" and sql.startswith("--", i):
            while i < n and sql[i] not in "\r\n":
                i += 1
            actual.append(" ")
        elif c == "/" and sql.startswith("/*", i):
            desde, nivel, i = i, 1, i + 2
            while nivel:
                if i >= n:
                    raise sin_cerrar(desde)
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
                    raise sin_cerrar(desde)
                if barra and sql[i] == "\\":
                    i += 2
                elif sql[i] == "'" and sql.startswith("''", i):
                    i += 2
                elif sql[i] == "'":
                    i += 1
                    break
                else:
                    i += 1
            if re.search(r";\s*\n", sql[desde:i]):  # se tragó el fin de una sentencia
                sospechar(desde)
            if barra and actual and actual[-1] in "eE":
                actual.pop()
                escapes.append("E'…'")
            actual.append("''")
        elif c == '"':
            empieza(i)
            desde, i = i, i + 1
            while True:
                if i >= n:
                    raise sin_cerrar(desde)
                if sql.startswith('""', i):
                    i += 2
                elif sql[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
            if re.search(r";\s*\n", sql[desde:i]):  # se tragó el fin de una sentencia
                sospechar(desde)
            actual.append(sql[desde:i])
        elif c == "$" and (i == 0 or not _ident(sql[i - 1])) and (m := _DOLAR.match(sql, i)):
            empieza(i)
            etiqueta = m.group(0)
            fin = sql.find(etiqueta, m.end())
            if fin < 0:
                raise sin_cerrar(i)
            if (
                not re.search(r"\b(DO|IS|AS|PLPGSQL)\s*$", sql[max(0, i - 30) : i], re.I)
                or "--" in sql[sql.rfind("\n", 0, fin) + 1 : fin]
                or re.search(r"\bDO\s*$", sql[max(0, fin - 30) : fin], re.I)
            ):
                sospechar(i)
            cuerpos.append(sql[m.end() : fin])
            actual.append("$$")
            i = fin + len(etiqueta)
        elif c == "$" and (i == 0 or not _ident(sql[i - 1])):
            raise DolarSuelto(linea(i))  # $1 o un $ que no reconocemos: mejor no adivinar
        elif c == ";":
            texto = "".join(actual).strip()
            if texto:
                crudo = sql[desde_crudo:i]
                sentencias.append(Sentencia(inicio or linea(i), texto, cuerpos, crudo, escapes))
            actual, cuerpos, escapes, inicio = [], [], [], None
            i += 1
        else:
            if not c.isspace():
                empieza(i)
            actual.append(c)
            i += 1
    texto = "".join(actual).strip()
    if texto:
        sentencias.append(Sentencia(inicio or 1, texto, cuerpos, sql[desde_crudo:], escapes))
    return sentencias


def sentencias_rls(sql: str) -> list[tuple[int, str]]:
    """(línea, primera palabra en mayúsculas) de cada sentencia, sin comentarios ni cadenas."""
    return [(s.linea, _primera_palabra(s.texto)) for s in _partir(sql)]


def _primera_palabra(texto: str) -> str:
    m = re.match(r"\s*(\\?[A-Za-z_]+)", texto)
    return m.group(1).upper() if m else texto.split()[0]


def _patron(prohibido: str) -> re.Pattern:
    # «*» es cualquier trozo de nombre (PG_CREATE_*_SLOT).
    partes = r"\s+".join(re.escape(p).replace(r"\*", r"\w*") for p in prohibido.split())
    antes = r"\b" if prohibido[0].isalnum() else ""
    # Prefijos (sin \b al final): pg_read_file, dblink_exec, lo_import, pg_advisory_lock… y los
    # que acaban en «*» (QUERY_TO_XML*: query_to_xml, query_to_xmlschema…).
    prefijo = prohibido in ("PG_READ", "DBLINK", "PG_ADVISORY", "PG_TRY_ADVISORY")
    despues = r"\b" if prohibido[-1].isalnum() and not prefijo else ""
    return re.compile(antes + partes + despues, re.IGNORECASE)


_PROHIBIDOS = [(p, _patron(p)) for p in PROHIBIDO_RLS]
_UESCAPE = re.compile(r"\bUESCAPE\b", re.IGNORECASE)
_ALTER_TABLE = re.compile(
    r"ALTER TABLE (IF EXISTS )?(ONLY )?\S+( \*)? (ENABLE|FORCE) ROW LEVEL SECURITY", re.IGNORECASE
)
# El cuerpo de un DO admitido, exactamente: uno o más «IF NOT EXISTS (SELECT [1|*] FROM
# [pg_catalog.]pg_roles WHERE rolname = '<literal>') THEN CREATE ROLE …; END IF;» dentro de
# BEGIN … END (cada cadena como ''), sin llamadas a funciones ni más expresiones.
_CUERPO_DO = re.compile(
    r"BEGIN (IF NOT EXISTS \(SELECT ((1|\*) )?FROM (PG_CATALOG\.)?PG_ROLES WHERE ROLNAME = ''\) "
    r"THEN CREATE ROLE [^;()']+; END IF; )+END;?",
    re.IGNORECASE,
)
# GRANT: solo USAGE en esquemas y SELECT en tablas, a roles rls_hotel_* (en mayúsculas: se mira
# el texto normalizado).
_GRANT = re.compile(r"GRANT (USAGE ON SCHEMA|SELECT ON) [^;]+? TO (?P<roles>[^;]+)")
_ROL_HOTEL = re.compile(r'"?' + PREFIJO_ROL.upper() + r'[A-Z0-9_]+"?')
_LENGUAJE = re.compile(r"\bLANGUAGE\s+(\S+)", re.IGNORECASE)


def _normal(texto: str) -> str:
    texto = re.sub(r"\s*([(),])\s*", r" \1 ", texto)
    texto = re.sub(r"\(\s+", "(", texto).replace(" )", ")")
    texto = re.sub(r"\s*;\s*", "; ", texto)
    texto = re.sub(r"(?<![<>!=])\s*=\s*(?!=)", " = ", texto)
    return " ".join(texto.split())


def _prohibido(texto: str) -> str | None:
    return next((p for p, patron in _PROHIBIDOS if patron.search(texto)), None)


def _problema_do(texto: str, cuerpos: list[str]) -> str | None:
    if len(cuerpos) != 1:
        return "un DO lleva un solo cuerpo $$ … $$"
    resto = texto[len("DO") :].replace("$$", " ")
    lenguaje = _LENGUAJE.search(resto)
    if lenguaje and lenguaje.group(1).strip("'\"").lower() != "plpgsql":
        return "un DO solo en plpgsql"
    if _LENGUAJE.sub(" ", resto).strip():
        return "un DO solo lleva su cuerpo (y, si quieres, LANGUAGE plpgsql)"
    try:
        sentencias = _partir(cuerpos[0])
    except SinCerrar:
        return "el cuerpo del DO tiene un literal o comentario sin cerrar"
    partes = " ; ".join(s.texto for s in sentencias) + " ;"
    if p := _prohibido(partes):
        return f"«{p}» no se admite (tampoco dentro de un DO)"
    if any(s.escapes for s in sentencias) or _UESCAPE.search(partes):
        return f"{ESCAPES} (tampoco dentro de un DO)"
    if not _CUERPO_DO.fullmatch(_normal(partes)):
        return (
            "un DO solo puede crear un rol si no existe, exactamente así: BEGIN IF NOT EXISTS "
            "(SELECT 1 FROM pg_roles WHERE rolname = '<rol>') THEN CREATE ROLE <rol> …; END IF; "
            "END"
        )
    for rol in re.findall(r"CREATE ROLE [^;]+", _normal(partes).upper()):
        if motivo := _problema_rol(rol.strip()):
            return f"{motivo} (también dentro de un DO)"
    return None


def _problema_rol(normal: str) -> str | None:
    """Por qué un CREATE ROLE (normalizado, en mayúsculas, sin «;» y con cada cadena como '')
    no se admite, o None: solo las opciones de OPCIONES_ROL. Un rol con REPLICATION, miembro de
    otro (IN ROLE, ROLE, ADMIN, USER) o con más poder podría dejar, al consultar como él, efectos
    que el ROLLBACK no deshace."""
    motivo = (
        f"CREATE ROLE solo con {', '.join(OPCIONES_ROL[:-1])} y {OPCIONES_ROL[-1]} (sin "
        "SUPERUSER, CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS, IN ROLE, ROLE, ADMIN, USER ni "
        "SYSID)"
    )
    m = re.fullmatch(r"CREATE ROLE (\"[^\"]*\"|[^\s\"]+)( WITH)?(?P<resto>( .*)?)", normal)
    if not m:
        return motivo
    fichas, i = m["resto"].split(), 0
    while i < len(fichas):
        if fichas[i] in OPCIONES_ROL[:4]:  # LOGIN, NOLOGIN, INHERIT, NOINHERIT
            i += 1
        elif fichas[i] == "PASSWORD" and fichas[i + 1 : i + 2] == ["NULL"]:
            i += 2
        elif fichas[i : i + 3] == ["VALID", "UNTIL", "''"]:
            i += 3
        else:
            return motivo
    return None


ESCAPES = "los literales con escapes (E'…', U&'…', U&\"…\" y UESCAPE) no se admiten"


def revisar_texto_rls(sql: str) -> list[str]:
    """Una línea por cada sentencia que no se admite (R7): fuera de LISTA_BLANCA_RLS o con algo de
    PROHIBIDO_RLS, sin contar comentarios ni cadenas. Nada se ejecuta."""
    try:
        sentencias = _partir(sql)
    except DolarSuelto as exc:
        return [
            f"{RLS_CLON}, línea {exc.linea}: un «$» que no empieza un cuerpo $etiqueta$ … "
            "$etiqueta$ no se admite"
        ]
    except SinCerrar as exc:
        return [f"{RLS_CLON}, línea {exc.linea}: un literal o comentario sin cerrar"]
    problemas = []
    # Las expresiones de USING y WITH CHECK no pasan por una lista blanca de funciones: quien hace
    # el laboratorio ya puede ejecutar lo que quiera en su almacén con psql, así que esto no es una
    # frontera de seguridad. Lo que se protege es la promesa de l9-comprobar («se aplica en una
    # transacción que se revierte y no queda nada»): por eso se filtran las sentencias y lo que
    # cierra o escapa de la transacción, y comprobar_rls ejecuta una sentencia cada vez.
    for s in sentencias:
        n, texto, cuerpos = s.linea, s.texto, s.cuerpos
        donde = f"{RLS_CLON}, línea {n}"
        normal = _normal(texto).upper()
        primera = _primera_palabra(texto)
        grant = _GRANT.fullmatch(normal) if primera == "GRANT" else None
        if p := _prohibido(texto):
            problemas.append(f"{donde}: «{p}» no se admite en este fichero")
        elif s.escapes or _UESCAPE.search(texto):
            problemas.append(f"{donde}: {ESCAPES}")
        elif primera == "GRANT" and not (
            grant and all(_ROL_HOTEL.fullmatch(r.strip()) for r in grant["roles"].split(","))
        ):
            problemas.append(
                f"{donde}: GRANT solo de USAGE ON SCHEMA … o SELECT ON … a roles {PREFIJO_ROL}*"
            )
        elif primera == "DO":
            if motivo := _problema_do(texto, cuerpos):
                problemas.append(f"{donde}: {motivo}")
        elif not any(normal.startswith(b) for b in LISTA_BLANCA_RLS if b != "DO"):
            problemas.append(
                f"{donde}: la sentencia {primera} no se admite (solo "
                f"{', '.join(LISTA_BLANCA_RLS[:-1])} y DO para crear un rol)"
            )
        elif normal.startswith("ALTER TABLE") and not _ALTER_TABLE.fullmatch(normal):
            problemas.append(f"{donde}: ALTER TABLE solo para ENABLE o FORCE ROW LEVEL SECURITY")
        elif normal.startswith("DROP") and not normal.startswith("DROP POLICY IF EXISTS"):
            problemas.append(f"{donde}: solo DROP POLICY IF EXISTS")
        elif normal.startswith("CREATE ROLE") and (motivo := _problema_rol(normal)):
            problemas.append(f"{donde}: {motivo}")
    return problemas


def _marcas(sql: str) -> list[int]:
    return [n for n, x in enumerate(sql.splitlines(), 1) if x.lstrip().startswith(MARCA_RLS)]


def _texto_rls(dwh: Path) -> tuple[str | None, list[str]]:
    """(texto, problemas): sin fichero o sin ninguna sentencia, [SIN_RLS]; con marcas que quedan
    o sentencias que no se admiten, una línea por cada una."""
    ruta = Path(dwh) / RLS
    if not ruta.is_file():
        return None, [SIN_RLS]
    try:
        sql = ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"{RLS_CLON}: no se puede leer ({_primera(exc)})"]
    try:
        vacio = not _partir(sql)
    except SinCerrar:  # revisar_texto_rls lo explica
        vacio = False
    if vacio:
        return None, [SIN_RLS]
    problemas = [f"{RLS_CLON}, línea {n}: queda la marca «{MARCA_RLS}»" for n in _marcas(sql)]
    return sql, problemas + revisar_texto_rls(sql)


def comprobar_rls_sin_base(dwh: Path) -> tuple[str, list[str]]:
    """(veredicto, problemas) del texto de la RLS, sin conectar a la base."""
    _, problemas = _texto_rls(dwh)
    return veredicto(problemas, SIN_RLS), problemas


def tablas_rls(spec: dict) -> dict[str, tuple[str, str, bool]]:
    """dataset → (tabla calificada, columna de hotel, si un hotel puede no tener filas) de los
    datasets del panel de dirección de hotel: los que la RLS de Superset filtra por hotel."""
    c = _construir()
    datasets = c._datasets_de_paneles(spec, c._paneles_de_actor(spec, ACTOR_HOTEL))
    # Las alertas del ciclo (L11, meta.alerta) las filtra por hotel la RLS de Superset; tu RLS del
    # L9 no tiene que cubrirlas.
    datasets = [d for d in datasets if d != "alerta"]
    salida = {}
    for d in datasets:
        ds = spec["datasets"][d]
        salida[d] = (
            f"{ds['esquema']}.{ds['tabla']}",
            ds["hotel"],
            ds.get("filas_por_hotel") == "opcional",
        )
    return salida


# --- rls: en el almacén ----------------------------------------------------------------------


def _visibles(spec: dict, dataset: str, hotel: str) -> set[str]:
    try:
        return set(_construir().hoteles_visibles(spec, dataset, hotel))
    except FileNotFoundError:
        con = spec["datasets"][dataset].get("con_cadena")
        return {hotel} | ({CADENA} if con else set())


def estado_rls(conexion, tablas: Iterable[str]) -> tuple[set[tuple[str, str]], set[str], set[str]]:
    """Las políticas del almacén ((tabla calificada, nombre)), cuáles de «tablas» tienen la
    seguridad por filas activada (ENABLE o FORCE) y las ranuras de replicación (no son de
    ninguna transacción: el ROLLBACK no las borra). Solo nombres: ningún dato."""
    with conexion.cursor() as cur:
        cur.execute("select schemaname || '.' || tablename, policyname from pg_policies")
        politicas = {(t, p) for t, p in cur.fetchall()}
        cur.execute(
            "select n.nspname || '.' || c.relname from pg_class c "
            "join pg_namespace n on n.oid = c.relnamespace "
            "where (c.relrowsecurity or c.relforcerowsecurity) "
            "and n.nspname || '.' || c.relname = any(%s)",
            (list(tablas),),
        )
        activas = {t for (t,) in cur.fetchall()}
        cur.execute("select slot_name from pg_replication_slots")
        ranuras = {r for (r,) in cur.fetchall()}
    conexion.rollback()
    return politicas, activas, ranuras


def nada_persiste(
    conexion,
    tablas: Iterable[str] = (),
    antes: tuple[set[tuple[str, str]], set[str], set[str]] | None = None,
) -> list[str]:
    """Que en el almacén no queda ningún rol rls_hotel_*: lo que se aplicó dentro de la
    transacción revertida (o lo que se dejó a mano antes). Con «antes» (estado_rls de antes de
    aplicar), tampoco ninguna política nueva ni la seguridad por filas recién activada en
    «tablas» (las de la spec): lo que un COMMIT colado habría dejado sin crear ningún rol."""
    with conexion.cursor() as cur:
        cur.execute(
            "select rolname from pg_roles where rolname like %s order by 1",
            (PREFIJO_ROL.replace("_", r"\_") + "%",),
        )
        roles = [r for (r,) in cur.fetchall()]
    conexion.rollback()
    problemas = [
        f"queda el rol {r} en el almacén (¿lo creaste a mano fuera de begin; … rollback;?): "
        f"bórralo con make -C platform psql-dwh (drop owned by {r}; drop role {r};)"
        for r in roles
    ]
    if antes is None:
        return problemas
    politicas, activas, ranuras = estado_rls(conexion, tablas)
    problemas += [
        f"queda la política {p} en {t} en el almacén: bórrala con make -C platform psql-dwh "
        f"(drop policy {p} on {t};)"
        for t, p in sorted(politicas - antes[0])
    ]
    problemas += [
        f"queda la seguridad por filas activada en {t}: desactívala con make -C platform "
        f"psql-dwh (alter table {t} no force row level security; alter table {t} disable row "
        "level security;)"
        for t in sorted(activas - antes[1])
    ]
    problemas += [
        f"queda la ranura de replicación {r} en el almacén: bórrala con make -C platform psql-dwh "
        f"(select pg_drop_replication_slot('{r}');)"
        for r in sorted(ranuras - antes[2])
    ]
    return problemas


def _tabla_sql(tabla: str):
    from psycopg import sql

    return sql.Identifier(*tabla.split(".", 1))


def _recuento(cur, tabla: str, columna: str) -> dict[str, int]:
    from psycopg import sql

    cur.execute(
        sql.SQL("select {c}::text, count(*) from {t} group by 1").format(
            c=sql.Identifier(columna), t=_tabla_sql(tabla)
        )
    )
    return {v: int(k) for v, k in cur.fetchall()}


def _como(conexion, cur, rol: str, tabla: str, columna: str) -> dict[str, int]:
    """El recuento por valor de la columna de hotel que ve «rol» (SET LOCAL ROLE, en un punto de
    guardado: un error no deshace lo anterior)."""
    from psycopg import Error, sql

    cur.execute("SAVEPOINT l9_rol")
    try:
        cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol)))
        recuento = _recuento(cur, tabla, columna)
    except Error:
        cur.execute("ROLLBACK TO SAVEPOINT l9_rol")  # deshace también el SET LOCAL ROLE
        raise
    cur.execute("RESET ROLE")
    cur.execute("RELEASE SAVEPOINT l9_rol")
    return recuento


def _filas_como(conexion, cur, rol: str, tabla: str) -> int | None:
    """Cuántas filas de «tabla» ve «rol» (como _como), o None si no puede leerla."""
    from psycopg import Error, errors, sql

    cur.execute("SAVEPOINT l9_rol")
    try:
        cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol)))
        cur.execute(sql.SQL("select count(*) from {}").format(_tabla_sql(tabla)))
        (n,) = cur.fetchone()
    except errors.InsufficientPrivilege:
        cur.execute("ROLLBACK TO SAVEPOINT l9_rol")
        return None
    except Error:
        cur.execute("ROLLBACK TO SAVEPOINT l9_rol")
        raise
    cur.execute("RESET ROLE")
    cur.execute("RELEASE SAVEPOINT l9_rol")
    return int(n)


def _otros_lectores(conexion, cur, tablas: Iterable[str], excluir: list[str]) -> dict:
    """(tabla, rol) → filas que ve, antes de aplicar el fichero: cada rol que puede leer la tabla
    (SELECT, de los permisos) y queda sujeto a la RLS (ni superusuario, ni BYPASSRLS, ni un rol
    pg_* del sistema), salvo su dueño y los de «excluir», que se miran aparte. Los recuentos se
    comparan después, nunca se devuelven."""
    salida = {}
    for tabla in tablas:
        cur.execute(
            "select r.rolname from pg_roles r, pg_class c where c.oid = to_regclass(%s) "
            "and r.oid <> c.relowner and not r.rolsuper and not r.rolbypassrls "
            "and r.rolname !~ '^pg_' and r.rolname <> all(%s) "
            "and has_table_privilege(r.oid, c.oid, 'SELECT') order by 1",
            (tabla, excluir),
        )
        for (rol,) in cur.fetchall():
            if n := _filas_como(conexion, cur, rol, tabla):
                salida[(tabla, rol)] = n
    return salida


def comprobar_rls(
    conexion,
    sql: str,
    spec: dict,
    lector: str = "bi_reader",
    propietario: str = "transformer",
    informe: list[str] | None = None,
    avisos: list[str] | None = None,
) -> list[str]:
    """Problemas de la RLS del almacén (R7): el texto (revisar_texto_rls) y, si se admite, el
    fichero aplicado dos veces dentro de una transacción que siempre se revierte, con cada rol
    rls_hotel_<hotel> (SET LOCAL ROLE): en cada tabla de tablas_rls ve solo lo que Superset le
    deja ver y todo eso, el lector y el propietario lo ven todo, y cada otro rol que leía la tabla
    (_otros_lectores) ve al menos lo que veía antes de aplicar. Añade a «informe» cuántos
    hoteles distintos ve cada rol y a «avisos» los privilegios de más. Los recuentos se comparan,
    nunca se devuelven. «conexion»: la del administrador del almacén (psycopg); la transacción
    la abre y la revierte esta función (BEGIN y ROLLBACK explícitos), y cada sentencia del fichero
    se ejecuta por separado: si una cierra la transacción, se para ahí."""
    import psycopg
    from psycopg.pq import TransactionStatus

    problemas = revisar_texto_rls(sql)
    if problemas:
        return problemas
    informe = [] if informe is None else informe
    avisos = [] if avisos is None else avisos
    tablas = tablas_rls(spec)
    roles = {h: f"{PREFIJO_ROL}{str(h).lower()}" for h in spec["hoteles"]}
    sentencias = _partir(sql)
    problemas = nada_persiste(conexion)
    if problemas:
        return problemas
    calificadas = [t for t, _, _ in tablas.values()]
    antes = estado_rls(conexion, calificadas)
    estaba = conexion.autocommit
    conexion.autocommit = True  # sin transacciones implícitas de psycopg: solo las nuestras
    cur = conexion.cursor()
    vistos: dict[str, set[str]] = {}
    try:
        cur.execute("BEGIN")
        cur.execute(f"SET LOCAL lock_timeout = '{ESPERA_BLOQUEO}'")
        cur.execute(f"SET LOCAL statement_timeout = '{ESPERA_SENTENCIA}'")
        cur.execute("select pg_current_xact_id()::text")
        (xact,) = cur.fetchone()
        otros = _otros_lectores(conexion, cur, calificadas, [lector, propietario, *roles.values()])
        for que in ("no se aplica", "no es idempotente"):  # dos veces
            if problema := _aplicar(conexion, cur, sentencias, que, xact):
                problemas = [con_remedio(problema)]
                break
        else:
            problemas, vistos = _revisar_en_la_transaccion(
                conexion, cur, spec, tablas, roles, lector, propietario, avisos
            )
            problemas += [
                f"{rol} deja de ver filas de {tabla} que veía antes: también lee la tabla (mira "
                "\\dp) y necesita su política"
                for (tabla, rol), antes_n in otros.items()
                if (_filas_como(conexion, cur, rol, tabla) or 0) < antes_n
            ]
    except psycopg.errors.LockNotAvailable:
        return [BLOQUEO]
    except psycopg.errors.QueryCanceled:
        return [
            f"una sentencia tarda más de {ESPERA_SENTENCIA}: repite cuando el almacén esté libre"
        ]
    finally:
        if conexion.info.transaction_status != TransactionStatus.IDLE:
            cur.execute("ROLLBACK")  # siempre, también tras un error
        cur.close()
        conexion.autocommit = estaba
    problemas += nada_persiste(conexion, calificadas, antes)
    if not problemas:
        for h, rol in roles.items():
            otros = vistos[rol] - {h}
            n = "1 hotel" + (" y la cadena" if otros == {CADENA} else "")
            informe.append(f"{rol}: ve {n} en sus tablas")
    return problemas


def _motivo(exc: BaseException) -> str:
    """Por qué no se aplica una sentencia del fichero (_aplicar, el mismo que en el kit, donde
    una columna que no existe se dice con su nombre): aquí, la primera línea del error."""
    return _primera(exc)


def _aplicar(conexion, cur, sentencias: list[Sentencia], que: str, xact: str) -> str | None:
    """Ejecuta las sentencias del fichero de una en una dentro de la transacción abierta (en un
    punto de guardado), cada una con el protocolo extendido (prepare=True): el servidor rechaza
    varias órdenes en una sola llamada, así que un «;» que el análisis no viera no cuela otra
    sentencia. Tras cada una, la transacción tiene que seguir abierta y ser la misma («xact»,
    su pg_current_xact_id): un COMMIT, o un COMMIT seguido de BEGIN, que el análisis no hubiera
    visto para ahí, sin ejecutar las demás. None si todo se aplica; si no, el motivo con la
    línea."""
    import psycopg
    from psycopg.pq import TransactionStatus

    cerrada = "el fichero cerró la transacción en la línea {}: no se admite"
    cur.execute("SAVEPOINT l9_pasada")
    for s in sentencias:
        try:
            cur.execute(s.crudo, prepare=True)
        except (psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled):
            raise
        except psycopg.Error as exc:
            if conexion.info.transaction_status == TransactionStatus.IDLE:
                return cerrada.format(s.linea)
            return f"{que}: {_motivo(exc)} (línea {s.linea})"
        if conexion.info.transaction_status != TransactionStatus.INTRANS:
            return cerrada.format(s.linea)
        cur.execute("select pg_current_xact_id()::text")
        if cur.fetchone()[0] != xact:
            return cerrada.format(s.linea)
    cur.execute("RELEASE SAVEPOINT l9_pasada")
    return None


def _revisar_en_la_transaccion(conexion, cur, spec, tablas, roles, lector, propietario, avisos):
    from psycopg import errors

    problemas: list[str] = []
    vistos: dict[str, set[str]] = {r: set() for r in roles.values()}
    cur.execute(
        "select rolname, rolcanlogin, rolbypassrls, rolsuper from pg_roles where rolname = any(%s)",
        (list(roles.values()) + [lector, propietario],),
    )
    atributos = {r: (login, bypass, s) for r, login, bypass, s in cur.fetchall()}
    for rol in (lector, propietario):
        if rol not in atributos:
            problemas.append(f"no existe el rol {rol} en el almacén: ¿make -C platform up?")
    faltan = [r for r in roles.values() if r not in atributos]
    problemas += [f"falta el rol {r}" for r in faltan]
    for r in roles.values():
        login, bypass, superusuario = atributos.get(r, (False, False, False))
        if login:
            problemas.append(f"el rol {r} puede iniciar sesión (LOGIN): debe ser NOLOGIN")
        if bypass or superusuario:
            problemas.append(f"el rol {r} se salta la RLS (BYPASSRLS o SUPERUSER)")
    if problemas:
        return problemas, vistos
    for d, (tabla, columna, opcional) in tablas.items():
        cur.execute(
            "select c.relrowsecurity from pg_class c where c.oid = to_regclass(%s)", (tabla,)
        )
        fila = cur.fetchone()
        if fila is None:
            problemas.append(f"falta la tabla {tabla} en el almacén: ¿make -C platform pipeline?")
            continue
        if not fila[0]:
            problemas.append(f"{tabla} sin ENABLE ROW LEVEL SECURITY: sus políticas no se aplican")
        todo = _recuento(cur, tabla, columna)
        total = sum(todo.values())
        for h, rol in roles.items():
            try:
                suyo = _como(conexion, cur, rol, tabla, columna)
            except errors.InsufficientPrivilege:
                problemas.append(f"{rol} no puede leer {tabla} (USAGE en su esquema y SELECT)")
                continue
            visibles = _visibles(spec, d, h)
            extra = set(suyo) - visibles
            if extra and extra <= {CADENA}:
                problemas.append(
                    f"{rol} ve filas de la cadena en {tabla}, que Superset no le deja ver"
                )
            elif extra:
                problemas.append(f"{rol} ve filas de otro hotel en {tabla}")
            elif not suyo and not opcional:
                problemas.append(f"{rol} no ve filas de su hotel en {tabla}")
            elif suyo and sum(suyo.values()) != sum(todo.get(v, 0) for v in visibles):
                problemas.append(f"{rol} no ve todas las filas de su hotel en {tabla}")
            vistos[rol] |= set(suyo)
        for rol, quien, por_que in (
            (lector, "el lector", "los paneles de Superset dejarían de ver filas; dale una "
             f"política que lo vea todo (CREATE POLICY … FOR SELECT TO {lector} USING (true))"),
            (propietario, "el propietario",
             "dbt (make pipeline) dejaría de ver lo que construye; con FORCE ROW LEVEL SECURITY "
             "el propietario también queda sujeto: quita el FORCE o dale una política que lo vea "
             "todo"),
        ):  # fmt: skip
            try:
                n = sum(_como(conexion, cur, rol, tabla, columna).values())
            except errors.InsufficientPrivilege:
                n = -1
            if n != total:
                problemas.append(f"{rol} ({quien}) no ve todas las filas de {tabla}: {por_que}")
    fugas, de_mas = _privilegios_de_mas(cur, spec, tablas, roles)
    avisos += de_mas
    return problemas + fugas, vistos


# Lo que deja ver otros hoteles en una relación sin RLS (T11, experto I4): una columna de hotel o
# una vista sobre una tabla protegida que se ejecuta con los permisos de su dueño (sin
# security_invoker = true, PostgreSQL ≥ 15), al que no se aplica la RLS sin FORCE.
COLUMNAS_DE_HOTEL = ("hotel", "ambito")
# La primera tabla protegida (%s, sus nombres) de la que depende la relación c, siguiendo vistas
# sobre vistas (Ronda 1, M-c): pg_depend solo guarda la dependencia directa de cada regla.
DEPENDE_DE = (
    "(with recursive dep(oid) as ("
    " select d.refobjid from pg_rewrite w join pg_depend d"
    " on d.classid = 'pg_rewrite'::regclass and d.objid = w.oid"
    " and d.refclassid = 'pg_class'::regclass where w.ev_class = c.oid and d.refobjid <> c.oid"
    " union"
    " select d.refobjid from dep join pg_rewrite w on w.ev_class = dep.oid join pg_depend d"
    " on d.classid = 'pg_rewrite'::regclass and d.objid = w.oid"
    " and d.refclassid = 'pg_class'::regclass where d.refobjid <> dep.oid)"
    " select min(oid::regclass::text) from dep"
    " where oid in (select to_regclass(x) from unnest(%s::text[]) x))"
)
_LEGIBLES = (
    "select n.nspname || '.' || c.relname, "
    "(select min(a.attname) from pg_attribute a where a.attrelid = c.oid and a.attnum > 0 "
    " and not a.attisdropped and a.attname = any(%s)), "
    f"{DEPENDE_DE}, "
    "c.relkind = 'v' and coalesce(array_to_string(c.reloptions, ',') "
    " ~* 'security_invoker=(true|on|yes|1)', false), "
    "n.nspname = any(%s) "
    "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
    "where c.relkind in ('r', 'v', 'm', 'p', 'f') "
    "and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname !~ '^pg_toast' "
    "and has_schema_privilege(%s, n.oid, 'USAGE') "
    "and has_table_privilege(%s, c.oid, 'SELECT') order by 1"
)


def _privilegios_de_mas(cur, spec, tablas, roles) -> tuple[list[str], list[str]]:
    """(FALLO, AVISO) de las relaciones sin RLS en este fichero que un rol puede leer (USAGE en su
    esquema y SELECT), en cualquier esquema que no sea del sistema (Ronda 1, M-b): FALLO si deja
    ver otros hoteles (COLUMNAS_DE_HOTEL o una vista, directa o sobre otras vistas, de una tabla
    protegida sin security_invoker); AVISO las demás de un esquema marts_* de la spec, y cada
    tabla suya en la que puede escribir."""
    esquemas = sorted({str(ds.get("esquema")) for ds in spec["datasets"].values()
                       if str(ds.get("esquema")).startswith("marts_")})  # fmt: skip
    suyas = {t for t, _, _ in tablas.values()}
    fugas, salida = [], []
    for rol in roles.values():
        cur.execute(_LEGIBLES, (list(COLUMNAS_DE_HOTEL), sorted(suyas), esquemas, rol, rol))
        for t, columna, vista_de, invocadora, en_marts in cur.fetchall():
            if t in suyas:
                continue
            motivo = None
            if vista_de and not invocadora:
                motivo = f"es una vista sobre {vista_de} sin security_invoker"
            elif columna and not invocadora:
                motivo = f"tiene la columna {columna}"
            if motivo:
                fugas.append(
                    f"{rol} puede leer {t}, que no tiene RLS en este fichero y deja ver otros "
                    f"hoteles ({motivo}): no le des SELECT en ella"
                )
            elif en_marts:
                salida.append(f"AVISO: {rol} puede leer {t}, que no tiene RLS en este fichero")
        for t in sorted(suyas):
            cur.execute(
                "select has_table_privilege(%s, to_regclass(%s), "
                "'INSERT, UPDATE, DELETE, TRUNCATE')",
                (rol, t),
            )
            if cur.fetchone()[0]:
                salida.append(f"AVISO: {rol} puede escribir en {t}: solo necesita leer (SELECT)")
    return fugas, salida


def _conectar(usuario: str, clave: str, **extra):
    import psycopg

    return psycopg.connect(
        host=os.environ.get("DWH_HOST", "dwh"),
        port=os.environ.get("DWH_PORT_INTERNO", "5432"),
        dbname=os.environ.get("DWH_DB", "dwh"),
        user=usuario,
        password=clave,
        connect_timeout=10,
        application_name="l9-comprobar",
        **extra,
    )


def _conectar_admin():
    usuario, clave = os.environ.get("DWH_USER"), os.environ.get("DWH_PASSWORD")
    if not usuario or not clave:
        raise LookupError(
            "faltan DWH_USER y DWH_PASSWORD (make -C platform l9-comprobar PIEZA=rls las pasa "
            "desde platform/.env)"
        )
    return _conectar(usuario, clave)


def _conectar_lectura():
    clave = os.environ.get("BI_READER_PASSWORD")
    if not clave:
        raise LookupError(
            "falta BI_READER_PASSWORD: no ejecutes comprobar.py directamente; usa make -C "
            "platform l9-comprobar (con PIEZA=alerta, solo la alerta)"
        )
    return _conectar(
        "bi_reader",
        clave,
        options=f"-c default_transaction_read_only=on -c statement_timeout={ESPERA_SENTENCIA}",
    )


def comprobar_rls_pieza(
    dwh: Path, viz: Path, construir: ModuleType, conectar: Callable | None = None,
    lector: str = "bi_reader", propietario: str = "transformer",
) -> tuple[str, list[str], list[str], list[str]]:  # fmt: skip
    """(veredicto, problemas, informe, avisos) de la pieza rls."""
    sql, problemas = _texto_rls(dwh)
    if problemas or sql is None:
        return veredicto(problemas, SIN_RLS), problemas, [], []
    try:
        spec = construir.cargar_spec(Path(viz) / "paneles.yml")
    except (ValueError, OSError) as exc:
        problemas = [_corto(_limpio(x)) for x in str(exc).splitlines() if x.strip()]
        return veredicto(problemas, SIN_RLS), problemas, [], []
    informe: list[str] = []
    avisos: list[str] = []
    print("Comprobando la RLS en una transacción que se revierte…", flush=True)
    try:
        conexion = (conectar or _conectar_admin)()
    except Exception as exc:
        problemas = [f"no puedo conectar con el almacén ({_primera(exc)}): ¿make -C platform up?"]
        return veredicto(problemas, SIN_RLS), problemas, [], []
    try:
        problemas = comprobar_rls(conexion, sql, spec, lector, propietario, informe, avisos)
    except Exception as exc:  # una sola línea, sin traza ni secretos
        problemas = [f"no se ha podido comprobar en el almacén ({_primera(exc)})"]
    finally:
        conexion.close()
    return veredicto(problemas, SIN_RLS), problemas, informe if not problemas else [], avisos


# --- alerta ------------------------------------------------------------------------------------


def _evaluar(conexion, consulta: str, operador: str, umbral) -> tuple[str | None, str | None]:
    """(evaluación, problema) de la consulta de una alerta, en una transacción de solo lectura
    que se revierte."""
    import psycopg

    try:
        with conexion.transaction(force_rollback=True), conexion.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(f"SET LOCAL statement_timeout = '{ESPERA_SENTENCIA}'")
            cur.execute(consulta)
            columnas = len(cur.description or [])
            filas = cur.fetchmany(2) if cur.description else []
    except psycopg.Error as exc:
        return None, f"la consulta no se ejecuta ({_primera(exc)})"
    if columnas != 1:
        return None, (
            f"la consulta devuelve {columnas} columnas; una alerta devuelve un solo número (una "
            "fila y una columna)"
        )
    if len(filas) > 1:
        return None, "la consulta devuelve más de una fila; una alerta devuelve un solo número"
    valor = filas[0][0] if filas else None
    if valor is None:
        return EVALUACIONES[2], None
    if isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal)):
        return None, "la consulta no devuelve un número"
    salta = OPERADORES[operador](Decimal(str(valor)), Decimal(str(umbral)))
    return EVALUACIONES[0] if salta else EVALUACIONES[1], None


def _graficos_de_actor(spec: dict, actor) -> set[str]:
    return {
        g
        for p in (spec.get("paneles") or {}).values()
        if isinstance(p, dict) and (p.get("actor") == actor or actor in (p.get("tambien") or []))
        for fila in p.get("filas") or []
        for g in fila
    }


def revisar_alerta(spec: dict, conexion_lectura) -> list[str]:
    """Las líneas de las alertas nuevas (las de tipo alerta que no son un informe de paneles.yml):
    sus problemas de forma (construir) y de ejecución o, si no tienen, ««nombre»: <evaluación>»,
    con una de EVALUACIONES. Sin conexión, solo la forma. Sin alerta nueva, [SIN_ALERTA]."""
    informes = [x for x in spec.get("informes") or [] if isinstance(x, dict)]
    nombres = [x.get("nombre") for x in informes]
    lineas = [
        f"«{n}» es el nombre de un informe de paneles.yml: ponle uno tuyo a tu alerta"
        for n in INFORMES_DE_REFERENCIA
        if nombres.count(n) > 1
    ]
    nuevas = [
        x for x in informes
        if x.get("tipo") == "alerta" and x.get("nombre") not in INFORMES_DE_REFERENCIA
    ]  # fmt: skip
    if not nuevas and not lineas:
        return [SIN_ALERTA]
    try:
        errores = _construir()._validar_informes(spec)
    except Exception as exc:
        errores = [f"informe ?: los paneles no tienen la forma de paneles.yml ({_primera(exc)})"]
    repetidos = [e for e in errores if e.startswith("informes repetidos")]
    for x in nuevas:
        n = x.get("nombre")
        suyos = [e.split(":", 1)[1].strip() for e in errores if e.startswith(f"informe {n}:")]
        if not str(x.get("descripcion") or "").strip():
            suyos.append("falta la descripción (que diga que solo avisa)")
        if any(repr(n) in e for e in repetidos):
            suyos.append("hay otro informe con el mismo nombre")
        actor, grafico = x.get("actor"), x.get("grafico")
        fuera = (
            f"el gráfico {grafico} no está en los paneles de {actor} (se ejecuta y se envía como "
            "ese usuario)"
        )
        if (
            actor != ACTOR_HOTEL
            and grafico in (spec.get("graficos") or {})
            and grafico not in _graficos_de_actor(spec, actor)
            and fuera not in suyos
        ):
            suyos.append(fuera)
        if suyos:
            lineas += [f"alerta «{n}»: {e}" for e in suyos]
            continue
        if conexion_lectura is None:
            continue
        evaluacion, problema = _evaluar(conexion_lectura, x["sql"], x["operador"], x["umbral"])
        lineas.append(f"alerta «{n}»: {problema}" if problema else f"«{n}»: {evaluacion}")
    return lineas


def es_evaluacion(linea: str) -> bool:
    return linea.startswith("«") and linea.endswith(tuple(f": {e}" for e in EVALUACIONES))


def comprobar_alerta(
    viz: Path, construir: ModuleType, conexion_lectura, plantilla: Path | None = None
) -> tuple[str, list[str]]:
    """(veredicto, líneas) de la pieza alerta: los problemas o la evaluación de cada alerta nueva.
    «conexion_lectura»: una conexión de solo lectura (bi_reader) o None (sin evaluar)."""
    spec, texto, problemas = _cargar(viz, construir)
    if problemas:
        return veredicto(problemas, SIN_ALERTA), problemas
    if spec is None:
        return "sin completar", [SIN_ALERTA]
    _, quedan = _cambia_que_quedan(texto)
    if quedan:
        problemas = [f"{PROPIOS_CLON}, línea {n}: queda un {SIN_TOCAR}" for n in quedan]
        return veredicto(problemas, SIN_ALERTA), problemas
    lineas = revisar_alerta(spec, conexion_lectura)
    problemas = [x for x in lineas if not es_evaluacion(x)]
    return veredicto(problemas, SIN_ALERTA), problemas or lineas


# --- La salida ----------------------------------------------------------------------------------


def _fila(pieza: str, veredicto_: str) -> str:
    return f"  {pieza:<{ANCHO}}  {veredicto_}"


def _vivo() -> int:
    v, lineas = filtrar_salida_viva(sys.stdin.read())
    print("\nLaboratorio L9, panel en vivo (Superset):")
    print(_fila("panel", v))
    print(f"\n{'Qué dice Superset' if v == 'OK' else 'Por qué falla'} en panel (en vivo):")
    for x in lineas:
        print(f"  {_limpio(x)}")
    return 0 if v == "OK" else 1


def main(
    argv: list[str] | None = None,
    conectar_admin: Callable | None = None,
    conectar_lectura: Callable | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pieza", default=os.environ.get("L9_PIEZA") or None)
    ap.add_argument("--viz", type=Path, default=Path(os.environ.get("L9_VIZ", "/viz")))
    ap.add_argument("--dwh", type=Path, default=Path(os.environ.get("L9_DWH", "/dwh")))
    ap.add_argument("--lector", default="bi_reader")
    ap.add_argument("--propietario", default="transformer")
    ap.add_argument("--vivo", action="store_true")
    a = ap.parse_args(argv)
    if a.vivo:
        return _vivo()
    if a.pieza and a.pieza not in PIEZAS:
        print(
            f"No hay ninguna pieza «{a.pieza}» en el L9. Las piezas son: {', '.join(PIEZAS)} "
            "(PIEZA=<pieza>, o nada para las tres).",
            file=sys.stderr,
        )
        return 2
    try:
        construir = cargar_construir(a.viz)
    except Exception as exc:
        print(SIN_SUPERSET if isinstance(exc, FileNotFoundError) else _primera(exc))
        return 1
    plantilla = Path(__file__).resolve().parent / "plantillas" / PROPIOS
    piezas = [p for p in PIEZAS if not a.pieza or p == a.pieza]
    filas: list[tuple[str, str]] = []
    detalles: list[tuple[str, list[str], str]] = []
    avisos: list[str] = []
    for pieza in piezas:
        if pieza == "panel":
            v, lineas = comprobar_panel(a.viz, construir, plantilla)
        elif pieza == "rls":
            v, lineas, informe, suyos = comprobar_rls_pieza(
                a.dwh, a.viz, construir, conectar_admin, a.lector, a.propietario
            )
            avisos += [f"AVISO rls: {x.removeprefix('AVISO: ')}" for x in suyos]
            if informe:
                detalles.append((pieza, informe, "Qué ve cada rol"))
        else:  # primero la forma, sin conectar; con la forma bien, la evaluación
            v, lineas = comprobar_alerta(a.viz, construir, None, plantilla)
            if v == "OK":
                try:
                    conexion = (conectar_lectura or _conectar_lectura)()
                except Exception as exc:
                    lineas = [
                        f"no puedo conectar con el almacén como bi_reader ({_primera(exc)}): "
                        "¿make -C platform up?"
                    ]
                    v = veredicto(lineas, SIN_ALERTA)
                else:
                    try:
                        v, lineas = comprobar_alerta(a.viz, construir, conexion, plantilla)
                    finally:
                        conexion.close()
        if lineas and pieza != "rls" or (pieza == "rls" and v != "OK"):
            titulo = {"OK": "Qué diría", "sin completar": "Qué falta"}.get(v, "Qué arreglar")
            detalles.append((pieza, lineas, titulo))
        filas.append((pieza, v))
    print("\nLaboratorio L9, parte guiada:")
    for p, v in filas:
        print(_limpio(_fila(p, v)))
    for pieza, lineas, titulo in detalles:
        print(f"\n{titulo} en {pieza}:")
        for x in lineas:
            print(f"  {_limpio(x)}")
    if avisos:
        print()
        for x in avisos:
            print(_limpio(x))
    todo = all(v == "OK" for _, v in filas)
    if not todo:
        print("\nArregla lo que dice cada pieza y vuelve a comprobar.")
    elif "panel" in piezas:
        print("\nLa parte estática del panel está bien; falta la comprobación en vivo (Superset).")
    return 0 if todo else 1


if __name__ == "__main__":
    sys.exit(main())
