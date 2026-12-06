"""Evaluación publicable de la IA de reseñas y de la privacidad: calcula las métricas y las
escribe con registro.py en ml.evaluacion_modelo, junto con la ficha de cada modelo en
meta.modelo_ia.

- Reseñas («resenas»): cada candidato con validación (plantillas vistas) y prueba (plantillas
  reservadas), y la validación cruzada con plantillas fuera que eligió el modelo oficial
  (resultados versionados en evaluacion/vc_resenas.json). La prueba se publica como informe: no
  decide nada.
- LLM: solo si hay cliente, con una muestra fija y acotada (es lento) y siempre a través de
  ClienteSeguro (texto redactado). Nunca es el oficial.
- Privacidad («privacidad», modelo «redactor»): recall y precisión en los casos sintéticos, y en
  el corpus de reseñas el recall de los nombres y la tasa de falsos positivos.

No toma el cerrojo del almacén ni abre la conexión: lo hace quien llama (rol ml_writer)."""

from __future__ import annotations

import sys
from collections.abc import Callable

import pandas as pd
import psycopg

from .clasico import (
    RASGOS_LEXICO,
    ModeloClasico,
    ModeloHibrido,
    huella_lexico,
    modelo_clasico,
    modelo_oficial,
    nombre_de,
)
from .corpus import huella_corpus
from .evaluacion import Metrica, evaluar_resenas
from .llm import ClienteSeguro
from .llm_resenas import clasificar_llm
from .privacidad import evaluar_redactor
from .registro import (
    LIMITACIONES,
    SIN_LLM,
    FichaModelo,
    ficha_llm,
    publicar_metricas,
    registrar_modelo,
)
from .reglas import predecir_reglas
from .validacion_cruzada import (
    CONJUNTO_VC,
    cargar_resultados,
    metricas_publicables,
    tono_como_polaridad,
)

MAX_FILAS_LLM = 200
PRINCIPALES = (
    "f1_mencion_micro",
    "exactitud_polaridad",
    "exactitud_polaridad_discordante",
    "f1_par_aspecto_polaridad",
    "exactitud_tono",
    "f1_macro_tono",
    "celdas_una_plantilla",
    # Alineadas con el KPI de aspectos en rojo (evaluacion.metricas_queja).
    "recall_queja_resena_no_negativa",
    "precision_queja_resena_no_negativa",
    "tasa_queja_falsa_resena_negativa",
)
CONJUNTOS_PRIVACIDAD = {
    "recall_nombres_corpus": "corpus_resenas",
    "falsos_positivos_corpus": "corpus_resenas",
    "recall_nombres_simulador": "nomenclator",
}
LIMITACIONES_REDACTOR = (
    "Expresiones regulares y una lista corta de nombres: el recall se mide con casos sintéticos "
    "escritos a mano y con el corpus de reseñas; datos con formas no previstas pueden escaparse. "
    "No detecta direcciones postales ni datos de categorías especiales (salud, religión; RGPD "
    "art. 9): están en el conjunto como límites conocidos y cuentan en recall_total "
    "(recall_detectables excluye esos límites). Por eso el texto solo sale hacia un LLM local "
    "salvo que se elija una API expresamente, que requiere base legal propia."
)

Predictor = Callable[[list[str]], pd.DataFrame]
Modelo = ModeloClasico | ModeloHibrido


class _Componentes:
    """Modelos clásicos por nombre de candidato; los que falten se cargan (caché) al usarlos."""

    def __init__(self, dados: dict[str, ModeloClasico]):
        self.modelos = dict(dados)

    def __call__(self, nombre: str) -> ModeloClasico:
        if nombre not in self.modelos:
            self.modelos[nombre] = modelo_clasico(rasgos_lexico=RASGOS_LEXICO[nombre])
        return self.modelos[nombre]

    def predictor(self, nombre: str) -> Predictor:
        return lambda t: self(nombre).predecir(t)


def _desplegar(
    oficial: Modelo, componentes: dict[str, ModeloClasico] | None
) -> tuple[str, _Componentes]:
    dados = dict(componentes or {})
    if isinstance(oficial, ModeloHibrido):
        dados.setdefault(nombre_de(oficial.aspectos), oficial.aspectos)
        dados.setdefault(nombre_de(oficial.tono), oficial.tono)
        return oficial.nombre, _Componentes(dados)
    dados.setdefault(nombre_de(oficial), oficial)
    return nombre_de(oficial), _Componentes(dados)


def candidatos_resenas(
    oficial: Modelo, componentes: dict[str, ModeloClasico] | None = None
) -> dict[str, Predictor]:
    """Los candidatos de la validación cruzada (entrenados con «entrenamiento») y el oficial,
    que puede ser uno de ellos (ModeloClasico) o un híbrido."""
    nombre, comp = _desplegar(oficial, componentes)
    salida = {
        "reglas": predecir_reglas,
        "clasico": comp.predictor("clasico"),
        "clasico_lexico": comp.predictor("clasico_lexico"),
        "tono_como_polaridad": lambda t: tono_como_polaridad(comp("clasico_lexico").predecir(t)),
    }
    salida.setdefault(nombre, oficial.predecir)
    return salida


def resumen(resultados: dict[tuple[str, str], list[Metrica]], nombre: str) -> dict:
    """Métricas principales (y sus IC) del modelo por conjunto, para su ficha."""
    return {
        f"{m.metrica}_{conjunto}": round(m.valor, 4)
        for (n, conjunto), ms in resultados.items()
        if n == nombre
        for m in ms
        if m.corte == "total"
        and m.metrica.removesuffix("_ic95_inf").removesuffix("_ic95_sup") in PRINCIPALES
    }


def _ficha(
    nombre: str,
    oficial: Modelo | None,
    nombre_oficial: str,
    comp: _Componentes | None,
    metricas: dict,
) -> FichaModelo:
    entrenamiento = f"corpus_resenas/entrenamiento {huella_corpus(conjuntos=('entrenamiento',))}"
    es_oficial = nombre == nombre_oficial
    limitaciones = LIMITACIONES["oficial"] if es_oficial else LIMITACIONES.get(nombre, "")
    if nombre == "reglas":
        return FichaModelo(
            "reglas",
            "resenas",
            huella_lexico(),
            "atlantida_ia",
            SIN_LLM,
            es_oficial,
            False,
            None,
            {},
            metricas,
            limitaciones,
        )
    if es_oficial:
        modelo = oficial
    elif comp is not None and nombre in ("clasico", "clasico_lexico", "tono_como_polaridad"):
        modelo = comp("clasico_lexico" if nombre == "tono_como_polaridad" else nombre)
    else:
        modelo = None
    version = getattr(modelo, "version", "") if modelo is not None else ""
    params = getattr(modelo, "parametros", {}) if modelo is not None else {}
    return FichaModelo(
        nombre,
        "resenas",
        str(version),
        "scikit-learn",
        SIN_LLM,
        es_oficial,
        False,
        entrenamiento,
        params,
        metricas,
        limitaciones or "Sin limitaciones descritas.",
    )


def publicar_evaluacion(
    c: psycopg.Connection,
    oficial: Modelo | None = None,
    predictores: dict[str, Predictor] | None = None,
    cliente_llm: ClienteSeguro | None = None,
    max_filas_llm: int = MAX_FILAS_LLM,
    vc: dict | None = None,
    componentes: dict[str, ModeloClasico] | None = None,
) -> int:
    """Publica todo y devuelve el número de métricas escritas. `oficial` es un ModeloClasico o un
    ModeloHibrido (por omisión, el de atlantida_ia.modelos); su ficha queda como la única oficial
    de la tarea. `componentes` evita cargar los otros candidatos (pruebas)."""
    oficial = oficial or modelo_oficial()
    nombre_oficial, comp = _desplegar(oficial, componentes)
    predictores = candidatos_resenas(oficial, comp.modelos) if predictores is None else predictores
    resultados = evaluar_resenas(predictores)
    vc = cargar_resultados() if vc is None else vc
    if vc.get("corpus") == huella_corpus(conjuntos=("entrenamiento", "validacion")):
        vc_metricas = metricas_publicables(vc)
        for nombre in predictores:
            if nombre in vc_metricas:
                resultados[(nombre, CONJUNTO_VC)] = vc_metricas[nombre]
    else:  # el corpus cambió: cifras antiguas no se publican
        print(
            "Aviso: evaluacion/vc_resenas.json no corresponde al corpus actual; no se publica "
            "la validación cruzada (python -m atlantida_ia.validacion_cruzada --escribir).",
            file=sys.stderr,
        )
    fichas = {
        nombre: _ficha(nombre, oficial, nombre_oficial, comp, resumen(resultados, nombre))
        for nombre in predictores
    }
    escritas = 0
    for (nombre, conjunto), ms in resultados.items():
        escritas += publicar_metricas(
            c, "resenas", nombre, conjunto, ms, version=fichas[nombre].version
        )
    # La ficha oficial se registra la última: registrar_modelo cierra cualquier otra oficial.
    for nombre in sorted(predictores, key=lambda n: n == nombre_oficial):
        registrar_modelo(c, fichas[nombre])

    if cliente_llm is not None:
        nombre_llm = cliente_llm.nombre  # «<proveedor>/<modelo>», p. ej. ollama/qwen2.5:0.5b
        llm = evaluar_resenas(
            {nombre_llm: lambda t: clasificar_llm(cliente_llm, t)}, max_filas=max_filas_llm
        )
        for (_, conjunto), ms in llm.items():
            escritas += publicar_metricas(
                c, "resenas", nombre_llm, conjunto, ms, version=cliente_llm.version
            )
        registrar_modelo(
            c,
            ficha_llm(
                cliente_llm,
                "resenas",
                {"max_filas": max_filas_llm},
                resumen(llm, nombre_llm),
                LIMITACIONES["llm"],
            ),
        )

    privacidad = evaluar_redactor()
    if privacidad:
        por_conjunto: dict[str, list[Metrica]] = {}
        for m in privacidad:
            por_conjunto.setdefault(
                CONJUNTOS_PRIVACIDAD.get(m.metrica, "casos_sinteticos"), []
            ).append(m)
        for conjunto, ms in por_conjunto.items():
            escritas += publicar_metricas(c, "privacidad", "redactor", conjunto, ms, version="1")
        registrar_modelo(
            c,
            FichaModelo(
                "redactor",
                "privacidad",
                "1",
                "atlantida_ia",
                SIN_LLM,
                True,
                False,
                "datos/privacidad_casos.csv",
                {},
                {m.metrica: round(m.valor, 4) for m in privacidad},
                LIMITACIONES_REDACTOR,
            ),
        )
    return escritas
