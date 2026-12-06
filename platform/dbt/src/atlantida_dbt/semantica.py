"""Consultas a la capa semántica (MetricFlow) desde Python: `mf query` con el proyecto y el
perfil de este repositorio; devuelve un DataFrame.

El intervalo desde–hasta filtra cada métrica por su propia fecha (agg_time_dimension): la
estancia, el servicio, la creación de la reserva, la llegada (cohorte), la publicación… Así,
en una misma consulta, tasa_cancelacion cuenta las reservas que llegan en el intervalo y
lead_time_medio las que se crean en él, igual que marts_kpi.

Con por_hotel, los hechos cuyo hotel no está en la dimensión aparecen con el código '-1', como
el ámbito '-1' de marts_kpi.

Con lectura=True la consulta usa el perfil de solo lectura (perfiles/lectura: rol bi_reader) y
una sesión de solo lectura con límite de tiempo (PGOPTIONS): así consulta el texto a SQL de la
IA, que nunca ejecuta SQL escrito por un modelo, solo peticiones validadas que MetricFlow
traduce."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from .ejecutar import ErrorDbt, dbt
from .rutas import PROYECTO, ruta_target

GRANOS = {"anio": "metric_time__year", "mes": "metric_time__month", "dia": "metric_time__day"}
PERFIL_LECTURA = PROYECTO / "perfiles" / "lectura"
OPCIONES_LECTURA = "-c default_transaction_read_only=on -c statement_timeout=60000"
_INICIO_SQL = re.compile(r"^[ \t]*(with|select)\b", re.I | re.M)


def _sobra_en_la_lectura(variable: str) -> bool:
    """Variables que el subproceso de lectura no necesita (mínimo privilegio): claves de otros
    roles, la sal de los seudónimos y las del LLM."""
    v = variable.upper()
    return (
        (v.endswith("_PASSWORD") and v != "BI_READER_PASSWORD")
        or "SEUDONIMO" in v
        or v.endswith("_SAL")
        or v.startswith(("DBT_ENV_SECRET_", "LLM_"))
        or v.endswith("_API_KEY")
        or "TOKEN" in v
        or "JWT" in v
    )


@dataclass(frozen=True)
class Peticion:
    metricas: tuple[str, ...]
    grupos: tuple[str, ...] = ()
    desde: date | None = None
    hasta: date | None = None
    orden: tuple[str, ...] = ()
    limite: int | None = None
    # Filtro de MetricFlow: es SQL CRUDO (MetricFlow lo copia tal cual en el WHERE). NUNCA texto
    # de una persona ni de un LLM: solo filtros construidos por código con valores de una lista
    # blanca (p. ej. atlantida_ia.texto_sql.a_peticion, con el código de hotel validado).
    donde: str | None = None


def _mf(p: Peticion, extra: list[str], lectura: bool, parsear: bool, entorno: dict | None) -> str:
    if parsear:
        dbt(["parse"], entorno=entorno)  # semantic_manifest.json al día
    # Sin la comprobación de versión de MetricFlow en PyPI (atlantida_dbt.mf).
    orden = [sys.executable, "-m", "atlantida_dbt.mf", "query", "--metrics", ",".join(p.metricas)]
    if p.grupos:
        orden += ["--group-by", ",".join(p.grupos)]
    if p.desde:
        orden += ["--start-time", p.desde.isoformat()]
    if p.hasta:
        orden += ["--end-time", p.hasta.isoformat()]
    if p.orden:
        orden += ["--order", ",".join(p.orden)]
    if p.limite:
        orden += ["--limit", str(p.limite)]
    if p.donde:
        orden += ["--where", p.donde]
    variables = {
        **os.environ,
        "DO_NOT_TRACK": "1",
        "DBT_PROFILES_DIR": str(PROYECTO),
        **(entorno or {}),
    }
    if lectura:
        variables["DBT_PROFILES_DIR"] = str(PERFIL_LECTURA)
        variables["DBT_TARGET"] = "prod"  # el perfil de lectura solo tiene prod
        # Sustituye (no añade) las opciones de sesión: la sal de los seudónimos no viaja a la
        # sesión de bi_reader, que no la necesita.
        variables["PGOPTIONS"] = OPCIONES_LECTURA
        for k in [k for k in variables if _sobra_en_la_lectura(k)]:
            del variables[k]
    # MetricFlow lee siempre <proyecto>/target/semantic_manifest.json; atlantida_dbt.mf lee el
    # de este DBT_TARGET_PATH, el mismo en el que acaba de escribir dbt parse.
    variables["DBT_TARGET_PATH"] = str(ruta_target(entorno))
    r = subprocess.run(
        [*orden, *extra], cwd=PROYECTO, capture_output=True, text=True, env=variables
    )
    if r.returncode:
        raise ErrorDbt(f"mf query ha fallado:\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r.stdout


def consultar_mf(
    p: Peticion, lectura: bool = False, parsear: bool = True, entorno: dict | None = None
) -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as d:
        salida = Path(d) / "mf.csv"
        _mf(p, ["--csv", str(salida)], lectura, parsear, entorno)
        if not salida.exists():  # mf no escribe el CSV si la consulta no devuelve filas
            return pd.DataFrame(columns=[*p.grupos, *p.metricas])
        return pd.read_csv(salida)


def explicar_mf(
    p: Peticion, lectura: bool = True, parsear: bool = False, entorno: dict | None = None
) -> str:
    """El SQL que MetricFlow genera para la petición (mf query --explain), sin ejecutarlo."""
    texto = _mf(p, ["--explain"], lectura, parsear, entorno)
    # Desde la primera línea que abre el SQL (WITH si MetricFlow genera una CTE; si no, SELECT):
    # lo de antes es la cabecera de mf («🔎 SQL (remove --explain …)»).
    inicio = _INICIO_SQL.search(texto)
    return texto[inicio.start() :].strip() if inicio else texto.strip()


def catalogo(parsear: bool = True, entorno: dict | None = None) -> dict[str, tuple[str, str]]:
    """Métricas consultables: todas las del manifest semántico salvo las auxiliares y las de
    estado actual (*_actual, no maduras)."""
    if parsear:
        dbt(["parse"], entorno=entorno)
    manifest = ruta_target(entorno) / "semantic_manifest.json"
    m = json.loads(manifest.read_text(encoding="utf-8"))
    return {
        x["name"]: (x.get("label") or x["name"], (x.get("description") or "").strip())
        for x in m["metrics"]
        if not x["name"].endswith("_actual") and "auxiliar" not in (x.get("label") or "")
    }


def _peticion(metricas: list[str], desde: date, hasta: date, por: str, por_hotel: bool) -> Peticion:
    grupos = (GRANOS[por],) + (("hotel__codigo",) if por_hotel else ())
    return Peticion(tuple(metricas), grupos, desde, hasta, orden=(GRANOS[por],))


def explicar(
    metricas: list[str],
    desde: date,
    hasta: date,
    por: str = "anio",
    por_hotel: bool = False,
    entorno: dict[str, str] | None = None,
) -> str:
    """El SQL que MetricFlow genera para la misma petición que ``consultar`` (``make semantica
    EXPLICAR=1``), sin ejecutarlo: con el mismo perfil que la consulta, no el de lectura."""
    return explicar_mf(
        _peticion(metricas, desde, hasta, por, por_hotel),
        lectura=False,
        parsear=True,
        entorno=entorno,
    )


def consultar(
    metricas: list[str],
    desde: date,
    hasta: date,
    por: str = "anio",
    por_hotel: bool = False,
    entorno: dict[str, str] | None = None,
) -> pd.DataFrame:
    df = consultar_mf(_peticion(metricas, desde, hasta, por, por_hotel), entorno=entorno)
    if por_hotel:
        df["hotel__codigo"] = df["hotel__codigo"].fillna("-1")
    return df
