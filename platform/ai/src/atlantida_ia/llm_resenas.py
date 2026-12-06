"""Clasificación de reseñas con un LLM (local u opcionalmente por API) con salida estructurada.
Una petición por reseña, siempre a través de ClienteSeguro (texto redactado). Un error en una
reseña no detiene las demás: queda anotado en la columna «error». Los aspectos que el modelo se
inventa se ignoran (alucinación acotada por el esquema)."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from . import ASPECTOS
from .llm import ClienteSeguro, ErrorLLM
from .privacidad import FugaDeDatos

POLARIDADES = ["pos", "neu", "neg"]
ESQUEMA_RESENA = {
    "type": "object",
    "properties": {
        "sentimiento": {"enum": POLARIDADES},
        "aspectos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "aspecto": {"enum": list(ASPECTOS)},
                    "polaridad": {"enum": POLARIDADES},
                },
                "required": ["aspecto", "polaridad"],
            },
        },
    },
    "required": ["sentimiento", "aspectos"],
}
SISTEMA_RESENA = (
    "Eres analista de reseñas de hoteles. Analiza la reseña (en español) y devuelve su sentimiento "
    "general (pos, neu o neg) y la lista de aspectos que menciona, cada uno con su polaridad. "
    "Aspectos posibles: limpieza; ruido; climatizacion (aire acondicionado, calefacción, "
    "temperatura); comida; personal; ubicacion; relacion_calidad_precio; instalaciones (piscina, "
    "gimnasio, zonas comunes, wifi). No incluyas aspectos que la reseña no menciona. Responde "
    "solo con JSON."
)


MAX_FALLOS_SEGUIDOS = (
    3  # con un LLM caído o colgado, el resto se omite en vez de esperar a cada uno
)


def clasificar_llm(cliente: ClienteSeguro, textos: Sequence[str]) -> pd.DataFrame:
    filas, seguidas = [], 0
    for texto in textos:
        if seguidas >= MAX_FALLOS_SEGUIDOS:
            filas.append(
                {
                    "tono": None,
                    **dict.fromkeys(ASPECTOS, None),
                    "error": "omitida: el LLM no responde",
                }
            )
            continue
        fila = {"tono": None, **dict.fromkeys(ASPECTOS, "ausente"), "error": None}
        try:
            r = cliente.completar_json(SISTEMA_RESENA, texto or "", ESQUEMA_RESENA)
            fila["tono"] = r["sentimiento"] if r.get("sentimiento") in POLARIDADES else "neu"
            for item in r.get("aspectos") or []:
                if (
                    isinstance(item, dict)
                    and item.get("aspecto") in ASPECTOS
                    and item.get("polaridad") in POLARIDADES
                ):
                    fila[item["aspecto"]] = item["polaridad"]
            seguidas = 0
        except ErrorLLM as exc:
            fila = {"tono": None, **dict.fromkeys(ASPECTOS, None), "error": str(exc)}
            seguidas += 1
        except FugaDeDatos as exc:  # un secreto en este texto: no se envía, pero el LLM funciona
            fila = {"tono": None, **dict.fromkeys(ASPECTOS, None), "error": str(exc)}
        filas.append(fila)
    return (
        pd.DataFrame(filas, columns=["tono", *ASPECTOS, "error"])
        .astype(object)
        .where(lambda d: d.notna(), None)
    )
