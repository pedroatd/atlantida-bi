"""Assets de las cargas: envuelven atlantida_el (dlt) sin reimplementarlo. dlt carga todas las
tablas de un origen en una ejecución, así que cada multi-asset se materializa entero. Las claves
son las de las fuentes de dbt (raw_pms/<tabla>, raw_ext/<tabla>): el linaje va del PMS a los
marts sin cortes. Las importaciones pesadas (dlt, pyarrow) van dentro de las funciones. Sin
`from __future__ import annotations` a propósito: con las anotaciones en cadena, Dagster no
resuelve `config: OpcionesCarga` y falla al definir el asset con
DagsterInvalidPythonicConfigDefinitionError."""

import dagster as dg
from atlantida_def import cargar_contrato, cargar_contrato_externo
from atlantida_el.cerrojo import cerrojo

from .cadencias import DIARIA, cadencia_por_tabla
from .contratos import cargar_gobierno
from .recursos import REINTENTOS, Cargas, OpcionesCarga, fallo, sin_secretos

TABLAS_PMS = tuple(cargar_contrato())
TABLAS_EXT = tuple(cargar_contrato_externo())
_GOBIERNO = cargar_gobierno()
_CADENCIAS = cadencia_por_tabla()


def _spec(esquema: str, tabla: str, descripcion: str) -> dg.AssetSpec:
    return dg.AssetSpec(
        [esquema, tabla],
        group_name="cargas",
        kinds={"dlt", "postgres"},
        owners=[f"team:{_GOBIERNO[esquema].propietario}"],
        tags={"capa": esquema},
        description=descripcion,
        metadata={"cadencia": _CADENCIAS.get(tabla, DIARIA).nombre},
    )


def _aplicacion(context: dg.AssetExecutionContext, nombre: str) -> str:
    """Nombre con el que quien espera el cerrojo ve que lo tiene esta corrida de Dagster."""
    return f"dagster {context.run.run_id[:8]} {nombre}"


@dg.multi_asset(
    name="cargas_pms",
    specs=[
        _spec("raw_pms", t, f"Tabla {t} del PMS, copia fiel (ODS) cargada con dlt.")
        for t in TABLAS_PMS
    ],
    retry_policy=REINTENTOS,
    description=(
        "Carga incremental del PMS (ORIGEN_PMS=pms o api) con atlantida_el: todas las tablas a "
        "la vez."
    ),
)
def cargas_pms(
    context: dg.AssetExecutionContext, config: OpcionesCarga, cargas: dg.ResourceParam[Cargas]
):
    from atlantida_dbt.orquestacion import comprobar_previo
    from atlantida_el.pipeline import CONSEJO_HUERFANAS, cargar_pms

    try:
        with cerrojo(
            cargas.config.url_dwh,
            cargas.espera_cerrojo,
            avisar=context.log.info,
            aplicacion=_aplicacion(context, "cargas_pms"),
        ):
            comprobar_previo(cargas.config, config.reiniciar)
            r = cargar_pms(
                cargas.config, reiniciar=config.reiniciar, cliente_api=cargas.cliente_api
            )
    except Exception as exc:  # también los no previstos (dlt, psycopg): ninguno sin enmascarar
        # from None: la causa original viajaría a la corrida con su mensaje sin enmascarar.
        raise fallo(exc, cargas.secretos()) from None
    if r.huerfanas:
        # Visible en el registro de la corrida, no solo en los metadatos. Solo los nombres de las
        # relaciones (GR27): ni recuentos, ni ids, ni fechas.
        context.log.warning(
            f"Quedan filas sin su madre en {', '.join(r.huerfanas)}; {CONSEJO_HUERFANAS}"
        )
    for t in TABLAS_PMS:
        yield dg.MaterializeResult(
            asset_key=["raw_pms", t],
            metadata={
                "filas_nuevas_o_cambiadas": r.filas.get(t, 0),
                "origen": cargas.config.origen,
                # Pasadas de integridad y relaciones que quedan sin madre (solo nombres).
                "pasadas": r.pasadas,
                "relaciones_sin_madre": ", ".join(r.huerfanas),
            },
        )


def _ultimas_externas(url_dwh: str) -> dict[str, dict]:
    """La última fila de meta.carga de cada tabla externa (estado y detalle)."""
    from atlantida_el import meta

    ultimas: dict[str, dict] = {}
    for f in meta.ultimas(url_dwh, 60):  # de la más reciente a la más antigua
        if f["fuente"] == "externa":
            ultimas.setdefault(f["tabla"], f)
    return ultimas


def _motivo(fila: dict | None) -> str | None:
    """El primer fallo registrado de una tabla en error, resumido (sin enmascarar todavía)."""
    if not fila or fila.get("estado") != "error":
        return None
    fallos = (fila.get("detalle") or {}).get("fallos") or []
    return str(fallos[0])[:300] if fallos else "sin detalle en meta.carga"


@dg.multi_asset(
    name="cargas_externas",
    specs=[_spec("raw_ext", t, f"Fuente externa {t}, tal como llega.") for t in TABLAS_EXT],
    retry_policy=REINTENTOS,
    description=(
        "Instantáneas externas (ISTAC, AEMET, festivos, BCE) y rate shopper. Si el rate shopper "
        "falla, se registra en meta.carga y el asset se materializa igualmente: el check "
        "ultima_carga_correcta queda en aviso y el almacén se construye con los datos anteriores."
    ),
)
def cargas_externas(
    context: dg.AssetExecutionContext, config: OpcionesCarga, cargas: dg.ResourceParam[Cargas]
):
    from atlantida_el import meta
    from atlantida_el.pipeline import cargar_externas

    try:
        with cerrojo(
            cargas.config.url_dwh,
            cargas.espera_cerrojo,
            avisar=context.log.info,
            aplicacion=_aplicacion(context, "cargas_externas"),
        ):
            r = cargar_externas(
                cargas.config,
                reiniciar=config.reiniciar,
                cliente_rs=cargas.cliente_rs,
                dormir=cargas.dormir,
            )
            ultimas = _ultimas_externas(cargas.config.url_dwh)
        aviso = meta.aviso_rate_shopper(cargas.config.url_dwh)
    except Exception as exc:  # también los no previstos (dlt, psycopg): ninguno sin enmascarar
        # from None: la causa original viajaría a la corrida con su mensaje sin enmascarar.
        raise fallo(exc, cargas.secretos()) from None
    secretos = cargas.secretos()
    motivos = {t: sin_secretos(m, secretos) for t in TABLAS_EXT if (m := _motivo(ultimas.get(t)))}
    if aviso:
        detalle = "; ".join(f"{t}: {m}" for t, m in motivos.items())
        context.log.warning(f"{aviso} Motivo: {detalle}" if detalle else aviso)
    for t in TABLAS_EXT:
        metadata = {
            "filas_nuevas_o_cambiadas": r.filas.get(t, 0),
            "estado": ultimas.get(t, {}).get("estado", "desconocido"),
        }
        if t in motivos:
            metadata["motivo"] = motivos[t]
        yield dg.MaterializeResult(asset_key=["raw_ext", t], metadata=metadata)
