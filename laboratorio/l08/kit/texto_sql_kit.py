"""Construir y validar el conjunto de evaluación de tu texto a SQL, con doble referencia (make
texto-sql).

Tu conjunto (preguntas.yml, el de «texto_sql: preguntas» de l8.yml) tiene preguntas de negocio
sobre la capa semántica del L7 de tu proyecto, cada una con dos respuestas de referencia: la
consulta semántica esperada (métricas, agrupación y periodo, o «rechazo») y una sql escrita a
mano sobre tus marts. Este módulo:

1. comprueba la forma del conjunto: id único, conjunto (desarrollo o prueba), pregunta, esperada
   y sql (una sola consulta select o with; un rechazo no lleva) y los mínimos (MINIMOS);
2. ejecuta cada esperada con MetricFlow (mf query --csv, por mf_sin_red.py, en una copia de tu
   proyecto del L4 y una sesión de solo lectura) y cada sql en una sesión de solo lectura con 60 s
   como mucho, y compara los dos resultados: las mismas columnas (por nombre si coinciden; si no,
   por posición), las mismas filas una vez ordenadas y los números con una tolerancia relativa
   de 1e-9;
3. da la validación por ejecución de cada conjunto: la fracción de sus preguntas (sin los
   rechazos) cuyas dos referencias coinciden. No es la exactitud por ejecución de un traductor
   (aquí no hay ninguno): compara dos referencias escritas a mano. Una que no coincide es un
   FALLO: una de las dos está mal, y un conjunto de evaluación con una referencia mal no sirve
   para medir un traductor.

No evalúa ningún traductor: eso queda para el proyecto final. Sin el kit del L7 (L7_KIT) ni
models/semantic/ en tu proyecto del L4, AVISO («haz antes la transferencia del L7») y esta parte
se salta. La salida dice la pregunta (su id), la columna y recuentos, nunca un valor."""

from __future__ import annotations

import calendar
import csv
import datetime as dt
import math
import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from comprobar_l8 import (
    MARCA,
    HuecoSinCompletar,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _ok,
    _primera,
    copia_del_proyecto,
    de_problema,
    error_de_base,
    explicar_mf,
    kit_l4,
    kit_l7,
    lineas_yaml,
    main_parte,
    marcas,
    mf,
    num,
    parse,
    validar_sql,
)

PARTE = "texto_sql"
CONJUNTOS = ("desarrollo", "prueba")
MINIMOS = {"preguntas": 6, "desarrollo": 2, "prueba": 2, "rechazo": 1, "por_dimension": 1}
MINIMO_TEXTO = {
    "preguntas": "preguntas en total",
    "desarrollo": "preguntas de desarrollo con respuesta (sin contar los rechazos)",
    "prueba": "preguntas de prueba con respuesta (sin contar los rechazos)",
    "rechazo": "rechazos (esperada: rechazo)",
    "por_dimension": "preguntas agrupadas por una dimensión además del tiempo",
}
TIEMPO = re.compile(r"^metric_time(__(day|week|month|quarter|year))?$")
PERIODO = re.compile(r"^(\d{4})(?:\.\.(\d{4})|-(\d{2}))?$")
NOMBRE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
TOLERANCIA = 1e-9
SIN_L7 = (
    "no encuentro el kit del L7 (L7_KIT) ni models/semantic/ en tu proyecto del L4: haz antes la "
    "transferencia del L7 (la capa semántica); salto el texto a SQL"
)


@dataclass(frozen=True)
class Pregunta:
    id: str
    conjunto: str
    linea: int
    rechazo: bool
    metricas: tuple[str, ...] = ()
    agrupar_por: tuple[str, ...] = ()
    periodo: str | None = None
    orden: tuple[str, ...] = ()
    limite: int | None = None
    sql: str | None = None

    @property
    def donde(self) -> str:
        return f"pregunta {self.id} (preguntas.yml, línea {self.linea})"


def periodo_a_fechas(periodo: str) -> tuple[dt.date, dt.date]:
    """Las fechas, ambas incluidas, de un periodo: "2031" va del 1 de enero al 31 de diciembre;
    "2030..2031", de 2030 a 2031; "2031-07", julio entero."""
    m = PERIODO.match(periodo)
    if not m:
        raise ValueError(periodo)
    inicio = int(m.group(1))
    if m.group(3):
        mes = int(m.group(3))
        if not 1 <= mes <= 12:
            raise ValueError(periodo)
        return dt.date(inicio, mes, 1), dt.date(inicio, mes, calendar.monthrange(inicio, mes)[1])
    fin = int(m.group(2) or inicio)
    if fin < inicio:
        raise ValueError(periodo)
    return dt.date(inicio, 1, 1), dt.date(fin, 12, 31)


def _lista(valor) -> list | None:
    if valor is None:
        return []
    if isinstance(valor, str):
        return [valor]
    return valor if isinstance(valor, list) else None


def leer_preguntas(ruta: Path) -> tuple[list[Pregunta], list[Veredicto]]:
    """El conjunto validado: sus preguntas, o los problemas, cada uno con el id o la línea."""
    nombre = ruta.name
    if not ruta.is_file():
        raise HuecoSinCompletar(nombre, "no lo encuentro: cópialo de plantillas/preguntas.yml")
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    pendientes = marcas(texto)
    if pendientes:
        n, pista = pendientes[0]
        raise HuecoSinCompletar(f"{nombre}, línea {n}", f"{pista} ({len(pendientes)} marcas "
                                                        f"{MARCA} en el fichero)")  # fmt: skip
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise Problema(f"{nombre}: no es YAML válido ({_primera(exc)})") from None
    lista = datos.get("preguntas") if isinstance(datos, dict) else None
    if not isinstance(lista, list):
        raise Problema(f"{nombre}: falta «preguntas», una lista (mira la plantilla del kit)")
    lineas = lineas_yaml(texto)
    preguntas, problemas, vistos = [], [], {}

    def problema(n, mensaje):
        problemas.append(_fallo(PARTE, f"{nombre}, línea {n}: {mensaje}"))

    for i, p in enumerate(lista):
        n = lineas.get(("preguntas", i), 0)
        if not isinstance(p, dict):
            problema(n, f"la pregunta n.º {i + 1} no es un mapa (id, conjunto, pregunta, esperada "
                        "y sql)")  # fmt: skip
            continue
        ident = str(p.get("id") or "").strip()
        if not ident:
            problema(n, f"la pregunta n.º {i + 1} no tiene «id»")
            continue
        que = f"pregunta {ident}"
        if ident in vistos:
            problema(n, f"{que}: el id se repite (también en la línea {vistos[ident]})")
            continue
        vistos[ident] = n
        conjunto = str(p.get("conjunto") or "").strip()
        if conjunto not in CONJUNTOS:
            problema(n, f"{que}: «conjunto» es desarrollo o prueba; dice «{conjunto[:20]}»")
            continue
        if not str(p.get("pregunta") or "").strip():
            problema(n, f"{que}: falta «pregunta», el texto tal como lo escribiría alguien de "
                        "negocio")  # fmt: skip
            continue
        esperada = p.get("esperada")
        sql = p.get("sql")
        if esperada == "rechazo":
            if sql:
                problemas.append(_aviso(PARTE, f"{nombre}, línea {n}: {que}: es un rechazo y "
                                               "lleva sql: no se ejecuta"))  # fmt: skip
            preguntas.append(Pregunta(ident, conjunto, n, True))
            continue
        if not isinstance(esperada, dict):
            problema(n, f"{que}: «esperada» es «rechazo» o un mapa con metricas, agrupar_por y "
                        "periodo")  # fmt: skip
            continue
        metricas, agrupar = _lista(esperada.get("metricas")), _lista(esperada.get("agrupar_por"))
        orden = _lista(esperada.get("orden"))
        if not metricas or not all(isinstance(m, str) and NOMBRE.match(m) for m in metricas):
            problema(n, f"{que}: «metricas» es una lista con los nombres de tus métricas")
            continue
        if agrupar is None or not all(isinstance(g, str) and NOMBRE.match(g) for g in agrupar):
            problema(n, f"{que}: «agrupar_por» es una lista, como [metric_time__year, "
                        "entidad__dimension]")  # fmt: skip
            continue
        if orden is None or not all(isinstance(o, str) for o in orden):
            problema(n, f'{que}: «orden» es una lista, como ["-{metricas[0]}"]')
            continue
        periodo = esperada.get("periodo")
        if periodo is not None:
            periodo = str(periodo).strip()
            try:
                periodo_a_fechas(periodo)
            except ValueError:
                problema(n, f"{que}: «periodo» es un año (\"2031\"), un rango de años "
                            "(\"2030..2031\") o un mes (\"2031-07\")")  # fmt: skip
                continue
        limite = esperada.get("limite")
        if limite is not None and (isinstance(limite, bool) or not isinstance(limite, int)
                                   or limite < 1):  # fmt: skip
            problema(n, f"{que}: «limite» es un entero de 1 o más")
            continue
        if not isinstance(sql, str) or not sql.strip():
            problema(n, f"{que}: falta «sql»: la misma pregunta escrita a mano sobre tus marts "
                        "(la segunda referencia)")  # fmt: skip
            continue
        motivo = validar_sql(sql)
        if motivo:
            problema(n, f"{que}: la sql {motivo}")
            continue
        preguntas.append(Pregunta(ident, conjunto, n, False, tuple(metricas), tuple(agrupar),
                                  periodo, tuple(orden), limite, sql.strip()))  # fmt: skip
    if not problemas or all(p.nivel != "FALLO" for p in problemas):
        cuentas = {
            "preguntas": len(preguntas),
            "desarrollo": sum(p.conjunto == "desarrollo" and not p.rechazo for p in preguntas),
            "prueba": sum(p.conjunto == "prueba" and not p.rechazo for p in preguntas),
            "rechazo": sum(p.rechazo for p in preguntas),
            "por_dimension": sum(any(not TIEMPO.match(g) for g in p.agrupar_por)
                                 for p in preguntas),
        }  # fmt: skip
        for clave, minimo in MINIMOS.items():
            if cuentas[clave] < minimo:
                problemas.append(_fallo(PARTE, f"{nombre}: tiene {cuentas[clave]} "
                                               f"{MINIMO_TEXTO[clave]}: hacen falta al menos "
                                               f"{minimo}"))  # fmt: skip
    return preguntas, problemas


def argumentos_mf(p: Pregunta, csv_salida: Path) -> list[str]:
    """La orden de mf query de una esperada, con el resultado en un CSV."""
    args = ["query", "--metrics", ",".join(p.metricas)]
    if p.agrupar_por:
        args += ["--group-by", ",".join(p.agrupar_por)]
    if p.periodo:
        desde, hasta = periodo_a_fechas(p.periodo)
        args += ["--start-time", desde.isoformat(), "--end-time", hasta.isoformat()]
    if p.orden:
        args += ["--order", ",".join(p.orden)]
    if p.limite:
        args += ["--limit", str(p.limite)]
    return [*args, "--csv", str(csv_salida)]


def leer_csv(ruta: Path) -> tuple[list[str], list[tuple]]:
    with ruta.open(encoding="utf-8", newline="") as f:
        filas = list(csv.reader(f))
    if not filas:
        return [], []
    return filas[0], [tuple(x) for x in filas[1:]]


FECHA = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[ T]00:00(?::00(?:\.0+)?)?(?:[+-]00(?::?00)?|Z)?)?$")
NUMERO = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def normal(v):
    """Un valor comparable entre el CSV de MetricFlow (texto) y la base: None, float, fecha en
    ISO (sin la hora si es medianoche) o texto."""
    if v is None:
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(dt.UTC).replace(tzinfo=None)
        return v.date().isoformat() if v.time() == dt.time() else v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    texto = str(v).strip()
    if texto == "":
        return None
    if NUMERO.match(texto):
        return float(texto)
    m = FECHA.match(texto)
    if m:
        return m.group(1)
    return texto


def _clave(fila: tuple) -> tuple:
    return tuple((0, 0.0, "") if x is None else (1, x, "") if isinstance(x, float) else (2, 0.0, x)
                 for x in fila)  # fmt: skip


def _iguales(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=TOLERANCIA, abs_tol=1e-12)
    return a == b


def comparar_resultados(que: str, mf_: tuple[list[str], list[tuple]],
                        sql: tuple[list[str], list[tuple]]) -> str | None:  # fmt: skip
    """None si los dos resultados (columnas, filas) dan lo mismo; si no, por qué, sin valores:
    columnas, recuentos y la primera fila (ordenada) y columna que difieren."""
    columnas_mf, filas_mf = mf_
    columnas_sql, filas_sql = sql
    if not filas_mf or not filas_sql:  # sin filas, MetricFlow no da ni las columnas
        if len(filas_mf) != len(filas_sql):
            return f"{que}: {len(filas_mf)} filas con MetricFlow y {len(filas_sql)} con tu sql"
        return None
    if len(columnas_mf) != len(columnas_sql):
        return (f"{que}: columnas distintas: MetricFlow da {len(columnas_mf)} "
                f"({', '.join(columnas_mf)}) y tu sql {len(columnas_sql)} "
                f"({', '.join(columnas_sql)})")  # fmt: skip
    if sorted(c.lower() for c in columnas_mf) == sorted(c.lower() for c in columnas_sql):
        posicion = {c.lower(): i for i, c in enumerate(columnas_sql)}
        orden = [posicion[c.lower()] for c in columnas_mf]
        filas_sql = [tuple(f[i] for i in orden) for f in filas_sql]
    if len(filas_mf) != len(filas_sql):
        return f"{que}: {len(filas_mf)} filas con MetricFlow y {len(filas_sql)} con tu sql"
    a = sorted((tuple(normal(x) for x in f) for f in filas_mf), key=_clave)
    b = sorted((tuple(normal(x) for x in f) for f in filas_sql), key=_clave)
    for i, (x, y) in enumerate(zip(a, b, strict=True), 1):
        for j, (u, v) in enumerate(zip(x, y, strict=True)):
            if not _iguales(u, v):
                return (f"{que}: la fila {i} (con las filas ordenadas) difiere en la columna "
                        f"{columnas_mf[j]}")  # fmt: skip
    return None


def aviso_sin_l7(l4: Path) -> Veredicto | None:
    """El AVISO de F17: sin el kit del L7 ni models/semantic/ en el proyecto del L4."""
    if kit_l7() is None and not (l4 / "models" / "semantic").is_dir():
        return _aviso(PARTE, SIN_L7, saltada=True)
    return None


def ejecutar_sql(con, sql: str) -> tuple[list[str], list[tuple]]:
    cur = con.execute(sql)
    return [d.name for d in cur.description or []], cur.fetchall()


def validar(preguntas: list[Pregunta], l4: Path, con) -> list[Veredicto]:
    """Las dos referencias de cada pregunta, comparadas; la validación por conjunto."""
    import psycopg

    hallazgos: list[Veredicto] = []
    coinciden = {c: 0 for c in CONJUNTOS}
    total = {c: 0 for c in CONJUNTOS}
    with copia_del_proyecto(l4) as copia:
        p = parse(copia)
        if isinstance(p, str):
            return [_fallo(PARTE, f"tu proyecto del L4 no se lee (dbt parse): {p}")]
        metricas = {m.get("name") for m in p.semantica.get("metrics") or []}
        if not metricas:
            return [
                _fallo(
                    PARTE,
                    "tu proyecto del L4 no tiene capa semántica (ninguna métrica "
                    "en models/semantic/): haz antes la transferencia del L7",
                )
            ]
        for i, q in enumerate(preguntas, 1):
            if q.rechazo:
                continue
            total[q.conjunto] += 1
            faltan = [m for m in q.metricas if m not in metricas]
            if faltan:
                hallazgos.append(_fallo(PARTE, f"{q.donde}: la métrica {', '.join(faltan)} no "
                                               "está en tu capa semántica"))  # fmt: skip
                continue
            salida = copia / "target" / f"pregunta_{i}.csv"
            try:
                r = mf(copia, argumentos_mf(q, salida))
            except Problema as exc:
                hallazgos.append(_fallo(PARTE, f"{q.donde}: {exc}"))
                continue
            if r.returncode != 0:
                error = explicar_mf(r.stderr + r.stdout)
                hallazgos.append(
                    _fallo(PARTE, f"{q.donde}: la esperada no responde en MetricFlow: {error}")
                )
                continue
            # Sin filas, mf no escribe el CSV.
            resultado_mf = leer_csv(salida) if salida.is_file() else ([], [])
            try:
                resultado_sql = ejecutar_sql(con, q.sql)
            except psycopg.Error as exc:
                hallazgos.append(_fallo(PARTE, f"{q.donde}: tu sql falla: {error_de_base(exc)}"))
                continue
            motivo = comparar_resultados(q.donde, resultado_mf, resultado_sql)
            if motivo:
                hallazgos.append(_fallo(PARTE, f"{motivo}: una de las dos referencias está mal"))
                continue
            if not resultado_mf[1]:
                vacia = f"{q.donde}: las dos referencias coinciden, pero sin ninguna fila"
                hallazgos.append(_aviso(PARTE, f"{vacia}: elige un periodo con datos"))
            coinciden[q.conjunto] += 1
    rechazos = {c: sum(q.rechazo and q.conjunto == c for q in preguntas) for c in CONJUNTOS}
    partes = [
        f"{c} {num(coinciden[c] / total[c]) if total[c] else '—'} ({coinciden[c]} de {total[c]}, "
        f"y {rechazos[c]} rechazos)"
        for c in CONJUNTOS
    ]
    texto = "validación por ejecución (MetricFlow frente a tu sql): " + "; ".join(partes)
    if hallazgos:
        hallazgos.append(_aviso(PARTE, texto))
    else:
        hallazgos.append(_ok(PARTE, texto + ": tu conjunto de evaluación tiene doble referencia"))
    return hallazgos


def comprobar(ruta: Path | None, l4: Path, con, con_base: bool) -> list[Veredicto]:
    """La parte texto_sql: el AVISO si falta la capa semántica (y se salta), la forma del
    conjunto y, con la base, las dos referencias de cada pregunta."""
    aviso = aviso_sin_l7(l4)
    if aviso is not None:
        return [aviso]
    if ruta is None:
        return []
    try:
        preguntas, problemas = leer_preguntas(ruta)
    except Problema as exc:
        return [de_problema(PARTE, exc)]
    if any(p.nivel == "FALLO" for p in problemas):
        return problemas
    forma = _ok(PARTE, f"{ruta.name}: {len(preguntas)} preguntas con su forma y los mínimos")
    if not con_base:
        return [*problemas, forma]
    if con is None:
        return [*problemas, forma]
    try:
        return [*problemas, forma, *validar(preguntas, l4, con)]
    except Problema as exc:
        return [*problemas, forma, de_problema(PARTE, exc)]


def main(argv: list[str] | None = None) -> int:
    def parte(l8, con, con_base):
        return comprobar(l8.preguntas, kit_l4(), con, con_base)

    return main_parte(PARTE, argv, __doc__.splitlines()[0], parte)


if __name__ == "__main__":
    sys.exit(main())
