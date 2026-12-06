"""Orquestación de tu proyecto con Dagster (laboratorio L5): la carga del kit del L3 y el modelo
dbt del kit del L4 como un solo grafo de assets, de raw a marts, con un job, su planificación y
una vigilancia de marts (un sensor o una política de frescura).

Completa cada hueco marcado y borra su marca al terminar. Sin completar, el fichero carga igual
(make dagster abre la interfaz) y make comprobar dice qué falta. Lo que declaras aquí tiene que
coincidir con orquestacion.yml: el nombre del job, el cron y la zona de las cadencias y el tipo
de vigilancia.

Las rutas de los otros kits salen de L3_KIT y L4_KIT (por omisión, ../l03-kit y ../l04-kit), y
las contraseñas, del entorno que prepara make: no escribas ninguna aquí.

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones de los
parámetros (context, dbt) para saber qué recurso pasar."""

import dagster as dg
from comprobar_orquestacion import (
    HuecoSinCompletar,  # solo para los huecos: bórralo cuando no quede ninguno
    dbt_con_sal,
    destino_dbt,
    ejecutar,  # noqa: F401  (para tu carga: ejecutar(orden, context.log))
    kit_l3,  # noqa: F401  (para tu carga: la carpeta del kit del L3)
    kit_l4,
    ruta_manifest,
    tablas_del_contrato,
)
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, dbt_assets

TABLAS = tablas_del_contrato()  # las tablas de raw de tu contrato.yml del L3


# --- La carga del L3 ---------------------------------------------------------------------------
# dlt carga todas las tablas en una sola ejecución (make cargar), así que un multi-asset con un
# asset por tabla se materializa entero. La clave de cada uno es la de su fuente de dbt.
@dg.multi_asset(
    name="carga_raw",
    specs=[
        dg.AssetSpec(
            ["raw", t],
            group_name="raw",
            kinds={"dlt", "postgres"},
            description=f"raw.{t}, cargada con el kit del L3.",
        )
        for t in TABLAS
    ],
    # COMPLETA: retry_policy=dg.RetryPolicy(max_retries=…, delay=…, backoff=…): ¿qué fallos de la
    #   carga se arreglan reintentando y cuánto esperar entre intentos? delay va en segundos, y
    #   backoff es un valor de dg.Backoff: ¿la espera crece igual o cada vez más?
)
def carga_raw(context: dg.AssetExecutionContext):
    """La carga del L3, tal cual: make -C <L3_KIT> cargar."""
    # COMPLETA: ejecuta la carga con ejecutar([...], context.log) y da (yield) un
    #   dg.MaterializeResult(asset_key=[...]) por tabla de TABLAS.
    raise HuecoSinCompletar(
        "carga_raw", "ejecuta make -C <kit del L3> cargar y da un MaterializeResult por tabla"
    )


# --- El modelo del L4 --------------------------------------------------------------------------
class Traductor(DagsterDbtTranslator):
    """Cómo cada nodo del manifest de dbt (dbt_resource_props, un dict) se ve en Dagster."""

    def get_asset_key(self, dbt_resource_props):
        # COMPLETA: una fuente (resource_type «source») debe tener la clave de su asset de carga,
        #   ["raw", <tabla>]: ¿cuál le da dagster-dbt por omisión, y coincide con tu source_name?
        #   Aunque hoy coincida, ¿qué pasaría con el linaje si mañana cambiara ese nombre?
        return super().get_asset_key(dbt_resource_props)

    def get_group_name(self, dbt_resource_props):
        # COMPLETA: el grupo de cada modelo es su capa (staging, snapshots o marts): ¿en qué campo
        #   del nodo está su esquema? Los campos de un nodo, en target/manifest.json (ver README).
        return super().get_group_name(dbt_resource_props)


@dbt_assets(manifest=ruta_manifest(), dagster_dbt_translator=Traductor())
def modelo(context: dg.AssetExecutionContext, dbt: DbtCliResource):
    """dbt build del kit del L4 (modelos, snapshots y pruebas), con la sal en la conexión
    (dbt_con_sal.sh) y lo que genera dbt en un target/ temporal de este kit."""
    with destino_dbt() as destino:
        yield from dbt.cli(["build"], context=context, target_path=destino).stream()


# --- Job, planificación y vigilancia -----------------------------------------------------------
# COMPLETA: el job de orquestacion.yml (job) cubre la carga y el modelo: ¿qué dg.AssetSelection va
#   de raw a marts?
diario = dg.define_asset_job("diario", selection=dg.AssetSelection.assets(carga_raw))

# COMPLETA: el cron de tu cadencia y su zona (execution_timezone), los de orquestacion.yml; deja la
#   planificación detenida hasta probar el job (default_status).
planificacion = dg.ScheduleDefinition(name="cada_dia", job=diario, cron_schedule="0 0 * * *")

# COMPLETA: vigila al menos un asset de marts, lo que diga orquestacion.yml (vigilancia): un sensor
#   (dg.sensor, dg.asset_sensor) en esta lista, o una política de frescura
#   (dg.FreshnessPolicy.time_window) en su AssetSpec desde el traductor (get_asset_spec).
SENSORES = []

defs = dg.Definitions(
    assets=[carga_raw, modelo],
    jobs=[diario],
    schedules=[planificacion],
    sensors=SENSORES,
    resources={
        "dbt": DbtCliResource(
            project_dir=kit_l4(), profiles_dir=kit_l4(), dbt_executable=dbt_con_sal()
        )
    },
)
