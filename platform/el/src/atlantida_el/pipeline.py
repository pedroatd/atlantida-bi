"""Ejecución de las cargas con dlt y registro de cada tabla en meta.carga."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import dlt
import httpx
import psycopg
from atlantida_def import cargar_definicion
from psycopg import sql

from . import meta
from .config import ConfigEL
from .errores import (
    FALTA_SIM_API_TOKEN,
    DwhSinMigrar,
    ErrorDeCarga,
    TokenNoValido,
    causa_raiz,
    error_de_conexion,
)
from .esquema import tablas_desde_api, tablas_desde_catalogo
from .fuente_api import ClienteCambios, fuente_api
from .fuente_externa import (
    FUENTES_INSTANTANEA,
    TABLAS_RATE_SHOPPER,
    ClienteRateShopper,
    ProveedorNoDisponible,
    definiciones_externas,
    fuente_externa,
)
from .fuente_pms import fuente_pms
from .integridad import contar_huerfanas, nombres, relaciones_del_contrato
from .secretos import enmascarar

NOMBRE_PMS = "atlantida_pms"
NOMBRE_EXT = "atlantida_ext"


PASADAS_MAXIMAS: int = 3
"""Pasadas de una carga del PMS como mucho: la 1.ª y hasta dos más si quedan filas sin su madre."""
ESPERA_SONDEO: float = 2.0
"""Segundos entre dos lecturas del corte del PMS servido mientras se espera a que avance."""
SONDEO_TIMEOUT: float = 10.0
"""Segundos como mucho de cada petición a /v1/salud durante la espera (y nunca más de lo que queda
de la espera, con un mínimo de SONDEO_MINIMO): un /v1/salud colgado no alarga la espera."""
SONDEO_MINIMO: float = 1.0
MENSAJE_ESPERA = (
    "Quedan filas sin su madre en raw_pms: se espera a que el PMS servido avance su corte para "
    "completarlas."
)
CONSEJO_HUERFANAS = (
    "pueden completarse en una carga posterior, cuando el PMS avance; si persisten, compruébalo "
    "con atlantida-el integridad y vuelve a cargar desde cero (atlantida-el cargar --solo pms "
    "--reiniciar)"
)
"""Lo que se hace con las filas sin su madre que quedan tras las pasadas, sin prometer que la
próxima carga las complete (una fila confirmada por debajo del cursor no vuelve a leerse) y sin
cifras (GR27). Lo usan el AVISO de atlantida-el cargar y el de Dagster."""


@dataclass
class ResultadoCarga:
    filas: dict[str, int] = field(default_factory=dict)
    load_ids: list[str] = field(default_factory=list)
    pasadas: int = 1
    huerfanas: list[str] = field(default_factory=list)  # nombres de relación, sin recuentos


def espera_corte() -> int:
    """Segundos que una carga desde la API espera, como mucho, a que avance el corte antes de
    otra pasada (EL_ESPERA_CORTE; vacía o sin fijar, 60). Los contenedores de la plataforma
    (make el, Dagster) la reciben de platform/.env por compose.yaml: tras cambiarla, recrea los
    contenedores con make -C platform up."""
    valor = (os.environ.get("EL_ESPERA_CORTE") or "60").strip()
    if not valor.isdigit():
        raise ValueError(
            f"EL_ESPERA_CORTE debe ser un número entero de segundos mayor o igual que 0, no "
            f"{valor!r}: corrígela en platform/.env (o en el entorno desde el que ejecutas "
            "atlantida-el) y recrea los contenedores con make -C platform up."
        )
    return int(valor)


def aviso_huerfanas(r: ResultadoCarga) -> str | None:
    """El AVISO de una carga que terminó con filas sin su madre: los nombres de las relaciones y
    el número de pasadas, nada más (ni recuentos, ni ids, ni fechas)."""
    if not r.huerfanas:
        return None
    pasadas = f"{r.pasadas} pasada{'s' if r.pasadas != 1 else ''}"
    return (
        f"AVISO carga: tras {pasadas} quedan filas sin su madre en {', '.join(r.huerfanas)}; "
        f"{CONSEJO_HUERFANAS}"
    )


Definicion = tuple[dict[str, dict], str, tuple[str, ...]]  # (hints, disposición, clave)


def crear_pipeline(nombre: str, dataset: str, config: ConfigEL) -> dlt.Pipeline:
    """El estado incremental vive en el DWH (_dlt_pipeline_state): en un contenedor efímero el
    estado local está vacío y sync_destination() lo recupera antes de construir la fuente.
    Crear el pipeline antes que la fuente también hace que dlt.current apunte a este pipeline."""
    pipeline = dlt.pipeline(
        pipeline_name=nombre,
        destination=dlt.destinations.postgres(credentials=config.url_dwh),
        dataset_name=dataset,
        pipelines_dir=str(config.dir_dlt),
    )
    pipeline.sync_destination()
    return pipeline


_SQL_DE_DLT = {
    "text": "varchar", "bigint": "bigint", "bool": "boolean", "date": "date",
    "timestamp": "timestamptz", "double": "double precision",
}  # fmt: skip


def _tipo_sql(hint: dict) -> str:
    if hint["data_type"] == "decimal":
        return f"numeric({hint['precision']},{hint['scale']})"
    return _SQL_DE_DLT[hint["data_type"]]


def asegurar_tablas(
    dataset: str,
    definiciones: dict[str, Definicion],
    config: ConfigEL,
) -> list[str]:
    """dlt solo crea una tabla cuando recibe filas. Las que no han recibido ninguna (tablas del
    PMS vacías, el rate shopper caído en la primera carga) se crean vacías con su esquema, porque
    staging las lee. Devuelve las creadas."""
    with psycopg.connect(config.url_dwh) as c:
        existentes = {
            t
            for (t,) in c.execute(
                "select table_name from information_schema.tables where table_schema = %s",
                (dataset,),
            )
        }
    faltan = {n: d for n, d in definiciones.items() if n not in existentes}
    if not faltan:
        return []

    # Se crean con SQL y no con dlt: una tabla que dlt materializa vacía lleva _dlt_id y
    # _dlt_load_id (NOT NULL) y las cargas Arrow posteriores no las traen. Así la tabla vacía
    # tiene exactamente las columnas de la definición, las mismas que tendrá al recibir filas.
    with psycopg.connect(config.url_dwh) as c:
        for nombre, (hints, _disposicion, clave) in faltan.items():
            columnas = sql.SQL(", ").join(
                sql.SQL("{} {}{}").format(
                    sql.Identifier(col),
                    sql.SQL(_tipo_sql(h)),
                    # dlt marca NOT NULL las columnas de la clave primaria de las tablas merge
                    sql.SQL("" if h.get("nullable", True) and col not in clave else " not null"),
                )
                for col, h in hints.items()
            )
            c.execute(
                sql.SQL("create table if not exists {}.{} ({})").format(
                    sql.Identifier(dataset), sql.Identifier(nombre), columnas
                )
            )
    return sorted(faltan)


def analizar(dataset: str, config: ConfigEL) -> None:
    """ANALYZE de las tablas recién cargadas: sin estadísticas, el planificador puede elegir un
    plan pésimo en el primer dbt tras una carga (el autovacuum aún no ha pasado)."""
    with psycopg.connect(config.url_dwh, autocommit=True) as c:
        tablas = [
            t
            for (t,) in c.execute(
                "select tablename from pg_tables where schemaname = %s and tablename !~ '^_dlt'",
                (dataset,),
            )
        ]
        for t in tablas:
            c.execute(sql.SQL("analyze {}.{}").format(sql.Identifier(dataset), sql.Identifier(t)))


def contar_filas(dataset: str, tablas: Iterable[str], config: ConfigEL) -> dict[str, int]:
    """Recuento de cada tabla raw tras la carga: el check de volumen de Dagster lo compara con el
    de la carga anterior (una tabla raw solo pierde filas si se reinicia)."""
    with psycopg.connect(config.url_dwh) as c:
        existentes = {
            t
            for (t,) in c.execute(
                "select tablename from pg_tables where schemaname = %s", (dataset,)
            )
        }
        return {
            t: c.execute(
                sql.SQL("select count(*) from {}.{}").format(
                    sql.Identifier(dataset), sql.Identifier(t)
                )
            ).fetchone()[0]
            for t in tablas
            if t in existentes
        }


def _ejecutar(
    pipeline: dlt.Pipeline,
    fuente,
    tablas: list[str],
    fuente_meta: str,
    config: ConfigEL,
    reiniciar: bool,
    estado_de: Callable[[str], str] = lambda t: "ok",
    detalle_de: Callable[[str], dict] = lambda t: {},
    definiciones: dict[str, Definicion] | None = None,
    al_terminar: Callable[[], dict] = dict,
) -> ResultadoCarga:
    """`al_terminar` se llama tras cargar, antes de cerrar las filas de meta.carga: lo que
    devuelve va al detalle de todas (p. ej., las relaciones que quedan sin madre). Va fuera del
    try de la carga: si falla, la carga ya terminó, así que sus filas se cierran en su estado
    (sin ese detalle) y el error se propaga después."""
    ids = {t: meta.abrir(config.url_dwh, fuente_meta, t) for t in tablas}
    try:
        # reiniciar: vacía las tablas y el estado incremental (drop_data, no DROP TABLE: las vistas
        # de staging dependen de ellas y una resiembra del profesor no debe romper el almacén).
        info = pipeline.run(
            fuente, refresh="drop_data" if reiniciar else None, loader_file_format="csv"
        )
        normalizado = pipeline.last_trace.last_normalize_info
        cuentas = normalizado.row_counts if normalizado else {}
        res = ResultadoCarga({t: int(cuentas.get(t, 0)) for t in tablas}, list(info.loads_ids))
        if definiciones:
            asegurar_tablas(pipeline.dataset_name, definiciones, config)
        analizar(pipeline.dataset_name, config)
        totales = contar_filas(pipeline.dataset_name, tablas, config)
    except Exception as exc:
        raiz = causa_raiz(exc)
        texto = enmascarar(str(raiz), os.environ)
        for i in ids.values():
            meta.cerrar(config.url_dwh, i, "error", None, {"error": texto[:500]})
        if type(raiz).__name__ == "InsufficientPrivilege":
            raise DwhSinMigrar(
                f"El rol loader no tiene permisos en el DWH ({texto.splitlines()[0]}): "
                "ejecuta make migrar."
            ) from exc
        if isinstance(raiz, ErrorDeCarga):
            raise raiz from exc
        raise
    fallo: Exception | None = None
    try:
        comun = al_terminar()
    except Exception as exc:
        comun, fallo = {}, exc
    for t, i in ids.items():
        detalle = {
            "pipeline": pipeline.pipeline_name,
            "load_ids": res.load_ids,
            "reiniciar": reiniciar,
            **({"filas_tabla": totales[t]} if t in totales else {}),
            **detalle_de(t),
            **comun,
        }
        meta.cerrar(config.url_dwh, i, estado_de(t), res.filas[t], detalle)
    if fallo is not None:
        raise fallo
    return res


def _tablas_pms(config: ConfigEL):
    try:
        with psycopg.connect(config.url_pms, connect_timeout=10) as c:
            return tablas_desde_catalogo(c)
    except psycopg.OperationalError as exc:
        raise error_de_conexion("el PMS", exc, config.variable_clave_pms) from None


def _definiciones(tablas) -> dict[str, Definicion]:
    return {
        n: (t.hints(), t.disposicion, t.clave if t.disposicion == "merge" else ())
        for n, t in tablas.items()
    }


class _SinTiempo(Exception):
    """Se acabó el tiempo de la espera del corte en mitad de los reintentos de un sondeo."""


def _sondeo_acotado(
    url: str,
    token: str,
    http: httpx.Client | None,
    dormir: Callable[[float], None],
    reloj: Callable[[], float],
) -> Callable[[float], str]:
    """Una lectura del corte (/v1/salud) que no pasa de `restante` segundos más SONDEO_TIMEOUT:
    cada petición lleva un timeout de min(SONDEO_TIMEOUT, restante) (al menos SONDEO_MINIMO) y las
    pausas de los reintentos se recortan a lo que queda; sin tiempo, _SinTiempo. Usa un cliente
    de la API nuevo con el httpx.Client de la carga (`http`, con su timeout cambiado solo durante
    el sondeo) o con uno propio."""

    def sondear(restante: float) -> str:
        fin = reloj() + restante

        def dormir_acotado(segundos: float) -> None:
            queda = fin - reloj()
            if queda <= 0:
                raise _SinTiempo
            dormir(min(segundos, queda))

        plazo = httpx.Timeout(max(min(SONDEO_TIMEOUT, restante), SONDEO_MINIMO))
        if http is None:
            with httpx.Client(timeout=plazo) as propio:
                return ClienteCambios(url, token, propio, dormir=dormir_acotado).corte()
        antes = http.timeout
        http.timeout = plazo
        try:
            return ClienteCambios(url, token, http, dormir=dormir_acotado).corte()
        finally:
            http.timeout = antes

    return sondear


def _corte_posterior(
    sondear: Callable[[float], str],
    anterior: str,
    tope: int,
    dormir: Callable[[float], None],
    reloj: Callable[[], float] = time.monotonic,
) -> str | None:
    """Espera, como mucho `tope` segundos (EL_ESPERA_CORTE) de tiempo real (`reloj`), a que el
    corte del PMS servido sea posterior a `anterior`, sondeando /v1/salud cada ESPERA_SONDEO
    segundos. El tope cuenta también lo que tarda cada sondeo, y cada sondeo recibe lo que queda
    (`sondear(restante)`, ver _sondeo_acotado): con un /v1/salud lento o colgado, la espera no
    pasa del tope más SONDEO_TIMEOUT. Devuelve el corte nuevo, o None si no avanza en ese tiempo.
    Los errores de la API (409, token, servidor caído antes del tope) se propagan. El mensaje de
    la espera no da el instante del reloj ni la escala."""
    limite = datetime.fromisoformat(anterior)
    inicio = reloj()
    avisado = False
    while True:
        try:
            corte = sondear(max(tope - (reloj() - inicio), 0.0))
        except _SinTiempo:
            return None
        if datetime.fromisoformat(corte) > limite:
            return corte
        transcurrido = reloj() - inicio
        if transcurrido >= tope:
            return None
        if not avisado:
            print(MENSAJE_ESPERA, file=sys.stderr, flush=True)
            avisado = True
        dormir(min(ESPERA_SONDEO, tope - transcurrido))


def cargar_pms(
    config: ConfigEL,
    reiniciar: bool = False,
    cliente_api: httpx.Client | None = None,
    dormir: Callable[[float], None] = time.sleep,
    reloj: Callable[[], float] = time.monotonic,
) -> ResultadoCarga:
    """Carga incremental del PMS en raw_pms desde el origen configurado (pms o api). El orden
    importa: comprobar el origen (meta.carga), crear el pipeline y recuperar su estado del DWH,
    y solo entonces construir la fuente.

    Pasadas de integridad: con el vivo del profesor en marcha, una reserva que cambia después del
    corte de la sincronización no llega, pero sus noches sin cambios sí, y quedan sin su madre.
    Si tras una pasada hay filas hijas sin madre (relaciones del contrato) cargadas en esta carga
    (en cualquiera de sus pasadas), se hace otra, hasta PASADAS_MAXIMAS; las que vienen de una
    carga anterior no piden otra pasada, pero se nombran igual. Desde la API, antes se espera a
    que el corte avance (la pasada siguiente lee hasta el corte nuevo); sin avance no hay pasada
    nueva. Si al final siguen, la carga no falla:
    devuelve sus nombres para el AVISO, que dice qué hacer si persisten (CONSEJO_HUERFANAS)."""
    meta.comprobar(config.url_dwh)
    meta.comprobar_origen(config.url_dwh, config.origen, reiniciar)
    cliente: ClienteCambios | None = None
    hasta, tope = "", 0
    if config.origen == "api":
        cliente = ClienteCambios(config.api_url, config.api_token, cliente_api)
        try:
            tablas = tablas_desde_api(cliente.tablas())
        except TokenNoValido:
            # Una API local sin token es válida (make servir); si pide token y no hay, se dice.
            if not config.api_token:
                raise TokenNoValido(FALTA_SIM_API_TOKEN) from None
            raise
        hasta = cliente.corte()
        tope = espera_corte()  # se lee al empezar: un valor malo falla antes de cargar nada
    else:
        tablas = _tablas_pms(config)
    pipeline = crear_pipeline(NOMBRE_PMS, "raw_pms", config)
    relaciones = relaciones_del_contrato()
    definiciones = _definiciones(tablas)
    total = ResultadoCarga()
    pasada = 0
    cargadas_en: list[datetime] = []  # el instante (_loaded_at) de cada pasada de esta carga
    while True:
        pasada += 1
        instante = datetime.now(UTC)
        cargadas_en.append(instante)
        detalle: dict = {"pasada": pasada}
        if cliente is not None:
            fuente = fuente_api(cliente, tablas, instante, hasta)
            detalle["hasta"] = hasta  # corte de esta pasada: filas con updated_at < hasta
        else:
            fuente = fuente_pms(config.url_pms, tablas, instante)
        huerfanas: list[str] = []  # todas las relaciones con huérfanas: el detalle y el AVISO
        de_esta: list[str] = []  # las que tienen huérfanas cargadas en esta carga: otra pasada

        def al_terminar(huerfanas: list[str] = huerfanas, de_esta: list[str] = de_esta) -> dict:
            de_esta.extend(
                nombres(contar_huerfanas(config.url_dwh, relaciones, cargadas_en=cargadas_en))
            )
            huerfanas.extend(nombres(contar_huerfanas(config.url_dwh, relaciones)))
            return {"huerfanas": list(huerfanas)} if huerfanas else {}

        r = _ejecutar(
            pipeline,
            fuente,
            list(tablas),
            config.origen,
            config,
            reiniciar and pasada == 1,  # las pasadas siguientes continúan, no vuelven a vaciar
            detalle_de=lambda t, d=detalle: d,
            definiciones=definiciones,
            al_terminar=al_terminar,
        )
        for t, n in r.filas.items():
            # Una tabla en replace se relee entera en cada pasada: cuenta la última, no la suma.
            relee = t in definiciones and definiciones[t][1] == "replace"
            total.filas[t] = n if relee else total.filas.get(t, 0) + n
        total.load_ids += r.load_ids
        total.pasadas, total.huerfanas = pasada, huerfanas
        if not de_esta or pasada >= PASADAS_MAXIMAS:
            return total
        if cliente is not None:  # sin cota superior (origen pms), la pasada siguiente sin esperar
            sondear = _sondeo_acotado(config.api_url, config.api_token, cliente_api, dormir, reloj)
            siguiente = _corte_posterior(sondear, hasta, tope, dormir, reloj)
            if siguiente is None:
                return total
            hasta = siguiente


def cargar_externas(
    config: ConfigEL,
    reiniciar: bool = False,
    cliente_rs: httpx.Client | None = None,
    dormir: Callable[[float], None] = time.sleep,
) -> ResultadoCarga:
    """Instantáneas externas (replace) y rate shopper (merge incremental con repaso)."""
    meta.comprobar(config.url_dwh)
    instante = datetime.now(UTC)
    calidad: dict[str, dict] = {t: {} for t in TABLAS_RATE_SHOPPER}
    rs: ClienteRateShopper | None = None
    corte = None
    if config.rate_shopper_url is None:
        # Edición del alumnado sin RS_URL: no hay rate shopper al que llamar; se anota y siguen
        # las instantáneas.
        for c in calidad.values():
            c.setdefault("fallos", []).append(meta.FALLO_SIN_RS_URL)
    else:
        rs = ClienteRateShopper(
            config.rate_shopper_url,
            cliente_rs,
            reintentos=config.reintentos_rs,
            dormir=dormir,
            token=config.rs_token,
        )
        try:
            corte = rs.corte()
            if corte is None:
                raise ProveedorNoDisponible("el rate shopper no tiene datos todavía (¿make seed?)")
        except ProveedorNoDisponible as exc:
            corte = None
            for c in calidad.values():
                c.setdefault("fallos", []).append(str(exc))
    desde = cargar_definicion().horizonte_simulado.inicio
    pipeline = crear_pipeline(NOMBRE_EXT, "raw_ext", config)
    fuente = fuente_externa(rs, corte, desde, config.tarifas_desde or desde, instante, calidad)

    def estado_de(t: str) -> str:
        if t in FUENTES_INSTANTANEA:
            return "instantanea"
        return "error" if calidad[t].get("fallos") else "ok"

    return _ejecutar(
        pipeline,
        fuente,
        [*FUENTES_INSTANTANEA, *TABLAS_RATE_SHOPPER],
        "externa",
        config,
        reiniciar,
        estado_de=estado_de,
        detalle_de=lambda t: calidad.get(t, {}),
        definiciones=definiciones_externas(),
    )
