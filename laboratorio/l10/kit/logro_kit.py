"""El índice de logro de tus objetivos, con la misma regla que la plataforma del libro (cap. 4 y
L10): la tabla de criterios que reciben tus piezas y las tarjetas de cada objetivo.

Para cada criterio, la magnitud comparada x sale de la base y del actual del KPI:

- variacion_relativa: x = actual / base − 1 (sin definir con base 0: el criterio queda sin dato);
- variacion_absoluta: x = actual − base;
- umbral: x = actual.

Un criterio se cumple si x ≥ meta (al_menos) o x ≤ meta (como_maximo), con una holgura de 1e-9 a
favor del cumplimiento (errores de redondeo). El progreso de un principal, entre 0 y 1: 1 si se
cumple; si no, en un umbral, la fracción del camino de la base a la meta (0 si la meta no está
por delante de la base en el sentido pedido); en una variación, x / meta acotado a [0, 1] (0 si
la meta es 0 o su signo contradice el sentido). El índice es Σ peso · progreso de los
principales; el semáforo, verde si el índice llega al umbral verde y se cumplen todos los
guardarraíles, rojo por debajo del ámbar y ámbar si no. Logrado: índice 1 y guardarraíles
cumplidos.

Sin dato (falta la base o el actual, o una variación relativa sobre una base 0; también en un
umbral, como en la plataforma: datos() lo avisa), del objetivo
solo se da lo que no depende de ese dato: se evalúa con los dos extremos de cada dato que falta
(cumple con progreso 1, o incumple con progreso 0) y cada resultado se da si coincide en todos.

La tabla tiene las mismas columnas que la de la parte guiada (objetivo_criterio), con ambito
«CADENA» (todo tu proyecto) y evaluacion «anual» (tu periodo evaluado): así tus piezas sirven sin
cambios en los dos sitios."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from difflib import get_close_matches
from itertools import product

import pandas as pd
from comun import (
    L10,
    TEXTO_SEMAFORO,
    Problema,
    Tarjeta,
    _bool,
    _nulo,
    ejecutar,
    leer_definicion,
    nombres_kpi,
    orden_objetivo,
    provisionales_de,
    valores_de,
)

TOLERANCIA = 1e-9
COLUMNAS = [
    "objetivo_id", "orden", "kpi", "papel", "peso", "tipo", "sentido", "meta", "evaluacion",
    "ambito", "base", "actual", "magnitud", "cumple", "progreso", "base_cero", "completo",
]  # fmt: skip
COLUMNAS_VALORES = ("kpi", "base", "actual", "completo")  # las que lee el kit de valores.sql


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def magnitud(tipo: str, base: float, actual: float) -> float:
    if tipo == "variacion_relativa":
        return actual / base - 1
    if tipo == "variacion_absoluta":
        return actual - base
    return actual


def se_cumple(sentido: str, meta: float, x: float) -> bool:
    return x >= meta - TOLERANCIA if sentido == "al_menos" else x <= meta + TOLERANCIA


def progreso(tipo: str, sentido: str, meta: float, base: float, actual: float, x: float) -> float:
    al_menos = sentido == "al_menos"
    if se_cumple(sentido, meta, x):
        return 1.0
    if tipo == "umbral":
        if (al_menos and meta <= base) or (not al_menos and meta >= base):
            return 0.0
        return _clamp((actual - base) / (meta - base))
    if meta == 0 or (al_menos and meta < 0) or (not al_menos and meta > 0):
        return 0.0
    return _clamp(x / meta)


def criterios(
    definicion: dict,
    valores: Mapping[str, tuple[float | None, float | None]],
    semaforo: dict,
    provisionales: Collection[str] = (),
) -> pd.DataFrame:
    """Una fila por criterio de cada objetivo de tu definición, con la base y el actual de
    «valores» ({kpi: (base, actual)}; una base None toma la linea_base del objetivo), su
    cumplimiento y su progreso (None sin dato). «provisionales»: los KPI cuyo actual aún no es
    definitivo (columna completo False). «semaforo» no cambia la tabla: va en las tarjetas."""
    filas = []
    for o in definicion["objetivos"]:
        for orden, c in enumerate(o["criterios"], 1):
            base, actual = valores.get(c["kpi"], (None, None))
            base = c["linea_base"] if base is None else base
            cero = c["tipo"] == "variacion_relativa" and base == 0
            x = cumple = avance = None
            if base is not None and actual is not None and not cero:
                x = magnitud(c["tipo"], base, actual)
                cumple = se_cumple(c["sentido"], c["meta"], x)
                if c["papel"] == "principal":
                    avance = progreso(c["tipo"], c["sentido"], c["meta"], base, actual, x)
            filas.append(
                {
                    "objetivo_id": o["id"],
                    "orden": orden,
                    "kpi": c["kpi"],
                    "papel": c["papel"],
                    "peso": c["peso"],
                    "tipo": c["tipo"],
                    "sentido": c["sentido"],
                    "meta": c["meta"],
                    "evaluacion": "anual",
                    "ambito": "CADENA",
                    "base": base,
                    "actual": actual,
                    "magnitud": x,
                    "cumple": cumple,
                    "progreso": avance,
                    "base_cero": cero,
                    "completo": c["kpi"] not in provisionales,
                }
            )
    tabla = pd.DataFrame(filas, columns=COLUMNAS)
    return tabla.astype({"cumple": object})


def _unico(valores: set):
    return next(iter(valores)) if len(valores) == 1 else None


def evaluar(filas: list[dict], umbrales: dict) -> dict:
    """Índice, semáforo, guardarraíles y logrado de un objetivo con sus criterios (filas de la
    tabla), con datos incompletos: lo que coincide en los extremos de cada dato que falta."""
    faltan = [i for i, r in enumerate(filas) if _bool(r["cumple"]) is None]
    resultados = []
    for extremos in product([True, False], repeat=len(faltan)):
        supuesto = dict(zip(faltan, extremos, strict=True))
        indice, guardarrailes = 0.0, True
        for i, r in enumerate(filas):
            cumple = supuesto[i] if i in supuesto else bool(r["cumple"])
            if r["papel"] == "principal":
                avance = (1.0 if cumple else 0.0) if i in supuesto else float(r["progreso"])
                indice += float(r["peso"]) * avance
            elif not cumple:
                guardarrailes = False
        indice = round(indice, 12)
        if indice >= umbrales["verde"] and guardarrailes:
            color = "verde"
        elif indice < umbrales["ambar"]:
            color = "rojo"
        else:
            color = "ambar"
        resultados.append((indice, color, guardarrailes, indice >= 1.0 and guardarrailes))
    return {
        "indice": _unico({r[0] for r in resultados}),
        "semaforo": _unico({r[1] for r in resultados}) or "sin_datos",
        "guardarrailes_ok": _unico({r[2] for r in resultados}),
        "logrado": _unico({r[3] for r in resultados}),
        "kpis_sin_dato": [filas[i]["kpi"] for i in faltan],
    }


def tarjetas(definicion: dict, criterios: pd.DataFrame, semaforo: dict) -> list[Tarjeta]:
    """Una Tarjeta por objetivo (en el orden de sus id: O2 antes que O10), con el índice, el
    semáforo, los guardarraíles, logrado, los KPI sin dato (ids y nombres) y si sus datos son
    definitivos."""
    if criterios.empty:
        raise Problema("tu definicion.yml no tiene criterios: sin ellos no hay tarjetas")
    nombres = nombres_kpi(definicion)
    enunciados = {o["id"]: o["enunciado"] for o in definicion["objetivos"]}
    salida = []
    for oid in sorted(dict.fromkeys(criterios["objetivo_id"]), key=orden_objetivo):
        filas = criterios[criterios["objetivo_id"] == oid].sort_values("orden").to_dict("records")
        r = evaluar(filas, semaforo)
        completos = all(_nulo(f["completo"]) is not False for f in filas)
        salida.append(
            Tarjeta(
                objetivo_id=oid,
                enunciado=enunciados.get(oid, oid),
                indice=r["indice"],
                semaforo=r["semaforo"],
                texto=TEXTO_SEMAFORO[r["semaforo"]],
                guardarrailes_ok=r["guardarrailes_ok"],
                logrado=r["logrado"],
                pendiente=",".join(r["kpis_sin_dato"]),
                datos_completos=completos,
                sin_dato=", ".join(nombres.get(k, k) for k in r["kpis_sin_dato"]),
            )
        )
    return salida


@dataclass
class Datos:
    """Lo que leen la bala y el informe de tu proyecto: tu definición, los valores de valores.sql
    y la tabla de criterios (con los avisos de lo que falta, sin valores)."""

    definicion: dict
    valores: dict
    criterios: pd.DataFrame
    avisos: list[str] = field(default_factory=list)


def datos(l10: L10, abrir: Callable) -> Datos:
    """Tu definición y tus valores (una consulta de solo lectura con la conexión de «abrir») y la
    tabla de criterios. Problema si algo falla; los KPI de tus criterios que valores.sql no trae
    quedan sin dato, con un aviso que los nombra (sus id, no sus valores)."""
    definicion = leer_definicion(l10.definicion, l10.definicion_relativa)
    columnas, filas = ejecutar(abrir(), l10.valores_sql)
    valores = valores_de(columnas, filas, l10.donde_valores)
    provisionales = provisionales_de(columnas, filas)
    tabla = criterios(definicion, valores, l10.semaforo, provisionales)
    avisos = []
    aqui = l10.donde_valores
    for columna in (c for c in columnas if c not in COLUMNAS_VALORES):
        parecida = get_close_matches(columna, COLUMNAS_VALORES, n=1, cutoff=0.7)
        avisos.append(f"{aqui}: valores.sql trae la columna {columna}, que el kit no usa"
                      + (f" (¿{parecida[0]}?)" if parecida else ""))  # fmt: skip
    faltan = [k for k in dict.fromkeys(tabla["kpi"]) if k not in valores]
    if faltan:
        avisos.append(f"{aqui}: valores.sql no trae los kpi {', '.join(faltan)} de "
                      "tus criterios: quedan sin dato")  # fmt: skip
    nulos = [k for k in dict.fromkeys(tabla["kpi"]) if k in valores and valores[k][1] is None]
    if nulos:
        cuales = f"el kpi {nulos[0]}" if len(nulos) == 1 else f"los kpi {', '.join(nulos)}"
        quedan = "queda" if len(nulos) == 1 else "quedan"
        avisos.append(f"{aqui}: valores.sql trae {cuales} sin actual (null): {quedan} sin dato")
    sin_base = tabla[tabla["base"].isna()]
    for oid in sorted(dict.fromkeys(sin_base["objetivo_id"]), key=orden_objetivo):
        suyos = sin_base[sin_base["objetivo_id"] == oid]
        kpis = ", ".join(dict.fromkeys(suyos["kpi"]))
        bala = (" y la bala no puede situar la meta ni las bandas de progreso"
                if (suyos["papel"] == "principal").any() else "")  # fmt: skip
        avisos.append(f"{l10.definicion.name}: objetivos[{oid}]: sin base en {kpis}: quedan sin "
                      f"dato{bala}; completa linea_base en tu definicion.yml o la columna base de "
                      "valores.sql")  # fmt: skip
    sobran = [k for k in valores if k not in set(tabla["kpi"])]
    if sobran:
        avisos.append(f"{l10.donde_valores}: los kpi {', '.join(sobran)} de valores.sql no son de "
                      "ningún criterio de tu definicion.yml: el kit no los usa")  # fmt: skip
    return Datos(definicion, valores, tabla, avisos)
