r"""Busca en un SQL de PostgreSQL llamadas a funciones prohibidas (las que ejecutan SQL recibido
como cadena: query_to_xml, ts_stat…). Lo usa SQL_QUERY_MUTATOR de superset_config.py antes de que
la consulta de un gráfico salga hacia el almacén.

Un solo recorrido lineal con el mismo léxico que PostgreSQL: literales '…' (con '' dentro),
E'…' (con escapes \\), U&'…', $etiqueta$…$etiqueta$, identificadores "…" (con "" dentro, y U&"…"
con escapes unicode), comentarios -- y /* … */ anidados. Un nombre prohibido es una llamada si
le sigue "(" o si le precede "." (con espacios o comentarios en medio): PostgreSQL lee x.f como
f(x) para una función de un argumento, p. ej. ('select …'::text).ts_stat. Eso marca también una
columna t.ts_stat (falso positivo aceptado: falla cerrado). Falla cerrado también con un literal
o comentario sin cerrar o con UESCAPE (escape unicode con otro carácter). Sin expresiones
regulares con retroceso: el coste es lineal con cualquier entrada.

Supone standard_conforming_strings = on (lo que trae PostgreSQL y usa el almacén; una métrica no
puede cambiarlo): en '…' la barra \ es un carácter normal. Con off, '\'' no cerraría la cadena.

Sin dependencias: se prueba en el workspace y se copia a la imagen (/app/atlantida)."""

from __future__ import annotations

# Funciones de PostgreSQL que ejecutan SQL recibido como cadena (o leen una tabla, un esquema o la
# base por su nombre). En una métrica, columna o filtro «SQL personalizado» de un gráfico, su
# consulta interna no pasaría por la RLS: Superset solo filtra la consulta exterior. Las usan
# superset_config.py (DISALLOWED_SQL_FUNCTIONS y SQL_QUERY_MUTATOR) y construir.py (alertas).
SQL_DESDE_TEXTO = {
    "query_to_xml", "query_to_xmlschema", "query_to_xml_and_xmlschema",
    "cursor_to_xml", "cursor_to_xmlschema",
    "table_to_xml", "table_to_xmlschema", "table_to_xml_and_xmlschema",
    "schema_to_xml", "schema_to_xmlschema", "schema_to_xml_and_xmlschema",
    "database_to_xml", "database_to_xmlschema", "database_to_xml_and_xmlschema",
    "ts_stat", "ts_rewrite",
}  # fmt: skip
# Solo en Superset: set_config cambia search_path dentro de un SELECT (SQL Lab comprobaría las
# tablas en otro esquema). El almacén no puede retirarla a PUBLIC: la usan clientes y drivers.
SOLO_EN_SUPERSET = {"set_config"}
PROHIBIDAS = SQL_DESDE_TEXTO | SOLO_EN_SUPERSET
# Una sentencia admitida empieza por SELECT o WITH (consultas: gráficos, alertas y SQL Lab). Todo lo
# demás (PREPARE/EXECUTE, DECLARE/FETCH/MOVE, EXPLAIN, DO, CALL, COPY, SET…) se rechaza: en esas
# sentencias Superset no ve tablas que comprobar. SELECT … INTO crea una tabla, y un WITH no puede
# llevar INSERT, UPDATE, DELETE ni MERGE.
INICIO_DE_CONSULTA = {"select", "with"}
MODIFICAN = {"insert", "update", "delete", "merge"}
SIN_CERRAR = "(literal o comentario sin cerrar)"
UESCAPE = "(UESCAPE)"
_ESPACIO = " \t\n\r\f\v"


def _inicio_identificador(c: str) -> bool:
    return c.isalpha() or c == "_" or ord(c) >= 0x80


def _sigue_identificador(c: str) -> bool:
    return c.isalnum() or c in "_$" or ord(c) >= 0x80


def _unicode(texto: str) -> str:
    """Escapes por omisión de U&"…": \\XXXX, \\+XXXXXX y \\\\."""
    salida, i = [], 0
    while i < len(texto):
        c = texto[i]
        if c == "\\" and texto[i + 1 : i + 2] == "\\":
            salida.append("\\")
            i += 2
        elif c == "\\" and texto[i + 1 : i + 2] == "+":
            try:
                salida.append(chr(int(texto[i + 2 : i + 8], 16)))
            except ValueError:
                salida.append(c)
                i += 1
                continue
            i += 8
        elif c == "\\":
            try:
                salida.append(chr(int(texto[i + 1 : i + 5], 16)))
            except ValueError:
                salida.append(c)
                i += 1
                continue
            i += 5
        else:
            salida.append(c)
            i += 1
    return "".join(salida)


def fichas(sql: str) -> list[tuple[str, str]]:
    """Fichas significativas en orden: ("id", nombre en minúsculas), ("str", "") o ("op", c).
    Espacios y comentarios no generan ficha. Lanza ValueError si algo queda sin cerrar."""
    n, i, salida = len(sql), 0, []
    while i < n:
        c = sql[i]
        if c in _ESPACIO:
            i += 1
        elif c == "-" and sql.startswith("--", i):
            while i < n and sql[i] not in "\n\r":
                i += 1
        elif c == "/" and sql.startswith("/*", i):
            nivel, i = 1, i + 2  # PostgreSQL anida los comentarios /* … */
            while nivel:
                if i >= n:
                    raise ValueError(SIN_CERRAR)
                if sql.startswith("*/", i):
                    nivel, i = nivel - 1, i + 2
                elif sql.startswith("/*", i):
                    nivel, i = nivel + 1, i + 2
                else:
                    i += 1
        elif c in "eE" and sql[i + 1 : i + 2] == "'":
            i = _literal(sql, i + 1, barra=True)
            salida.append(("str", ""))
        elif c in "uU" and sql[i + 1 : i + 3] in ("&'", '&"'):
            if sql[i + 2] == "'":
                i = _literal(sql, i + 2, barra=False)
                salida.append(("str", ""))
            else:
                fin = _literal(sql, i + 2, barra=False, comilla='"')
                salida.append(("id", _unicode(sql[i + 3 : fin - 1].replace('""', '"')).lower()))
                i = fin
        elif c == "'":
            i = _literal(sql, i, barra=False)
            salida.append(("str", ""))
        elif c == '"':
            fin = _literal(sql, i, barra=False, comilla='"')
            salida.append(("id", sql[i + 1 : fin - 1].replace('""', '"').lower()))
            i = fin
        elif c == "$":
            j = i + 1
            if j < n and _inicio_identificador(sql[j]):
                j += 1
                while j < n and (sql[j].isalnum() or sql[j] == "_" or ord(sql[j]) >= 0x80):
                    j += 1
            if j < n and sql[j] == "$":  # $$ o $etiqueta$: literal hasta la misma etiqueta
                etiqueta = sql[i : j + 1]
                fin = sql.find(etiqueta, j + 1)
                if fin < 0:
                    raise ValueError(SIN_CERRAR)
                i = fin + len(etiqueta)
                salida.append(("str", ""))
            else:  # $1 (parámetro) u otro uso: un operador más
                salida.append(("op", c))
                i += 1
        elif _inicio_identificador(c):
            j = i + 1
            while j < n and _sigue_identificador(sql[j]):
                j += 1
            salida.append(("id", sql[i:j].lower()))
            i = j
        else:
            salida.append(("op", c))
            i += 1
    return salida


def _literal(sql: str, i: int, barra: bool, comilla: str = "'") -> int:
    """sql[i] es la comilla de apertura; devuelve la posición tras la de cierre."""
    n, j = len(sql), i + 1
    while j < n:
        c = sql[j]
        if barra and c == "\\":
            j += 2
        elif c == comilla:
            if sql[j + 1 : j + 2] == comilla:  # comilla doblada: sigue dentro
                j += 2
            else:
                return j + 1
        else:
            j += 1
    raise ValueError(SIN_CERRAR)


def llamadas(sql: str, prohibidas: set[str]) -> set[str]:
    """Funciones de «prohibidas» (en minúsculas) llamadas en «sql»; falla cerrado."""
    try:
        f = fichas(sql)
    except ValueError as e:
        return {str(e)}
    if not f:
        return set()
    halladas = {
        nombre
        for anterior, (tipo, nombre), siguiente in zip(
            [("op", "")] + f[:-1], f, f[1:] + [("op", "")], strict=True
        )
        if tipo == "id"
        and nombre in prohibidas
        and (siguiente == ("op", "(") or anterior == ("op", "."))
    }
    if any(tipo == "id" and nombre == "uescape" for tipo, nombre in f):
        halladas.add(UESCAPE)
    return halladas


def no_consultas(sql: str) -> list[str]:
    """Problemas de «sql» si no es solo consultas (vacío = todo bien), sentencia a sentencia con el
    mismo léxico (un «;» o una palabra dentro de un literal o un comentario no cuenta). Falla
    cerrado: un literal o comentario sin cerrar es un problema."""
    try:
        f = fichas(sql)
    except ValueError as e:
        return [str(e)]
    sentencias, actual = [], []
    for ficha in f:
        if ficha == ("op", ";"):
            sentencias.append(actual)
            actual = []
        else:
            actual.append(ficha)
    sentencias.append(actual)
    problemas = []
    for n, st in enumerate((x for x in sentencias if x), 1):
        tipo, primera = st[0]
        if tipo != "id" or primera not in INICIO_DE_CONSULTA:
            problemas.append(f"sentencia {n}: solo se admiten consultas, no «{primera}»")
            continue
        palabras = {nombre for t, nombre in st if t == "id"}
        if "into" in palabras:
            problemas.append(f"sentencia {n}: SELECT … into crea una tabla")
        if primera == "with" and palabras & MODIFICAN:
            problemas.append(f"sentencia {n}: WITH con {sorted(palabras & MODIFICAN)}")
    return problemas
