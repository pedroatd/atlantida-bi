"""La alerta de tu proyecto (make alerta): lee alerta.yml (la copia de plantillas/alerta.yml),
comprueba su forma y la evalúa sobre tus datos, en una sesión de solo lectura.

La forma: un nombre, el actor que la recibe, el gráfico de panel.yml en el que se apoya, la
consulta (una sola consulta select que devuelve un número: como en Superset, sin with ni
comentarios delante), el operador, el umbral y el histórico: «sql_periodo», la misma consulta
para un periodo dado (con el parámetro %(periodo)s), y «periodos», una consulta que devuelve tus
periodos cerrados (de ellos, los MAX_PERIODOS últimos).

La evaluación: con el último dato, si saltaría; y en tus periodos cerrados, en cuántos saltaría.
Si salta en todos o en ninguno, da un AVISO para contrastarlo con la frecuencia que esperabas al
justificar el umbral; con menos de MIN_PERIODOS_UMBRAL periodos, el AVISO es que son pocos. Nunca
muestra el valor de la consulta, solo si saltaría y cuántas veces."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from comun import (
    Conexion,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _hueco,
    _ok,
    donde,
    error_de_base,
    lineas_yaml,
    main_parte,
    marcas,
    no_es_yaml,
    validar_sql,
)
from panel_kit import claves_de_graficos

PARTE = "alerta"
PLANTILLA = "plantillas/alerta.yml"
MAX_PERIODOS = 24
# Con menos periodos cerrados, «0 de N» o «N de N» dicen poco: con 0 saltos en N periodos, la
# frecuencia compatible (al 95 %) llega a ~3/N (la «regla del tres»): con 12, a uno de cada
# cuatro. Por debajo, el AVISO es que hay pocos periodos para contrastar el umbral.
MIN_PERIODOS_UMBRAL = 12
CLAVES = ("nombre", "actor", "grafico", "sql", "operador", "umbral", "historico")
OPERADORES = {
    ">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
}  # fmt: skip
PARAMETRO = "%(periodo)s"
SOLO_SELECT = (
    "una alerta necesita una consulta select: empieza por select, sin with ni comentarios "
    "delante, como en Superset"
)
SIN_HISTORICO = (
    f"falta «historico» con «sql_periodo» (la misma consulta con {PARAMETRO}) y «periodos» (una "
    "consulta con tus periodos cerrados)"
)
SALTARIA, NO_SALTARIA, SIN_DATO = "saltaría", "no saltaría", "no se puede evaluar (sin dato)"


@dataclass(frozen=True)
class Alerta:
    fichero: str
    nombre: str
    sql: str
    operador: str
    umbral: float
    sql_periodo: str
    periodos: str
    lineas: dict


def _texto(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def _empieza_por_select(sql: str) -> bool:
    return sql.lstrip().lower().startswith("select")


def leer_alerta(ruta: Path, graficos: set[str] | None) -> tuple[Alerta | None, list[Veredicto]]:
    """alerta.yml con su forma: (Alerta, []) o (None, hallazgos). «graficos»: las claves de
    panel.yml, o None si no se puede leer."""
    nombre = ruta.name
    if not ruta.is_file():
        return None, [_hueco(PARTE, nombre, f"no lo encuentro: cópialo de {PLANTILLA} y cambia "
                                            "cada COMPLETA")]  # fmt: skip
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    huecos = [_hueco(PARTE, f"{nombre}, línea {n}", pista) for n, pista in marcas(texto)]
    if huecos:
        return None, huecos
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(PARTE, no_es_yaml(nombre, texto, exc))]
    if not isinstance(datos, dict):
        return None, [_fallo(PARTE, f"{nombre}: es un mapa con {', '.join(CLAVES)}")]
    lineas = lineas_yaml(texto)

    def en(*r) -> str:
        return donde(nombre, lineas, *r)

    h = []
    for k in datos:
        if k not in CLAVES:
            h.append(_fallo(PARTE, f"{en(k)}: la clave «{k}» no se admite ({', '.join(CLAVES)})"))
    for k, que in (("nombre", "el nombre de tu alerta"), ("actor", "quién la recibe")):
        if not _texto(datos.get(k)):
            h.append(_fallo(PARTE, f"{en(k)}: falta «{k}»: {que}"))
    grafico = datos.get("grafico")
    if graficos is None:
        h.append(_fallo(PARTE, f"{en('grafico')}: no puedo comprobar «grafico»: arregla antes "
                               "panel.yml"))  # fmt: skip
    elif grafico not in graficos:
        h.append(_fallo(PARTE, f"{en('grafico')}: el gráfico «{grafico}» no está en panel.yml: la "
                               "alerta se apoya en un gráfico de tu panel"))  # fmt: skip
    sql = datos.get("sql")
    if not _texto(sql):
        h.append(_fallo(PARTE, f"{en('sql')}: falta «sql»: la consulta que devuelve un número"))
    elif not _empieza_por_select(sql):
        h.append(_fallo(PARTE, f"{en('sql')}: {SOLO_SELECT}"))
    elif motivo := validar_sql(sql):
        h.append(_fallo(PARTE, f"{en('sql')}: «sql»: {motivo}"))
    if datos.get("operador") not in OPERADORES:
        *otros, ultimo = (f'"{o}"' for o in OPERADORES)
        mensaje = (f"«operador» vacío o no válido: escríbelo entre comillas, uno de "
                   f"{', '.join(otros)} o {ultimo}")  # fmt: skip
        h.append(_fallo(PARTE, f"{en('operador')}: {mensaje}"))
    umbral = datos.get("umbral")
    if isinstance(umbral, bool) or not isinstance(umbral, (int, float)):
        h.append(_fallo(PARTE, f"{en('umbral')}: «umbral» es un número"))
    historico = datos.get("historico")
    sql_periodo = historico.get("sql_periodo") if isinstance(historico, dict) else None
    periodos = historico.get("periodos") if isinstance(historico, dict) else None
    if not (_texto(sql_periodo) and _texto(periodos)):
        h.append(_fallo(PARTE, f"{en('historico')}: {SIN_HISTORICO}"))
    else:
        aqui = en("historico", "sql_periodo")
        if PARAMETRO not in sql_periodo:
            h.append(_fallo(PARTE, f"{aqui}: «sql_periodo» lleva el parámetro {PARAMETRO}: la "
                                   "misma consulta, para un periodo"))  # fmt: skip
        elif not _empieza_por_select(sql_periodo):
            h.append(_fallo(PARTE, f"{aqui}: «sql_periodo»: {SOLO_SELECT}"))
        elif motivo := validar_sql(sql_periodo):
            h.append(_fallo(PARTE, f"{aqui}: «sql_periodo»: {motivo}"))
        if motivo := validar_sql(periodos):
            h.append(_fallo(PARTE, f"{en('historico', 'periodos')}: «periodos»: {motivo}"))
    if h:
        return None, h
    alerta = Alerta(nombre, datos["nombre"], sql, datos["operador"], umbral, sql_periodo,
                    periodos, lineas)  # fmt: skip
    return alerta, []


def con_porcentajes(sql: str) -> str:
    """sql_periodo lista para ejecutar con parámetros: %(periodo)s y un %% ya escrito se quedan;
    cualquier otro % (like 'H%') se dobla, para que psycopg no lo tome por un parámetro."""
    return re.sub(r"%\(periodo\)s|%%|%", lambda m: m[0] if len(m[0]) > 1 else "%%", sql)


def _ejecutar(con, consulta: str, parametros=None) -> tuple[list[str], list[tuple]]:
    """Una consulta en una transacción de solo lectura que se revierte, por el protocolo
    extendido (prepare=True: el servidor rechaza varias sentencias en una)."""
    with con.transaction(force_rollback=True), con.cursor() as cur:
        cur.execute("set transaction read only")  # además de la sesión
        cur.execute(consulta, parametros, prepare=True)
        columnas = [d.name for d in cur.description or []]
        return columnas, (cur.fetchall() if cur.description else [])


def _numero(columnas, filas) -> tuple[Decimal | None, str | None]:
    """(valor, problema) del resultado de una consulta de alerta: una fila y una columna, un
    número o nulo."""
    if len(columnas) != 1 or len(filas) > 1:
        return None, "devuelve más de un valor: una alerta devuelve un solo número"
    valor = filas[0][0] if filas else None
    if valor is None:
        return None, None
    if isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal)):
        return None, "no devuelve un número"
    return Decimal(str(valor)), None


def evaluar(con, a: Alerta) -> list[Veredicto]:
    """Con el último dato y en tus periodos cerrados (los MAX_PERIODOS últimos): si saltaría y
    en cuántos, con los AVISO de avisos_del_historico."""
    import psycopg

    def en(*r) -> str:
        return donde(a.fichero, a.lineas, *r)

    salta = OPERADORES[a.operador]
    umbral = Decimal(str(a.umbral))
    try:
        valor, problema = _numero(*_ejecutar(con, a.sql))
        if problema:
            return [_fallo(PARTE, f"{en('sql')}: «sql» {problema}")]
        ultimo = SIN_DATO if valor is None else (SALTARIA if salta(valor, umbral) else NO_SALTARIA)
        columnas, filas = _ejecutar(con, a.periodos)
        if len(columnas) != 1:
            return [_fallo(PARTE, f"{en('historico', 'periodos')}: «periodos» devuelve una sola "
                                  "columna: tus periodos cerrados")]  # fmt: skip
        todos = [f[0] for f in filas if f[0] is not None]
        if not todos:
            return [_fallo(PARTE, f"{en('historico', 'periodos')}: «periodos» no devuelve ningún "
                                  "periodo cerrado")]  # fmt: skip
        try:
            todos = sorted(dict.fromkeys(todos))
        except TypeError:
            todos = list(dict.fromkeys(todos))
        usados = todos[-MAX_PERIODOS:]
        k = n = sin_dato = 0
        for periodo in usados:
            consulta = con_porcentajes(a.sql_periodo)
            v, problema = _numero(*_ejecutar(con, consulta, {"periodo": periodo}))
            if problema:
                aqui = en("historico", "sql_periodo")
                return [_fallo(PARTE, f"{aqui}: «sql_periodo» {problema}")]
            if v is None:
                sin_dato += 1
                continue
            n += 1
            k += bool(salta(v, umbral))
    except psycopg.errors.QueryCanceled:
        return [_fallo(PARTE, f"{a.fichero}: una consulta tarda más de 60 s")]
    except psycopg.Error as exc:
        return [_fallo(PARTE, f"{a.fichero}: {error_de_base(exc)}")]
    if n == 0:
        return [_fallo(PARTE, f"{en('historico', 'sql_periodo')}: ningún periodo cerrado tiene "
                              "dato: revisa «sql_periodo» y «periodos»")]  # fmt: skip
    detalle = f"saltaría en {k} de {n}"
    if len(todos) > MAX_PERIODOS:
        detalle += f" (los {MAX_PERIODOS} últimos de {len(todos)})"
    if sin_dato:
        detalle += f"; {sin_dato} sin dato"
    h = [_ok(PARTE, f"{a.fichero}: con el último dato, {ultimo}; en tus periodos cerrados, "
                    f"{detalle}")]  # fmt: skip
    return h + [_aviso(PARTE, x) for x in avisos_del_historico(a.fichero, k, n)]


def avisos_del_historico(fichero: str, k: int, n: int) -> list[str]:
    """Los AVISO de una alerta que saltaría en k de n periodos cerrados con dato. Con menos de
    MIN_PERIODOS_UMBRAL, que son pocos para contrastar; si no, «N de N» o «0 de N», que se
    contrastan con la frecuencia esperada al justificar el umbral (nunca se mueve el número para
    quitar el aviso)."""
    revisa = ("Revisa la justificación del umbral (el coste de cada error) y lo que mide; si los "
              "mantienes, explica en tu nota por qué")  # fmt: skip
    encaja = "¿encaja con la frecuencia que esperabas al justificar el umbral?"
    if n < MIN_PERIODOS_UMBRAL:
        return [f"{fichero}: pocos periodos cerrados para contrastar el umbral ({n}, menos de "
                f"{MIN_PERIODOS_UMBRAL}): explica en tu nota con qué frecuencia esperas que "
                "salte"]  # fmt: skip
    if k == n:
        return [f"{fichero}: saltaría en todos tus periodos cerrados ({k} de {n}): una alerta "
                f"que siempre salta deja de mirarse (fatiga); {encaja} {revisa}"]  # fmt: skip
    if k == 0:
        return [f"{fichero}: no saltaría en ninguno de tus periodos cerrados (0 de {n}): no "
                f"prueba que no salte nunca (con {n} periodos sin saltos, la frecuencia aún "
                f"puede rondar 3 de {n}); {encaja} {revisa}"]  # fmt: skip
    return []


def comprobar(l9, con_base: bool, abrir: Conexion | None = None) -> list[Veredicto]:
    """La forma de alerta.yml y, con la base, su evaluación. «abrir»: la conexión de solo lectura
    que comparte comprobar_l9 (si no, una propia)."""
    alerta, h = leer_alerta(l9.alerta, claves_de_graficos(l9.panel))
    if alerta is None:
        return h
    if not con_base:
        return [_ok(PARTE, f"{alerta.fichero}: su forma y la de su histórico (sin evaluar: "
                           "--sin-base)")]  # fmt: skip
    propia = abrir is None
    abrir = abrir or Conexion()
    try:
        con = abrir()
    except Problema as exc:
        return [_fallo("base", str(exc))]
    try:
        return evaluar(con, alerta)
    finally:
        if propia:
            abrir.cerrar()


def main(argv: list[str] | None = None) -> int:
    return main_parte(PARTE, argv, "Comprueba tu alerta.yml y la evalúa en tus periodos (solo "
                      "lee)", comprobar)  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
