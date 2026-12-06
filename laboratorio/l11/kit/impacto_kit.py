"""El impacto de tu acción (make impacto): tu pieza «impacto» (estimar y solapes de piezas.py) con
sus pruebas de pruebas_piezas.py y, después, la medida de la acción de impacto.accion de l11.yml
con tus datos (impacto.sql), con el método de tu definicion.yml (capítulo 20):

- el efecto: tu estimar con el KPI de cada grupo en la ventana evaluada (ventana_dias días desde
  el inicio) y en la misma ventana un año antes;
- la tendencia previa: el mismo estimador entre los dos años anteriores (sin acción);
- la distribución placebo en fechas ficticias (placebos_kit.py), su error placebo y el número de
  placebos, y el intervalo efecto ± 2 · la mayor de |tendencia previa| y error placebo (la regla
  del doble del capítulo 20: excluye el 0 solo si el efecto es concluyente);
- los solapes de tus otras acciones (tu solapes), que se escriben en la nota antes de mirar el
  efecto;
- la decisión con la regla del capítulo 20 (decidir, la de la plataforma, copiada).

Escribe salida/impacto.md, con un bloque listo para resultados/evaluacion.yml del L12. Los
mensajes de la terminal dicen la regla que falla, nunca un valor: las cifras, en salida/."""

from __future__ import annotations

import math
import sys
from collections.abc import Callable, Sequence

import pandas as pd
import placebos_kit
import yaml
from comun import (
    ANTES_DESPUES,
    DID,
    GRUPO_CONTROL,
    HuecoSinCompletar,
    Problema,
    Tratamiento,
    Veredicto,
    _aviso,
    _extension,
    _fallo,
    _numero,
    _ok,
    accion_de,
    como_fecha,
    comprobar_pieza,
    consultar,
    de_problema,
    definicion_kit,
    desplazar,
    ejecutar,
    faltan_columnas,
    guardar,
    leer_definicion,
    llamar_pieza,
    parte_de,
    sobrantes,
)

PARTE = "impacto"
MD = "impacto.md"
CONOCIDAS = ("unidad", "fecha", "valor", "peso")
TOLERANCIA = 1e-9

# --- La regla de «concluyente» del capítulo 20 (decidir de impacto.py de la plataforma) ----------

FACTOR = 2.0
MIN_PLACEBOS = 20
"""Con menos placebos no se decide (concluyente = None): la raíz del error cuadrático medio de n
placebos tiene un error relativo de ~1/√(2n), más del 15 % con n < 20."""
MIN_MUESTRA = 50
"""Mínimo de unidades muestrales en cada celda comparada (el kit no la mide: tu serie no trae
muestra)."""


def decidir(
    efecto: float | None,
    placebo: float | None,
    error: float | None,
    n_placebos: int | None = None,
    muestra_suficiente: bool = True,
) -> tuple[bool | None, str | None]:
    """¿Es concluyente el efecto? True o False solo si hay con qué decidirlo; si no, None y el
    motivo. Regla: el efecto supera FACTOR veces las tendencias previas (``placebo``) y el error
    placebo."""
    if efecto is None:
        return None, "sin efecto estimado"
    if not muestra_suficiente:
        return None, f"muestra insuficiente (menos de {MIN_MUESTRA} unidades en alguna celda)"
    if n_placebos is not None and n_placebos < MIN_PLACEBOS:
        return None, f"solo {n_placebos} placebos (mínimo {MIN_PLACEBOS})"
    if error is None or error <= 0:
        return None, "error placebo nulo o ausente: no hay ruido con el que comparar"
    referencia = max(abs(placebo) if placebo is not None else 0.0, error)
    return abs(efecto) > FACTOR * referencia, None


def error_placebo(valores: Sequence[float]) -> float | None:
    """Raíz del error cuadrático medio de una distribución placebo (sin efecto, centrada en 0)."""
    if not valores:
        return None
    return math.sqrt(sum(x * x for x in valores) / len(valores))


def intervalo(
    efecto: float | None, error: float | None, tendencia: float | None = None
) -> tuple[float, float] | None:
    """efecto ± 2 · la mayor de |tendencia previa| y error placebo: la referencia de decidir (la
    regla del doble del capítulo 20). Excluye el 0 si y solo si el efecto la supera: dice lo mismo
    que concluyente. No es un intervalo de confianza: es la banda de ruido y de sesgo previo."""
    if efecto is None or error is None:
        return None
    referencia = max(abs(tendencia) if tendencia is not None else 0.0, error)
    return efecto - FACTOR * referencia, efecto + FACTOR * referencia


def cumple(tipo: str, sentido: str | None, meta, efecto: float | None) -> bool | None:
    """Si el efecto (o, en umbral, el nivel) alcanza la meta del criterio de éxito."""
    if efecto is None or sentido not in ("al_menos", "como_maximo") or _numero(meta) is None:
        return None
    if sentido == "al_menos":
        return efecto >= float(meta) - TOLERANCIA
    return efecto <= float(meta) + TOLERANCIA


# --- La serie -------------------------------------------------------------------------------------


def leer_serie(columnas: list[str], filas: list[tuple], aqui: str):
    """(DataFrame unidad, fecha, valor y peso, avisos) del resultado de impacto.sql. Los mensajes
    nombran la columna y la fila, nunca un valor."""
    faltan_columnas(columnas, ("unidad", "fecha", "valor"), aqui,
                    "unidad (su código), fecha (un día o un mes) y valor")  # fmt: skip
    avisos = sobrantes(columnas, CONOCIDAS, aqui, "impacto.sql")
    i = {c: columnas.index(c) for c in CONOCIDAS if c in columnas}
    salida = []
    for n, fila in enumerate(filas, 1):
        unidad = fila[i["unidad"]]
        if unidad is None or not str(unidad).strip():
            raise Problema(f"{aqui}: la fila {n} no trae la unidad (su código)")
        fecha = como_fecha(fila[i["fecha"]])
        if fecha is None:
            raise Problema(f"{aqui}: en la fila {n}, fecha es un día (AAAA-MM-DD) o un mes "
                           "(AAAA-MM)")  # fmt: skip
        try:
            valor = _numero(fila[i["valor"]])
            peso = _numero(fila[i["peso"]]) if "peso" in i else 1.0
        except (TypeError, ValueError):
            raise Problema(f"{aqui}: en la fila {n}, valor y peso son números (o null)") from None
        if peso is not None and peso < 0:
            raise Problema(f"{aqui}: en la fila {n}, peso es un número no negativo")
        salida.append((str(unidad).strip(), fecha, valor, peso))
    df = pd.DataFrame(salida, columns=["unidad", "fecha", "valor", "peso"])
    return df, avisos


def tratamientos(d, medida, piloto: list[str], unidades: list[str]) -> list[Tratamiento]:
    """Qué trata cada acción de tu definicion.yml: la medida, su piloto; las demás, todas tus
    unidades (el kit no sabe a cuáles tratan: lo prudente es contarlas en todas). Desde su inicio
    hasta su fin o el corte de su evaluación (lo que llegue más tarde); sin fin, sin límite. Los
    KPI que puede mover: el de éxito y los de sus guardarraíles."""
    out = []
    for a in d.acciones:
        hasta = None if a.fin is None else max(a.fin, a.evaluacion.corte)
        quienes = piloto if a.id == medida.id else unidades
        out.append(Tratamiento(a.id, frozenset(quienes), a.inicio, hasta, a.kpis))
    return out


# --- Las reglas sobre lo que da tu pieza ---------------------------------------------------------


def _cerca(a, b, tol: float = 1e-6) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _es_numero(x) -> bool:
    return x is None or (isinstance(x, (int, float)) and not isinstance(x, bool)
                         and math.isfinite(x))  # fmt: skip


EJEMPLO = (100.0, 120.0, 50.0, 55.0)
"""ap, dp, ac y dc del ejemplo de estimar en piezas.py (Huerta Común): fija la fórmula de cada
método, que las identidades solas no distinguen de otras."""
DEL_EJEMPLO = {
    ("variacion_absoluta", ANTES_DESPUES): (20.0, "dp − ap"),
    ("variacion_relativa", ANTES_DESPUES): (0.2, "dp / ap − 1"),
    ("variacion_absoluta", DID): (15.0, "(dp − ap) − (dc − ac)"),
    ("variacion_relativa", DID): (1.2 / 1.1 - 1, "(dp / ap) / (dc / ac) − 1"),
    ("variacion_absoluta", GRUPO_CONTROL): (65.0, "dp − dc"),
    ("variacion_relativa", GRUPO_CONTROL): (120.0 / 55.0 - 1, "dp / dc − 1"),
}


def identidades(estimar: Callable, metodo: str, tipo: str, ap, dp, ac, dc) -> list[str]:
    """Las identidades del método que tu estimar cumple con los valores de tu medida (reglas que
    no dependen de la solución) y el ejemplo de piezas.py, que fija la fórmula de tu método. Una
    línea por identidad rota."""
    rotas = []
    if (esperado := DEL_EJEMPLO.get((tipo, metodo))) is not None:
        x = estimar(metodo, tipo, *EJEMPLO)
        if x is None or not _cerca(float(x), esperado[0], 1e-9):
            rotas.append(f"con el ejemplo de piezas.py (ap = 100, dp = 120, ac = 50 y dc = 55), "
                         f"{metodo} en {tipo} da {esperado[1]}")  # fmt: skip
    if dp is not None and not _cerca(estimar(ANTES_DESPUES, "umbral", ap, dp), dp):
        rotas.append("con tipo umbral, estimar da el nivel después (dp)")
    if tipo == "umbral" or dp is None:
        return rotas
    relativa = tipo == "variacion_relativa"
    if metodo == GRUPO_CONTROL:
        if estimar(GRUPO_CONTROL, tipo, ap, dp, ac, None) is not None:
            rotas.append("en grupo_control sin el control, estimar da None")
        if not (relativa and dp == 0) and not _cerca(estimar(GRUPO_CONTROL, tipo, ap, dp, ac, dp),
                                                     0.0):  # fmt: skip
            rotas.append("en grupo_control, con el control igual al piloto, estimar da 0")
        return rotas
    if ap is None:
        return rotas
    if estimar(ANTES_DESPUES, tipo, None, dp) is not None:
        rotas.append("sin el valor de antes, estimar da None")
    if estimar(DID, tipo, ap, dp, None, dp) is not None:
        rotas.append("en diferencias en diferencias sin el control, estimar da None")
    if relativa and (ap == 0 or dp == 0):
        return rotas
    if not _cerca(estimar(DID, tipo, ap, dp, ap, dp), 0.0):
        rotas.append("en diferencias en diferencias, con el control igual al piloto, estimar da 0")
    if not _cerca(estimar(ANTES_DESPUES, tipo, ap, ap), 0.0):
        rotas.append("en antes y después, sin cambio (dp igual a ap), estimar da 0")
    return rotas


def reglas_solapes(resultado, medida, trat: list[Tratamiento], unidades: list[str]) -> list[str]:
    """Lo que falla en los solapes que da tu pieza: dos listas de ids, ordenadas, sin repetidos y
    sin la propia acción; en la primera, las que están en marcha en algún tramo y tocan a las
    unidades comparadas con su KPI; en la segunda, las que solo coinciden en el tiempo; y ninguna
    que coincida fuera de las dos."""
    if (not isinstance(resultado, tuple) or len(resultado) != 2
            or not all(isinstance(x, list) and all(isinstance(i, str) for i in x)
                       for x in resultado)):  # fmt: skip
        return ["solapes devuelve dos listas de ids de acción"]
    mezclan, tiempo = resultado
    problemas = []
    if medida.id in mezclan or medida.id in tiempo:
        problemas.append("nunca pongas en sus solapes la propia acción evaluada")
    tramos = [_extension(medida.evaluacion), _extension(desplazar(medida.evaluacion, 1))]
    por_id = {t.accion_id: t for t in trat}
    mal = any(lista != sorted(lista) or len(set(lista)) != len(lista) for lista in resultado)
    mal |= bool(set(mezclan) & set(tiempo))
    for t in trat:
        if t.accion_id == medida.id:
            continue
        en_marcha = any(t.en_el_tiempo(de, h) for de, h in tramos)
        toca = any(t.toca(unidades, de, h, medida.kpi_exito) for de, h in tramos)
        if en_marcha and t.accion_id not in mezclan + tiempo:
            mal = True
        if t.accion_id in mezclan + tiempo and (not en_marcha or toca != (t.accion_id in mezclan)):
            mal = True
    if any(i not in por_id for i in mezclan + tiempo):
        mal = True
    if mal:
        problemas.append(
            "cada acción en marcha en algún tramo va a la primera lista si toca a las unidades "
            "comparadas con ese KPI (Tratamiento.toca) y, si no, a la segunda (en_el_tiempo); "
            "ninguna más; cada lista, ordenada y sin repetidos"
        )
    return problemas


# --- La medida ------------------------------------------------------------------------------------


def medir(l11, abrir: Callable) -> tuple[dict, list[str], list[str]]:
    """(medida, avisos, problemas): todo lo de salida/impacto.md con tus datos y tus piezas."""
    imp = l11.impacto
    defi = leer_definicion(l11.definicion, l11.definicion_relativa)
    medida = accion_de(defi, imp.accion, completa=True, que="impacto.accion")
    columnas, filas = consultar(ejecutar, abrir(), imp.sql, imp.donde_sql, "impacto.sql")
    df, avisos = leer_serie(columnas, filas, imp.donde_sql)
    serie = placebos_kit.Serie(df)
    if not serie.unidades:
        return {}, avisos, [f"{imp.donde_sql}: impacto.sql no devuelve ninguna fila con valor: "
                            "revisa la consulta"]  # fmt: skip
    piloto, control = list(imp.piloto), list(imp.control)
    metodo, tipo = medida.metodo_evaluacion, medida.tipo
    problemas: list[str] = []
    if tipo == "umbral":
        avisos.append(f"{defi['nombre']}: acciones[{medida.id}].criterio_exito.tipo es umbral: el "
                      "kit mide solo el nivel del KPI en la ventana (sin antes, tendencia previa "
                      f"ni placebos), así que {metodo} y el control no se usan y ese nivel no es "
                      "un efecto; para medir un efecto, usa un criterio de variación")  # fmt: skip
    for nombre, grupo in (("piloto", piloto), ("control", control)):
        for j, u in enumerate(grupo, 1):
            if u not in serie.unidades:
                problemas.append(f"{imp.donde_grupos}: impacto.grupos.{nombre}[{j}] no está entre "
                                 "las unidades de la serie de impacto.sql")  # fmt: skip
    if metodo != ANTES_DESPUES and not control:
        problemas.append(f"{imp.donde_grupos}: con {metodo}, el control lleva al menos una unidad "
                         "(impacto.grupos.control)")  # fmt: skip
    if problemas:
        return {}, avisos, problemas
    if metodo == ANTES_DESPUES and control:
        avisos.append(f"{imp.donde_grupos}: con antes_despues, el control no se usa (la variación "
                      "del piloto incluye todo lo que cambió ese año)")  # fmt: skip
    if len(piloto) == 1:
        avisos.append(f"{imp.donde_grupos}: una sola unidad en el piloto: los placebos combinan "
                      "las mismas unidades y ventanas solapadas, así que el error placebo es "
                      "orientativo; dilo en tu nota")  # fmt: skip
    v = medida.evaluacion
    antes, antes2 = desplazar(v, 1), desplazar(v, 2)
    con_control = metodo != ANTES_DESPUES
    ap, dp = serie.kpi(piloto, antes), serie.kpi(piloto, v)
    ac = serie.kpi(control, antes) if con_control else None
    dc = serie.kpi(control, v) if con_control else None
    if dp is None or (con_control and dc is None):
        return {}, avisos, [f"{imp.donde_sql}: la serie de impacto.sql no tiene datos (con peso "
                            "mayor que 0) de algún grupo en la ventana evaluada de tu acción "
                            "(ventana_dias días desde su inicio)"]  # fmt: skip
    if (
        tipo != "umbral"
        and metodo != GRUPO_CONTROL
        and (ap is None or (con_control and ac is None))
    ):
        return {}, avisos, [f"{imp.donde_sql}: la serie de impacto.sql no tiene datos de algún "
                            "grupo en la misma ventana un año antes (el «antes» de tu "
                            "método)"]  # fmt: skip

    def estimar(*args):
        x = llamar_pieza(PARTE, "estimar", *args)
        if not _es_numero(x):
            raise Problema("estimar devuelve algo que no es un número ni None")
        return x

    efecto = estimar(metodo, tipo, ap, dp, ac, dc)
    problemas += identidades(estimar, metodo, tipo, ap, dp, ac, dc)
    if efecto is None:
        problemas.append("estimar da None con todos los valores que tu método necesita")
    if problemas:
        return {}, avisos, problemas
    d = definicion_kit(defi, l11)
    comparadas = piloto + (control if con_control else [])
    trat = tratamientos(d, medida, piloto, serie.unidades)
    tendencia = valores = None
    if tipo != "umbral":
        if serie.primera is not None and antes2.desde >= serie.primera:
            tendencia = estimar(metodo, tipo, serie.kpi(piloto, antes2), serie.kpi(piloto, antes),
                                serie.kpi(control, antes2) if con_control else None,
                                serie.kpi(control, antes) if con_control else None)  # fmt: skip
        else:
            avisos.append(f"{imp.donde_sql}: tu serie no llega a dos años antes de la ventana "
                          "evaluada: sin tendencia previa, no se sabe si los grupos ya se "
                          "separaban antes")  # fmt: skip
        valores = placebos_kit.placebos(serie, medida, {"piloto": piloto, "control": control},
                                        estimar, trat)  # fmt: skip
    resultado = llamar_pieza(PARTE, "solapes", d, medida, medida.kpi_exito, list(comparadas),
                             list(trat))  # fmt: skip
    problemas += reglas_solapes(resultado, medida, trat, comparadas)
    if problemas:
        return {}, avisos, problemas
    error = error_placebo(valores) if valores is not None else None
    n = len(valores) if valores is not None else None
    if tipo == "umbral":
        concluyente, motivo = None, "umbral: se mide el nivel, sin contraste que decidir"
    else:
        concluyente, motivo = decidir(efecto, tendencia, error, n)
    criterio = defi["acciones"][medida.id].get("criterio_exito") or {}
    m = {
        "accion": medida, "metodo": metodo, "tipo": tipo, "piloto": piloto,
        "control": control if con_control else [], "ap": ap, "dp": dp, "ac": ac, "dc": dc,
        "efecto": efecto, "tendencia": tendencia, "placebos": valores or [], "n": n,
        "error": error,
        "intervalo": intervalo(efecto, error, tendencia) if tipo != "umbral" else None,
        "concluyente": concluyente, "motivo": motivo, "solapes": resultado,
        "cumple": cumple(tipo, criterio.get("sentido"), criterio.get("meta"), efecto),
        "kpi": defi["kpis"].get(medida.kpi_exito, {"nombre": medida.kpi_exito, "unidad": ""}),
        "avisos": list(avisos),
    }  # fmt: skip
    return m, avisos, []


def _cifra(x) -> str:
    return "sin dato" if x is None else f"{x:.6g}".replace(".", ",")


def _cuantiles(valores: list[float]) -> str:
    s = sorted(valores)
    if not s:
        return "sin placebos"

    def q(p: float) -> float:
        return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]

    return (f"mínimo {_cifra(s[0])}, cuartiles {_cifra(q(0.25))} · {_cifra(q(0.5))} · "
            f"{_cifra(q(0.75))}, máximo {_cifra(s[-1])}")  # fmt: skip


def _concluyente_l12(m: dict) -> tuple[bool | None, str | None]:
    """La decisión que va al L12 y al informe: la de la regla del doble, salvo que en
    diferencias en diferencias sin tendencia previa un True no se sostiene (el L12 exige
    tendencias_paralelas para true): entonces no se decide, con su motivo."""
    concluyente, motivo = m["concluyente"], m["motivo"]
    if concluyente is True and m["metodo"] == DID and m["tendencia"] is None:
        concluyente, motivo = None, "sin tendencia previa: no hay dos años antes de la ventana"
    return concluyente, motivo


UNIDAD_RELATIVA = "proporción (cambio relativo)"
"""La unidad de la estimación con un criterio de tipo variacion_relativa: un cociente menos uno
(-0,1 es un 10 % menos), no la unidad del KPI."""


def _unidad(m: dict) -> str:
    """La unidad de la estimación: una proporción con un criterio relativo; si no, la del KPI
    (vacía si la definición no la dice)."""
    return UNIDAD_RELATIVA if m["tipo"] == "variacion_relativa" else m["kpi"]["unidad"]


def evaluacion_l12(m: dict) -> dict:
    """La evaluación de la medida, lista para la lista «evaluaciones» de resultados/evaluacion.yml
    del L12 (lo que el kit no sabe, verdad y recuperado, queda con su COMPLETA)."""
    a = m["accion"]
    comprobaciones = []
    if m["n"]:
        comprobaciones.append("placebo")
    if m["tendencia"] is not None and m["metodo"] == DID:
        # Solo en diferencias en diferencias la tendencia previa comprueba tendencias paralelas:
        # en grupo_control es la brecha de nivel del año anterior; en antes y después, del piloto.
        comprobaciones.append("tendencias_paralelas")
    if not m["solapes"][0]:
        comprobaciones.append("sin_contaminacion")
    umbral = m["tipo"] == "umbral"
    medida = f"{m['kpi']['nombre']} en los {a.ventana_dias} días desde el inicio"
    e: dict = {
        "accion": a.id,
        "estado": "evaluada",
        "medida": (
            f"nivel de {medida} (criterio de tipo umbral: no es un efecto)" if umbral else medida
        ),
        "tratado": "unidades " + ", ".join(m["piloto"]),
    }
    if m["metodo"] != ANTES_DESPUES and not umbral:
        e["control"] = "unidades " + ", ".join(m["control"])
    metodo = ("COMPLETA: el método con el que mides el efecto (con un criterio de tipo umbral, el "
              "kit del L11 solo mide el nivel después)") if umbral else m["metodo"]  # fmt: skip
    e |= {"inicio": a.inicio, "ventana_dias": a.ventana_dias, "metodo": metodo,
          "comprobaciones": comprobaciones or ["COMPLETA: las comprobaciones que hiciste"],
          "estimacion": m["efecto"],
          "unidad": _unidad(m) or "COMPLETA: la unidad de la estimación"}  # fmt: skip
    if m["intervalo"] is not None:
        e["intervalo"] = [m["intervalo"][0], m["intervalo"][1]]
    concluyente, motivo = _concluyente_l12(m)
    e["concluyente"] = concluyente
    if concluyente is None:
        e["motivo_concluyente"] = motivo
    if m["tendencia"] is not None:
        e["tendencia_previa"] = m["tendencia"]
    if m["error"] is not None:
        e["error_placebo"] = m["error"]
    if m["n"] is not None:
        e["n_placebos"] = m["n"]
    if m["tipo"] == "variacion_relativa":
        en_unidad = ("ese efecto expresado como cambio relativo, en proporción: si multiplica "
                     "por 0,6, es -0,4")  # fmt: skip
    else:
        en_unidad = f"ese efecto convertido a {m['kpi']['unidad'] or 'la unidad del KPI'}"
    e["verdad"] = (
        "COMPLETA: {fichero, campo, valor, en_unidad} de tu verdad.json, midiendo sobre los "
        f"sintéticos en los que sembraste el efecto (en_unidad: {en_unidad}), o no_disponible y "
        "motivo"
    )
    e["recuperado"] = "COMPLETA: true o false"
    return e


def informe(m: dict) -> str:
    """salida/impacto.md: la medida completa (son cifras de tus datos: solo en tu salida/)."""
    a = m["accion"]
    v = a.evaluacion
    nombre = {ANTES_DESPUES: "antes y después", DID: "diferencias en diferencias",
              GRUPO_CONTROL: "grupo de control"}[m["metodo"]]  # fmt: skip
    mezclan, tiempo = m["solapes"]
    lineas = [
        f"# Impacto de {a.id}: {a.nombre}", "",
        f"- Método: {nombre} ({m['metodo']})"
        + (", que no se usa con un criterio de tipo umbral" if m["tipo"] == "umbral" else "")
        + f"; KPI de éxito: {m['kpi']['nombre']} ({m['tipo']}).",
        f"- Ventana evaluada: del {v.desde} al {v.hasta} ({a.ventana_dias} días), frente a la "
        "misma ventana un año antes.",
        f"- Piloto: {', '.join(m['piloto'])}."
        + (f" Control: {', '.join(m['control'])}." if m["control"] else ""), "",
        "| Grupo | Antes (un año antes) | Después (ventana evaluada) |", "|---|---|---|",
        f"| Piloto | {_cifra(m['ap'])} | {_cifra(m['dp'])} |",
    ]  # fmt: skip
    if m["metodo"] != ANTES_DESPUES:
        lineas.append(f"| Control | {_cifra(m['ac'])} | {_cifra(m['dc'])} |")
    if m["tipo"] == "umbral":
        lineas += ["", "## La medida", "",
                   f"- Nivel del KPI en la ventana evaluada (el piloto): {_cifra(m['efecto'])}.",
                   "- Criterio de tipo umbral: se mide solo el nivel después, sin antes, sin "
                   "comparación con el control ni placebos, así que no es un efecto de la "
                   "acción."]  # fmt: skip
    else:
        unidad = _unidad(m)
        if m["tipo"] == "variacion_relativa":
            unidad += ": -0,1 es un 10 % menos"
        lineas += ["", "## La medida", "", f"- Efecto estimado: {_cifra(m['efecto'])}"
                   + (f" ({unidad})." if unidad else ".")]  # fmt: skip
        lineas += [
            f"- Tendencia previa (el mismo estimador entre los dos años anteriores, sin acción): "
            f"{_cifra(m['tendencia'])}.",
            f"- Placebos: {m['n']} en fechas ficticias (cada {placebos_kit.PASO_PLACEBO_DIAS} "
            "días, con su año de comparación dentro de tus datos); distribución: "
            f"{_cuantiles(m['placebos'])}.",
            f"- Error placebo (raíz de la media de los cuadrados de los placebos): "
            f"{_cifra(m['error'])}.",
        ]  # fmt: skip
        if m["intervalo"] is not None:
            lineas.append(f"- Intervalo: [{_cifra(m['intervalo'][0])}, {_cifra(m['intervalo'][1])}]"
                          ", el efecto ± 2 · la mayor de la tendencia previa (en valor absoluto) "
                          "y el error placebo: la regla del doble del capítulo 20 (excluye el 0 "
                          "solo si el efecto es concluyente; no es un intervalo de "
                          "confianza).")  # fmt: skip
    concluyente, motivo = _concluyente_l12(m)  # lo mismo que el bloque para el L12
    if concluyente is None:
        lineas.append(f"- Decisión (regla del capítulo 20): no se puede decidir ({motivo}).")
    else:
        lineas.append("- Decisión (regla del capítulo 20: el efecto supera dos veces la mayor de "
                      "la tendencia previa y el error placebo): "
                      + ("concluyente." if concluyente else "no concluyente."))  # fmt: skip
    cumple_ = {True: "lo alcanza", False: "no lo alcanza", None: "sin dato"}[m["cumple"]]
    lineas.append(f"- Criterio de éxito de {a.id}: {cumple_}.")
    lineas += [
        "", "## Solapes", "",
        "Escríbelos en tu nota antes de mirar el efecto. El kit no sabe a qué unidades tratan tus "
        "otras acciones: las cuenta en todas (lo prudente); di en tu nota cuáles tocan de verdad.",
        "", "- Pueden mezclarse con su efecto: " + (", ".join(mezclan) or "ninguna") + ".",
        "- Solo coinciden en el tiempo: " + (", ".join(tiempo) or "ninguna") + ".",
    ]  # fmt: skip
    if m["avisos"]:
        lineas += ["", "## Avisos", ""] + [f"- {x}" for x in m["avisos"]]
    bloque = yaml.safe_dump([evaluacion_l12(m)], allow_unicode=True, sort_keys=False, width=1000)
    lineas += ["", "## Para resultados/evaluacion.yml (L12)", "",
               "Copia este elemento en la lista «evaluaciones» y completa verdad y recuperado:", "",
               "```yaml", bloque.rstrip(), "```"]  # fmt: skip
    return "\n".join(lineas) + "\n"


def comprobar(l11, con_base: bool, abrir: Callable, escribir: bool = False) -> list[Veredicto]:
    """Tu pieza (sus pruebas) y, con tu base, la medida con tus datos (y, con «escribir»,
    salida/impacto.md)."""
    hallazgos = comprobar_pieza(PARTE)
    faltan = None in (l11.impacto, l11.definicion)
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or faltan:
        return hallazgos
    try:
        m, avisos, problemas = medir(l11, abrir)
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    hallazgos += [_aviso(PARTE, a) for a in avisos]
    if problemas:
        return hallazgos + [_fallo(PARTE, p if "línea" in p else f"con tus datos: {p}")
                            for p in problemas]  # fmt: skip
    if m["tipo"] == "umbral":
        hallazgos.append(_ok(PARTE, f"con tus datos: la medida de {m['accion'].id}, el nivel de su "
                                    "KPI en la ventana (criterio de tipo umbral), con sus "
                                    "solapes"))  # fmt: skip
    else:
        # Solo las piezas que hay: sin tendencia previa o sin placebos, ya lo dicen los avisos.
        hay = {
            "su tendencia previa": m["tendencia"] is not None,
            "sus placebos": bool(m["n"]),
            "su intervalo": m["intervalo"] is not None,
            "sus solapes": True,
        }
        piezas = [n for n, si in hay.items() if si]
        hallazgos.append(_ok(PARTE, f"con tus datos: la medida de {m['accion'].id}, con "
                                    f"{', '.join(piezas)} y la decisión del capítulo "
                                    "20"))  # fmt: skip
    if escribir:
        ruta = guardar(MD, informe(m))
        hallazgos.append(_ok(PARTE, f"escrito {ruta.parent.name}/{ruta.name} (con el bloque para "
                                    "resultados/evaluacion.yml del L12)"))  # fmt: skip
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    return parte_de(argv, PARTE, comprobar, __doc__.splitlines()[0])


if __name__ == "__main__":
    sys.exit(main())
