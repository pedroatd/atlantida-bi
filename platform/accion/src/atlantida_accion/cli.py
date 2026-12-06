"""atlantida-accion: el cierre del ciclo de BI desde la línea de órdenes (make alertas, make accion,
make revertir, make accion-estado, make impacto, make pms-practicas, make alertas-historial y make
accion-ejercicio). Nada se escribe en el PMS sin --escribir. Salida: 0 bien; 1 error (o, en
aplicar y ejercicio, algún lote rechazado por su plan, sin la pieza del laboratorio o con un error
de la base; en alertas,
aplicar e historial, un alertas_propias.yml que no vale; en impacto, sin la pieza impacto); 2 en
historial con una regla oficial; 3 el reverse ETL no está disponible (ORIGEN_PMS=api sin PMS de
prácticas: make pms-practicas)."""

from __future__ import annotations

import argparse
import os
import sys

from . import ciclo, piezas
from .errores import PiezaNoDisponible, ReverseEtlNoDisponible, SinRolReverse
from .reverse_etl import PREFIJO_EJERCICIO, describir, filas

SALIDA_ERROR = 1
SALIDA_REGLA_OFICIAL = 2
SALIDA_NO_DISPONIBLE = 3


def _argumentos(argv):
    p = argparse.ArgumentParser(prog="atlantida-accion", description=__doc__)
    sub = p.add_subparsers(dest="orden", required=True)
    al = sub.add_parser(
        "alertas", help="Evalúa las alertas de atlantida.yml y las registra en meta.alerta"
    )
    a = sub.add_parser(
        "aplicar", help="Alertas y acciones de reverse ETL (simuladas salvo --escribir)"
    )
    a.add_argument(
        "--escribir",
        action="store_true",
        help="Escribe de verdad en tu PMS (con ORIGEN_PMS=api, en tu PMS de prácticas)",
    )
    for x in (al, a):
        x.add_argument(
            "--mes",
            default=None,
            help="Mes cerrado AAAA-MM en que evaluar las reglas mensuales (por omisión, el último)",
        )
    h = sub.add_parser(
        "historial",
        help="Cuántas veces salta una regla de alertas_propias.yml en los meses cerrados",
    )
    h.add_argument("--regla", required=True, help="Id de una regla de alertas_propias.yml")
    e = sub.add_parser(
        "ejercicio",
        help="Lote de A1 forzado para practicar el reverse ETL en tu PMS de prácticas",
    )
    e.add_argument(
        "--escribir", action="store_true", help="Escribe de verdad en tu PMS de prácticas"
    )
    r = sub.add_parser("revertir", help="Revierte un lote (cierra reglas y quita marcas)")
    r.add_argument("--lote", required=True, help="Lote de make accion-estado")
    r.add_argument(
        "--escribir",
        action="store_true",
        help="Revierte de verdad en tu PMS (con ORIGEN_PMS=api, en tu PMS de prácticas)",
    )
    r.add_argument(
        "--olvidar", action="store_true", help="Marca como revertido un lote de otra siembra"
    )
    sub.add_parser("estado", help="Lotes escritos en el PMS (meta.accion_pms)")
    sub.add_parser("impacto", help="Evalúa el impacto de todas las acciones y lo publica en meta")
    pp = sub.add_parser(
        "pms-practicas",
        help="Crea (o rehace) tu PMS de prácticas desde la copia del PMS en el almacén",
    )
    pp.add_argument(
        "--forzar", action="store_true", help="También con ORIGEN_PMS=pms (nunca toca PMS_DB)"
    )
    pp.add_argument(
        "--ddl",
        default=None,
        help="Fichero del DDL (- para leerlo de la entrada; por omisión, el del repositorio)",
    )
    return p.parse_args(argv)


def _con_propias(d):
    """La definición con las reglas de alertas_propias.yml y si el fichero vale: cada problema, en
    una línea (fichero, clave y qué hacer); con alguno, solo las oficiales."""
    from . import propias

    unida, problemas = propias.cargar_reglas(d)
    for p in problemas:
        print(f"ERROR: {p}", file=sys.stderr)
    if problemas:
        print(
            "ERROR: alertas_propias.yml no vale: se evalúan solo las reglas de atlantida.yml.",
            file=sys.stderr,
        )
    return unida, not problemas


def _resultados(r) -> int:
    for res in r.resultados:
        print(f"  {describir(res)}")
    for s in r.saltadas:
        print(f"  SALTADA {s}")
    # F14: las alertas quedan registradas, pero sin PMS de prácticas nada se ha podido planificar
    # ni escribir (3); un lote rechazado por su plan o una configuración no válida, 1.
    if r.no_disponible:
        print(f"ERROR: {r.no_disponible}", file=sys.stderr)
        return SALIDA_NO_DISPONIBLE
    if r.fallos:
        return SALIDA_ERROR
    return 0


def _alertas_y_acciones(args, d, app: str) -> int:
    d, vale = _con_propias(d)
    aplica = args.orden == "aplicar"
    escribir = aplica and args.escribir
    r = ciclo.ejecutar_ciclo(
        d, escribir=escribir, aplicacion=app, acciones=aplica, mes=args.mes or None
    )
    print(f"Alertas: {len(r.disparos)} disparadas ({r.nuevas} nuevas).")
    for x in r.disparos:
        valor = "" if x.valor is None else f" = {x.valor:.4g} (umbral {x.umbral:g})"
        accion = f", acción {x.accion_id}" if x.accion_id else ""
        print(
            f"  {x.alerta_id} {x.kpi} {x.ambito} {x.periodo_id}{valor} → {x.destinatario}{accion}"
        )
        if x.contexto:
            print(f"    ({x.contexto})")
    salida = _resultados(r) if aplica else 0
    return salida or (0 if vale else SALIDA_ERROR)


def _historial(args, d) -> int:
    """Solo la línea agregada de una regla propia y su aviso: nunca meses, ámbitos, valores ni
    referencias (y no admite ni mes ni ámbito)."""
    from . import alertas
    from .conexiones import url_lector

    regla_id = args.regla.strip()
    if any(a.id == regla_id for a in d.alertas):
        print(
            f"{regla_id} es una regla de atlantida.yml: las reglas oficiales se evalúan con make "
            "alertas MES=…",
            file=sys.stderr,
        )
        return SALIDA_REGLA_OFICIAL
    unida, vale = _con_propias(d)
    if not vale:
        return SALIDA_ERROR
    regla = next((a for a in unida.alertas if a.id == regla_id), None)
    if regla is None:
        print(
            f"ERROR: no hay ninguna regla {regla_id!r} en alertas_propias.yml: escribe el id de "
            "una de sus reglas.",
            file=sys.stderr,
        )
        return SALIDA_ERROR
    motivo = piezas.disponible("alerta")
    if motivo:
        print(f"ERROR: {piezas.nota('alerta', motivo)}", file=sys.stderr)
        return SALIDA_ERROR
    ignorar = (os.environ.get("ALERTAS_SIN_MUESTRA_MINIMA") or "").strip() == "1"
    if ignorar:
        print(
            "AVISO: ALERTAS_SIN_MUESTRA_MINIMA=1: se ignora la muestra mínima (solo para probar "
            "la plataforma a escala reducida, nunca para analizar)."
        )
    kpis, muestras, _ = alertas.leer(url_lector(), metricas=alertas.metricas_de_muestra(unida))
    try:
        h = alertas.historial(regla, kpis, muestras, ignorar)
        f = alertas.fatiga(h)
        linea = (
            f"{regla.id}: salta en {int(f.saltos)} de {int(f.evaluaciones)}; sin referencia: "
            f"{int(f.sin_referencia)}; muestra insuficiente: {int(f.muestra_insuficiente)}"
        )
        sin_dato = int(getattr(f, "sin_dato", 0) or 0)
        if sin_dato:
            linea += f" ({sin_dato} {'mes' if sin_dato == 1 else 'meses'} sin dato)"
        aviso = f.aviso
        if aviso not in (None, "nunca salta", "salta demasiado"):
            raise ValueError("aviso")
    except PiezaNoDisponible as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return SALIDA_ERROR
    except Exception as e:  # una pieza que devuelve otra cosa: sin traza ni valores
        motivo = f"devuelve otra cosa ({type(e).__name__})"
        print(f"ERROR: {piezas.nota('alerta', motivo)}", file=sys.stderr)
        return SALIDA_ERROR
    print(linea)
    if aviso:
        print(
            f"AVISO {regla.id}: {aviso} (fatiga de alertas: revisa la regla; el margen se "
            "justifica por el coste de cada error)."
        )
    return 0


def _ejercicio(args, d, app: str) -> int:
    r = ciclo.ejecutar_ejercicio(d, escribir=args.escribir, aplicacion=app)
    print("Disparo de ejercicio (no es una alerta: no va a meta.alerta ni cuenta en el impacto).")
    return _resultados(r)


def _pms_practicas(args) -> int:
    from . import practicas

    ddl = sys.stdin.read() if args.ddl == "-" else None
    if args.ddl not in (None, "-"):
        from pathlib import Path

        ddl = practicas.leer_ddl(Path(args.ddl))
    practicas.crear(forzar=args.forzar, ddl=ddl)
    return 0


def _revertir(args, app: str) -> int:
    from . import reverse_etl
    from .conexiones import url_escritor, url_pms_reverse

    n = reverse_etl.revertir(
        args.lote, url_pms_reverse(), url_escritor(), app, args.escribir, args.olvidar
    )
    if not n:
        print(f"El lote {args.lote} no tiene filas vigentes que revertir: nada que hacer.")
    elif args.escribir:
        verbo = "Revertida" if n == 1 else "Revertidas"
        print(f"{verbo} {filas(n)} del lote {args.lote}.")
    else:
        verbo = "Se revertiría" if n == 1 else "Se revertirían"
        print(
            f"{verbo} {filas(n)} del lote {args.lote} (simulado). Para revertirlo: "
            f"make revertir LOTE={args.lote} ESCRIBIR=1"
        )
    return 0


def rotulo(lote: str) -> str:
    """El lote con «(ejercicio)» si es del disparo de ejercicio del laboratorio L11."""
    return f"{lote} (ejercicio)" if lote.startswith(PREFIJO_EJERCICIO) else lote


def _estado(app: str) -> int:
    from . import reverse_etl
    from .conexiones import conectar, url_escritor, url_lector, url_pms_reverse

    try:  # primero se concilia lo que quedara a medias, para listar lo que de verdad hay
        cuenta = reverse_etl.reconciliar(url_pms_reverse(), url_escritor(), app)
        if any(cuenta.values()):
            print(f"Conciliadas con el PMS: {cuenta}.")
    except (ReverseEtlNoDisponible, SinRolReverse) as e:
        print(f"(Sin conciliar con el PMS: {e})")
    with conectar(url_lector(), "el DWH", "BI_READER_PASSWORD") as c:
        lotes = c.execute(
            "select lote, accion_id, count(*) filter (where operacion = 'insert' "
            "and estado = 'aplicada'), count(*) filter (where operacion = 'insert' "
            "and estado = 'aplicada' and revertida_en is not null), min(escrita_en) "
            "from meta.accion_pms group by lote, accion_id, epoca order by min(escrita_en)"
        ).fetchall()  # E3 de la aceptación: el mismo lote en otra siembra, en su propia línea
    for lote, accion, n, rev, cuando in lotes:
        situacion = "revertido" if n and rev == n else ("vigente" if n else "sin filas")
        print(f"{rotulo(lote)}  {accion}  {filas(n)}  {situacion}  {cuando:%Y-%m-%d %H:%M}")
    if not lotes:
        print("Ningún lote escrito todavía (make accion ESCRIBIR=1).")
    return 0


def _impacto(d, app: str) -> int:
    filas_ = ciclo.ejecutar_impacto(d, aplicacion=app)
    evaluadas = [f for f in filas_ if f.estado == "evaluada"]
    print(
        f"Impacto: {len(evaluadas)} criterios evaluados de {len(filas_)} (meta.accion_evaluacion)."
    )
    notas = []
    for f in filas_:
        if f.estado != "no_evaluable":
            continue
        if piezas.es_nota(f.motivo):
            if f.motivo not in notas:
                notas.append(f.motivo)
            continue
        print(f"  {f.accion_id} {f.kpi} ({f.papel}): no evaluable: {f.motivo}")
    for n in notas:  # una línea por motivo, no una por fila
        print(f"ERROR: {n} (sus filas se publican como no evaluables)", file=sys.stderr)
    if notas:  # E6 de la aceptación: lo publicado sustituye a la medida anterior, y se dice
        print(
            "AVISO: meta.accion_evaluacion y el panel «Acciones e impacto» quedan sin esas "
            "medidas: completa la pieza, reconstruye con make -C platform up y repite make -C "
            "platform impacto.",
            file=sys.stderr,
        )
    return SALIDA_ERROR if notas else 0


def _ordenes(args) -> int:
    from atlantida_def import cargar_definicion
    from atlantida_el.entorno import cargar_env_file

    cargar_env_file()  # antes de mirar ORIGEN_PMS: la negativa ve lo configurado en .env
    app = f"atlantida-accion {args.orden}"
    if args.orden == "revertir":
        return _revertir(args, app)
    if args.orden == "estado":
        return _estado(app)
    if args.orden == "pms-practicas":
        return _pms_practicas(args)
    d = cargar_definicion()
    if args.orden == "impacto":
        return _impacto(d, app)
    if args.orden == "historial":
        return _historial(args, d)
    if args.orden == "ejercicio":
        return _ejercicio(args, d, app)
    return _alertas_y_acciones(args, d, app)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    from .conexiones import _sin_secretos

    try:
        return _ordenes(args)
    except ReverseEtlNoDisponible as e:
        print(f"ERROR: {_sin_secretos(str(e), os.environ)}", file=sys.stderr)
        return SALIDA_NO_DISPONIBLE
    except Exception as e:  # psycopg, red…: ningún mensaje sin enmascarar ni traza con la causa
        print(f"ERROR ({type(e).__name__}): {_sin_secretos(str(e), os.environ)}", file=sys.stderr)
        return SALIDA_ERROR
