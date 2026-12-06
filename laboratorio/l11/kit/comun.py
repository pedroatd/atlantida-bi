"""Lo común del kit del laboratorio L11: la ruta del kit del L3, la conexión de solo lectura a tu
base, l11.yml, tu definicion.yml, las consultas que admite el kit, los tipos de las piezas
(Alerta, Fatiga, Disparo, ContextoDestino, Plan y Tratamiento, con los mismos campos que en la
parte guiada y «unidades» donde Atlántida dice «hoteles»), la regla de cuándo salta una alerta
(dispara, la de la plataforma), las ventanas de la medida, los veredictos (OK, AVISO o FALLO) y la
búsqueda de secretos. Lo usan comprobar_l11.py (make comprobar), alerta_kit.py (make alerta),
accion_kit.py y destino.py (make accion, make accion-estado y make revertir) e impacto_kit.py y
placebos_kit.py (make impacto).

Ningún mensaje muestra un valor de tus datos ni un secreto: nombran la parte, el fichero, la
línea, la clave del YAML, la función, la prueba y la regla. Lo que sale de tus datos (el historial
de tu regla, el plan de tu lote, el impacto) va a tus ficheros de salida/."""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import yaml

KIT = Path(__file__).resolve().parent
L3_POR_OMISION = "../l03-kit"
# Toda conexión del kit es de solo lectura, y ninguna consulta tarda más de 60 s.
SOLO_LECTURA = "-c default_transaction_read_only=on -c statement_timeout=60000"
TIEMPO_MAX_S = 60
PARTES = ("alerta", "accion", "impacto")
MARCA = "COMPLETA"
L11_YML = "l11.yml"
NOTA = "nota.md"
PIEZAS_PY = "piezas.py"
PRUEBAS_PY = "pruebas_piezas.py"
SALIDA = "salida"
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
    """Un «COMPLETA» de l11.yml, una marca «# COMPLETA:» de piezas.py o un «<…>» de la nota: lo
    que aún tienes que escribir."""

    def __init__(self, donde: str, pista: str):
        super().__init__(f"sin completar: {donde}: {pista}")


# --- Los tipos de las piezas (los de la guiada: «unidades» donde Atlántida dice «hoteles») -------

TOTAL = "TOTAL"
"""El ámbito de todo tu proyecto en valores.sql (en Atlántida, CADENA): una regla con ámbito
«total» mira solo esa fila; una con ámbito «unidad», las de cada unidad (todas las demás)."""
DID = "diferencias_en_diferencias"
ANTES_DESPUES = "antes_despues"
GRUPO_CONTROL = "grupo_control"
METODOS = (ANTES_DESPUES, GRUPO_CONTROL, DID)
"""Los métodos de evaluación del L12 (metodo_evaluacion de tus acciones)."""
TIPOS = ("variacion_relativa", "variacion_absoluta", "umbral")
TABLAS = ("regla", "marca")
"""Las dos tablas del destino de prácticas: «regla» (una fila por unidad y subunidad, como
rate_restriction en el PMS de Atlántida) y «marca» (una por individuo, como guest_flag)."""


@dataclass(frozen=True)
class MuestraMinima:
    metrica: str
    minimo: int


@dataclass(frozen=True)
class Alerta:
    """Tu regla de l11.yml, con el esquema de las alertas de la parte guiada: «umbral» compara el
    KPI con un valor fijo; «deterioro», con el mismo mes del año anterior de su ámbito más (o
    menos) el margen. Con muestra_minima, no salta si el mes o su referencia tienen menos."""

    id: str
    nombre: str
    tipo: str  # umbral o deterioro
    kpi: str
    ambito: str  # unidad o total
    periodo: str | None = "mes"
    sentido: str | None = None  # por_encima o por_debajo
    umbral: float | None = None
    margen: float | None = None
    muestra_minima: MuestraMinima | None = None
    destinatario: str = ""
    accion: str | None = None


@dataclass(frozen=True)
class Fatiga:
    evaluaciones: int
    saltos: int
    sin_referencia: int
    muestra_insuficiente: int
    sin_dato: int
    """Meses sin valor del KPI: no son evaluaciones (ni cuentan en la n ni en el aviso)."""
    aviso: str | None
    """None, «nunca salta» o «salta demasiado»."""


@dataclass(frozen=True)
class Disparo:
    alerta_id: str
    kpi: str
    ambito: str
    periodo_id: str
    valor: float | None
    umbral: float | None
    accion_id: str | None
    destinatario: str
    contexto: str | None = None


@dataclass(frozen=True)
class ContextoDestino:
    """El destino de prácticas cuando se planifica: su época, el instante y el día de su reloj,
    las unidades (código → id), las subunidades de la regla (canales_ota, como los canales del
    PMS de Atlántida), las reglas vigentes (unidad_id, channel_id, rule) y las marcas que ya están
    (individuo_id, flag)."""

    epoca: str
    instante: datetime
    hoy: date
    unidades: dict[str, int]
    canales_ota: list[int]
    reglas_vigentes: set[tuple[int, int, str]] = field(default_factory=set)
    marcados: set[tuple[int, str]] = field(default_factory=set)
    cerradas_hoy: set[tuple[int, int, str]] = field(default_factory=set)
    """Como en la plataforma: las reglas vigentes cerradas hoy. El kit no la usa (su «SIN CAMBIOS»
    no da recuento ni distingue las cerradas hoy)."""


@dataclass(frozen=True)
class FilaDestino:
    tabla: str
    clave: dict
    fila: dict


@dataclass(frozen=True)
class Plan:
    lote: str
    accion_id: str
    alerta_ref: int | None
    filas: list[FilaDestino]
    omitidas: int
    tabla: str | None = None
    excluidos: tuple[str, ...] = ()
    """Unidades que la acción no toca por ser de control («P5 (control de R1…)»)."""
    extendidos: tuple[str, ...] = ()
    """Antiguas unidades de control de la acción a las que se extiende tras cerrar su evaluación."""


@dataclass(frozen=True)
class Ventana:
    desde: date
    hasta: date
    corte: date
    reservas_desde: date | None = None


@dataclass(frozen=True)
class Tratamiento:
    """Unidades que trata una acción, los KPI que puede mover y desde/hasta cuándo puede notarse
    su efecto (sin fin, sin límite)."""

    accion_id: str
    unidades: frozenset
    desde: date
    hasta: date | None
    kpis: frozenset = frozenset()

    def en_el_tiempo(self, desde: date, hasta: date) -> bool:
        return self.desde <= hasta and (self.hasta is None or self.hasta >= desde)

    def toca(
        self, unidades: Iterable[str], desde: date, hasta: date, kpi: str | None = None
    ) -> bool:
        """¿Trata a alguna de esas unidades en esos días? Con «kpi», solo si puede moverlo."""
        return (
            (kpi is None or kpi in self.kpis)
            and bool(self.unidades & set(unidades))
            and self.en_el_tiempo(desde, hasta)
        )


@dataclass(frozen=True)
class ReglaDestino:
    """Lo que escribe una acción en el destino de prácticas: su tabla (regla o marca), el valor
    de la regla o de la marca y, en una regla, su parámetro."""

    tabla: str
    valor: str
    parametro: object = None


@dataclass(frozen=True)
class Accion:
    """Una acción de tu definicion.yml con lo que el kit usa: su evaluación (la ventana de
    ventana_dias días desde el inicio), su método, su KPI de éxito y los que puede mover (el de
    éxito y los de sus guardarraíles) y, si es la de l11.yml, lo que escribe y sus unidades de
    control."""

    id: str
    nombre: str
    inicio: date
    fin: date | None
    ventana_dias: int
    metodo_evaluacion: str | None
    kpi_exito: str | None
    tipo: str | None  # el del criterio de éxito
    kpis: frozenset
    evaluacion: Ventana
    regla_destino: ReglaDestino | None = None
    unidades_control: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Definicion:
    kpis: dict  # id → {"nombre": …, "unidad": …}
    acciones: list[Accion]


# --- La regla de la plataforma: cuándo salta una alerta (dispara, copiada) ------------------------

TOLERANCIA = 1e-9
"""Un valor igual al umbral, salvo el ruido de coma flotante, no salta."""


def umbral_efectivo(alerta: Alerta, referencia: float | None = None) -> float | None:
    """El umbral con el que se compara el KPI: el fijo («umbral») o la referencia del mismo periodo
    del año anterior más (o menos) el margen («deterioro»); None si no hay con qué comparar."""
    if alerta.tipo == "umbral":
        return alerta.umbral
    if alerta.tipo == "deterioro" and referencia is not None:
        signo = 1 if alerta.sentido == "por_encima" else -1
        return referencia + signo * alerta.margen
    return None


def muestra_suficiente(alerta: Alerta, muestras) -> bool:
    """Todas las muestras (periodo y, en deterioro, referencia) llegan al mínimo declarado."""
    if alerta.muestra_minima is None:
        return True
    if not muestras:
        return False
    return all(n is not None and n >= alerta.muestra_minima.minimo for n in muestras)


def dispara(
    alerta: Alerta,
    valor: float | None,
    referencia: float | None = None,
    muestras=None,
    ignorar_muestra: bool = False,
) -> bool:
    """Si la regla salta con este valor, su referencia y sus muestras: un valor nulo (mes sin
    dato), una referencia ausente (deterioro) o una muestra por debajo de la mínima nunca saltan.
    ``ignorar_muestra`` solo sirve para probar, nunca para analizar."""
    if alerta.tipo == "anomalia" or valor is None:
        return False
    if not ignorar_muestra and not muestra_suficiente(alerta, muestras):
        return False
    u = umbral_efectivo(alerta, referencia)
    if u is None:
        return False
    if alerta.sentido == "por_encima":
        return valor > u + TOLERANCIA
    return valor < u - TOLERANCIA


def _valor(v) -> float | None:
    """Un valor del KPI como float; None si es nulo (None, NaN o pd.NA)."""
    v = _nulo(v)
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) else v


def _de_ambito(df, columna: str, ambito: str):
    """Las filas de un ámbito: con «total», la fila TOTAL; con «unidad», las de cada unidad."""
    if ambito == "total":
        return df[df[columna] == TOTAL]
    return df[df[columna] != TOTAL]


def anio_anterior(periodo_id: str) -> str:
    """'2031-02' → '2030-02'."""
    anio, resto = periodo_id.split("-", 1)
    return f"{int(anio) - 1}-{resto}"


# --- Ventanas de la medida (las de impacto.py de la plataforma) ---------------------------------


def _anios_antes(d: date | None, anios: int) -> date | None:
    if d is None:
        return None
    try:
        return d.replace(year=d.year - anios)
    except ValueError:  # 29 de febrero
        return d.replace(year=d.year - anios, day=28)


def desplazar(v: Ventana, anios: int) -> Ventana:
    """La misma ventana ``anios`` años antes (mismas fechas del calendario)."""
    return Ventana(*(_anios_antes(x, anios) for x in (v.desde, v.hasta, v.corte, v.reservas_desde)))


def trasladar(v: Ventana, dias: int) -> Ventana:
    """La ventana movida ``dias`` días (negativo: hacia atrás)."""
    d = timedelta(days=dias)
    return Ventana(v.desde + d, v.hasta + d, v.corte + d,
                   None if v.reservas_desde is None else v.reservas_desde + d)  # fmt: skip


def _extension(v: Ventana) -> tuple[date, date]:
    """Días que cuentan para una celda: del primero admitido al corte."""
    return min(v.desde, v.reservas_desde or v.desde), max(v.hasta, v.corte)


def ventana_de(inicio: date, ventana_dias: int) -> Ventana:
    """La ventana evaluada de una acción: ventana_dias días desde su inicio (corte, el último)."""
    hasta = inicio + timedelta(days=ventana_dias - 1)
    return Ventana(inicio, hasta, hasta)


# --- El lote (las reglas de reverse_etl.py de la plataforma) -------------------------------------


def nombre_lote(x: Disparo) -> str:
    return f"{x.alerta_id}-{x.ambito}-{x.periodo_id}"


def set_by(lote: str) -> str:
    return f"kit:{lote}"


def controles_protegidos(d: Definicion, accion: Accion, hoy: date) -> dict[str, str]:
    """Unidades de control que la acción no toca, con su motivo: las de cualquier acción con
    grupo de control (diferencias en diferencias o grupo_control; también la propia) cuya
    evaluación sigue abierta en «hoy», hasta su corte, también si aún no ha empezado. Escribir en
    una unidad de control mientras se mide la trataría y destruiría su contrafactual."""
    out: dict[str, str] = {}
    for a in d.acciones:
        con_control = a.metodo_evaluacion in (DID, GRUPO_CONTROL)
        if a.unidades_control and con_control and hoy <= a.evaluacion.corte:
            for u in a.unidades_control:
                out.setdefault(u, f"control de {a.id}, evaluación abierta hasta el "
                                  f"{a.evaluacion.corte}")  # fmt: skip
    return out


def extensiones(accion: Accion, hoy: date, codigos: list[str]) -> list[str]:
    """Unidades de control de la propia acción en las que se escribe porque su evaluación ya se
    cerró: la acción se extiende más allá del piloto."""
    if not accion.unidades_control or hoy <= accion.evaluacion.corte:
        return []
    return [c for c in codigos if c in accion.unidades_control]


COLUMNAS_PLAN = {
    "regla": frozenset({"unidad_id", "channel_id", "rate_plan_id", "from_date", "to_date", "rule",
                        "parametro", "set_at", "set_by", "created_at", "updated_at"}),
    "marca": frozenset({"individuo_id", "flag", "reason", "set_at", "set_by", "created_at",
                        "updated_at"}),
}  # fmt: skip
"""Columnas exactas que escribe cada fila del plan (las del PMS, con unidad_id e individuo_id)."""
CLAVES_PLAN = {
    "regla": {"unidad_id": int, "channel_id": int, "rate_plan_id": type(None), "from_date": str,
              "rule": str},
    "marca": {"individuo_id": int, "flag": str},
}  # fmt: skip
"""Claves de cada fila con sus tipos (las de la auditoría y de la reversión)."""
COLUMNAS_CANDIDATOS = {
    "regla": ("unidad", "unidad_id", "channel_id"),
    "marca": ("individuo_id", "seleccionado", "grupo", "ya_marcado"),
}
"""Lo que devuelve accion.sql_candidatos: en una regla, cada unidad (su código, el de valores.sql
e impacto.sql), su id y cada subunidad (channel_id); en una marca, cada individuo, si cumple el
criterio de la acción, su grupo (tratamiento o control) y si ya está marcado en tu sistema."""
COLUMNAS_VIGENTES = {
    "regla": ("unidad_id", "channel_id", "rule"),
    "marca": ("individuo_id", "flag"),
}


# --- Cifras, nulos y fechas -----------------------------------------------------------------------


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


def num(x: float) -> str:
    """Un número con coma decimal y sin ceros de más (0,3; 60)."""
    return f"{x:g}".replace(".", ",")


_MES = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def como_mes(v) -> str | None:
    """Un mes AAAA-MM (texto, o una fecha: su mes); None si no lo es."""
    v = _nulo(v)
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return f"{v.year:04d}-{v.month:02d}"
    if isinstance(v, str):
        t = v.strip()
        if _MES.match(t):
            return t
        if re.match(r"^\d{4}-\d{2}-\d{2}$", t):
            return t[:7] if _MES.match(t[:7]) else None
    return None


def como_fecha(v) -> date | None:
    """Una fecha (date, datetime, AAAA-MM-DD o AAAA-MM: su primer día); None si no lo es."""
    v = _nulo(v)
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if hasattr(v, "to_pydatetime"):  # pd.Timestamp
        return v.to_pydatetime().date()
    if isinstance(v, str):
        t = v.strip()
        try:
            return date.fromisoformat(t)
        except ValueError:
            pass
        if _MES.match(t):
            return date(int(t[:4]), int(t[5:7]), 1)
    return None


# --- Rutas ----------------------------------------------------------------------------------------


_CASA = re.compile(r"^(?:~|\$HOME|\$\{HOME\})(?=/|$)")


def casa(ruta: str) -> Path:
    """Una ruta con ~, $HOME o ${HOME} al principio, que el shell no ha expandido (zsh no lo hace
    tras «=»; en l11.yml no pasa por ningún shell): tu carpeta personal."""
    return Path(_CASA.sub(lambda _: str(Path.home()), ruta, count=1))


def kit_l3() -> Path:
    """El kit del L3 (L3_KIT; por omisión, ../l03-kit): solo se lee su .env, la conexión."""
    ruta = casa(os.environ.get("L3_KIT") or L3_POR_OMISION)
    return ruta if ruta.is_absolute() else (KIT / ruta).resolve()


# --- Utilidades ---------------------------------------------------------------------------------


def _primera(exc: BaseException | str) -> str:
    texto = str(exc).strip()
    return texto.splitlines()[0] if texto else type(exc).__name__


PISTA_COMILLAS = 'escribe entre comillas los textos con «: » ("riego: turno mínimo")'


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


class ClaveRepetida(yaml.YAMLError):
    def __init__(self, clave: str, linea: int):
        super().__init__(f"clave {clave} repetida")
        self.clave, self.linea = clave, linea


class _SinRepetidas(yaml.SafeLoader):
    """El cargador seguro de PyYAML, que con una clave repetida en el mismo bloque no se queda
    callado con la última: ClaveRepetida, con la clave y su línea (desde 1)."""

    def construct_mapping(self, node, deep=False):
        vistas = set()
        for clave, _ in node.value:
            if isinstance(clave, yaml.ScalarNode):
                if clave.value in vistas:
                    raise ClaveRepetida(clave.value, clave.start_mark.line + 1)
                vistas.add(clave.value)
        return super().construct_mapping(node, deep=deep)


def cargar_l11_yml(texto: str):
    """yaml.safe_load, salvo que una clave repetida en el mismo bloque es un error (l11.yml; tu
    definicion.yml se lee con cargar_yaml, el cargador común con el kit del L12)."""
    return yaml.load(texto, Loader=_SinRepetidas)  # noqa: S506 (un SafeLoader)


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


def lineas_yaml(texto: str) -> dict[tuple, int]:
    """La línea (desde 1) de cada clave o elemento de un YAML, por su ruta: ("regla", "kpi")."""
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
# comillas, también en un elemento de una lista), no un dato que lo lleva dentro (un estado
# 'COMPLETADO', una «INCOMPLETA», un literal 'COMPLETA' de una sql partida en líneas).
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


MAX_FILAS = 200_000


def ejecutar(con, sql: str) -> tuple[list[str], list[tuple]]:
    """(columnas, filas) de una consulta, en una transacción de solo lectura que se revierte, con
    TIEMPO_MAX_S segundos como mucho. Problema si tarda más, si la base da un error o si devuelve
    más de MAX_FILAS filas (agrega en tus marts)."""
    import psycopg

    try:
        with con.transaction(force_rollback=True), con.cursor() as cur:
            cur.execute("set transaction read only")  # además de la sesión
            cur.execute(f"set local statement_timeout = {int(TIEMPO_MAX_S * 1000)}")
            # Protocolo extendido: el servidor rechaza varias sentencias en una.
            cur.execute(sql, prepare=True)
            columnas = [d.name for d in cur.description or []]
            filas = cur.fetchmany(MAX_FILAS + 1) if cur.description else []
    except psycopg.errors.QueryCanceled:
        raise Problema(f"la consulta tarda más de {TIEMPO_MAX_S} s: agrega en tus marts") from None
    except psycopg.Error as exc:
        raise Problema(error_de_base(exc)) from None
    if len(filas) > MAX_FILAS:
        raise Problema(f"la consulta devuelve demasiadas filas (más de {MAX_FILAS}): agrega en "
                       "tus marts (por mes o por día y unidad)")  # fmt: skip
    return columnas, filas


def consultar(ejecutar_, con, sql: str, aqui: str, clave: str) -> tuple[list[str], list[tuple]]:
    """ejecutar_(con, sql) (el ejecutar de cada parte); si la base responde con un error, el
    Problema dice además el fichero, la línea y la clave de la consulta que lo dio."""
    try:
        return ejecutar_(con, sql)
    except SinBase:
        raise
    except Problema as exc:
        raise Problema(f"{aqui}: «{clave}»: {exc}") from None


def _numero(v) -> float | None:
    """Un número de la base (int, float o Decimal) como float; None si es nulo; ValueError si no
    es un número (sin decir el valor)."""
    v = _nulo(v)
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError
    x = float(v)
    if not math.isfinite(x):
        raise ValueError
    return x


def faltan_columnas(columnas: list[str], necesarias: Iterable[str], aqui: str, que: str) -> None:
    """Problema si a una consulta le faltan columnas (dice cuáles y que se nombran con «as»)."""
    faltan = [c for c in necesarias if c not in columnas]
    if faltan:
        raise Problema(f"{aqui}: a la consulta le faltan las columnas {', '.join(faltan)}: "
                       f"devuelve {que} (usa «as» para nombrarlas)")  # fmt: skip


def sobrantes(columnas: list[str], conocidas: Iterable[str], aqui: str, consulta: str) -> list[str]:
    """Un AVISO por cada columna que el kit no usa (una errata como «muestras» por «muestra»)."""
    conocidas = list(conocidas)
    avisos = []
    for c in columnas:
        if c in conocidas:
            continue
        parecida = next((k for k in conocidas if plano(k)[:5] == plano(c)[:5]), None)
        pista = f" (¿{parecida}?)" if parecida else ""
        avisos.append(f"{aqui}: {consulta} trae la columna {c}, que el kit no usa{pista}")
    return avisos


# --- l11.yml ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AccionL11:
    id: str
    tipo: str  # regla o marca
    valor: str
    parametro: object
    unidad: str
    sql_candidatos: str
    sql_vigentes: str | None
    controles: tuple[str, ...]
    donde_candidatos: str = field(default=L11_YML, compare=False)
    donde_vigentes: str = field(default=L11_YML, compare=False)
    donde_controles: str = field(default=L11_YML, compare=False)
    donde_unidad: str = field(default=L11_YML, compare=False)


@dataclass(frozen=True)
class ImpactoL11:
    accion: str
    piloto: tuple[str, ...]
    control: tuple[str, ...]
    sql: str
    donde_sql: str = field(default=L11_YML, compare=False)
    donde_grupos: str = field(default=L11_YML, compare=False)


@dataclass(frozen=True)
class L11:
    definicion: Path | None
    valores_sql: str | None
    regla: Alerta | None
    accion: AccionL11 | None
    impacto: ImpactoL11 | None
    lineas: dict = field(default_factory=dict, compare=False)
    donde_valores: str = field(default=L11_YML, compare=False)
    donde_regla: str = field(default=L11_YML, compare=False)
    definicion_relativa: bool = field(default=False, compare=False)


# Qué partes necesita cada sección de l11.yml: un COMPLETA en ella las deja sin completar.
SECCIONES_L11 = {
    "definicion": PARTES,
    "valores": ("alerta",),
    "regla": ("alerta",),
    "accion": ("accion",),
    "impacto": ("impacto",),
}


def _es_numero(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _texto(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _codigos(v) -> tuple[str, ...] | None:
    """Una lista de códigos de unidad (textos o números, como en tus datos); None si no lo es."""
    if not isinstance(v, list) or not all(isinstance(x, (str, int)) and not isinstance(x, bool)
                                          and str(x).strip() for x in v):  # fmt: skip
        return None
    return tuple(str(x).strip() for x in v)


def leer_l11(ruta: Path) -> tuple[L11 | None, list[Veredicto]]:
    """l11.yml validado: lo declarado (None en lo que tiene problemas) y los problemas, cada uno
    con su parte y su línea. Un COMPLETA da «sin completar» en las partes que lo necesitan."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_fallo(nombre, f"no encuentro {ruta.name}: es la plantilla del kit")]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    try:
        datos = cargar_l11_yml(texto)
    except ClaveRepetida as exc:
        return None, [_fallo(nombre, f"{nombre}, línea {exc.linea}: la clave «{exc.clave}» está "
                                     "repetida en su bloque: deja solo una")]  # fmt: skip
    except yaml.YAMLError as exc:
        return None, [_fallo(nombre, no_es_yaml(nombre, texto, exc))]
    if not isinstance(datos, dict):
        return None, [_fallo(nombre, "es un mapa: definicion, valores, regla, accion e impacto")]
    lineas = lineas_yaml(texto)
    problemas: list[Veredicto] = []

    def en(*r) -> str:
        return donde(nombre, lineas, *r)

    inicios = sorted((n, k[0]) for k, n in lineas.items() if len(k) == 1)
    con_marca: set[str] = set()
    for n, pista in marcas(texto):
        seccion = next((s for i, s in reversed(inicios) if i <= n), None)
        partes = SECCIONES_L11.get(seccion, PARTES) or (nombre,)
        con_marca.add(seccion)
        for parte in partes:
            problemas.append(_hueco(parte, f"{nombre}, línea {n}", pista))

    def falla(partes, mensaje):
        for parte in partes:
            problemas.append(_fallo(parte, mensaje))

    definicion = valores_sql = regla = accion = impacto = None
    relativa = False
    if "definicion" not in con_marca:
        valor = datos.get("definicion")
        if not _texto(valor):
            falla(PARTES, f"{en('definicion')}: «definicion» es la ruta de la definicion.yml de tu "
                          "proyecto (la del L12)")  # fmt: skip
        else:
            p = casa(valor.strip())
            relativa = not p.is_absolute()
            definicion = ruta.parent / p if relativa else p
    if "valores" not in con_marca:
        v = datos.get("valores")
        sql = v.get("sql") if isinstance(v, dict) else None
        if not _texto(sql):
            falla(("alerta",), f"{en('valores')}: «valores» lleva «sql», la consulta que devuelve "
                               "periodo_id, ambito, kpi, valor y muestra por mes")  # fmt: skip
        elif motivo := validar_sql(sql):
            falla(("alerta",), f"{en('valores', 'sql')}: «valores.sql»: {motivo}")
        else:
            valores_sql = sql
    if "regla" not in con_marca:
        regla, malos = _leer_regla(datos.get("regla"), en)
        problemas += [_fallo("alerta", m) for m in malos]
    if "accion" not in con_marca:
        accion, malos = _leer_accion(datos.get("accion"), en)
        problemas += [_fallo("accion", m) for m in malos]
    if "impacto" not in con_marca:
        impacto, malos = _leer_impacto(datos.get("impacto"), en)
        problemas += [_fallo("impacto", m) for m in malos]
    l11 = L11(definicion, valores_sql, regla, accion, impacto, lineas, en("valores", "sql"),
              en("regla"), relativa)  # fmt: skip
    return l11, problemas


def _leer_regla(s, en: Callable[..., str]) -> tuple[Alerta | None, list[str]]:
    if not isinstance(s, dict):
        return None, [f"{en('regla')}: «regla» es tu regla de alerta: id, nombre, tipo, kpi, "
                      "ambito, sentido, margen (o umbral), muestra_minima y "
                      "destinatario"]  # fmt: skip
    malos = []
    textos = (("id", "un id, como H1"), ("nombre", "su nombre"),
              ("kpi", "el id del KPI que vigila (de tu definicion.yml)"),
              ("destinatario", "quién la recibe"))  # fmt: skip
    for clave, que in textos:
        if not _texto(s.get(clave)):
            malos.append(
                f"{en('regla', clave)}: «{clave}» está vacío o no es un texto: escribe {que}"
            )
    tipo, ambito, sentido = s.get("tipo"), s.get("ambito"), s.get("sentido")
    if tipo not in ("umbral", "deterioro"):
        malos.append(f"{en('regla', 'tipo')}: «tipo» es umbral (un valor fijo) o deterioro (frente "
                     "al mismo mes del año anterior)")  # fmt: skip
    if ambito not in ("unidad", "total"):
        malos.append(f"{en('regla', 'ambito')}: «ambito» es unidad (cada unidad de tus datos) o "
                     f"total (la fila {TOTAL} de valores.sql)")  # fmt: skip
    if sentido not in ("por_encima", "por_debajo"):
        malos.append(f"{en('regla', 'sentido')}: «sentido» es por_encima (salta si sube) o "
                     "por_debajo (si baja)")  # fmt: skip
    if s.get("periodo", "mes") != "mes":
        malos.append(f"{en('regla', 'periodo')}: «periodo» es mes (el kit evalúa meses cerrados)")
    umbral, margen = s.get("umbral"), s.get("margen")
    if tipo == "deterioro" and not (_es_numero(margen) and margen > 0 and umbral is None):
        malos.append(f"{en('regla', 'margen')}: una regla de deterioro lleva «margen», un número "
                     "mayor que 0 (sin umbral); justifícalo en tu nota por el coste de cada "
                     "error")  # fmt: skip
    if tipo == "umbral" and not (_es_numero(umbral) and margen is None):
        malos.append(f"{en('regla', 'umbral')}: una regla de umbral lleva «umbral», un número (sin "
                     "margen); justifícalo en tu nota")  # fmt: skip
    mm = s.get("muestra_minima")
    muestra = None
    if mm is not None:
        minimo = mm.get("minimo") if isinstance(mm, dict) else None
        if not (isinstance(minimo, int) and not isinstance(minimo, bool) and minimo > 0):
            malos.append(f"{en('regla', 'muestra_minima')}: «muestra_minima» lleva «minimo», un "
                         "entero mayor que 0 (la columna muestra de valores.sql), o es "
                         "null")  # fmt: skip
        else:
            muestra = MuestraMinima("muestra", minimo)
    accion = s.get("accion")
    if accion is not None and not _texto(accion):
        malos.append(f"{en('regla', 'accion')}: «accion» es el id de una acción de tu "
                     "definicion.yml, o null")  # fmt: skip
    if malos:
        return None, malos
    alerta = Alerta(str(s["id"]).strip(), str(s["nombre"]).strip(), tipo, str(s["kpi"]).strip(),
                    ambito, "mes", sentido, float(umbral) if umbral is not None else None,
                    float(margen) if margen is not None else None, muestra,
                    str(s["destinatario"]).strip(), accion)  # fmt: skip
    return alerta, []


def _leer_accion(s, en: Callable[..., str]) -> tuple[AccionL11 | None, list[str]]:
    if not isinstance(s, dict):
        return None, [f"{en('accion')}: «accion» lleva id, tipo, valor, unidad, sql_candidatos, "
                      "sql_vigentes y controles"]  # fmt: skip
    malos = []
    if not _texto(s.get("id")):
        malos.append(f"{en('accion', 'id')}: «id» es el id de una acción de tu definicion.yml")
    tipo = s.get("tipo")
    if tipo not in TABLAS:
        malos.append(f"{en('accion', 'tipo')}: «tipo» es regla (una fila por unidad y subunidad) o "
                     "marca (una por individuo seleccionado)")  # fmt: skip
    if not _texto(s.get("valor")):
        malos.append(f"{en('accion', 'valor')}: «valor» es el nombre de tu regla o de tu marca, un "
                     "texto")  # fmt: skip
    parametro = s.get("parametro")
    if parametro is not None and not (_es_numero(parametro) or isinstance(parametro, str)):
        malos.append(f"{en('accion', 'parametro')}: «parametro» es un número, un texto o null")
    unidad = s.get("unidad")
    if not (
        isinstance(unidad, (str, int)) and not isinstance(unidad, bool) and str(unidad).strip()
    ):
        malos.append(f"{en('accion', 'unidad')}: «unidad» es el código de la unidad del ejercicio, "
                     f"o {TOTAL} (todas)")  # fmt: skip
    sqls = {}
    for clave, obligatoria in (("sql_candidatos", True), ("sql_vigentes", False)):
        sql = s.get(clave)
        if sql is None and not obligatoria:
            sqls[clave] = None
        elif not _texto(sql):
            malos.append(f"{en('accion', clave)}: «{clave}» es una consulta select o with"
                         + ("" if obligatoria else ", o null"))  # fmt: skip
        elif motivo := validar_sql(sql):
            malos.append(f"{en('accion', clave)}: «accion.{clave}»: {motivo}")
        else:
            sqls[clave] = sql
    controles = _codigos(s.get("controles") if s.get("controles") is not None else [])
    if controles is None:
        malos.append(f"{en('accion', 'controles')}: «controles» es la lista de los códigos de tus "
                     "unidades de control ([] si no hay)")  # fmt: skip
    if malos:
        return None, malos
    a = AccionL11(str(s["id"]).strip(), tipo, str(s["valor"]).strip(), parametro,
                  str(unidad).strip(), sqls["sql_candidatos"], sqls["sql_vigentes"], controles,
                  en("accion", "sql_candidatos"), en("accion", "sql_vigentes"),
                  en("accion", "controles"), en("accion", "unidad"))  # fmt: skip
    return a, []


def _leer_impacto(s, en: Callable[..., str]) -> tuple[ImpactoL11 | None, list[str]]:
    if not isinstance(s, dict):
        return None, [f"{en('impacto')}: «impacto» lleva accion, grupos (piloto y control) y sql"]
    malos = []
    if not _texto(s.get("accion")):
        malos.append(f"{en('impacto', 'accion')}: «accion» es el id de la acción que mides (de tu "
                     "definicion.yml)")  # fmt: skip
    g = s.get("grupos")
    piloto = control = None
    if not isinstance(g, dict):
        malos.append(f"{en('impacto', 'grupos')}: «grupos» lleva piloto y control, dos listas de "
                     "códigos de unidad")  # fmt: skip
    else:
        piloto = _codigos(g.get("piloto"))
        control = _codigos(g.get("control") if g.get("control") is not None else [])
        if not piloto:
            malos.append(f"{en('impacto', 'grupos', 'piloto')}: «piloto» es la lista de las "
                         "unidades que trata tu acción (al menos una)")  # fmt: skip
        if control is None:
            malos.append(f"{en('impacto', 'grupos', 'control')}: «control» es la lista de tus "
                         "unidades de control ([] con antes_despues)")  # fmt: skip
        elif piloto and set(piloto) & set(control):
            malos.append(f"{en('impacto', 'grupos')}: una unidad no puede estar a la vez en el "
                         "piloto y en el control")  # fmt: skip
    sql = s.get("sql")
    if not _texto(sql):
        malos.append(f"{en('impacto', 'sql')}: «sql» es la consulta de la serie de tu KPI: unidad, "
                     "fecha y valor (y, si quieres, peso)")  # fmt: skip
    elif motivo := validar_sql(sql):
        malos.append(f"{en('impacto', 'sql')}: «impacto.sql»: {motivo}")
    if malos:
        return None, malos
    i = ImpactoL11(str(s["accion"]).strip(), piloto, control, sql, en("impacto", "sql"),
                   en("impacto", "grupos"))  # fmt: skip
    return i, []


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


def _fecha_yaml(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip())
        except ValueError:
            return None
    return None


def leer_definicion(ruta: Path, relativa: bool = False) -> dict:
    """Tu definicion.yml tal cual, con lo que el kit usa comprobado: sus KPI (id, nombre y
    unidad) y sus acciones (id). Problema con el camino en el fichero («acciones[A1].inicio»),
    nunca un valor; si no la encuentra, la ruta tal como se leyó. La valida entera el kit del
    L12: lo que este rechazaría y aquí no se usa va a «avisos», sin ningún FALLO nuevo."""
    nombre = ruta.name
    if ruta.is_dir():
        raise Problema(f"la ruta de «definicion» de l11.yml, que se lee como "
                       f"{os.path.normpath(ruta)}, es una carpeta: pon la ruta del fichero "
                       "definicion.yml de tu proyecto (la del L12)")  # fmt: skip
    if not ruta.is_file():
        raise Problema(
            f"no encuentro {nombre} en la ruta de «definicion» de l11.yml, que se lee como "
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
        raise Problema(f"{nombre}: es un mapa con kpis y acciones (el formato del L12)")
    if con_marcador(datos.get("kpis")) or con_marcador(datos.get("acciones")):
        inicios = sorted((n, k[0]) for k, n in lineas_yaml(texto).items() if len(k) == 1)
        en = next((f"{nombre}, línea {n}" for n, _ in marcas(texto)
                   if next((s for i, s in reversed(inicios) if i <= n), None)
                   in ("kpis", "acciones")), nombre)  # fmt: skip
        raise HuecoSinCompletar(en, "a tus kpis o acciones les queda algún COMPLETA: "
                                    "complétalos con el kit del L12")  # fmt: skip
    kpis = {}
    for i, k in enumerate(datos.get("kpis") or [], 1):
        if not isinstance(k, dict) or not _texto(k.get("id")):
            raise Problema(f"{nombre}: kpis[{i}]: cada KPI lleva su id")
        kpis[k["id"]] = {"nombre": str(k.get("nombre") or k["id"]),
                         "unidad": str(k.get("unidad") or "")}  # fmt: skip
    acciones = {}
    for i, a in enumerate(datos.get("acciones") or [], 1):
        if not isinstance(a, dict) or not _texto(a.get("id")):
            raise Problema(f"{nombre}: acciones[{i}]: cada acción lleva su id")
        acciones[str(a["id"])] = a
    avisos += avisos_del_l12(datos, nombre)
    return {"nombre": nombre, "kpis": kpis, "acciones": acciones, "avisos": avisos}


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


def accion_de(defi: dict, aid: str, completa: bool = True, que: str = "accion") -> Accion:
    """Una acción de tu definicion.yml (por su id) con lo que el kit usa: Problema con su camino
    si no está o si le falta inicio, ventana_dias o (con «completa») metodo_evaluacion, kpi_exito
    o criterio_exito.tipo."""
    nombre = defi["nombre"]
    a = defi["acciones"].get(aid)
    if a is None:
        raise Problema(f"{nombre}: no tiene la acción del «{que}» de l11.yml: escribe ahí el id de "
                       "una de tus acciones")  # fmt: skip
    camino = f"{nombre}: acciones[{aid}]"
    inicio = _fecha_yaml(a.get("inicio"))
    if inicio is None:
        raise Problema(f"{camino}.inicio: es una fecha AAAA-MM-DD")
    ventana = a.get("ventana_dias")
    if not (isinstance(ventana, int) and not isinstance(ventana, bool) and ventana > 0):
        raise Problema(f"{camino}.ventana_dias: es un entero mayor que 0")
    fin = _fecha_yaml(a.get("fin")) if a.get("fin") is not None else None
    if a.get("fin") is not None and fin is None:
        raise Problema(f"{camino}.fin: es una fecha AAAA-MM-DD (o no lo escribas)")
    metodo = a.get("metodo_evaluacion")
    kpi = a.get("kpi_exito")
    comp = a.get("criterio_exito")
    tipo = comp.get("tipo") if isinstance(comp, dict) else None
    if completa:
        if metodo not in METODOS:
            raise Problema(f"{camino}.metodo_evaluacion: es {', '.join(METODOS)}")
        if not _texto(kpi):
            raise Problema(f"{camino}.kpi_exito: es el id de un KPI de tu definicion.yml")
        if tipo not in TIPOS:
            raise Problema(f"{camino}.criterio_exito.tipo: es {', '.join(TIPOS)}")
    kpis = {kpi} if _texto(kpi) else set()
    for g in a.get("guardarrailes") or []:
        if isinstance(g, dict) and _texto(g.get("kpi")):
            kpis.add(g["kpi"])
    return Accion(aid, str(a.get("nombre") or aid), inicio, fin, ventana,
                  metodo if metodo in METODOS else None, kpi if _texto(kpi) else None,
                  tipo if tipo in TIPOS else None, frozenset(kpis),
                  ventana_de(inicio, ventana))  # fmt: skip


def definicion_kit(defi: dict, l11: L11) -> Definicion:
    """Las acciones de tu definicion.yml para las piezas, con lo que escribe la acción de l11.yml
    y las unidades de control: las de accion.controles y, si mides otra acción, las de su grupo
    de control. Las acciones a las que les falta algo (sin inicio…) no entran."""
    acciones = []
    for aid in defi["acciones"]:
        try:
            a = accion_de(defi, aid, completa=False)
        except Problema:
            continue
        cambios: dict = {}
        if l11.accion is not None and aid == l11.accion.id:
            cambios["regla_destino"] = ReglaDestino(l11.accion.tipo, l11.accion.valor,
                                                    l11.accion.parametro)  # fmt: skip
            cambios["unidades_control"] = l11.accion.controles
        elif l11.impacto is not None and aid == l11.impacto.accion and l11.impacto.control:
            cambios["unidades_control"] = l11.impacto.control
        acciones.append(Accion(**{**a.__dict__, **cambios}))
    return Definicion(defi["kpis"], acciones)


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
# Lo mismo dentro de un texto (una sql de l11.yml, entera): «password=…», «pwd:…», «contraseña =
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
    "alerta": ("historial", "fatiga"),
    "accion": ("planificar",),
    "impacto": ("estimar", "solapes"),
}
MARCA_PIEZA = "# COMPLETA:"
MAX_ERROR = 300
# Las constantes de piezas.py, como en la plantilla: el kit juzga con estas, no con las tuyas (si
# cambias una, comprobar_pieza da FALLO: «no cambies …»).
CONSTANTES_PIEZAS: dict[str, dict[str, object]] = {
    "alerta": {
        "MAX_PROPORCION": 0.2,
        "COLUMNAS": [
            "ambito",
            "periodo_id",
            "valor",
            "referencia",
            "umbral",
            "muestra_ok",
            "salta",
        ],
    },
    "accion": {},
    "impacto": {},
}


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
    """Parte → (línea, qué hacer) de cada marca «# COMPLETA:» de piezas.py: «completa historial
    (y borra su marca)» o, si la función ya no lanza el error del hueco, que la marca sobra. Una
    marca fuera de las funciones de los huecos cuenta en las tres partes."""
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
    ap.add_argument("--l11", type=Path, default=KIT / L11_YML)
    ap.add_argument("--sin-base", action="store_true", help="no conecta: solo la forma")
    return ap.parse_args(argv)


def parte_de(argv: list[str] | None, parte: str, comprobar: Callable, descripcion: str) -> int:
    """La main de una parte (make alerta, make impacto): l11.yml, la pieza y, con la base, la
    parte con tus datos, escribiendo su salida. Sale con 1 si algo falla."""
    args = argumentos(descripcion, argv)
    asegurar_ruta()
    l11, problemas = leer_l11(args.l11)
    hallazgos = [p for p in problemas if p.que in (parte, args.l11.name)]
    abrir = Conexion()
    try:
        if l11 is not None and not any(p.sin_completar or p.nivel == "FALLO" for p in hallazgos):
            hallazgos += comprobar(l11, not args.sin_base, abrir, escribir=not args.sin_base)
        elif l11 is not None:
            hallazgos += comprobar_pieza(parte)
    except Problema as exc:
        hallazgos.append(de_problema(parte, exc))
    finally:
        abrir.cerrar()
    imprimir(list(dict.fromkeys(hallazgos)))
    print(f"{parte}: {estado(parte, hallazgos)}")
    return 1 if any(h.nivel == "FALLO" for h in hallazgos) else 0
