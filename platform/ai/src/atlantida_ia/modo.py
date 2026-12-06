"""Modo de la IA: el único sitio que interpreta LLM_PROVIDER y OLLAMA_*. Sin LLM (perfil lite,
sin claves) todo funciona con reglas y modelos clásicos, y se dice."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import httpx

MODELO_OLLAMA = "qwen2.5:0.5b"
OLLAMA_URL = "http://ollama:11434"
PROVEEDORES = ("", "ninguno", "ollama", "openai", "anthropic")
_CLASICO = "reglas y modelos clásicos (sin LLM)"


@dataclass(frozen=True)
class Modo:
    proveedor: str
    modelo: str | None
    externo: bool
    motivo: str
    digest: str | None = None  # el del modelo de Ollama en uso (va a la ficha del LLM)

    @property
    def con_llm(self) -> bool:
        return self.proveedor != "ninguno"

    def linea(self) -> str:
        return f"Modo IA: {self.motivo}"


def _sin_llm(motivo: str) -> Modo:
    return Modo("ninguno", None, False, f"{motivo}: {_CLASICO}.")


def detectar_modo(
    entorno: Mapping[str, str] = os.environ, http: httpx.Client | None = None
) -> Modo:
    proveedor = (entorno.get("LLM_PROVIDER") or "").strip().lower()
    if proveedor not in PROVEEDORES:
        raise ValueError(
            f"LLM_PROVIDER={proveedor!r} no válido: vacío (automático), ninguno, ollama, "
            "openai o anthropic."
        )
    if proveedor == "ninguno":
        return _sin_llm("sin LLM (LLM_PROVIDER=ninguno)")
    if proveedor in ("openai", "anthropic"):
        faltan = [v for v in ("LLM_API_KEY", "LLM_MODEL") if not entorno.get(v)]
        if faltan:
            return _sin_llm(f"LLM_PROVIDER={proveedor} sin {' ni '.join(faltan)}")
        modelo = entorno["LLM_MODEL"]
        return Modo(
            proveedor,
            modelo,
            True,
            f"API externa ({proveedor}, {modelo}): se envía texto con los datos personales "
            "redactados de forma heurística (puede quedar alguno; ver el README de la IA); "
            "el KPI usa el modelo clásico.",
        )
    url = (entorno.get("OLLAMA_URL") or OLLAMA_URL).rstrip("/")
    modelo = entorno.get("OLLAMA_MODEL") or MODELO_OLLAMA
    cliente = http or httpx.Client()
    try:
        modelos = {
            m["name"]: m.get("digest", "")
            for m in cliente.get(f"{url}/api/tags", timeout=3.0)
            .raise_for_status()
            .json()
            .get("models", [])
        }
    except (httpx.HTTPError, ValueError):
        return _sin_llm(f"Ollama no responde en {url} (perfil lite o servicio parado)")
    finally:
        if http is None:
            cliente.close()
    if modelo not in modelos:
        return _sin_llm(
            f"Ollama no tiene el modelo {modelo} (descárgalo con make ia-modelo PROFILE=ai)"
        )
    esperado = (entorno.get("OLLAMA_MODELO_DIGEST") or "").strip()
    digest = modelos[modelo] or None
    if esperado and digest != esperado:
        return _sin_llm(f"el modelo {modelo} de Ollama no es la versión fijada (digest distinto)")
    aviso = (
        ""
        if esperado
        else f" AVISO: OLLAMA_MODELO_DIGEST vacío, no se comprueba la versión del modelo "
        f"(digest en uso {(digest or 'desconocido')[:12]})."
    )
    return Modo(
        "ollama",
        modelo,
        False,
        f"IA local (Ollama, {modelo}); el KPI usa el modelo clásico.{aviso}",
        digest,
    )
