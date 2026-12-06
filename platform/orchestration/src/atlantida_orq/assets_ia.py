"""Assets de IA (grupo «ia»): envuelven atlantida_ia sin reimplementarlo. Escriben en ml (y las
fichas en meta.modelo_ia) con el rol ml_writer bajo el cerrojo del almacén; el modo (con o sin LLM,
local o externo) va en los metadatos de cada materialización. Sin LLM (perfil lite) todo funciona
con reglas y modelos clásicos. El modelo de las reseñas es siempre el oficial
(atlantida_ia.modelos.oficial).

Lo que espera a un LLM (la muestra de reseñas y su evaluación) no retiene el cerrojo mientras
espera: lo toma solo para escribir, y tiene presupuesto de tiempo (IA_LLM_MAX_SEGUNDOS).

Sin `from __future__ import annotations` a propósito: Dagster lee las anotaciones."""

import os
from collections.abc import Callable

import dagster as dg
from atlantida_el.cerrojo import cerrojo

from .recursos import Cargas, fallo

GRUPO = "ia"
PROPIETARIOS = ["team:datos"]
_K = dg.AssetKey
_TIPOS = {"python", "postgres"}


def _spec(clave: list[str], deps: list[list[str]], descripcion: str) -> dg.AssetSpec:
    return dg.AssetSpec(
        clave,
        group_name=GRUPO,
        owners=PROPIETARIOS,
        kinds=_TIPOS,
        deps=[_K(d) for d in deps],
        description=descripcion,
    )


def _secretos(cargas: Cargas) -> dict[str, str]:
    return {
        **cargas.secretos(),
        **{
            v: os.environ.get(v, "")
            for v in ("ML_WRITER_PASSWORD", "BI_READER_PASSWORD", "LLM_API_KEY")
        },
    }


def _entero(variable: str, defecto: int) -> int:
    return int(os.environ.get(variable) or defecto)


class _Paso:
    """Modo, cliente del LLM (o None), URL del rol ml_writer y el cerrojo del almacén con el
    nombre de la corrida. Los errores se relanzan enmascarados y sin causa (from None)."""

    def __init__(self, context: dg.AssetExecutionContext, cargas: Cargas, nombre: str):
        self.context, self.cargas, self.nombre = context, cargas, nombre

    def __enter__(self):
        from atlantida_ia.conexiones import url_ml_writer
        from atlantida_ia.llm import crear_cliente
        from atlantida_ia.modo import detectar_modo

        try:
            self.modo = detectar_modo()
            self.context.log.info(self.modo.linea())
            self.cliente = crear_cliente(self.modo)
        except Exception as exc:
            raise fallo(exc, _secretos(self.cargas)) from None
        self.url = url_ml_writer()
        return self

    def __exit__(self, tipo, exc, tb):
        if exc is None or isinstance(exc, dg.Failure):
            return False
        # psycopg, httpx, scikit-learn…: ningún mensaje sin enmascarar ni la causa original.
        raise fallo(exc, _secretos(self.cargas)) from None

    def bloqueo(self):
        return cerrojo(
            self.url,
            self.cargas.espera_cerrojo,
            avisar=self.context.log.info,
            variable_clave="ML_WRITER_PASSWORD",
            aplicacion=f"dagster {self.context.run.run_id[:8]} {self.nombre}",
        )

    def con_cerrojo(self, funcion: Callable):
        with self.bloqueo():
            return funcion(self.url, self.modo, self.cliente)


def _metricas(metricas) -> dict[str, float]:
    return {f"{m.metrica}_{m.corte}": float(m.valor) for m in metricas if m.valor is not None}


# Laboratorio L8: las funciones que completa el alumnado, por pieza (su módulo y sus huecos).
PIEZAS_DEL_ALUMNO = {
    "anomalias": ("anomalias.py", frozenset({"_escala_movil", "puntuar_serie"})),
    "prevision": ("prevision.py", frozenset({"errores"})),
}
VER_LA_TRAZA = "ejecuta make -C platform ia para ver el error con su traza"


def _en_la_pieza(exc: BaseException, pieza: str) -> str | None:
    """«fichero, línea N» del marco más profundo del módulo de la pieza si el error pasa por una
    de las funciones que completa el alumnado; si no (el almacén, una biblioteca fuera de ellas),
    None."""
    import traceback
    from pathlib import Path

    fichero, funciones = PIEZAS_DEL_ALUMNO[pieza]
    marcos = [
        m for m in traceback.extract_tb(exc.__traceback__) if Path(m.filename).name == fichero
    ]
    if not any(m.name in funciones for m in marcos):
        return None
    return f"{fichero}, línea {marcos[-1].lineno}"


def _pieza_a_medias(
    context: dg.AssetExecutionContext, modo, exc: Exception, pieza: str
) -> dg.MaterializeResult:
    """Laboratorio L8, cuando la pieza del alumnado no termina:
    - el hueco (NotImplementedError("completa …")) avisa con una línea;
    - un error real dentro de sus funciones (ValueError, KeyError, IndexError…) se registra en una
      línea con su tipo, la pieza y el fichero, sin traza ni mensaje (podría llevar valores).
    En los dos casos no escribe nada nuevo en ml y termina, y su check avisa en WARN: con un fallo,
    el segundo tramo de dbt (un solo paso), gobierno y el lakehouse se quedarían sin materializar.
    Cualquier otro error se relanza (y _Paso lo convierte en fallo, como siempre)."""
    from atlantida_ia.huecos import SIN_COMPLETAR, hueco_sin_completar

    linea = hueco_sin_completar(exc)
    if linea is not None:
        context.log.warning(SIN_COMPLETAR + linea)
        return dg.MaterializeResult(metadata={"sin_completar": linea, "modo": modo.linea()})
    donde = _en_la_pieza(exc, pieza)
    if donde is None or isinstance(exc, dg.Failure):
        raise exc
    error = f"{type(exc).__name__} en {donde}"
    context.log.error(
        f"La pieza {pieza} falla ({error}): no publica nada nuevo y el diario sigue; "
        f"{VER_LA_TRAZA}."
    )
    return dg.MaterializeResult(metadata={"error_pieza": error, "modo": modo.linea()})


@dg.multi_asset(
    name="resenas_ia",
    specs=[
        _spec(
            ["ml", "resena_aspecto"],
            [["staging", "stg_pms__resenas"]],
            "Aspecto y polaridad de cada reseña con el modelo oficial (y la muestra del LLM, si "
            "lo hay).",
        ),
        _spec(
            ["ml", "resena_sentimiento"],
            [["staging", "stg_pms__resenas"]],
            "Tono de cada reseña (registro de lo clasificado) y recomendación imputada (solo "
            "análisis).",
        ),
        _spec(
            ["meta", "modelo_ia"],
            [["staging", "stg_pms__resenas"]],
            "Fichas de los modelos de IA; la oficial dice qué modelo alimenta el semáforo de "
            "aspectos (la publica este paso con su evaluación).",
        ),
    ],
    description=(
        "Clasifica con el modelo oficial las reseñas nuevas o cambiadas, imputa la recomendación "
        "y publica las métricas del corpus y la ficha oficial."
    ),
)
def resenas_ia(context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]):
    """Solo el modelo oficial (local, segundos): corre entre los dos tramos de dbt."""
    from atlantida_ia import imputacion, resenas
    from atlantida_ia.modelos import oficial

    with _Paso(context, cargas, "resenas_ia") as p:
        nombre = oficial().nombre

        def hacer(url, modo, _cliente):
            r = resenas.enriquecer(url, modo, evaluar=True)
            return r, imputacion.imputar(url, modo)

        r, i = p.con_cerrojo(hacer)
    meta = {
        "modo": p.modo.linea(),
        "modelo": nombre,
        "version_modelo": r.version,
        "clasificadas": r.clasificadas,
        "huerfanas_borradas": r.huerfanas,
    }
    yield dg.MaterializeResult(asset_key=["ml", "resena_aspecto"], metadata=meta)
    yield dg.MaterializeResult(
        asset_key=["ml", "resena_sentimiento"], metadata={**meta, "imputadas": i.imputadas}
    )
    yield dg.MaterializeResult(
        asset_key=["meta", "modelo_ia"], metadata={"modo": p.modo.linea(), "oficial": nombre}
    )


@dg.asset(
    key=["ml", "muestra_llm"],
    group_name=GRUPO,
    owners=PROPIETARIOS,
    kinds=_TIPOS,
    deps=[_K(["ml", "resena_sentimiento"]), _K(["marts_kpi", "objetivo_logro"])],
    description=(
        "Muestra reciente de reseñas clasificada por el LLM (si lo hay), después del almacén y "
        "con presupuesto de tiempo; sin LLM no hace nada."
    ),
)
def muestra_llm(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from atlantida_ia import resenas

    with _Paso(context, cargas, "muestra_llm") as p:
        if p.cliente is None:
            context.log.info(
                "Sin LLM: no hay muestra que clasificar (el modelo oficial ya clasifica todas "
                "las reseñas)."
            )
            return dg.MaterializeResult(metadata={"modo": p.modo.linea(), "con_llm": 0})
        # Sin el cerrojo mientras espera al LLM: muestra_llm lo toma (bloqueo) solo para escribir.
        r = resenas.muestra_llm(
            p.url,
            p.modo,
            p.cliente,
            max_llm=_entero("IA_LLM_MAX_RESENAS", 200),
            max_segundos=_entero("IA_LLM_MAX_SEGUNDOS", 300),
            bloqueo=p.bloqueo,
        )
    if r.agotado:
        context.log.warning("Se acabó el presupuesto de tiempo del LLM (IA_LLM_MAX_SEGUNDOS).")
    return dg.MaterializeResult(
        metadata={
            "modo": p.modo.linea(),
            "con_llm": r.con_llm,
            "fallidas": r.fallidas,
            "datos_personales_redactados": r.redactadas,
            "presupuesto_agotado": r.agotado,
        }
    )


@dg.asset(
    key=["ml", "prevision_ocupacion"],
    group_name=GRUPO,
    owners=PROPIETARIOS,
    kinds=_TIPOS,
    deps=[_K(["marts_core", "fct_reserva"]), _K(["marts_core", "fct_ocupacion_diaria"])],
    description=(
        "Ocupación prevista a 90 días por hotel (pickup, AutoETS y estacional ingenuo) con su "
        "backtest."
    ),
)
def prevision_ocupacion(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from atlantida_ia import prevision
    from atlantida_ia.huecos import SIN_COMPLETAR

    with _Paso(context, cargas, "prevision") as p:
        try:
            inf = p.con_cerrojo(lambda url, modo, _c: prevision.ejecutar_prevision(url, modo))
        except Exception as exc:
            return _pieza_a_medias(context, p.modo, exc, "prevision")
    meta = {
        "modo": p.modo.linea(),
        "origen": str(inf.origen),
        "filas": inf.filas,
        **_metricas(m for m in inf.metricas if m.corte == "total"),
    }
    if inf.motivo and inf.motivo.startswith(SIN_COMPLETAR):
        # Sin `errores`, la previsión y su ficha se publican sin métricas del backtest (F2).
        context.log.warning(inf.motivo)
        meta["sin_completar"] = inf.motivo.removeprefix(SIN_COMPLETAR)
    elif inf.motivo:
        context.log.warning(f"Previsión no calculada: {inf.motivo}")
    return dg.MaterializeResult(metadata=meta)


@dg.asset(
    key=["ml", "anomalia_kpi"],
    group_name=GRUPO,
    owners=PROPIETARIOS,
    kinds=_TIPOS,
    deps=[_K(["marts_kpi", "kpi_diario"])],
    description=(
        "Días anómalos de los KPI diarios por hotel y cadena, con su evaluación por inyección."
    ),
)
def anomalias_kpi(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from atlantida_ia import anomalias

    with _Paso(context, cargas, "anomalias") as p:
        try:
            inf = p.con_cerrojo(lambda url, modo, _c: anomalias.ejecutar_anomalias(url, modo))
        except Exception as exc:
            return _pieza_a_medias(context, p.modo, exc, "anomalias")
    return dg.MaterializeResult(
        metadata={
            "modo": p.modo.linea(),
            "series": inf.series,
            "dias_anomalos": inf.anomalias,
            **_metricas(inf.metricas),
        }
    )


@dg.multi_asset(
    name="segmentacion",
    specs=[
        _spec(
            ["ml", "segmento_huesped"],
            [
                ["marts_core", "fct_reserva"],
                ["marts_core", "fct_cargo_folio"],
                ["marts_core", "dim_huesped"],
            ],
            "Segmento de comportamiento de cada huésped del golden record.",
        ),
        _spec(
            ["ml", "segmento_perfil"],
            [["marts_core", "fct_reserva"]],
            "Perfil y nombre de cada segmento.",
        ),
    ],
    description=(
        "Segmentación k-medias de los huéspedes (sin atributos protegidos), con silueta y "
        "estabilidad."
    ),
)
def segmentacion(context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]):
    from atlantida_ia import segmentacion as seg

    with _Paso(context, cargas, "segmentacion") as p:
        inf = p.con_cerrojo(lambda url, modo, _c: seg.ejecutar_segmentacion(url, modo))
    if inf.motivo:
        context.log.warning(f"Segmentación no calculada: {inf.motivo}")
    meta = {
        "modo": p.modo.linea(),
        "huespedes": inf.huespedes,
        "k": inf.k,
        **_metricas(m for m in inf.metricas if m.corte == "total"),
    }
    yield dg.MaterializeResult(asset_key=["ml", "segmento_huesped"], metadata=meta)
    yield dg.MaterializeResult(asset_key=["ml", "segmento_perfil"], metadata=meta)


@dg.asset(
    key=["ml", "texto_sql_resultado"],
    group_name=GRUPO,
    owners=PROPIETARIOS,
    kinds=_TIPOS,
    deps=[
        _K(["marts_core", "fct_noche_estancia"]),
        _K(["marts_core", "fct_reserva"]),
        _K(["marts_core", "fct_resena"]),
    ],
    description=(
        "Evaluación del texto a SQL con el conjunto fijo de preguntas y, si hay LLM, de su "
        "clasificación de reseñas (job manual evaluacion_ia)."
    ),
)
def evaluacion_ia(
    context: dg.AssetExecutionContext, cargas: dg.ResourceParam[Cargas]
) -> dg.MaterializeResult:
    from atlantida_ia import evaluacion_sql, resenas

    with _Paso(context, cargas, "evaluacion_ia") as p:
        if p.cliente is not None:
            # Reglas, clásico y LLM con la misma muestra del corpus: calcula sin el cerrojo y lo
            # toma solo para publicar.
            resenas.evaluar_llm(
                p.url,
                p.modo,
                p.cliente,
                max_filas=_entero("IA_LLM_MAX_EVALUACION", 150),
                bloqueo=p.bloqueo,
            )
        # Las preguntas se responden con el almacén quieto (como atlantida-ia evaluar-texto-sql).
        resultados = p.con_cerrojo(
            lambda url, modo, cliente: evaluacion_sql.ejecutar_evaluacion(url, modo, cliente)
        )
    return dg.MaterializeResult(
        metadata={
            "modo": p.modo.linea(),
            "traductor": p.cliente.nombre if p.cliente is not None else "reglas (sin LLM)",
            "preguntas": len(resultados),
            "correctas": sum(r.correcta for r in resultados),
        }
    )


# --- Checks (avisos) ------------------------------------------------------------------------------
# Laboratorio L8: un check de una pieza que no está al día dice qué hacer si el paso registró un
# error de la pieza (la corrida no lo muestra entero).
_SI_FALLA = {
    "si_falla": "si el paso dice que la pieza falla, " + VER_LA_TRAZA,
}


def _consultar(sql: str, params: tuple = ()) -> tuple:
    import psycopg
    from atlantida_ia.conexiones import url_ml_writer

    secretos = {"ML_WRITER_PASSWORD": os.environ.get("ML_WRITER_PASSWORD", "")}
    try:
        with psycopg.connect(url_ml_writer(), connect_timeout=10) as c:
            return c.execute(sql, params).fetchone()
    except Exception as exc:
        raise fallo(exc, secretos) from None


@dg.asset_check(
    asset=_K(["ml", "resena_sentimiento"]),
    name="resenas_clasificadas",
    blocking=False,
    description=(
        "Al menos el 99 % de las reseñas clasificables (con texto, en español) tienen "
        "clasificación del modelo oficial al día (su versión y el texto actual)."
    ),
)
def resenas_clasificadas() -> dg.AssetCheckResult:
    from atlantida_ia.modelos import oficial

    o = oficial()
    total, hechas = _consultar(
        "select count(*), count(s.review_id) from staging.stg_pms__resenas r "
        "left join ml.resena_sentimiento s on s.review_id = r.resena_id and s.modelo = %s "
        "and s.version_modelo = %s and s.huella_texto = md5(r.texto) "
        "where r.texto is not null and r.idioma = 'es'",
        (o.nombre, o.version()),
    )
    cobertura = hechas / total if total else 1.0
    return dg.AssetCheckResult(
        passed=cobertura >= 0.99,
        severity=dg.AssetCheckSeverity.WARN,
        metadata={
            "cobertura": cobertura,
            "resenas": total,
            "clasificadas": hechas,
            "modelo": o.nombre,
        },
    )


@dg.asset_check(
    asset=_K(["ml", "prevision_ocupacion"]),
    name="prevision_al_dia",
    blocking=False,
    description="Frescura: hay previsión cuyo origen es el último día de reservas del almacén.",
)
def prevision_al_dia() -> dg.AssetCheckResult:
    origen, corte = _consultar(
        "select (select max(origen) from ml.prevision_ocupacion), "
        "(select max(fecha_reserva) from marts_core.fct_reserva)"
    )
    al_dia = origen is not None and origen == corte
    return dg.AssetCheckResult(
        passed=al_dia,
        severity=dg.AssetCheckSeverity.WARN,
        metadata={
            "origen": str(origen),
            "ultimo_dia_de_reservas": str(corte),
            **({} if al_dia else _SI_FALLA),
        },
    )


@dg.asset_check(
    asset=_K(["ml", "anomalia_kpi"]),
    name="anomalias_completas",
    blocking=False,
    description="Volumen: una fila de anomalías por cada valor de marts_kpi.kpi_diario.",
)
def anomalias_completas() -> dg.AssetCheckResult:
    from atlantida_ia.anomalias import METODO

    filas, esperadas = _consultar(
        "select (select count(*) from ml.anomalia_kpi where metodo = %s), "
        "(select count(*) from marts_kpi.kpi_diario where valor is not null)",
        (METODO,),
    )
    completas = filas == esperadas and filas > 0
    return dg.AssetCheckResult(
        passed=completas,
        severity=dg.AssetCheckSeverity.WARN,
        metadata={"filas": filas, "esperadas": esperadas, **({} if completas else _SI_FALLA)},
    )


ASSETS_IA = [
    resenas_ia,
    muestra_llm,
    prevision_ocupacion,
    anomalias_kpi,
    segmentacion,
    evaluacion_ia,
]
CHECKS_IA = [resenas_clasificadas, prevision_al_dia, anomalias_completas]
