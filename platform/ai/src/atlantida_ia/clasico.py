"""Modelos clásicos de sentimiento y aspectos: TF-IDF de palabras y de caracteres y una
regresión logística por salida (el tono y cada aspecto con cuatro clases: ausente, pos, neu,
neg), opcionalmente con las salidas del modelo de reglas como rasgos. Deterministas, sin GPU.
El oficial (el que alimenta el KPI de aspectos en rojo) es uno de ellos, o un híbrido de dos,
elegido por validación cruzada con plantillas fuera: ver atlantida_ia.modelos.

Se entrenan solo con el conjunto «entrenamiento» del corpus (plantillas vistas); el código de
entrenamiento no lee nunca el conjunto reservado. Cada modelo entrenado se guarda en
IA_MODELOS_DIR con su versión en el nombre (huella de los parámetros, del corpus, del léxico si
lo usa y de scikit-learn): si nada cambia, se reutiliza. Solo se cargan ficheros que escribe este
mismo módulo en ese directorio."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion
from threadpoolctl import threadpool_limits

from . import ASPECTOS, reglas
from .corpus import cargar_corpus, huella_corpus
from .reglas import RUTA_LEXICO, predecir_reglas

PARAMETROS = {
    "palabras": [1, 2],
    "caracteres": [3, 5],
    "min_df_palabras": 2,
    "min_df_caracteres": 3,
    "max_caracteres": 60000,
    "C": 4.0,
    "max_iter": 3000,
}
SALIDAS = ("tono", *ASPECTOS)
# Variante con las salidas del modelo de reglas como rasgos (35 indicadores: tono y cada aspecto
# en una de sus clases). C=1: el valor medido por la revisión de las Tasks 7-8 con plantillas
# fuera; no se ha ajustado más.
PARAMETROS_LEXICO = {**PARAMETROS, "C": 1.0}
_CLASES_REGLAS = [("tono", c) for c in ("pos", "neu", "neg")] + [
    (a, c) for a in ASPECTOS for c in ("ausente", "pos", "neu", "neg")
]


def parametros(rasgos_lexico: bool) -> dict:
    return PARAMETROS_LEXICO if rasgos_lexico else PARAMETROS


def rasgos_reglas(textos: Sequence[str]) -> sparse.csr_matrix:
    """Salidas del modelo de reglas como indicadores 0/1 (una columna por salida y clase)."""
    r = predecir_reglas(textos)
    return sparse.csr_matrix(
        np.column_stack([(r[s] == c).to_numpy(float) for s, c in _CLASES_REGLAS])
    )


def huella_lexico() -> str:
    """Léxico y código del modelo de reglas: si cambian, cambian los rasgos."""
    h = hashlib.sha256(Path(RUTA_LEXICO).read_bytes())
    h.update(Path(reglas.__file__).read_bytes())
    return h.hexdigest()[:12]


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def aumentar(corpus: pd.DataFrame) -> pd.DataFrame:
    """Aumento por reglas (sin LLM): cada reseña se repite en estilo informal (minúsculas, sin
    tildes, sin puntuación final). La transformación no cambia lo que dice el texto: mismas
    etiquetas."""
    informal = corpus.assign(
        texto=corpus.texto.map(lambda t: re.sub(r"[.!]+(\s|$)", r"\1", _sin_tildes(t).lower())),
        id=corpus.id.astype(str) + "-aum",
    )
    return pd.concat([corpus, informal], ignore_index=True)


VERSION_CODIGO = (
    1  # súbelo al cambiar _vectorizador, aumentar o el entrenamiento: invalida la caché
)


def version_modelo(huella_corpus: str, aumento: bool, rasgos_lexico: bool = False) -> str:
    """Todo lo que cambia las predicciones: un modelo guardado con otra versión no se reutiliza
    (y la calibración del semáforo, fijada a esta versión en atlantida.yml, queda señalada)."""
    from importlib.metadata import version

    datos = {
        "parametros": parametros(rasgos_lexico),
        "aumento": aumento,
        "corpus": huella_corpus,
        "codigo": VERSION_CODIGO,
        **{p: version(p) for p in ("scikit-learn", "numpy", "scipy", "joblib")},
    }
    if rasgos_lexico:  # sin la clave, la versión del modelo sin léxico no cambia
        datos["lexico"] = huella_lexico()
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()[:12]


def _vectorizador() -> FeatureUnion:
    p = PARAMETROS
    return FeatureUnion(
        [
            (
                "palabras",
                TfidfVectorizer(
                    strip_accents="unicode",
                    ngram_range=tuple(p["palabras"]),
                    sublinear_tf=True,
                    min_df=p["min_df_palabras"],
                ),
            ),
            (
                "caracteres",
                TfidfVectorizer(
                    strip_accents="unicode",
                    analyzer="char_wb",
                    ngram_range=tuple(p["caracteres"]),
                    sublinear_tf=True,
                    min_df=p["min_df_caracteres"],
                    max_features=p["max_caracteres"],
                ),
            ),
        ]
    )


@dataclass
class ModeloClasico:
    vectorizador: FeatureUnion
    clasificadores: dict[str, LogisticRegression]
    version: str
    aumento: bool = False
    rasgos_lexico: bool = False

    @property
    def parametros(self) -> dict:
        return {"version": self.version, **parametros(self.rasgos_lexico), "aumento": self.aumento}

    def _matriz(self, textos: Sequence[str], ajustar: bool = False):
        X = (self.vectorizador.fit_transform if ajustar else self.vectorizador.transform)(textos)
        return sparse.hstack([X, rasgos_reglas(textos)]).tocsr() if self.rasgos_lexico else X

    @classmethod
    def entrenar(
        cls,
        corpus: pd.DataFrame,
        huella_corpus: str,
        aumento: bool = False,
        rasgos_lexico: bool = False,
    ) -> ModeloClasico:
        datos = aumentar(corpus) if aumento else corpus
        p = parametros(rasgos_lexico)
        modelo = cls(
            _vectorizador(),
            {},
            version_modelo(huella_corpus, aumento, rasgos_lexico),
            aumento,
            rasgos_lexico,
        )
        # Un solo hilo de BLAS: con matrices tan pequeñas, varios hilos multiplican el tiempo por
        # decenas (medido: 60 s frente a 1,5 s) y el orden de las sumas deja de ser reproducible.
        with threadpool_limits(limits=1):
            X = modelo._matriz(list(datos.texto), ajustar=True)
            for s in SALIDAS:
                modelo.clasificadores[s] = LogisticRegression(
                    C=p["C"], max_iter=p["max_iter"], random_state=0
                ).fit(X, datos[s])
        return modelo

    def predecir(self, textos: Sequence[str]) -> pd.DataFrame:
        X = self._matriz([t or "" for t in textos])
        columnas = {}
        for salida in SALIDAS:
            m = self.clasificadores[salida]
            with threadpool_limits(limits=1):
                proba = m.predict_proba(X)
            columnas[salida] = m.classes_[proba.argmax(axis=1)]
            columnas[f"{salida}_confianza"] = proba.max(axis=1).round(4)
        return pd.DataFrame(columnas)


def _carpeta(carpeta: Path | None) -> Path:
    if carpeta:
        return carpeta
    if os.environ.get("IA_MODELOS_DIR"):
        return Path(os.environ["IA_MODELOS_DIR"])
    return Path(__file__).resolve().parents[2] / ".modelos"


# Resultado negativo documentado: el aumento por reglas (minúsculas, sin tildes, sin puntuación)
# no aporta nada, porque el vectorizador ya normaliza mayúsculas y tildes: las palabras de la
# copia informal son idénticas y solo cambian n-gramas de puntuación. Por eso queda desactivado.
# Se conserva el código (aumentar, aumento=True) para el ejercicio y para la comparación.
AUMENTO_OFICIAL = False


RASGOS_LEXICO = {"clasico": False, "clasico_lexico": True}  # candidato → con rasgos del léxico


def nombre_de(modelo: ModeloClasico) -> str:
    return "clasico_lexico" if modelo.rasgos_lexico else "clasico"


def nombre_hibrido(aspectos: str, tono: str) -> str:
    """Nombre del modelo oficial (sin «+»: se usa en dbt, YAML y ficheros)."""
    return aspectos if aspectos == tono else f"{aspectos}_tono_{tono}"


def version_hibrido(aspectos: str, tono: str) -> str:
    """Versión de un modelo híbrido a partir de las versiones de sus dos partes."""
    return hashlib.sha256(f"{aspectos}+{tono}".encode()).hexdigest()[:12]


@dataclass
class ModeloHibrido:
    """Aspectos de un modelo y tono de otro; misma interfaz que ModeloClasico."""

    aspectos: ModeloClasico
    tono: ModeloClasico

    @property
    def nombre(self) -> str:
        return nombre_hibrido(nombre_de(self.aspectos), nombre_de(self.tono))

    @property
    def version(self) -> str:
        return version_hibrido(self.aspectos.version, self.tono.version)

    @property
    def aumento(self) -> bool:
        return self.aspectos.aumento or self.tono.aumento

    @property
    def parametros(self) -> dict:
        return {
            "aspectos": {"modelo": nombre_de(self.aspectos), **self.aspectos.parametros},
            "tono": {"modelo": nombre_de(self.tono), **self.tono.parametros},
        }

    def predecir(self, textos: Sequence[str]) -> pd.DataFrame:
        textos = list(textos)
        p = self.aspectos.predecir(textos)
        t = self.tono.predecir(textos)
        return p.assign(tono=t.tono.to_numpy(), tono_confianza=t.tono_confianza.to_numpy())


def modelo_clasico(
    aumento: bool = AUMENTO_OFICIAL, rasgos_lexico: bool = False, carpeta: Path | None = None
) -> ModeloClasico:
    """Modelo entrenado con «entrenamiento», guardado en caché por versión."""
    huella = huella_corpus(conjuntos=("entrenamiento",))  # solo lo que entrena
    version = version_modelo(huella, aumento, rasgos_lexico)
    destino = _carpeta(carpeta) / f"clasico-{version}.joblib"
    if destino.is_file():
        return joblib.load(destino)
    modelo = ModeloClasico.entrenar(
        cargar_corpus("entrenamiento"), huella, aumento, rasgos_lexico=rasgos_lexico
    )
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Fichero temporal único en la misma carpeta + os.replace: dos procesos a la vez no se pisan
    # y nunca queda un fichero a medias.
    with tempfile.NamedTemporaryFile(dir=destino.parent, suffix=".tmp", delete=False) as f:
        provisional = Path(f.name)
    try:
        joblib.dump(modelo, provisional)
        os.replace(provisional, destino)
    finally:
        provisional.unlink(missing_ok=True)
    return modelo


def modelo_oficial(
    aumento: bool = AUMENTO_OFICIAL, carpeta: Path | None = None
) -> ModeloClasico | ModeloHibrido:
    """El modelo oficial de reseñas según la elección versionada (atlantida_ia.modelos)."""
    from .modelos import oficial

    return oficial().cargar(carpeta, aumento)
