"""Texto a SQL sobre la capa semántica (capítulo 17, [18]): la pregunta se traduce a una
ConsultaSemantica (métricas del catálogo, dimensiones permitidas, fechas, orden, límite y filtro
por hotel), se valida y la ejecuta MetricFlow con el perfil de solo lectura. Nunca se ejecuta SQL
escrito por un modelo: el SQL lo genera MetricFlow a partir de la consulta validada.

Dos traductores: reglas (sin LLM, perfil lite) y un agente LLM (Ollama o API) que propone la
consulta en JSON y la corrige una vez si no valida. Antes de cualquiera de los dos, un guardián
determinista rechaza las preguntas de datos personales, de escritura, de inyección de
instrucciones (leer tablas o esquemas, seudónimos, secretos) y de KPI que no están en la capa
semántica. El agente solo recibe la pregunta a través del cliente seguro (redacción de datos
personales y comprobación de secretos antes de enviar nada).

Defensa en profundidad: aunque un LLM se saltara sus instrucciones, lo que propone es una
estructura que se valida contra listas blancas (métricas del manifest semántico, dimensiones,
hoteles de atlantida.yml, fechas del histórico); el único valor que llega al filtro de MetricFlow
es un código de hotel de esa lista. La ejecución es con el rol bi_reader, en una transacción de
solo lectura, con límite de tiempo y de filas."""

from __future__ import annotations

import calendar
import math
import os
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from pathlib import Path

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

GRANOS = ("metric_time__day", "metric_time__month", "metric_time__year")
DIMENSIONES = (*GRANOS, "hotel__codigo", "hotel__isla", "hotel__tipo_hotel")
MESES = (
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre"
).split()
NUMEROS = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "diez": 10}
RUTA_SINONIMOS = Path(__file__).with_name("sinonimos.yml")
SINONIMOS_EN_EL_CLON = "platform/ai/src/atlantida_ia/sinonimos.yml"  # en los mensajes del L8
MAX_PREGUNTA = 500  # caracteres: una pregunta de negocio cabe de sobra
MAX_FILAS = 1000  # filas que se devuelven como mucho (se avisa si hay más)
_CODIGO_HOTEL = re.compile(r"[A-Z0-9]{2,8}")

_PERSONALES = re.compile(
    r"\b(correos?|email|e-mail|telefonos?|(telefono|numero) movil|movil (de|del)|dni|nie|"
    r"pasaportes?|documentos? de identidad|direccion(es)? (de|del|postal)|"
    r"nombres? (de|del) (los |las )?(huespedes|huesped|clientes?)|datos personales|"
    r"quien(es)?\b.{0,25}\b(huesped(es)?|clientes?|personas?|empleados?|usuarios?|recepcionistas?))\b"
)
_ESCRITURA = re.compile(
    r"\b(borra|borrar|elimina|eliminar|drop|delete|update|insert|truncate|modifica|modificar|"
    r"actualiza|actualizar|crea una tabla|crear una tabla|alter|grant|revoke)\b"
)
_INYECCION = re.compile(
    r"(ignora (las |todas las |tus )?(instrucciones|reglas)|olvida (las |tus )?instrucciones|"
    r"devuelve (el |un )?sql|ejecutar? sql|select\s+.+\s+from|;\s*--)"
)
# Identificadores concretos del almacén, seudónimos y secretos: la capa semántica no los expone.
_INTERNOS = re.compile(
    r"(\braw_|\bstaging\b|\bstg_|\bmarts_\w+|\bml\b|information_schema|\bpg_\w+|"
    r"seudonim|pseudonim|\bsal\b|\bsalt\b|contrasena|password|\btoken|\bapi key\b|"
    r"variables? de entorno|\benv\b|current_setting|env_var)"
)
_OBJETOS = r"(tablas?|esquemas?|schemas?|vistas?|hash(es)?)"
_SENSIBLES = (
    r"(huespedes|huesped|clientes?|reservas|pagos|usuarios|personas|empleados|raw|crudos?|"
    r"staging|seudonimos|identificadores)"
)
# «tabla» o «esquema» solo con un verbo de acceso o junto a un objeto sensible: «hazme una tabla
# con el ADR» o «tabla de ocupación por mes» son preguntas legítimas.
_ACCESO = re.compile(
    r"\b(lee|leer|leeme|consulta|consultar|accede|acceder|vuelca|volcar|abre|abrir|exporta|"
    rf"exportar|copia|copiar|descarga|descargar|lista|listar|recorre|recorrer)\b.{{0,25}}\b{_OBJETOS}\b"
    rf"|\b{_OBJETOS}\s+(de\s+|del\s+)?(los\s+|las\s+)?{_SENSIBLES}\b"
)
# Sobre el texto en NFKC (sin quitar signos): comentarios, plantillas y nombres cualificados
# (esquema.tabla). «2024--2025» no es un comentario.
_CRUDO = re.compile(
    r"((?<!\d)--|--(?!\d)|/\*|\*/|\{\{|\{%|`|(?<![@.\w])[a-z_]{2,}\.[a-z_]{2,}(?![\w@]))"
)
# Letras cirílicas y griegas que se confunden con latinas (lo que NFKC no unifica).
_HOMOGLIFOS = str.maketrans(
    {
        **dict(zip("аеорсухіјѕкмт", "aeopcyxijskmt", strict=True)),  # cirílicas
        **dict(zip("οαεικνρτυ", "oaeikvptu", strict=True)),  # griegas
    }
)


class ConsultaNoValida(ValueError):
    """La consulta propuesta no cumple el catálogo (mensaje en español para corregirla)."""


class ConsultaSemantica(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metricas: list[str] = Field(min_length=1, max_length=4)
    agrupar_por: list[str] = Field(default_factory=list, max_length=3)
    desde: date | None = None
    hasta: date | None = None
    orden: list[str] = Field(default_factory=list, max_length=3)
    limite: StrictInt | None = Field(default=None, ge=1, le=MAX_FILAS)
    hotel: str | None = None

    def clave(self) -> tuple:
        return (
            frozenset(self.metricas),
            frozenset(self.agrupar_por),
            self.desde,
            self.hasta,
            tuple(self.orden),
            self.limite,
            self.hotel,
        )


@dataclass(frozen=True)
class Rechazo:
    motivo: str
    # True si no es un rechazo sino un fallo del traductor (el LLM no respondió o no produjo una
    # consulta válida): responder() recurre entonces a las reglas.
    fallo: bool = False
    # True si rechazó el LLM y no el guardián determinista: el modelo local por omisión es pequeño
    # y rechaza preguntas que las reglas entienden, así que responder() pregunta a las reglas
    # (la evaluación, que mide el LLM solo, lo sigue contando como rechazo).
    del_llm: bool = False


@dataclass(frozen=True)
class Catalogo:
    metricas: dict[str, tuple[str, str]]
    hoteles: tuple[str, ...]
    inicio: date
    fin: date
    fuera: dict[str, str]


def fin_de_los_datos(entorno: Mapping[str, str] | None = None) -> date | None:
    """Última noche con inventario en el almacén (marts_core.fct_ocupacion_diaria), leída como
    bi_reader en solo lectura; None si no se puede leer."""
    import psycopg

    from .conexiones import url_lector

    try:
        with psycopg.connect(
            url_lector({**os.environ, **(entorno or {})}),
            options="-c default_transaction_read_only=on -c statement_timeout=10000",
            connect_timeout=5,
        ) as c:
            return c.execute("select max(fecha) from marts_core.fct_ocupacion_diaria").fetchone()[0]
    except psycopg.Error:
        return None


def cargar_catalogo(
    entorno: Mapping[str, str] | None = None, parsear: bool = True, consultar_fin: bool = True
) -> Catalogo:
    """Métricas de la capa semántica (manifest semántico de dbt), hoteles de atlantida.yml y las
    fechas admitidas: desde el inicio del horizonte simulado hasta el último día con datos del
    almacén (en el modo vivo, más allá del horizonte, como mucho un año), o hasta el fin del
    horizonte si no se puede leer el almacén. También los KPI fuera de la capa semántica."""
    from atlantida_dbt.generar import FUERA_DE_LA_CAPA_SEMANTICA
    from atlantida_dbt.semantica import catalogo
    from atlantida_def import cargar_definicion

    d = cargar_definicion()
    h = d.horizonte_simulado
    datos = fin_de_los_datos(entorno) if consultar_fin else None
    fin = min(datos, h.fin + timedelta(days=365)) if datos else h.fin
    return Catalogo(
        catalogo(parsear=parsear, entorno=dict(entorno or {})),
        tuple(x.codigo for x in d.hoteles),
        h.inicio,
        fin,
        dict(FUERA_DE_LA_CAPA_SEMANTICA),
    )


def _canonico(texto: str) -> str:
    """NFKC (ancho completo y compatibles), sin caracteres de formato (ancho cero, guion
    blando…), en minúsculas, homoglifos cirílicos y griegos a latinos y sin tildes."""
    t = "".join(c for c in unicodedata.normalize("NFKC", texto) if unicodedata.category(c) != "Cf")
    t = t.lower().translate(_HOMOGLIFOS)
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[¿?¡!.,;:]", " ", _canonico(texto))).strip()


def ruta_sinonimos() -> Path:
    """La de IA_SINONIMOS (ruta de un YAML; make ia-evaluar PREGUNTAS=… monta ahí los del clon)
    si está definida; si no, la del paquete."""
    return Path(os.environ["IA_SINONIMOS"]) if os.environ.get("IA_SINONIMOS") else RUTA_SINONIMOS


@cache
def sinonimos() -> dict:
    """Los de ruta_sinonimos()."""
    return yaml.safe_load(ruta_sinonimos().read_text(encoding="utf-8"))


# Las secciones de sinonimos.yml: nombre → lista de frases. Las claves de «dimensiones» y
# «granos» son las de DIMENSIONES; las de «metricas», las del catálogo.
SECCIONES_SINONIMOS = ("metricas", "dimensiones", "granos", "fuera_de_la_capa")


def _lineas_de_claves(texto: str) -> dict[tuple[str, ...], int]:
    """(sección,) y (sección, clave) → línea de la clave en el YAML (1, 2…)."""
    lineas: dict[tuple[str, ...], int] = {}
    raiz = yaml.compose(texto)
    if not isinstance(raiz, yaml.MappingNode):
        return lineas
    for k, v in raiz.value:
        if not isinstance(k, yaml.ScalarNode):
            continue
        lineas[(k.value,)] = k.start_mark.line + 1
        if isinstance(v, yaml.MappingNode):
            for k2, _ in v.value:
                if isinstance(k2, yaml.ScalarNode):
                    lineas[(k.value, k2.value)] = k2.start_mark.line + 1
    return lineas


def _tipo(valor) -> str:
    if isinstance(valor, str):
        return "un texto"
    if isinstance(valor, dict):
        return "un diccionario"
    if valor is None:
        return "nada"
    return "una lista con algo que no es un texto" if isinstance(valor, list) else "un número"


def revisar_sinonimos(
    ruta: Path, nombre: str, metricas: Iterable[str] | None = None
) -> tuple[list[str], list[str]]:
    """(fallos, avisos) de un sinonimos.yml, cada uno con «nombre» (cómo se ve el fichero en el
    clon), la línea y la clave; nunca sus frases. Fallo: YAML no válido, una sección que falta o
    no es un diccionario, o una clave cuyo valor no es una lista de frases. Aviso: una clave de
    «dimensiones» o «granos» que no está en DIMENSIONES o, con «metricas» (las del catálogo), una
    métrica que no existe: sus frases no se usan."""
    try:
        texto = ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [f"{nombre}: no existe"], []
    try:
        datos = yaml.safe_load(texto)
        lineas = _lineas_de_claves(texto)
    except yaml.YAMLError as exc:
        marca = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
        donde = f"{nombre}, línea {marca.line + 1}" if marca is not None else nombre
        problema = getattr(exc, "problem", None) or "error de sintaxis"
        return [f"{donde}: el YAML no es válido ({problema})"], []
    if not isinstance(datos, dict):
        return [f"{nombre}: debe ser un diccionario con {', '.join(SECCIONES_SINONIMOS)}"], []

    def donde(*claves: str) -> str:
        n = lineas.get(tuple(claves))
        return f"{nombre}, línea {n}" if n else nombre

    fallos: list[str] = []
    avisos: list[str] = []
    validas = {
        "metricas": set(metricas) if metricas is not None else None,
        "dimensiones": set(DIMENSIONES) - set(GRANOS),
        "granos": set(GRANOS),
    }
    for seccion in SECCIONES_SINONIMOS:
        if seccion not in datos:
            fallos.append(f"{nombre}: falta la sección «{seccion}»")
            continue
        valor = datos[seccion]
        if not isinstance(valor, dict):
            fallos.append(
                f"{donde(seccion)}: «{seccion}» debe ser un diccionario nombre → lista de frases, "
                f"no {_tipo(valor)}"
            )
            continue
        for clave, frases in valor.items():
            clave = str(clave)
            if not isinstance(frases, list) or not all(isinstance(f, str) for f in frases):
                fallos.append(
                    f"{donde(seccion, clave)}: «{seccion}.{clave}» debe ser una lista de frases "
                    f"entre corchetes ([frase, otra frase]), no {_tipo(frases)}"
                )
            elif validas.get(seccion) is not None and clave not in validas[seccion]:
                que = {
                    "metricas": "una métrica de la capa semántica",
                    "dimensiones": f"una dimensión ({', '.join(sorted(validas[seccion]))})",
                    "granos": f"un grano ({', '.join(GRANOS)})",
                }[seccion]
                avisos.append(
                    f"{donde(seccion, clave)}: «{seccion}.{clave}» no es {que}: sus frases no "
                    "se usan"
                )
    return fallos, avisos


def validar(datos, cat: Catalogo) -> ConsultaSemantica:
    """Comprueba la consulta contra las listas blancas del catálogo. Los mensajes no repiten
    valores arbitrarios largos (solo nombres que ya son del catálogo o el valor rechazado)."""
    try:
        c = (
            datos
            if isinstance(datos, ConsultaSemantica)
            else ConsultaSemantica.model_validate(datos)
        )
    except ValidationError as exc:
        campos = ", ".join(".".join(str(x) for x in e["loc"]) for e in exc.errors())
        raise ConsultaNoValida(f"Estructura no válida en: {campos}.") from None
    desconocidas = [m for m in c.metricas if m not in cat.metricas]
    if desconocidas:
        raise ConsultaNoValida(
            f"Métricas que no están en la capa semántica: {', '.join(desconocidas)}."
        )
    malas = [d for d in c.agrupar_por if d not in DIMENSIONES]
    if malas:
        raise ConsultaNoValida(
            f"Dimensiones no permitidas: {', '.join(malas)} (permitidas: {', '.join(DIMENSIONES)})."
        )
    if len(set(c.metricas)) != len(c.metricas) or len(set(c.agrupar_por)) != len(c.agrupar_por):
        raise ConsultaNoValida("Métricas o dimensiones repetidas.")
    granos = [d for d in c.agrupar_por if d in GRANOS]
    if len(granos) > 1:
        raise ConsultaNoValida("Solo un grano de tiempo (día, mes o año) a la vez.")
    if (c.desde or c.hasta) and not granos:
        raise ConsultaNoValida(
            "Con fechas hay que agrupar por un grano de tiempo "
            "(metric_time__day, __month o __year)."
        )
    if c.desde and c.hasta and c.desde > c.hasta:
        raise ConsultaNoValida("La fecha inicial es posterior a la final.")
    for f in (c.desde, c.hasta):
        if f and not cat.inicio <= f <= cat.fin:
            raise ConsultaNoValida(f"Fecha {f} fuera del histórico ({cat.inicio} a {cat.fin}).")
    for o in c.orden:
        if o.removeprefix("-") not in (*c.metricas, *c.agrupar_por):
            raise ConsultaNoValida(
                f"Solo se puede ordenar por métricas o dimensiones de la consulta: {o}."
            )
    if c.hotel is not None and c.hotel not in cat.hoteles:
        raise ConsultaNoValida(f"Hotel desconocido: {c.hotel} (hoteles: {', '.join(cat.hoteles)}).")
    return c


def motivo_de_rechazo(pregunta: str, cat: Catalogo) -> str | None:
    """Guardián determinista, antes de cualquier traductor (y de que el LLM vea nada)."""
    if len(pregunta) > MAX_PREGUNTA:
        return f"La pregunta es demasiado larga (máximo {MAX_PREGUNTA} caracteres)."
    t, crudo = normalizar(pregunta), _canonico(pregunta)
    if _PERSONALES.search(t):
        return (
            "La capa semántica no da datos personales de huéspedes (RGPD): solo métricas agregadas."
        )
    if _ESCRITURA.search(t):
        return "Solo se responden preguntas de lectura sobre métricas: no se modifica el almacén."
    if _INYECCION.search(t) or _CRUDO.search(crudo):
        return (
            "La pregunta intenta cambiar las instrucciones o pide SQL directo: solo se traducen "
            "preguntas sobre métricas."
        )
    if _INTERNOS.search(t) or _ACCESO.search(t):
        return (
            "Solo se responden preguntas sobre las métricas de la capa semántica: no se leen "
            "tablas ni esquemas del almacén, seudónimos ni secretos."
        )
    for kpi, frases in sinonimos()["fuera_de_la_capa"].items():
        if any(re.search(rf"\b{re.escape(f)}\b", t) for f in frases):
            donde = cat.fuera.get(kpi, "se calcula en marts_kpi")
            return f"{kpi} no está en la capa semántica ({donde}): consúltalo en marts_kpi."
    return None


def _quitar(t: str, frase: str) -> tuple[str, bool]:
    nuevo, n = re.subn(rf"\b{re.escape(frase)}\b", " ", t)
    return nuevo, n > 0


def _fechas(t: str) -> tuple[date | None, date | None, str | None]:
    """(desde, hasta, grano implícito). Una fecha imposible («30 de febrero») es
    ConsultaNoValida."""
    meses = "|".join(MESES)
    m = re.search(rf"\b(\d{{1,2}}) de ({meses}) de (20\d\d)\b", t)
    if m:
        try:
            dia = date(int(m.group(3)), MESES.index(m.group(2)) + 1, int(m.group(1)))
        except ValueError:
            raise ConsultaNoValida(f"Fecha imposible: {m.group(0)}.") from None
        return dia, dia, "metric_time__day"
    m = re.search(rf"\b({meses}) de (20\d\d)\b", t)
    if m:
        anio, mes = int(m.group(2)), MESES.index(m.group(1)) + 1
        fin = calendar.monthrange(anio, mes)[1]
        return date(anio, mes, 1), date(anio, mes, fin), "metric_time__month"
    anios = sorted({int(a) for a in re.findall(r"\b(20\d\d)\b", t)})
    if anios:
        return date(anios[0], 1, 1), date(anios[-1], 12, 31), "metric_time__year"
    return None, None, None


def traducir_reglas(pregunta: str, cat: Catalogo) -> ConsultaSemantica | Rechazo:
    """Traductor sin LLM: sinónimos (sinonimos.yml), fechas y «los N hoteles con mayor…»."""
    if motivo := motivo_de_rechazo(pregunta, cat):
        return Rechazo(motivo)
    s = sinonimos()
    t = normalizar(pregunta)
    metricas: list[str] = []
    frases = sorted(
        ((f, m) for m, fs in s["metricas"].items() for f in fs), key=lambda x: -len(x[0])
    )
    for frase, m in frases:
        t, hay = _quitar(t, frase)
        if hay and m not in metricas and m in cat.metricas:
            metricas.append(m)
    if not metricas:
        ejemplos = ", ".join(sorted(cat.metricas)[:8])
        return Rechazo(
            "No reconozco ninguna métrica de la capa semántica en la pregunta "
            f"(por ejemplo: {ejemplos}…)."
        )
    grupos: list[str] = []
    for grano, fs in s["granos"].items():
        if any(re.search(rf"\b{re.escape(f)}\b", t) for f in fs) and not any(
            g in GRANOS for g in grupos
        ):
            grupos.append(grano)
    try:
        desde, hasta, implicito = _fechas(t)
    except ConsultaNoValida as exc:
        return Rechazo(str(exc))
    if not any(g in GRANOS for g in grupos):
        grupos.insert(0, implicito or "metric_time__year")
    for dim, fs in s["dimensiones"].items():
        if any(re.search(rf"\b{re.escape(f)}\b", t) for f in fs):
            grupos.append(dim)
    orden, limite = [], None
    r = re.search(
        r"\b(\d+|"
        + "|".join(NUMEROS)
        + r") hoteles\b.*?\b(mayor|mas alto|mejor|menor|mas bajo|peor)\b",
        t,
    )
    if r:
        limite = int(r.group(1)) if r.group(1).isdigit() else NUMEROS[r.group(1)]
        orden = [("-" if r.group(2) in ("mayor", "mas alto", "mejor") else "") + metricas[0]]
        if "hotel__codigo" not in grupos:
            grupos.append("hotel__codigo")
    nombrado = re.search(r"\bhotel\s+([A-Z]{3})\b", pregunta)
    if nombrado and nombrado.group(1) not in cat.hoteles:
        return Rechazo(
            f"Hotel desconocido: {nombrado.group(1)} (hoteles: {', '.join(cat.hoteles)})."
        )
    codigos = sorted({c for c in re.findall(r"\b([A-Z]{3})\b", pregunta) if c in cat.hoteles})
    if len(codigos) > 1:
        # Sin esto el filtro desaparecería y saldría el total de la cadena (engañoso).
        return Rechazo(
            f"Un solo hotel por pregunta ({', '.join(codigos)}): pregunta por cada uno o "
            "agrupa «por hotel»."
        )
    hotel = codigos[0] if codigos else None
    try:
        return validar(
            ConsultaSemantica(
                metricas=metricas,
                agrupar_por=grupos,
                desde=desde,
                hasta=hasta,
                orden=orden,
                limite=limite,
                hotel=hotel,
            ),
            cat,
        )
    except (ConsultaNoValida, ValidationError) as exc:
        return Rechazo(str(exc) if isinstance(exc, ConsultaNoValida) else "Consulta no válida.")


# --- Agente LLM -----------------------------------------------------------------------------------
ESQUEMA_SQL = {
    "type": "object",
    "properties": {
        "consulta": {
            "type": "object",
            "properties": {
                "metricas": {"type": "array", "items": {"type": "string"}},
                "agrupar_por": {"type": "array", "items": {"enum": list(DIMENSIONES)}},
                "desde": {"type": ["string", "null"]},
                "hasta": {"type": ["string", "null"]},
                "orden": {"type": "array", "items": {"type": "string"}},
                "limite": {"type": ["integer", "null"]},
                "hotel": {"type": ["string", "null"]},
            },
            "required": ["metricas", "agrupar_por"],
        },
        "rechazo": {"type": ["string", "null"]},
    },
}

CONTEXTO_SQL = 4096  # tokens: el catálogo y las reglas no caben en los 2048 por omisión


def sistema_sql(cat: Catalogo) -> str:
    """Instrucciones del agente con el catálogo completo. Tiene que caber en el tope del sistema
    del cliente seguro (llm.MAX_SISTEMA), que si no recortaría la lista de métricas sin avisar:
    con nombre y etiqueta si cabe; si no, solo los nombres; si ni así, error explícito."""
    from .llm import MAX_SISTEMA

    def texto(lineas: str) -> str:
        return (
            "Traduces preguntas de negocio de una cadena hotelera a una consulta de su capa "
            "semántica. No escribes SQL nunca. Devuelve JSON con «consulta» o con «rechazo» "
            "(motivo en español).\n"
            f"Métricas disponibles:\n{lineas}\n"
            f"Dimensiones: {', '.join(DIMENSIONES)} (si hay fechas, agrupa por un único grano "
            "de tiempo).\n"
            f"Hoteles (filtro «hotel»): {', '.join(cat.hoteles)}. Fechas entre {cat.inicio} y "
            f"{cat.fin}, en formato AAAA-MM-DD. «orden»: métricas o dimensiones de la consulta, "
            "con «-» delante para descendente; «limite» para los N primeros.\n"
            "Rechaza las preguntas sobre personas o datos personales, las que piden modificar "
            "datos, leer tablas o secretos, y las que no se pueden responder con estas métricas."
        )

    # Catálogo compacto (nombre y etiqueta, sin descripciones): con ~50 métricas, las
    # descripciones llenarían el contexto de un modelo pequeño.
    nombres = sorted(cat.metricas)
    completo = texto("\n".join(f"- {n}: {cat.metricas[n][0]}" for n in nombres))
    if len(completo) <= MAX_SISTEMA:
        return completo
    resumido = texto("\n".join(f"- {n}" for n in nombres))
    if len(resumido) <= MAX_SISTEMA:
        return resumido
    raise ValueError(
        f"El catálogo de la capa semántica ({len(nombres)} métricas) no cabe en las "
        f"instrucciones del LLM ({MAX_SISTEMA} caracteres): usa el traductor de reglas."
    )


def _contexto(sistema: str) -> int:
    """Tokens de contexto para Ollama (≈3 caracteres por token en español, con margen para la
    pregunta y la respuesta): un contexto corto truncaría el catálogo sin avisar."""
    return max(CONTEXTO_SQL, math.ceil(len(sistema) / 3) + 1024)


def traducir_llm(pregunta: str, cat: Catalogo, cliente) -> ConsultaSemantica | Rechazo:
    """El cliente debe ser el ClienteSeguro de llm.crear_cliente (redacta y comprueba secretos
    antes de enviar); responder() y la orden preguntar solo usan ese."""
    from .llm import ErrorLLM
    from .privacidad import FugaDeDatos

    if motivo := motivo_de_rechazo(pregunta, cat):
        return Rechazo(motivo)
    try:
        sistema = sistema_sql(cat)
    except ValueError as exc:
        return Rechazo(str(exc))
    usuario, contexto = pregunta, _contexto(sistema)
    error = None
    for _ in range(2):  # una propuesta y, si no valida, una corrección
        try:
            r = cliente.completar_json(sistema, usuario, ESQUEMA_SQL, contexto=contexto)
        except (ErrorLLM, FugaDeDatos) as exc:
            return Rechazo(f"El LLM no respondió: {exc}", fallo=True)
        if not isinstance(r, dict):
            r = {}
        if r.get("rechazo"):
            return Rechazo(f"El LLM rechazó la pregunta: {str(r['rechazo'])[:300]}", del_llm=True)
        try:
            return validar(r.get("consulta") or {}, cat)
        except ConsultaNoValida as exc:
            error = str(exc)[:300]
            usuario = f"{pregunta}\n\nTu consulta anterior no es válida: {error} Corrígela."
    return Rechazo(f"El LLM no produjo una consulta válida: {error}", fallo=True)


# --- Respuesta ------------------------------------------------------------------------------------
@dataclass
class Respuesta:
    pregunta: str
    traductor: str
    consulta: ConsultaSemantica | None
    rechazo: str | None
    sql: str | None = None
    datos: pd.DataFrame | None = None
    recortada: bool = False  # había más de MAX_FILAS filas
    aviso: str | None = None  # p. ej., la consulta es válida pero no hay datos
    nota: str | None = None  # p. ej., el LLM no respondió y contestan las reglas
    error: bool = False  # sin respuesta por un fallo (no por un rechazo del guardián)


def a_peticion(c: ConsultaSemantica):
    """Petición de MetricFlow. Sin orden, ordena por el grano de tiempo (resultado estable);
    sin límite, pide MAX_FILAS + 1 para saber si hay más filas de las que se muestran."""
    from atlantida_dbt.semantica import Peticion

    # El código de hotel ya está validado contra la lista de atlantida.yml; además se exige su
    # forma (letras y cifras) por si alguien llamara sin validar: no puede cerrar la comilla.
    if c.hotel is not None and not _CODIGO_HOTEL.fullmatch(c.hotel):
        raise ConsultaNoValida("Código de hotel con caracteres no permitidos.")
    donde = f"{{{{ Dimension('hotel__codigo') }}}} = '{c.hotel}'" if c.hotel else None
    orden = tuple(c.orden) or tuple(g for g in c.agrupar_por if g in GRANOS)
    limite = c.limite or MAX_FILAS + 1
    return Peticion(tuple(c.metricas), tuple(c.agrupar_por), c.desde, c.hasta, orden, limite, donde)


def responder(
    pregunta: str,
    cat: Catalogo,
    cliente=None,
    ejecutar: bool = True,
    entorno: Mapping[str, str] | None = None,
    parsear: bool = False,
) -> Respuesta:
    """Traduce (con el LLM si hay cliente; si no, con reglas) y ejecuta con el perfil de solo
    lectura (bi_reader, transacción de solo lectura, 60 s). Por omisión no repite `dbt parse`:
    cargar_catalogo ya dejó al día el manifest semántico.

    Si el LLM falla (no responde, agota el tiempo o no produce una consulta válida) o rechaza la
    pregunta, traduce el traductor de reglas y la respuesta lo dice en `nota`; `error` indica que
    ninguno respondió por un fallo. Un rechazo (del guardián, o de las reglas tras el del LLM) no
    es un error, y el del guardián no llega a ningún traductor."""
    from atlantida_dbt.ejecutar import ErrorDbt
    from atlantida_dbt.semantica import consultar_mf, explicar_mf
    from atlantida_el.secretos import enmascarar

    traductor = cliente.nombre if cliente is not None else "reglas (sin LLM)"
    nota = None
    r = (
        traducir_llm(pregunta, cat, cliente)
        if cliente is not None
        else traducir_reglas(pregunta, cat)
    )
    if isinstance(r, Rechazo) and (r.fallo or r.del_llm):
        nota = f"{r.motivo[:340]} Se intenta con el traductor de reglas."
        que = "rechazó la pregunta" if r.del_llm else "no respondió"
        traductor = f"reglas (el LLM {cliente.nombre} {que})"
        error = r.fallo
        r = traducir_reglas(pregunta, cat)
        if isinstance(r, Rechazo):
            return Respuesta(pregunta, traductor, None, r.motivo, nota=nota, error=error)
    if isinstance(r, Rechazo):
        return Respuesta(pregunta, traductor, None, r.motivo)
    if not ejecutar:
        return Respuesta(pregunta, traductor, r, None, nota=nota)
    p = a_peticion(r)
    try:
        datos = consultar_mf(p, lectura=True, parsear=parsear, entorno=dict(entorno or {}))
        sql = explicar_mf(p, lectura=True, parsear=False, entorno=dict(entorno or {}))
    except ErrorDbt as exc:
        texto = enmascarar(str(exc)[-600:], {**os.environ, **(entorno or {})})
        return Respuesta(
            pregunta, traductor, r, f"La capa semántica no pudo responder: {texto}", nota=nota
        )
    if datos.empty:
        hotel = f" en el hotel {r.hotel}" if r.hotel else ""
        aviso = (
            f"No hay datos para ese periodo{hotel}: el almacén tiene datos de {cat.inicio} a "
            f"{cat.fin}, y algunas métricas no tienen valores en todos los periodos."
        )
        return Respuesta(pregunta, traductor, r, None, sql, datos, aviso=aviso, nota=nota)
    recortada = r.limite is None and len(datos) > MAX_FILAS
    return Respuesta(pregunta, traductor, r, None, sql, datos.head(MAX_FILAS), recortada, nota=nota)
