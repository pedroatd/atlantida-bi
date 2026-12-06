"""Validador del documento de definición de tu proyecto (definicion.yml).

definicion.yml es un subconjunto del formato de platform/definicion/atlantida.yml (caps. 3, 4 y
10): organización, periodos, actores, métricas base, KPI, objetivos con sus criterios y su línea
base, y acciones. Las claves que este validador no conoce se ignoran (puedes añadir las tuyas);
las unidades y las frecuencias son texto libre. Cada problema dice su camino en el fichero, por
ejemplo «definicion.yml: kpis[ticket_medio].formula: …» u «objetivos[O1].criterios[1].kpi»: en
una lista, el elemento se nombra por su id o, si no tiene, por su posición (desde 1).

Un valor que contiene COMPLETA está sin completar: da un FALLO y no se comprueba nada más de él.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime

from comun import Problema

# Valores admitidos: los mismos que en la plataforma (la prueba del kit los compara).
NIVELES = frozenset({"estrategico", "tactico", "operativo", "soporte"})
AGREGACIONES = frozenset({"suma", "distintos", "maximo", "publicado"})
SENTIDOS = frozenset({"subir", "bajar", "neutro"})
TIPOS = frozenset({"variacion_relativa", "variacion_absoluta", "umbral"})
SENTIDOS_COMPARACION = frozenset({"al_menos", "como_maximo"})
PAPELES = frozenset({"principal", "guardarrail"})
METODOS = frozenset({"antes_despues", "grupo_control", "diferencias_en_diferencias"})
FUNCIONES_FORMULA = frozenset({"max"})
"""Funciones que puede usar la fórmula de un KPI, además de sus métricas base."""

PENDIENTE = "COMPLETA"
SECCIONES = {
    "actores": "actores",
    "kpis": "kpis",
    "metricas": "metricas_base",
    "objetivos": "objetivos",
    "acciones": "acciones",
}
"""Tipo de identificador → sección del fichero que los declara."""

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TABLA_COLUMNA = re.compile(r"^\w+\.\w+$")
_CONCORDANCIA = {"al_menos": "subir", "como_maximo": "bajar"}


def pendiente(v: object) -> bool:
    return isinstance(v, str) and PENDIENTE in v


def como_fecha(v: object) -> date | None:
    """Una fecha de YAML (2031-03-01) o un texto ISO; None si no lo es."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip())
        except ValueError:
            return None
    return None


def _numero(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _entero(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _unir(camino: str, clave: object) -> str:
    return f"{camino}.{clave}" if camino else str(clave)


def _etiqueta(x: object, i: int) -> str:
    """Cómo se nombra el elemento i (desde 1) de una lista: por su id, si lo tiene."""
    if isinstance(x, dict):
        ident = x.get("id")
        if isinstance(ident, str) and ident.strip() and not pendiente(ident):
            return ident
    return str(i)


def _elementos(lista: object, camino: str):
    """(camino del elemento, elemento) de una lista."""
    if isinstance(lista, list):
        for i, x in enumerate(lista, 1):
            yield f"{camino}[{_etiqueta(x, i)}]", x


class _Informe:
    def __init__(self, ruta: str):
        self.ruta = ruta
        self.problemas: list[Problema] = []

    def fallo(self, camino: str, texto: str) -> None:
        self.problemas.append(Problema("FALLO", f"{self.ruta}: {camino}: {texto}"))

    def aviso(self, camino: str, texto: str) -> None:
        self.problemas.append(Problema("AVISO", f"{self.ruta}: {camino}: {texto}"))

    # --- Lectura de un campo: el valor si es válido; None (ya informado) si no ---------------

    def campo(self, obj: dict, camino: str, clave: str, tipo: str, obligatorio: bool = True):
        c = _unir(camino, clave)
        if clave not in obj or obj[clave] is None:
            if obligatorio:
                self.fallo(c, "falta")
            return None
        v = obj[clave]
        if pendiente(v):
            return None  # ya informado como sin completar
        bien, que = {
            "texto": (isinstance(v, str) and bool(v.strip()), "un texto"),
            "lista": (isinstance(v, list) and bool(v), "una lista con al menos un elemento"),
            "lista_o_vacia": (isinstance(v, list), "una lista"),
            "dict": (isinstance(v, dict), "un diccionario (clave: valor)"),
            "numero": (_numero(v), "un número"),
            "entero": (_entero(v), "un número entero"),
            "fecha": (como_fecha(v) is not None, "una fecha AAAA-MM-DD"),
        }[tipo]
        if not bien:
            self.fallo(c, f"debe ser {que}")
            return None
        return como_fecha(v) if tipo == "fecha" else v

    def valor(self, obj: dict, camino: str, clave: str, admitidos: frozenset[str]):
        v = self.campo(obj, camino, clave, "texto")
        if v is not None and v not in admitidos:
            self.fallo(
                _unir(camino, clave),
                f"«{v}» no es un valor admitido ({', '.join(sorted(admitidos))})",
            )
            return None
        return v

    def referencia(self, v: object, camino: str, conjunto: set[str], que: str) -> bool:
        """Comprueba que v (un id) existe; un COMPLETA no se comprueba."""
        if pendiente(v):
            return False
        if not isinstance(v, str) or v not in conjunto:
            self.fallo(camino, f"{que} desconocido «{v}»")
            return False
        return True

    def referencias(
        self, obj: dict, camino: str, clave: str, conjunto: set[str], que: str, tipo="lista"
    ):
        """Una lista de ids que existen; con tipo="lista_o_vacia", puede estar vacía."""
        lista = self.campo(obj, camino, clave, tipo)
        for v in lista or []:
            self.referencia(v, _unir(camino, clave), conjunto, que)
        return lista


def _sin_completar(v: object, camino: str, inf: _Informe) -> None:
    if isinstance(v, dict):
        for clave, x in v.items():
            c = _unir(camino, clave)
            if pendiente(clave):
                inf.fallo(c, f"clave sin completar ({PENDIENTE})")
            _sin_completar(x, c, inf)
    elif isinstance(v, list):
        for c, x in _elementos(v, camino):
            _sin_completar(x, c, inf)
    elif pendiente(v):
        inf.fallo(camino, f"sin completar ({PENDIENTE})")


def ids(d: object) -> dict[str, set[str]]:
    """Los identificadores declarados, por tipo: actores, kpis, metricas, objetivos y acciones
    (sin los que están sin completar)."""
    salida: dict[str, set[str]] = {tipo: set() for tipo in SECCIONES}
    if not isinstance(d, dict):
        return salida
    for tipo, seccion in SECCIONES.items():
        lista = d.get(seccion)
        for x in lista if isinstance(lista, list) else []:
            if isinstance(x, dict) and isinstance(x.get("id"), str) and not pendiente(x["id"]):
                salida[tipo].add(x["id"])
    return salida


def _fichas(d: object, seccion: str):
    lista = d.get(seccion) if isinstance(d, dict) else None
    for x in lista if isinstance(lista, list) else []:
        if isinstance(x, dict) and isinstance(x.get("id"), str) and not pendiente(x["id"]):
            yield x


def diseno(a: dict) -> dict:
    """El diseño de la evaluación de una acción: inicio, ventana_dias y metodo_evaluacion."""
    return {
        "inicio": como_fecha(a.get("inicio")),
        "ventana_dias": a.get("ventana_dias"),
        "metodo_evaluacion": a.get("metodo_evaluacion"),
    }


def disenos(d: object) -> dict[str, dict]:
    """El diseño de la evaluación de cada acción de la definición, por id (ver ``diseno``)."""
    return {a["id"]: diseno(a) for a in _fichas(d, "acciones")}


def sentidos(d: object) -> dict[str, object]:
    """El sentido de cada KPI de la definición (subir, bajar o neutro), por id."""
    return {k["id"]: k.get("sentido") for k in _fichas(d, "kpis")}


def periodo_evaluado(d: object) -> tuple[date, date] | None:
    """Primer y último día del periodo evaluado (un año), o None si el fichero no lo declara."""
    anio = d.get("periodo_evaluado") if isinstance(d, dict) else None
    if not _entero(anio) or not 1900 <= anio <= 9999:
        return None
    return date(anio, 1, 1), date(anio, 12, 31)


def _comparacion(inf: _Informe, obj: dict, camino: str, clave: str) -> dict | None:
    comp = inf.campo(obj, camino, clave, "dict")
    if comp is None:
        return None
    c = _unir(camino, clave)
    return {
        "tipo": inf.valor(comp, c, "tipo", TIPOS),
        "sentido": inf.valor(comp, c, "sentido", SENTIDOS_COMPARACION),
        "meta": inf.campo(comp, c, "meta", "numero"),
    }


def _criterio(inf: _Informe, cr: object, c: str, kpis: set[str]) -> dict | None:
    """Un criterio (de un objetivo o un guardarraíl de una acción): KPI, papel, comparación y,
    solo los principales, peso en (0, 1]."""
    if pendiente(cr):
        return None
    if not isinstance(cr, dict):
        inf.fallo(c, "debe ser un diccionario con kpi, papel y comparacion")
        return None
    kpi = inf.campo(cr, c, "kpi", "texto")
    if kpi is not None and not inf.referencia(kpi, _unir(c, "kpi"), kpis, "KPI"):
        kpi = None
    papel = inf.valor(cr, c, "papel", PAPELES)
    comp = _comparacion(inf, cr, c, "comparacion")
    peso = None
    if papel == "principal":
        peso = inf.campo(cr, c, "peso", "numero")
        if peso is not None and not 0 < peso <= 1:
            inf.fallo(_unir(c, "peso"), f"{peso:g} no está en (0, 1]")
            peso = None
        elif peso is None and pendiente(cr.get("peso")):
            peso = PENDIENTE
    elif papel == "guardarrail" and cr.get("peso") is not None:
        inf.fallo(_unir(c, "peso"), "un guardarraíl no lleva peso")
    return {"kpi": kpi, "papel": papel, "comparacion": comp, "peso": peso}


def _actor(inf: _Informe, a: dict, c: str, i: dict[str, set[str]]) -> None:
    inf.campo(a, c, "nombre", "texto")
    inf.valor(a, c, "nivel", NIVELES)
    inf.referencias(a, c, "kpis", i["kpis"], "KPI", "lista_o_vacia")  # soporte: sin KPI


def _metrica(inf: _Informe, m: dict, c: str, medidas_raw: set[str]) -> None:
    inf.campo(m, c, "nombre", "texto")
    inf.campo(m, c, "formula", "texto")
    for j, medida in enumerate(inf.campo(m, c, "medidas", "lista") or [], 1):
        if pendiente(medida):
            continue
        if not (
            isinstance(medida, str)
            and (medida in medidas_raw or _TABLA_COLUMNA.match(medida.strip()))
        ):
            otra = " ni una medida de medidas_raw" if medidas_raw else ""
            inf.fallo(f"{c}.medidas[{j}]", f"«{medida}» no es tabla.columna{otra}")
    inf.campo(m, c, "unidad", "texto")
    inf.valor(m, c, "agregacion", AGREGACIONES)


def _kpi(inf: _Informe, k: dict, c: str, i: dict[str, set[str]]) -> None:
    inf.campo(k, c, "nombre", "texto")
    inf.campo(k, c, "definicion", "texto")
    formula = inf.campo(k, c, "formula", "texto")
    metricas = inf.referencias(k, c, "metricas", i["metricas"], "métrica base")
    if formula is not None and metricas is not None and not any(map(pendiente, metricas)):
        cf = _unir(c, "formula")
        usados = set(_IDENT.findall(formula)) - FUNCIONES_FORMULA
        funciones = ", ".join(sorted(FUNCIONES_FORMULA))
        for u in sorted(usados):
            if u not in i["metricas"]:
                inf.fallo(
                    cf, f"usa «{u}», que no es ninguna métrica base ni una función admitida "
                    f"({funciones})"
                )  # fmt: skip
            elif u not in metricas:
                inf.fallo(cf, f"usa «{u}», que no está en metricas")
        for m in sorted({m for m in metricas if isinstance(m, str)} - usados):
            inf.fallo(cf, f"no usa «{m}», que está en metricas: deben ser las mismas métricas")
    inf.campo(k, c, "unidad", "texto")
    inf.valor(k, c, "sentido", SENTIDOS)
    actores = inf.referencias(k, c, "actores", i["actores"], "actor")
    propietario = inf.campo(k, c, "propietario", "texto")
    if propietario is not None and inf.referencia(
        propietario, _unir(c, "propietario"), i["actores"], "actor"
    ):
        if actores is not None and propietario not in actores:
            inf.fallo(_unir(c, "propietario"), f"«{propietario}» no está entre los actores del KPI")
    inf.campo(k, c, "latencia", "texto")


def _objetivo(inf: _Informe, o: dict, c: str, i: dict[str, set[str]], sentidos: dict) -> None:
    inf.campo(o, c, "enunciado", "texto")
    responsable = inf.campo(o, c, "responsable", "texto")
    if responsable is not None:
        inf.referencia(responsable, _unir(c, "responsable"), i["actores"], "actor")
    cc = _unir(c, "criterios")
    criterios = [
        cr
        for cam, x in _elementos(inf.campo(o, c, "criterios", "lista"), cc)
        if (cr := _criterio(inf, x, cam, i["kpis"])) is not None
    ]
    vistos: set[str] = set()
    for cr in criterios:
        if cr["kpi"] is None:
            continue
        if cr["kpi"] in vistos:
            inf.fallo(cc, f"KPI repetido «{cr['kpi']}»")
        vistos.add(cr["kpi"])
    for cr in criterios:
        comp, kpi = cr["comparacion"] or {}, cr["kpi"]
        if cr["papel"] != "principal" or kpi is None:
            continue
        sentido_kpi = sentidos.get(kpi)
        if sentido_kpi == "neutro":
            inf.fallo(cc, f"el KPI «{kpi}» es neutro (de diagnóstico): no puede ser principal")
        elif comp.get("sentido") and sentido_kpi in ("subir", "bajar"):
            if _CONCORDANCIA[comp["sentido"]] != sentido_kpi:
                inf.fallo(
                    cc, f"el criterio principal «{kpi}» es {comp['sentido']}, pero el KPI tiene "
                    f"sentido {sentido_kpi}"
                )  # fmt: skip
        meta = comp.get("meta")
        if comp.get("tipo") in ("variacion_relativa", "variacion_absoluta") and meta is not None:
            if (meta <= 0) if comp.get("sentido") == "al_menos" else (meta >= 0):
                inf.fallo(
                    cc, f"el criterio principal «{kpi}» tiene meta {meta:g} con sentido "
                    f"{comp.get('sentido')}: una variación principal debe ser una mejora"
                )  # fmt: skip
    papeles = [cr["papel"] for cr in criterios]
    if criterios and None not in papeles:
        if "principal" not in papeles:
            inf.fallo(cc, "necesita al menos un criterio principal")
        pesos = [cr["peso"] for cr in criterios if cr["papel"] == "principal"]
        if pesos and None not in pesos and PENDIENTE not in pesos:
            if not math.isclose(sum(pesos), 1.0, abs_tol=1e-9):
                inf.fallo(cc, f"los pesos de los criterios principales suman {sum(pesos):g}, no 1")
        if "guardarrail" not in papeles:
            inf.aviso(
                cc, "sin guardarraíl: añade un criterio con papel guardarrail que vigile lo que la "
                "mejora podría estropear (cap. 3)"
            )  # fmt: skip
    cl = _unir(c, "linea_base")
    if o.get("linea_base") is None:
        inf.fallo(cl, "falta el valor de cada KPI de los criterios en periodo_base (meta sin "
                      "periodo base)")  # fmt: skip
        return
    linea = inf.campo(o, c, "linea_base", "dict")
    if linea is None:
        return
    for clave, v in linea.items():
        if not pendiente(clave) and not pendiente(v) and not _numero(v):
            inf.fallo(_unir(cl, clave), "debe ser un número")
    if any(map(pendiente, linea)):
        return
    for cr in criterios:
        if cr["kpi"] is not None and cr["kpi"] not in linea:
            inf.fallo(cl, f"falta «{cr['kpi']}», su valor en periodo_base (meta sin periodo base)")


def validar_accion(
    a: object,
    camino: str,
    i: dict[str, set[str]],
    ruta: str = "definicion.yml",
    sentidos: dict[str, object] | None = None,
) -> list[Problema]:
    """La ficha de una acción, salvo la regla de su fecha de inicio, que depende de dónde está
    (en la definición, dentro del periodo evaluado; una propuesta, después). Con ``sentidos``
    (definicion.sentidos), el criterio de éxito se contrasta con el sentido de su KPI."""
    inf = _Informe(ruta)
    if not isinstance(a, dict):
        if not pendiente(a):
            inf.fallo(camino, "debe ser un diccionario con id, nombre, objetivos…")
        return inf.problemas
    _accion(inf, a, camino, i, sentidos or {})
    return inf.problemas


def _criterio_contra_sentido(comp: dict, sentido_kpi: object) -> str | None:
    """Por qué un criterio de éxito va contra el sentido de su KPI (o None si no va)."""
    if sentido_kpi not in ("subir", "bajar"):
        return None
    if comp.get("sentido") and _CONCORDANCIA[comp["sentido"]] != sentido_kpi:
        return f"es {comp['sentido']}, pero el KPI tiene sentido {sentido_kpi}"
    meta = comp.get("meta")
    if comp.get("tipo") in ("variacion_relativa", "variacion_absoluta") and meta is not None:
        if (meta <= 0) if comp.get("sentido") == "al_menos" else (meta >= 0):
            return f"tiene meta {meta:g} con sentido {comp.get('sentido')}: no es una mejora"
    return None


def _accion(
    inf: _Informe, a: dict, c: str, i: dict[str, set[str]], sentidos: dict | None = None
) -> date | None:
    inf.campo(a, c, "nombre", "texto")
    inf.referencias(a, c, "objetivos", i["objetivos"], "objetivo", "lista_o_vacia")
    responsable = inf.campo(a, c, "responsable", "texto")
    if responsable is not None:
        inf.referencia(responsable, _unir(c, "responsable"), i["actores"], "actor")
    kpi = inf.campo(a, c, "kpi_exito", "texto")
    if kpi is not None:
        inf.referencia(kpi, _unir(c, "kpi_exito"), i["kpis"], "KPI")
    comp = _comparacion(inf, a, c, "criterio_exito")
    if comp is not None and kpi is not None and not pendiente(kpi):
        motivo = _criterio_contra_sentido(comp, (sentidos or {}).get(kpi))
        if motivo is not None:
            inf.aviso(
                _unir(c, "criterio_exito"),
                f"el criterio de éxito de «{kpi}» {motivo}: corrige criterio_exito aquí o el "
                "sentido del KPI en definicion.yml",
            )
    cg = _unir(c, "guardarrailes")
    guardarrailes = inf.campo(a, c, "guardarrailes", "lista_o_vacia", obligatorio=False)
    for cam, x in _elementos(guardarrailes, cg):
        cr = _criterio(inf, x, cam, i["kpis"])
        if cr is not None and cr["papel"] == "principal":
            inf.fallo(_unir(cam, "papel"), "en guardarrailes, el papel es guardarrail")
    if not guardarrailes and not pendiente(a.get("guardarrailes")):
        inf.aviso(
            cg, "sin guardarraíl: añade el KPI que no debe empeorar mientras dura la acción "
            "(cap. 3)"
        )  # fmt: skip
    ventana = inf.campo(a, c, "ventana_dias", "entero")
    if ventana is not None and ventana <= 0:
        inf.fallo(_unir(c, "ventana_dias"), "debe ser mayor que 0")
    inicio = inf.campo(a, c, "inicio", "fecha")
    fin = inf.campo(a, c, "fin", "fecha", obligatorio=False)
    if inicio is not None and fin is not None and fin < inicio:
        inf.fallo(_unir(c, "fin"), f"{fin} es anterior al inicio ({inicio})")
    inf.valor(a, c, "metodo_evaluacion", METODOS)
    return inicio


def validar(d: object, ruta: str = "definicion.yml") -> list[Problema]:
    """Los problemas de un definicion.yml ya leído (lista vacía si es válido)."""
    inf = _Informe(ruta)
    if not isinstance(d, dict):
        return [Problema("FALLO", f"{ruta}: debe ser un diccionario")]
    _sin_completar(d, "", inf)
    inf.campo(d, "", "organizacion", "texto")
    for clave, que, anio in (
        ("periodo_base", "el año de las líneas base: una meta sin periodo base no es SMART", 2030),
        ("periodo_evaluado", "el año que evalúas, el horizonte de las metas: sin él, una meta no "
         "es SMART y no se comprueban las fechas de acciones ni propuestas", 2031),
    ):  # fmt: skip
        if d.get(clave) is None:
            inf.fallo(clave, f"falta {que} (cap. 3); añádelo a definicion.yml, p. ej. "
                             f"{clave}: {anio}")  # fmt: skip
    base = inf.campo(d, "", "periodo_base", "entero", obligatorio=False)
    evaluado = inf.campo(d, "", "periodo_evaluado", "entero", obligatorio=False)
    if base is not None and evaluado is not None and evaluado <= base:
        inf.fallo("periodo_evaluado", f"{evaluado} debe ser posterior a periodo_base ({base})")
    periodo = periodo_evaluado(d)

    i = ids(d)
    medidas_raw = {
        x["id"]
        for x in (d.get("medidas_raw") if isinstance(d.get("medidas_raw"), list) else [])
        if isinstance(x, dict) and isinstance(x.get("id"), str)
    }
    vistos: dict[str, str] = {}
    secciones = {**SECCIONES, "medidas": "medidas_raw"}
    for tipo, seccion in secciones.items():
        obligatoria = tipo != "medidas"
        if inf.campo(d, "", seccion, "lista", obligatorio=obligatoria) is None:
            continue
        for c, x in _elementos(d[seccion], seccion):
            if pendiente(x):
                continue
            if not isinstance(x, dict):
                inf.fallo(c, "debe ser un diccionario con su id")
                continue
            ident = inf.campo(x, c, "id", "texto")
            if ident is None:
                continue
            if ident in vistos:
                inf.fallo(_unir(c, "id"), f"«{ident}» repetido (ya está en {vistos[ident]})")
            vistos.setdefault(ident, seccion)

    def fichas(seccion: str):
        for c, x in _elementos(d.get(seccion), seccion):
            if isinstance(x, dict):
                yield c, x

    sentidos = {
        k["id"]: k.get("sentido") for _, k in fichas("kpis") if isinstance(k.get("id"), str)
    }
    for c, a in fichas("actores"):
        _actor(inf, a, c, i)
    for c, m in fichas("metricas_base"):
        _metrica(inf, m, c, medidas_raw)
    for c, k in fichas("kpis"):
        _kpi(inf, k, c, i)
    for c, o in fichas("objetivos"):
        _objetivo(inf, o, c, i, sentidos)
    for c, a in fichas("acciones"):
        inicio = _accion(inf, a, c, i, sentidos)
        if periodo is not None and inicio is not None and not periodo[0] <= inicio <= periodo[1]:
            inf.fallo(
                _unir(c, "inicio"),
                f"{inicio} está fuera del periodo evaluado ({periodo[0].year}); una acción "
                "posterior es una propuesta (resultados/evaluacion.yml)",
            )
    return inf.problemas
