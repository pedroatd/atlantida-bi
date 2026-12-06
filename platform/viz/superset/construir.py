"""Superset como código (capítulo 18). Convierte paneles.yml y la capa semántica generada
(generado/semantica.yml) en el paquete de importación de Superset 6.1 —databases/, datasets/,
charts/, dashboards/ y metadata.yaml— con UUID deterministas, y comprueba antes las reglas de
diseño (sin doble eje, paleta única, vista de tabla en cada panel, descripción en cada gráfico) y
de seguridad (solo marts, ml y meta; RLS en todo dataset de una dirección de hotel). También
deriva roles, usuarios, reglas RLS y consultas para la API. Solo biblioteca estándar y PyYAML:
corre en la imagen de Superset (aplicar.py) y en las pruebas del workspace."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sql_prohibido, al lado (y en la imagen)
from sql_prohibido import PROHIBIDAS, fichas, llamadas, no_consultas  # noqa: E402

NS = uuid.UUID("3f6c1b8e-4f0a-5d7e-9a62-0a71a1da7e57")
TIPOS = {
    "numero": "big_number_total",
    "linea": "echarts_timeseries_line",
    "barras": "echarts_timeseries_bar",
    "tabla": "table",
}
ESQUEMAS = {"marts_kpi", "marts_revenue", "marts_marketing", "marts_experiencia", "ml", "meta"}
PREFIJOS_PROHIBIDOS = ("fct_", "stg_", "int_", "dim_", "brg_")
ESQUEMA_COLOR = "atlantida"  # paneles en tema claro; «atlantida_oscuro» queda registrado sin usar
ALTO = {"numero": 25, "linea": 50, "barras": 50, "tabla": 60}
ACTOR_HOTEL = "dir_hotel"
CADENA = "CADENA"  # ámbito de la cadena (alertas de cadena: las ven todas las direcciones de hotel)
MAX_SERIES = 6  # colores de la paleta categórica: más series en una línea no se distinguen
USUARIO_BD = "bi_reader"
CODIGO_HOTEL = re.compile(r"[A-Z]{3}")  # la cláusula RLS se arma con texto: solo códigos seguros
IDENTIFICADOR = re.compile(r"[a-z_][a-z0-9_]*")
MASCARA = (
    "XXXXXXXXXX"  # la de las exportaciones de Superset; la clave real va en «passwords» del import
)


def uid(*partes: str) -> str:
    return str(uuid.uuid5(NS, "/".join(partes)))


class _SinRepetidas(yaml.SafeLoader):
    """SafeLoader que rechaza una clave repetida en un mapa (con safe_load gana la última sin
    aviso: un gráfico o un título repetido desaparecería en silencio)."""

    def construct_mapping(self, node, deep=False):
        vistas = set()
        for k, _ in node.value:
            clave = self.construct_object(k, deep=deep)
            if clave in vistas:
                raise yaml.constructor.ConstructorError(
                    None, None, f"clave repetida {clave!r}", k.start_mark
                )
            vistas.add(clave)
        return super().construct_mapping(node, deep=deep)


def cargar(ruta) -> dict:
    return yaml.load(Path(ruta).read_text(encoding="utf-8"), Loader=_SinRepetidas)  # noqa: S506


# paneles_propios.yml: los paneles que añade el alumnado, en un fichero propio al lado de
# paneles.yml (no choca con él al actualizar de etapa). Solo estas claves, con su tipo: las listas
# se concatenan y los mapas se unen, sin pisar nada de paneles.yml.
PROPIOS = "paneles_propios.yml"
CLAVES_PROPIAS = {
    "actores": list, "informes": list, "etiquetas": dict, "valores": dict, "datasets": dict,
    "graficos": dict, "paneles": dict,
}  # fmt: skip


def propios_de(spec) -> Path | None:
    """El paneles_propios.yml hermano de paneles.yml, si existe."""
    ruta = Path(spec).with_name(PROPIOS)
    return ruta if ruta.is_file() else None


PISTA_COMILLAS = 'escribe entre comillas los operadores (">=", "!="…) y los textos con «: »'


def _cargar_explicando(ruta: Path):
    """cargar con un YAML no válido (o una clave repetida) en una línea: fichero, línea y motivo;
    y un fichero que no se puede leer, también en una."""
    try:
        return cargar(ruta)
    except OSError as e:
        raise ValueError(f"{ruta.name}: no se puede leer ({e.strerror or e})") from None
    except yaml.YAMLError as e:
        marca = getattr(e, "problem_mark", None)
        donde = f", línea {marca.line + 1}" if marca else ""
        motivo = getattr(e, "problem", None) or str(e).splitlines()[0]
        mensaje = f"{ruta.name}{donde}: YAML no válido ({motivo})"
        try:
            linea = ruta.read_text(encoding="utf-8").splitlines()[marca.line] if marca else ""
        except (OSError, UnicodeDecodeError, IndexError):
            linea = ""
        if re.search(r":\s+[<>!=]", linea) or "mapping values" in str(motivo):
            mensaje += f": {PISTA_COMILLAS}"  # T11 (alumno I3)
        raise ValueError(mensaje) from None


def cargar_spec(ruta, propios=None) -> dict:
    """paneles.yml unido a un paneles_propios.yml opcional (R5). ValueError con una línea por
    motivo si no se pueden unir: una clave que solo va en paneles.yml, un tipo que no es el suyo o
    un nombre (de actor, gráfico, dataset, panel, etiqueta o valor) que ya está o que se repite
    en su lista de actores. También un paneles.yml vacío o que no es un mapa."""
    spec = _cargar_explicando(Path(ruta))
    if not isinstance(spec, dict):
        raise ValueError(f"{Path(ruta).name}: debe ser un mapa {{clave: valor}}")
    if propios is None:
        return spec
    extra = _cargar_explicando(Path(propios))
    if extra is None:
        return spec  # fichero vacío
    nombre = Path(propios).name
    if not isinstance(extra, dict):
        raise ValueError(f"{nombre}: debe ser un mapa {{clave: valor}}")
    errores = [
        f"{nombre}: la clave «{c}» solo se define en paneles.yml"
        for c in sorted(set(extra) - set(CLAVES_PROPIAS), key=str)
    ]
    for clave, tipo in CLAVES_PROPIAS.items():
        valor = extra.get(clave)
        if valor is None:
            continue
        if not isinstance(valor, tipo):
            forma = "una lista" if tipo is list else "un mapa"
            errores.append(f"{nombre}: «{clave}» debe ser {forma}")
            continue
        base = spec.get(clave) or tipo()
        if clave == "actores":
            errores += [f"{nombre}: «{a}» ya está en paneles.yml; usa otro nombre"
                        for a in valor if a in base]  # fmt: skip
            # validar no mira los actores repetidos: sus roles y usuarios saldrían una vez
            repetidos = sorted({str(a) for a in valor if valor.count(a) > 1})
            errores += [f"{nombre}: «{a}» está repetido en actores" for a in repetidos]
        elif tipo is dict:
            errores += [f"{nombre}: «{k}» ya está en paneles.yml; usa otro nombre"
                        for k in valor if k in base]  # fmt: skip
        if clave == "graficos":  # aplicar.py empareja los gráficos por su título
            titulos = {g.get("titulo") for g in base.values() if isinstance(g, dict)}
            errores += [
                f"{nombre}: el título «{g['titulo']}» del gráfico {k} ya está en paneles.yml "
                "(aplicar.py empareja los gráficos por su título); usa otro"
                for k, g in valor.items()
                if k not in base and isinstance(g, dict) and g.get("titulo") in titulos - {None}
            ]
        spec[clave] = [*base, *valor] if tipo is list else {**base, **valor}
    errores += subconsultas(extra, nombre)
    if errores:
        raise ValueError("\n".join(errores))
    return spec


def subconsultas(spec: dict, nombre: str) -> list[str]:
    """Métricas y columnas calculadas con la palabra select fuera de literales (T11, experto I1).
    Superset pega su expresión tal cual en la consulta y la regla de RLS solo filtra la consulta
    exterior: una subconsulta leería todos los hoteles. Se aplica a paneles_propios.yml; el
    paneles.yml de la referencia no tiene ninguna (lo vigila una prueba)."""
    e = []
    datasets = spec.get("datasets")
    for k, ds in (datasets if isinstance(datasets, dict) else {}).items():
        if not isinstance(ds, dict):
            continue
        for campo, que in (("metricas", "métrica"), ("calculadas", "columna")):
            grupo = ds.get(campo)
            for m, d in (grupo if isinstance(grupo, dict) else {}).items():
                expr = d.get("expresion") if isinstance(d, dict) else None
                if not isinstance(expr, str):
                    continue
                try:
                    # TABLE rel es una subconsulta sin select (Ronda 1, M-c): x IN (TABLE t).
                    con_select = bool({("id", "select"), ("id", "table")} & set(fichas(expr)))
                except ValueError:
                    continue  # llamadas() lo da como «sin cerrar» al validar
                if con_select:
                    e.append(
                        f"{nombre}: dataset {k}, {que} {m}: sin subconsultas (select ni table); "
                        "la RLS de Superset solo filtra la consulta exterior"
                    )
    return e


def no_cumple(ruta, propios, sem: dict) -> str:
    """La cabecera de los motivos de validar: el fichero que no cumple. Con paneles_propios.yml,
    si paneles.yml solo sí cumple, es el propio. Si paneles.yml tampoco cumple, dice paneles.yml
    aunque la lista lleve también motivos del propio (se arregla primero el de la etapa)."""
    if propios is not None:
        try:
            if not validar(cargar_spec(ruta), sem):
                return f"{Path(propios).name} no cumple las reglas:"
        except Exception:  # noqa: BLE001 (paneles.yml roto: se dice paneles.yml)
            pass
    return "paneles.yml no cumple las reglas:"


def _volcar(x: dict) -> str:
    return yaml.safe_dump(x, allow_unicode=True, sort_keys=False, width=100)


def _metricas(ds: dict, sem: dict) -> dict[str, dict]:
    if ds.get("metricas") == "semantica":
        return {
            m["nombre"]: {
                "expresion": m["expresion"],
                "etiqueta": m["etiqueta"],
                "formato": m["formato"],
                "descripcion": m["descripcion"],
            }
            for m in sem["metricas"]
        }
    return dict(ds.get("metricas") or {})


def _filtros_adhoc(g: dict) -> list[dict]:
    return [
        {
            "clause": "WHERE",
            "expressionType": "SIMPLE",
            "subject": f["columna"],
            "operator": f.get("op", "=="),
            "comparator": f["valor"],
        }
        for f in g.get("filtros", [])
    ]


# Valor de un KPI como texto con el formato de Dash (atlantida_def.formato, que llega en
# generado/semantica.yml): % con un decimal para las proporciones, «€» detrás de los euros y los
# decimales de cada KPI (las medias de días llevan uno). to_char con separadores literales y
# translate: no depende de la configuración regional del servidor.
# CAST a numeric antes de escalar y formatear: to_char de double precision (el tipo de
# kpi_periodo.valor) redondea al par sobre el valor binario (0,25 → «0,2», 2,675 → «2,67») y
# deja «-0,0»; con numeric redondea hacia arriba, como Dash (atlantida_def.formato.redondear).
_ESCALA_SUFIJO = {
    "ratio": ("CAST({v} AS numeric) * 100", " %"),
    "eur": ("CAST({v} AS numeric)", " €"),
}


def _cifra_sql(columna: str, unidad: str, decimales: int, separadores: dict) -> str:
    expr, sufijo = _ESCALA_SUFIJO.get(unidad, ("CAST({v} AS numeric)", ""))
    mascara = "FM999,999,999,990" + ("." + "0" * decimales if decimales else "")
    cambio = separadores["miles"] + separadores["decimal"]
    numero = f"translate(to_char({expr.format(v=columna)}, '{mascara}'), ',.', '{cambio}')"
    return numero + (f" || '{sufijo}'" if sufijo else "")


def formato_d3(unidad: str, decimales: int) -> str:
    """Formato d3 del eje de una serie de KPI con esa unidad y decimales (D3_FORMAT pone los
    separadores españoles)."""
    return f".{decimales}%" if unidad == "ratio" else f",.{decimales}f"


def _literal(x: str) -> str:
    return "'" + str(x).replace("'", "''") + "'"


def orden_de(g: dict) -> list[list]:
    """«orden» de una tabla en bruto: [columna, ascendente]; «-columna» es descendente."""
    return [[c.lstrip("-"), not c.startswith("-")] for c in g.get("orden", [])]


def orden_por_fecha(ds: dict) -> dict:
    """Métrica de orden de una tabla agregada por su columna temporal: la primera fecha de cada
    grupo (al grano de la tabla), ascendente."""
    return {
        "expressionType": "SQL",
        "sqlExpression": f"MIN({ds['tiempo']})",
        "label": "Orden por fecha",
    }


def columnas_calculadas(
    ds: dict, sem: dict | None = None, valores: dict | None = None
) -> dict[str, dict]:
    """Columnas calculadas del dataset: las de «calculadas»; con «valores», {columna}_nombre con el
    texto de cada código (el código si no tiene texto, «Sin dato» si es nulo); y, con
    «kpi_formateado», el nombre del KPI y cada valor como texto con la unidad de su KPI
    (generado/semantica.yml, la misma que usa Dash). «muestra»: la columna física que enseñan
    (vista de tabla equivalente)."""
    salida = {c: dict(d) for c, d in (ds.get("calculadas") or {}).items()}
    for c in ds.get("valores") or []:  # códigos legibles: «Ámbar», no «ambar»
        textos = (valores or {}).get(c) or {}
        casos = " ".join(f"WHEN {_literal(k)} THEN {_literal(v)}" for k, v in textos.items())
        salida[f"{c}_nombre"] = {
            "expresion": f"CASE WHEN {c} IS NULL THEN 'Sin dato' "
            + (f"ELSE CASE {c} {casos} ELSE {c} END END" if casos else f"ELSE {c} END"),
            "etiqueta": None,  # la de la columna en «etiquetas»
            "muestra": c,
        }
    for c in ds.get("si_no") or []:  # booleanos legibles: «Sí» / «No» (no true/false)
        salida[f"{c}_si_no"] = {
            "expresion": f"CASE WHEN {c} THEN 'Sí' WHEN NOT {c} THEN 'No' ELSE 'Sin dato' END",
            "etiqueta": None,  # la de la columna en «etiquetas»
            "muestra": c,
        }
    kf = ds.get("kpi_formateado")
    if not kf:
        return salida
    kpis = (sem or {}).get("kpis") or []
    kpi = kf["kpi"]
    casos = " ".join(f"WHEN {_literal(k['nombre'])} THEN {_literal(k['etiqueta'])}" for k in kpis)
    salida["kpi_nombre"] = {
        "expresion": f"CASE {kpi} {casos} ELSE {kpi} END" if kpis else None,
        "etiqueta": "KPI",
        "muestra": kpi,
    }
    separadores = (sem or {}).get("separadores") or {"decimal": ",", "miles": "."}
    grupos: dict[tuple, list[str]] = {}
    for k in kpis:
        grupos.setdefault((k["unidad"], int(k.get("decimales", 2))), []).append(k["nombre"])
    for v, etiqueta in kf["valores"].items():
        ramas = " ".join(
            f"WHEN {kpi} IN ({', '.join(map(_literal, ks))}) THEN "
            + _cifra_sql(v, u, dec, separadores)
            for (u, dec), ks in sorted(grupos.items())
        )
        salida[f"{v}_texto"] = {
            "expresion": f"CASE {ramas} ELSE CAST({v} AS TEXT) END" if kpis else None,
            "etiqueta": etiqueta,
            "muestra": v,
        }
    return salida


def _sigue(g: dict, ds: dict) -> bool:
    """Si el gráfico sigue el filtro de periodo del panel: su dataset tiene columna temporal y el
    gráfico no declara «periodo: false» (reloj real, previsión o comparación entre años)."""
    return bool(ds.get("tiempo")) and g.get("periodo", True) is not False


def unidades_de_serie(g: dict, ds: dict, sem: dict | None) -> set[tuple[str, int]]:
    """(unidad, decimales) de los KPI que filtra un gráfico de un dataset con «kpi_formateado»
    (vacío si no lo tiene o no filtra por KPI; ("?", 0) para un KPI desconocido)."""
    kf = ds.get("kpi_formateado")
    if not kf:
        return set()
    forma = {
        k["nombre"]: (k["unidad"], int(k.get("decimales", 2)))
        for k in (sem or {}).get("kpis") or []
    }
    kpis = set()
    for f in g.get("filtros", []):
        if f["columna"] == kf["kpi"] and f.get("op", "==") in ("==", "IN"):
            kpis |= set(f["valor"]) if isinstance(f["valor"], list) else {f["valor"]}
    return {forma.get(k, ("?", 0)) for k in kpis}


def unidades_de_metricas(g: dict, ds: dict, sem: dict | None) -> set[str]:
    """Unidades de las métricas que dibuja un gráfico de un dataset con las métricas de la capa
    semántica (``metricas: semantica``), según la unidad de cada una en semantica.yml (vacío en
    los datasets con métricas propias, que no declaran unidad)."""
    if ds.get("metricas") != "semantica":
        return set()
    unidad = {m["nombre"]: m.get("unidad") for m in (sem or {}).get("metricas") or []}
    return {unidad[m] for m in g.get("metricas", []) if unidad.get(m)}


def _params(g: dict, ds: dict, mets: dict, sem: dict | None = None) -> dict:
    formas = unidades_de_serie(g, ds, sem)
    if g["tipo"] != "tabla" and len(formas) == 1 and ("?", 0) not in formas:
        # el formato de la unidad de sus KPI (la tasa de repetición en %, no 0,1)
        fmt = formato_d3(*next(iter(formas)))
        mets = {m: {**d, "formato": fmt} for m, d in mets.items()}
    p = _params_tipo(g, ds, mets)
    if g.get("eje_y"):
        p["y_axis_bounds"] = list(g["eje_y"])
    if _sigue(g, ds):
        # sin ella, Superset 6.1 no aplica el periodo del filtro nativo (granularity None)
        p["granularity_sqla"] = ds["tiempo"]
    if g.get("formatos"):
        p["column_config"] = {c: {"d3NumberFormat": f} for c, f in g["formatos"].items()}
    return p


def _params_tipo(g: dict, ds: dict, mets: dict) -> dict:
    tipo = TIPOS[g["tipo"]]
    filtros = _filtros_adhoc(g)
    formato = mets[g["metricas"][0]].get("formato") if g.get("metricas") else None
    if tipo == "big_number_total":
        return {
            "metric": g["metricas"][0],
            "adhoc_filters": filtros,
            "y_axis_format": formato or "SMART_NUMBER",
            "subheader": g.get("subtitulo", ""),
            "header_font_size": 0.4,
            "subheader_font_size": 0.15,
        }
    if tipo == "table":
        comunes = {
            "adhoc_filters": filtros,
            "row_limit": g.get("limite", 1000),
            "include_search": True,
            "table_timestamp_format": "%Y-%m-%d",
            "server_pagination": False,
            # Superset las pone por omisión y comparan filas de unidades o sentidos distintos
            # (un índice con barra verde y semáforo rojo, una barra sobre el mes): solo si se piden
            "show_cell_bars": bool(g.get("barras")),
        }
        if g.get("columnas"):
            return comunes | {
                "query_mode": "raw",
                "all_columns": g["columnas"],
                "order_by_cols": [json.dumps(o) for o in orden_de(g)],
            }
        if g.get("grano") and ds.get("tiempo") in g.get("por", []):
            comunes["time_grain_sqla"] = g["grano"]  # la columna temporal agrupada, a ese grano
        if ds.get("tiempo") in g.get("por", []):
            # una tabla por fecha se lee por fecha, no por la primera métrica de mayor a menor
            return comunes | {
                "query_mode": "aggregate",
                "groupby": g.get("por", []),
                "metrics": g["metricas"],
                "timeseries_limit_metric": orden_por_fecha(ds),
                "order_desc": False,
            }
        return comunes | {
            "query_mode": "aggregate",
            "groupby": g.get("por", []),
            "metrics": g["metricas"],
            "order_desc": True,
        }
    eje = g.get("eje", ds.get("tiempo"))
    p = {
        "x_axis": eje,
        "metrics": g["metricas"],
        "groupby": g.get("por", []),
        "adhoc_filters": filtros,
        "row_limit": 10000,
        "color_scheme": ESQUEMA_COLOR,
        # recuentos (',d'): con ',d' los ticks intermedios (0,5) se redondean y se repiten
        "y_axis_format": ",.1~f" if formato == ",d" else (formato or "SMART_NUMBER"),
        # una sola serie: sin leyenda («Valor del KPI» no dice nada; el título ya lo dice)
        "show_legend": len(g["metricas"]) > 1 or bool(g.get("por")),
        "legendOrientation": "top",
        "rich_tooltip": True,
        "truncateYAxis": False,
        "x_axis_title": g.get("titulo_x", ""),
        "y_axis_title": g.get("titulo_y", ""),
    }
    if eje == ds.get("tiempo"):
        p["time_grain_sqla"] = g.get("grano", "P1M")
        # numérico: la interfaz no trae el idioma y «smart_date» escribe los meses en inglés
        mensual = p["time_grain_sqla"] in ("P1M", "P3M", "P1Y")
        # diario: día/mes, corto (ECharts añade el inicio de cada mes y las etiquetas largas se
        # pisaban, «2026-04-292026-05-01»); el año está en el filtro de periodo y en la tabla
        p["x_axis_time_format"] = (
            "%Y-%m" if mensual else "%d/%m" if p["time_grain_sqla"] == "P1D" else "%Y-%m-%d"
        )
        p["xAxisLabelRotation"] = 45  # las fechas no se juntan («2025-082025-09»)
    if g.get("series_max"):
        # las primeras series según su métrica (o series_orden), de mayor a menor
        p["limit"] = g["series_max"]
        p["timeseries_limit_metric"] = g.get("series_orden") or g["metricas"][0]
        p["order_desc"] = True
        p["group_others_when_limit_reached"] = False
    if tipo == "echarts_timeseries_bar":
        # etiqueta directa (codificación secundaria además del color) en barras simples y en el
        # total de las apiladas; en barras agrupadas por serie las etiquetas se pisan (capturas):
        # ahí basta la leyenda y la vista de tabla del panel
        p["show_value"] = bool(g.get("apilado")) or not g.get("por")
        if g.get("apilado"):
            p["stack"] = "Stack"
    else:
        # puntos en cada valor salvo en series diarias (cientos de puntos tapan las líneas)
        p["markerEnabled"] = p.get("time_grain_sqla") != "P1D"
    return p


def _posicion(clave: str, panel: dict, spec: dict) -> dict:
    pos = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
    }
    n = 0
    for i, fila in enumerate(panel["filas"], 1):
        fid = f"ROW-{i}"
        pos["GRID_ID"]["children"].append(fid)
        pos[fid] = {
            "type": "ROW",
            "id": fid,
            "children": [],
            "parents": ["ROOT_ID", "GRID_ID"],
            "meta": {"background": "BACKGROUND_TRANSPARENT"},
        }
        ancho = max(3, 12 // len(fila))
        for g in fila:
            n += 1
            cid = f"CHART-{clave}-{n}"
            pos[fid]["children"].append(cid)
            pos[cid] = {
                "type": "CHART",
                "id": cid,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID", fid],
                "meta": {
                    "chartId": n,
                    "uuid": uid("grafico", g),
                    "width": ancho,
                    "height": ALTO[spec["graficos"][g]["tipo"]],
                    "sliceName": spec["graficos"][g]["titulo"],
                },
            }
    return pos


def sigue_periodo(spec: dict, grafico: str) -> bool:
    """Si el gráfico sigue el filtro de periodo del panel: su dataset tiene columna temporal y el
    gráfico no declara «periodo: false» (reloj real, previsión o comparación entre años)."""
    g = spec["graficos"][grafico]
    return _sigue(g, spec["datasets"][g["dataset"]])


def rango_de_panel(spec: dict, panel: dict) -> str:
    """Periodo por omisión de un panel: el suyo (resuelto por aplicar.py desde el último día con
    datos, resolver_periodos) o, si no tiene, el global (el año evaluado)."""
    return panel.get("rango_tiempo") or spec["rango_tiempo"]


def rango_de_grafico(spec: dict, grafico: str) -> str:
    """Periodo por omisión con el que se ve un gráfico: el del primer panel que lo enseña."""
    for p in spec["paneles"].values():
        if any(grafico in fila for fila in p["filas"]):
            return rango_de_panel(spec, p)
    return spec["rango_tiempo"]


def resolver_periodos(spec: dict, ultimos: dict[str, str]) -> dict:
    """Copia de la spec con el rango de cada panel con «periodo: {meses: N, segun: dataset}»: del
    primer día del mes N−1 meses antes del último día con datos de ese dataset (ultimos:
    {dataset: 'AAAA-MM-DD'}) hasta ese día incluido (fin excluido, como en Superset). Así un
    panel diario abre con lo reciente y un gráfico mensual del panel sigue teniendo filas. Un
    panel cuyo dataset no tiene fecha se queda con el rango global."""
    import copy
    import datetime as dt

    salida = copy.deepcopy(spec)
    for p in salida["paneles"].values():
        per = p.get("periodo")
        ultimo = per and ultimos.get(per["segun"])
        if not ultimo:
            continue
        fin = dt.date.fromisoformat(str(ultimo)[:10])
        mes = fin.year * 12 + fin.month - 1 - (int(per["meses"]) - 1)
        inicio = dt.date(mes // 12, mes % 12 + 1, 1)
        p["rango_tiempo"] = f"{inicio.isoformat()} : {(fin + dt.timedelta(days=1)).isoformat()}"
    return salida


def _ambito() -> dict:
    return {
        "cascadeParentIds": [],
        "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        "type": "NATIVE_FILTER",
    }


def _filtros_nativos(panel: dict, spec: dict) -> list[dict]:
    """Periodo (por omisión, rango_tiempo de paneles.yml: el año evaluado) en todo panel con algún
    gráfico temporal, y hotel si el panel lo pide. Las exclusiones (gráficos a los que el filtro no
    se aplica) las pone aplicar.py con los ids reales (exclusiones())."""
    filtros = []
    graficos = [g for fila in panel["filas"] for g in fila]
    if any(sigue_periodo(spec, g) for g in graficos):
        rango = rango_de_panel(spec, panel)
        texto = (
            f"los últimos {panel['periodo']['meses']} meses con datos (desde el día 1)"
            if panel.get("periodo")
            else "el año evaluado"
        )
        filtros.append(
            {
                "id": f"NATIVE_FILTER-tiempo-{panel['slug']}",
                "name": "Periodo",
                "filterType": "filter_time",
                "targets": [{}],
                "controlValues": {"enableEmptyFilter": False},
                "defaultDataMask": {
                    "extraFormData": {"time_range": rango},
                    "filterState": {"value": rango},
                },
                "description": f"Periodo de los gráficos (por omisión, {texto}).",
            }
            | _ambito()
        )
    if not panel.get("filtro_hotel"):
        return filtros
    ds = panel["filtro_hotel"]
    return filtros + [
        {
            "id": f"NATIVE_FILTER-hotel-{panel['slug']}",
            "name": "Hotel",
            "filterType": "filter_select",
            "targets": [
                {
                    "datasetUuid": uid("dataset", ds),
                    "column": {"name": spec["datasets"][ds]["hotel"]},
                }
            ],
            "controlValues": {
                "multiSelect": True,
                "enableEmptyFilter": False,
                "searchAllOptions": False,
                "inverseSelection": False,
                "defaultToFirstItem": False,
            },
            "defaultDataMask": {"filterState": {"value": None}, "extraFormData": {}},
            "cascadeParentIds": [],
            "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
            "type": "NATIVE_FILTER",
            "description": "Elige uno o varios hoteles (la cadena: ninguno).",
        }
    ]


def uri_dwh() -> str:
    """URI del almacén para el paquete: SUPERSET_URI_DWH o, por omisión, bi_reader en el servicio
    dwh con la clave enmascarada (nunca la real)."""
    servidor = os.environ.get("DWH_HOST", "dwh")
    base = os.environ.get("DWH_DB", "dwh")
    por_omision = f"postgresql+psycopg2://{USUARIO_BD}:{MASCARA}@{servidor}:5432/{base}"
    return os.environ.get("SUPERSET_URI_DWH") or por_omision


def _comprobar_uri(uri: str) -> None:
    """Solo bi_reader (lectura, 60 s) y sin secretos: la clave del paquete es la máscara."""
    partes = urlsplit(uri)
    if partes.username != USUARIO_BD:
        raise ValueError(
            f"la conexión de Superset debe usar {USUARIO_BD}, no {partes.username or 'nadie'}"
        )
    if partes.password != MASCARA:
        raise ValueError(
            f"la URI no lleva la clave en claro: usa {MASCARA} y pásala aparte (al importar)"
        )


def construir(spec: dict, sem: dict, uri: str) -> dict[str, str]:
    _comprobar_uri(uri)
    bd_uuid = uid("base_de_datos")
    salida = {
        "metadata.yaml": _volcar(
            {"version": "1.0.0", "type": "assets", "timestamp": "2026-10-09T00:00:00+00:00"}
        ),
        "databases/atlantida_dwh.yaml": _volcar(
            {
                "database_name": spec["base_de_datos"]["nombre"],
                "sqlalchemy_uri": uri,
                "cache_timeout": None,
                "expose_in_sqllab": True,
                "allow_run_async": False,
                "allow_ctas": False,
                "allow_cvas": False,
                "allow_dml": False,
                "allow_file_upload": False,
                "extra": {
                    "metadata_params": {},
                    "engine_params": {},
                    "metadata_cache_timeout": {},
                    "schemas_allowed_for_file_upload": [],
                },
                "impersonate_user": False,
                "uuid": bd_uuid,
                "version": "1.0.0",
            }
        ),
    }
    # Catálogo = la base de la URI (el catálogo por omisión de Superset 6 en PostgreSQL): SQL Lab
    # busca el dataset de cada tabla con él, y sin él el permiso del dataset no la cubre.
    catalogo = urlsplit(uri).path.lstrip("/") or None
    for clave, ds in spec["datasets"].items():
        mets = _metricas(ds, sem)
        salida[f"datasets/atlantida_dwh/{clave}.yaml"] = _volcar(
            {
                "table_name": ds["tabla"],
                "catalog": catalogo,
                "schema": ds["esquema"],
                "main_dttm_col": ds.get("tiempo"),
                "sql": None,
                # meta cambia también con órdenes que no pasan por aplicar.py (cargas y otras
                # que escriben allí): sin caché (-1), el panel lo enseña al recargar. Los marts sí
                # la usan; aplicar.py la renueva al final de make pipeline (marcar_datos_nuevos).
                "cache_timeout": -1 if ds["esquema"] == "meta" else None,
                "description": ds.get("descripcion"),
                "uuid": uid("dataset", clave),
                "database_uuid": bd_uuid,
                "version": "1.0.0",
                "metrics": [
                    {
                        "metric_name": k,
                        "verbose_name": m["etiqueta"],
                        "metric_type": None,
                        "expression": m["expresion"],
                        "d3format": m.get("formato"),
                        "description": m.get("descripcion"),
                        "extra": None,
                        "warning_text": None,
                    }
                    for k, m in mets.items()
                ],
                "columns": _columnas_dataset(spec, clave, sem),
            }
        )
    for clave, g in spec["graficos"].items():
        ds = spec["datasets"][g["dataset"]]
        salida[f"charts/{clave}.yaml"] = _volcar(
            {
                "slice_name": g["titulo"],
                "description": g["descripcion"],
                "viz_type": TIPOS[g["tipo"]],
                "params": _params(g, ds, _metricas(ds, sem), sem),
                "query_context": None,
                "cache_timeout": None,
                "uuid": uid("grafico", clave),
                "dataset_uuid": uid("dataset", g["dataset"]),
                "version": "1.0.0",
            }
        )
    for clave, p in spec["paneles"].items():
        salida[f"dashboards/{clave}.yaml"] = _volcar(
            {
                "dashboard_title": p["titulo"],
                "description": p.get("descripcion"),
                "css": None,
                "slug": p["slug"],
                "published": True,
                "uuid": uid("panel", clave),
                "position": _posicion(clave, p, spec),
                "metadata": {
                    "color_scheme": ESQUEMA_COLOR,
                    "refresh_frequency": 0,
                    "label_colors": {},
                    "shared_label_colors": [],
                    "color_scheme_domain": [],
                    "cross_filters_enabled": False,
                    "native_filter_configuration": _filtros_nativos(p, spec),
                },
                "version": "1.0.0",
            }
        )
    return salida


def columnas_mostradas(spec: dict, dataset: str) -> set[str]:
    """Columnas que algún gráfico del dataset enseña (tablas, ejes y series)."""
    ds = spec["datasets"][dataset]
    salida: set[str] = set()
    for g in spec["graficos"].values():
        if g.get("dataset") != dataset:
            continue
        salida |= set(g.get("columnas", [])) | set(g.get("por", []))
        if g.get("tipo") in ("linea", "barras") and g.get("eje", ds.get("tiempo")):
            salida.add(g.get("eje", ds.get("tiempo")))
    return salida


def _columnas_dataset(spec: dict, clave: str, sem: dict) -> list[dict]:
    """Columnas del dataset con su nombre visible (etiquetas de paneles.yml): la temporal, la de
    hotel, las que enseñan los gráficos y las calculadas. Superset conserva el nombre visible al
    sincronizar las columnas con el almacén (aplicar.py refresca cada dataset)."""
    ds, etiquetas = spec["datasets"][clave], spec.get("etiquetas") or {}
    calc = columnas_calculadas(ds, sem, spec.get("valores"))
    otras = {ds.get("hotel")} | columnas_mostradas(spec, clave)
    fisicas = sorted(otras - {None, ds.get("tiempo")} - set(calc))
    salida = []
    if ds.get("tiempo"):
        salida.append(
            {
                "column_name": ds["tiempo"],
                "verbose_name": etiquetas.get(ds["tiempo"]),
                "is_dttm": True,
                "type": ds.get("tipo_tiempo", "DATE"),
                "groupby": True,
                "filterable": True,
            }
        )
    salida += [
        {
            "column_name": c,
            "verbose_name": etiquetas.get(c),
            "is_dttm": False,
            "groupby": True,
            "filterable": True,
        }
        for c in fisicas
    ]
    salida += [
        {
            "column_name": c,
            "verbose_name": d["etiqueta"] or etiquetas.get(d["muestra"]),
            "expression": d["expresion"],
            "type": "VARCHAR",
            "is_dttm": False,
            "groupby": True,
            "filterable": True,
        }
        for c, d in calc.items()
    ]
    return salida


def escribir(paquete: dict[str, str], destino: Path) -> None:
    for ruta, texto in paquete.items():
        f = Path(destino) / ruta
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texto, encoding="utf-8")


def _paneles_de_actor(spec: dict, actor: str) -> list[str]:
    """Paneles de un actor: los suyos y los que comparte con él otro actor (clave tambien)."""
    return [
        k
        for k, p in spec["paneles"].items()
        if p["actor"] == actor or actor in p.get("tambien", [])
    ]


def _datasets_de_paneles(spec: dict, paneles: list[str]) -> list[str]:
    return sorted(
        {
            spec["graficos"][g]["dataset"]
            for k in paneles
            for fila in spec["paneles"][k]["filas"]
            for g in fila
        }
    )


def roles(spec: dict) -> dict[str, list[str]]:
    r = {
        f"actor_{a}": _datasets_de_paneles(spec, _paneles_de_actor(spec, a))
        for a in spec["actores"]
        if a != ACTOR_HOTEL
    }
    de_hotel = _datasets_de_paneles(spec, _paneles_de_actor(spec, ACTOR_HOTEL))
    r |= {f"bi_hotel_{h.lower()}": de_hotel for h in spec["hoteles"]}
    return r


def hoteles_visibles(spec: dict, dataset: str, hotel: str) -> set[str]:
    """Valores de la columna de hotel que ve la dirección de «hotel» en un dataset: el suyo y, con
    «con_cadena: true», también CADENA (alertas de la cadena, que van a todos los hoteles)."""
    return {hotel} | ({CADENA} if spec["datasets"][dataset].get("con_cadena") else set())


def reglas_rls(spec: dict) -> list[dict]:
    de_hotel = _datasets_de_paneles(spec, _paneles_de_actor(spec, ACTOR_HOTEL))
    reglas = []
    for h in spec["hoteles"]:
        por_columna: dict[tuple[str, bool], list[str]] = {}
        for d in de_hotel:
            x = spec["datasets"][d]
            por_columna.setdefault((x.get("hotel") or "", bool(x.get("con_cadena"))), []).append(d)
        for (col, cadena), dss in sorted(por_columna.items()):
            if not CODIGO_HOTEL.fullmatch(str(h)) or not IDENTIFICADOR.fullmatch(col):
                raise ValueError(f"regla RLS insegura: columna {col!r}, hotel {h!r}")
            reglas.append(
                {
                    "nombre": f"atl_{h.lower()}_{col}" + ("_cadena" if cadena else ""),
                    "datasets": dss,
                    "rol": f"bi_hotel_{h.lower()}",
                    "clausula": f"{col} IN ('{h}', '{CADENA}')" if cadena else f"{col} = '{h}'",
                }
            )
    return reglas


def paneles_de_rol(spec: dict) -> dict[str, list[str]]:
    r = {
        f"actor_{a}": [spec["paneles"][k]["slug"] for k in _paneles_de_actor(spec, a)]
        for a in spec["actores"]
        if a != ACTOR_HOTEL
    }
    return r | {
        f"bi_hotel_{h.lower()}": [
            spec["paneles"][k]["slug"] for k in _paneles_de_actor(spec, ACTOR_HOTEL)
        ]
        for h in spec["hoteles"]
    }


# SQL Lab: solo el actor datos, con los permisos del rol sql_lab de Superset (que «superset init»
# mantiene al día) menos los que se saltan sus barreras. «Estimar coste» (POST
# /api/v1/sqllab/estimate/) ejecuta EXPLAIN sin la comprobación por tabla y sin el mutador.
ACTOR_SQL_LAB = "datos"
SQL_LAB_RETIRADOS = {("can_estimate_query_cost", "SQLLab")}


def con_sql_lab(spec: dict) -> set[str]:
    """Roles gestionados que reciben SQL Lab (sin el rol sql_lab de Superset)."""
    return {f"actor_{ACTOR_SQL_LAB}"} if ACTOR_SQL_LAB in spec["actores"] else set()


# Rol base de todos los usuarios de paneles.yml, en lugar de Gamma: con DASHBOARD_RBAC, quien ve
# un panel con roles lee los datasets de sus gráficos y de sus filtros nativos, y Gamma puede
# crear paneles (es su dueño, así que los ve) y enlazarles cualquier gráfico o un filtro sobre
# cualquier dataset: leería datasets que no tiene concedidos. atl_lector son los permisos de
# Gamma (que «superset init» mantiene al día; aplicar.py los copia en cada aplicación) sin crear
# ni cambiar nada guardado. No lleva prefijo gestionado: retirar() no lo vacía.
ROL_BASE = "atl_lector"
# Lista blanca EXPLÍCITA del rol base (permiso, vista), revisada sobre los 95 permisos de Gamma
# en Superset 6.1: ver y explorar paneles y gráficos, exportar sus datos, el estado de los
# filtros, los enlaces permanentes, el formulario del explorador (sin guardar) y el propio
# perfil. Fuera: crear o cambiar paneles, gráficos, datasets, etiquetas, temas, plantillas CSS,
# informes o usuarios; leer reglas RLS, usuarios, roles o la seguridad; consultas guardadas;
# subir ficheros; incrustar; invalidar la caché; los menús de administración. Un permiso nuevo
# de Gamma (otra versión de Superset) no entra hasta que se añada aquí a propósito.
LECTOR = frozenset({
    ("can_read", "AdvancedDataType"), ("can_read", "AvailableDomains"), ("can_read", "Chart"),
    ("can_read", "CurrentUserRestApi"), ("can_read", "Dashboard"),
    ("can_read", "DashboardFilterStateRestApi"), ("can_read", "DashboardPermalinkRestApi"),
    ("can_read", "Dataset"), ("can_read", "Explore"),
    ("can_read", "ExploreFormDataRestApi"), ("can_read", "ExplorePermalinkRestApi"),
    ("can_read", "Task"), ("can_read", "Theme"),
    ("can_read", "SecurityRestApi"),  # solo el token CSRF de la interfaz (sin token de invitado)
    ("can_write", "CurrentUserRestApi"), ("can_write", "DashboardFilterStateRestApi"),
    ("can_write", "DashboardPermalinkRestApi"), ("can_write", "ExploreFormDataRestApi"),
    ("can_write", "ExplorePermalinkRestApi"),
    ("can_query", "Api"), ("can_query_form_data", "Api"), ("can_time_range", "Api"),
    ("can_list", "AsyncEventsRestApi"), ("can_export", "Chart"), ("can_export", "Dashboard"),
    ("can_drill", "Dashboard"), ("can_view_chart_as_table", "Dashboard"),
    ("can_view_query", "Dashboard"), ("can_get_drill_info", "Dataset"),
    ("can_external_metadata", "Datasource"), ("can_external_metadata_by_name", "Datasource"),
    ("can_get", "Datasource"), ("can_list", "DynamicPlugin"), ("can_show", "DynamicPlugin"),
    ("can_recent_activity", "Log"), ("can_get", "MenuApi"), ("can_get", "OpenApi"),
    ("can_this_form_get", "ResetMyPasswordView"), ("can_this_form_post", "ResetMyPasswordView"),
    ("can_userinfo", "UserDBModelView"), ("resetmypassword", "UserDBModelView"),
    ("can_csv", "Superset"), ("can_dashboard", "Superset"), ("can_dashboard_permalink", "Superset"),
    ("can_explore", "Superset"), ("can_explore_json", "Superset"),
    ("can_fetch_datasource_metadata", "Superset"), ("can_language_pack", "Superset"),
    ("can_log", "Superset"), ("can_share_chart", "Superset"), ("can_share_dashboard", "Superset"),
    ("can_slice", "Superset"),
    ("menu_access", "Home"), ("menu_access", "Dashboards"), ("menu_access", "Charts"),
    ("menu_access", "Data"), ("menu_access", "Datasets"),
})  # fmt: skip
# Nunca, en ningún rol de un usuario de paneles.yml (--comprobar lo dice por su nombre)
PROHIBIDOS = frozenset({
    ("all_datasource_access", "all_datasource_access"),
    ("all_database_access", "all_database_access"), ("all_query_access", "all_query_access"),
})  # fmt: skip


def permiso_de_lector(permiso: str, vista: str) -> bool:
    """Si un permiso de Gamma pasa al rol base atl_lector: solo los de la lista blanca."""
    return (permiso, vista) in LECTOR


def usuarios(spec: dict) -> list[dict]:
    salida = [
        {
            "username": a,
            "nombre": a.capitalize(),
            "apellidos": "Atlántida",
            "email": f"{a}@atlantida.invalid",
            "roles": [ROL_BASE, f"actor_{a}"],
        }
        for a in spec["actores"]
        if a != ACTOR_HOTEL
    ]
    salida += [
        {
            "username": f"director_{h.lower()}",
            "nombre": "Dirección",
            "apellidos": h,
            "email": f"director_{h.lower()}@atlantida.invalid",
            "roles": [ROL_BASE, f"bi_hotel_{h.lower()}"],
        }
        for h in spec["hoteles"]
    ]
    return salida


def variable_clave(username: str) -> str:
    """Variable de entorno con la contraseña propia de cada usuario (generada en .env, nunca
    compartida): SUPERSET_DIRECTOR_TFN_PASSWORD, SUPERSET_DIRECCION_PASSWORD…"""
    return f"SUPERSET_{username.upper()}_PASSWORD"


def exclusiones(spec: dict, panel: str) -> dict[str, list[str]]:
    """Por filtro nativo del panel, las claves de los gráficos a los que no se aplica."""
    p = spec["paneles"][panel]
    graficos = [g for fila in p["filas"] for g in fila]
    ds = lambda g: spec["datasets"][spec["graficos"][g]["dataset"]]  # noqa: E731
    salida = {}
    for f in _filtros_nativos(p, spec):
        if f["filterType"] == "filter_time":
            salida[f["id"]] = sorted({g for g in graficos if not sigue_periodo(spec, g)})
        else:
            col = spec["datasets"][p["filtro_hotel"]]["hotel"]
            salida[f["id"]] = sorted({g for g in graficos if ds(g).get("hotel") != col})
    return salida


CLAVES = {
    "spec": {
        "version", "base_de_datos", "hoteles", "actores", "rango_tiempo", "datasets", "graficos",
        "paneles", "informes", "etiquetas", "valores",
    },
    "base_de_datos": {"nombre"},
    "dataset": {
        "esquema", "tabla", "tiempo", "reloj", "hotel", "metricas", "descripcion",
        "filas_por_hotel", "tipo_tiempo", "calculadas", "kpi_formateado", "si_no", "valores",
        "con_cadena",
    },
    "metrica": {"expresion", "etiqueta", "formato", "descripcion"},
    "calculada": {"expresion", "etiqueta", "muestra"},
    "kpi_formateado": {"kpi", "valores"},  # valores: {columna: etiqueta}
    "panel": {
        "titulo", "slug", "actor", "tambien", "descripcion", "filtro_hotel", "filas", "periodo",
        "rango_tiempo",
    },
    "informe": {
        "nombre", "tipo", "actor", "cron", "descripcion", "sql", "operador", "umbral", "grafico",
        "formato",
    },
    "filtro": {"columna", "op", "valor"},
}  # fmt: skip
OPS_FILTRO = {"==": False, "!=": False, "IN": True, "NOT IN": True}  # ¿lista de valores?
ESCALAR = (str, int, float, bool)


def _claves(e: list[str], donde: str, x, admitidas: set[str]) -> bool:
    """Añade un error por cada clave desconocida; False si x no es un mapa."""
    if not isinstance(x, dict):
        e.append(f"{donde}: debe ser un mapa {{clave: valor}}")
        return False
    for c in sorted(set(x) - admitidas, key=str):
        e.append(f"{donde}: clave desconocida {c!r} (¿una coma sin comillas en un mapa {{…}}?)")
    return True


def _textos(e: list[str], donde: str, x: dict, campos: tuple[str, ...]) -> None:
    for c in campos:
        if c in x and not isinstance(x[c], str):
            e.append(f"{donde}: {c} debe ser texto, no {x[c]!r} (ponlo entre comillas)")


def _validar_forma(spec: dict) -> list[str]:
    """Forma del YAML: claves conocidas en todos los niveles, textos que son textos y filtros con
    el tipo de valor de su operador. Una coma sin comillas en un mapa {…} parte un valor y crea
    una clave suelta; sin esta regla se ignoraría en silencio (y un filtro se estrecharía)."""
    e: list[str] = []
    _claves(e, "paneles.yml", spec, CLAVES["spec"])
    if "base_de_datos" in spec:
        _claves(e, "base_de_datos", spec["base_de_datos"], CLAVES["base_de_datos"])
    for k, ds in (spec.get("datasets") or {}).items():
        if not _claves(e, f"dataset {k}", ds, CLAVES["dataset"]):
            continue
        _textos(e, f"dataset {k}", ds, ("descripcion",))
        if isinstance(ds.get("metricas"), dict):
            for m, d in ds["metricas"].items():
                if _claves(e, f"dataset {k}, métrica {m}", d, CLAVES["metrica"]):
                    _textos(
                        e,
                        f"dataset {k}, métrica {m}",
                        d,
                        ("expresion", "etiqueta", "descripcion", "formato"),
                    )
        for c, d in (ds.get("calculadas") or {}).items():
            if _claves(e, f"dataset {k}, columna {c}", d, CLAVES["calculada"]):
                _textos(e, f"dataset {k}, columna {c}", d, ("expresion", "etiqueta", "muestra"))
        if "kpi_formateado" in ds:
            _claves(
                e, f"dataset {k}, kpi_formateado", ds["kpi_formateado"], CLAVES["kpi_formateado"]
            )
    for k, g in (spec.get("graficos") or {}).items():
        if not _claves(e, f"gráfico {k}", g, CLAVES_GRAFICO):
            continue
        _textos(e, f"gráfico {k}", g, ("titulo", "descripcion"))
        for i, f in enumerate(g.get("filtros") or []):
            donde = f"gráfico {k}, filtro {i + 1}"
            if not _claves(e, donde, f, CLAVES["filtro"]):
                continue
            op = f.get("op", "==")
            if op not in OPS_FILTRO:
                e.append(
                    f"{donde}: operador {op!r} no admitido ({sorted(OPS_FILTRO)}): escríbelo "
                    "entre comillas"
                )
                continue
            v = f.get("valor")
            if OPS_FILTRO[op]:
                if not isinstance(v, list) or not v or not all(isinstance(x, ESCALAR) for x in v):
                    e.append(f"{donde}: {op} necesita una lista de valores [a, b], no {v!r}")
            elif not isinstance(v, ESCALAR):
                e.append(f"{donde}: {op} necesita un único valor, no {v!r}")
        for c, fmt in (g.get("formatos") or {}).items():
            if not isinstance(fmt, str):
                e.append(f"gráfico {k}: formato de {c} debe ser texto d3 (entre comillas)")
    for k, p in (spec.get("paneles") or {}).items():
        if _claves(e, f"panel {k}", p, CLAVES["panel"]):
            _textos(e, f"panel {k}", p, ("titulo", "descripcion", "slug"))
    for i, x in enumerate(spec.get("informes") or []):
        if _claves(e, f"informe {i + 1}", x, CLAVES["informe"]):
            _textos(e, f"informe {i + 1}", x, ("nombre", "descripcion", "sql"))
    for c, t in (spec.get("etiquetas") or {}).items():
        if not isinstance(t, str):
            e.append(f"etiquetas: la de {c} debe ser texto, no {t!r}")
    return e


CLAVES_GRAFICO = {
    "dataset", "tipo", "titulo", "descripcion", "metricas", "por", "grano", "columnas", "filtros",
    "periodo", "orden", "limite", "eje", "apilado", "subtitulo", "titulo_x", "titulo_y",
    "formatos", "barras", "series_max", "series_orden", "eje_y",
    "colores",  # conocida para dar su propio error (solo la paleta atlantida)
}  # fmt: skip


def validar(spec: dict, sem: dict) -> list[str]:
    e = _validar_forma(spec)
    if e:
        return e  # con la forma rota, las demás reglas leerían valores partidos
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} : \d{4}-\d{2}-\d{2}", spec.get("rango_tiempo", "")):
        e.append("rango_tiempo debe ser «AAAA-MM-DD : AAAA-MM-DD» (fin excluido, como en Superset)")
    hoteles = spec.get("hoteles") or []
    if not hoteles:
        e.append("sin hoteles: la RLS de las direcciones de hotel necesita sus códigos")
    if len(hoteles) != len(set(hoteles)):
        e.append(f"hoteles repetidos: {sorted({h for h in hoteles if hoteles.count(h) > 1})}")
    for h in hoteles:
        if not CODIGO_HOTEL.fullmatch(str(h)):
            e.append(f"código de hotel no válido: {h!r} (tres letras mayúsculas)")
    tablas: dict[tuple, list[str]] = {}
    for k, ds in spec["datasets"].items():
        tablas.setdefault((ds.get("esquema"), ds.get("tabla")), []).append(k)
        for campo, nombre in (("hotel", "de hotel"), ("tiempo", "temporal")):
            if campo in ds and not IDENTIFICADOR.fullmatch(str(ds[campo])):
                e.append(f"dataset {k}: columna {nombre} no válida: {ds[campo]!r}")
    for (esq, tab), claves in tablas.items():
        if len(claves) > 1:
            e.append(
                f"datasets {claves} sobre la misma tabla {esq}.{tab} (Superset la importa una vez)"
            )
    titulos = [g["titulo"] for g in spec["graficos"].values() if g.get("titulo")]
    if len(titulos) != len(set(titulos)):
        e.append(
            "títulos repetidos (aplicar.py empareja por título): "
            f"{sorted({x for x in titulos if titulos.count(x) > 1})}"
        )
    for k, ds in spec["datasets"].items():
        if ds["esquema"] not in ESQUEMAS:
            e.append(f"dataset {k}: esquema {ds['esquema']} no permitido ({sorted(ESQUEMAS)})")
        if ds["tabla"].startswith(PREFIJOS_PROHIBIDOS):
            e.append(
                f"dataset {k}: {ds['tabla']} es un hecho o un intermedio; "
                "usa un mart (60 s de bi_reader)"
            )
    for k, g in spec["graficos"].items():
        if g["tipo"] not in TIPOS:
            e.append(
                f"gráfico {k}: tipo {g['tipo']} no permitido "
                f"(sin doble eje ni tartas: {sorted(TIPOS)})"
            )
            continue
        if g.get("dataset") not in spec["datasets"]:
            e.append(f"gráfico {k}: dataset {g.get('dataset')} inexistente")
            continue
        if not g.get("descripcion") or not g.get("titulo"):
            e.append(f"gráfico {k}: falta título o descripción (accesibilidad)")
        if "colores" in g:
            e.append(f"gráfico {k}: colores propios; solo la paleta {ESQUEMA_COLOR}")
        mets = _metricas(spec["datasets"][g["dataset"]], sem)
        for m in g.get("metricas", []) + ([g["series_orden"]] if g.get("series_orden") else []):
            if m not in mets:
                e.append(f"gráfico {k}: métrica {m} inexistente en {g['dataset']}")
        if g["tipo"] != "tabla" and not g.get("metricas"):
            e.append(f"gráfico {k}: sin métricas")
        unidades = unidades_de_serie(g, spec["datasets"][g["dataset"]], sem)
        if g["tipo"] != "tabla" and len(unidades) > 1:
            e.append(
                f"gráfico {k}: KPI con unidades distintas {sorted(u for u, _ in unidades)} en el "
                "mismo eje (sepáralos o usa una tabla con valor_texto)"
            )
        de_metricas = unidades_de_metricas(g, spec["datasets"][g["dataset"]], sem)
        if g["tipo"] != "tabla" and len(de_metricas) > 1:
            e.append(
                f"gráfico {k}: métricas con unidades distintas {sorted(de_metricas)} en el "
                "mismo eje (sepáralas en dos gráficos o usa una tabla)"
            )
        if g["tipo"] != "tabla" and ("?", 0) in unidades:
            e.append(f"gráfico {k}: filtra un KPI que no está en atlantida.yml")
        for c in (o for o, _ in orden_de(g)):
            if c not in g.get("columnas", []) or c in mets:
                e.append(
                    f"gráfico {k}: orden por {c}: debe ser una de sus columnas y no llamarse como "
                    "una métrica del dataset (Superset agregaría la tabla)"
                )
        e += _validar_series(k, g, spec)
        eje_y = g.get("eje_y")
        if eje_y is not None and not (
            isinstance(eje_y, list)
            and len(eje_y) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in eje_y)
            and eje_y[0] < eje_y[1]
        ):
            e.append(f"gráfico {k}: eje_y es [mínimo, máximo] con mínimo < máximo")
        elif eje_y is not None and g["tipo"] == "barras" and eje_y[0] > 0:  # cap. 18
            e.append(
                f"gráfico {k}: en barras, eje_y empieza en cero o por debajo ([mínimo ≤ 0, máximo])"
            )
        if g["tipo"] in ("linea", "barras") and not g.get(
            "eje", spec["datasets"][g["dataset"]].get("tiempo")
        ):
            e.append(f"gráfico {k}: serie sin eje (ni «eje» ni columna temporal en {g['dataset']})")
    slugs = [p.get("slug") for p in spec["paneles"].values()]
    if len(slugs) != len(set(slugs)):
        e.append(f"slugs de panel repetidos: {sorted({x for x in slugs if slugs.count(x) > 1})}")
    for k, p in spec["paneles"].items():
        if p["actor"] not in spec["actores"] or not set(p.get("tambien", [])) <= set(
            spec["actores"]
        ):
            e.append(f"panel {k}: actor inexistente")
        if not p.get("titulo") or not p.get("descripcion"):
            e.append(f"panel {k}: falta título o descripción (accesibilidad)")
        per = p.get("periodo")
        if per is not None:
            ds_per = spec["datasets"].get(per.get("segun")) if isinstance(per, dict) else None
            if (
                not isinstance(per, dict)
                or set(per) != {"meses", "segun"}
                or not isinstance(per["meses"], int)
                or isinstance(per["meses"], bool)
                or not 1 <= per["meses"] <= 12
                or not ds_per
                or not ds_per.get("tiempo")
                or ds_per.get("reloj") != "simulado"
            ):
                e.append(
                    f"panel {k}: periodo es {{meses: 1 a 12, segun: dataset con columna "
                    "temporal de reloj simulado}"
                )
        if "rango_tiempo" in p and not re.fullmatch(
            r"\d{4}-\d{2}-\d{2} : \d{4}-\d{2}-\d{2}", str(p["rango_tiempo"])
        ):
            e.append(f"panel {k}: rango_tiempo debe ser «AAAA-MM-DD : AAAA-MM-DD»")
        fh = p.get("filtro_hotel")
        if fh and not (spec["datasets"].get(fh) or {}).get("hotel"):
            e.append(
                f"panel {k}: filtro_hotel sobre {fh}, que no existe o no tiene columna de hotel"
            )
        if (
            fh
            and p["actor"] == ACTOR_HOTEL
            and fh not in _datasets_de_paneles(spec, _paneles_de_actor(spec, ACTOR_HOTEL))
        ):
            # El filtro nativo da acceso a las opciones de su dataset (DASHBOARD_RBAC): solo
            # sobre un dataset de los paneles de hotel, que son los que llevan regla RLS.
            e.append(
                f"panel {k}: filtro_hotel sobre {fh}, que no está en los paneles de dirección "
                "de hotel (no tendría regla RLS)"
            )
        if ACTOR_HOTEL in p.get("tambien", []):
            e.append(
                f"panel {k}: un panel de otro actor no se comparte "
                "con las direcciones de hotel (RLS)"
            )
        graficos = [g for fila in p["filas"] for g in fila]
        faltan = [g for g in graficos if g not in spec["graficos"]]
        if faltan:
            e.append(f"panel {k}: gráficos inexistentes {faltan}")
            continue
        tablas = [spec["graficos"][g] for g in graficos if spec["graficos"][g]["tipo"] == "tabla"]
        if not tablas:
            e.append(f"panel {k}: sin vista de tabla")
        en_tabla = {m for t in tablas for m in t.get("metricas", [])}
        en_tabla |= {c for t in tablas for c in _dimensiones(t, spec)}
        for g in graficos:
            x = spec["graficos"][g]
            if x["tipo"] in ("linea", "barras") and not set(x.get("metricas", [])) <= en_tabla:
                e.append(f"panel {k}: las métricas de {g} no están en su vista de tabla")
    e += _validar_tiempo_y_filtros(spec)
    e += _validar_columnas(spec)
    for d in _datasets_de_paneles(spec, _paneles_de_actor(spec, ACTOR_HOTEL)):
        if not spec["datasets"][d].get("hotel"):
            e.append(
                f"dataset {d}: lo ve una dirección de hotel y no tiene columna de hotel para la RLS"
            )
    return e + _validar_informes(spec)


def _validar_series(k: str, g: dict, spec: dict) -> list[str]:
    """Una línea no enseña más series que colores tiene la paleta (MAX_SERIES): cada métrica por
    cada valor de «por». Con «por», o declara series_max (Superset dibuja las primeras según
    series_orden o su métrica) o filtra esa columna (== / IN) con pocos valores."""
    if g["tipo"] != "linea":
        return []
    e, n = [], max(1, len(g.get("metricas", [])))
    ds = spec["datasets"][g["dataset"]]
    calc = columnas_calculadas(ds, None, spec.get("valores"))
    for c in g.get("por", []):
        cols = {c, (calc.get(c) or {}).get("muestra")}
        valores = [
            _valores(f)
            for f in g.get("filtros", [])
            if f["columna"] in cols and f.get("op", "==") in ("==", "IN")
        ]
        if g.get("series_max"):
            n *= g["series_max"]
        elif valores:
            n *= min(len(v) for v in valores)
        else:
            e.append(
                f"gráfico {k}: línea por {c} sin series_max ni filtro de {c}: declara cuántas "
                f"series enseña como mucho (series_max ≤ {MAX_SERIES}) o filtra la columna"
            )
    sm = g.get("series_max")
    if sm is not None and (not isinstance(sm, int) or isinstance(sm, bool) or sm < 1):
        e.append(f"gráfico {k}: series_max es un número entero de series")
    if n > MAX_SERIES:
        e.append(
            f"gráfico {k}: {n} series en una línea; como mucho {MAX_SERIES} series (los colores "
            "de la paleta): usa series_max, un filtro o una tabla"
        )
    return e


def _validar_columnas(spec: dict) -> list[str]:
    """Toda columna que enseña un gráfico tiene nombre visible (etiquetas o calculada: sin
    «objetivo_id» en la cabecera de una tabla) y cada calculada es una expresión segura."""
    e, etiquetas = [], spec.get("etiquetas") or {}
    valores = spec.get("valores") or {}
    for c, t in valores.items():
        if not isinstance(t, dict) or not all(isinstance(v, str) for v in t.values()):
            e.append(f"valores: los de {c} son un mapa {{código: texto}}")
    for k, ds in spec["datasets"].items():
        calc = columnas_calculadas(ds, None, valores)
        mostradas = columnas_mostradas(spec, k)
        sin = sorted(mostradas - set(calc) - set(etiquetas))
        if sin:
            e.append(f"dataset {k}: columnas sin nombre visible en «etiquetas»: {sin}")
        for c in ds.get("valores") or []:
            if not IDENTIFICADOR.fullmatch(str(c)) or c not in valores or c not in etiquetas:
                e.append(
                    f"dataset {k}: valores: {c!r} necesita su texto en «valores» y su etiqueta"
                )
            elif c in mostradas:
                e.append(f"dataset {k}: {c} tiene códigos: muestra {c}_nombre (sin códigos)")
        if ds.get("con_cadena") and not ds.get("hotel"):
            e.append(f"dataset {k}: con_cadena necesita su columna de hotel")
        for c in ds.get("si_no") or []:
            if not IDENTIFICADOR.fullmatch(str(c)) or c not in etiquetas:
                e.append(f"dataset {k}: si_no: {c!r} necesita ser una columna con etiqueta")
        kf = ds.get("kpi_formateado")
        if kf is not None and (
            not isinstance(kf.get("valores"), dict)
            or not all(isinstance(v, str) for v in kf["valores"].values())
            or not IDENTIFICADOR.fullmatch(str(kf.get("kpi")))
            or not all(IDENTIFICADOR.fullmatch(str(v)) for v in kf["valores"])
        ):
            e.append(
                f"dataset {k}: kpi_formateado es {{kpi: columna, valores: {{columna: etiqueta}}}}"
            )
        for c, d in (ds.get("calculadas") or {}).items():
            expr = str(d.get("expresion", ""))
            if not IDENTIFICADOR.fullmatch(str(c)) or not d.get("etiqueta") or not expr:
                e.append(
                    f"dataset {k}: la columna calculada {c} necesita nombre, etiqueta y expresión"
                )
            try:
                if ("op", ";") in fichas(expr):
                    e.append(
                        f"dataset {k}: la columna calculada {c} es una sola expresión (sin «;»)"
                    )
            except ValueError:
                pass  # llamadas() lo da como «sin cerrar»
            prohibidas = llamadas(expr, PROHIBIDAS)
            if prohibidas:
                e.append(
                    f"dataset {k}: la columna {c} llama a funciones prohibidas {sorted(prohibidas)}"
                )
        # Ronda 1: también las métricas guardadas (SQL_QUERY_MUTATOR las para al ejecutar; aquí,
        # antes de aplicar). «metricas: semantica» no lleva expresiones en el YAML.
        mets = ds.get("metricas")
        for m, d in (mets if isinstance(mets, dict) else {}).items():
            expr = d.get("expresion") if isinstance(d, dict) else None
            if isinstance(expr, str) and (prohibidas := llamadas(expr, PROHIBIDAS)):
                e.append(
                    f"dataset {k}: la métrica {m} llama a funciones prohibidas {sorted(prohibidas)}"
                )
    return e


# Alertas e informes de Superset (perfil informes). Superset 6.1 los ejecuta como su propietario
# (ALERT_REPORTS_EXECUTORS = [OWNER]) y sin RLS en la consulta de una alerta: el propietario y el
# destinatario son el usuario de su actor, nunca admin ni una dirección de hotel.
FORMATOS_INFORME = {"CSV", "TEXT"}  # sin PNG/PDF: el worker no lleva navegador
OPERADORES = {">", "<", ">=", "<=", "==", "!="}
TIPOS_INFORME = {"alerta": "Alert", "informe": "Report"}
MARCA_INFORME = {"atlantida": "paneles.yml"}  # en «extra»: lo gestiona aplicar.py
CRON = re.compile(r"[0-9*/,-]+( [0-9*/,A-Za-z-]+){4}")


def informes(spec: dict) -> list[dict]:
    """Cuerpos de POST /api/v1/report/. «chart» y «owners» van por clave de gráfico y por actor;
    aplicar.py los cambia por ids (y añade «database» en las alertas)."""
    salida = []
    for x in spec.get("informes", []):
        comun = {
            "name": x["nombre"],
            "crontab": x["cron"],
            "timezone": "Atlantic/Canary",
            "active": True,
            "recipients": [
                {
                    "type": "Email",
                    "recipient_config_json": {"target": f"{x['actor']}@atlantida.invalid"},
                }
            ],
            "owners": [x["actor"]],
            "description": x.get("descripcion", x["nombre"]),
            "log_retention": 30,
            "grace_period": 14400,
            "working_timeout": 600,
            "extra": dict(MARCA_INFORME),
            # Sin «alerts_reports», Superset solo admite un informe por gráfico (409).
            "creation_method": "alerts_reports",
            "chart": x["grafico"],
        }
        if x["tipo"] == "alerta":
            salida.append(
                comun
                | {
                    "type": "Alert",
                    "sql": x["sql"],
                    "database": None,
                    "report_format": "TEXT",
                    "validator_type": "operator",
                    "validator_config_json": json.dumps(
                        {"op": x["operador"], "threshold": x["umbral"]}
                    ),
                }
            )
        else:
            salida.append(comun | {"type": "Report", "report_format": x.get("formato", "CSV")})
    return salida


def _validar_informes(spec: dict) -> list[str]:
    e = []
    lista = spec.get("informes") or []
    nombres = [x.get("nombre") for x in lista]
    if len(nombres) != len(set(nombres)):
        e.append(f"informes repetidos: {sorted({n for n in nombres if nombres.count(n) > 1})}")
    roles_spec = roles(spec)
    for x in lista:
        n = x.get("nombre") or "?"
        if not isinstance(x.get("nombre"), str) or not 1 <= len(x["nombre"]) <= 150:
            e.append(f"informe {n[:40]}: nombre vacío o de más de 150 caracteres")
        if x.get("tipo") not in TIPOS_INFORME:
            e.append(f"informe {n}: tipo {x.get('tipo')!r} no admitido ({sorted(TIPOS_INFORME)})")
            continue
        if not CRON.fullmatch(str(x.get("cron", ""))):
            e.append(f"informe {n}: cron {x.get('cron')!r} no válido (cinco campos)")
        actor = x.get("actor")
        if actor not in spec["actores"] or actor == ACTOR_HOTEL:
            e.append(
                f"informe {n}: actor inexistente o dirección de hotel "
                "(los informes no aplican la RLS)"
            )
        g = x.get("grafico")
        if g not in spec["graficos"]:
            e.append(f"informe {n}: Superset 6.1 exige un gráfico (o panel) en alertas e informes")
        elif actor in spec["actores"] and actor != ACTOR_HOTEL:
            if spec["graficos"][g]["dataset"] not in roles_spec[f"actor_{actor}"]:
                e.append(
                    f"informe {n}: el gráfico {g} no está en los paneles de {actor} "
                    "(se ejecuta y se envía como ese usuario)"
                )
        if x["tipo"] == "informe" and x.get("formato", "CSV") not in FORMATOS_INFORME:
            e.append(
                f"informe {n}: formato no admitido ({sorted(FORMATOS_INFORME)}; "
                "sin navegador no hay PNG ni PDF)"
            )
        if x["tipo"] == "alerta":
            sql = str(x.get("sql", ""))
            if not sql.lstrip().lower().startswith("select"):
                e.append(f"informe {n}: una alerta necesita una consulta select")
            # Superset ejecuta todas las sentencias de la consulta; las funciones que ejecutan SQL
            # desde una cadena no pasarían por nada más (el mutador las frena también al
            # ejecutarla: MUTATE_ALERT_QUERY).
            try:
                if ("op", ";") in fichas(sql):
                    e.append(f"informe {n}: una alerta es una sola sentencia (sin «;»)")
            except ValueError:
                pass  # llamadas() lo da como «sin cerrar»
            prohibidas = llamadas(sql, PROHIBIDAS)
            if prohibidas:
                e.append(
                    f"informe {n}: la alerta llama a funciones prohibidas {sorted(prohibidas)}"
                )
            e += [f"informe {n}: {p}" for p in no_consultas(sql) if "sin cerrar" not in p]
            if x.get("operador") not in OPERADORES:
                e.append(
                    f"informe {n}: operador {x.get('operador')!r} no admitido: escríbelo entre "
                    f"comillas, uno de {', '.join(repr(o) for o in sorted(OPERADORES))}"
                )
            u = x.get("umbral")
            if isinstance(u, bool) or not isinstance(u, (int, float)):
                e.append(f"informe {n}: el umbral de una alerta es un número")
    return e


RELOJES = {"simulado", "real", "prevision"}
NOTA = "no sigue el filtro de {}"  # nota visible en la descripción de un gráfico fuera de un filtro


def _dimensiones(g: dict, spec: dict | None = None) -> set[str]:
    """Columnas que enseña una tabla; una calculada cuenta también como la columna que muestra
    (valor_texto enseña valor, campana enseña en_campana)."""
    dims = set(g.get("por", [])) | set(g.get("columnas", []))
    if spec and g.get("dataset") in spec["datasets"]:
        calc = columnas_calculadas(spec["datasets"][g["dataset"]], None, spec.get("valores"))
        dims |= {calc[c]["muestra"] for c in dims if c in calc and calc[c].get("muestra")}
    return dims


def _valores(f: dict) -> set:
    return set(f["valor"]) if isinstance(f["valor"], list) else {f["valor"]}


def _filtros_no_mas_estrictos(tabla: dict, serie: dict) -> bool:
    """Cada filtro de la tabla tiene en la serie un filtro sobre la misma columna cuyos valores
    caben en los de la tabla (== / IN): la tabla muestra al menos las filas de la serie."""
    de_serie = [f for f in serie.get("filtros", []) if f.get("op", "==") in ("==", "IN")]
    for f in tabla.get("filtros", []):
        if f.get("op", "==") not in ("==", "IN"):
            return False
        if not any(s["columna"] == f["columna"] and _valores(s) <= _valores(f) for s in de_serie):
            return False
    return True


def _validar_tiempo_y_filtros(spec: dict) -> list[str]:
    """Reglas de periodo y de filtros nativos:
    - todo dataset temporal declara su reloj (no se puede olvidar): simulado (el del periodo
      evaluado), real (marcas de la hora de la carga o de la acción) o prevision (fechas futuras);
      los dos últimos no siguen el filtro de periodo: cada gráfico suyo declara «periodo: false»;
      todo dataset temporal de meta es de reloj real;
    - una tabla que compara años (tipo_periodo = anio) tampoco lo sigue (dejaría un solo año);
    - un gráfico fuera de un filtro nativo de su panel lo dice en su descripción (sin filtros que
      no hacen nada en silencio);
    - cada serie tiene en su panel una vista de tabla del mismo dataset con sus métricas, su eje y
      sus series (la dimensión temporal incluida, al mismo grano si la tabla agrupa por ella) y
      sin filtros más estrictos que los de la serie (cada filtro de la tabla deja pasar al menos
      lo que deja la serie en esa columna);
    - filas_por_hotel solo admite «opcional», en un dataset con columna de hotel."""
    e = []
    for k, ds in spec["datasets"].items():
        if "reloj" in ds and ds["reloj"] not in RELOJES:
            e.append(f"dataset {k}: reloj {ds['reloj']!r} no válido ({sorted(RELOJES)})")
        if "reloj" in ds and not ds.get("tiempo"):
            e.append(f"dataset {k}: reloj sin columna temporal")
        if ds.get("tiempo") and "reloj" not in ds:
            e.append(f"dataset {k}: declara su reloj ({sorted(RELOJES)})")
        if ds.get("esquema") == "meta" and ds.get("tiempo") and ds.get("reloj") != "real":
            e.append(
                f"dataset {k}: el tiempo de meta es el reloj real de la plataforma: reloj: real"
            )
        if "filas_por_hotel" in ds and (ds["filas_por_hotel"] != "opcional" or not ds.get("hotel")):
            e.append(f"dataset {k}: filas_por_hotel solo admite «opcional» y con columna de hotel")
    for k, g in spec["graficos"].items():
        ds = spec["datasets"].get(g.get("dataset")) or {}
        if "periodo" in g and (g["periodo"] is not False or not ds.get("tiempo")):
            e.append(
                f"gráfico {k}: «periodo» solo admite false, en un dataset con columna temporal"
            )
        if ds.get("reloj") in ("real", "prevision") and g.get("periodo", True) is not False:
            e.append(
                f"gráfico {k}: {g['dataset']} tiene reloj {ds['reloj']}: el periodo por omisión "
                "lo dejaría vacío (periodo: false)"
            )
        anuales = any(
            f["columna"] == "tipo_periodo"
            and "anio" in (f["valor"] if isinstance(f["valor"], list) else [f["valor"]])
            for f in g.get("filtros", [])
        )
        if anuales and g.get("periodo", True) is not False and ds.get("tiempo"):
            e.append(
                f"gráfico {k}: compara años y el filtro de periodo dejaría uno (periodo: false)"
            )
        if g["tipo"] == "tabla" and g.get("grano") and ds.get("tiempo") not in g.get("por", []):
            e.append(f"gráfico {k}: grano en una tabla que no agrupa por {ds.get('tiempo')}")
    periodos: dict[str, set[str]] = {}
    for p in spec["paneles"].values():
        for g in {g for fila in p["filas"] for g in fila}:
            x = spec["graficos"].get(g) or {}
            if x.get("dataset") in spec["datasets"] and sigue_periodo(spec, g):
                periodos.setdefault(g, set()).add(json.dumps(p.get("periodo"), sort_keys=True))
    for g, ps in sorted(periodos.items()):
        if len(ps) > 1:
            e.append(
                f"gráfico {g}: está en paneles con periodos distintos (su consulta guardada lleva "
                "uno solo): duplícalo con otro título o iguala el periodo de esos paneles"
            )
    for k, p in spec["paneles"].items():
        graficos = [g for fila in p["filas"] for g in fila]
        fh = p.get("filtro_hotel")
        if any(g not in spec["graficos"] for g in graficos) or (
            fh and not (spec["datasets"].get(fh) or {}).get("hotel")
        ):
            continue  # ya lo informan las reglas de arriba
        for f in _filtros_nativos(p, spec):
            nombre = "periodo" if f["filterType"] == "filter_time" else "hotel"
            for g in exclusiones(spec, k)[f["id"]]:
                if NOTA.format(nombre) not in spec["graficos"][g]["descripcion"].lower():
                    e.append(
                        f"panel {k}: {g} no sigue el filtro de {nombre}: dilo en su descripción "
                        f"(«{NOTA.format(nombre).capitalize()}…»)"
                    )
        tablas = [spec["graficos"][g] for g in graficos if spec["graficos"][g]["tipo"] == "tabla"]
        for g in graficos:
            x = spec["graficos"][g]
            if (
                x["tipo"] not in ("linea", "barras")
                or not x.get("metricas")
                or x.get("dataset") not in spec["datasets"]
            ):
                continue
            tiempo = spec["datasets"][x["dataset"]].get("tiempo")
            eje = x.get("eje", tiempo)
            if not eje:
                continue  # serie sin eje: ya informada
            pedidas = {eje, *x.get("por", [])}
            grano = x.get("grano", "P1M") if eje == tiempo else None
            if not any(
                t["dataset"] == x["dataset"]
                and set(x["metricas"]) <= set(t.get("metricas", [])) | _dimensiones(t, spec)
                and pedidas <= _dimensiones(t, spec)
                and (grano is None or tiempo not in t.get("por", []) or t.get("grano") == grano)
                and _filtros_no_mas_estrictos(t, x)
                for t in tablas
            ):
                e.append(
                    f"panel {k}: {g} sin vista de tabla equivalente (mismo dataset, sus métricas, "
                    f"las columnas {sorted(pedidas)}, grano {grano or '-'} y sin filtros más "
                    "estrictos)"
                )
    return e


def consulta_de(spec: dict, grafico: str, dataset_id: int) -> dict:
    """query_context de un gráfico: la misma consulta que dibuja la interfaz con sus params
    (grano, periodo por omisión, orden y límite), para guardarla en el gráfico (informes de
    Superset 6.1) y para POST /api/v1/chart/data. Comprobado en un Superset 6.1 real: con
    «granularity» igual a la columna del eje, el grano se aplica a esa columna (DATE_TRUNC) y
    «time_range» filtra el periodo (fin excluido)."""
    g = spec["graficos"][grafico]
    ds = spec["datasets"][g["dataset"]]
    tiempo = ds.get("tiempo")
    extras: dict = {}
    serie: dict = {}  # series_max de una línea: las primeras series según su métrica
    if g["tipo"] == "tabla" and g.get("columnas"):
        # metrics None (no []): consulta en bruto, sin GROUP BY, como la tabla «raw» de la interfaz
        columnas, metricas = list(g["columnas"]), None
        orden = orden_de(g)
        limite = g.get("limite", 1000)
    elif g["tipo"] == "numero":
        columnas, metricas, orden, limite = [], g["metricas"][:1], [], 1
    elif g["tipo"] == "tabla":
        columnas, metricas = list(g.get("por", [])), g["metricas"]
        orden, limite = [[g["metricas"][0], False]], g.get("limite", 1000)
        if tiempo and tiempo in columnas:
            orden = [[orden_por_fecha(ds), True]]  # como la tabla: por fecha ascendente
        if g.get("grano") and tiempo in columnas:
            extras["time_grain_sqla"] = g["grano"]
    else:
        eje = g.get("eje", tiempo)
        columnas, metricas = [eje, *g.get("por", [])], g["metricas"]
        orden, limite = [[eje, True]], 10000
        if eje == tiempo:
            extras["time_grain_sqla"] = g.get("grano", "P1M")
        if g.get("series_max"):
            serie = {
                "series_columns": list(g.get("por", [])),
                "series_limit": g["series_max"],
                "series_limit_metric": g.get("series_orden") or g["metricas"][0],
                "order_desc": True,
            }
    consulta = {
        **serie,
        "columns": columnas,
        "metrics": metricas,
        "filters": [
            {"col": f["columna"], "op": f.get("op", "=="), "val": f["valor"]}
            for f in g.get("filtros", [])
        ],
        "orderby": orden,
        "row_limit": limite,
        "extras": extras,
    }
    if tiempo:  # periodo por omisión del panel (el del filtro nativo), si el gráfico lo sigue
        consulta |= {
            "granularity": tiempo,
            "time_range": rango_de_grafico(spec, grafico)
            if sigue_periodo(spec, grafico)
            else "No filter",
            "is_timeseries": False,
        }
    return {
        "datasource": {"id": dataset_id, "type": "table"},
        "force": True,
        "queries": [consulta],
        "result_format": "json",
        "result_type": "full",
    }


def esquemas_de_color(paleta: dict) -> list[dict]:
    """Esquemas para EXTRA_CATEGORICAL_COLOR_SCHEMES. Los paneles fijan «atlantida» (tema claro):
    en Superset 6.1 el esquema de color es una propiedad guardada del panel y del gráfico, y no
    cambia con el tema de la interfaz, así que no hay forma de que un mismo panel use los tonos
    claros en modo claro y los oscuros en modo oscuro. «atlantida_oscuro» (categorica_oscuro, la
    serie validada sobre fondo oscuro) se registra igualmente, desactivado y no eliminado: está
    disponible en el selector de Superset y listo para paneles pensados para fondo oscuro o para
    una versión que ligue esquema y tema. Por eso superset_config.py no debe ofrecer tema
    oscuro (THEME_DARK sin definir): la paleta clara no está validada sobre fondo oscuro."""
    return [
        {
            "id": "atlantida",
            "label": "Atlántida",
            "colors": paleta["categorica"],
            "isDefault": True,
        },
        {
            "id": "atlantida_oscuro",
            "label": "Atlántida (oscuro)",
            "colors": paleta["categorica_oscuro"],
        },
    ]


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description="Construye el paquete de importación de Superset.")
    a.add_argument("--spec", required=True)
    a.add_argument(
        "--propios", help=f"Tus paneles (por omisión, el {PROPIOS} al lado de --spec, si existe)"
    )
    a.add_argument("--semantica", required=True)
    a.add_argument("--salida", required=True)
    args = a.parse_args(argv)
    propios = Path(args.propios) if args.propios else propios_de(args.spec)
    try:
        spec, sem = cargar_spec(args.spec, propios), cargar(args.semantica)
    except (ValueError, yaml.YAMLError, OSError) as e:
        print(str(e), file=sys.stderr)  # una línea por motivo, sin traza (F3)
        return 1
    errores = validar(spec, sem)
    if errores:
        cabecera = no_cumple(args.spec, propios, sem)
        print(cabecera + "\n  " + "\n  ".join(errores), file=sys.stderr)
        return 1
    try:
        paquete = construir(spec, sem, uri_dwh())
    except ValueError as e:
        print(f"conexión no válida: {e}", file=sys.stderr)
        return 1
    escribir(paquete, Path(args.salida))
    print(
        f"paneles.yml válido{f' con {propios.name}' if propios else ''}: "
        f"{len(spec['datasets'])} datasets, {len(spec['graficos'])} gráficos "
        f"y {len(spec['paneles'])} paneles (paquete en {args.salida})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
