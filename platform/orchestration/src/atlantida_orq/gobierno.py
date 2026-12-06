"""Gobierno del dato en el esquema meta (capítulo 16): diccionario de datos (de atlantida.yml y
del manifest de dbt), propietario de cada capa (contratos/gobierno.yml) y versiones de los KPI
(una versión nueva cuando cambia su definición). Escribe el rol loader en una transacción."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import astuple, dataclass

import psycopg
from atlantida_def.modelos import Definicion, Kpi

from .contratos import Gobierno

# _semver y plan_versiones viven en versiones.py (pieza del L6); se reexportan desde aquí.
from .versiones import _semver, plan_versiones


@dataclass(frozen=True)
class Entrada:
    termino: str
    tipo: str
    nombre: str
    descripcion: str | None
    formula: str | None
    unidad: str | None
    propietario: str | None
    custodio: str | None
    origen: str


@dataclass(frozen=True)
class Resumen:
    entradas: int
    capas: int
    versiones_nuevas: int


def entradas_diccionario(
    d: Definicion, manifest: Mapping, gobierno: Mapping[str, Gobierno]
) -> list[Entrada]:
    for capa in ("raw_pms", "raw_ext"):
        if capa not in gobierno:
            raise ValueError(f"gobierno.yml no define la capa «{capa}»")
    raw = {"pms": gobierno["raw_pms"], "externa": gobierno["raw_ext"]}
    for m in d.medidas_raw:
        if m.fuente not in raw:
            raise ValueError(f"La medida «{m.id}» tiene una fuente desconocida: «{m.fuente}»")
    entradas = [
        Entrada(
            f"medida:{m.id}",
            "medida_raw",
            f"{m.tabla}.{m.columna}",
            f"{m.descripcion} ({m.grano}).",
            None,
            None,
            raw[m.fuente].propietario,
            raw[m.fuente].custodio,
            "atlantida.yml",
        )
        for m in d.medidas_raw
    ]
    entradas += [
        Entrada(
            f"metrica:{m.id}",
            "metrica_base",
            m.nombre,
            m.descripcion,
            m.formula,
            m.unidad,
            None,
            "datos",
            "atlantida.yml",
        )
        for m in d.metricas_base
    ]
    entradas += [
        Entrada(
            f"kpi:{k.id}",
            "kpi",
            k.nombre,
            k.definicion,
            k.formula,
            k.unidad,
            k.propietario,
            "datos",
            "atlantida.yml",
        )
        for k in d.kpis
    ]
    for nodo in manifest["nodes"].values():
        if (
            nodo["resource_type"] not in ("model", "seed", "snapshot")
            or nodo["schema"] not in gobierno
        ):
            continue
        g, rel = gobierno[nodo["schema"]], f"{nodo['schema']}.{nodo['name']}"
        entradas.append(
            Entrada(
                f"tabla:{rel}",
                "tabla",
                rel,
                nodo.get("description") or None,
                None,
                None,
                g.propietario,
                g.custodio,
                "dbt",
            )
        )
        for col in nodo.get("columns", {}).values():
            entradas.append(
                Entrada(
                    f"columna:{rel}.{col['name']}",
                    "columna",
                    f"{rel}.{col['name']}",
                    col.get("description") or None,
                    None,
                    None,
                    g.propietario,
                    g.custodio,
                    "dbt",
                )
            )
    return entradas


def huella_kpi(k: Kpi, d: Definicion | None = None) -> str:
    """Huella de la definición de un KPI: fórmula, métricas, unidad y sentido (lo que cambia su
    valor o su lectura) más los textos y responsables, y los parámetros de sus métricas base si
    los tienen (el semáforo de aspectos). No incluye `actores` (los consumidores). Un KPI sin
    parámetros tiene la misma huella que antes de que existieran."""
    campos = {
        "nombre": k.nombre,
        "definicion": k.definicion,
        "formula": k.formula,
        "metricas": k.metricas,
        "unidad": k.unidad,
        "sentido": k.sentido,
        "propietario": k.propietario,
        "latencia": k.latencia,
    }
    if d is None:
        from atlantida_def import cargar_definicion

        d = cargar_definicion()
    parametros = {
        m.id: m.parametros for m in d.metricas_base if m.id in k.metricas and m.parametros
    }
    if parametros:
        campos["parametros"] = parametros
    return hashlib.sha256(
        json.dumps(campos, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:16]


def publicar(
    url_loader: str, d: Definicion, manifest: Mapping, gobierno: Mapping[str, Gobierno]
) -> Resumen:
    """Reemplaza el diccionario y los propietarios (no es un upsert: una sola transacción) y
    versiona los KPI: una fila por (KPI, versión de atlantida.yml) en la que cambió su huella.

    Cada KPI se registra con la versión del documento en la que se publica por primera vez (el
    historial no guarda el texto de las versiones antiguas, así que no se inventa una fecha
    anterior). Desde ahí, cada cambio de huella exige una versión nueva del documento: con la
    misma versión se rechaza. Publicar una versión menor (semver) que la mayor ya publicada se
    rechaza (otra rama o una imagen antigua no hacen retroceder la definición vigente), y una
    fila (KPI, versión) existente nunca se reescribe: si vuelve con la misma huella se reabre
    conservando su vigente_desde, y el periodo en que estuvo retirado se guarda en
    meta.kpi_retiro. Los KPI retirados de atlantida.yml se cierran (vigente_hasta).

    La transacción empieza bloqueando meta.kpi_version: una publicación simultánea espera a que
    termine esta."""
    historial = [c.version for c in d.documento.historial] if d.documento else [d.version]
    if historial[-1] != d.version:
        raise ValueError(
            f"La versión del documento ({d.version}) no es la última del historial "
            f"({historial[-1]})"
        )
    entradas = entradas_diccionario(d, manifest, gobierno)
    huellas = {k.id: huella_kpi(k, d) for k in d.kpis}
    kpis = {k.id: k for k in d.kpis}
    with psycopg.connect(url_loader) as c, c.transaction():
        # Dos publicaciones a la vez (Dagster y make gobierno): la segunda espera aquí a que
        # termine la primera y lee lo que esta dejó, en vez de chocar con la unicidad al escribir.
        c.execute("lock table meta.kpi_version in share row exclusive mode")
        publicadas = [v for (v,) in c.execute("select version_definicion from meta.kpi_version")]
        vigentes = {
            kpi: (huella, version)
            for kpi, huella, version in c.execute(
                "select kpi_id, huella, version_definicion from meta.kpi_version "
                "where vigente_hasta is null"
            ).fetchall()
        }
        registradas = {
            kpi: huella
            for kpi, huella in c.execute(
                "select kpi_id, huella from meta.kpi_version where version_definicion = %s",
                (d.version,),
            ).fetchall()
        }
        # Antes de escribir nada: si el plan falla (o la pieza está sin completar), meta no cambia.
        operaciones = plan_versiones(
            huellas,
            vigentes,
            registradas,
            d.version,
            max(publicadas, key=_semver, default=None),
        )
        c.execute("delete from meta.diccionario")
        with c.cursor() as cur:
            cur.executemany(
                "insert into meta.diccionario (termino, tipo, nombre, descripcion, formula, "
                "unidad, propietario, custodio, origen, version_definicion) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(*astuple(e), d.version) for e in entradas],
            )
            c.execute("delete from meta.propietario")
            cur.executemany(
                "insert into meta.propietario (esquema, propietario, custodio, descripcion) "
                "values (%s, %s, %s, %s)",
                [(esq, g.propietario, g.custodio, g.descripcion) for esq, g in gobierno.items()],
            )
        for op in operaciones:
            if op.tipo == "cerrar":
                c.execute(
                    "update meta.kpi_version set vigente_hasta = clock_timestamp() "
                    "where kpi_id = %s and vigente_hasta is null",
                    (op.kpi_id,),
                )
            elif op.tipo == "reabrir":
                # Retirado y reintroducido igual bajo la misma versión: se reabre su fila, sin
                # tocar cuándo entró en vigor. El periodo en que estuvo retirado no se pierde:
                # queda en meta.kpi_retiro.
                c.execute(
                    "insert into meta.kpi_retiro (kpi_id, version_definicion, retirado_desde, "
                    "retirado_hasta) "
                    "select kpi_id, version_definicion, vigente_hasta, clock_timestamp() "
                    "from meta.kpi_version "
                    "where kpi_id = %s and version_definicion = %s and vigente_hasta is not null",
                    (op.kpi_id, d.version),
                )
                c.execute(
                    "update meta.kpi_version set vigente_hasta = null "
                    "where kpi_id = %s and version_definicion = %s",
                    (op.kpi_id, d.version),
                )
            else:
                k = kpis[op.kpi_id]
                c.execute(
                    "insert into meta.kpi_version (kpi_id, version_definicion, huella, nombre, "
                    "definicion, formula, unidad, sentido, propietario, latencia, vigente_desde) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
                    (
                        k.id,
                        d.version,
                        huellas[k.id],
                        k.nombre,
                        k.definicion,
                        k.formula,
                        k.unidad,
                        k.sentido,
                        k.propietario,
                        k.latencia,
                    ),
                )
    nuevas = sum(op.tipo in ("abrir", "reabrir") for op in operaciones)
    return Resumen(len(entradas), len(gobierno), nuevas)
