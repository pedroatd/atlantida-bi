"""Elección del modelo oficial de reseñas por validación cruzada con plantillas fuera.

Por qué así. El corpus es sintético: cada reseña se compone con frases de plantillas. Un modelo
aprendido puede memorizar la redacción de las plantillas que ha visto, así que evaluar con
reseñas nuevas de plantillas vistas no mide nada. Y agrupar por la plantilla principal tampoco
basta: tres de cada cuatro reseñas tienen varias plantillas y las secundarias se cuelan en el
entrenamiento.

Esquema («plantillas fuera», 5 pliegues, sobre entrenamiento + validación):
- Se reparte cada tipo de plantilla (aspecto/polaridad, o «multi» para las de varios aspectos)
  entre los pliegues: cada pliegue reserva una quinta parte de las plantillas de CADA tipo.
- Se entrena con las reseñas que no contienen NINGUNA plantilla reservada y se evalúa con las
  que contienen alguna.
- Se puntúan los pares (reseña, aspecto) generados por una plantilla reservada y todos los
  ausentes de esas reseñas (posibles falsos positivos); los pares de plantillas vistas, no.
- El tono se puntúa solo en las reseñas con TODAS sus plantillas reservadas: en una reseña
  mixta, las frases de plantillas vistas llevan a menudo el tono de la reseña y el modelo las ha
  memorizado (corrección de la medición, revisión de la elección: antes se puntuaba en todas).
- Cada par cuenta en el grupo de su plantilla generadora (los ausentes y el tono, en la primera
  plantilla reservada de la reseña). Los recuentos de los cinco pliegues se suman por plantilla y
  los intervalos remuestrean plantillas dentro de cada tipo.

Cautelas. El léxico de las reglas se afinó mirando entrenamiento + validación: la validación
cruzada favorece algo a las reglas. Las frases de apertura y cierre no se reservan nunca (el
tono se mide con frases conocidas). Y en el generador la polaridad de un aspecto copia el tono
de la reseña el 70 % de las veces: por eso se mide también la línea base «polaridad = tono».

REGLA DE DECISIÓN (fijada antes de calcular la validación cruzada; la prueba no interviene):
1. Candidatos elegibles, de más sencillo a más complejo: reglas, clasico, clasico_lexico.
   «tono_como_polaridad» es solo referencia: por construcción no distingue un aspecto del tono
   general, que es justo lo que mide el KPI de aspectos en rojo.
2. Salida «aspectos» (menciones y polaridad juntas, de un mismo modelo): F1 de pares
   aspecto-polaridad. Salida «tono»: F1 macro del tono (pos, neu, neg).
3. Para los aspectos se toma el de mayor valor; pero si un candidato más sencillo no es peor de
   forma clara (el IC 95 % pareado de la diferencia, por plantillas, incluye el 0), se queda el
   más sencillo de esos.
4. El tono lo da el mismo modelo que los aspectos salvo que otro sea claramente mejor en tono
   (IC pareado de la diferencia por encima de 0); entonces se aplica el paso 3 al tono y el
   modelo oficial es un híbrido (aspectos de uno, tono de otro).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import ASPECTOS
from .clasico import ModeloClasico, nombre_hibrido
from .corpus import cargar_corpus, huella_corpus
from .evaluacion import (
    COLUMNAS,
    Metrica,
    Recuentos,
    celda,
    diferencia_pareada,
    intervalo,
    metricas_de_recuentos,
    plantilla_por_par,
    recuentos,
    valor,
)
from .reglas import predecir_reglas
from .rutas import evaluacion_dir

PLIEGUES = 5
SEMILLA = 0
ELEGIBLES = ("reglas", "clasico", "clasico_lexico")  # de más sencillo a más complejo
REFERENCIAS = ("tono_como_polaridad",)
CANDIDATOS = (*ELEGIBLES, *REFERENCIAS)
SALIDAS = {"aspectos": "f1_par_aspecto_polaridad", "tono": "f1_macro_tono"}
METRICAS_TABLA = (
    "f1_mencion_micro",
    "exactitud_polaridad",
    "exactitud_polaridad_discordante",
    "f1_par_aspecto_polaridad",
    "exactitud_tono",
    "f1_macro_tono",
)

Predictor = Callable[[list[str]], pd.DataFrame]


def tono_como_polaridad(pred: pd.DataFrame) -> pd.DataFrame:
    """Línea base: cada aspecto mencionado recibe el tono predicho de la reseña."""
    return pred.assign(**{a: pred[a].where(pred[a] == "ausente", pred.tono) for a in ASPECTOS})


def _entrenar_clasico(rasgos_lexico: bool) -> Callable[[pd.DataFrame], Predictor]:
    def entrenar(corpus: pd.DataFrame) -> Predictor:
        return ModeloClasico.entrenar(corpus, "vc", rasgos_lexico=rasgos_lexico).predecir

    return entrenar


ENTRENADORES: dict[str, Callable[[pd.DataFrame], Predictor]] = {
    "reglas": lambda _corpus: predecir_reglas,
    "clasico": _entrenar_clasico(False),
    "clasico_lexico": _entrenar_clasico(True),
}
DERIVADOS: dict[str, tuple[str, Callable[[pd.DataFrame], pd.DataFrame]]] = {
    "tono_como_polaridad": ("clasico_lexico", tono_como_polaridad),
}


def pool() -> pd.DataFrame:
    return pd.concat(
        [cargar_corpus("entrenamiento"), cargar_corpus("validacion")], ignore_index=True
    )


def asignar_pliegues(
    corpus: pd.DataFrame, pliegues: int = PLIEGUES, semilla: int = SEMILLA
) -> dict[str, int]:
    """Pliegue de cada plantilla, repartiendo cada tipo de plantilla por igual entre pliegues."""
    plantillas = sorted({p for ps in corpus.plantillas for p in ps.split(";")})
    rng = np.random.default_rng(semilla)
    salida = {}
    for _, grupo in pd.Series(plantillas).groupby([celda(p) for p in plantillas], sort=True):
        orden = rng.permutation(grupo.to_numpy())
        inicio = int(rng.integers(pliegues))  # que los pliegues no reciban siempre una más
        salida.update({p: (inicio + i) % pliegues for i, p in enumerate(orden)})
    return salida


@dataclass(frozen=True)
class Pliegue:
    entrenar: np.ndarray  # filas sin ninguna plantilla reservada
    evaluar: np.ndarray  # filas con alguna plantilla reservada
    pares: np.ndarray  # (evaluar × aspectos) pares puntuados
    grupo_par: np.ndarray
    grupo_fila: np.ndarray
    tono: np.ndarray  # (evaluar) reseñas «puras», con todas sus plantillas reservadas


def pliegues(corpus: pd.DataFrame, asignacion: dict[str, int], k: int = PLIEGUES) -> list[Pliegue]:
    listas = [ps.split(";") for ps in corpus.plantillas]
    generadora = plantilla_por_par(corpus)
    salida = []
    for f in range(k):
        reservadas = [[p for p in ps if asignacion[p] == f] for ps in listas]
        evaluar = np.array([bool(r) for r in reservadas])
        filas = np.nonzero(evaluar)[0]
        primera = np.array([reservadas[i][0] for i in filas], dtype=object)
        gen = generadora[filas]
        presente_reservado = np.vectorize(
            lambda p, f=f: p is not None and asignacion.get(p) == f, otypes=[bool]
        )(gen)
        ausente = pd.isna(gen)
        grupo_par = np.where(ausente, np.repeat(primera[:, None], len(ASPECTOS), 1), gen)
        puras = np.array([len(reservadas[i]) == len(listas[i]) for i in filas])
        salida.append(
            Pliegue(
                np.nonzero(~evaluar)[0],
                filas,
                presente_reservado | ausente,
                grupo_par,
                primera,
                puras,
            )
        )
    return salida


def validacion_cruzada(
    corpus: pd.DataFrame | None = None,
    candidatos: tuple[str, ...] = CANDIDATOS,
    k: int = PLIEGUES,
    semilla: int = SEMILLA,
) -> dict[str, Recuentos]:
    """Recuentos por plantilla de cada candidato, sumando los pliegues (todas las mismas filas)."""
    corpus = pool() if corpus is None else corpus.reset_index(drop=True)
    partes: dict[str, list[Recuentos]] = {c: [] for c in candidatos}
    for pl in pliegues(corpus, asignar_pliegues(corpus, k, semilla), k):
        entreno, prueba = corpus.iloc[pl.entrenar], corpus.iloc[pl.evaluar].reset_index(drop=True)
        textos = list(prueba.texto)
        predicciones: dict[str, pd.DataFrame] = {}
        necesarios = {DERIVADOS[c][0] if c in DERIVADOS else c for c in candidatos}
        for nombre in sorted(necesarios):
            predicciones[nombre] = ENTRENADORES[nombre](entreno)(textos).reset_index(drop=True)
        for c in candidatos:
            p = (
                DERIVADOS[c][1](predicciones[DERIVADOS[c][0]])
                if c in DERIVADOS
                else predicciones[c]
            )
            partes[c].append(recuentos(prueba, p, pl.pares, pl.tono, pl.grupo_par, pl.grupo_fila))
    return {c: Recuentos.unir(r) for c, r in partes.items()}


@dataclass
class Eleccion:
    aspectos: str
    tono: str
    motivos: list[str] = field(default_factory=list)

    @property
    def nombre(self) -> str:
        return nombre_hibrido(self.aspectos, self.tono)


def _ic(est: float, inf: float, sup: float) -> str:
    return f"({est:+.3f} [{inf:+.3f}, {sup:+.3f}])"


def _mas_sencillo_no_peor(r: dict[str, Recuentos], metrica: str, motivos: list[str]) -> str:
    elegibles = [c for c in ELEGIBLES if c in r]
    mejor = max(elegibles, key=lambda c: valor(r[c], metrica))
    for c in elegibles:  # de más sencillo a más complejo
        if c == mejor:
            break
        est, inf, sup = diferencia_pareada(r[mejor], r[c], metrica)
        if inf <= 0:
            motivos.append(
                f"{metrica}: {c} no es claramente peor que {mejor} {_ic(est, inf, sup)}; "
                "se queda el más sencillo."
            )
            return c
        motivos.append(f"{metrica}: {mejor} supera a {c} {_ic(est, inf, sup)}.")
    return mejor


def elegir(r: dict[str, Recuentos]) -> Eleccion:
    """Aplica la REGLA DE DECISIÓN del docstring del módulo."""
    motivos: list[str] = []
    aspectos = _mas_sencillo_no_peor(r, SALIDAS["aspectos"], motivos)
    metrica = SALIDAS["tono"]
    otros = [c for c in ELEGIBLES if c in r and c != aspectos]
    mejor = max(otros, key=lambda c: valor(r[c], metrica), default=aspectos)
    tono = aspectos
    if mejor != aspectos:
        est, inf, sup = diferencia_pareada(r[mejor], r[aspectos], metrica)
        if inf > 0:
            motivos.append(
                f"{metrica}: {mejor} es claramente mejor que {aspectos} {_ic(est, inf, sup)}."
            )
            tono = _mas_sencillo_no_peor(r, metrica, motivos)
        else:
            motivos.append(
                f"{metrica}: {mejor} no supera claramente a {aspectos} {_ic(est, inf, sup)}; "
                f"el tono lo da {aspectos}."
            )
    return Eleccion(aspectos, tono, motivos)


def tabla(r: dict[str, Recuentos]) -> pd.DataFrame:
    """Valor e IC 95 % por plantillas de cada métrica y candidato."""
    filas = []
    for c, rec in r.items():
        for m in METRICAS_TABLA:
            inf, sup = intervalo(rec, m)
            filas.append(
                {
                    "candidato": c,
                    "metrica": m,
                    "valor": valor(rec, m),
                    "ic95_inf": inf,
                    "ic95_sup": sup,
                    "plantillas": len(rec.grupos),
                }
            )
    return pd.DataFrame(filas)


def _markdown(t: pd.DataFrame) -> str:
    ancha = t.assign(
        celda=t.apply(lambda f: f"{f.valor:.3f} [{f.ic95_inf:.3f}, {f.ic95_sup:.3f}]", axis=1)
    )
    ancha = ancha.pivot(index="candidato", columns="metrica", values="celda")[list(METRICAS_TABLA)]
    cab = "| candidato | " + " | ".join(ancha.columns) + " |"
    lineas = [cab, "|" + "---|" * (len(ancha.columns) + 1)]
    lineas += [f"| {c} | " + " | ".join(ancha.loc[c]) + " |" for c in ancha.index]
    return "\n".join(lineas)


CONJUNTO_VC = "vc_plantillas_fuera"
_TONO = [c for c in COLUMNAS if c.startswith("t_")]


def combinar(aspectos: Recuentos, tono: Recuentos) -> Recuentos:
    """Recuentos del híbrido: columnas de aspectos de un modelo y de tono del otro (mismas
    filas y pares puntuados, así que se pueden mezclar por columnas)."""
    grupos = np.array(sorted(set(aspectos.grupos) | set(tono.grupos)), dtype=object)
    ta, tt = aspectos.alinear(grupos), tono.alinear(grupos)
    columnas_tono = [COLUMNAS.index(c) for c in _TONO]
    ta[:, columnas_tono] = tt[:, columnas_tono]
    return Recuentos(grupos, np.array([celda(g) for g in grupos], dtype=object), ta)


def ruta_resultados() -> Path:
    return evaluacion_dir() / "vc_resenas.json"


def resultados(r: dict[str, Recuentos] | None = None) -> dict:
    """Todo lo publicable de la validación cruzada (métricas con IC por candidato, el híbrido
    elegido incluido, y la elección con sus motivos)."""
    r = validacion_cruzada() if r is None else dict(r)
    e = elegir(r)
    if e.nombre not in r:
        r[e.nombre] = combinar(r[e.aspectos], r[e.tono])
    metricas = {}
    for c, rec in r.items():
        filas = int(rec.tabla[:, [COLUMNAS.index(x) for x in _TONO]].sum())
        metricas[c] = [
            {"metrica": m.metrica, "valor": round(m.valor, 6), "n": m.n}
            for m in metricas_de_recuentos(rec, "total", filas)
        ]
    return {
        "conjunto": CONJUNTO_VC,
        "pliegues": PLIEGUES,
        "semilla": SEMILLA,
        "corpus": huella_corpus(conjuntos=("entrenamiento", "validacion")),
        "regla": "validacion_cruzada.py (docstring): F1 de pares aspecto-polaridad para los "
        "aspectos, F1 macro para el tono, el más sencillo salvo diferencia clara (IC 95 % "
        "pareado por plantillas).",
        "eleccion": asdict(e) | {"nombre": e.nombre},
        "metricas": metricas,
    }


def cargar_resultados(ruta: Path | None = None) -> dict:
    return json.loads((ruta or ruta_resultados()).read_text(encoding="utf-8"))


def metricas_publicables(datos: dict | None = None) -> dict[str, list[Metrica]]:
    datos = cargar_resultados() if datos is None else datos
    return {
        c: [Metrica(m["metrica"], "total", float(m["valor"]), int(m["n"])) for m in ms]
        for c, ms in datos["metricas"].items()
    }


if __name__ == "__main__":  # uv run python -m atlantida_ia.validacion_cruzada [--escribir]
    r = validacion_cruzada()
    e = elegir(r)
    print(_markdown(tabla({**r, e.nombre: combinar(r[e.aspectos], r[e.tono])})))
    print(f"\nElección: aspectos={e.aspectos}, tono={e.tono} → {e.nombre}")
    for m in e.motivos:
        print("-", m)
    if "--escribir" in sys.argv:
        ruta_resultados().write_text(
            json.dumps(resultados(r), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        print(f"Escrito {ruta_resultados()}")
