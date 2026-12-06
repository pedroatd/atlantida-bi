"""Pipeline con IA (make pipeline): cargas, dbt sin lo que depende de ml, clasificación de las
reseñas con el modelo oficial, y dbt de lo que depende de ml (el semáforo de aspectos, los KPI y
el índice de logro). La muestra del LLM NUNCA va aquí: retendría el cerrojo entre los dos tramos
(va en make ia y en Dagster, después). Un solo cerrojo para todo: el de
atlantida_dbt.orquestacion.pipeline (enriquecer no lo toma). Sin evaluación (las métricas las
publican make ia y Dagster) salvo cuando falta la ficha oficial vigente en meta.modelo_ia: el
semáforo de aspectos solo cuenta las clasificaciones del modelo de esa ficha, y la ficha se
publica con su evaluación (la primera vez o con un modelo oficial nuevo)."""

from __future__ import annotations

import os
from collections.abc import Mapping

import psycopg
from atlantida_dbt.ejecutar import dbt
from atlantida_dbt.orquestacion import SELECCION_IA
from atlantida_dbt.orquestacion import pipeline as pipeline_dbt
from atlantida_el.cerrojo import cerrojo
from atlantida_el.config import ConfigEL
from atlantida_el.secretos import enmascarar

from .conexiones import url_ml_writer
from .modelos import oficial, oficial_publicado
from .modo import detectar_modo
from .resenas import ErrorIA, InformeResenas, enriquecer

ESPERA_CERROJO = 1800.0


def ficha_al_dia(url_ml: str) -> bool:
    """La ficha oficial vigente de meta.modelo_ia es la del modelo oficial actual (nombre y
    versión)."""
    o = oficial()
    try:
        with psycopg.connect(url_ml, connect_timeout=10) as c:
            publicada = oficial_publicado(c)
    except psycopg.Error as exc:
        raise ErrorIA(f"Reseñas: el almacén falló: {enmascarar(str(exc), os.environ)}") from None
    return publicada is not None and tuple(publicada) == (o.nombre, o.version())


def _clasificar(url_ml: str, modo) -> InformeResenas:
    return enriquecer(url_ml, modo, evaluar=not ficha_al_dia(url_ml))


def pipeline(
    reiniciar: bool = False,
    entorno: Mapping[str, str] | None = None,
    config_el: ConfigEL | None = None,
    **pasar,
) -> InformeResenas:
    """pasar: cliente_api, cliente_rs, espera_cerrojo (los de atlantida_dbt.orquestacion)."""
    combinado = {**os.environ, **(entorno or {})}
    modo = detectar_modo(combinado)
    print(modo.linea(), flush=True)
    resultado: list[InformeResenas] = []

    def resenas() -> None:
        # Solo la URL del rol ml_writer: la sal de los seudónimos no llega a la IA.
        resultado.append(_clasificar(url_ml_writer(combinado), modo))

    pipeline_dbt(
        config_el or ConfigEL.desde_entorno(),
        reiniciar=reiniciar,
        entorno=dict(entorno or {}),
        entre_tramos=resenas,
        **pasar,
    )
    return resultado[0]


def tras_historico(entorno: Mapping[str, str] | None = None) -> InformeResenas:
    """make historico reconstruye PMS y DWH con atlantida-dbt (sin IA): después, el KPI de
    aspectos quedaría vacío o con clasificaciones viejas. Esto clasifica las reseñas y reconstruye
    lo que depende de ml, bajo el cerrojo (dbt() no lo toma: lo toma la orden atlantida-dbt)."""
    combinado = {**os.environ, **(entorno or {})}
    modo = detectar_modo(combinado)
    print(modo.linea(), flush=True)
    url = url_ml_writer(combinado)
    with cerrojo(
        url,
        espera_max=ESPERA_CERROJO,
        variable_clave="ML_WRITER_PASSWORD",
        aplicacion="atlantida-ia tras-historico",
    ):
        r = _clasificar(url, modo)
        dbt(
            ["build", "--select", SELECCION_IA],
            entorno={**dict(entorno or {}), "DBT_TARGET": "prod"},
        )
    return r
