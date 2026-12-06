"""Orden atlantida-ia: la IA de Atlántida sin Dagster (make ia la usa). Toda orden empieza
diciendo el modo (con o sin LLM, local o externo).

atlantida-ia modo                      # qué modo se usaría y por qué
atlantida-ia pipeline [--reiniciar]    # cargas, almacén y reseñas (sin la muestra del LLM)
atlantida-ia tras-historico            # tras make historico: reseñas y lo que depende de ellas
atlantida-ia resenas [--sin-evaluar]   # clasifica las reseñas pendientes con el modelo oficial
atlantida-ia resenas-llm [--evaluar]   # muestra reciente clasificada por el LLM (si hay uno)
atlantida-ia imputar                   # imputa la recomendación que falta (solo análisis)
atlantida-ia prever                    # previsión de ocupación a 90 días y su backtest
atlantida-ia anomalias                 # días anómalos de los KPI diarios
atlantida-ia segmentar                 # segmentos de comportamiento de los huéspedes
atlantida-ia preguntar "PREGUNTA"      # pregunta de negocio con la capa semántica (solo lectura)
atlantida-ia preguntar --desde-entorno # lo mismo, con la pregunta en la variable PREGUNTA
atlantida-ia todo                      # reseñas, imputación, previsión, anomalías, segmentación
atlantida-ia evaluar-texto-sql         # exactitud del texto a SQL con el conjunto fijo
atlantida-ia evaluar-texto-sql --preguntas RUTA  # con un conjunto propio (no se publica)
"""

from __future__ import annotations

import argparse
import os
import sys

from .huecos import SIN_COMPLETAR, hueco_sin_completar

ESPERA_CERROJO = 1800.0
SALIDA_REINICIO = 3  # como atlantida-dbt pipeline: hace falta volver a cargar desde cero
DESCRIPCION = __doc__  # la ayuda de la orden
# Laboratorio L8: cómo se ven en el clon lo que make ia-evaluar PREGUNTAS=… monta en el contenedor.
EVALUACION_EN_EL_CLON = "platform/ai/evaluacion"
PLANTILLA_PROPIAS = "laboratorio/l08/plantillas/preguntas_propias.yml"


def _modo_y_cliente():
    from .llm import crear_cliente
    from .modo import detectar_modo

    modo = detectar_modo()
    print(modo.linea(), flush=True)
    return modo, crear_cliente(modo)


def _con_cerrojo(nombre: str, funcion):
    """Dice el modo, toma el cerrojo del almacén (rol ml_writer) y llama a funcion(url, modo,
    cliente). Lo usan todas las órdenes que escriben en ml."""
    from atlantida_el.cerrojo import cerrojo

    from .conexiones import url_ml_writer

    modo, cliente = _modo_y_cliente()
    url = url_ml_writer()
    with cerrojo(
        url,
        ESPERA_CERROJO,
        variable_clave="ML_WRITER_PASSWORD",
        aplicacion=f"atlantida-ia {nombre}",
    ):
        return modo, funcion(url, modo, cliente)


def _entero(variable: str, defecto: int) -> int:
    return int(os.environ.get(variable) or defecto)


def _sin_completar(exc: NotImplementedError) -> str:
    """«sin completar: <primera línea del hueco>», sin el resto del mensaje ni la traza. Si no es
    el hueco de una pieza («completa …»), relanza el error como siempre."""
    linea = hueco_sin_completar(exc)
    if linea is None:
        raise exc
    return SIN_COMPLETAR + linea


def _modo(args) -> int:
    _modo_y_cliente()
    return 0


def _pipeline(args) -> int:
    """Mismos códigos de salida y aviso del rate shopper que atlantida-dbt pipeline."""
    from atlantida_dbt.ejecutar import ErrorDbt
    from atlantida_el import meta
    from atlantida_el.config import ConfigEL
    from atlantida_el.errores import CambioDeOrigen, ErrorDeCarga, ReinicioNecesario
    from atlantida_el.secretos import enmascarar

    from .pipeline import pipeline
    from .resenas import ErrorIA

    try:
        config = ConfigEL.desde_entorno()
        r = pipeline(reiniciar=args.reiniciar, config_el=config)
        aviso = meta.aviso_rate_shopper(config.url_dwh)
    except (CambioDeOrigen, ReinicioNecesario) as exc:
        print(f"ERROR: {enmascarar(str(exc), os.environ)}", file=sys.stderr)
        return SALIDA_REINICIO
    except (ErrorDeCarga, ErrorDbt, ErrorIA) as exc:
        print(f"ERROR: {enmascarar(str(exc), os.environ)}", file=sys.stderr)
        return 1
    if aviso:
        print(aviso)
        print(
            f"Pipeline terminado con avisos: datos del PMS cargados, reseñas clasificadas "
            f"({r.clasificadas} nuevas) y almacén construido, sin tarifas de mercado nuevas "
            "(rate shopper)."
        )
    else:
        print(
            f"Pipeline terminado: datos cargados, reseñas clasificadas ({r.clasificadas} nuevas) "
            "y almacén construido."
        )
    return 0


def _tras_historico(args) -> int:
    from .pipeline import tras_historico

    r = tras_historico()
    print(
        f"Tras el histórico: {r.clasificadas} reseñas clasificadas y semáforo, KPI y logro "
        "reconstruidos."
    )
    return 0


def _resenas(args) -> int:
    from .resenas import enriquecer

    _, r = _con_cerrojo(
        "resenas", lambda url, modo, _c: enriquecer(url, modo, evaluar=not args.sin_evaluar)
    )
    print(
        f"Reseñas: {r.clasificadas} clasificadas con el modelo oficial (versión {r.version}), "
        f"{r.huerfanas} clasificaciones antiguas borradas."
    )
    return 0


def _resenas_llm(args) -> int:
    """La muestra del LLM espera a un LLM lento: no retiene el cerrojo del almacén mientras
    espera, solo lo toma para escribir. Sin LLM no hay nada que hacer."""
    from atlantida_el.cerrojo import cerrojo

    from .conexiones import url_ml_writer
    from .resenas import evaluar_llm, muestra_llm

    modo, cliente = _modo_y_cliente()
    if cliente is None:
        print(
            f"Sin LLM ({modo.linea()}): no hay muestra que clasificar "
            "(el modelo oficial ya clasifica todas las reseñas)."
        )
        return 0
    url = url_ml_writer()

    def bloqueo():
        return cerrojo(
            url,
            ESPERA_CERROJO,
            variable_clave="ML_WRITER_PASSWORD",
            aplicacion="atlantida-ia resenas-llm",
        )

    r = muestra_llm(
        url,
        modo,
        cliente,
        max_llm=_entero("IA_LLM_MAX_RESENAS", 200),
        max_segundos=_entero("IA_LLM_MAX_SEGUNDOS", 300),
        bloqueo=bloqueo,
    )
    if args.evaluar:
        evaluar_llm(
            url, modo, cliente, max_filas=_entero("IA_LLM_MAX_EVALUACION", 150), bloqueo=bloqueo
        )
    print(r.resumen())
    return 0


def _imputar(args) -> int:
    from .imputacion import imputar

    _, r = _con_cerrojo("imputar", lambda url, modo, _c: imputar(url, modo))
    if not r.metricas:
        print("Imputación: menos de 50 reseñas con recomendación: no se imputa.")
    else:
        print(
            f"Imputación: {r.imputadas} recomendaciones imputadas (solo análisis; el NPS oficial "
            "no las usa). " + ", ".join(f"{m.metrica} {m.valor:.2f}" for m in r.metricas)
        )
    return 0


def _prever(args) -> int:
    from .prevision import ejecutar_prevision

    _, r = _con_cerrojo("prever", lambda url, modo, _c: ejecutar_prevision(url, modo))
    if r.motivo and r.motivo.startswith(SIN_COMPLETAR):  # F2: publicada sin métricas
        print(f"Previsión: {r.filas} filas desde el {r.origen}, sin las métricas del backtest.")
        print(f"ERROR: {r.motivo}", file=sys.stderr)
        return 1
    if r.motivo:
        print(f"Previsión no calculada: {r.motivo}")
        return 0
    errores = ", ".join(f"{m.metrica} {m.valor:.3f}" for m in r.metricas if m.corte == "total")
    print(
        f"Previsión: {r.filas} filas desde el {r.origen} (90 días por hotel y método). "
        f"Backtest: {errores}."
    )
    return 0


def _anomalias(args) -> int:
    from .anomalias import ejecutar_anomalias

    _, r = _con_cerrojo("anomalias", lambda url, modo, _c: ejecutar_anomalias(url, modo))
    print(
        f"Anomalías: {r.series} series, {r.anomalias} días anómalos. "
        + ", ".join(f"{m.metrica} {m.valor:.3f}" for m in r.metricas)
    )
    return 0


def _segmentar(args) -> int:
    from .segmentacion import ejecutar_segmentacion

    _, r = _con_cerrojo("segmentar", lambda url, modo, _c: ejecutar_segmentacion(url, modo))
    if r.motivo:
        print(f"Segmentación no calculada: {r.motivo}")
        return 0
    print(
        f"Segmentación: {r.huespedes} huéspedes en {r.k} segmentos. "
        + ", ".join(
            f"{m.metrica} {m.valor:.3f}"
            for m in r.metricas
            if m.metrica != "k" and m.corte == "total"
        )
    )
    if r.aviso():
        print(r.aviso())
    return 0


def _preguntar(args) -> int:
    """No escribe en el almacén (rol bi_reader, solo lectura): no toma el cerrojo."""
    import json

    from .texto_sql import MAX_FILAS, cargar_catalogo, responder

    pregunta = os.environ.get("PREGUNTA", "") if args.desde_entorno else (args.pregunta or "")
    _modo, cliente = _modo_y_cliente()
    print(f"Traductor: {cliente.nombre if cliente else 'reglas (sin LLM)'}")
    r = responder(pregunta, cargar_catalogo(), cliente)
    if r.nota:
        print(r.nota)
    if r.consulta is None:
        print(f"No se responde: {r.rechazo}")
        return 1 if r.error else 0
    consulta = json.dumps(r.consulta.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
    print("Consulta semántica:", consulta)
    if r.rechazo:
        print(r.rechazo)
        return 1
    print(f"SQL generado por MetricFlow (rol bi_reader, solo lectura):\n{r.sql}\n")
    if r.aviso:
        print(r.aviso)
        return 0
    print(r.datos.to_string(index=False))
    if r.recortada:
        print(f"\n(Solo se muestran las primeras {MAX_FILAS} filas: acota el periodo o el grano.)")
    print(
        "\nRespuesta generada automáticamente a partir de la capa semántica: revisa la consulta "
        "y el SQL antes de usarla."
    )
    return 0


def _todo(args) -> int:
    """Los cinco pasos con un solo cerrojo y, después, la muestra del LLM. El corpus de reseñas
    solo se evalúa si falta la ficha oficial o cambió la versión del modelo (como el pipeline).
    Una pieza del laboratorio L8 sin completar (previsión o anomalías) se dice en una línea y no
    detiene lo demás; al final, la orden sale con 1."""
    from .anomalias import ejecutar_anomalias
    from .imputacion import imputar
    from .pipeline import ficha_al_dia
    from .prevision import ejecutar_prevision
    from .resenas import enriquecer, muestra_llm
    from .segmentacion import ejecutar_segmentacion

    pendientes: list[str] = []

    def hacer(url, modo, cliente):
        r = enriquecer(url, modo, evaluar=not ficha_al_dia(url))
        print(f"Reseñas: {r.clasificadas} clasificadas (modelo {r.version}).")
        print(
            f"Imputación: {imputar(url, modo).imputadas} recomendaciones imputadas (solo análisis)."
        )
        try:
            p = ejecutar_prevision(url, modo)
        except NotImplementedError as exc:
            pendientes.append("previsión")
            print(f"Previsión: {_sin_completar(exc)}.")
        else:
            if p.motivo and p.motivo.startswith(SIN_COMPLETAR):  # F2: publicada sin métricas
                pendientes.append("previsión")
                print(
                    f"Previsión: {p.filas} filas desde el {p.origen} (sin las métricas del "
                    f"backtest); {p.motivo}."
                )
            else:
                print(f"Previsión: {p.motivo or f'{p.filas} filas desde el {p.origen}'}.")
        try:
            a = ejecutar_anomalias(url, modo)
        except NotImplementedError as exc:
            pendientes.append("anomalías")
            print(f"Anomalías: {_sin_completar(exc)}.")
        else:
            print(f"Anomalías: {a.anomalias} días anómalos en {a.series} series.")
        s = ejecutar_segmentacion(url, modo)
        print(f"Segmentación: {s.motivo or f'{s.huespedes} huéspedes en {s.k} segmentos'}.")
        if not s.motivo and s.aviso():
            print(s.aviso())
        if cliente is not None:  # al final y con presupuesto de tiempo: nunca retrasa lo anterior
            m = muestra_llm(
                url,
                modo,
                cliente,
                max_llm=_entero("IA_LLM_MAX_RESENAS", 200),
                max_segundos=_entero("IA_LLM_MAX_SEGUNDOS", 300),
            )
            print(m.resumen())

    _con_cerrojo("todo", hacer)
    return 1 if pendientes else 0


def _evaluar_texto_sql(args) -> int:
    """Con --preguntas (un conjunto propio, laboratorio L8) evalúa esas preguntas y no publica
    nada en el almacén."""
    import json
    from pathlib import Path

    from . import evaluacion_sql
    from .texto_sql import SINONIMOS_EN_EL_CLON, revisar_sinonimos, ruta_sinonimos

    ruta = Path(args.preguntas) if args.preguntas else None
    if ruta is not None:
        if not ruta.is_file():
            # make ia-evaluar monta platform/ai/evaluacion del clon: la ruta que ve quien la usa.
            en_el_clon = f"{EVALUACION_EN_EL_CLON}/{ruta.name}"
            raise ValueError(
                f"no hay ningún fichero de preguntas {en_el_clon} en tu clon: copia la plantilla "
                f"desde la raíz del clon con «cp {PLANTILLA_PROPIAS} {en_el_clon}» y cambia cada "
                "CAMBIA."
            )
        print("Conjunto propio: no se publica.", flush=True)
    fallos, _ = revisar_sinonimos(ruta_sinonimos(), SINONIMOS_EN_EL_CLON)
    if fallos:
        for f in fallos:
            print(f"FALLO {f}", file=sys.stderr)
        return 1
    avisos: list[str] = []
    _, rs = _con_cerrojo(
        "evaluar-texto-sql",
        lambda url, modo, cliente: evaluacion_sql.ejecutar_evaluacion(
            url, modo, cliente, ruta=ruta, avisos=avisos
        ),
    )
    for a in avisos:
        print(f"AVISO {a}")
    for m in evaluacion_sql.metricas_texto_sql(rs):
        if m.metrica in ("exactitud", "exactitud_consulta", "rechazos_correctos"):
            print(f"{m.corte:>10} {m.metrica:<20} {m.valor:.2f} ({m.n} preguntas)")
    # De prueba, solo cuántas fallan: ver su diagnóstico antes de ampliar los sinónimos
    # contaminaría la prueba (el detalle, solo de desarrollo).
    fallan_prueba = sum(not r.correcta for r in rs if r.conjunto == "prueba")
    if fallan_prueba:
        print(f"  en prueba fallan {fallan_prueba} (sin detalle: no las mires antes de ampliar)")
    for r in rs:
        if r.correcta or r.conjunto == "prueba":
            continue
        print(f"  falla {r.id}: {r.error or 'consulta distinta con otro resultado'}")
        # La consulta que produjo el traductor (nombres de métricas y dimensiones, fechas y
        # orden: nunca un valor de los datos), para ampliar los sinónimos mirando los fallos.
        if r.obtenida is not None:
            consulta = json.dumps(
                {k: v for k, v in r.obtenida.items() if v not in (None, [], ())},
                ensure_ascii=False,
                default=str,
            )
            print(f"    consulta del traductor: {consulta}")
        elif r.esperada is not None:
            print("    el traductor la rechazó (el motivo, arriba): mira sus sinónimos")
    return 0


def main(argv: list[str] | None = None) -> int:
    from atlantida_dbt.ejecutar import ErrorDbt
    from atlantida_el.errores import ErrorDeCarga
    from atlantida_el.secretos import enmascarar

    from .llm import ErrorLLM
    from .resenas import ErrorIA

    ap = argparse.ArgumentParser(
        prog="atlantida-ia",
        description=DESCRIPCION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("modo", help="modo de IA que se usaría (con o sin LLM) y por qué").set_defaults(
        funcion=_modo
    )
    pp = sub.add_parser("pipeline", help="cargas, reseñas (IA) y almacén")
    pp.add_argument(
        "--reiniciar", action="store_true", help="vuelve a cargar desde cero (como make pipeline)"
    )
    pp.set_defaults(funcion=_pipeline)
    sub.add_parser(
        "tras-historico",
        help="clasifica las reseñas y reconstruye lo que depende de ellas tras make historico",
    ).set_defaults(funcion=_tras_historico)
    r = sub.add_parser("resenas", help="clasifica las reseñas pendientes y publica las métricas")
    r.add_argument(
        "--sin-evaluar", action="store_true", help="no evalúa con el corpus (más rápido)"
    )
    r.set_defaults(funcion=_resenas)
    ll = sub.add_parser("resenas-llm", help="muestra reciente de reseñas clasificada por el LLM")
    ll.add_argument(
        "--evaluar",
        action="store_true",
        help="compara reglas, clásico y LLM con la misma muestra del corpus",
    )
    ll.set_defaults(funcion=_resenas_llm)
    sub.add_parser(
        "imputar", help="imputa la recomendación de las reseñas que no la tienen (solo análisis)"
    ).set_defaults(funcion=_imputar)
    sub.add_parser("prever", help="previsión de ocupación a 90 días con su backtest").set_defaults(
        funcion=_prever
    )
    sub.add_parser("anomalias", help="días anómalos de los KPI diarios").set_defaults(
        funcion=_anomalias
    )
    sub.add_parser("segmentar", help="segmentos de comportamiento de los huéspedes").set_defaults(
        funcion=_segmentar
    )
    pr = sub.add_parser("preguntar", help="responde una pregunta de negocio con la capa semántica")
    pr.add_argument("pregunta", nargs="?")
    pr.add_argument(
        "--desde-entorno", action="store_true", help="lee la pregunta de la variable PREGUNTA"
    )
    pr.set_defaults(funcion=_preguntar)
    sub.add_parser(
        "todo", help="reseñas, imputación, previsión, anomalías y segmentación"
    ).set_defaults(funcion=_todo)
    ev = sub.add_parser(
        "evaluar-texto-sql", help="evalúa el texto a SQL con el conjunto fijo de preguntas"
    )
    ev.add_argument(
        "--preguntas",
        metavar="RUTA",
        help="YAML con un conjunto propio de preguntas: se evalúa y no se publica",
    )
    ev.set_defaults(funcion=_evaluar_texto_sql)
    args = ap.parse_args(argv)
    try:
        return args.funcion(args)
    except NotImplementedError as exc:  # pieza del laboratorio L8 sin completar (si no, relanza)
        print(f"ERROR: {_sin_completar(exc)}", file=sys.stderr)
        return 1
    except (ErrorIA, ErrorLLM, ErrorDeCarga, ErrorDbt, ValueError) as exc:
        print(f"ERROR: {enmascarar(str(exc), os.environ)}", file=sys.stderr)
        return 1
