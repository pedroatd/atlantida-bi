"""Métricas de los extractores de reseñas sobre el corpus etiquetado. Una mención es un aspecto
distinto de «ausente»; la polaridad solo se puntúa donde verdad y predicción ven el aspecto
(un fallo de mención no cuenta dos veces). Cortes para medir sesgos: informal/formal y número de
aspectos. «validacion» usa plantillas vistas; «prueba», plantillas reservadas (no vistas).

Lo que más importa para el KPI de aspectos en rojo es el sesgo de la polaridad media por aspecto
(media predicha − media verdadera): un modelo que «encoge» hacia neutro nunca cruza el umbral.
Otras dos métricas evitan engañarse: el F1 de pares aspecto-polaridad (acierta solo si el aspecto
y su polaridad son correctos) y la exactitud de polaridad en los aspectos «discordantes» (cuya
polaridad no coincide con el tono de la reseña): copiar el tono general en cada aspecto saca ahí
un cero.

Las filas de una misma plantilla no son independientes: los intervalos de confianza se calculan
remuestreando plantillas (bootstrap por grupos, estratificado por tipo de plantilla), y se publica
cuántas plantillas distintas hay por aspecto. Cada par (reseña, aspecto) presente pertenece a la
plantilla que lo generó; los ausentes y el tono, a la plantilla principal de la reseña. Todas las
métricas agregadas salen de recuentos sumables por plantilla, así que el bootstrap solo vuelve a
sumar con pesos."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score

from . import ASPECTOS, POLARIDAD
from .corpus import cargar_corpus

TONOS = ["pos", "neu", "neg"]
REMUESTREOS = 2000
ALFA = 0.05
SEMILLA = 0


@dataclass(frozen=True)
class Metrica:
    metrica: str
    corte: str
    valor: float
    n: int


# --- Recuentos sumables por plantilla ---

# Columnas: mención (tp, fp, fn), par aspecto-polaridad (tp, fp, fn), polaridad en co-menciones
# (n, aciertos), ídem solo en aspectos discordantes con el tono, y la matriz de confusión del tono
# (verdad × predicción, con una cuarta columna para «sin respuesta»).
_PRED_TONO = [*TONOS, "otro"]
COLUMNAS = [
    "m_tp",
    "m_fp",
    "m_fn",
    "p_tp",
    "p_fp",
    "p_fn",
    "pol_n",
    "pol_ok",
    "dis_n",
    "dis_ok",
    *(f"t_{v}_{p}" for v in TONOS for p in _PRED_TONO),
]
_I = {c: i for i, c in enumerate(COLUMNAS)}


@dataclass(frozen=True)
class Recuentos:
    """Recuentos por grupo (plantilla): `tabla[g]` son las COLUMNAS del grupo `grupos[g]`, y
    `celdas[g]` su tipo (aspecto/polaridad o «multi») para estratificar el remuestreo."""

    grupos: np.ndarray
    celdas: np.ndarray
    tabla: np.ndarray

    @staticmethod
    def unir(partes: Sequence[Recuentos]) -> Recuentos:
        df = (
            pd.concat(
                [
                    pd.DataFrame(r.tabla, index=pd.Index(r.grupos, name="g"), columns=COLUMNAS)
                    for r in partes
                ]
            )
            .groupby(level="g", sort=True)
            .sum()
        )
        grupos = df.index.to_numpy(dtype=object)
        return Recuentos(
            grupos, np.array([celda(g) for g in grupos], dtype=object), df.to_numpy(float)
        )

    def alinear(self, grupos: np.ndarray) -> np.ndarray:
        """Tabla en el orden de `grupos` (los que falten, a cero)."""
        df = pd.DataFrame(self.tabla, index=self.grupos, columns=COLUMNAS)
        return df.reindex(grupos, fill_value=0.0).to_numpy(float, copy=True)


def celda(plantilla: str) -> str:
    """Tipo de plantilla: «limpieza/neg» para «limpieza/neg/03»; «multi» para las de varios
    aspectos; cualquier otra cosa (p. ej. una reseña suelta) es su propia celda."""
    partes = str(plantilla).split("/")
    if partes[0] == "multi":
        return "multi"
    return "/".join(partes[:2]) if len(partes) == 3 else str(plantilla)


def _aspectos_multi(verdad: pd.DataFrame) -> dict[str, set[str]]:
    """Aspectos de cada plantilla «multi», deducidos del corpus: en una reseña con una sola
    plantilla multi, son los aspectos presentes que no cubre ninguna plantilla de un aspecto."""
    mapa: dict[str, set[str]] = {}
    presentes = verdad[list(ASPECTOS)].ne("ausente").to_numpy()
    for fila, ps in enumerate(verdad.plantillas):
        ps = ps.split(";")
        multis = [p for p in ps if p.startswith("multi/")]
        if len(multis) != 1:
            continue
        sueltos = {p.split("/")[0] for p in ps if not p.startswith("multi/")}
        resto = {a for j, a in enumerate(ASPECTOS) if presentes[fila, j] and a not in sueltos}
        mapa[multis[0]] = mapa[multis[0]] & resto if multis[0] in mapa else resto
    return mapa


def plantilla_por_par(verdad: pd.DataFrame) -> np.ndarray:
    """Matriz reseñas × aspectos con la plantilla que generó cada aspecto presente (None si el
    aspecto está ausente)."""
    multi = _aspectos_multi(verdad)
    salida = np.full((len(verdad), len(ASPECTOS)), None, dtype=object)
    presentes = verdad[list(ASPECTOS)].ne("ausente").to_numpy()
    for fila, (ps, principal) in enumerate(
        zip(verdad.plantillas, verdad.plantilla_principal, strict=True)
    ):
        ps = ps.split(";")
        for j, a in enumerate(ASPECTOS):
            if not presentes[fila, j]:
                continue
            candidatas = (
                [p for p in ps if p.startswith(f"{a}/")]
                or [p for p in ps if p.startswith("multi/") and a in multi.get(p, ())]
                or [p for p in ps if p.startswith("multi/")]
                or [principal]
            )
            salida[fila, j] = candidatas[0]
    return salida


def recuentos(
    verdad: pd.DataFrame,
    pred: pd.DataFrame,
    pares: np.ndarray | None = None,
    filas: np.ndarray | None = None,
    grupo_par: np.ndarray | None = None,
    grupo_fila: np.ndarray | None = None,
) -> Recuentos:
    """Recuentos por plantilla. `pares` (reseñas × aspectos) y `filas` dicen qué pares y qué
    tonos se puntúan (por omisión, todos); `grupo_par` y `grupo_fila`, a qué grupo pertenece cada
    uno (por omisión, la plantilla generadora del par presente y la principal de la reseña)."""
    verdad, pred = verdad.reset_index(drop=True), pred.reset_index(drop=True)
    n, k = len(verdad), len(ASPECTOS)
    pares = np.ones((n, k), bool) if pares is None else pares
    filas = np.ones(n, bool) if filas is None else filas
    if grupo_fila is None:
        grupo_fila = verdad.plantilla_principal.to_numpy(dtype=object)
    if grupo_par is None:
        grupo_par = plantilla_por_par(verdad)
        grupo_par = np.where(pd.isna(grupo_par), np.repeat(grupo_fila[:, None], k, 1), grupo_par)
    v, p = (
        verdad[list(ASPECTOS)].to_numpy(dtype=object),
        pred[list(ASPECTOS)].to_numpy(dtype=object),
    )
    vm, pm = v != "ausente", p != "ausente"
    tono_v = verdad.tono.to_numpy(dtype=object)
    discordante = vm & (v != tono_v[:, None])
    ambos = vm & pm
    bien = v == p
    columnas_par = {
        "m_tp": vm & pm,
        "m_fp": ~vm & pm,
        "m_fn": vm & ~pm,
        "p_tp": vm & bien,
        "p_fp": pm & ~bien,
        "p_fn": vm & ~bien,
        "pol_n": ambos,
        "pol_ok": ambos & bien,
        "dis_n": ambos & discordante,
        "dis_ok": ambos & discordante & bien,
    }
    largo = pd.DataFrame({c: m[pares] for c, m in columnas_par.items()}, dtype=float)
    largo["g"] = grupo_par[pares]
    tono_p = (
        pd.Series(pred.tono.to_numpy(dtype=object))
        .where(lambda s: s.isin(TONOS), "otro")
        .to_numpy()
    )
    tonos = pd.DataFrame(
        {f"t_{a}_{b}": ((tono_v == a) & (tono_p == b))[filas] for a in TONOS for b in _PRED_TONO},
        dtype=float,
    )
    tonos["g"] = grupo_fila[filas]
    df = (
        pd.concat([largo, tonos], ignore_index=True)
        .fillna(0.0)
        .groupby("g", sort=True)[COLUMNAS]
        .sum()
    )
    grupos = df.index.to_numpy(dtype=object)
    return Recuentos(grupos, np.array([celda(g) for g in grupos], dtype=object), df.to_numpy(float))


def _div(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return np.divide(a, b, out=np.zeros(np.broadcast(a, b).shape), where=b > 0)


def _f1(tp, fp, fn):
    return _div(2 * tp, 2 * tp + fp + fn)


def _tono(t: np.ndarray, que: str) -> np.ndarray:
    conf = t[..., _I["t_pos_pos"] :].reshape(*t.shape[:-1], len(TONOS), len(_PRED_TONO))
    diag = np.stack([conf[..., i, i] for i in range(len(TONOS))], -1)
    if que == "exactitud":
        return _div(diag.sum(-1), conf.sum((-1, -2)))
    fp = conf[..., :, : len(TONOS)].sum(-2) - diag
    fn = conf.sum(-1) - diag
    return _f1(diag, fp, fn).mean(-1)


FORMULAS: dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "f1_mencion_micro": lambda t: _f1(t[..., _I["m_tp"]], t[..., _I["m_fp"]], t[..., _I["m_fn"]]),
    "f1_par_aspecto_polaridad": lambda t: _f1(
        t[..., _I["p_tp"]], t[..., _I["p_fp"]], t[..., _I["p_fn"]]
    ),
    "exactitud_polaridad": lambda t: _div(t[..., _I["pol_ok"]], t[..., _I["pol_n"]]),
    "exactitud_polaridad_discordante": lambda t: _div(t[..., _I["dis_ok"]], t[..., _I["dis_n"]]),
    "exactitud_tono": lambda t: _tono(t, "exactitud"),
    "f1_macro_tono": lambda t: _tono(t, "f1"),
}
METRICAS_IC = (
    "f1_mencion_micro",
    "f1_par_aspecto_polaridad",
    "exactitud_polaridad",
    "f1_macro_tono",
)


def valor(r: Recuentos, metrica: str) -> float:
    return float(FORMULAS[metrica](r.tabla.sum(0)))


def _pesos(celdas: np.ndarray, remuestreos: int, semilla: int, estratificar: bool) -> np.ndarray:
    """Pesos del bootstrap por grupos: cuántas veces sale cada grupo en cada remuestreo, sorteando
    dentro de cada celda (si se estratifica) tantos grupos como tiene la celda."""
    rng = np.random.default_rng(semilla)
    estratos = (
        pd.Series(celdas if estratificar else np.zeros(len(celdas)))
        .groupby(celdas if estratificar else np.zeros(len(celdas)), sort=True)
        .indices
    )
    pesos = np.zeros((remuestreos, len(celdas)))
    filas = np.arange(remuestreos)[:, None]
    for idx in estratos.values():
        sorteo = rng.integers(0, len(idx), (remuestreos, len(idx)))
        np.add.at(pesos, (filas, idx[sorteo]), 1.0)
    return pesos


def intervalo(
    r: Recuentos,
    metrica: str,
    remuestreos: int = REMUESTREOS,
    semilla: int = SEMILLA,
    estratificar: bool = True,
) -> tuple[float, float]:
    """IC del 95 % (percentil) remuestreando grupos (plantillas) dentro de cada celda."""
    valores = FORMULAS[metrica](_pesos(r.celdas, remuestreos, semilla, estratificar) @ r.tabla)
    inf, sup = np.quantile(valores, [ALFA / 2, 1 - ALFA / 2])
    return float(inf), float(sup)


def diferencia_pareada(
    a: Recuentos, b: Recuentos, metrica: str, remuestreos: int = REMUESTREOS, semilla: int = SEMILLA
) -> tuple[float, float, float]:
    """Diferencia a − b y su IC del 95 % con el MISMO remuestreo de plantillas para los dos
    modelos (comparación pareada). Los dos recuentos deben venir de las mismas filas."""
    grupos = np.array(sorted(set(a.grupos) | set(b.grupos)), dtype=object)
    ta, tb = a.alinear(grupos), b.alinear(grupos)
    pesos = _pesos(np.array([celda(g) for g in grupos], dtype=object), remuestreos, semilla, True)
    dif = FORMULAS[metrica](pesos @ ta) - FORMULAS[metrica](pesos @ tb)
    est = float(FORMULAS[metrica](ta.sum(0)) - FORMULAS[metrica](tb.sum(0)))
    inf, sup = np.quantile(dif, [ALFA / 2, 1 - ALFA / 2])
    return est, float(inf), float(sup)


# --- Métricas publicables por corte ---


def _cortes(verdad: pd.DataFrame) -> dict[str, pd.Series]:
    informal = verdad.informal.astype(bool)
    return {
        "total": pd.Series(True, index=verdad.index),
        "informal": informal,
        "formal": ~informal,
        "un_aspecto": verdad.n_aspectos == 1,
        "tres_o_mas": verdad.n_aspectos >= 3,
    }


def _menciones(df: pd.DataFrame) -> np.ndarray:
    return df[list(ASPECTOS)].ne("ausente").to_numpy()


def _f1_mencion(v: pd.DataFrame, p: pd.DataFrame) -> float:
    return float(f1_score(_menciones(v).ravel(), _menciones(p).ravel(), zero_division=0))


def metricas_de_recuentos(
    r: Recuentos, corte: str = "total", n: int | None = None
) -> list[Metrica]:
    """Métricas agregadas con su IC del 95 % por plantillas (`n` del IC = plantillas)."""
    salida = []
    total = r.tabla.sum(0)
    for nombre in FORMULAS:
        base = {
            "exactitud_polaridad": total[_I["pol_n"]],
            "exactitud_polaridad_discordante": total[_I["dis_n"]],
        }
        salida.append(
            Metrica(
                nombre, corte, valor(r, nombre), int(base.get(nombre, n if n is not None else 0))
            )
        )
    # Una celda (tipo de plantilla) con una sola plantilla no aporta varianza entre plantillas al
    # bootstrap estratificado: si la fracción es alta (la prueba tiene 1-2 por celda), los IC son
    # optimistas. Se publica junto a ellos.
    por_celda = pd.Series(r.celdas).value_counts()
    salida.append(
        Metrica("celdas_una_plantilla", corte, float((por_celda == 1).mean()), len(por_celda))
    )
    for nombre in METRICAS_IC:
        inf, sup = intervalo(r, nombre)
        salida += [
            Metrica(f"{nombre}_ic95_inf", corte, inf, len(r.grupos)),
            Metrica(f"{nombre}_ic95_sup", corte, sup, len(r.grupos)),
        ]
    return salida


def metricas_queja(v: pd.DataFrame, p: pd.DataFrame) -> list[Metrica]:
    """Métricas alineadas con el KPI de aspectos en rojo, que se enciende con las quejas
    («neg») de un aspecto: recall y precisión de «neg» en reseñas cuyo tono verdadero no es
    negativo (en total y por aspecto) y tasa de «neg» falsos en los aspectos positivos de las
    reseñas negativas (copiar el tono de la reseña). Sin casos (denominador 0) no se publica la
    fila: un 0 se leería como «todo mal»."""
    va, pa = v[list(ASPECTOS)].to_numpy(dtype=object), p[list(ASPECTOS)].to_numpy(dtype=object)
    negativa = (v.tono.to_numpy(dtype=object) == "neg")[:, None]
    no_neg = np.repeat(~negativa, len(ASPECTOS), 1)
    queja, dice_queja = va == "neg", pa == "neg"
    salida = []

    def fraccion(nombre: str, acierto: np.ndarray, base: np.ndarray) -> None:
        if base.sum():
            salida.append(Metrica(nombre, "total", float(acierto[base].mean()), int(base.sum())))

    fraccion("recall_queja_resena_no_negativa", dice_queja, queja & no_neg)
    fraccion("precision_queja_resena_no_negativa", queja, dice_queja & no_neg)
    fraccion("tasa_queja_falsa_resena_negativa", dice_queja, (va == "pos") & ~no_neg)
    for j, a in enumerate(ASPECTOS):
        fraccion(f"recall_queja_resena_no_negativa_{a}", dice_queja[:, j], (queja & no_neg)[:, j])
        fraccion(
            f"precision_queja_resena_no_negativa_{a}", queja[:, j], (dice_queja & no_neg)[:, j]
        )
    return salida


def metricas_resenas(verdad: pd.DataFrame, pred: pd.DataFrame) -> list[Metrica]:
    verdad, pred = verdad.reset_index(drop=True), pred.reset_index(drop=True)
    salida: list[Metrica] = []
    for corte, m in _cortes(verdad).items():
        v, p = verdad[m.to_numpy()], pred[m.to_numpy()]
        if not len(v):
            continue
        mv, mp = _menciones(v), _menciones(p)
        if corte != "total":
            salida.append(Metrica("f1_mencion_micro", corte, _f1_mencion(v, p), len(v)))
            ambos = mv & mp
            acierto = v[list(ASPECTOS)].to_numpy()[ambos] == p[list(ASPECTOS)].to_numpy()[ambos]
            salida.append(
                Metrica(
                    "exactitud_polaridad",
                    corte,
                    float(acierto.mean()) if acierto.size else 0.0,
                    int(ambos.sum()),
                )
            )
            salida.append(
                Metrica("exactitud_tono", corte, float(accuracy_score(v.tono, p.tono)), len(v))
            )
            continue
        salida += metricas_queja(v, p)
        if "plantillas" in v:
            salida += metricas_de_recuentos(recuentos(v, p), corte, len(v))
        else:
            salida.append(Metrica("f1_mencion_micro", corte, _f1_mencion(v, p), len(v)))
            salida.append(
                Metrica("exactitud_tono", corte, float(accuracy_score(v.tono, p.tono)), len(v))
            )
            salida.append(
                Metrica(
                    "f1_macro_tono",
                    corte,
                    float(f1_score(v.tono, p.tono, labels=TONOS, average="macro", zero_division=0)),
                    len(v),
                )
            )
        for a in ASPECTOS:
            va, pa = v[a], p[a]
            salida.append(
                Metrica(
                    f"f1_mencion_{a}",
                    corte,
                    float(f1_score(va != "ausente", pa != "ausente", zero_division=0)),
                    len(v),
                )
            )
            co = (va != "ausente") & (pa != "ausente")
            salida.append(
                Metrica(
                    f"f1_macro_polaridad_{a}",
                    corte,
                    float(f1_score(va[co], pa[co], labels=TONOS, average="macro", zero_division=0))
                    if co.any()
                    else 0.0,
                    int(co.sum()),
                )
            )
            real, predicha = va[va != "ausente"].map(POLARIDAD), pa[pa != "ausente"].map(POLARIDAD)
            if len(real) and len(predicha):
                salida.append(
                    Metrica(
                        f"sesgo_polaridad_media_{a}",
                        corte,
                        float(predicha.mean() - real.mean()),
                        len(real),
                    )
                )
            if "plantillas" in v:
                distintas = {
                    x
                    for ps in v.plantillas[va != "ausente"]
                    for x in ps.split(";")
                    if x.startswith(f"{a}/") or x.startswith("multi/")
                }
                salida.append(
                    Metrica(
                        f"n_plantillas_{a}",
                        corte,
                        float(len(distintas)),
                        int((va != "ausente").sum()),
                    )
                )
    return salida


def muestra(conjunto: str, max_filas: int | None = None) -> tuple[pd.DataFrame, str]:
    """El conjunto completo o una muestra fija (random_state=0) publicada como
    «<conjunto>_muestra<n>» para no confundirla con el conjunto completo."""
    completo = cargar_corpus(conjunto)
    if max_filas and max_filas < len(completo):
        return completo.sample(n=max_filas, random_state=0), f"{conjunto}_muestra{max_filas}"
    return completo, conjunto


def normalizar_prediccion(p: pd.DataFrame) -> pd.DataFrame:
    """Las filas con error del LLM cuentan como fallo (tono sin respuesta, aspectos ausentes)."""
    p = p.reset_index(drop=True)
    return p.assign(
        tono=p.tono.fillna("sin_respuesta"), **{a: p[a].fillna("ausente") for a in ASPECTOS}
    )


def evaluar_resenas(
    predictores: dict[str, Callable[[list[str]], pd.DataFrame]],
    conjuntos: Sequence[str] = ("validacion", "prueba"),
    max_filas: int | None = None,
) -> dict[tuple[str, str], list[Metrica]]:
    """Todos los predictores se evalúan con las MISMAS filas: el conjunto completo o, con
    max_filas (el LLM es lento), una muestra fija. Las filas con error del LLM cuentan como fallo:
    no se descartan."""
    resultados = {}
    for conjunto in conjuntos:
        v, nombre_conjunto = muestra(conjunto, max_filas)
        for nombre, predecir in predictores.items():
            p = normalizar_prediccion(predecir(list(v.texto)))
            resultados[(nombre, nombre_conjunto)] = metricas_resenas(v, p)
    return resultados
