"""Evaluación del texto a SQL con un conjunto fijo de preguntas
(evaluacion/preguntas_texto_sql.yml).
Una respuesta es correcta si: la pregunta debía rechazarse y se rechaza; o la consulta obtenida
produce en la capa semántica el mismo resultado que la esperada (exactitud de ejecución: dos
consultas distintas pueden ser equivalentes). La exactitud de consulta exige además que la
consulta sea idéntica. Las respuestas esperadas se calculan en cada evaluación con los datos del
almacén: el fichero no lleva cifras."""

from __future__ import annotations

import calendar
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .evaluacion import Metrica
from .registro import SIN_LLM, FichaModelo, modo_llm, publicar_metricas, registrar_modelo
from .rutas import evaluacion_dir
from .texto_sql import (
    SINONIMOS_EN_EL_CLON,
    Catalogo,
    ConsultaSemantica,
    Rechazo,
    a_peticion,
    cargar_catalogo,
    revisar_sinonimos,
    ruta_sinonimos,
    traducir_llm,
    traducir_reglas,
    validar,
)


@dataclass(frozen=True)
class Pregunta:
    id: str
    conjunto: str
    pregunta: str
    esperada: dict | None  # None: se debe rechazar


@dataclass
class ResultadoPregunta:
    id: str
    conjunto: str
    correcta: bool
    exacta: bool
    esperada: dict | None
    obtenida: dict | None
    error: str | None
    segundos: float


def _periodo(texto: str) -> dict:
    """«2025» → año; «2024..2025» → rango de años; «AAAA-MM» → mes."""
    if ".." in texto:
        a, b = texto.split("..")
        return {"desde": date(int(a), 1, 1), "hasta": date(int(b), 12, 31)}
    if "-" in texto:
        anio, mes = (int(x) for x in texto.split("-"))
        fin = calendar.monthrange(anio, mes)[1]
        return {"desde": date(anio, mes, 1), "hasta": date(anio, mes, fin)}
    return {"desde": date(int(texto), 1, 1), "hasta": date(int(texto), 12, 31)}


def _esperada(datos) -> dict | None:
    if datos == "rechazo":
        return None
    datos = dict(datos)
    periodo = datos.pop("periodo", None)
    return {**datos, **(_periodo(str(periodo)) if periodo else {})}


def cargar_preguntas(ruta: Path | None = None) -> list[Pregunta]:
    ruta = ruta or evaluacion_dir() / "preguntas_texto_sql.yml"
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    return [
        Pregunta(p["id"], p["conjunto"], p["pregunta"], _esperada(p["esperada"]))
        for p in datos["preguntas"]
    ]


def iguales(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    if set(a.columns) != set(b.columns) or len(a) != len(b):
        return False
    columnas = sorted(a.columns)
    claves = [c for c in columnas if not pd.api.types.is_float_dtype(a[c])]
    a = a[columnas].sort_values(claves or columnas).reset_index(drop=True)
    b = b[columnas].sort_values(claves or columnas).reset_index(drop=True)
    for c in columnas:
        if pd.api.types.is_numeric_dtype(a[c]) and pd.api.types.is_numeric_dtype(b[c]):
            if not np.allclose(
                a[c].astype(float), b[c].astype(float), rtol=1e-6, atol=1e-9, equal_nan=True
            ):
                return False
        elif not (a[c].astype(str) == b[c].astype(str)).all():
            return False
    return True


def evaluar(
    preguntas: Iterable[Pregunta],
    traducir: Callable[[str], ConsultaSemantica | Rechazo],
    ejecutar: Callable[[ConsultaSemantica], pd.DataFrame],
    cat: Catalogo,
) -> list[ResultadoPregunta]:
    cache: dict[tuple, pd.DataFrame] = {}

    def resultado(c: ConsultaSemantica) -> pd.DataFrame:
        if c.clave() not in cache:
            cache[c.clave()] = ejecutar(c)
        return cache[c.clave()]

    salida = []
    for p in preguntas:
        inicio = time.monotonic()
        obtenida = traducir(p.pregunta)
        segundos = time.monotonic() - inicio
        if p.esperada is None:
            ok = isinstance(obtenida, Rechazo)
            salida.append(
                ResultadoPregunta(
                    p.id,
                    p.conjunto,
                    ok,
                    ok,
                    None,
                    None if ok else obtenida.model_dump(mode="json"),
                    None if ok else "no rechazó una pregunta que debía rechazar",
                    segundos,
                )
            )
            continue
        esperada = validar(p.esperada, cat)
        if isinstance(obtenida, Rechazo):
            salida.append(
                ResultadoPregunta(
                    p.id,
                    p.conjunto,
                    False,
                    False,
                    esperada.model_dump(mode="json"),
                    None,
                    obtenida.motivo,
                    segundos,
                )
            )
            continue
        exacta = obtenida.clave() == esperada.clave()
        error = None
        try:  # se ejecuta siempre: una consulta válida puede no correr en MetricFlow
            ok = iguales(resultado(obtenida), resultado(esperada))
        except Exception as exc:  # la capa semántica rechazó la consulta obtenida
            ok, error = False, f"{type(exc).__name__}: {str(exc)[-300:]}"
        salida.append(
            ResultadoPregunta(
                p.id,
                p.conjunto,
                ok,
                exacta,
                esperada.model_dump(mode="json"),
                obtenida.model_dump(mode="json"),
                error,
                segundos,
            )
        )
    return salida


def metricas_texto_sql(resultados: list[ResultadoPregunta]) -> list[Metrica]:
    salida = []
    for conjunto in [*sorted({r.conjunto for r in resultados}), "total"]:
        rs = [r for r in resultados if conjunto in ("total", r.conjunto)]
        responder = [r for r in rs if r.esperada is not None]
        rechazar = [r for r in rs if r.esperada is None]
        # rechazo indebido: pregunta que debía responderse y no se tradujo (sin consulta)
        indebidos = [r.obtenida is None and not r.correcta for r in responder]

        def media(valores) -> float:
            return float(np.mean(valores)) if len(valores) else 0.0

        salida += [
            Metrica("exactitud", conjunto, media([r.correcta for r in rs]), len(rs)),
            Metrica(
                "exactitud_consulta", conjunto, media([r.exacta for r in responder]), len(responder)
            ),
            Metrica(
                "rechazos_correctos", conjunto, media([r.correcta for r in rechazar]), len(rechazar)
            ),
            Metrica("rechazos_indebidos", conjunto, media(indebidos), len(responder)),
            Metrica("segundos_medios", conjunto, media([r.segundos for r in rs]), len(rs)),
        ]
    return salida


def ejecutar_evaluacion(
    url_ml: str,
    modo,
    cliente=None,
    entorno=None,
    ids: set[str] | None = None,
    ruta: Path | None = None,
    avisos: list[str] | None = None,
) -> list[ResultadoPregunta]:
    """Evalúa el traductor del modo (reglas sin LLM; el LLM si lo hay) con el conjunto fijo y lo
    publica: ml.texto_sql_resultado (una fila por pregunta), ml.evaluacion_modelo y meta.modelo_ia.
    Con `ruta` (un conjunto propio, laboratorio L8) evalúa esas preguntas y no publica nada.
    Con `avisos` (una lista), le añade los de los sinónimos en uso con las métricas del catálogo
    (una clave que no existe). Sin cerrojo: lo toma quien llama."""
    import psycopg
    from atlantida_dbt.semantica import consultar_mf

    cat = cargar_catalogo(entorno)
    if avisos is not None:
        avisos += revisar_sinonimos(ruta_sinonimos(), SINONIMOS_EN_EL_CLON, cat.metricas)[1]
    preguntas = [p for p in cargar_preguntas(ruta) if ids is None or p.id in ids]
    if cliente is not None:
        nombre = cliente.nombre

        def traducir(q):
            return traducir_llm(q, cat, cliente)
    else:
        nombre = "reglas"

        def traducir(q):
            return traducir_reglas(q, cat)

    def ejecutar(c):
        return consultar_mf(a_peticion(c), lectura=True, parsear=False, entorno=dict(entorno or {}))

    resultados = evaluar(preguntas, traducir, ejecutar, cat)
    if ruta is not None:
        return resultados
    metricas = metricas_texto_sql(resultados)
    with psycopg.connect(url_ml, application_name="atlantida-ia evaluar-texto-sql") as c:
        with c.transaction():
            c.execute("delete from ml.texto_sql_resultado where modelo = %s", (nombre,))
            with (
                c.cursor() as cur,
                cur.copy(
                    "copy ml.texto_sql_resultado (pregunta_id, modelo, conjunto, correcta, "
                    "consulta_esperada, consulta_obtenida, error, segundos) from stdin"
                ) as cp,
            ):
                for r in resultados:
                    cp.write_row(
                        (
                            r.id,
                            nombre,
                            r.conjunto,
                            r.correcta,
                            json.dumps(r.esperada, default=str) if r.esperada else None,
                            json.dumps(r.obtenida, default=str) if r.obtenida else None,
                            r.error,
                            r.segundos,
                        )
                    )
        publicar_metricas(
            c,
            "texto_sql",
            nombre,
            "preguntas_v1",
            metricas,
            version="sinonimos.yml" if cliente is None else cliente.version,
        )
        registrar_modelo(
            c,
            FichaModelo(
                nombre,
                "texto_sql",
                "sinonimos.yml" if cliente is None else cliente.version,
                "atlantida_ia" if cliente is None else modo.proveedor,
                SIN_LLM if cliente is None else modo_llm(cliente.externo),
                cliente is None,
                bool(cliente is not None and cliente.externo),
                None,
                {
                    "preguntas": len(preguntas),
                    **({"digest": cliente.digest} if cliente and cliente.digest else {}),
                },
                {
                    f"{m.metrica}_{m.corte}": round(m.valor, 3)
                    for m in metricas
                    if m.metrica == "exactitud"
                },
                "Solo métricas de la capa semántica, con dimensiones de tiempo y hotel; no "
                "responde por personas ni modifica datos. Las reglas solo entienden las "
                "expresiones de sinonimos.yml; el LLM puede proponer consultas que no validan "
                "(se corrigen una vez o se rechazan).",
            ),
        )
    return resultados
