"""Conexiones del cierre del ciclo, cada una con su rol (contratos C4 y del PMS): lee el almacén
con bi_reader, escribe meta con loader y escribe el PMS con pms_reverse. Las claves salen del
entorno (platform/.env vía Compose) cuando se usan, no al importar. Un fallo de conexión se
convierte en SinConexion (la de las cargas: detiene el ciclo, no salta un lote) con las claves
enmascaradas y sin encadenar la excepción original (su traza podría llevar la URL con la clave)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from urllib.parse import quote

import psycopg
from atlantida_el.cerrojo import cerrojo
from atlantida_el.config import url_dwh_como
from atlantida_el.errores import SinConexion, error_de_conexion
from atlantida_el.secretos import enmascarar

from . import practicas
from .errores import SinRolReverse


def url_lector(env: Mapping[str, str] = os.environ) -> str:
    return url_dwh_como(
        env.get("BI_READER_USER", "bi_reader"), env.get("BI_READER_PASSWORD", ""), env
    )


def url_escritor(env: Mapping[str, str] = os.environ) -> str:
    return url_dwh_como(env.get("LOADER_USER", "loader"), env.get("LOADER_PASSWORD", ""), env)


def comprobar_origen(env: Mapping[str, str] = os.environ) -> str:
    """Dónde escribe el reverse ETL según ORIGEN_PMS (lista de permitidos, no de prohibidos): con
    pms (el valor por omisión), en el PMS local; con api (la API del profesor es de solo lectura),
    solo en tu PMS de prácticas, cuyo nombre se valida aquí (PMS_PRACTICAS_DB: nunca PMS_DB).
    Cualquier otro valor se niega. Devuelve el origen."""
    origen = practicas.origen(env)
    if origen == "api":
        practicas.nombre(env)
    return origen


def comprobar_destino(url_pms: str, env: Mapping[str, str] = os.environ) -> None:
    """Antes de leer o escribir el PMS: con ORIGEN_PMS=api, la URL debe ser la de una base de
    prácticas válida (nunca PMS_DB ni otra base), sin conectar."""
    if comprobar_origen(env) == "api":
        practicas.comprobar_url(url_pms, env)


def url_pms(usuario: str, clave: str, base: str, env: Mapping[str, str] = os.environ) -> str:
    host = env.get("PMS_HOST") or "127.0.0.1"
    puerto = env.get("PMS_PORT_INTERNO") or env.get("PMS_PORT") or "5433"
    credenciales = f"{quote(usuario, safe='')}:{quote(clave, safe='')}"
    return f"postgresql://{credenciales}@{host}:{puerto}/{quote(base, safe='')}"


def url_pms_reverse(env: Mapping[str, str] = os.environ) -> str:
    """La URL del rol pms_reverse (pura: no conecta). Con ORIGEN_PMS=pms, la del PMS local
    (PMS_DB); con ORIGEN_PMS=api, la de tu PMS de prácticas (PMS_PRACTICAS_DB, validado), nunca
    PMS_DB. Que exista y lleve su marca lo comprueba la conexión (practicas.conectar_reverse)."""
    origen = comprobar_origen(env)
    usuario, clave = (
        (env.get("PMS_REVERSE_USER") or "").strip(),
        env.get("PMS_REVERSE_PASSWORD") or "",
    )
    if not usuario or not clave:
        raise SinRolReverse(
            "Faltan PMS_REVERSE_USER o PMS_REVERSE_PASSWORD (make up los añade a .env y crea el "
            "rol)."
        )
    base = practicas.nombre(env) if origen == "api" else (env.get("PMS_DB") or "pms")
    return url_pms(usuario, clave, base, env)


_CREDENCIALES_URL = re.compile(r"(://[^:/@\s]*):[^@\s]*@")
_CLAVE_CONNINFO = re.compile(r"(password\s*=\s*)('(?:[^'\\]|\\.)*'|\S+)", re.IGNORECASE)


def _sin_secretos(texto: str, env: Mapping[str, str]) -> str:
    """Enmascara las claves del entorno y, por si la clave no estuviera en él, la parte de
    contraseña de cualquier URL o conninfo que aparezca en el texto."""
    texto = _CREDENCIALES_URL.sub(r"\1:***@", enmascarar(texto, env))
    return _CLAVE_CONNINFO.sub(r"\1***", texto)


def _sin_conexion(destino: str, exc: psycopg.Error, variable_clave: str, env: Mapping[str, str]):
    if not isinstance(exc, psycopg.OperationalError):
        # URL malformada: el detalle de psycopg cita trozos de la URL (a veces la clave, p. ej.
        # «missing "=" after "usuario:clave@host"»), así que no se muestra.
        return SinConexion(
            f"La URL de conexión con {destino} no es válida: revisa el host, el puerto y la base "
            f"en platform/.env (sin espacios). La clave ({variable_clave}) no se muestra."
        )
    error = error_de_conexion(destino, exc, variable_clave)
    return type(error)(_sin_secretos(str(error), env))


def conectar(
    url: str, destino: str, variable_clave: str, env: Mapping[str, str] = os.environ, **opciones
) -> psycopg.Connection:
    """psycopg.connect con un error legible: dice qué servicio y qué variable revisar, enmascara
    las claves del entorno y no encadena la excepción de psycopg."""
    try:
        return psycopg.connect(url, connect_timeout=10, **opciones)
    except psycopg.Error as exc:  # también una URL malformada (ProgrammingError con la URL)
        error = _sin_conexion(destino, exc, variable_clave, env)
    raise error from None


@contextmanager
def cerrojo_almacen(
    url_escritor: str,
    aplicacion: str,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    env: Mapping[str, str] = os.environ,
) -> Iterator[None]:
    """El cerrojo del almacén (atlantida_el.cerrojo) con la URL validada antes: una URL
    malformada no llega a psycopg.connect, cuyo error repetiría la URL con la clave."""
    try:
        psycopg.conninfo.conninfo_to_dict(url_escritor)
    except psycopg.Error as exc:
        error = _sin_conexion("el DWH", exc, "LOADER_PASSWORD", env)
    else:
        error = None
    if error is not None:
        raise error from None
    with cerrojo(
        url_escritor, espera, avisar=avisar, variable_clave="LOADER_PASSWORD", aplicacion=aplicacion
    ):
        yield
