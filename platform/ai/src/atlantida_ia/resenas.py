"""Enriquecimiento de las reseñas del almacén con el modelo oficial: clasifica en lotes todo lo
pendiente, borra las clasificaciones de textos que ya no existen y, si se pide, evalúa y publica
los candidatos, el oficial y el redactor de datos personales (publicacion.py).

Es incremental: una reseña se clasifica una vez por texto y por versión del modelo. Repetir con
el mismo modelo no escribe nada; un modelo nuevo (otra versión) vuelve a clasificarlas todas.
El nombre del oficial sale siempre de atlantida_ia.modelos (la elección versionada).

Usa solo el modelo oficial, que corre en esta máquina: ningún texto sale hacia un LLM. La
muestra del LLM es otra función (nunca corre entre los dos tramos de dbt). No toma el cerrojo
del almacén: lo toma quien llama (orden, pipeline o asset de Dagster)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass

import pandas as pd
import psycopg
from atlantida_el.secretos import enmascarar

from .almacen import borrar_huerfanas, escribir_clasificaciones, leer_pendientes
from .clasico import ModeloClasico, ModeloHibrido, huella_lexico
from .evaluacion import evaluar_resenas
from .llm import ClienteSeguro
from .llm_resenas import MAX_FALLOS_SEGUIDOS, clasificar_llm
from .modelos import oficial
from .modo import Modo
from .publicacion import publicar_evaluacion, resumen
from .registro import (
    LIMITACIONES,
    ficha_llm,
    publicar_metricas,
    registrar_modelo,
)
from .reglas import predecir_reglas

LOTE = 20_000


class ErrorIA(RuntimeError):
    """Fallo de la IA con un mensaje sin secretos (se relanza con from None)."""


@dataclass
class InformeResenas:
    modo: Modo
    version: str
    clasificadas: int
    huerfanas: int


def nombre_oficial() -> str:
    """Nombre con el que el modelo oficial escribe en ml.resena_* (columna modelo)."""
    return oficial().nombre


def enriquecer(
    url_ml: str,
    modo: Modo,
    modelo: ModeloClasico | ModeloHibrido | None = None,
    evaluar: bool = True,
) -> InformeResenas:
    """Clasifica con el modelo oficial (o con «modelo», que escribe con el nombre del oficial)
    las reseñas pendientes y, con evaluar, publica métricas y fichas."""
    try:
        nombre = nombre_oficial()
        modelo = modelo or oficial().cargar()
        with psycopg.connect(
            url_ml, application_name="atlantida-ia resenas", connect_timeout=10
        ) as c:
            clasificadas = 0
            while not (pend := leer_pendientes(c, nombre, modelo.version, LOTE)).empty:
                pred = modelo.predecir(list(pend.texto))
                clasificadas += escribir_clasificaciones(
                    c, nombre, modelo.version, pend[["resena_id", "huella"]].join(pred)
                )
            huerfanas = borrar_huerfanas(c)
            if evaluar:
                publicar_evaluacion(c, oficial=modelo)
    except psycopg.Error as exc:
        raise ErrorIA(f"Reseñas: el almacén falló: {enmascarar(str(exc), os.environ)}") from None
    return InformeResenas(modo, modelo.version, clasificadas, huerfanas)


@dataclass
class InformeLLM:
    con_llm: int
    fallidas: int
    redactadas: int
    agotado: bool  # se acabó el presupuesto de tiempo
    enviadas: int = 0  # reseñas que se intentaron clasificar con el LLM
    motivo: str | None = None  # el último error del LLM
    cortado: bool = False  # se dejó de enviar tras MAX_FALLOS_SEGUIDOS errores seguidos

    def resumen(self) -> str:
        """Una línea para la consola: cuántas se enviaron, cuántas fallaron y por qué."""
        if not self.enviadas:
            texto = "nada pendiente de clasificar en la muestra"
            if self.agotado:
                texto += " (presupuesto de tiempo agotado antes de empezar)"
            return f"LLM: {texto}."
        texto = (
            f"LLM: {self.con_llm} de {self.enviadas} reseñas enviadas clasificadas, "
            f"{self.fallidas} fallidas, {self.redactadas} datos personales redactados"
        )
        if self.cortado:
            texto += (
                f"; se dejó de enviar tras {MAX_FALLOS_SEGUIDOS} fallos seguidos "
                "(el resto, en la próxima ejecución)"
            )
        if self.agotado:
            texto += "; se acabó el presupuesto de tiempo (IA_LLM_MAX_SEGUNDOS)"
        if self.fallidas and self.motivo:
            texto += f". Último error: {self.motivo[:200].rstrip('.')}"
        return texto + "."


def muestra_llm(
    url_ml: str,
    modo: Modo,
    cliente: ClienteSeguro,
    max_llm: int = 200,
    max_segundos: float = 300.0,
    reloj: Callable[[], float] = time.monotonic,
    bloqueo: Callable[[], AbstractContextManager] = nullcontext,
) -> InformeLLM:
    """Las reseñas más recientes sin clasificación del LLM, una a una, mientras quede
    presupuesto de tiempo y el LLM responda (tras MAX_FALLOS_SEGUIDOS errores seguidos se deja
    para la próxima vez). Nunca entre los dos tramos de dbt.

    No retiene el cerrojo mientras espera al LLM: lee las pendientes, cierra la conexión, llama
    al LLM y solo entonces toma «bloqueo()» (el cerrojo del almacén) para escribir."""
    inicio, antes = reloj(), cliente.redactadas
    filas, fallidas, seguidas, agotado = [], 0, 0, False
    enviadas, motivo, cortado = 0, None, False
    try:
        with psycopg.connect(url_ml, application_name="atlantida-ia resenas-llm") as c:
            pendientes = leer_pendientes(c, cliente.nombre, cliente.nombre, max_llm)
        for fila in pendientes.itertuples(index=False):
            if reloj() - inicio >= max_segundos:
                agotado = True
                break
            if seguidas >= MAX_FALLOS_SEGUIDOS:  # LLM caído o colgado: no se espera a cada reseña
                cortado = True
                break
            previo = cliente.redactadas
            enviadas += 1
            pred = clasificar_llm(cliente, [fila.texto]).iloc[0]
            if pred["error"]:
                fallidas += 1
                motivo = str(pred["error"])
                seguidas += 1
                continue
            seguidas = 0
            filas.append(
                {
                    "resena_id": fila.resena_id,
                    "huella": fila.huella,
                    "pii_redactada": cliente.redactadas - previo,
                    **{k: v for k, v in pred.items() if k != "error"},
                }
            )
        agotado = agotado or reloj() - inicio >= max_segundos
        with (
            bloqueo(),
            psycopg.connect(url_ml, application_name="atlantida-ia resenas-llm") as c,
        ):
            con_llm = escribir_clasificaciones(
                c, cliente.nombre, cliente.nombre, pd.DataFrame(filas)
            )
    except psycopg.Error as exc:
        raise ErrorIA(
            f"Reseñas (LLM): el almacén falló: {enmascarar(str(exc), os.environ)}"
        ) from None
    return InformeLLM(
        con_llm, fallidas, cliente.redactadas - antes, agotado, enviadas, motivo, cortado
    )


def evaluar_llm(
    url_ml: str,
    modo: Modo,
    cliente: ClienteSeguro,
    modelo: ModeloClasico | ModeloHibrido | None = None,
    max_filas: int = 150,
    bloqueo: Callable[[], AbstractContextManager] = nullcontext,
) -> None:
    """Compara reglas, clásico y LLM con la MISMA muestra del corpus (el LLM es lento) y lo
    publica como «<conjunto>_muestra<n>» (las cifras del corpus completo no se tocan). Calcula
    sin cerrojo; lo toma solo para publicar."""
    modelo = modelo or oficial().cargar()
    nombre_modelo = nombre_oficial()
    resultados = evaluar_resenas(
        {
            "reglas": predecir_reglas,
            nombre_modelo: modelo.predecir,
            cliente.nombre: lambda textos: clasificar_llm(cliente, textos),
        },
        max_filas=max_filas,
    )
    try:
        with bloqueo(), psycopg.connect(url_ml, application_name="atlantida-ia evaluar-llm") as c:
            versiones = {
                "reglas": huella_lexico(),
                nombre_modelo: modelo.version,
                cliente.nombre: cliente.version,
            }
            for (nombre, conjunto), metricas in resultados.items():
                publicar_metricas(
                    c, "resenas", nombre, conjunto, metricas, version=versiones[nombre]
                )
            registrar_modelo(
                c,
                ficha_llm(
                    cliente,
                    "resenas",
                    {"max_filas": max_filas},
                    resumen(resultados, cliente.nombre),
                    LIMITACIONES["llm"],
                ),
            )
    except psycopg.Error as exc:
        raise ErrorIA(
            f"Evaluación del LLM: el almacén falló: {enmascarar(str(exc), os.environ)}"
        ) from None
