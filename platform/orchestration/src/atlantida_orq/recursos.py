"""Recursos de los assets. La configuración de las cargas y las conexiones salen del entorno del
contenedor dagster-codigo (platform/.env vía Compose) la primera vez que se usan, no al importar:
el código carga aunque falte una variable y el fallo aparece en la corrida, con su mensaje."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

import dagster as dg
import httpx
from atlantida_el.cerrojo import PipelineEnCurso
from atlantida_el.config import ConfigEL
from atlantida_el.errores import (
    ApiNoDisponible,
    CambioDeOrigen,
    DwhSinMigrar,
    ErrorDeCarga,
    PmsNoSembrado,
    ReinicioNecesario,
    TokenNoValido,
)
from atlantida_el.secretos import enmascarar

from .conexiones import url_dwh_como

# Errores que dicen qué hacer: reintentarlos no los arregla (SalCambiada es ReinicioNecesario;
# HistoricoIncompleto se añade en es_definitivo(): importarlo aquí cargaría dlt al importar el
# código; un JSONDecodeError, aunque es un ValueError, se reintenta).
ERRORES_DEFINITIVOS = (
    CambioDeOrigen,
    ReinicioNecesario,
    DwhSinMigrar,
    PipelineEnCurso,
    PmsNoSembrado,
    TokenNoValido,
    ValueError,
)
# Un 4xx de una API (en el texto del ErrorDeCarga de la carga): la petición está mal y repetirla
# no la arregla, salvo 408 (tiempo agotado) y 429 (demasiadas peticiones), que son pasajeros.
HTTP_4XX = re.compile(r"respondió HTTP (4\d\d)\b")
_4XX_PASAJEROS = {408, 429}
# Con jitter, los reintentos de varios assets que fallan a la vez no llegan juntos a la API.
REINTENTOS = dg.RetryPolicy(
    max_retries=2, delay=30, backoff=dg.Backoff.EXPONENTIAL, jitter=dg.Jitter.PLUS_MINUS
)
_CREDENCIALES_EN_URL = re.compile(r"(://[^/\s:@]*):[^/\s@]*@")


def sin_secretos(texto: str, extra: Mapping[str, str] | None = None) -> str:
    """El texto sin los secretos del entorno (claves, tokens, sal), sin los de «extra» y sin la
    clave de cualquier URL con credenciales: es lo único que llega a la corrida de Dagster."""
    texto = enmascarar(texto, {**os.environ, **(extra or {})})
    return _CREDENCIALES_EN_URL.sub(r"\1:***@", texto)


@dataclass
class Cargas:
    config_el: ConfigEL | None = None
    cliente_rs: httpx.Client | None = None
    cliente_api: httpx.Client | None = None
    dormir: Callable[[float], None] = time.sleep
    espera_cerrojo: float = 1800.0
    url_bi_reader: str | None = None
    destino_lakehouse: Path | None = None

    @property
    def config(self) -> ConfigEL:
        if self.config_el is None:
            self.config_el = ConfigEL.desde_entorno()
        return self.config_el

    def secretos(self) -> dict[str, str]:
        """Las claves y el token de la configuración ya leída (pueden no venir del entorno)."""
        if self.config_el is None:
            return {}
        c = self.config_el
        claves = {
            f"{n}_PASSWORD": unquote(urlsplit(u).password or "")
            for n, u in (("PMS", c.url_pms), ("DWH", c.url_dwh))
        }
        todos = {**claves, "SIM_API_TOKEN": c.api_token, "RS_TOKEN": c.rs_token}
        # Sin los vacíos: en sin_secretos taparían el valor del mismo nombre en el entorno.
        return {k: v for k, v in todos.items() if v}

    @property
    def url_lector(self) -> str:
        return self.url_bi_reader or url_dwh_como(
            os.environ.get("BI_READER_USER", "bi_reader"), os.environ.get("BI_READER_PASSWORD", "")
        )

    @property
    def dir_lakehouse(self) -> Path:
        return (
            self.destino_lakehouse
            or Path(os.environ.get("LAKEHOUSE_DIR") or "lakehouse") / "actual"
        )


class OpcionesCarga(dg.Config):
    """En la interfaz (Launchpad): reiniciar=true vuelve a cargar desde cero, como REINICIAR=1."""

    reiniciar: bool = False


def es_definitivo(exc: BaseException) -> bool:
    """Si reintentar no arregla el error. Una respuesta JSON cortada (JSONDecodeError, que es un
    ValueError) y la API del profesor caída (ApiNoDisponible, también con un 4xx de /salud) se
    reintentan; un error de ERRORES_DEFINITIVOS o un 4xx de una API (salvo 408 y 429), no."""
    from atlantida_dbt.orquestacion import HistoricoIncompleto

    if isinstance(exc, json.JSONDecodeError | ApiNoDisponible):
        return False
    if isinstance(exc, (*ERRORES_DEFINITIVOS, HistoricoIncompleto)):
        return True
    if isinstance(exc, ErrorDeCarga):
        m = HTTP_4XX.search(str(exc))
        return m is not None and int(m[1]) not in _4XX_PASAJEROS
    if isinstance(exc, httpx.HTTPStatusError):
        codigo = exc.response.status_code
        return 400 <= codigo < 500 and codigo not in _4XX_PASAJEROS
    return False


def fallo(exc: Exception, secretos: Mapping[str, str] | None = None) -> dg.Failure:
    """El error de la carga como fallo de Dagster: el mensaje (sin secretos) dice qué hacer, y
    los definitivos no se reintentan (los pasajeros, como un servicio que no responde, sí)."""
    return dg.Failure(
        description=sin_secretos(str(exc), secretos),
        allow_retries=not es_definitivo(exc),
        metadata={"tipo": type(exc).__name__},
    )
