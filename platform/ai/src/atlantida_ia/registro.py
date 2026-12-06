"""Único escritor de ml.evaluacion_modelo (métricas por tarea, modelo, conjunto y corte) y de
meta.modelo_ia (ficha del modelo: versión, proveedor, modo, si es el oficial, si envía datos
fuera, datos de entrenamiento, métricas principales y limitaciones). El llamante abre la
conexión con ml_writer y toma el cerrojo del almacén."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

import psycopg

from .evaluacion import Metrica

LIMITACIONES = {
    "reglas": (
        "Léxico escrito a mano: detecta bien qué aspecto se menciona y mal la polaridad (ironía, "
        "negaciones lejanas, frases sin palabras del léxico). Solo español."
    ),
    "clasico": (
        "Entrenado con reseñas sintéticas de plantillas vistas: la evaluación mide cómo recupera "
        "la forma de escribir del generador, no reseñas reales; rinde mucho peor con frases "
        "nuevas (plantillas reservadas) y no entiende ironía ni contexto. Solo español: las "
        "reseñas con otro idioma no se clasifican."
    ),
    "clasico_lexico": (
        "Modelo clásico con las salidas de las reglas como rasgos: hereda los huecos del léxico y, "
        "en los aspectos cuya polaridad no coincide con el tono de la reseña, acierta menos que "
        "las reglas solas (en parte copia el tono). Entrenado con reseñas sintéticas. Solo español."
    ),
    "tono_como_polaridad": (
        "Línea base de referencia: copia el tono predicho en cada aspecto mencionado. Puntúa alto "
        "en el corpus porque el generador da a muchos aspectos el tono de la reseña, pero no "
        "distingue un aspecto del tono general (justo lo que mide el KPI): nunca se usa."
    ),
    "oficial": (
        "Modelo oficial del KPI de aspectos en rojo, elegido por validación cruzada con plantillas "
        "fuera (su nombre y composición, en atlantida_ia.modelos). Entrenado con reseñas "
        "sintéticas: mide cómo generaliza a frases nuevas del mismo generador, no a reseñas "
        "reales. En los aspectos neutros de reseñas con tono marcado copia el tono más que las "
        "reglas; para el KPI cuentan las quejas de un aspecto en reseñas no negativas "
        "(recall_queja_resena_no_negativa, precision_…) y las quejas falsas en las negativas "
        "(tasa_queja_falsa_resena_negativa). No entiende ironía ni contexto. Solo español. Los "
        "intervalos del conjunto de prueba son optimistas: muchas celdas tienen una sola "
        "plantilla (celdas_una_plantilla)."
    ),
    "llm": (
        "Modelo de lenguaje general: puede inventar aspectos (se filtran con el esquema) o "
        "cambiar de respuesta si cambia la versión del modelo; lento en CPU (solo una muestra). "
        "Si es una API externa, el texto redactado sale de la organización. Nunca alimenta el KPI."
    ),
}


# Cómo funciona el modelo de la ficha: sin LLM (reglas o modelo clásico), con un LLM local
# (Ollama) o con una API externa. No es la línea de diagnóstico del modo de IA de la ejecución.
MODOS_FICHA = ("sin_llm", "llm_local", "llm_externo")
SIN_LLM = "sin_llm"


def modo_llm(externo: bool) -> str:
    return "llm_externo" if externo else "llm_local"


@dataclass(frozen=True)
class FichaModelo:
    modelo: str
    tarea: str
    version: str
    proveedor: str
    modo: str  # uno de MODOS_FICHA
    oficial: bool
    externo: bool
    datos_entrenamiento: str | None
    parametros: dict
    metricas: dict
    limitaciones: str

    def __post_init__(self):
        if self.modo not in MODOS_FICHA:
            raise ValueError(
                f"Ficha {self.modelo}: modo {self.modo[:60]!r} no válido "
                f"({', '.join(MODOS_FICHA)})."
            )


def ficha_llm(
    cliente, tarea: str, parametros: dict, metricas: dict, limitaciones: str
) -> FichaModelo:
    """Ficha de un LLM (ClienteSeguro): versión con el digest del modelo de Ollama (la etiqueta
    puede moverse) y el digest completo en los parámetros."""
    return FichaModelo(
        cliente.nombre,
        tarea,
        cliente.version,
        cliente.nombre.split("/")[0],
        modo_llm(cliente.externo),
        False,
        cliente.externo,
        None,
        {**parametros, **({"digest": cliente.digest} if cliente.digest else {})},
        metricas,
        limitaciones,
    )


def publicar_metricas(
    c: psycopg.Connection,
    tarea: str,
    modelo: str,
    conjunto: str,
    metricas: Iterable[Metrica],
    *,
    version: str,
) -> int:
    """Reemplaza las métricas de (tarea, modelo, conjunto). `version` es la del modelo evaluado
    (la de su ficha): queda en cada fila."""
    filas = [
        (tarea, modelo, conjunto, m.corte, m.metrica, float(m.valor), int(m.n), version)
        for m in metricas
    ]
    with c.transaction():
        c.execute(
            "delete from ml.evaluacion_modelo where tarea = %s and modelo = %s and conjunto = %s",
            (tarea, modelo, conjunto),
        )
        with (
            c.cursor() as cur,
            cur.copy(
                "copy ml.evaluacion_modelo (tarea, modelo, conjunto, corte, metrica, valor, n, "
                "version_modelo) from stdin"
            ) as cp,
        ):
            for f in filas:
                cp.write_row(f)
    return len(filas)


def registrar_modelo(c: psycopg.Connection, ficha: FichaModelo) -> None:
    """Alta o actualización de la ficha. Si es la oficial, cierra la oficial anterior de la
    tarea (deja de serlo): solo hay una ficha oficial por tarea."""
    with c.transaction():
        if ficha.oficial:
            c.execute(
                "update meta.modelo_ia set oficial = false where tarea = %s and modelo <> %s "
                "and oficial",
                (ficha.tarea, ficha.modelo),
            )
        c.execute(
            "insert into meta.modelo_ia (modelo, tarea, version, proveedor, modo, oficial, "
            "externo, "
            "datos_entrenamiento, parametros, metricas, limitaciones) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "on conflict (modelo, tarea) do update set version = excluded.version, "
            "proveedor = excluded.proveedor, modo = excluded.modo, oficial = excluded.oficial, "
            "externo = excluded.externo, datos_entrenamiento = excluded.datos_entrenamiento, "
            "parametros = excluded.parametros, metricas = excluded.metricas, "
            "limitaciones = excluded.limitaciones, registrado_en = now()",
            (
                ficha.modelo,
                ficha.tarea,
                ficha.version,
                ficha.proveedor,
                ficha.modo,
                ficha.oficial,
                ficha.externo,
                ficha.datos_entrenamiento,
                json.dumps(ficha.parametros),
                json.dumps(ficha.metricas),
                ficha.limitaciones,
            ),
        )
