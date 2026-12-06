"""Orden atlantida-orq: utilidades de la orquestación que también se pueden usar sin Dagster.

atlantida-orq lanzar --job J [--esperar] # lanza un job por la interfaz de Dagster (cola y daemon)
atlantida-orq salud [--exigir-ejecucion J]   # la interfaz responde y el código está cargado
atlantida-orq automatizacion [--activos A,B]  # estado del sensor y las planificaciones
"""

from __future__ import annotations

import argparse
import sys

import psycopg

# Las órdenes de las capas que llegan con su laboratorio (se añaden a la ayuda).
ORDENES: list[str] = []
ORDENES.append(
    "atlantida-orq gobierno        # diccionario, propietarios y versiones de KPI en meta"
    " (rol loader)"
)


def _gobierno(args) -> int:
    import json

    from atlantida_def import cargar_definicion
    from atlantida_el.config import ConfigEL

    from .conexiones import ruta_manifest
    from .contratos import cargar_gobierno
    from .gobierno import publicar

    manifest = json.loads(ruta_manifest().read_text(encoding="utf-8"))
    try:
        r = publicar(
            ConfigEL.desde_entorno().url_dwh, cargar_definicion(), manifest, cargar_gobierno()
        )
    except NotImplementedError as exc:  # una pieza del L6 sin completar: una línea, sin traza
        print(f"ERROR: sin completar: {exc}".splitlines()[0], file=sys.stderr)
        return 1
    print(
        f"Gobierno publicado en meta: {r.entradas} entradas del diccionario, {r.capas} capas con "
        f"propietario, {r.versiones_nuevas} versiones de KPI nuevas."
    )
    return 0


def _url(args) -> str:
    import os

    return args.url or os.environ.get("DAGSTER_URL") or "http://dagster-web:3000"


def _lanzar(args) -> int:
    import os

    from . import ui

    run_id = ui.lanzar(_url(args), args.job)
    publica = os.environ.get("DAGSTER_URL_PUBLICA") or "http://localhost:3000"
    print(f"Lanzada {args.job} (corrida {run_id}). Síguela en {publica}/runs/{run_id}", flush=True)
    if not args.esperar:
        return 0
    estado = ui.esperar(_url(args), run_id, avisar=lambda m: print(m, flush=True))
    print(f"{args.job}: {estado}")
    return 0 if estado == "SUCCESS" else 1


def _salud(args) -> int:
    from . import ui

    n = ui.salud(_url(args))
    print(f"Dagster responde y tiene el código cargado ({n} assets).")
    if args.exigir_ejecucion:
        estado = ui.ultima_ejecucion(_url(args), args.exigir_ejecucion)
        print(f"Última corrida de {args.exigir_ejecucion}: {estado or 'ninguna'}")
        return 0 if estado == "SUCCESS" else 1
    return 0


def _automatizacion(args) -> int:
    from . import ui

    estado = ui.automatizacion(_url(args))
    for nombre, valor in sorted(estado.items()):
        print(f"  {nombre}: {'activo' if valor == 'RUNNING' else 'detenido'}")
    if args.activos is None:
        return 0
    pedidos = {n for n in args.activos.split(",") if n}
    activos = {n for n, v in estado.items() if v == "RUNNING"}
    if activos != pedidos:
        print(
            "ERROR: la automatización no ha quedado como se pedía en la ubicación «"
            f"{ui.UBICACION}» de Dagster (activos: {', '.join(sorted(activos)) or 'ninguno'}; "
            f"pedidos: {', '.join(sorted(pedidos)) or 'ninguno'}).",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="atlantida-orq",
        description=__doc__ + "".join(f"{o}\n" for o in ORDENES),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("gobierno", help="publica el gobierno del dato en meta").set_defaults(
        funcion=_gobierno
    )
    la = sub.add_parser("lanzar", help="lanza un job por la interfaz de Dagster (cola y daemon)")
    la.add_argument("--job", required=True)
    la.add_argument("--esperar", action="store_true")
    la.add_argument("--url")
    la.set_defaults(funcion=_lanzar)
    sa = sub.add_parser("salud", help="comprueba que Dagster responde y tiene el código cargado")
    sa.add_argument("--url")
    sa.add_argument("--exigir-ejecucion", metavar="JOB")
    sa.set_defaults(funcion=_salud)
    au = sub.add_parser(
        "automatizacion", help="estado del sensor y las planificaciones (los que ve el daemon)"
    )
    au.add_argument("--url")
    au.add_argument(
        "--activos",
        metavar="A,B",
        help="falla si los activos no son exactamente estos (vacío: ninguno)",
    )
    au.set_defaults(funcion=_automatizacion)
    args = ap.parse_args(argv)
    from atlantida_el.entorno import cargar_env_file
    from atlantida_el.errores import ErrorDeCarga

    from .ui import ErrorDeDagster

    try:
        cargar_env_file()
        return args.funcion(args)
    except psycopg.OperationalError:
        rol = "loader" if args.orden == "gobierno" else "bi_reader"
        print(
            f"ERROR: No se puede conectar con el DWH como {rol} "
            f"(¿make up? ¿{rol.upper()}_PASSWORD?).",
            file=sys.stderr,
        )
        return 1
    except (ErrorDeCarga, ErrorDeDagster, FileNotFoundError, ValueError, psycopg.Error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
