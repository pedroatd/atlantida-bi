"""Las reglas de alerta propias del laboratorio L11 (platform/accion/alertas_propias.yml), que se
suman a las de atlantida.yml sin tocarlo. Mismo esquema que la sección alertas de atlantida.yml
(platform/definicion/README.md) y, además: un id AL<n> que no esté en atlantida.yml ni se repita;
de deterioro o de umbral, sobre un KPI de atlantida.yml que aún no tenga alerta oficial; la
acción, una de reverse ETL del catálogo o null (solo avisa); la muestra mínima, una métrica base de
ese KPI; y un destinatario que consulte el KPI.

Con un solo problema se ignoran todas las propias y se evalúan las oficiales: cada problema es una
línea «alertas_propias.yml: alertas[i].<clave>: <qué hacer>». La ruta: ALERTAS_PROPIAS del entorno
(en la imagen elt, /opt/atlantida/accion/alertas_propias.yml) o, sin ella, la de esta copia."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

import yaml
from atlantida_def.modelos import Alerta, Definicion
from pydantic import ValidationError

FICHERO = "alertas_propias.yml"
RUTA_POR_OMISION = Path(__file__).resolve().parents[2] / FICHERO
MARCA_SIN_COMPLETAR = "COMPLETA"
_TIPOS_PROPIOS = ("deterioro", "umbral")


def ruta_del_entorno(env: Mapping[str, str] = os.environ) -> Path:
    valor = (env.get("ALERTAS_PROPIAS") or "").strip()
    return Path(valor) if valor else RUTA_POR_OMISION


def _sin_completar(x) -> bool:
    if isinstance(x, str):
        return MARCA_SIN_COMPLETAR in x
    if isinstance(x, dict):
        return any(_sin_completar(v) for v in x.values())
    if isinstance(x, list):
        return any(_sin_completar(v) for v in x)
    return False


def _que_hacer(error: dict) -> str:
    tipo, ctx = error.get("type", ""), error.get("ctx") or {}
    if tipo == "missing":
        return "falta: añádela"
    if tipo == "extra_forbidden":
        return "clave desconocida: quítala (¿una errata?)"
    if tipo == "literal_error":
        return f"usa uno de estos valores: {str(ctx.get('expected', '')).replace(' or ', ' o ')}"
    if tipo == "string_pattern_mismatch":
        return "escribe un id de la forma AL<número> (AL4, AL5…)"
    if tipo in ("greater_than", "greater_than_equal"):
        return f"debe ser mayor que {ctx.get('gt', ctx.get('ge', 0))}"
    if tipo.startswith(("float", "int")):
        return "escribe un número (sin comillas ni unidades)"
    if tipo.startswith("string"):
        return "escribe un texto"
    if tipo in ("model_type", "dict_type"):
        return "escribe un mapa {clave: valor}"
    if tipo == "value_error":
        return re.sub(r"^Value error, (alerta \S+: )?", "", error.get("msg", "")).strip()
    return error.get("msg", "no es válido")


def _clave(loc: tuple) -> str:
    return ".".join(str(p) for p in loc) if loc else "regla"


def _problemas_de_la_regla(d, i: int, x: dict, a: Alerta, ids_propios: list[str]) -> list[str]:
    donde = f"{FICHERO}: alertas[{i}]"
    oficiales = {al.id for al in d.alertas}
    kpis = {k.id: k for k in d.kpis}
    con_alerta = {al.kpi for al in d.alertas}
    acciones = {ac.id: ac for ac in d.acciones}
    actores = {ac.id: ac for ac in d.actores}
    e = []
    if a.id in oficiales:
        e.append(f"{donde}.id: {a.id} ya es una regla de atlantida.yml: usa otro id")
    elif ids_propios.count(a.id) > 1:
        e.append(f"{donde}.id: {a.id} está repetido en {FICHERO}: cada regla lleva su id")
    if a.tipo not in _TIPOS_PROPIOS:
        e.append(f"{donde}.tipo: una regla propia es de deterioro o de umbral")
    if a.kpi not in kpis:
        e.append(f"{donde}.kpi: {a.kpi} no es un KPI de atlantida.yml: usa el id de uno")
        return e
    if a.kpi in con_alerta:
        e.append(
            f"{donde}.kpi: {a.kpi} ya tiene una alerta en atlantida.yml: elige un KPI que aún no "
            "tenga ninguna"
        )
    if a.accion is not None:
        if a.accion not in acciones:
            e.append(f"{donde}.accion: {a.accion} no es una acción de atlantida.yml")
        elif acciones[a.accion].mecanismo != "reverse_etl":
            e.append(
                f"{donde}.accion: {a.accion} no es de reverse ETL: usa una acción con mecanismo "
                "reverse_etl o null (la regla solo avisa)"
            )
    if a.muestra_minima and a.muestra_minima.metrica not in kpis[a.kpi].metricas:
        e.append(
            f"{donde}.muestra_minima.metrica: {a.muestra_minima.metrica} no es una métrica base "
            f"de {a.kpi}: usa una de sus métricas ({', '.join(kpis[a.kpi].metricas)})"
        )
    if a.destinatario not in actores:
        e.append(f"{donde}.destinatario: {a.destinatario} no es un actor de atlantida.yml")
    elif a.kpi not in actores[a.destinatario].kpis:
        e.append(f"{donde}.destinatario: {a.destinatario} no consulta {a.kpi}: elige otro actor")
    return e


def cargar_reglas(
    d, ruta: Path | None = None, env: Mapping[str, str] = os.environ
) -> tuple[Definicion, list[str]]:
    """La definición con las alertas de atlantida.yml y las de alertas_propias.yml unidas, y los
    problemas del fichero (vacía si no hay ninguno). Sin el fichero, solo las oficiales y ningún
    problema. Con algún problema, solo las oficiales."""
    r = ruta_del_entorno(env) if ruta is None else Path(ruta)
    if not r.is_file():
        return d, []
    try:
        datos = yaml.safe_load(r.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        marca = getattr(e, "problem_mark", None)
        linea = f" línea {marca.line + 1}:" if marca is not None else ""
        return d, [
            f"{FICHERO}:{linea} el YAML no es válido: pon entre comillas los valores que empiezan "
            "por un operador o llevan «: »"
        ]
    except (OSError, UnicodeDecodeError):
        return d, [f"{FICHERO}: no se puede leer: guárdalo como texto UTF-8"]
    if datos is None:
        return d, []
    if not isinstance(datos, dict) or set(datos) != {"alertas"}:
        return d, [f"{FICHERO}: alertas: escribe solo la clave alertas, con una lista de reglas"]
    lista = datos["alertas"] or []
    if not isinstance(lista, list):
        return d, [f"{FICHERO}: alertas: escribe una lista de reglas (cada una empieza por «- »)"]
    problemas: list[str] = []
    propias: list[Alerta] = []
    validas: list[tuple[int, dict, Alerta]] = []
    for i, x in enumerate(lista):
        donde = f"{FICHERO}: alertas[{i}]"
        if not isinstance(x, dict):
            problemas.append(f"{donde}: cada regla es un mapa (id, nombre, tipo, kpi…)")
            continue
        pendientes = sorted(str(k) for k, v in x.items() if _sin_completar(v))
        if pendientes:
            problemas += [f"{donde}.{k}: sin completar: sustituye COMPLETA" for k in pendientes]
            continue
        try:
            a = Alerta.model_validate(x)
        except ValidationError as e:
            problemas += [f"{donde}.{_clave(err['loc'])}: {_que_hacer(err)}" for err in e.errors()]
            continue
        validas.append((i, x, a))
    ids = [a.id for _, _, a in validas]
    for i, x, a in validas:
        problemas += _problemas_de_la_regla(d, i, x, a, ids)
        propias.append(a)
    if problemas:
        return d, problemas
    if not propias:
        return d, []
    return d.model_copy(update={"alertas": [*d.alertas, *propias]}), []
