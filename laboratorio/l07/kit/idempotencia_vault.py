"""make vault: construye tus modelos de Data Vault (models/vault/ del L4) dos veces en el destino
dev del L6 y mira que la segunda no añada filas: un modelo de solo inserción que vuelve a cargar lo
mismo no repite lo que ya tiene. La primera pasada es desde cero (--full-refresh: un modelo
construido con una versión anterior de tu SQL se rehace con la de ahora) y la segunda,
incremental. Las dos, con dbt build --select path:models/vault, que ejecuta también sus pruebas
(las de sus claves y la de cuadre con staging).

Antes comprueba, en el catálogo y con una conexión de solo lectura, que lo que leen tus modelos
(los de staging) ya está construido en dev_*: este kit no reconstruye nada más que el vault. Si
falta, lo dice: make dev-prod en el kit del L6 lo construye.

dbt trabaja sobre una copia del proyecto (en target/ de este kit) y escribe solo en los esquemas
dev_… de tu vault. La sal de los seudónimos no se lee: la sesión de dbt lleva una al azar, la
misma en las dos pasadas, por si alguna vista de staging la pide; en dev_vault, un seudónimo no
es el real."""

from __future__ import annotations

import argparse
import secrets as azar
import sys

from comprobar_l7 import (
    Problema,
    _lista,
    clase,
    conectar,
    copia_del_proyecto,
    ejecutar_dbt,
    error_de_base,
    explicar_dbt,
    kit_l4,
    leer_perfil,
    modelos_vault,
    parse,
)

SELECCION = ["--select", "path:models/vault"]


def construir(copia, sal: str, desde_cero: bool):
    """Una pasada de dbt build del vault en dev (la primera, con --full-refresh)."""
    argumentos = ["build", *SELECCION, "--target", "dev"]
    if desde_cero:
        argumentos.append("--full-refresh")
    return ejecutar_dbt(copia, argumentos, {"PGOPTIONS": f"-c proyecto.sal={sal}"})


def relacion(nodo: dict) -> tuple[str, str]:
    return nodo["schema"], nodo.get("alias") or nodo["name"]


def existentes(con, relaciones: list[tuple[str, str]]) -> set[tuple[str, str]]:
    filas = con.execute(
        "select n.nspname, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where c.relkind in ('r', 'v', 'm', 'p') and n.nspname = any(%s)",
        (sorted({e for e, _ in relaciones}),),
    ).fetchall()
    return {(e, t) for e, t in filas} & set(relaciones)


def recuentos(con, relaciones: dict[str, tuple[str, str]]) -> dict[str, int]:
    from psycopg import sql

    return {
        nombre: con.execute(
            sql.SQL("select count(*) from {}").format(sql.Identifier(*rel))
        ).fetchone()[0]
        for nombre, rel in relaciones.items()
    }


def vault() -> tuple[bool, str]:
    import psycopg

    l4 = kit_l4()
    perfil = leer_perfil(l4)
    if "dev" not in perfil.destinos:
        return False, (
            "profiles.yml del L4 no tiene el destino dev: make vault solo construye en dev. "
            "Añádelo como en el paso 2 del L6 (plantillas/profiles_fragmento.yml del kit del L6)"
        )
    with copia_del_proyecto(l4) as copia:
        p = parse(copia, "dev")
        if isinstance(p, str):
            return False, f"tu proyecto no se lee con el destino dev (dbt parse): {p}"
        modelos = modelos_vault(p.manifest)
        if not any(clase(n) != "auxiliar" for n in modelos):
            return (
                False,
                "no hay modelos hub_, lnk_ ni sat_ en models/vault/ del L4: make comprobar",
            )
        mal = sorted(f"{n} → {d['schema']}" for n, d in modelos.items()
                     if not d["schema"].startswith("dev_"))  # fmt: skip
        if mal:
            return False, (
                f"en dev, tu vault iría a esquemas sin dev_ ({_lista(mal)}): no lanzo dbt. "
                "Completa generate_schema_name (paso 2 del L6)"
            )
        nodos = p.manifest.get("nodes", {})
        padres = {
            relacion(nodos[u])
            for d in modelos.values()
            for u in d.get("depends_on", {}).get("nodes") or []
            if u in nodos and nodos[u]["name"] not in modelos
            and nodos[u]["resource_type"] in ("model", "seed", "snapshot")
        }  # fmt: skip
        sal = azar.token_hex(32)
        try:
            with conectar() as con:
                faltan = sorted(padres - existentes(con, sorted(padres)))
            if faltan:
                return False, (
                    f"faltan en dev {_lista(f'{e}.{t}' for e, t in faltan)}, lo que leen tus "
                    "modelos del vault: ejecuta antes make dev-prod en el kit del L6"
                )
            resultados = []
            for pasada, desde_cero in ((1, True), (2, False)):
                que = "desde cero (--full-refresh)" if desde_cero else "incremental"
                print(f"--- dbt build del vault en dev, pasada {pasada}, {que} ---", flush=True)
                r = construir(copia, sal, desde_cero)
                if r.returncode != 0:
                    return False, (
                        f"dbt build del vault en dev, pasada {pasada}, terminó con el código "
                        f"{r.returncode}: {explicar_dbt(r.stdout + r.stderr, copia)}"
                    )
                with conectar() as con:
                    resultados.append(
                        recuentos(con, {n: relacion(d) for n, d in sorted(modelos.items())})
                    )
        except (Problema, psycopg.Error) as exc:
            return False, error_de_base(exc)
    primera, segunda = resultados
    crecen = [f"{n} ({primera[n]} → {segunda[n]} filas)" for n in primera
              if segunda[n] != primera[n]]  # fmt: skip
    if crecen:
        return False, (
            f"la segunda pasada cambia {_lista(crecen)}: un modelo de solo inserción no vuelve "
            "a añadir lo que ya tiene (is_incremental() y not exists, o satelite_kit)"
        )
    vacios = sorted(n for n, c in primera.items() if c == 0)
    # Un hub o un satélite vacío es idempotente, pero casi nunca lo que querías.
    huecos = [n for n in vacios if clase(n) in ("hub", "satelite")]
    if huecos:
        print(
            f"AVISO vault: {_lista(huecos)} quedan vacíos en dev: si su staging tiene filas, "
            "revisa sus select (un vault vacío también es idempotente)"
        )
    otros = [n for n in vacios if n not in huecos]
    texto = f"; vacíos: {_lista(otros)}" if otros else ""
    return True, (
        f"dos pasadas en dev, la primera desde cero, y los mismos recuentos en los "
        f"{len(primera)} modelos de tu vault{texto}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.parse_args(argv)
    try:
        bien, mensaje = vault()
    except Problema as exc:
        bien, mensaje = False, str(exc)
    print(f"{'OK' if bien else 'FALLO'} vault: {mensaje}")
    return 0 if bien else 1


if __name__ == "__main__":
    sys.exit(main())
