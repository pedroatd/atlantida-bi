"""Pruebas de las tres piezas de la parte guiada del laboratorio L5: el traductor de dbt
(traductor.py), las planificaciones sin trabajo repetido (planes.py) y el sensor sobre el reloj
simulado (reloj.py), todas en platform/orchestration/src/atlantida_orq/.

Pasan cuando la pieza está completa. Cada prueba es una función test_<pieza>_… con assert, sin
fixtures: las ejecuta make -C platform l5-comprobar (en el contenedor de la plataforma, con el
manifest de dbt de la imagen) y también pytest. No leen datos ni bases de datos: las del traductor
leen el manifest de dbt; las de las planificaciones usan una instancia de Dagster temporal, y las
del reloj, instantes inventados.

Sin «from __future__ import annotations»: Dagster lee las anotaciones de las funciones."""

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

import dagster as dg

Z = ZoneInfo("Atlantic/Canary")


def _ruta(clave: dg.AssetKey) -> str:
    return "/".join(clave.path)


# --- traductor: el grafo de dbt como assets (grupo, propietario, etiqueta y linaje) -------------


@cache
def _specs() -> dict:
    """Los assets del almacén tal como los ve Dagster (construidos con TraductorAtlantida)."""
    from atlantida_orq.assets_dbt import ALMACEN

    return {s.key: s for a in ALMACEN for s in a.specs}


def test_traductor_grupo_es_la_capa():
    specs = _specs()
    distintos = sorted(_ruta(k) for k, s in specs.items() if s.group_name != k.path[0])
    assert not distintos, (
        f"{len(distintos)} assets no están en el grupo de su capa (el esquema, primera parte de "
        f"su clave), por ejemplo {distintos[:3]}"
    )
    for clave, grupo in (
        (["staging", "stg_pms__reservas"], "staging"),
        (["marts_kpi", "objetivo_logro"], "marts_kpi"),
        (["snapshots", "snp_huespedes"], "snapshots"),
    ):
        tiene = specs[dg.AssetKey(clave)].group_name
        assert tiene == grupo, f"{'/'.join(clave)}: grupo «{tiene}», se esperaba «{grupo}»"
    sin_etiqueta = sorted(_ruta(k) for k, s in specs.items() if s.tags.get("capa") != k.path[0])
    assert not sin_etiqueta, f"assets sin la etiqueta «capa» de su capa: {sin_etiqueta[:3]}"
    # Las etiquetas de dagster-dbt se conservan.
    assert all("dagster/kind/dbt" in s.tags for s in specs.values())
    from atlantida_orq.traductor import TraductorAtlantida

    nodo = {"tags": ["diario", "kpi"], "config": {"schema": "marts_kpi"}, "schema": "marts_kpi"}
    etiquetas = TraductorAtlantida().get_tags(nodo)
    assert {"diario", "kpi", "capa"} <= set(etiquetas), (
        f"un nodo con las etiquetas de dbt «diario» y «kpi» se queda con {dict(etiquetas)}: las "
        "que pone dagster-dbt por omisión se pierden"
    )


def test_traductor_propietario_de_la_capa():
    from atlantida_orq.contratos import cargar_gobierno

    gobierno = cargar_gobierno()
    specs = _specs()
    marts = {
        ("marts_kpi", "objetivo_logro"): ["team:direccion"],
        ("marts_revenue", "rev_pickup"): ["team:revenue"],
        ("staging", "stg_pms__reservas"): ["team:datos"],
    }
    for clave, dueno in marts.items():
        tiene = list(specs[dg.AssetKey(list(clave))].owners)
        assert tiene == dueno, f"{'/'.join(clave)}: propietarios {tiene}, se esperaba {dueno}"
    distintos = sorted(
        _ruta(k)
        for k, s in specs.items()
        if k.path[0] in gobierno and list(s.owners) != [f"team:{gobierno[k.path[0]].propietario}"]
    )
    assert not distintos, f"assets sin el propietario de su capa en gobierno.yml: {distintos[:3]}"


def test_traductor_nada_en_default():
    en_default = sorted(_ruta(k) for k, s in _specs().items() if s.group_name == "default")
    assert not en_default, (
        f"{len(en_default)} assets en el grupo «default», por ejemplo {en_default[:3]}"
    )


def test_traductor_linaje_desde_raw():
    """Los modelos de staging del PMS leen las tablas de raw_pms (el linaje empieza en la carga) y
    ninguna otra capa lee raw_* directamente (cap. 11)."""
    specs = _specs()
    pms = [s for s in specs.values() if s.group_name == "staging" and "stg_pms__" in s.key.path[1]]
    assert pms, "no hay modelos stg_pms__* en el grupo «staging»"
    sin_raw = sorted(
        _ruta(s.key) for s in pms if not any(d.asset_key.path[0] == "raw_pms" for d in s.deps)
    )
    assert not sin_raw, f"modelos de staging sin su tabla de raw_pms aguas arriba: {sin_raw[:3]}"
    leen_raw = sorted(
        f"{_ruta(s.key)} ({s.group_name})"
        for s in specs.values()
        if s.group_name != "staging" and any(d.asset_key.path[0].startswith("raw_") for d in s.deps)
    )
    assert not leen_raw, f"assets fuera de staging que leen raw_*: {leen_raw[:3]}"


# --- planes: planificaciones que no repiten el trabajo de otra corrida ---------------------------


def _job(nombre: str) -> dg.JobDefinition:
    @dg.op(name=f"{nombre}_paso")
    def paso() -> None: ...

    @dg.job(name=nombre)
    def trabajo() -> None:
        paso()

    return trabajo


@contextmanager
def _instancia() -> Iterator[dg.DagsterInstance]:
    """Una instancia de Dagster vacía, en una carpeta temporal. Es la misma en todas las pruebas
    (crear una cuesta segundos): se vacía al entrar y al salir."""
    instancia = _instancia_temporal()
    instancia.wipe()
    try:
        yield instancia
    finally:
        instancia.wipe()


_CARPETAS: list[tempfile.TemporaryDirectory] = []  # se borran al salir de Python


@cache
def _instancia_temporal() -> dg.DagsterInstance:
    carpeta = tempfile.TemporaryDirectory(prefix="dagster-l5-")
    _CARPETAS.append(carpeta)
    (Path(carpeta.name) / "dagster.yaml").write_text("", encoding="utf-8")  # sin aviso de Dagster
    return dg.DagsterInstance.local_temp(tempdir=carpeta.name)


def _corrida(instancia, job: str, estado: dg.DagsterRunStatus, run_id: str) -> None:
    instancia.add_run(dg.DagsterRun(job_name=job, run_id=run_id, status=estado))


def _tic(plan: dg.ScheduleDefinition, instancia, cuando: datetime):
    ctx = dg.build_schedule_context(instance=instancia, scheduled_execution_time=cuando)
    return plan.evaluate_tick(ctx)


def _lanza(resultado) -> bool:
    return bool(resultado.run_requests) and not resultado.skip_message


def _plan(tipo: str, dia: int, job: str) -> dg.ScheduleDefinition:
    from atlantida_orq.cadencias import Cadencia
    from atlantida_orq.planes import planificacion_de

    return planificacion_de(Cadencia(tipo, dia), _job(job))


def test_planes_no_repite_lo_que_cubre_otra_corrida():
    from atlantida_orq.planes import corrida_que_cubre

    ahora = datetime.now(Z)  # las corridas de prueba se crean ahora
    with _instancia() as instancia:
        assert corrida_que_cubre(instancia, "compset_semanal", None) is None
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.STARTED, "diaria-en-marcha")
        previa = corrida_que_cubre(instancia, "compset_semanal", None)
        assert previa is not None and previa.run_id == "diaria-en-marcha", (
            "la diaria en marcha contiene la semanal (CUBRE): la cubre"
        )
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.SUCCESS, "diaria-hecha")
        previa = corrida_que_cubre(instancia, "compset_semanal", ahora - timedelta(minutes=30))
        assert previa is not None and previa.run_id == "diaria-hecha", (
            "una diaria terminada bien después de «desde» cubre la semanal"
        )
        assert corrida_que_cubre(instancia, "compset_semanal", None) is None, (
            "sin «desde», una corrida terminada no cubre nada"
        )
        assert corrida_que_cubre(instancia, "compset_semanal", ahora + timedelta(days=1)) is None, (
            "una diaria que terminó antes de «desde» no cubre la de hoy"
        )
        assert (
            corrida_que_cubre(instancia, "pipeline_diario", ahora - timedelta(hours=1)) is None
        ), "una corrida terminada del propio job no cubre la siguiente"
        # «desde» es un instante: el mismo instante en otra zona horaria da lo mismo. Dos zonas sin
        # cambio de hora, una muy por delante de UTC y otra por detrás.
        for zona in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):  # UTC+14 y UTC-11
            antes = (ahora - timedelta(minutes=30)).astimezone(ZoneInfo(zona))
            previa = corrida_que_cubre(instancia, "compset_semanal", antes)
            assert previa is not None and previa.run_id == "diaria-hecha", (
                f"con «desde» en la zona {zona}, la diaria terminada después la cubre igual"
            )
            despues = (ahora + timedelta(minutes=30)).astimezone(ZoneInfo(zona))
            assert corrida_que_cubre(instancia, "compset_semanal", despues) is None, (
                f"con «desde» en la zona {zona}, una diaria terminada antes no cubre"
            )
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.FAILURE, "diaria-fallida")
        assert corrida_que_cubre(instancia, "compset_semanal", ahora - timedelta(hours=1)) is None
    with _instancia() as instancia:
        _corrida(instancia, "cierre_mensual", dg.DagsterRunStatus.NOT_STARTED, "mensual-en-cola")
        previa = corrida_que_cubre(instancia, "cierre_mensual", None)
        assert previa is not None and previa.run_id == "mensual-en-cola", "el mismo job en cola"
        assert corrida_que_cubre(instancia, "compset_semanal", None) is None, (
            "cierre_mensual no contiene la semanal"
        )


def test_planes_lanza_si_nada_lo_cubre():
    semanal = _plan("semanal", 0, "compset_semanal")
    diaria = _plan("diaria", 0, "pipeline_diario")
    ahora = datetime.now(Z)
    with _instancia() as instancia:
        assert _lanza(_tic(semanal, instancia, ahora)), "sin corridas, la semanal se lanza"
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.FAILURE, "diaria-fallida")
        assert _lanza(_tic(semanal, instancia, ahora)), "una diaria que falló no cubre nada"
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.CANCELING, "diaria-cancelando")
        assert _lanza(_tic(semanal, instancia, ahora)), (
            "una diaria que se está cancelando no va a hacer el trabajo: no cubre (CUBREN)"
        )
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.SUCCESS, "diaria-hecha")
        assert _lanza(_tic(semanal, instancia, ahora + timedelta(days=1))), (
            "una diaria de otro día no cubre la semanal de hoy"
        )
        assert _lanza(_tic(diaria, instancia, ahora)), "la diaria de ayer no cubre la de hoy"
        # El botón de prueba evalúa un tic programado, no la hora de ahora: una diaria terminada
        # bien cubre el tic solo si se lanzó dentro de VENTANA_CUBRE (30 min) antes de él.
        assert not _lanza(_tic(semanal, instancia, ahora + timedelta(minutes=20))), (
            "una diaria lanzada 20 minutos antes del tic y terminada bien lo cubre"
        )
        assert _lanza(_tic(semanal, instancia, ahora + timedelta(minutes=45))), (
            "una diaria lanzada 45 minutos antes del tic (fuera de VENTANA_CUBRE) no lo cubre"
        )
    with _instancia() as instancia:
        # Cuenta cuándo se lanzó, no cuándo terminó: lanzada ahora y terminada 40 minutos después,
        # no cubre el tic de dentro de 45 minutos (la lanzó otro tic, para otro trabajo).
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.STARTED, "larga-diaria")
        fin = (ahora + timedelta(minutes=40)).timestamp()
        exito = dg.DagsterEvent(dg.DagsterEventType.RUN_SUCCESS.value, "pipeline_diario")
        instancia.report_dagster_event(exito, "larga-diaria", timestamp=fin)
        assert _lanza(_tic(semanal, instancia, ahora + timedelta(minutes=45))), (
            "una diaria lanzada fuera de VENTANA_CUBRE no cubre el tic aunque terminara dentro"
        )


def test_planes_salta_con_motivo():
    semanal = _plan("semanal", 0, "compset_semanal")
    mensual = _plan("mensual", 5, "cierre_mensual")
    ahora = datetime.now(Z)
    for estado in (dg.DagsterRunStatus.NOT_STARTED, dg.DagsterRunStatus.STARTED):
        with _instancia() as instancia:
            _corrida(instancia, "pipeline_diario", estado, "d1a2b3c4-diaria")
            r = _tic(semanal, instancia, ahora)
            assert not r.run_requests and r.skip_message, f"diaria en {estado.value}: no se lanza"
            for dato in ("compset_semanal", "pipeline_diario", "d1a2b3c4", estado.value):
                assert dato in r.skip_message, f"el motivo no dice «{dato}»: {r.skip_message}"
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.SUCCESS, "e5f6a7b8-diaria")
        r = _tic(semanal, instancia, ahora)
        assert not _lanza(r) and "e5f6a7b8" in r.skip_message, "la diaria recién hecha cubre"
    with _instancia() as instancia:
        _corrida(instancia, "cierre_mensual", dg.DagsterRunStatus.NOT_STARTED, "m1m2m3m4-mensual")
        r = _tic(mensual, instancia, datetime(2030, 1, 5, 6, 10, tzinfo=Z))
        assert not _lanza(r) and "m1m2m3m4" in r.skip_message and "cierre_mensual" in r.skip_message


def test_planes_apunta_lo_que_cubre_una_corrida_en_marcha():
    """Una corrida en marcha que cubre el tic aún puede fallar. El tic apunta en ella (etiqueta
    CUBIERTOS, con apuntar_cubierto) el job que se salta: si falla, el sensor relanzar_cubiertos
    lo lanza. Una corrida terminada bien, o una del mismo job, no se apunta."""
    from atlantida_orq.planes import CUBIERTOS

    semanal = _plan("semanal", 0, "compset_semanal")
    mensual = _plan("mensual", 5, "cierre_mensual")
    ahora = datetime.now(Z)
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.STARTED, "diaria-en-marcha")
        for _ in range(2):  # dos evaluaciones del mismo tic apuntan la semanal una sola vez
            assert not _lanza(_tic(semanal, instancia, ahora)), "la diaria en marcha cubre"
        etiquetas = instancia.get_run_by_id("diaria-en-marcha").tags
        assert etiquetas.get(CUBIERTOS) == "compset_semanal", (
            f"la diaria en marcha no lleva apuntada la semanal que cubre: {dict(etiquetas)}"
        )
    with _instancia() as instancia:
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.SUCCESS, "diaria-hecha")
        assert not _lanza(_tic(semanal, instancia, ahora)), "la diaria recién hecha cubre"
        assert CUBIERTOS not in instancia.get_run_by_id("diaria-hecha").tags, (
            "una diaria terminada bien ya hizo el trabajo: no hay nada que apuntar"
        )
    with _instancia() as instancia:
        _corrida(instancia, "cierre_mensual", dg.DagsterRunStatus.NOT_STARTED, "mensual-en-cola")
        r = _tic(mensual, instancia, datetime(2030, 1, 5, 6, 10, tzinfo=Z))
        assert not _lanza(r), "el mismo job en la cola cubre"
        assert CUBIERTOS not in instancia.get_run_by_id("mensual-en-cola").tags, (
            "una corrida del mismo job no cubre «otro» job: no se apunta"
        )


def _tics_del_dia(plan: dg.ScheduleDefinition, dia: date) -> list[datetime]:
    """Los instantes del día (en hora de Canarias) en que dispara la planificación, con el mismo
    iterador de cron que usa el daemon de Dagster (en su zona, execution_timezone)."""
    from dagster._utils.schedules import cron_string_iterator  # API interna de Dagster

    assert plan.execution_timezone == "Atlantic/Canary"
    inicio = datetime.combine(dia, time(0), tzinfo=Z)
    fin = datetime.combine(dia + timedelta(days=1), time(0), tzinfo=Z)
    tics = []
    iterador = cron_string_iterator(inicio.timestamp(), plan.cron_schedule, plan.execution_timezone)
    for tic in iterador:
        if tic >= fin:
            return tics
        tics.append(tic.astimezone(Z))
    return tics


def test_planes_dia_de_25_horas():
    """El domingo del cambio de hora de octubre (25 horas): la diaria y la semanal de ese día se
    evalúan una sola vez, en su hora, y la semanal ve la diaria que ya está en marcha."""
    dia = date(2030, 10, 27)
    inicio = datetime.combine(dia, time(0), tzinfo=Z).astimezone(UTC)
    fin = datetime.combine(dia + timedelta(days=1), time(0), tzinfo=Z).astimezone(UTC)
    assert fin - inicio == timedelta(hours=25)
    diaria = _plan("diaria", 0, "pipeline_diario")
    semanal = _plan("semanal", 6, "compset_semanal")  # los domingos
    with _instancia() as instancia:
        tics = _tics_del_dia(diaria, dia)
        assert [t.strftime("%H:%M") for t in tics] == ["06:00"]
        lanzadas = [r for r in (_tic(diaria, instancia, t) for t in tics) if _lanza(r)]
        assert len(lanzadas) == 1, "una sola diaria el día de 25 horas"
        _corrida(instancia, "pipeline_diario", dg.DagsterRunStatus.STARTED, "d25h0000-diaria")
        tics = _tics_del_dia(semanal, dia)
        assert [t.strftime("%H:%M") for t in tics] == ["06:10"]
        r = _tic(semanal, instancia, tics[0])
        assert not _lanza(r) and "d25h0000" in r.skip_message


# --- reloj: el sensor sobre el reloj simulado -----------------------------------------------------


def _cadencias() -> list:
    from atlantida_orq.cadencias import Cadencia

    # Las de atlantida.yml: diaria, semanal de los lunes y mensuales de los días 1 y 5, a las 07:00.
    return [
        Cadencia("diaria"),
        Cadencia("semanal", 0),
        Cadencia("mensual", 1),
        Cadencia("mensual", 5),
    ]


def _evaluar(estado, epoca: str, corte: datetime, ocupado: bool = False):
    from atlantida_orq.reloj import evaluar

    return evaluar(estado, epoca, corte, _cadencias(), ocupado)


def _estado(epoca: str, corte: datetime, pendientes: tuple[str, ...] = ()):
    from atlantida_orq.reloj import EstadoReloj

    return EstadoReloj(epoca, corte, pendientes)


def _nombres(peticiones) -> list[str]:
    return [p.cadencia.nombre for p in peticiones]


def test_reloj_primera_lectura_solo_fija_la_referencia():
    corte = datetime(2030, 1, 8, 9, 0, tzinfo=Z)
    peticiones, estado = _evaluar(None, "e1", corte)
    assert peticiones == [], "la primera lectura no lanza nada"
    assert estado == _estado("e1", corte), "la primera lectura fija la época y el corte"


def test_reloj_un_dia_mas_lanza_la_diaria():
    previo = _estado("e1", datetime(2030, 1, 8, 7, 30, tzinfo=Z))  # martes
    peticiones, estado = _evaluar(previo, "e1", datetime(2030, 1, 9, 7, 5, tzinfo=Z))
    assert _nombres(peticiones) == ["diaria_0700"] and estado.pendientes == ()
    assert estado.corte == datetime(2030, 1, 9, 7, 5, tzinfo=Z)
    # Se lanza a la hora de su planificación (06:00), no a la de disponibilidad (07:00).
    previo = _estado("e1", datetime(2030, 1, 8, 5, 59, tzinfo=Z))
    peticiones, _ = _evaluar(previo, "e1", datetime(2030, 1, 8, 6, 1, tzinfo=Z))
    assert _nombres(peticiones) == ["diaria_0700"]
    # Lunes a las 06:05: la diaria sí, la semanal todavía no (06:10).
    previo = _estado("e1", datetime(2030, 1, 7, 5, 59, tzinfo=Z))
    peticiones, _ = _evaluar(previo, "e1", datetime(2030, 1, 7, 6, 5, tzinfo=Z))
    assert _nombres(peticiones) == ["diaria_0700"]
    # En verano (UTC+1) también a las 06:00 de Canarias, que son las 05:00 en UTC.
    previo = _estado("e1", datetime(2030, 7, 9, 5, 59, tzinfo=Z))
    peticiones, _ = _evaluar(previo, "e1", datetime(2030, 7, 9, 6, 30, tzinfo=Z))
    assert _nombres(peticiones) == ["diaria_0700"], "en verano, la diaria sale a las 06:00 locales"


def test_reloj_ocupado_acumula():
    previo = _estado("e1", datetime(2030, 1, 6, 8, 0, tzinfo=Z))  # domingo
    lunes = datetime(2030, 1, 7, 8, 0, tzinfo=Z)
    peticiones, estado = _evaluar(previo, "e1", lunes, ocupado=True)
    assert peticiones == [], "con una corrida en marcha no se lanza nada"
    assert set(estado.pendientes) == {"diaria_0700", "semanal_lunes_0700"}
    # Diez días más mientras sigue ocupado: los mismos pendientes, sin repetirse.
    peticiones, estado = _evaluar(estado, "e1", lunes + timedelta(days=10), ocupado=True)
    assert peticiones == [] and len(estado.pendientes) == len(set(estado.pendientes))
    assert "diaria_0700" in estado.pendientes
    # Libre, con el reloj quieto: salen los pendientes, una petición por cadencia.
    peticiones, estado = _evaluar(estado, "e1", lunes + timedelta(days=10))
    nombres = _nombres(peticiones)
    assert nombres[:2] == ["diaria_0700", "semanal_lunes_0700"] and len(nombres) == len(
        set(nombres)
    )
    assert estado.pendientes == ()
    # Un pendiente de una cadencia que ya no existe se descarta.
    raro = _estado("e1", datetime(2030, 1, 8, 9, 0, tzinfo=Z), ("quincenal_0700",))
    peticiones, estado = _evaluar(raro, "e1", datetime(2030, 1, 8, 9, 0, tzinfo=Z), ocupado=True)
    assert peticiones == [] and estado.pendientes == ()


def test_reloj_nueva_epoca_reinicia():
    previo = _estado("e1", datetime(2030, 6, 1, 8, 0, tzinfo=Z), ("semanal_lunes_0700",))
    corte = datetime(2030, 1, 1, 0, 0, tzinfo=Z)
    peticiones, estado = _evaluar(previo, "e2", corte)
    assert peticiones == [] and estado == _estado("e2", corte), (
        "una época nueva empieza de cero sin lanzar, aunque el reloj retroceda"
    )


def test_reloj_parado_o_hacia_atras_no_lanza():
    previo = _estado("e1", datetime(2030, 1, 8, 9, 0, tzinfo=Z))
    assert _evaluar(previo, "e1", datetime(2030, 1, 8, 9, 0, tzinfo=Z)) == ([], previo)
    assert _evaluar(previo, "e1", datetime(2030, 1, 7, 9, 0, tzinfo=Z)) == ([], previo)


def test_reloj_run_key_unica():
    previo = _estado("e1", datetime(2030, 1, 3, 8, 0, tzinfo=Z))  # jueves
    corte = datetime(2030, 2, 6, 8, 0, tzinfo=Z)  # un mes después
    peticiones, estado = _evaluar(previo, "e1", corte)
    assert _nombres(peticiones) == [
        "diaria_0700",
        "semanal_lunes_0700",
        "mensual_dia1_0700",
        "mensual_dia5_0700",
    ], "una petición por cadencia, ordenadas por periodo"
    claves = [p.run_key for p in peticiones]
    assert len(set(claves)) == len(claves)
    assert claves[0] == "e1:diaria_0700:2030-02-06T08:00+00:00"
    assert all(c.startswith("e1:") for c in claves)
    # El mismo corte otra vez: ya se lanzó, nada que repetir.
    assert _evaluar(estado, "e1", corte)[0] == []
    # Otra época con el mismo corte daría otras claves (no choca con las de la anterior).
    peticiones, _ = _evaluar(_estado("e2", datetime(2030, 2, 5, 8, 0, tzinfo=Z)), "e2", corte)
    assert peticiones and not {p.run_key for p in peticiones} & set(claves)


def test_reloj_dias_de_23_y_25_horas():
    # Octubre (25 horas): una sola diaria, ni dos ni ninguna.
    sabado, domingo = (
        datetime(2030, 10, 26, 7, 30, tzinfo=Z),
        datetime(2030, 10, 27, 7, 30, tzinfo=Z),
    )
    peticiones, _ = _evaluar(_estado("e1", sabado), "e1", domingo)
    assert _nombres(peticiones) == ["diaria_0700"]
    # La hora repetida (01:00-02:00) llega como hora local: parece retroceder y no lanza.
    previo = _estado("e1", datetime(2030, 10, 27, 1, 59, tzinfo=Z))
    assert _evaluar(previo, "e1", datetime(2030, 10, 27, 1, 30, tzinfo=Z)) == ([], previo)
    # La segunda vez que el reloj marca las 01:30 (01:30 en UTC) es posterior a las 01:59 de la
    # primera (00:59 en UTC): el reloj avanza y el corte nuevo se guarda.
    _, estado = _evaluar(previo, "e1", datetime(2030, 10, 27, 1, 30, tzinfo=UTC))
    assert estado.corte.astimezone(UTC) == datetime(2030, 10, 27, 1, 30, tzinfo=UTC), (
        "en la hora repetida de octubre, las 01:30 de la segunda vez van después de las 01:59 de "
        "la primera"
    )
    # Marzo (23 horas): una sola diaria.
    sabado, domingo = datetime(2030, 3, 30, 7, 30, tzinfo=Z), datetime(2030, 3, 31, 7, 30, tzinfo=Z)
    peticiones, _ = _evaluar(_estado("e1", sabado), "e1", domingo)
    assert _nombres(peticiones) == ["diaria_0700"]
    # Un corte en otra zona se normaliza a la de Canarias (06:05 UTC = 07:05 en verano).
    previo = _estado("e1", datetime(2030, 7, 8, 7, 30, tzinfo=Z))
    peticiones, estado = _evaluar(previo, "e1", datetime(2030, 7, 9, 6, 5, tzinfo=UTC))
    assert _nombres(peticiones) == ["diaria_0700"] and estado.corte.tzinfo == Z
