"""Perfilador de datos (laboratorio L1): qué hay en cada tabla antes de decidir nada.

Por tabla da el recuento exacto de filas, las candidatas a clave y, por columna, el tipo, los
nulos, los valores distintos, el mínimo, el máximo y los valores más frecuentes. Las columnas
técnicas de la carga (`_dlt_*`, `_airbyte_*`, `_loaded_at`, `_origen` y `_fila`) se marcan como
técnicas y no entran en la búsqueda de claves. Lee:

- los CSV de una carpeta (`--datos`), detectando el BOM, el separador («,», «;», tabulador o
  «|») y la codificación (UTF-8 o, si no lo es, cp1252);
- la base de tu proyecto del L3 (`--l3-kit`: su `.env`), `proyecto_origen` y `proyecto.raw`;
- o el almacén de la plataforma del curso (`--plataforma`: el `platform/.env` de tu clon).

Uso (lo hacen `make perfil` y `make perfil-atlantida`):

    python perfilar.py [--datos DIR] [--l3-kit DIR] [--muestra PCT] [--personales a,b.c]
                       --salida perfil
    python perfilar.py --plataforma DIR [--esquema raw_pms] [--muestra PCT] --salida DIR

Escribe `perfil.md` (para leer) y `perfil.json` (para `diccionario.py` y la comprobación).

Garantías:

- nunca escribe en la base: cada conexión es de solo lectura (`default_transaction_read_only`)
  y cada consulta tiene un tiempo máximo (`statement_timeout`, `--tiempo-maximo`); una tabla que
  no responde a tiempo da un aviso y las demás siguen;
- con `--muestra PCT` las estadísticas de las tablas grandes salen de una muestra
  (`TABLESAMPLE SYSTEM`, repetible) y el perfil lo marca, con las filas de la muestra; el número
  de filas es siempre exacto;
- no muestra valores (ni frecuentes, ni mínimo, ni máximo) de las columnas personales (las de
  `--personales` y las `personales` del `contrato.yml` del L3) ni de las de texto con más de un
  50 % de valores distintos, que suelen ser nombres, correos o texto libre;
- no imprime contraseñas, tampoco en los mensajes de error.
"""

from __future__ import annotations

import argparse
import codecs
import csv
import itertools
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psycopg
import yaml
from psycopg import sql

SEPARADORES = (",", ";", "\t", "|")
TIEMPO_MAXIMO = 60.0  # segundos por consulta
FRECUENTES = 5  # valores más frecuentes por columna
PROPORCION_OCULTA = 0.5  # texto con más distintos / filas que esto: valores ocultos
MINIMO_PARA_MUESTRA = 10_000  # las tablas con menos filas se leen enteras aunque haya muestra
MAX_COLUMNAS_PARES = 8  # columnas entre las que se buscan claves de dos columnas
MAX_FILAS_PARES = 200_000  # filas (de la muestra) hasta las que se buscan claves de dos
SEMILLA = 7  # TABLESAMPLE … REPEATABLE: la misma muestra cada vez
LARGO = 40  # caracteres de un valor en perfil.md
# Columnas que añade la carga, no tus datos: las de dlt y Airbyte y el linaje del kit del L3.
TECNICA = re.compile(r"^(_dlt_|_airbyte_)|^(_loaded_at|_origen|_fila)$")
# Esquemas y tablas internos de las herramientas de carga: no son tus datos.
ESQUEMAS_INTERNOS = ("airbyte_internal",)
# Celdas de un CSV que suelen ser un nulo escrito como texto.
NULOS_DISFRAZADOS = {"null", "na", "n/a", "-", "none", "nan"}


def es_tecnica(columna: str) -> bool:
    """Si la columna la añade la carga (dlt, Airbyte o el linaje del kit del L3)."""
    return bool(TECNICA.match(columna))


@dataclass
class ColumnaPerfil:
    nombre: str
    tipo: str
    nulos: int | None  # None: no se sabe (la tabla no ha respondido a tiempo)
    distintos: int | None
    minimo: str | None
    maximo: str | None
    frecuentes: list[tuple[str, int]] = field(default_factory=list)
    valores_ocultos: bool = False
    tecnica: bool = False  # la añade la carga (es_tecnica): no entra en las candidatas a clave


@dataclass
class TablaPerfil:
    nombre: str
    ubicacion: str  # dónde está: «csv:<fichero>» o «<base>.<esquema>»
    filas: int | None  # exacto; None si el recuento no ha respondido a tiempo
    muestreada: bool
    columnas: list[ColumnaPerfil] = field(default_factory=list)
    candidatas_a_clave: list[list[str]] = field(default_factory=list)
    problemas: list[str] = field(default_factory=list)
    # Filas de la muestra de la que salen nulos, distintos y frecuentes (None: tabla entera).
    filas_muestra: int | None = None


def ubicacion_completa(t: TablaPerfil) -> str:
    """Dónde está la tabla, sin ambigüedad: el CSV, o «base.esquema.tabla»."""
    return t.ubicacion if t.ubicacion.startswith("csv:") else f"{t.ubicacion}.{t.nombre}"


class SinConexion(RuntimeError):
    """La base no responde o rechaza la conexión (el mensaje nunca lleva la contraseña)."""


class ConfiguracionNoValida(RuntimeError):
    """Una ruta o un fichero de configuración que falta, con qué variable fijar."""


# El nombre que deja dlt en raw para una cabecera o una columna, como `normalizar` del kit del L3
# (la convención snake_case de dlt, copiada para no depender de dlt): el contrato del L3 nombra
# las columnas así («Nombre Completo» → nombre_completo, «Año» → a_o).
_REDUCIR = str.maketrans("+-*@|", "x_xal")
_NO_ALFANUMERICO = re.compile(r"[^a-zA-Z\d_]+")
_CORTE_1 = re.compile("([^_])([A-Z][a-z]+)")
_CORTE_2 = re.compile("([a-z0-9])([A-Z])")


def normalizar(nombre: str) -> str:
    """El nombre de dlt (snake_case) para una cabecera de CSV o una columna de la base."""
    n = str(nombre).strip()
    if not n:
        return n
    n = _NO_ALFANUMERICO.sub("_", n.translate(_REDUCIR))
    n = _CORTE_2.sub(r"\1_\2", _CORTE_1.sub(r"\1_\2", n)).lower()
    if re.match(r"^\d+", n):
        n = "_" + n
    sin = n.rstrip("_")
    return re.sub("__+", "_", sin + "x" * (len(n) - len(sin)))


def _es_personal(
    tabla: str, columna: str, personales: set[str], tablas: tuple[str, ...] = ()
) -> bool:
    """Si la columna es personal: por su nombre tal cual o como lo deja dlt, sola o con su tabla
    (el nombre del fichero o de la tabla, o las tablas del contrato que leen ese fichero)."""
    nombres = {columna, normalizar(columna)}
    donde = {tabla, normalizar(tabla), *tablas}
    return any(n in personales or f"{t}.{n}" in personales for n in nombres for t in donde)


def _ocultar(con_riesgo: bool, distintos: int | None, no_nulos: int, personal: bool) -> bool:
    """Valores ocultos si la columna es personal o si es de texto (o json, listas…) y más de la
    mitad de sus valores no nulos son distintos: una columna casi vacía de correos también."""
    if personal:
        return True
    return bool(
        con_riesgo
        and no_nulos
        and distintos is not None
        and distintos / no_nulos > PROPORCION_OCULTA
    )


# --- CSV ---

ENTERO = re.compile(r"^[+-]?\d+$")
DECIMAL = re.compile(r"^[+-]?(\d+[.,]\d*|\d*[.,]\d+)$")
FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FECHA_HORA = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)?$"
)
BOOLEANOS = {"true", "false", "verdadero", "falso", "sí", "si", "no"}


def _separador(muestra: str) -> str:
    """El que detecta csv.Sniffer entre los admitidos o, si duda, el que más aparece en la
    cabecera (una sola columna: «,»)."""
    try:
        return csv.Sniffer().sniff(muestra, delimiters="".join(SEPARADORES)).delimiter
    except csv.Error:
        cabecera = muestra.splitlines()[0] if muestra else ""
        cuenta = {s: cabecera.count(s) for s in SEPARADORES}
        mejor = max(cuenta, key=cuenta.get)
        return mejor if cuenta[mejor] else ","


def _es_json(v: str) -> bool:
    if not v.lstrip().startswith(("{", "[")):
        return False
    try:
        json.loads(v)
    except ValueError:
        return False
    return True


def _tipo_de(valores: Counter) -> str:
    """El tipo que cumplen todos los valores no vacíos; texto si se mezclan."""
    if not valores:
        return "vacía"
    for tipo, cumple in (
        ("entero", ENTERO.match),
        ("decimal", lambda v: ENTERO.match(v) or DECIMAL.match(v)),
        ("fecha", FECHA.match),
        ("fecha-hora", lambda v: FECHA.match(v) or FECHA_HORA.match(v)),
        ("booleano", lambda v: v.strip().lower() in BOOLEANOS),
        ("json", _es_json),
    ):
        if all(cumple(v) for v in valores):
            return tipo
    return "texto"


def _numero(v: str) -> float:
    return float(v.replace(",", "."))


def _columna_csv(
    tabla: str, nombre: str, valores: Counter, nulos: int, filas: int, personales, tablas=()
):
    tipo = _tipo_de(valores)
    distintos = len(valores)
    no_nulos = filas - nulos
    personal = _es_personal(tabla, nombre, personales, tablas)
    ocultos = _ocultar(tipo in ("texto", "json"), distintos, no_nulos, personal)
    minimo = maximo = None
    frecuentes: list[tuple[str, int]] = []
    if valores and not ocultos:
        if tipo in ("entero", "decimal"):
            minimo, maximo = min(valores, key=_numero), max(valores, key=_numero)
        elif tipo in ("fecha", "fecha-hora", "texto"):
            minimo, maximo = min(valores), max(valores)
        if distintos != no_nulos:  # todos distintos: nada que contar
            frecuentes = sorted(valores.items(), key=lambda x: (-x[1], x[0]))[:FRECUENTES]
    return ColumnaPerfil(
        nombre, tipo, nulos, distintos, minimo, maximo, frecuentes, ocultos, es_tecnica(nombre)
    )


def _leer_texto(ruta: Path, problemas: list[str]) -> str:
    crudo = ruta.read_bytes()
    if crudo.startswith(codecs.BOM_UTF8):
        problemas.append("lleva BOM (marca de orden de bytes) al principio; se ha quitado al leer")
    try:
        return crudo.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        problemas.append(
            f"no está en UTF-8 (byte {exc.start}); se ha leído como cp1252, la de Excel en Windows"
        )
        return crudo.decode("cp1252", errors="replace")


def _cabecera_limpia(cabecera: list[str], problemas: list[str]) -> list[str]:
    nombres: list[str] = []
    for i, c in enumerate(cabecera, start=1):
        nombre = c.strip() or f"columna_{i}"
        if not c.strip():
            problemas.append(f"la columna {i} no tiene nombre en la cabecera (se llama {nombre})")
        if nombre in nombres:
            nuevo = f"{nombre}_{i}"
            problemas.append(f"la cabecera repite «{nombre}» (la columna {i} se llama {nuevo})")
            nombre = nuevo
        nombres.append(nombre)
    return nombres


def _candidatas(columnas: list[str], filas: list[tuple], perfiles: list[ColumnaPerfil]):
    """Columnas sin nulos ni repetidos y, si no hay ninguna, pares de columnas. Las técnicas de
    la carga no cuentan: un identificador de fila de dlt o de Airbyte no es una clave de negocio."""
    n = len(filas)
    if not n:
        return []
    unicas = [[c.nombre] for c in perfiles if not c.tecnica and c.nulos == 0 and c.distintos == n]
    if unicas:
        return unicas
    sin_nulos = [i for i, c in enumerate(perfiles) if not c.tecnica and c.nulos == 0]
    sin_nulos = sin_nulos[:MAX_COLUMNAS_PARES]
    pares = []
    for i, j in itertools.combinations(sin_nulos, 2):
        if len({(f[i], f[j]) for f in filas}) == n:
            pares.append([columnas[i], columnas[j]])
    return pares[:FRECUENTES]


def perfilar_csv(ruta: Path, personales: set[str], tablas: tuple[str, ...] = ()) -> TablaPerfil:
    """Perfil de un CSV entero (no se muestrea). Las celdas vacías cuentan como nulos. `tablas`:
    las tablas del contrato del L3 que leen este fichero (su `fichero`), para sus `personales`."""
    ruta = Path(ruta)
    tabla = TablaPerfil(ruta.stem, f"csv:{ruta.name}", 0, False)
    texto = _leer_texto(ruta, tabla.problemas)
    if not texto.strip():
        tabla.problemas.append("está vacío (no tiene cabecera)")
        return tabla
    sep = _separador(texto[:65536])
    if sep != ",":
        tabla.problemas.append(f"separador «{'tabulador' if sep == chr(9) else sep}»")
    lector = csv.reader(texto.splitlines(), delimiter=sep)
    columnas = _cabecera_limpia(next(lector), tabla.problemas)
    filas: list[tuple] = []
    partidas = []
    for campos in lector:
        if not campos:
            continue
        if len(campos) != len(columnas):
            partidas.append(lector.line_num)
            continue
        filas.append(tuple(campos))
    if partidas:
        lineas = ", ".join(map(str, partidas[:5])) + (" …" if len(partidas) > 5 else "")
        tabla.problemas.append(
            f"{len(partidas)} filas con distinto número de campos que la cabecera "
            f"(línea {lineas}); no se cuentan"
        )
    tabla.filas = len(filas)
    for i, nombre in enumerate(columnas):
        valores = Counter(f[i] for f in filas if f[i] != "")
        nulos = sum(1 for f in filas if f[i] == "")
        disfrazados = sum(
            k for v, k in valores.items() if not v.strip() or v.strip().lower() in NULOS_DISFRAZADOS
        )
        if disfrazados:
            tabla.problemas.append(
                f"columna {nombre}: {disfrazados} celdas con NULL, NA, - o solo espacios; "
                "¿son nulos disfrazados? Aquí cuentan como valores"
            )
        c = _columna_csv(tabla.nombre, nombre, valores, nulos, len(filas), personales, tablas)
        if c.tipo == "json":
            tabla.problemas.append(
                f"columna {nombre} (json): sin mínimo ni máximo, porque un JSON no se ordena"
            )
        tabla.columnas.append(c)
    tabla.candidatas_a_clave = _candidatas(columnas, filas, tabla.columnas)
    return tabla


# --- PostgreSQL ---


def _sin_clave(texto: str, clave: str | None) -> str:
    texto = re.sub(r"(postgres(?:ql)?://[^:/@\s]*:)[^@\s]*@", r"\1***@", texto)
    texto = re.sub(r"(password\s*=\s*)('[^']*'|\S+)", r"\1***", texto)
    # Una clave muy corta coincidiría con cualquier palabra: solo las expresiones de arriba.
    return texto.replace(clave, "***") if clave and len(clave) >= 4 else texto


def _donde(info: dict) -> str:
    return (
        f"{info.get('host', '127.0.0.1')}:{info.get('port', 5432)}/{info.get('dbname', '')}"
        f" (usuario {info.get('user', '')})"
    )


def conectar(dsn: str, tiempo_maximo_s: float = TIEMPO_MAXIMO) -> psycopg.Connection:
    """Una conexión de solo lectura y con tiempo máximo por consulta."""
    try:
        info = psycopg.conninfo.conninfo_to_dict(dsn)
    except psycopg.Error:
        raise SinConexion("la dirección de la base no es válida") from None
    opciones = (
        f"-c default_transaction_read_only=on -c statement_timeout={int(tiempo_maximo_s * 1000)}"
    )
    try:
        return psycopg.connect(
            dsn, options=opciones, connect_timeout=10, application_name="perfilador-l01"
        )
    except psycopg.Error as exc:
        motivo = _sin_clave(str(exc).strip().splitlines()[0], info.get("password"))
        raise SinConexion(f"no se puede conectar a {_donde(info)}: {motivo}") from None


def _columnas_pg(c, esquema: str, tabla: str):
    return c.execute(
        """
        select a.attname, format_type(a.atttypid, a.atttypmod), t.typcategory,
               exists (select 1 from pg_opclass o join pg_am m on m.oid = o.opcmethod
                       where m.amname = 'btree' and o.opcdefault and o.opcintype = a.atttypid)
          from pg_attribute a
          join pg_class r on r.oid = a.attrelid
          join pg_namespace n on n.oid = r.relnamespace
          join pg_type t on t.oid = a.atttypid
         where n.nspname = %s and r.relname = %s and a.attnum > 0 and not a.attisdropped
         order by a.attnum
        """,
        (esquema, tabla),
    ).fetchall()


def _expresion(nombre: str, ordenable: bool) -> sql.Composable:
    col = sql.Identifier(nombre)
    return col if ordenable else sql.SQL("{}::text").format(col)


ORDENABLES = {"N", "S", "D", "T"}  # numérico, texto, fecha y hora, intervalo
# Categorías cuyos valores no suelen identificar a nadie (números, fechas, intervalos, lógicos);
# el resto (texto, json, listas, binarios…) se oculta si casi todos sus valores son distintos.
SIN_RIESGO = {"N", "D", "T", "B"}


def _fase(c, consulta, errores: list):
    """Una consulta en su propio punto de guardado: si falla o no responde a tiempo, se anota
    el error y la tabla conserva lo que ya se sabía (las demás fases siguen)."""
    try:
        with c.transaction():
            return c.execute(consulta).fetchall()
    except psycopg.Error as exc:
        if c.closed or c.broken:
            raise
        errores.append(exc)
        return None


def _perfil_tabla_pg(c, esquema, tabla, muestra, personales, ubicacion, muestreable=True):
    t = TablaPerfil(tabla, ubicacion, None, False)
    errores: list[psycopg.Error] = []
    rel = sql.Identifier(esquema, tabla)
    columnas = _columnas_pg(c, esquema, tabla)
    r = _fase(c, sql.SQL("select count(*) from {}").format(rel), errores)
    t.filas = r[0][0] if r else None
    t.columnas = [ColumnaPerfil(n, tipo, None, None, None, None) for n, tipo, _c, _b in columnas]
    if t.filas is None or not columnas:
        return t, errores
    desde: sql.Composable = rel
    if muestreable and muestra and muestra < 100 and t.filas >= MINIMO_PARA_MUESTRA:
        desde = _muestra(rel, muestra)
        t.muestreada = True
    partes = [sql.SQL("count(*)")]
    for nombre, _tipo, categoria, btree in columnas:
        col = sql.Identifier(nombre)
        partes += [
            sql.SQL("count({})").format(col),
            sql.SQL("count(distinct {})").format(_expresion(nombre, btree)),
        ]
        if categoria in ORDENABLES and not _es_personal(tabla, nombre, personales):
            partes += [sql.SQL("min({0})::text, max({0})::text").format(col)]

    def agregados(desde):
        return sql.SQL("select {} from {}").format(sql.SQL(", ").join(partes), desde)

    r = _fase(c, agregados(desde), errores)
    if r and t.muestreada and r[0][0] == 0:
        # La muestra no ha tocado ninguna página: una vez más, con diez veces más (o entera).
        mayor = min(100.0, muestra * 10)
        desde = _muestra(rel, mayor) if mayor < 100 else rel
        t.muestreada = mayor < 100
        r = _fase(c, agregados(desde), errores)
    if not r:
        return t, errores
    fila = list(r[0])
    n = fila.pop(0)
    t.columnas = []
    for nombre, tipo, categoria, btree in columnas:
        no_nulos, distintos = fila.pop(0), fila.pop(0)
        personal = _es_personal(tabla, nombre, personales)
        minimo = maximo = None
        if categoria in ORDENABLES and not personal:
            minimo, maximo = fila.pop(0), fila.pop(0)
        elif categoria not in ORDENABLES | {"B"}:
            t.problemas.append(
                f"columna {nombre} ({tipo}): sin mínimo ni máximo, porque el tipo no tiene un "
                "orden útil"
            )
        ocultos = _ocultar(categoria not in SIN_RIESGO, distintos, no_nulos, personal)
        col = ColumnaPerfil(
            nombre, tipo, n - no_nulos, distintos, None, None, [], ocultos, es_tecnica(nombre)
        )
        if not ocultos:
            col.minimo, col.maximo = minimo, maximo
            if no_nulos and distintos != no_nulos:  # todos distintos: nada que contar
                frecuentes = _fase(
                    c,
                    sql.SQL(
                        "select {0}::text, count(*) from {1} where {2} is not null"
                        " group by 1 order by 2 desc, 1 limit {3}"
                    ).format(
                        _expresion(nombre, btree),
                        desde,
                        sql.Identifier(nombre),
                        sql.Literal(FRECUENTES),
                    ),
                    errores,
                )
                col.frecuentes = [(str(v), k) for v, k in frecuentes or []]
        t.columnas.append(col)
    if t.muestreada:
        t.filas_muestra = n
    if n:
        t.candidatas_a_clave = [
            [x.nombre] for x in t.columnas if not x.tecnica and x.nulos == 0 and x.distintos == n
        ] or _pares_pg(c, desde, columnas, t.columnas, n, errores)
    return t, errores


def _muestra(rel, porcentaje: float) -> sql.Composable:
    return sql.SQL("{} tablesample system ({}) repeatable ({})").format(
        rel, sql.Literal(float(porcentaje)), sql.Literal(SEMILLA)
    )


def _pares_pg(c, desde, columnas, perfiles, n, errores) -> list[list[str]]:
    if n > MAX_FILAS_PARES:
        return []
    sin_nulos = [
        (nombre, btree)
        for (nombre, _t, _c, btree), p in zip(columnas, perfiles, strict=True)
        if p.nulos == 0 and not p.tecnica
    ][:MAX_COLUMNAS_PARES]
    pares = []
    for (a, ba), (b, bb) in itertools.combinations(sin_nulos, 2):
        consulta = sql.SQL("select count(*) from (select distinct {}, {} from {}) d").format(
            _expresion(a, ba), _expresion(b, bb), desde
        )
        r = _fase(c, consulta, errores)
        if r is None:
            break
        if r[0][0] == n:
            pares.append([a, b])
    return pares[:FRECUENTES]


def _mensaje_error(exc: psycopg.Error, t: TablaPerfil) -> str:
    if t.filas is None:
        que = "el recuento de filas"
    elif any(c.nulos is None for c in t.columnas):
        que = "las estadísticas de columna"
    else:
        que = "una consulta de valores frecuentes o de claves"
    if isinstance(exc, psycopg.errors.QueryCanceled):
        return (
            f"tabla {t.nombre}: {que} no ha respondido a tiempo (statement_timeout); prueba con "
            "una muestra (MUESTRA=1, el 1 % de las páginas) o mira si otra sesión la bloquea"
        )
    if isinstance(exc, psycopg.errors.InsufficientPrivilege):
        return f"tabla {t.nombre}: sin permiso de lectura con este usuario"
    primera = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return f"tabla {t.nombre}: {que} ha fallado ({primera}); prueba con MUESTRA=1"


def perfilar_pg(
    dsn: str,
    esquema: str,
    muestra: float | None,
    personales: set[str],
    *,
    tiempo_maximo_s: float = TIEMPO_MAXIMO,
) -> list[TablaPerfil]:
    """Perfil de cada tabla y vista del esquema (salvo las internas de dlt y de Airbyte,
    `_dlt_*` y `_airbyte_*`). Cada
    tabla va en su propia transacción de solo lectura: si una falla o no responde a tiempo,
    queda anotada en sus `problemas` y las demás siguen."""
    try:
        clave = psycopg.conninfo.conninfo_to_dict(dsn).get("password")
    except psycopg.Error:
        raise SinConexion("la dirección de la base no es válida") from None
    with conectar(dsn, tiempo_maximo_s) as c:
        base = c.info.dbname
        tablas = c.execute(
            """
            select r.relname, r.relkind in ('r', 'p', 'm')
              from pg_class r join pg_namespace n on n.oid = r.relnamespace
             where n.nspname = %s and r.relkind in ('r', 'p', 'v', 'm', 'f')
               and r.relname not like '\\_dlt\\_%%'
               and r.relname not like '\\_airbyte\\_%%'
             order by r.relname
            """,
            (esquema,),
        ).fetchall()
        c.rollback()
        perfiles = []
        for tabla, muestreable in tablas:  # las vistas no admiten TABLESAMPLE
            origen = f"{base}.{esquema}"
            try:
                t, errores = _perfil_tabla_pg(
                    c, esquema, tabla, muestra, personales, origen, muestreable
                )
                c.rollback()
            except psycopg.Error as exc:
                if c.closed or c.broken:
                    raise SinConexion(
                        _sin_clave(f"se ha perdido la conexión en la tabla {tabla}: {exc}", clave)
                    ) from None
                c.rollback()
                t, errores = TablaPerfil(tabla, origen, None, False), [exc]
            if errores:
                t.problemas.insert(0, _sin_clave(_mensaje_error(errores[0], t), clave))
            perfiles.append(t)
    return perfiles


# --- Salida ---


def _valor(v: str | None) -> str:
    if v is None:
        return ""
    v = v.replace("\n", " ").replace("|", "\\|")
    return v if len(v) <= LARGO else v[: LARGO - 1] + "…"


def _nulos(c: ColumnaPerfil, t: TablaPerfil) -> str:
    """Los nulos de una columna; en una tabla muestreada, en porcentaje de la muestra, para que
    nadie los divida entre las filas exactas de la tabla."""
    if c.nulos is None:
        return ""
    if t.muestreada and t.filas_muestra:
        pct = f"{100 * c.nulos / t.filas_muestra:.1f}".replace(".", ",")
        return f"{c.nulos} ({pct} % de la muestra)"
    return str(c.nulos)


def _markdown(perfiles: list[TablaPerfil]) -> str:
    lineas = ["# Perfil de los datos", ""]
    for t in perfiles:
        lineas += [f"## {t.nombre} ({t.ubicacion})", ""]
        filas = (
            "- Filas: desconocidas (no ha respondido)" if t.filas is None else f"- Filas: {t.filas}"
        )
        if t.muestreada:
            filas += " (exactas); las estadísticas de columna salen de una muestra"
        lineas.append(filas)
        if t.muestreada and t.filas_muestra is not None:
            lineas.append(
                f"- Filas de la muestra: {t.filas_muestra} (los nulos, los distintos y los más "
                "frecuentes son de la muestra, no de la tabla entera)"
            )
        tecnicas = [c.nombre for c in t.columnas if c.tecnica]
        if tecnicas:
            lineas.append(
                "- Columnas técnicas de la carga (no son tus datos ni entran en las candidatas a "
                "clave): " + ", ".join(tecnicas)
            )
        if t.candidatas_a_clave:
            cand = "; ".join("(" + ", ".join(k) + ")" for k in t.candidatas_a_clave)
            nota = " (en la muestra: compruébalo en la tabla completa)" if t.muestreada else ""
            lineas.append(f"- Candidatas a clave: {cand}{nota}")
        else:
            lineas.append("- Candidatas a clave: ninguna de una o dos columnas")
        for p in t.problemas:
            lineas.append(f"- Aviso: {p}")
        lineas.append("")
        if t.columnas:
            lineas += [
                "| Columna | Tipo | Nulos | Distintos | Mínimo | Máximo | Más frecuentes |",
                "|---|---|---:|---:|---|---|---|",
            ]
            for c in t.columnas:
                if c.valores_ocultos:
                    minimo = maximo = frecuentes = "(ocultos)"
                else:
                    minimo, maximo = _valor(c.minimo), _valor(c.maximo)
                    frecuentes = ", ".join(f"{_valor(v)} ({k})" for v, k in c.frecuentes)
                distintos = "" if c.distintos is None else str(c.distintos)
                nulos = _nulos(c, t)
                lineas.append(
                    f"| {_valor(c.nombre)} | {c.tipo} | {nulos} | {distintos} | {minimo} | "
                    f"{maximo} | {frecuentes} |"
                )
            lineas.append("")
    return "\n".join(lineas)


def escribir(perfiles: list[TablaPerfil], destino: Path) -> None:
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "perfil.md").write_text(_markdown(perfiles), encoding="utf-8")
    datos = {"version": 1, "tablas": [asdict(t) for t in perfiles]}
    (destino / "perfil.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def leer(ruta: Path) -> list[TablaPerfil]:
    """Los perfiles de un perfil.json escrito por escribir()."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    perfiles = []
    for t in datos["tablas"]:
        columnas = [
            ColumnaPerfil(**{**c, "frecuentes": [tuple(x) for x in c["frecuentes"]]})
            for c in t["columnas"]
        ]
        t = dict(t)
        if "origen" in t:  # un perfil.json de una versión anterior del kit
            t["ubicacion"] = t.pop("origen")
        perfiles.append(TablaPerfil(**{**t, "columnas": columnas}))
    return perfiles


# --- Configuración: el .env del kit del L3 y el platform/.env del clon ---


def aviso_crlf(ruta: Path, texto: str) -> None:
    """Avisa (sin parar) si un .env tiene finales de línea de Windows: el kit lo lee bien, pero
    `set -a; . fichero` en la terminal deja un retorno de carro pegado a cada valor."""
    if "\r" in texto:
        print(
            f"AVISO {ruta}: tiene finales de línea de Windows (CRLF), quizá porque lo has guardado "
            "con el Bloc de notas. El kit lo lee, pero al cargarlo en la terminal (set -a; . "
            f"fichero) cada valor lleva un retorno de carro y el token deja de valer. Arréglalo "
            f"con: sed -i 's/\\r$//' {ruta} (y edítalo con nano o con VS Code desde WSL)",
            file=sys.stderr,
        )


def leer_env(ruta: Path) -> dict[str, str]:
    """Variables KEY=valor de un .env (sin expandir nada); las comillas que envuelven el valor
    se quitan. Con finales de línea de Windows, avisa (aviso_crlf)."""
    variables = {}
    texto = Path(ruta).read_bytes().decode("utf-8")  # sin traducir los finales de línea
    aviso_crlf(ruta, texto)
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.removeprefix("export ").split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
            valor = valor[1:-1]
        elif " #" in valor:
            valor = valor.split(" #", 1)[0].rstrip()
        variables[clave.strip()] = valor
    return variables


def conninfo_plataforma(plataforma: Path) -> dict[str, str]:
    """Conexión al almacén de la plataforma desde el platform/.env del clon."""
    plataforma = Path(plataforma)
    if not plataforma.is_dir():
        raise ConfiguracionNoValida(
            f"no existe la carpeta PLATAFORMA={plataforma}; fija PLATAFORMA=ruta/a/tu/clon "
            "(p. ej. make perfil-atlantida PLATAFORMA=$HOME/bi/atlantida-bi)"
        )
    env = plataforma / "platform" / ".env"
    if not env.is_file():
        raise ConfiguracionNoValida(
            f"no hay platform/.env en PLATAFORMA={plataforma}: ¿es tu clon de la plataforma y la "
            "has configurado (L3)? Si el clon está en otra carpeta, fija PLATAFORMA=…"
        )
    v = leer_env(env)
    faltan = [k for k in ("DWH_PORT", "DWH_USER", "DWH_PASSWORD", "DWH_DB") if not v.get(k)]
    if faltan:
        raise ConfiguracionNoValida(
            f"faltan en {env} las variables {', '.join(faltan)} del almacén"
        )
    return {
        "host": "127.0.0.1",
        "port": v["DWH_PORT"],
        "user": v["DWH_USER"],
        "password": v["DWH_PASSWORD"],
        "dbname": v["DWH_DB"],
    }


def conninfo_l3(l3_kit: Path) -> tuple[dict[str, str], dict[str, str]] | None:
    """(proyecto, proyecto_origen) desde el .env del kit del L3, o None si no hay .env."""
    env = Path(l3_kit) / ".env"
    if not env.is_file():
        return None
    v = leer_env(env)
    if not v.get("PROYECTO_CLAVE"):
        raise ConfiguracionNoValida(f"{env} no tiene PROYECTO_CLAVE: ejecuta make base en ese kit")
    comun = {
        "host": v.get("PROYECTO_HOST") or "127.0.0.1",
        "port": v.get("PROYECTO_PUERTO") or "5440",
        "user": v.get("PROYECTO_USUARIO") or "proyecto",
        "password": v["PROYECTO_CLAVE"],
    }
    return (
        {**comun, "dbname": v.get("PROYECTO_BASE") or "proyecto"},
        {**comun, "dbname": v.get("PROYECTO_BASE_ORIGEN") or "proyecto_origen"},
    )


def _tablas_del_contrato(l3_kit: Path) -> dict:
    ruta = Path(l3_kit) / "contrato.yml"
    if not ruta.is_file():
        return {}
    try:
        contrato = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        print(f"AVISO {ruta}: no es YAML válido; no se leen sus columnas personales")
        return {}
    tablas = contrato.get("tablas") if isinstance(contrato, dict) else None
    if not isinstance(tablas, dict):
        return {}
    return {str(k): v for k, v in tablas.items() if isinstance(v, dict)}


def personales_del_contrato(l3_kit: Path) -> set[str]:
    """Las columnas `personales` del contrato.yml del L3, como «columna» y «tabla.columna»."""
    resultado = set()
    for tabla, t in _tablas_del_contrato(l3_kit).items():
        for col in t.get("personales") or []:
            resultado |= {str(col), f"{tabla}.{col}"}
    return resultado


def tablas_por_fichero(l3_kit: Path, datos: Path) -> dict[Path, tuple[str, ...]]:
    """Qué tablas del contrato del L3 lee cada fichero de `datos/`, según su `fichero` (una ruta,
    una lista o un patrón con *, como en el kit del L3)."""
    resultado: dict[Path, list[str]] = {}
    for tabla, t in _tablas_del_contrato(l3_kit).items():
        fichero = t.get("fichero")
        patrones = [fichero] if isinstance(fichero, str) else fichero or []
        for patron in patrones:
            if not isinstance(patron, str) or not patron or Path(patron).is_absolute():
                continue  # el kit del L3 tampoco admite rutas fuera de datos/
            if ".." in Path(patron).parts:
                continue
            for ruta in Path(datos).glob(patron):
                resultado.setdefault(ruta.resolve(), []).append(tabla)
    return {k: tuple(v) for k, v in resultado.items()}


def _esquemas_de_usuario(dsn: str, tiempo: float) -> list[str]:
    """Los esquemas con datos de la base: ni los del sistema ni los internos de la carga."""
    with conectar(dsn, tiempo) as c:
        return [
            r[0]
            for r in c.execute(
                "select nspname from pg_namespace where nspname not in "
                "('information_schema', 'pg_toast') and nspname not like 'pg\\_%' "
                "order by nspname"
            ).fetchall()
            if r[0] not in ESQUEMAS_INTERNOS
        ]


def _resumen(t: TablaPerfil) -> None:
    nota = " (estadísticas de una muestra)" if t.muestreada else ""
    if t.filas is None:
        print(f"AVISO {t.nombre} ({t.ubicacion}): filas desconocidas (no ha respondido)")
    elif any(c.nulos is None for c in t.columnas):
        print(f"AVISO {t.nombre} ({t.ubicacion}): {t.filas} filas; sin estadísticas de columna")
    else:
        print(f"OK {t.nombre} ({t.ubicacion}): {t.filas} filas, {len(t.columnas)} columnas{nota}")
    for p in t.problemas:
        print(f"AVISO {t.nombre}: {p}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--datos", type=Path, help="carpeta con los CSV (por omisión, L3_KIT/datos)")
    ap.add_argument("--l3-kit", type=Path, help="kit del L3: su .env (la base) y su contrato.yml")
    ap.add_argument("--plataforma", type=Path, help="clon de la plataforma (su platform/.env)")
    ap.add_argument("--esquema", default="raw_pms", help="esquema del almacén (--plataforma)")
    ap.add_argument("--muestra", type=float, help="porcentaje de páginas de las tablas grandes")
    ap.add_argument("--personales", default="", help="columnas personales: col,tabla.col")
    ap.add_argument("--tiempo-maximo", type=float, default=TIEMPO_MAXIMO, help="segundos")
    ap.add_argument("--salida", type=Path, required=True)
    a = ap.parse_args(argv)
    # Una ruta con ~ que el shell no ha expandido (zsh no lo hace tras «=»): la de tu carpeta.
    for opcion in ("datos", "l3_kit", "plataforma", "salida"):
        if getattr(a, opcion) is not None:
            setattr(a, opcion, getattr(a, opcion).expanduser())
    if a.muestra is not None and not 0 < a.muestra <= 100:
        print("FALLO MUESTRA: es un porcentaje entre 0 y 100 (p. ej. MUESTRA=5)", file=sys.stderr)
        return 1
    personales = {x.strip() for x in a.personales.split(",") if x.strip()}
    perfiles: list[TablaPerfil] = []
    fallos = 0
    try:
        if a.plataforma is not None:
            info = conninfo_plataforma(a.plataforma)
            dsn = psycopg.conninfo.make_conninfo(**info)
            perfiles += perfilar_pg(
                dsn, a.esquema, a.muestra, personales, tiempo_maximo_s=a.tiempo_maximo
            )
            if not perfiles:
                print(
                    f"FALLO esquema: {a.esquema} no tiene tablas en {info['dbname']}; ¿está "
                    "cargado (L3)? Para otro esquema, ESQUEMA=…",
                    file=sys.stderr,
                )
                return 1
        else:
            l3 = a.l3_kit
            datos = a.datos or (l3 / "datos" if l3 else None)
            if l3 is not None and not l3.is_dir() and not (datos and datos.is_dir()):
                raise ConfiguracionNoValida(
                    f"no existe la carpeta L3_KIT={l3} ni la de los datos ({datos}); fija "
                    "L3_KIT=ruta/al/kit/del/L3 o DATOS=carpeta/con/tus/csv"
                )
            por_fichero = {}
            if l3 is not None and l3.is_dir():
                personales |= personales_del_contrato(l3)
            if datos is not None and datos.is_dir():
                if l3 is not None and l3.is_dir():
                    por_fichero = tablas_por_fichero(l3, datos)
                csvs = sorted(p for p in datos.iterdir() if p.suffix.lower() == ".csv")
                if not csvs:
                    print(f"AVISO datos: no hay ningún .csv en {datos}")
                perfiles += [
                    perfilar_csv(p, personales, por_fichero.get(p.resolve(), ())) for p in csvs
                ]
            elif datos is not None:
                print(f"AVISO datos: no existe {datos} (DATOS=…); no se perfila ningún CSV")
            bases = conninfo_l3(l3) if l3 is not None and l3.is_dir() else None
            if bases is None:
                print("AVISO base: sin base del L3 (no hay .env en L3_KIT); solo los CSV")
            else:
                destino, origen = (psycopg.conninfo.make_conninfo(**b) for b in bases)
                try:
                    for esquema in _esquemas_de_usuario(origen, a.tiempo_maximo):
                        perfiles += perfilar_pg(
                            origen, esquema, a.muestra, personales, tiempo_maximo_s=a.tiempo_maximo
                        )
                except SinConexion as exc:
                    print(f"FALLO {bases[1]['dbname']}: {exc} (¿has hecho make base en el L3?)")
                    fallos += 1
                try:
                    perfiles += perfilar_pg(
                        destino, "raw", a.muestra, personales, tiempo_maximo_s=a.tiempo_maximo
                    )
                except SinConexion as exc:
                    print(f"FALLO {bases[0]['dbname']}: {exc} (¿has hecho make base en el L3?)")
                    fallos += 1
    except ConfiguracionNoValida as exc:
        print(f"FALLO {exc}", file=sys.stderr)
        return 1
    except SinConexion as exc:
        print(
            f"FALLO base: {exc}. ¿Está levantada la base y es la contraseña de tu .env?",
            file=sys.stderr,
        )
        return 1
    if not perfiles:
        print("FALLO perfil: no hay nada que perfilar (ni CSV ni tablas)", file=sys.stderr)
        return 1
    for t in perfiles:
        _resumen(t)
    escribir(perfiles, a.salida)
    print(f"Perfil en {a.salida}/perfil.md (y perfil.json)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
