"""El almacén como assets de Dagster (dagster-dbt): un asset por modelo, semilla y snapshot del
proyecto dbt, con las fuentes raw como dependencias (linaje) y cada prueba de dbt como asset check
(las de severidad warn, como aviso). Cada corrida hace los mismos pasos que make pipeline
(atlantida_dbt.orquestacion) tras las cargas, bajo el mismo cerrojo, siempre en prod, con la sal
en la conexión y en un target/ temporal que se borra al terminar.

La sal y el límite de las consultas viajan por PGOPTIONS, que libpq lee del entorno. os.environ es
de todo el proceso (lo verían otros assets e hilos), así que no se tocan aquí: el recurso lanza dbt
con atlantida-dbt-exec, que los añade en el proceso de dbt (recurso_dbt).

Sin `from __future__ import annotations` a propósito: Dagster no resolvería
`config: OpcionesCarga`."""

import os
import sys
import tempfile
from pathlib import Path

import dagster as dg
from atlantida_dbt.ejecutar import SeleccionVacia
from atlantida_el.cerrojo import cerrojo
from atlantida_el.errores import ErrorDeCarga
from dagster_dbt import DagsterDbtTranslatorSettings, DbtCliResource, dbt_assets
from dagster_dbt.errors import DagsterDbtCliRuntimeError

from .conexiones import ruta_manifest
from .recursos import Cargas, OpcionesCarga, fallo
from .traductor import TraductorAtlantida

__all__ = ["ALMACEN", "TraductorAtlantida", "assets_dbt", "construir", "recurso_dbt"]

# La de atlantida_dbt.orquestacion (lo comprueba test_orq_dbt): importarla cargaría dlt al cargar
# el código.
SELECCION_IA = "source:ml+"

EJECUTABLE_DBT = "atlantida-dbt-exec"


def ejecutable_dbt() -> str:
    """atlantida-dbt-exec (atlantida_dbt.ejecutable): dbt con la sal y el límite de las consultas
    en PGOPTIONS, solo en el proceso de dbt. El de junto al intérprete si está (el PATH del
    servicio puede no incluir el entorno virtual); si no, el del PATH."""
    junto = Path(sys.executable).parent / EJECUTABLE_DBT
    return os.fspath(junto) if junto.is_file() else EJECUTABLE_DBT


def recurso_dbt() -> DbtCliResource:
    """El recurso «dbt» del almacén: siempre en prod (--target prod, como make pipeline) y a
    través de atlantida-dbt-exec."""
    from atlantida_dbt.rutas import PROYECTO

    return DbtCliResource(
        project_dir=os.fspath(PROYECTO),
        profiles_dir=os.fspath(PROYECTO),
        target="prod",
        dbt_executable=ejecutable_dbt(),
    )


# --- Ejecución ------------------------------------------------------------------------------------
def construir(
    context: dg.AssetExecutionContext,
    dbt: DbtCliResource,
    config: OpcionesCarga,
    cargas: Cargas,
    previo: bool = True,
):
    """previo=False (segundo tramo): dbt build a secas, sin los pasos previos ni el
    registro de la sal, que ya hizo el primer tramo en la misma corrida."""
    from atlantida_dbt import sal
    from atlantida_dbt.estado import _modelos, guardar_estado_prod
    from atlantida_dbt.orquestacion import argumentos_build, comprobar_previo

    aplicacion = f"dagster {context.run.run_id[:8]} {context.op_execution_context.op.name}"
    try:
        with cerrojo(
            cargas.config.url_dwh,
            cargas.espera_cerrojo,
            avisar=context.log.info,
            aplicacion=aplicacion,
        ):
            args = (
                argumentos_build(comprobar_previo(cargas.config, config.reiniciar))
                if previo
                else ["build"]
            )
            with tempfile.TemporaryDirectory(prefix="dbt-") as destino:
                invocacion = dbt.cli(args, context=context, target_path=Path(destino))
                yield from invocacion.stream()
                # El estado de prod para dev (--defer, state:modified) es lo que se acaba de
                # construir (también tras una selección parcial: ver guardar_estado_prod). Una
                # corrida solo de checks no construye nada: no lo cambia (como dbt test en la CLI).
                if invocacion.is_successful() and context.selected_asset_keys:
                    ausentes: list[str] = []
                    guardar_estado_prod(Path(destino), ausentes=ausentes)
                    if ausentes:  # el AVISO de stderr, también en el registro de la corrida
                        context.log.warning(
                            f"AVISO estado prod: {_modelos([u.split('.')[-1] for u in ausentes])}; "
                            "state:modified y --defer pueden equivocarse hasta que construyas "
                            "prod de nuevo"
                        )
            if previo:
                sal.registrar(cargas.config.url_dwh, os.environ)
    except (ErrorDeCarga, ValueError, DagsterDbtCliRuntimeError) as exc:
        # from None: la causa original viajaría a la corrida con su mensaje sin enmascarar.
        raise fallo(exc, cargas.secretos()) from None


def assets_dbt(
    select: str = "fqn:*",
    nombre: str = "almacen",
    exclude: str | None = None,
    previo: bool = True,
) -> dg.AssetsDefinition:
    @dbt_assets(
        manifest=ruta_manifest(),
        select=select,
        exclude=exclude,
        name=nombre,
        # Las pruebas de dbt como asset checks (las de severidad warn, como aviso).
        dagster_dbt_translator=TraductorAtlantida(
            DagsterDbtTranslatorSettings(enable_asset_checks=True)
        ),
    )
    def _almacen(
        context: dg.AssetExecutionContext,
        dbt: DbtCliResource,
        config: OpcionesCarga,
        cargas: dg.ResourceParam[Cargas],
    ):
        yield from construir(context, dbt, config, cargas, previo=previo)

    if not list(_almacen.keys):
        sin = f" (sin «{exclude}»)" if exclude else ""
        raise SeleccionVacia(
            f"La selección de dbt «{select}»{sin} no selecciona ningún modelo: revisa el nombre "
            "(p. ej. marts.kpi, con el punto de la carpeta)."
        )
    return _almacen


# Dos tramos (sin ciclos en el grafo): todo lo que no depende de ml; después, lo que depende de
# ml, que escribe una capa posterior (semáforo de aspectos, KPI e índice de logro), como make
# pipeline.
almacen = assets_dbt(exclude=SELECCION_IA)
almacen_tras_ia = assets_dbt(select=SELECCION_IA, nombre="almacen_tras_ia", previo=False)
ALMACEN = (almacen, almacen_tras_ia)
