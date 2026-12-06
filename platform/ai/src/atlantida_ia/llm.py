"""Clientes de LLM con httpx (sin SDK): Ollama (local), OpenAI o compatible y Anthropic. Todos
devuelven un objeto JSON.

La puerta de salida es ClienteSeguro.completar_json: comprueba el texto completo, lo recorta, lo
redacta, se niega a enviar secretos (tampoco en el esquema), cuenta las redacciones, pone un tiempo
máximo total a cada llamada y enmascara los errores. Los adaptadores no tienen un método público
para enviar texto: su método interno solo acepta textos ya preparados (_Preparado), que crea
ClienteSeguro. Es una barrera contra descuidos, no contra quien la quiera saltar a propósito
(Python no tiene miembros privados de verdad)."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TiempoAgotado
from dataclasses import dataclass, field
from typing import Protocol

import httpx
from atlantida_el.secretos import enmascarar

from .modo import OLLAMA_URL, Modo
from .privacidad import FugaDeDatos, comprobar_sin_secretos, preparar_para_llm

SEMILLA = 7
# Tiempo máximo TOTAL de una llamada (conexión, envío, respuesta y reintento incluidos), en
# segundos. Se cambia con LLM_TIEMPO_MAX_SEGUNDOS o por llamada (tiempo_max=); cabe varias veces en
# el presupuesto de la muestra del LLM (IA_LLM_MAX_SEGUNDOS, 300 por omisión).
TIEMPO_MAX = 60.0
CONEXION_MAX = 5.0
# Longitud máxima (caracteres) de lo que se envía. Las reseñas tienen como mucho unos 350
# caracteres y las preguntas son cortas; el mensaje del sistema puede llevar el catálogo de
# métricas. Recortar antes de redactar también acota el coste de la redacción.
MAX_USUARIO = 4000
MAX_SISTEMA = 16000
# El guardián completo se pasa sobre el texto hasta el corte más este margen: cubre cualquier
# secreto o cadena de conexión que cruce el corte (aunque lleve espacios o cambie de mayúsculas);
# lo que queda más allá no se envía nunca. Así su coste también queda acotado.
VENTANA_CORTE = 2048
ANTHROPIC_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
OPENAI_URL = "https://api.openai.com/v1"


class ErrorLLM(RuntimeError):
    """El LLM no respondió o no devolvió JSON (mensaje sin secretos)."""


class ClienteLLM(Protocol):
    """Lo que usan los demás módulos (lo cumple ClienteSeguro)."""

    nombre: str
    externo: bool

    def completar_json(
        self, sistema: str, usuario: str, esquema: dict, contexto: int = 2048
    ) -> dict: ...


_TESTIGO = object()


@dataclass(frozen=True)
class _Preparado:
    """Texto ya recortado, redactado y comprobado. Solo lo crea ClienteSeguro."""

    texto: str
    testigo: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.testigo is not _TESTIGO:
            raise TypeError("Solo ClienteSeguro prepara texto para un LLM.")


def _exigir_preparados(*textos: object) -> None:
    for t in textos:
        if not isinstance(t, _Preparado):
            raise TypeError("El adaptador solo envía texto preparado por ClienteSeguro.")


class _Adaptador(Protocol):
    nombre: str
    externo: bool

    def _enviar(
        self, sistema: _Preparado, usuario: _Preparado, esquema: dict, contexto: int, limite: float
    ) -> dict: ...


def _json(texto: str) -> dict:
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto.strip())
    inicio, fin = texto.find("{"), texto.rfind("}")
    try:
        datos = json.loads(texto[inicio : fin + 1]) if inicio >= 0 else None
    except json.JSONDecodeError:
        datos = None
    if not isinstance(datos, dict):
        raise ErrorLLM("El LLM no devolvió un objeto JSON.")
    return datos


def _rechaza_temperatura(r: httpx.Response) -> bool:
    """Algunos modelos recientes (razonamiento de OpenAI, Anthropic posteriores a Opus 4.6) no
    admiten temperature ni seed: responden 400 nombrando el parámetro."""
    if r.status_code != 400:
        return False
    try:
        cuerpo = r.text.lower()
    except (httpx.HTTPError, UnicodeDecodeError):
        return False
    return "temperature" in cuerpo or "seed" in cuerpo


def _tiempo(limite: float) -> httpx.Timeout:
    """Tiempos de httpx (por fase) con lo que queda hasta el límite: el hilo de la petición
    termina por sí solo poco después del límite aunque nadie lo espere."""
    restante = limite - time.monotonic()
    if restante <= 0:
        raise ErrorLLM("El LLM superó el tiempo máximo de la llamada.")
    return httpx.Timeout(restante, connect=min(CONEXION_MAX, restante))


def _post(
    http: httpx.Client, url: str, cuerpo: dict, limite: float, cabeceras: dict | None = None
) -> httpx.Response:
    return http.post(url, headers=cabeceras, json=cuerpo, timeout=_tiempo(limite))


def _post_con_reintento(
    http: httpx.Client, url: str, cabeceras: dict, cuerpo: dict, limite: float
) -> httpx.Response:
    r = _post(http, url, cuerpo, limite, cabeceras)
    if _rechaza_temperatura(r):
        cuerpo = {k: v for k, v in cuerpo.items() if k not in ("temperature", "seed")}
        r = _post(http, url, cuerpo, limite, cabeceras)
    return r.raise_for_status()


def _extraer(r: httpx.Response, ruta) -> dict:
    """Aplica `ruta` a la respuesta JSON; una forma inesperada es un ErrorLLM (sin el cuerpo)."""
    try:
        texto = ruta(r.json())
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, StopIteration):
        texto = None
    if not isinstance(texto, str):
        raise ErrorLLM("El LLM devolvió una respuesta con una forma inesperada.")
    return _json(texto)


@dataclass
class ClienteOllama:
    url: str
    modelo: str
    http: httpx.Client = field(repr=False)
    externo: bool = False

    @property
    def nombre(self) -> str:
        return f"ollama/{self.modelo}"

    def _enviar(
        self, sistema: _Preparado, usuario: _Preparado, esquema: dict, contexto: int, limite: float
    ) -> dict:
        _exigir_preparados(sistema, usuario)
        r = _post(
            self.http,
            f"{self.url}/api/chat",
            {
                "model": self.modelo,
                "stream": False,
                "format": esquema,
                "keep_alive": "5m",
                "options": {
                    "temperature": 0,
                    "seed": SEMILLA,
                    "num_ctx": contexto,
                },  # tokens de contexto
                "messages": [
                    {"role": "system", "content": sistema.texto},
                    {"role": "user", "content": usuario.texto},
                ],
            },
            limite,
        )
        r.raise_for_status()
        return _extraer(r, lambda d: d["message"]["content"])


@dataclass
class ClienteOpenAI:
    url: str = field(repr=False)  # un servidor compatible puede llevar credenciales en la URL
    modelo: str
    clave: str = field(repr=False)
    http: httpx.Client = field(repr=False)
    externo: bool = True

    @property
    def nombre(self) -> str:
        return f"openai/{self.modelo}"

    def _enviar(
        self, sistema: _Preparado, usuario: _Preparado, esquema: dict, contexto: int, limite: float
    ) -> dict:
        _exigir_preparados(sistema, usuario)
        instrucciones = (
            f"Responde solo con JSON que cumpla: {json.dumps(esquema, ensure_ascii=False)}"
        )
        r = _post_con_reintento(
            self.http,
            f"{self.url}/chat/completions",
            {"Authorization": f"Bearer {self.clave}"},
            {
                "model": self.modelo,
                "temperature": 0,
                "seed": SEMILLA,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": f"{sistema.texto}\n{instrucciones}"},
                    {"role": "user", "content": usuario.texto},
                ],
            },
            limite,
        )
        return _extraer(r, lambda d: d["choices"][0]["message"]["content"])


@dataclass
class ClienteAnthropic:
    modelo: str
    clave: str = field(repr=False)
    http: httpx.Client = field(repr=False)
    url: str = ANTHROPIC_URL
    externo: bool = True

    @property
    def nombre(self) -> str:
        return f"anthropic/{self.modelo}"

    def _enviar(
        self, sistema: _Preparado, usuario: _Preparado, esquema: dict, contexto: int, limite: float
    ) -> dict:
        _exigir_preparados(sistema, usuario)
        instrucciones = (
            "Responde solo con un objeto JSON que cumpla este esquema: "
            f"{json.dumps(esquema, ensure_ascii=False)}"
        )
        r = _post_con_reintento(
            self.http,
            f"{self.url}/messages",
            {"x-api-key": self.clave, "anthropic-version": ANTHROPIC_VERSION},
            {
                "model": self.modelo,
                "max_tokens": 1024,
                "temperature": 0,
                "system": sistema.texto,
                "messages": [{"role": "user", "content": f"{usuario.texto}\n\n{instrucciones}"}],
            },
            limite,
        )
        return _extraer(
            r, lambda d: next(b["text"] for b in d["content"] if b.get("type") == "text")
        )


def _recortar(texto: str, maximo: int) -> str:
    """Corta en el último espacio antes del máximo (no parte un dato a la mitad si se puede)."""
    if len(texto) <= maximo:
        return texto
    corte = texto[:maximo]
    espacio = max(corte.rfind(" "), corte.rfind("\n"))
    return corte[:espacio] if espacio >= maximo // 2 else corte


@dataclass
class ClienteSeguro:
    """Envuelve un adaptador. El guardián usa siempre los secretos del proceso (os.environ)
    además de los de `entorno`: pasar {} no lo desactiva."""

    interno: _Adaptador
    entorno: Mapping[str, str] = field(default_factory=dict, repr=False)
    redactadas: int = field(default=0)
    tiempo_max: float | None = None  # None: LLM_TIEMPO_MAX_SEGUNDOS o TIEMPO_MAX
    digest: str | None = None  # digest del modelo de Ollama (Modo.digest); None con una API

    def __post_init__(self) -> None:
        self.entorno = {**os.environ, **self.entorno}
        if self.tiempo_max is None:
            valor = self.entorno.get("LLM_TIEMPO_MAX_SEGUNDOS") or TIEMPO_MAX
            try:
                self.tiempo_max = float(valor)
            except ValueError:
                raise ValueError(
                    "LLM_TIEMPO_MAX_SEGUNDOS debe ser un número de segundos."
                ) from None
        if not self.tiempo_max > 0:
            raise ValueError("El tiempo máximo del LLM debe ser positivo.")

    @property
    def nombre(self) -> str:
        return self.interno.nombre

    @property
    def version(self) -> str:
        """Versión para la ficha del modelo: el nombre y, con Ollama, el inicio del digest (la
        etiqueta del modelo puede moverse)."""
        return f"{self.nombre}@{self.digest[:12]}" if self.digest else self.nombre

    @property
    def externo(self) -> bool:
        return self.interno.externo

    def _preparar(self, texto: str, maximo: int) -> _Preparado:
        # Guardián completo (exacto, sin mayúsculas ni espacios, cadenas de conexión) sobre el
        # original hasta más allá del corte: un secreto que cruza el corte no sale ni en parte.
        # El resto del texto no se envía; aun así se busca en él el secreto exacto (lineal).
        comprobar_sin_secretos(texto[: maximo + VENTANA_CORTE], self.entorno)
        if enmascarar(texto, self.entorno) != texto:
            comprobar_sin_secretos(texto, self.entorno)  # lanza FugaDeDatos
        # preparar_para_llm vuelve a pasar el guardián al recorte y al texto redactado.
        preparado = preparar_para_llm(_recortar(texto, maximo), self.entorno)
        self.redactadas += preparado.total
        return _Preparado(preparado.texto, _TESTIGO)

    def completar_json(
        self,
        sistema: str,
        usuario: str,
        esquema: dict,
        contexto: int = 2048,
        tiempo_max: float | None = None,
    ) -> dict:
        antes = self.redactadas
        try:
            comprobar_sin_secretos(json.dumps(esquema, ensure_ascii=False), self.entorno)
            s, u = self._preparar(sistema, MAX_SISTEMA), self._preparar(usuario, MAX_USUARIO)
        except FugaDeDatos:
            self.redactadas = antes  # no se envió nada
            raise
        segundos = min(tiempo_max, self.tiempo_max) if tiempo_max is not None else self.tiempo_max
        limite = time.monotonic() + segundos
        # La petición va en un hilo: la espera tiene un límite total y duro. Si se agota, el
        # hilo acaba solo (sus tiempos de httpx no pasan del límite) y no se espera por él.
        hilos = ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm")
        mensaje = None
        try:
            return hilos.submit(self.interno._enviar, s, u, esquema, contexto, limite).result(
                timeout=max(0.0, limite - time.monotonic())
            )
        except ErrorLLM:
            raise
        except TiempoAgotado:
            mensaje = f"{self.interno.nombre}: superó el tiempo máximo de {segundos:g} s."
        except httpx.HTTPError as exc:
            # Solo el tipo y el mensaje, enmascarados; ni la causa ni el contexto (la petición
            # lleva la clave en las cabeceras).
            mensaje = (
                f"{self.interno.nombre}: {enmascarar(f'{type(exc).__name__}: {exc}', self.entorno)}"
            )
        finally:
            hilos.shutdown(wait=False, cancel_futures=True)
        raise ErrorLLM(mensaje) from None


def crear_cliente(
    modo: Modo, entorno: Mapping[str, str] = os.environ, http: httpx.Client | None = None
) -> ClienteSeguro | None:
    if not modo.con_llm:
        return None
    if modo.externo and (entorno.get("LLM_PROVIDER") or "").strip().lower() != modo.proveedor:
        raise ValueError(
            f"La API externa ({modo.proveedor}) solo se usa con "
            f"LLM_PROVIDER={modo.proveedor} fijado expresamente."
        )
    http = http or httpx.Client()
    if modo.proveedor == "ollama":
        interno: _Adaptador = ClienteOllama(
            (entorno.get("OLLAMA_URL") or OLLAMA_URL).rstrip("/"), modo.modelo, http
        )
    elif modo.proveedor == "openai":
        interno = ClienteOpenAI(
            (entorno.get("LLM_API_URL") or OPENAI_URL).rstrip("/"),
            modo.modelo,
            entorno["LLM_API_KEY"],
            http,
        )
    else:
        interno = ClienteAnthropic(modo.modelo, entorno["LLM_API_KEY"], http)
    return ClienteSeguro(interno, {**os.environ, **entorno}, digest=modo.digest)
