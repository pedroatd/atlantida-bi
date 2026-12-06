"""Asset checks del gobierno (capa gobierno, laboratorio L6): el esquema de las cargas del PMS
frente a su contrato (esquema.py) y los datos personales en los marts (privacidad.py). Aquí solo
se lee la base y se publica en Dagster: las reglas están en esas dos piezas.

- esquema_cargas_pms: un check «esquema» por tabla de raw_pms. Lee information_schema.columns
  con el rol loader y el contrato de platform/definicion/contrato_pms.yml.
- sin_datos_personales: un check por mart (esquemas marts_*), con cada columna entera o, si el
  mart pasa de MUESTRA filas, con una muestra aleatoria.
  Lee como bi_reader, el rol de los consumidores, y no depende del asset gobierno: se evalúa
  aunque falle la publicación de meta, que queda fuera porque la escribe el propio gobierno.
- minimizacion: un check por mart, con la misma muestra. Avisa (WARN) si una columna guarda
  seudónimos (64 hexadecimales) sin un motivo en seudonimos_permitidos de privacidad.yml: un
  seudónimo no es un dato en claro, pero un mart solo debería guardarlo si hace falta. El aviso
  nombra la tabla y las columnas, nunca un valor. No usa ninguna pieza del alumnado.

Una pieza sin completar da un aviso «sin completar: completa …», sin traza: la corrida sigue.

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones de los checks."""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import unquote, urlsplit

import dagster as dg
import psycopg
import yaml
from atlantida_def import cargar_contrato
from psycopg import sql

from . import esquema, privacidad
from .assets_cargas import TABLAS_PMS
from .assets_gobierno import _MARTS
from .contratos import _ruta
from .recursos import Cargas, fallo, sin_secretos

MUESTRA = 2000  # filas: hasta aquí se lee la tabla entera; con más, MUESTRA al azar
LARGO_MAXIMO = 1024  # caracteres de cada valor de la muestra: acota el tiempo de la revisión
_SEVERIDAD = {"ERROR": dg.AssetCheckSeverity.ERROR, "WARN": dg.AssetCheckSeverity.WARN}
# Un seudónimo, como los de la macro seudonimo de dbt: 64 hexadecimales en minúsculas. Propio de
# este módulo (no se importa de la pieza privacidad.py).
_HEX64 = re.compile(r"[0-9a-f]{64}")
MINIMIZACION = "minimizacion"


@dataclass(frozen=True)
class Privacidad:
    personales: frozenset[str]
    texto_libre: bool
    esquemas: tuple[str, ...] = ("marts_*",)
    # «esquema.tabla.columna» → motivo por el que ese mart guarda un seudónimo (minimizacion).
    seudonimos_permitidos: Mapping[str, str] = field(default_factory=dict)
    # Si seudonimos_permitidos está mal escrito: la línea que lo dice. No tumba la ubicación de
    # código de Dagster ni sin_datos_personales: minimizacion la da como aviso en cada mart.
    error_seudonimos: str | None = None


def cargar_privacidad(ruta: Path | None = None) -> Privacidad:
    ruta = ruta or _ruta("privacidad.yml")
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    if not isinstance(datos.get("texto_libre"), bool):
        raise ValueError(f"{ruta.name}: «texto_libre» debe ser true o false")
    personales = datos.get("personales")
    if not isinstance(personales, list) or not all(isinstance(c, str) for c in personales):
        raise ValueError(f"{ruta.name}: «personales» debe ser una lista de nombres de columna")
    esquemas = tuple(datos.get("esquemas") or ("marts_*",))
    if any(fnmatch("meta", e) or not str(e).startswith("marts_") for e in esquemas):
        raise ValueError(
            f"{ruta.name}: «esquemas» solo admite esquemas de marts (marts_…), nunca meta"
        )
    permitidos = datos.get("seudonimos_permitidos") or {}
    error = None
    if not isinstance(permitidos, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in permitidos.items()
    ):
        error = (
            f"corrige «seudonimos_permitidos» en {ruta.name}: debe ser un mapa "
            "«esquema.tabla.columna: motivo», con un motivo no vacío"
        )
        permitidos = {}
    return Privacidad(
        frozenset(c.lower() for c in personales), datos["texto_libre"], esquemas, permitidos, error
    )


def _sin_completar(exc: NotImplementedError) -> str:
    return f"sin completar: {exc}".splitlines()[0]


def _aviso_sin_completar(
    clave: dg.AssetKey, nombre: str, exc: NotImplementedError
) -> dg.AssetCheckResult:
    return dg.AssetCheckResult(
        asset_key=clave,
        check_name=nombre,
        passed=False,
        severity=dg.AssetCheckSeverity.WARN,
        description=_sin_completar(exc),
    )


# --- esquema ------------------------------------------------------------------------------------


def _resultado_esquema(
    clave: dg.AssetKey, r: esquema.ResultadoEsquema, secretos: Mapping[str, str] | None = None
) -> dg.AssetCheckResult:
    return dg.AssetCheckResult(
        asset_key=clave,
        check_name="esquema",
        passed=r.correcto,
        severity=_SEVERIDAD.get(r.severidad or "WARN", dg.AssetCheckSeverity.WARN),
        description=sin_secretos(r.descripcion, secretos),
        metadata={"faltan": ", ".join(r.faltan), "sobran": ", ".join(r.sobran)},
    )


def _resultados_esquema(
    observadas: Mapping[str, Sequence[str] | None],
    contrato: Mapping[str, Sequence[str]],
    secretos: Mapping[str, str] | None = None,
) -> Iterator[dg.AssetCheckResult]:
    """observadas: tabla → sus columnas en raw_pms (None si no existe)."""
    for tabla, columnas in observadas.items():
        clave = dg.AssetKey(["raw_pms", tabla])
        try:
            r = esquema.comparar_esquema(f"raw_pms.{tabla}", contrato[tabla], columnas)
        except NotImplementedError as exc:
            yield _aviso_sin_completar(clave, "esquema", exc)
            continue
        yield _resultado_esquema(clave, r, secretos)


def leer_columnas(url: str, esquema_bd: str, tablas: Iterable[str]) -> dict[str, list[str] | None]:
    """Las columnas de cada tabla del esquema, en su orden; None si la tabla no existe."""
    with psycopg.connect(url, autocommit=True) as c:
        filas = c.execute(
            "select table_name, column_name from information_schema.columns "
            "where table_schema = %s order by table_name, ordinal_position",
            (esquema_bd,),
        ).fetchall()
    columnas: dict[str, list[str]] = {}
    for tabla, columna in filas:
        columnas.setdefault(tabla, []).append(columna)
    return {t: columnas.get(t) for t in tablas}


@dg.multi_asset_check(
    name="esquema_cargas_pms",
    specs=[
        dg.AssetCheckSpec(
            "esquema",
            asset=["raw_pms", t],
            description=(
                "Las columnas de la tabla cargada frente al contrato de la fuente "
                "(contrato_pms.yml): si falta una, ERROR; si sobra, aviso. Las técnicas de la "
                "carga (_…) no cuentan."
            ),
        )
        for t in TABLAS_PMS
    ],
    can_subset=True,
    description="Esquema de cada tabla del PMS cargada frente a su contrato (capa gobierno, L6).",
)
def esquema_cargas_pms(context: dg.AssetCheckExecutionContext, cargas: dg.ResourceParam[Cargas]):
    tablas = [
        t
        for t in TABLAS_PMS
        if dg.AssetCheckKey(dg.AssetKey(["raw_pms", t]), "esquema")
        in context.selected_asset_check_keys
    ]
    try:
        observadas = leer_columnas(cargas.config.url_dwh, "raw_pms", tablas)
    except Exception as exc:  # incluye psycopg: ningún mensaje sin enmascarar
        raise fallo(exc, cargas.secretos()) from None
    yield from _resultados_esquema(observadas, cargar_contrato(), cargas.secretos())


# --- privacidad ---------------------------------------------------------------------------------


def _resultado_privacidad(
    clave: dg.AssetKey,
    columnas: Mapping[str, tuple[str, int | None]],
    muestras: Mapping[str, Sequence[str]],
    config: Privacidad,
    secretos: Mapping[str, str] | None = None,
    filas: int | None = None,
    leidas: int | None = None,
) -> dg.AssetCheckResult:
    """filas: las de la tabla (la población); leidas: las de la muestra. Cada columna se revisa
    en sus valores no nulos de esas filas (la descripción dice cuántos)."""
    try:
        r = privacidad.evaluar_privacidad(
            ".".join(clave.path), columnas, muestras, config.personales, config.texto_libre
        )
    except NotImplementedError as exc:
        return _aviso_sin_completar(clave, privacidad.NOMBRE, exc)
    metadatos = dict(r.metadatos)
    descripcion = r.descripcion
    if filas is not None:
        metadatos.update(filas=filas, muestra=filas if leidas is None else leidas)
        if leidas is not None and leidas < filas:
            descripcion += f" (muestra: {leidas} filas al azar de {filas})"
    return dg.AssetCheckResult(
        asset_key=clave,
        check_name=privacidad.NOMBRE,
        passed=r.correcto,
        severity=dg.AssetCheckSeverity.WARN,
        description=sin_secretos(descripcion, secretos),
        metadata=metadatos,
    )


def _consulta_muestra(
    esquema_bd: str, tabla: str, columnas: Sequence[str], filas: int
) -> sql.Composed:
    """Las columnas, cortadas a LARGO_MAXIMO, de las filas de la muestra, en una sola consulta
    por mart: todas si la tabla tiene hasta MUESTRA filas; si tiene más, MUESTRA al azar (una
    sola ordenación, no una por columna). Sin orden, la base devolvería casi siempre las primeras
    del montón, las más antiguas, y una fuga de las filas nuevas no se vería nunca."""
    consulta = sql.SQL("select {cs} from {t}").format(
        cs=sql.SQL(", ").join(
            sql.SQL("left({}::text, {})").format(sql.Identifier(c), sql.Literal(LARGO_MAXIMO))
            for c in columnas
        ),
        t=sql.Identifier(esquema_bd, tabla),
    )
    if filas <= MUESTRA:
        return consulta
    return sql.SQL("{} order by random() limit {}").format(consulta, sql.Literal(MUESTRA))


def _resultado_simple(
    clave: dg.AssetKey, passed: bool, descripcion: str, nombre: str = privacidad.NOMBRE
) -> dg.AssetCheckResult:
    return dg.AssetCheckResult(
        asset_key=clave,
        check_name=nombre,
        passed=passed,
        severity=dg.AssetCheckSeverity.WARN,
        description=descripcion,
    )


@dataclass(frozen=True)
class _Lectura:
    """Lo leído de un mart: sus columnas (nombre → tipo y longitud), la muestra de cada columna
    revisada (sus valores no nulos), las filas de la tabla y las de la muestra."""

    columnas: dict[str, tuple[str, int | None]]
    muestras: dict[str, list[str]]
    filas: int
    leidas: int


def _secretos_lector(cargas: Cargas) -> dict[str, str]:
    """Los secretos de la configuración más la clave de bi_reader (puede no venir del entorno)."""
    clave = unquote(urlsplit(cargas.url_lector).password or "")
    return {**cargas.secretos(), **({"BI_READER_PASSWORD": clave} if clave else {})}


def _muestras(
    c: psycopg.Connection, clave: dg.AssetKey, config: Privacidad
) -> _Lectura | tuple[bool, str]:
    """Una muestra de cada columna de texto (y de cada columna con nombre de dato personal) del
    mart, por la conexión de bi_reader. Si no se puede revisar, (passed, descripción): sin
    construir no incumple nada; ilegible para bi_reader, sí."""
    esquema_bd, tabla = clave.path[0], clave.path[-1]
    rel = f"{esquema_bd}.{tabla}"
    existe, legible = c.execute(
        "select r is not null, r is not null and has_table_privilege(r, 'select') "
        "from (select to_regclass(format('%%I.%%I', %s::text, %s::text)) as r) x",
        (esquema_bd, tabla),
    ).fetchone()
    if not existe:
        return True, f"{rel}: sin construir; nada que revisar."
    if not legible:
        return (
            False,
            f"{rel}: bi_reader no puede leerla, así que no se ha revisado "
            "(¿falta el grant select a bi_reader?).",
        )
    columnas = {
        nombre: (tipo, longitud)
        for nombre, tipo, longitud in c.execute(
            "select column_name, data_type, character_maximum_length "
            "from information_schema.columns "
            "where table_schema = %s and table_name = %s order by ordinal_position",
            (esquema_bd, tabla),
        ).fetchall()
    }
    # Alcance: las columnas de texto (TIPOS_TEXTO) y las que tienen nombre de dato personal, de
    # cualquier tipo. json, jsonb, arrays y tipos propios (citext…) no se muestrean: los marts de
    # dbt no los usan.
    (filas,) = c.execute(
        sql.SQL("select count(*) from {}").format(sql.Identifier(esquema_bd, tabla))
    ).fetchone()
    revisar = [
        nombre
        for nombre, (tipo, _) in columnas.items()
        if tipo in privacidad.TIPOS_TEXTO or nombre.lower() in config.personales
    ]
    leidas = filas
    muestras: dict[str, list[str]] = {nombre: [] for nombre in revisar}
    if revisar:
        filas_muestra = c.execute(_consulta_muestra(esquema_bd, tabla, revisar, filas)).fetchall()
        leidas = len(filas_muestra)
        for fila in filas_muestra:
            for nombre, valor in zip(revisar, fila, strict=True):
                if valor is not None:
                    muestras[nombre].append(valor)
    return _Lectura(columnas, muestras, filas, leidas)


def _evaluar_marts(
    cargas: Cargas,
    claves: Sequence[dg.AssetKey],
    config: Privacidad,
    nombre: str,
    resultado: Callable[[dg.AssetKey, _Lectura], dg.AssetCheckResult],
) -> Iterator[dg.AssetCheckResult]:
    """Lee la muestra de cada mart como bi_reader y la evalúa con «resultado»."""
    resultados = []
    try:
        with psycopg.connect(cargas.url_lector, autocommit=True) as c:
            for clave in claves:
                lectura = _muestras(c, clave, config)
                if isinstance(lectura, tuple):
                    resultados.append(_resultado_simple(clave, *lectura, nombre))
                else:
                    resultados.append(resultado(clave, lectura))
    except Exception as exc:  # incluye psycopg: ningún mensaje sin enmascarar
        raise fallo(exc, _secretos_lector(cargas)) from None
    yield from resultados


def _evaluar_privacidad(
    cargas: Cargas, claves: Sequence[dg.AssetKey], config: Privacidad
) -> Iterator[dg.AssetCheckResult]:
    """sin_datos_personales sobre la muestra de cada mart, leída como bi_reader."""
    secretos = _secretos_lector(cargas)
    yield from _evaluar_marts(
        cargas,
        claves,
        config,
        privacidad.NOMBRE,
        lambda clave, x: _resultado_privacidad(
            clave, x.columnas, x.muestras, config, secretos, x.filas, x.leidas
        ),
    )


# --- minimización -------------------------------------------------------------------------------


def seudonimos_sin_permiso(
    tabla: str, muestras: Mapping[str, Sequence[str]], permitidos: Mapping[str, str]
) -> list[str]:
    """Las columnas de la muestra de «tabla» (esquema.tabla) cuyos valores no nulos son todos
    seudónimos (64 hexadecimales en minúsculas) y que no están en «permitidos»
    («esquema.tabla.columna» → motivo). Una columna sin valores no cuenta."""
    return [
        columna
        for columna, valores in muestras.items()
        if valores
        and all(_HEX64.fullmatch(v) for v in valores)
        and f"{tabla}.{columna}" not in permitidos
    ]


def _resultado_minimizacion(
    clave: dg.AssetKey, muestras: Mapping[str, Sequence[str]], config: Privacidad
) -> dg.AssetCheckResult:
    """WARN si alguna columna guarda seudónimos sin motivo. La descripción nombra la tabla y las
    columnas: ni valores de la muestra ni cifras."""
    rel = ".".join(clave.path)
    columnas = seudonimos_sin_permiso(rel, muestras, config.seudonimos_permitidos)
    if columnas:
        descripcion = (
            f"AVISO minimización en {rel}: {', '.join(columnas)} guardan seudónimos sin motivo "
            "en seudonimos_permitidos de privacidad.yml (¿hace falta el seudónimo en un mart?)"
        )
    else:
        descripcion = f"{rel}: sin seudónimos fuera de seudonimos_permitidos."
    return dg.AssetCheckResult(
        asset_key=clave,
        check_name=MINIMIZACION,
        passed=not columnas,
        severity=dg.AssetCheckSeverity.WARN,
        description=descripcion,
    )


def _evaluar_minimizacion(
    cargas: Cargas, claves: Sequence[dg.AssetKey], config: Privacidad
) -> Iterator[dg.AssetCheckResult]:
    """minimizacion sobre la muestra de cada mart, leída como bi_reader. Con
    seudonimos_permitidos mal escrito, un aviso por mart sin leer la base."""
    if config.error_seudonimos:
        for clave in claves:
            yield dg.AssetCheckResult(
                asset_key=clave,
                check_name=MINIMIZACION,
                passed=False,
                severity=dg.AssetCheckSeverity.WARN,
                description=f"AVISO minimización en {'.'.join(clave.path)}: "
                f"{config.error_seudonimos}.",
            )
        return
    yield from _evaluar_marts(
        cargas,
        claves,
        config,
        MINIMIZACION,
        lambda clave, x: _resultado_minimizacion(clave, x.muestras, config),
    )


def _marts_revisados(config: Privacidad) -> list[dg.AssetKey]:
    return [k for k in _MARTS if any(fnmatch(k.path[0], e) for e in config.esquemas)]


@dg.multi_asset_check(
    name="sin_datos_personales",
    specs=[
        dg.AssetCheckSpec(
            privacidad.NOMBRE,
            asset=k,
            description=(
                "Ningún dato personal en claro en una muestra del mart, leída como bi_reader: "
                "las columnas con nombre de dato personal (privacidad.yml) solo guardan "
                "seudónimos, y ningún texto corto tiene forma de correo o de teléfono."
            ),
        )
        for k in _marts_revisados(cargar_privacidad())
    ],
    can_subset=True,
    description=(
        "Datos personales en los marts (capa gobierno, L6): seudonimización y minimización."
    ),
)
def sin_datos_personales(context: dg.AssetCheckExecutionContext, cargas: dg.ResourceParam[Cargas]):
    claves = [c.asset_key for c in context.selected_asset_check_keys]
    yield from _evaluar_privacidad(
        cargas, sorted(claves, key=lambda k: k.path), cargar_privacidad()
    )


@dg.multi_asset_check(
    name=MINIMIZACION,
    specs=[
        dg.AssetCheckSpec(
            MINIMIZACION,
            asset=k,
            description=(
                "Minimización: ninguna columna del mart guarda seudónimos sin un motivo en "
                "seudonimos_permitidos de privacidad.yml."
            ),
        )
        for k in _marts_revisados(cargar_privacidad())
    ],
    can_subset=True,
    description=(
        "Minimización en los marts (capa gobierno, L6): seudónimos solo donde hacen falta (aviso)."
    ),
)
def minimizacion(context: dg.AssetCheckExecutionContext, cargas: dg.ResourceParam[Cargas]):
    claves = [c.asset_key for c in context.selected_asset_check_keys]
    yield from _evaluar_minimizacion(
        cargas, sorted(claves, key=lambda k: k.path), cargar_privacidad()
    )


CHECKS_GOBIERNO = [esquema_cargas_pms, sin_datos_personales, minimizacion]
