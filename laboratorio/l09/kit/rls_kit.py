"""La seguridad a nivel de fila (RLS) de tu proyecto (make rls): aplica tu rls.sql (la copia de
plantillas/rls.sql) con lo que declara la sección «rls» de l9.yml y comprueba que hace lo que
dice, sin dejar nada en tu base.

1. El texto, sin ejecutar nada: solo las sentencias de LISTA_BLANCA_RLS y ninguna de
   PROHIBIDO_RLS (sin contar comentarios ni cadenas), las mismas que en la parte guiada; cada una
   que no se admite, con su línea. Un DO solo crea un rol si no existe, y un GRANT solo da USAGE
   en un esquema o SELECT en tablas a los roles de l9.yml (roles y lector).
2. Antes de aplicar, en el catálogo: que cada tabla existe y no es una vista, que eres su dueño
   (activar la RLS y crear políticas es cosa del dueño), que el valor de cada rol está en la
   dimensión y que puedes crear los roles que faltan (CREATEROLE). Si no, FALLO con qué pedir.
3. Con tu conexión (la de make, del kit del L3), dentro de una transacción que SIEMPRE se revierte
   (BEGIN … ROLLBACK): el fichero dos veces, una sentencia cada vez (idempotente); después, con
   SET LOCAL ROLE, que cada rol de «roles» ve solo las filas de su valor y todas ellas en cada
   tabla de «tablas» (las que llevan la columna, por ella; las que no, por su clave en la tabla
   de la dimensión, «via»), que el lector y el dueño de cada tabla lo ven todo, y que ningún rol
   puede leer otra tabla o vista que deje ver otros valores (_privilegios_de_mas).
4. Al final, en la misma conexión ya fuera de la transacción: que no queda ningún rol, política
   ni seguridad por filas que no estuviera antes.

Ningún mensaje muestra un valor de la dimensión ni un recuento de filas: solo tablas, roles y
reglas. AVISO si la dimensión tiene un solo valor: la RLS no protege nada todavía, y si tu
usuario no puede adoptar con SET ROLE un rol de l9.yml (roles_sin_set_role)."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from comun import (
    MARCA,
    Problema,
    RlsL9,
    Veredicto,
    _aviso,
    _fallo,
    _hueco,
    _ok,
    error_de_base,
    main_parte,
    parametros_conexion,
    sin_literales,
    sin_secretos,
)

PARTE = "rls"
RLS = "rls.sql"
PLANTILLA = "plantillas/rls.sql"
MARCA_RLS = f"-- {MARCA}:"  # la de cada hueco de la plantilla
# La conexión de make rls no es de solo lectura (aplica tu fichero), pero todo va dentro de una
# transacción que comprobar_rls revierte siempre; ninguna consulta tarda más de 60 s.
TIEMPO_RLS = "-c statement_timeout=60000"
MAX_ERROR = 300
BLOQUEO = "otra sesión usa la tabla (dbt, tu orquestador o un panel abierto): repite cuando termine"
# Lo que admite rls.sql: las mismas listas que la parte guiada del laboratorio (F29), por su
# comienzo (DO, solo para crear un rol si no existe), y lo que se rechaza en cualquier parte del
# texto sin comentarios ni cadenas.
LISTA_BLANCA_RLS: tuple[str, ...] = (
    "CREATE ROLE", "GRANT", "REVOKE", "ALTER TABLE", "CREATE POLICY", "ALTER POLICY",
    "DROP POLICY IF EXISTS", "COMMENT ON", "DO",
)  # fmt: skip
# Funciones con efectos que el ROLLBACK no deshace o que salen de la transacción, por su
# comienzo («*» es cualquier trozo del nombre): las expresiones de USING se ejecutan al consultar
# como cada rol. Ficheros y objetos grandes, otras bases, secuencias, otras sesiones y bloqueos
# consultivos; lo que ejecuta SQL de un texto (donde no se vería lo demás); ranuras y orígenes de
# replicación; y el servidor (estadísticas, configuración, WAL, copias, notificaciones). La misma
# lista vale para las consultas del panel y de la alerta (comun.validar_sql).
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
ESPERA_BLOQUEO = "5s"  # lock_timeout: dbt o un panel abierto no la bloquean más
ESPERA_SENTENCIA = "60s"  # statement_timeout
IDEMPOTENTE = (
    "hazlo repetible: DROP POLICY IF EXISTS antes de cada CREATE POLICY y cada CREATE ROLE dentro "
    "de su DO"
)


def con_remedio(problema: str) -> str:
    """El motivo de _aplicar y, si falla la segunda pasada, qué hacer (T11, alumno I1)."""
    return f"{problema}: {IDEMPOTENTE}" if problema.startswith("no es idempotente") else problema


def _primera(exc: BaseException) -> str:
    """La primera línea del mensaje de un error (de PostgreSQL: sin DETAIL ni CONTEXT), sin
    secretos ni literales (pueden ser valores de tus datos)."""
    lineas = str(exc).strip().splitlines()
    texto = " ".join(
        sin_literales(sin_secretos(lineas[0] if lineas else type(exc).__name__)).split()
    )
    return texto if len(texto) <= MAX_ERROR else texto[: MAX_ERROR - 1] + "…"


# --- El texto (copiado de la parte guiada: el mismo análisis) ----------------------------------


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
# GRANT: solo USAGE en esquemas y SELECT en tablas (en mayúsculas: se mira el texto normalizado),
# y en el kit, solo a los roles de l9.yml.
_GRANT = re.compile(r"GRANT (USAGE ON SCHEMA|SELECT ON) [^;]+? TO (?P<roles>[^;]+)")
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


def revisar_texto_rls(sql: str, permitidos: Iterable[str], nombre: str = RLS) -> list[str]:
    """Una línea por cada sentencia que no se admite: fuera de LISTA_BLANCA_RLS o con algo de
    PROHIBIDO_RLS, sin contar comentarios ni cadenas, como en la parte guiada; un GRANT, solo a
    «permitidos» (los roles y el lector de l9.yml). Nada se ejecuta."""
    try:
        sentencias = _partir(sql)
    except DolarSuelto as exc:
        return [
            f"{nombre}, línea {exc.linea}: un «$» que no empieza un cuerpo $etiqueta$ … "
            "$etiqueta$ no se admite"
        ]
    except SinCerrar as exc:
        return [f"{nombre}, línea {exc.linea}: un literal o comentario sin cerrar"]
    suyos = {str(r).upper() for r in permitidos}
    problemas = []
    # Las expresiones de USING y WITH CHECK no pasan por una lista blanca de funciones: tu base es
    # tuya y puedes ejecutar lo que quieras con psql, así que esto no es una frontera de
    # seguridad. Lo que se protege es la promesa de make rls («se aplica en una transacción que se
    # revierte y no queda nada»): por eso se filtran las sentencias y lo que cierra o escapa de la
    # transacción, y comprobar_rls ejecuta una sentencia cada vez.
    for s in sentencias:
        n, texto, cuerpos = s.linea, s.texto, s.cuerpos
        donde = f"{nombre}, línea {n}"
        normal = _normal(texto).upper()
        primera = _primera_palabra(texto)
        grant = _GRANT.fullmatch(normal) if primera == "GRANT" else None
        if p := _prohibido(texto):
            problemas.append(f"{donde}: «{p}» no se admite en este fichero")
        elif s.escapes or _UESCAPE.search(texto):
            problemas.append(f"{donde}: {ESCAPES}")
        elif primera == "GRANT" and not (
            grant and all(r.strip().strip('"') in suyos for r in grant["roles"].split(","))
        ):
            problemas.append(
                f"{donde}: GRANT solo de USAGE ON SCHEMA … o SELECT ON … a los roles de l9.yml "
                "(roles y lector)"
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


def texto_rls(ruta: Path, permitidos: Iterable[str]) -> tuple[str | None, list[Veredicto]]:
    """(texto, hallazgos) de rls.sql: sin fichero, sin sentencias o con marcas que quedan, «sin
    completar»; con sentencias que no se admiten, un FALLO por cada una."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_hueco(PARTE, nombre, f"no lo encuentro: cópialo de {PLANTILLA} y completa "
                                            f"cada «{MARCA_RLS}»")]  # fmt: skip
    try:
        sql = ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [_fallo(PARTE, f"{nombre}: no se puede leer ({_primera(exc)})")]
    huecos = [
        _hueco(PARTE, f"{nombre}, línea {n}", f"queda la marca «{MARCA_RLS}»")
        for n, x in enumerate(sql.splitlines(), 1)
        if x.lstrip().startswith(MARCA_RLS)
    ]
    if huecos:
        return None, huecos
    try:
        vacio = not _partir(sql)
    except SinCerrar:  # revisar_texto_rls lo explica
        vacio = False
    if vacio:
        return None, [_hueco(PARTE, nombre, "no tiene ninguna sentencia: completa la plantilla")]
    problemas = revisar_texto_rls(sql, permitidos, nombre)
    return (None if problemas else sql), [_fallo(PARTE, p) for p in problemas]


# --- En tu base ---------------------------------------------------------------------------------


def _tabla_sql(tabla: str):
    from psycopg import sql

    return sql.Identifier(*tabla.split(".", 1))


def _todas(decl: RlsL9) -> list[str]:
    """Las tablas que toca la comprobación: las de «tablas», la de la dimensión y las de «via»."""
    nombres = [t.tabla for t in decl.tablas] + [decl.dimension]
    nombres += [t.via_tabla for t in decl.tablas if t.via_tabla]
    return list(dict.fromkeys(nombres))


def _columnas_que_faltan(cur, decl: RlsL9, malas: set[str]) -> list[str]:
    """Cada columna de l9.yml que no está en su tabla («columna», la «clave» de «via» en las dos
    tablas que une y la columna de la dimensión), con la línea de su tabla. Las tablas de «malas»
    (que no existen o no son tablas) ya se han dicho."""

    def tiene(tabla: str, columna: str) -> bool:
        cur.execute(
            "select 1 from pg_attribute where attrelid = to_regclass(%s) and attname = %s "
            "and attnum > 0 and not attisdropped",
            (tabla, columna),
        )
        return tabla in malas or cur.fetchone() is not None

    problemas = []
    if not tiene(decl.dimension, decl.columna):
        problemas.append(f"l9.yml: la tabla {decl.dimension} no tiene la columna {decl.columna} "
                         "(la de «dimension»)")  # fmt: skip
    for t in decl.tablas:
        aqui = f"l9.yml, línea {t.linea}" if t.linea else "l9.yml"
        if t.columna and not tiene(t.tabla, t.columna):
            problemas.append(f"{aqui}: la tabla {t.tabla} no tiene la columna {t.columna} (si "
                             "solo la tiene la dimensión, usa «via»)")  # fmt: skip
        if t.via_tabla and t.via_clave:
            problemas += [
                f"{aqui}: la tabla {x} no tiene la columna {t.via_clave} (la «clave» de «via»)"
                for x in (t.tabla, t.via_tabla)
                if not tiene(x, t.via_clave)
            ]
            if t.via_tabla != decl.dimension and not tiene(t.via_tabla, decl.columna):
                problemas.append(f"{aqui}: la tabla {t.via_tabla} no tiene la columna "
                                 f"{decl.columna} (la de «dimension»)")  # fmt: skip
    return list(dict.fromkeys(problemas))


def _valores_que_faltan(cur, decl: RlsL9) -> list[str]:
    """Cada rol de «roles» cuyo valor no está en la columna de la dimensión, con su línea (T11,
    experto I2): vería cero filas y el recuento cuadraría en falso. Sin el valor ni recuentos.
    Nada si la columna no existe (_columnas_que_faltan ya lo dice)."""
    from psycopg import sql

    cur.execute(
        "select 1 from pg_attribute where attrelid = to_regclass(%s) and attname = %s "
        "and attnum > 0 and not attisdropped and has_table_privilege(attrelid, 'SELECT')",
        (decl.dimension, decl.columna),
    )
    if cur.fetchone() is None:  # sin la columna o sin poder leerla: ya se dice por otro lado
        return []
    consulta = sql.SQL("select 1 from {t} where {c}::text = %s limit 1").format(
        t=_tabla_sql(decl.dimension), c=sql.Identifier(decl.columna)
    )
    problemas = []
    for rol, valor in decl.roles.items():
        cur.execute(consulta, (str(valor),))
        if cur.fetchone() is None:
            aqui = decl.donde_roles.get(rol, "l9.yml")
            problemas.append(
                f"{aqui}: el valor del rol {rol} no está en {decl.dimension}.{decl.columna}: "
                "escríbelo tal como está en tus datos (mayúsculas, tildes, espacios)"
            )
    return problemas


def _antes_de_aplicar(con, decl: RlsL9, sql: str = "") -> list[str]:
    """Lo que se mira en el catálogo antes de aplicar nada: el lector existe (o lo crea rls.sql),
    cada tabla existe y no es una vista, tiene las columnas que dice l9.yml y eres su dueño, y
    puedes crear los roles que faltan (CREATEROLE)."""
    problemas = []
    malas: set[str] = set()
    with con.cursor() as cur:
        problemas += _lector_que_falta(cur, decl, sql)
        cur.execute("select rolsuper, rolcreaterole from pg_roles where rolname = current_user")
        superusuario, crea_roles = cur.fetchone()
        lineas = {t.tabla: t.linea for t in decl.tablas}
        for tabla in _todas(decl):
            aqui = f"l9.yml, línea {lineas[tabla]}" if tabla in lineas else "l9.yml"
            cur.execute(
                "select c.relkind, pg_has_role(current_user, c.relowner, 'MEMBER') "
                "from pg_class c where c.oid = to_regclass(%s)",
                (tabla,),
            )
            fila = cur.fetchone()
            if fila is None:
                mensaje = (
                    f"no encuentro la tabla {tabla} en tu base (¿está construido tu modelo, make "
                    "dbt en el L4?)"
                )
            elif fila[0] in ("v", "m"):
                mensaje = (
                    f"{tabla} es una vista: la seguridad por filas no se pone en una vista, y una "
                    "vista sin security_invoker = true muestra todas las filas a quien la lee; "
                    "declara la tabla de la que lee (y crea la vista WITH (security_invoker = "
                    "true)) o materialízala como tabla en dbt"
                )
            elif fila[0] not in ("r", "p"):
                mensaje = f"{tabla} no es una tabla: la seguridad por filas va en tablas"
            elif not (superusuario or fila[1]):
                mensaje = (
                    f"no eres dueño de {tabla}: activar la seguridad por filas y crear políticas "
                    "es cosa del dueño; pide que te la cedan (ALTER TABLE … OWNER TO <tu "
                    "usuario>) o que lo aplique él"
                )
            else:
                continue
            if fila is None or fila[0] not in ("r", "p"):
                malas.add(tabla)
            problemas.append(f"{aqui}: {mensaje}")
        problemas += _columnas_que_faltan(cur, decl, malas)
        if decl.dimension not in malas:
            problemas += _valores_que_faltan(cur, decl)
        cur.execute(
            "select rolname from pg_roles where rolname = any(%s)", ([*decl.roles, decl.lector],)
        )
        existen = {r for (r,) in cur.fetchall()}
    if set([*decl.roles, decl.lector]) - existen and not (superusuario or crea_roles):
        problemas.append(
            "tu usuario no puede crear roles (CREATEROLE) y faltan roles de l9.yml: pide a quien "
            "administra la base que te lo dé (ALTER ROLE <tu usuario> CREATEROLE) o que cree él "
            "los roles"
        )
    return problemas


def estado_rls(con, decl: RlsL9) -> tuple[set[str], set[tuple[str, str]], set[str], set[str]]:
    """Los roles de l9.yml que existen, las políticas de sus tablas, cuáles tienen la seguridad
    por filas activada (ENABLE o FORCE) y las ranuras de replicación. Solo nombres: ningún
    dato."""
    tablas = _todas(decl)
    with con.cursor() as cur:
        cur.execute(
            "select rolname from pg_roles where rolname = any(%s)", ([*decl.roles, decl.lector],)
        )
        roles = {r for (r,) in cur.fetchall()}
        cur.execute(
            "select polrelid::regclass::text, polname from pg_policy where polrelid = any("
            "select to_regclass(x) from unnest(%s::text[]) x)",
            (tablas,),
        )
        politicas = {(t, p) for t, p in cur.fetchall()}
        cur.execute(
            "select oid::regclass::text from pg_class where (relrowsecurity or relforcerowsecurity)"
            " and oid = any(select to_regclass(x) from unnest(%s::text[]) x)",
            (tablas,),
        )
        activas = {t for (t,) in cur.fetchall()}
        cur.execute("select slot_name from pg_replication_slots")
        ranuras = {r for (r,) in cur.fetchall()}
    return roles, politicas, activas, ranuras


def nada_persiste(con, decl: RlsL9, antes) -> list[str]:
    """Que no queda nada de lo que no estaba antes («antes», de estado_rls): ningún rol de
    l9.yml, ninguna política en sus tablas, ninguna seguridad por filas activada y ninguna
    ranura de replicación (no es de ninguna transacción: el ROLLBACK no la borra)."""
    roles, politicas, activas, ranuras = estado_rls(con, decl)
    problemas = [
        f"queda el rol {r} en tu base: bórralo (drop owned by {r}; drop role {r};)"
        for r in sorted(roles - antes[0])
    ]
    problemas += [
        f"queda la política {p} en {t}: bórrala (drop policy {p} on {t};)"
        for t, p in sorted(politicas - antes[1])
    ]
    problemas += [
        f"queda la seguridad por filas activada en {t}: desactívala (alter table {t} no force row "
        f"level security; alter table {t} disable row level security;)"
        for t in sorted(activas - antes[2])
    ]
    problemas += [
        f"queda la ranura de replicación {r} en tu base: bórrala (select "
        f"pg_drop_replication_slot('{r}');)"
        for r in sorted(ranuras - antes[3])
    ]
    return problemas


def _motivo(exc: BaseException) -> str:
    """Por qué no se aplica una sentencia del fichero: una columna que no existe, con su nombre
    (comprobar_rls lo completa con la tabla, o lo calla si es un valor sin comillas); lo demás,
    la primera línea del error, sin literales."""
    import psycopg

    m = re.search(r'column "?([^"\s]+)"? does not exist', str(exc))
    if isinstance(exc, psycopg.errors.UndefinedColumn) and m:
        return f"la columna {m[1]} no existe"
    return _primera(exc)


def _columna_que_falta(problema: str, sentencias: list[Sentencia], decl: RlsL9) -> str:
    """El motivo de _aplicar con una columna que no existe, con el fichero, la línea y la tabla
    de la sentencia; si la «columna» es uno de tus valores (escrito sin comillas), sin nombrarla.
    Cualquier otro motivo, tal cual."""
    m = re.fullmatch(r"(?:no se aplica|no es idempotente): la columna (\S+) no existe "
                     r"\(línea (\d+)\)", problema)  # fmt: skip
    if not m:
        return problema
    columna, n = m[1], int(m[2])
    s = next((s for s in sentencias if s.linea == n), None)
    t = re.search(r"\bON\s+([\w.\"$]+)", s.texto, re.I) if s else None
    tabla = t[1] if t else "su tabla"
    donde_ = f"{decl.fichero.name}, línea {n}"
    if columna.rsplit(".", 1)[-1].lower() in {str(v).lower() for v in decl.roles.values()}:
        return (f"{donde_}: una política de {tabla} compara con un valor sin comillas, que "
                "PostgreSQL toma por una columna: escríbelo entre comillas ('…')")  # fmt: skip
    return (f"{donde_}: la columna {columna} no existe en {tabla} (ni en las tablas de su "
            "subconsulta): revisa la política")  # fmt: skip


def _crea_rol(sql: str, rol: str) -> bool:
    """Si rls.sql crea el rol «rol» (CREATE ROLE, suelto o en un DO), sin contar comentarios."""
    try:
        sentencias = _partir(sql)
        texto = " ".join(s.texto + " " + " ".join(s.cuerpos) for s in sentencias)
    except SinCerrar:
        texto = sql
    patron = rf'CREATE\s+ROLE\s+"?{re.escape(rol)}"?(?![\w$])'
    return re.search(patron, texto, re.I) is not None


def _lector_que_falta(cur, decl: RlsL9, sql: str) -> list[str]:
    """El lector de l9.yml, si no existe en tu base y rls.sql no lo crea: con su línea."""
    cur.execute("select 1 from pg_roles where rolname = %s", (decl.lector,))
    if cur.fetchone() is not None or _crea_rol(sql, decl.lector):
        return []
    return [
        f"{decl.donde_lector}: el rol lector {decl.lector} de l9.yml no existe en la base: "
        "créalo en tu rls.sql, o pon en «lector» el rol con el que lee tu herramienta"
    ]


def _filas_como(conexion, cur, rol: str, tabla: str) -> int | None:
    """Cuántas filas de «tabla» ve «rol» (SET LOCAL ROLE, en un punto de guardado), o None si
    no puede leerla (o tu usuario no puede ser ese rol)."""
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


def roles_sin_set_role(cur, roles: Iterable[str]) -> list[str]:
    """Los roles de «roles» que existen y que tu usuario no puede adoptar con SET ROLE (sin el
    permiso SET sobre ellos: por ejemplo, los que crea un usuario con CREATEROLE sin ser
    superusuario, desde PostgreSQL 16), en orden. Sin ese permiso, el kit no puede mirar lo que
    ve el rol. Un superusuario puede adoptarlos todos."""
    cur.execute(
        "select rolname from pg_roles where rolname = any(%s) "
        "and not pg_has_role(current_user, oid, 'SET') order by 1",
        (list(roles),),
    )
    return [r for (r,) in cur.fetchall()]


def comprobar_rls(con, sql: str, decl: RlsL9, avisos: list[str] | None = None) -> list[str]:
    """Problemas de tu RLS: el texto (revisar_texto_rls), el catálogo (_antes_de_aplicar) y, si
    todo eso está bien, el fichero aplicado dos veces dentro de una transacción que siempre se
    revierte (BEGIN y ROLLBACK explícitos, una sentencia cada vez: si una cierra la transacción,
    se para ahí), con lo que ve cada rol. Al final, que no queda nada (nada_persiste). Añade a
    «avisos» lo que no es un fallo. Los recuentos se comparan, nunca se devuelven."""
    import psycopg
    from psycopg.pq import TransactionStatus

    avisos = [] if avisos is None else avisos
    problemas = revisar_texto_rls(sql, [*decl.roles, decl.lector])
    if problemas:
        return problemas
    estaba = con.autocommit
    con.autocommit = True  # sin transacciones implícitas de psycopg: solo las nuestras
    problemas = _antes_de_aplicar(con, decl, sql)
    if problemas:
        con.autocommit = estaba
        return problemas
    antes = estado_rls(con, decl)
    sentencias = _partir(sql)
    cur = con.cursor()
    try:
        cur.execute("BEGIN")
        cur.execute(f"SET LOCAL lock_timeout = '{ESPERA_BLOQUEO}'")
        cur.execute(f"SET LOCAL statement_timeout = '{ESPERA_SENTENCIA}'")
        cur.execute("select pg_current_xact_id()::text")
        (xact,) = cur.fetchone()
        otros = _otros_lectores(
            con, cur, [t.tabla for t in decl.tablas], [*decl.roles, decl.lector]
        )
        for que in ("no se aplica", "no es idempotente"):  # dos veces
            if problema := _aplicar(con, cur, sentencias, que, xact):
                problemas = [con_remedio(_columna_que_falta(problema, sentencias, decl))]
                break
        else:
            if sin_set := roles_sin_set_role(cur, [*decl.roles, decl.lector]):
                avisos.append(
                    f"tu usuario no puede adoptar con SET ROLE: {', '.join(sin_set)} (grant "
                    "<rol> to <tu usuario>): el kit no ve lo que ve ese rol"
                )
            problemas = _revisar_en_la_transaccion(con, cur, decl, avisos)
            problemas += [
                f"{rol} deja de ver filas de {tabla} que veía antes: también lee la tabla (mira "
                "\\dp) y necesita su política"
                for (tabla, rol), antes_n in otros.items()
                if (_filas_como(con, cur, rol, tabla) or 0) < antes_n
            ]
    except psycopg.errors.LockNotAvailable:
        problemas = [BLOQUEO]
    except psycopg.errors.QueryCanceled:
        problemas = [f"una sentencia tarda más de {ESPERA_SENTENCIA}: repite cuando tu base esté "
                     "libre"]  # fmt: skip
    finally:
        if con.info.transaction_status != TransactionStatus.IDLE:
            cur.execute("ROLLBACK")  # siempre, también tras un error
        cur.close()
    try:
        problemas += nada_persiste(con, decl, antes)
    finally:
        con.autocommit = estaba
    return problemas


def _como_rol(con, cur, rol: str, consulta) -> list[tuple]:
    """Las filas de «consulta» como «rol» (SET LOCAL ROLE, en un punto de guardado: un error no
    deshace lo anterior)."""
    from psycopg import Error, sql

    cur.execute("SAVEPOINT l9_rol")
    try:
        cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol)))
        cur.execute(consulta)
        filas = cur.fetchall()
    except Error:
        cur.execute("ROLLBACK TO SAVEPOINT l9_rol")  # deshace también el SET LOCAL ROLE
        raise
    cur.execute("RESET ROLE")
    cur.execute("RELEASE SAVEPOINT l9_rol")
    return filas


def _consulta(t, decl: RlsL9):
    """Recuento por valor de la columna (las tablas con «columna») o por clave (las de «via»)."""
    from psycopg import sql

    columna = t.columna or t.via_clave
    return sql.SQL("select {c}::text, count(*) from {t} group by 1").format(
        c=sql.Identifier(columna), t=_tabla_sql(t.tabla)
    )


def _por_valor(filas: list[tuple], t, mapas: dict[str, dict]) -> dict:
    """{valor: filas}: en las tablas de «via», cada clave pasa a su valor en la dimensión (None
    si no está)."""
    salida: dict = {}
    for clave, n in filas:
        valor = mapas[t.via_tabla].get(clave) if t.via_tabla else clave
        salida[valor] = salida.get(valor, 0) + int(n)
    return salida


def _revisar_en_la_transaccion(con, cur, decl: RlsL9, avisos: list[str]) -> list[str]:
    from psycopg import errors, sql

    problemas: list[str] = []
    roles, lector = decl.roles, decl.lector
    cur.execute(
        "select rolname, rolbypassrls, rolsuper from pg_roles where rolname = any(%s)",
        ([*roles, lector],),
    )
    atributos = {r: (b, s) for r, b, s in cur.fetchall()}
    if lector not in atributos:
        problemas.append(f"no existe el rol {lector} (lector en l9.yml): créalo en tu rls.sql, o "
                         "pon en «lector» el rol con el que lee tu herramienta")  # fmt: skip
    for r in roles:
        if r not in atributos:
            problemas.append(f"falta el rol {r} (roles en l9.yml): créalo en tu rls.sql")
        elif any(atributos[r]):
            problemas.append(f"el rol {r} se salta la seguridad por filas (BYPASSRLS o SUPERUSER)")
    if problemas:
        return problemas
    mapas: dict[str, dict] = {}
    for t in decl.tablas:
        if t.via_tabla and t.via_tabla not in mapas:
            cur.execute(
                sql.SQL("select {k}::text, {c}::text from {t}").format(
                    k=sql.Identifier(t.via_clave), c=sql.Identifier(decl.columna),
                    t=_tabla_sql(t.via_tabla),
                )
            )  # fmt: skip
            mapas[t.via_tabla] = dict(cur.fetchall())
    for t in decl.tablas:
        cur.execute(
            "select c.relrowsecurity, pg_get_userbyid(c.relowner) from pg_class c "
            "where c.oid = to_regclass(%s)",
            (t.tabla,),
        )
        activa, dueno = cur.fetchone()
        if not activa:
            problemas.append(
                f"{t.tabla} sin ENABLE ROW LEVEL SECURITY: sus políticas no se aplican"
            )
        cur.execute(_consulta(t, decl))
        todo = _por_valor(cur.fetchall(), t, mapas)
        total = sum(todo.values())
        for rol, valor in roles.items():
            try:
                suyo = _por_valor(_como_rol(con, cur, rol, _consulta(t, decl)), t, mapas)
            except errors.InsufficientPrivilege:
                problemas.append(f"{rol} no puede leer {t.tabla} (USAGE en su esquema y SELECT)")
                continue
            if set(suyo) - {str(valor)}:
                problemas.append(f"{rol} ve filas de otro valor de {decl.columna} en {t.tabla}")
            elif sum(suyo.values()) != todo.get(str(valor), 0):
                problemas.append(f"{rol} no ve todas las filas de su valor en {t.tabla}")
        for rol, quien, por_que in (
            (lector, "el lector", "tu herramienta dejaría de ver filas: dale SELECT y una "
             f"política que lo vea todo (CREATE POLICY … FOR SELECT TO {lector} USING (true))"),
            (dueno, "el dueño", "dbt dejaría de ver lo que construye: con FORCE ROW LEVEL "
             "SECURITY el dueño también queda sujeto; quita el FORCE o dale una política que lo "
             "vea todo"),
        ):  # fmt: skip
            try:
                n = sum(_por_valor(_como_rol(con, cur, rol, _consulta(t, decl)), t, mapas).values())
            except errors.InsufficientPrivilege:
                n = -1
            if n != total:
                problemas.append(f"{quien} {rol} no ve todas las filas de {t.tabla}: {por_que}")
    problemas += _privilegios_de_mas(cur, decl)
    cur.execute(
        sql.SQL("select count(distinct {c}) from {t}").format(
            c=sql.Identifier(decl.columna), t=_tabla_sql(decl.dimension)
        )
    )
    if cur.fetchone()[0] < 2:
        avisos.append(f"{decl.dimension}.{decl.columna} tiene un solo valor: la RLS no protege "
                      "nada todavía (cada rol vería lo mismo que el lector)")  # fmt: skip
    return problemas


# Las relaciones que un rol de «roles» puede leer fuera de las de l9.yml (T11, experto I3), con la
# columna de la dimensión o una vista sobre una tabla protegida. Una vista se ejecuta con los
# permisos de su dueño, al que no se aplica la RLS sin FORCE, salvo con security_invoker = true
# (PostgreSQL ≥ 15): sin eso, muestra todas las filas a quien la lee.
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
    "exists(select 1 from pg_attribute a where a.attrelid = c.oid and a.attnum > 0 "
    " and not a.attisdropped and a.attname = %s), "
    f"{DEPENDE_DE}, "
    "c.relkind = 'v' and coalesce(array_to_string(c.reloptions, ',') "
    " ~* 'security_invoker=(true|on|yes|1)', false) "
    "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
    "where c.relkind in ('r', 'v', 'm', 'p', 'f') "
    "and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname !~ '^pg_toast' "
    "and not exists (select 1 from unnest(%s::text[]) x where to_regclass(x) = c.oid) "
    "and has_schema_privilege(%s, n.oid, 'USAGE') "
    "and has_table_privilege(%s, c.oid, 'SELECT') order by 1"
)


def _privilegios_de_mas(cur, decl: RlsL9) -> list[str]:
    """FALLO por cada relación fuera de l9.yml que un rol de «roles» puede leer y que deja ver
    otros valores: con la columna de la dimensión o una vista sobre una de tus tablas sin
    security_invoker. Una vista con security_invoker aplica la RLS de sus tablas."""
    protegidas = [t.tabla for t in decl.tablas]
    problemas = []
    for rol in decl.roles:
        cur.execute(_LEGIBLES, (decl.columna, protegidas, _todas(decl), rol, rol))
        for t, con_columna, vista_de, invocadora in cur.fetchall():
            if invocadora:
                continue
            if vista_de:
                motivo = f"es una vista sobre {vista_de} sin security_invoker = true"
            elif con_columna:
                motivo = f"tiene la columna {decl.columna}"
            else:
                continue
            problemas.append(
                f"{rol} puede leer {t}, que no tiene RLS y deja ver otros valores ({motivo}): "
                "no le des SELECT en ella"
            )
    return problemas


def conectar_rls():
    """Tu conexión de make (las variables PROYECTO_* del kit del L3), sin solo lectura: la usa
    comprobar_rls, que lo hace todo dentro de una transacción que revierte siempre."""
    import psycopg

    return psycopg.connect(
        **parametros_conexion(), connect_timeout=10, options=TIEMPO_RLS, autocommit=True
    )


def _lector_sin_aplicar(decl: RlsL9) -> list[str]:
    """_lector_que_falta cuando rls.sql no pasa del texto (un GRANT a un lector que no es el de
    l9.yml, por ejemplo): con su propia conexión, sin ejecutar nada del fichero. Si no se puede
    mirar, nada (el texto ya dice lo suyo)."""
    import psycopg

    try:
        sql = decl.fichero.read_text(encoding="utf-8")
        con = conectar_rls()
    except (OSError, UnicodeDecodeError, Problema, psycopg.Error):
        return []
    try:
        with con.cursor() as cur:
            return _lector_que_falta(cur, decl, sql)
    except psycopg.Error:
        return []
    finally:
        con.close()


def comprobar(l9, con_base: bool) -> list[Veredicto]:
    """El texto de rls.sql y, con la base, su aplicación en una transacción revertida."""
    import psycopg

    decl: RlsL9 = l9.rls
    sql, h = texto_rls(decl.fichero, [*decl.roles, decl.lector])
    if sql is None:
        if con_base and h and not any(x.sin_completar for x in h):
            h = [_fallo(PARTE, p) for p in _lector_sin_aplicar(decl)] + h
        return h
    nombre = decl.fichero.name
    if not con_base:
        n = len(_partir(sql))
        return [_ok(PARTE, f"{nombre}: {n} sentencias admitidas (sin aplicar: --sin-base)")]
    try:
        con = conectar_rls()
    except (Problema, psycopg.Error) as exc:
        return [_fallo("base", error_de_base(exc))]
    avisos: list[str] = []
    print("Comprobando la RLS en una transacción que se revierte…", flush=True)
    try:
        problemas = comprobar_rls(con, sql, decl, avisos)
    except psycopg.Error as exc:  # una sola línea, sin traza ni valores
        problemas = [f"no se ha podido comprobar en tu base ({_primera(exc)})"]
    finally:
        con.close()
    h = [_fallo(PARTE, p) for p in problemas] + [_aviso(PARTE, a) for a in avisos]
    if not problemas:
        h.insert(0, _ok(PARTE, f"{nombre} aplicado dos veces en una transacción que se revierte: "
                               f"cada rol ve solo su valor en sus {len(decl.tablas)} tablas; el "
                               "lector y el dueño, todo; no queda nada"))  # fmt: skip
    return h


def main(argv: list[str] | None = None) -> int:
    return main_parte(PARTE, argv, "Comprueba tu rls.sql en una transacción que se revierte",
                      comprobar)  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
