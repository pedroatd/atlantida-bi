"""Segmentación de comportamiento de los huéspedes del golden record: k-medias sobre lo que hacen
en sus reservas de los 24 meses anteriores al corte (log para las cantidades, todo
estandarizado).

Regla de k fijada antes de ver los datos a escala completa: se calcula la silueta de cada k de
K_CANDIDATOS (3 a 8, sobre una muestra fija de hasta 5000 huéspedes) y se elige la k más pequeña
cuya silueta queda a TOLERANCIA_SILUETA (0,02) o menos de la mejor (parsimonia: no se paga con
más segmentos una mejora de silueta que no se distingue del ruido). La estabilidad se mide y se
publica, pero no elige k: REMUESTREOS ajustes con remuestreo bootstrap de los huéspedes,
comparados con el ajuste completo por el índice de Rand ajustado (ARI; media y percentil 5) y,
segmento a segmento, por el índice de Jaccard (Hennig: < 0,6 es un segmento inestable).

Ética. Solo entran las variables de comportamiento de VARIABLES (lista blanca): ni país,
nacionalidad, mercado o idioma (origen), ni edad, fecha o año de nacimiento, ni género o sexo,
ni el segmento declarado (algunos de sus valores, como «senior» o «familia», dependen de la edad
o de la situación familiar), ni ningún dato personal. Lo que no se usa para segmentar tampoco se
usa para describir: los perfiles son medias de las variables de comportamiento y los nombres se
generan de ellas (ayuda de lectura, no verdad). Para vigilar las variables sustitutas, el país
(mercado) y la edad se leen solo para una auditoría agregada: la V de Cramér entre segmento y
mercado o banda de edad (0: sin relación; cerca de 1: el segmento casi revela el atributo)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from .evaluacion import Metrica
from .modo import Modo
from .registro import SIN_LLM, FichaModelo, publicar_metricas, registrar_modelo

VARIABLES = (
    "estancias",
    "noches_medias",
    "gasto_noche",
    "extras_noche",
    "antelacion_media",
    "cuota_directa",
    "tasa_cancelacion",
)
CANTIDADES = ("estancias", "noches_medias", "gasto_noche", "extras_noche", "antelacion_media")
PROTEGIDAS = frozenset({"pais_codigo", "anio_nacimiento", "segmento", "edad", "pais"})
# Raíces de nombres de columna que delatan un atributo protegido o una variable sustituta.
_RAICES_PROTEGIDAS = re.compile(
    r"pais|nacion|mercado|idioma|lengua|edad|nacim|genero|sexo|segmento", re.IGNORECASE
)
CLAVE = "huesped_golden_id"
MIN_HUESPEDES = 200
K_CANDIDATOS = (3, 4, 5, 6, 7, 8)
TOLERANCIA_SILUETA = 0.02
REMUESTREOS = 20
MUESTRA_SILUETA = 5000
MODELO = "kmeans"
TAREA = "segmentacion_huespedes"
MESES = 24
_NOMBRES = {
    "estancias": "estancias",
    "noches_medias": "noches por estancia",
    "gasto_noche": "gasto por noche",
    "extras_noche": "gasto en extras",
    "antelacion_media": "antelación",
    "cuota_directa": "reserva directa",
    "tasa_cancelacion": "cancelación",
}


class PocosHuespedes(ValueError):
    """Muy pocos huéspedes con estancias para segmentar (se dice y no se escribe nada)."""


@dataclass
class Segmentacion:
    k: int
    etiquetas: np.ndarray
    distancias: np.ndarray
    silueta: float
    estabilidad: float  # ARI medio del bootstrap
    perfiles: pd.DataFrame
    estabilidad_p5: float
    jaccard: dict[int, float]  # Jaccard medio del bootstrap por segmento
    siluetas: dict[int, float]


def es_protegida(columna: str) -> bool:
    return columna in PROTEGIDAS or bool(_RAICES_PROTEGIDAS.search(columna))


def _comprobar_columnas(df: pd.DataFrame) -> None:
    protegidas = sorted(c for c in df.columns if es_protegida(str(c)))
    if protegidas:
        raise ValueError(f"Variables protegidas en la segmentación: {protegidas}.")
    faltan = sorted(set(VARIABLES) - set(df.columns))
    otras = sorted(set(map(str, df.columns)) - set(VARIABLES) - {CLAVE})
    if faltan or otras:
        raise ValueError(
            f"Columnas no permitidas en la segmentación: {otras}; faltan: {faltan} "
            "(solo se aceptan las variables de comportamiento)."
        )


def _matriz(df: pd.DataFrame) -> np.ndarray:
    x = df[list(VARIABLES)].astype(float).fillna(0.0).copy()
    for c in CANTIDADES:
        x[c] = np.log1p(x[c].clip(lower=0))
    return StandardScaler().fit_transform(x.to_numpy())


def nombrar(z: pd.Series) -> str:
    fuertes = z[z.abs() >= 0.5].sort_values(key=np.abs, ascending=False).head(2)
    if fuertes.empty:
        return "perfil medio"
    return " · ".join(f"{'más' if v > 0 else 'menos'} {_NOMBRES[k]}" for k, v in fuertes.items())


def _jaccard(a: np.ndarray, b: np.ndarray, k: int) -> np.ndarray:
    """Por cada segmento de a, el mayor Jaccard con algún segmento de b (mismos puntos)."""
    salida = np.zeros(k)
    for c in range(k):
        en_a = a == c
        if not en_a.any():
            continue
        salida[c] = max((en_a & (b == d)).sum() / (en_a | (b == d)).sum() for d in np.unique(b))
    return salida


def elegir_k(siluetas: dict[int, float]) -> int:
    """La k más pequeña cuya silueta está a TOLERANCIA_SILUETA o menos de la mejor."""
    mejor = max(siluetas.values())
    return min(k for k, v in siluetas.items() if v >= mejor - TOLERANCIA_SILUETA)


def segmentar(variables: pd.DataFrame, semilla: int = 0) -> Segmentacion:
    _comprobar_columnas(variables)
    if len(variables) < MIN_HUESPEDES:
        raise PocosHuespedes(
            f"Solo {len(variables)} huéspedes con estancias (mínimo {MIN_HUESPEDES}): "
            "no se segmenta."
        )
    X = _matriz(variables)
    muestra = min(MUESTRA_SILUETA, len(X))
    ajustes, siluetas = {}, {}
    for k in K_CANDIDATOS:
        ajustes[k] = KMeans(n_clusters=k, n_init=10, random_state=semilla).fit(X)
        siluetas[k] = float(
            silhouette_score(X, ajustes[k].labels_, sample_size=muestra, random_state=semilla)
        )
    k = elegir_k(siluetas)
    km, silueta = ajustes[k], siluetas[k]
    k, etiquetas = int(km.n_clusters), km.labels_
    rng = np.random.default_rng(semilla)
    aris, jaccards = [], []
    for b in range(REMUESTREOS):
        idx = rng.integers(0, len(X), len(X))
        kb = KMeans(n_clusters=k, n_init=10, random_state=semilla + 1 + b).fit(X[idx])
        aris.append(adjusted_rand_score(etiquetas, kb.predict(X)))
        vistos = np.unique(idx)
        jaccards.append(_jaccard(etiquetas[vistos], kb.predict(X[vistos]), k))
    jaccard = np.mean(jaccards, axis=0)
    z = pd.DataFrame(X, columns=list(VARIABLES)).groupby(etiquetas).mean()
    medias = variables[list(VARIABLES)].astype(float).groupby(etiquetas).mean()
    perfiles = pd.DataFrame(
        {
            "segmento": z.index,
            "nombre": [nombrar(z.loc[i]) for i in z.index],
            "huespedes": pd.Series(etiquetas).value_counts().reindex(z.index).to_numpy(),
            "perfil": [
                {
                    "medias": medias.loc[i].round(3).to_dict(),
                    "z": z.loc[i].round(3).to_dict(),
                    "jaccard": round(float(jaccard[i]), 3),
                }
                for i in z.index
            ],
        }
    )
    distancias = np.linalg.norm(X - km.cluster_centers_[etiquetas], axis=1)
    return Segmentacion(
        k,
        etiquetas,
        distancias,
        silueta,
        float(np.mean(aris)),
        perfiles,
        float(np.percentile(aris, 5)),
        {i: float(j) for i, j in enumerate(jaccard)},
        siluetas,
    )


def v_cramer(a, b) -> float:
    """V de Cramér entre dos variables categóricas (NaN si alguna tiene una sola categoría)."""
    from scipy.stats import chi2_contingency

    tabla = pd.crosstab(np.asarray(a), np.asarray(b))
    if min(tabla.shape) < 2:
        return float("nan")
    chi2 = chi2_contingency(tabla, correction=False)[0]
    return float(np.sqrt(chi2 / (tabla.to_numpy().sum() * (min(tabla.shape) - 1))))


_VARIABLES_SQL = """
with r as (
    select huesped_golden_id, reserva_id, noches, importe_total_eur, es_directo, es_cancelada,
           fecha_llegada - fecha_reserva as antelacion
    from marts_core.fct_reserva
    where huesped_golden_id <> -1 and fecha_llegada > %(desde)s and fecha_llegada <= %(hasta)s
),
extras as (
    select reserva_id, sum(importe) as extras from marts_core.fct_cargo_folio group by reserva_id
)
select r.huesped_golden_id,
       count(*) filter (where not r.es_cancelada) as estancias,
       avg(r.noches) filter (where not r.es_cancelada) as noches_medias,
       sum(r.importe_total_eur) filter (where not r.es_cancelada)
           / nullif(sum(r.noches) filter (where not r.es_cancelada), 0) as gasto_noche,
       coalesce(sum(e.extras) filter (where not r.es_cancelada), 0)
           / nullif(sum(r.noches) filter (where not r.es_cancelada), 0) as extras_noche,
       avg(r.antelacion) as antelacion_media,
       avg(r.es_directo::int) as cuota_directa,
       avg(r.es_cancelada::int) as tasa_cancelacion
from r left join extras as e using (reserva_id)
group by r.huesped_golden_id
having count(*) filter (where not r.es_cancelada) >= 1
order by r.huesped_golden_id
"""

# Solo para la auditoría agregada de variables sustitutas: nunca entra en el modelo ni en los
# perfiles, y fuera de la base de datos solo sale la V de Cramér.
_AUDITORIA_SQL = """
select h.huesped_golden_id,
       m.mercado_istac as mercado,
       case when h.anio_nacimiento is null then null
            when %(anio)s - h.anio_nacimiento < 30 then 'menos de 30'
            when %(anio)s - h.anio_nacimiento < 45 then '30-44'
            when %(anio)s - h.anio_nacimiento < 60 then '45-59'
            else '60 o más' end as banda_edad,
       h.segmento
from marts_core.dim_huesped as h
left join marts_core.dim_mercado as m on h.pais_codigo = m.pais_codigo
where h.es_actual and h.huesped_golden_id <> -1
"""


# Criterio de la auditoría de equidad, fijado antes de mirar los resultados: con una V de Cramér
# de UMBRAL_V_CRAMER o más entre los segmentos y el mercado o la edad (asociación moderada), el
# segmento hace de sustituto de esa variable y hay que revisar su uso antes de emplearlo para
# precios o trato.
UMBRAL_V_CRAMER = 0.3
LIMITACIONES_SEGMENTACION = (
    "Sin país, mercado, edad, género ni segmento declarado como variables. El mercado y la edad "
    "se leen solo para la auditoría agregada (V de Cramér) y nunca se usan como variables de "
    "entrada. Aun así, el comportamiento puede estar correlacionado con ellos (cuota_directa, "
    "por ejemplo, puede hacer de sustituto del mercado): la V de Cramér con el mercado y la edad "
    "lo vigila. Criterio fijado de antemano: con V ≥ 0,3 (revision_necesaria en los parámetros) "
    "el segmento no se usa para decidir precios o trato sin revisar antes su uso. k-medias "
    "supone grupos esféricos de tamaño parecido; los nombres son automáticos; la "
    "estandarización se ajusta con todos los huéspedes (el bootstrap la reutiliza)."
)


def revision_por_sesgo(metricas) -> list[str]:
    """Variables protegidas (mercado, edad) cuya V de Cramér con los segmentos llega al umbral."""
    return [
        m.metrica.removeprefix("v_cramer_")
        for m in metricas
        if m.metrica.startswith("v_cramer_") and m.corte == "total" and m.valor >= UMBRAL_V_CRAMER
    ]


def _auditoria(c: psycopg.Connection, ids: pd.Series, etiquetas, anio: int) -> list[Metrica]:
    cur = c.execute(_AUDITORIA_SQL, {"anio": anio})
    a = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    a = pd.DataFrame({CLAVE: ids.to_numpy(), "seg": etiquetas}).merge(a, on=CLAVE, how="left")
    salida = []
    declarado = a.segmento.fillna("desconocido")
    ari = float(adjusted_rand_score(declarado, a.seg))
    salida.append(Metrica("ari_segmento_declarado", "total", ari, len(a)))
    for nombre, col in (("v_cramer_mercado", "mercado"), ("v_cramer_edad", "banda_edad")):
        conocido = a[col].notna()
        v = v_cramer(a.seg[conocido], a[col][conocido])
        if np.isfinite(v):
            salida.append(Metrica(nombre, "total", v, int(conocido.sum())))
    return salida


@dataclass
class InformeSegmentacion:
    huespedes: int
    k: int
    metricas: list[Metrica]
    motivo: str | None = None

    def aviso(self) -> str | None:
        revisar = revision_por_sesgo(self.metricas)
        if not revisar:
            return None
        return (
            f"AVISO: la V de Cramér con {' y '.join(revisar)} llega a {UMBRAL_V_CRAMER}: no uses "
            "los segmentos para precios o trato sin revisar antes su uso (ficha en meta.modelo_ia)."
        )


def ejecutar_segmentacion(url_ml: str, modo: Modo) -> InformeSegmentacion:
    """Sin cerrojo: lo toma quien llama (rol ml_writer). Reescribe las filas del modelo."""
    from atlantida_el.secretos import enmascarar

    from .resenas import ErrorIA

    try:
        with psycopg.connect(url_ml, application_name="atlantida-ia segmentar") as c:
            corte = c.execute("select max(fecha_reserva) from marts_core.fct_reserva").fetchone()[0]
            if corte is None:
                return InformeSegmentacion(0, 0, [], "el almacén no tiene reservas")
            desde = (pd.Timestamp(corte) - pd.DateOffset(months=MESES)).date()
            cur = c.execute(_VARIABLES_SQL, {"desde": desde, "hasta": corte})
            df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
            try:
                s = segmentar(df)
            except PocosHuespedes as exc:
                return InformeSegmentacion(len(df), 0, [], str(exc))
            n = len(df)
            metricas = [
                Metrica("k", "total", s.k, n),
                Metrica("silueta", "total", s.silueta, n),
                *(Metrica("silueta", f"k{k}", v, n) for k, v in s.siluetas.items()),
                Metrica("estabilidad_ari", "total", s.estabilidad, REMUESTREOS),
                Metrica("estabilidad_ari_p5", "total", s.estabilidad_p5, REMUESTREOS),
                Metrica("estabilidad_jaccard_min", "total", min(s.jaccard.values()), REMUESTREOS),
                *(
                    Metrica("estabilidad_jaccard", f"segmento_{i}", v, REMUESTREOS)
                    for i, v in s.jaccard.items()
                ),
                *_auditoria(c, df[CLAVE], s.etiquetas, pd.Timestamp(corte).year),
            ]
            with c.transaction():
                c.execute("delete from ml.segmento_huesped where modelo = %s", (MODELO,))
                c.execute("delete from ml.segmento_perfil where modelo = %s", (MODELO,))
                with c.cursor() as cur2:
                    with cur2.copy(
                        "copy ml.segmento_huesped (huesped_golden_id, modelo, segmento, "
                        "distancia) from stdin"
                    ) as cp:
                        for h, e, d in zip(df[CLAVE], s.etiquetas, s.distancias, strict=True):
                            cp.write_row((int(h), MODELO, int(e), float(d)))
                    with cur2.copy(
                        "copy ml.segmento_perfil (modelo, segmento, nombre, huespedes, perfil) "
                        "from stdin"
                    ) as cp:
                        for f in s.perfiles.itertuples(index=False):
                            cp.write_row(
                                (
                                    MODELO,
                                    int(f.segmento),
                                    f.nombre,
                                    int(f.huespedes),
                                    json.dumps(f.perfil),
                                )
                            )
            publicar_metricas(c, TAREA, MODELO, f"huespedes_{MESES}m", metricas, version="1")
            registrar_modelo(
                c,
                FichaModelo(
                    MODELO,
                    TAREA,
                    "1",
                    "scikit-learn",
                    SIN_LLM,
                    True,
                    False,
                    f"reservas de los {MESES} meses anteriores al corte",
                    {
                        "variables": list(VARIABLES),
                        "k_candidatos": list(K_CANDIDATOS),
                        "regla_k": "la k más pequeña con silueta a "
                        f"{TOLERANCIA_SILUETA} o menos de la mejor (parsimonia)",
                        "remuestreos_estabilidad": REMUESTREOS,
                        "excluidas": "país, nacionalidad, mercado, idioma, edad, fecha o año de "
                        "nacimiento, género, sexo, segmento declarado y datos personales",
                        "umbral_v_cramer": UMBRAL_V_CRAMER,
                        "revision_necesaria": revision_por_sesgo(metricas),
                    },
                    {m.metrica: round(m.valor, 4) for m in metricas if m.corte == "total"},
                    LIMITACIONES_SEGMENTACION,
                ),
            )
    except psycopg.Error as exc:
        raise ErrorIA(
            f"Segmentación: el almacén falló: {enmascarar(str(exc), os.environ)}"
        ) from None
    return InformeSegmentacion(n, s.k, metricas)
