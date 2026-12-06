"""La interfaz de Dagster por su API GraphQL, la misma que usa la web: lanzar un job (como el
botón «Materialize all»), esperar a que termine y comprobar que el código está cargado. Lo usan
make orquestar y la prueba de humo. La corrida pasa por la cola y el daemon, como desde la web,
así que respeta el límite de una corrida a la vez y no comparte memoria con el servidor."""

from __future__ import annotations

import os
import time
from collections.abc import Callable

import httpx
from atlantida_el.secretos import enmascarar

UBICACION = "atlantida"
REPOSITORIO = "__repository__"
TERMINALES = {"SUCCESS", "FAILURE", "CANCELED"}

AVISOS = {
    "QUEUED": "En la cola: esperando turno (solo corre un job a la vez).",
    "NOT_STARTED": "En la cola: esperando turno (solo corre un job a la vez).",
    "STARTING": "En marcha: arrancando la corrida.",
    "STARTED": "En marcha: la corrida se está ejecutando.",
    "CANCELING": "Cancelando: se está cancelando la corrida.",
    "SUCCESS": "Terminada con éxito.",
    "FAILURE": "Terminada con fallo: la corrida falló (mira el detalle en la interfaz de Dagster).",
    "CANCELED": "Cancelada: la corrida se canceló antes de terminar.",
}

LANZAR = """
mutation Lanzar($p: ExecutionParams!) {
  launchRun(executionParams: $p) {
    __typename
    ... on LaunchRunSuccess { run { runId } }
    ... on PythonError { message }
    ... on RunConfigValidationInvalid { errors { message } }
    ... on PipelineNotFoundError { message }
    ... on InvalidSubsetError { message }
  }
}"""
ESTADO = """
query Estado($id: ID!) {
  runOrError(runId: $id) {
    __typename
    ... on Run { status }
    ... on RunNotFoundError { message }
    ... on PythonError { message }
  }
}"""
SALUD = """
query {
  workspaceOrError {
    __typename
    ... on PythonError { message }
    ... on Workspace {
      locationEntries {
        name
        locationOrLoadError {
          __typename
          ... on PythonError { message }
          ... on RepositoryLocation { repositories { name assetNodes { id } } }
        }
      }
    }
  }
}"""
EJECUCIONES = """
query Ejecuciones($f: RunsFilter) {
  runsOrError(filter: $f, limit: 1) {
    __typename
    ... on Runs { results { runId status } }
    ... on PythonError { message }
  }
}"""

AUTOMATIZACION = """
query Automatizacion($r: RepositorySelector!) {
  sensorsOrError(repositorySelector: $r) {
    __typename
    ... on Sensors { results { name sensorState { status } } }
    ... on PythonError { message }
    ... on RepositoryNotFoundError { message }
  }
  schedulesOrError(repositorySelector: $r) {
    __typename
    ... on Schedules { results { name scheduleState { status } } }
    ... on PythonError { message }
    ... on RepositoryNotFoundError { message }
  }
}"""


class ErrorDeDagster(RuntimeError):
    """La interfaz de Dagster respondió con un error o no respondió."""


class ErrorTransitorio(ErrorDeDagster):
    """Fallo de red o 5xx: puede desaparecer solo (p. ej. se reinicia dagster-web)."""


def _seguro(texto: str) -> str:
    return enmascarar(texto, os.environ)


def _gql(
    url: str, consulta: str, variables: dict | None = None, cliente: httpx.Client | None = None
) -> dict:
    """Con un cliente dado por quien llama, el tiempo máximo de la petición es el de ese cliente."""
    if cliente is None:
        with httpx.Client(timeout=30) as propio:
            return _gql(url, consulta, variables, propio)
    try:
        r = cliente.post(
            f"{url.rstrip('/')}/graphql", json={"query": consulta, "variables": variables or {}}
        )
        r.raise_for_status()
    except httpx.TransportError as exc:
        raise ErrorTransitorio(
            _seguro(
                f"La interfaz de Dagster ({url}) no responde ({type(exc).__name__}). "
                "¿Has ejecutado make up?"
            )
        ) from None
    except httpx.HTTPStatusError as exc:
        codigo = exc.response.status_code
        cuerpo = _seguro(exc.response.text[:300])
        clase = ErrorTransitorio if codigo >= 500 else ErrorDeDagster
        raise clase(
            f"La interfaz de Dagster ({url}) respondió con el código {codigo}: {cuerpo}"
        ) from None
    try:
        datos = r.json()
    except ValueError:
        raise ErrorDeDagster(
            f"La interfaz de Dagster ({url}) no devolvió una respuesta GraphQL válida."
        ) from None
    if datos.get("errors"):
        raise ErrorDeDagster(_seguro("; ".join(e["message"] for e in datos["errors"])))
    if not datos.get("data"):
        raise ErrorDeDagster(f"La interfaz de Dagster ({url}) devolvió una respuesta vacía.")
    return datos["data"]


def lanzar(url: str, job: str, cliente: httpx.Client | None = None) -> str:
    p = {
        "selector": {
            "repositoryLocationName": UBICACION,
            "repositoryName": REPOSITORIO,
            "jobName": job,
        },
        "runConfigData": {},
    }
    r = _gql(url, LANZAR, {"p": p}, cliente)["launchRun"]
    if r["__typename"] != "LaunchRunSuccess":
        detalle = (
            r.get("message")
            or "; ".join(e["message"] for e in r.get("errors", []))
            or r["__typename"]
        )
        raise ErrorDeDagster(_seguro(f"Dagster no lanzó {job}: {detalle}"))
    return r["run"]["runId"]


def esperar(
    url: str,
    run_id: str,
    cliente: httpx.Client | None = None,
    espera_max: float = 3600.0,
    intervalo: float = 5.0,
    dormir: Callable[[float], None] = time.sleep,
    avisar: Callable[[str], None] | None = None,
    intervalo_max: float = 10.0,
    reintentos_red: int = 5,
) -> str:
    """Espera a que la corrida termine; `avisar` recibe un mensaje en español en cada cambio.
    El intervalo crece x1,5 hasta `intervalo_max`; un fallo de red o 5xx se reintenta hasta
    `reintentos_red` veces seguidas antes de rendirse (la corrida sigue viva en Dagster)."""
    inicio = time.monotonic()
    previo = None
    fallos = 0
    while True:
        try:
            r = _gql(url, ESTADO, {"id": run_id}, cliente)["runOrError"]
            fallos = 0
        except ErrorTransitorio as exc:
            fallos += 1
            if fallos > reintentos_red:
                raise ErrorDeDagster(
                    f"{exc} Tras {reintentos_red} reintentos dejo de esperar; la corrida {run_id} "
                    "puede seguir en marcha: mira la interfaz de Dagster."
                ) from None
            if avisar:
                avisar(f"La interfaz no responde; reintento {fallos} de {reintentos_red}.")
            r = None
        if r is not None:
            if r["__typename"] != "Run":
                raise ErrorDeDagster(_seguro(r.get("message", r["__typename"])))
            estado = r["status"]
            aviso = AVISOS.get(estado, f"Estado de la corrida: {estado}.")
            if avisar and aviso != previo:
                avisar(aviso)
            previo = aviso
            if estado in TERMINALES:
                return estado
        if time.monotonic() - inicio > espera_max:
            raise ErrorDeDagster(
                f"Se agotó la espera de {espera_max / 60:.0f} min; la corrida {run_id} sigue "
                "en la cola o en marcha: mira la interfaz de Dagster."
            )
        dormir(intervalo)
        intervalo = min(intervalo * 1.5, intervalo_max)


def salud(url: str, cliente: httpx.Client | None = None) -> int:
    w = _gql(url, SALUD, None, cliente)["workspaceOrError"]
    if w["__typename"] != "Workspace":
        raise ErrorDeDagster(_seguro(w.get("message", w["__typename"])))
    if not w["locationEntries"]:
        raise ErrorDeDagster("Dagster no tiene ningún código cargado (0 ubicaciones).")
    total = 0
    for entrada in w["locationEntries"]:
        loc = entrada["locationOrLoadError"]
        if not loc or loc["__typename"] != "RepositoryLocation":
            motivo = (loc or {}).get("message", "aún no ha cargado")
            raise ErrorDeDagster(
                _seguro(f"El código «{entrada['name']}» no está cargado: {motivo}")
            )
        total += sum(len(r["assetNodes"]) for r in loc["repositories"])
    return total


def ultima_ejecucion(url: str, job: str, cliente: httpx.Client | None = None) -> str | None:
    r = _gql(url, EJECUCIONES, {"f": {"pipelineName": job}}, cliente)["runsOrError"]
    resultados = r.get("results") or []
    return resultados[0]["status"] if resultados else None


def automatizacion(url: str, cliente: httpx.Client | None = None) -> dict[str, str]:
    """Estado (RUNNING/STOPPED) de cada sensor y planificación en la ubicación del workspace, la
    que leen la web y el daemon: si algo se activó en otra ubicación, aquí sigue detenido."""
    r = {"repositoryLocationName": UBICACION, "repositoryName": REPOSITORIO}
    datos = _gql(url, AUTOMATIZACION, {"r": r}, cliente)
    estado: dict[str, str] = {}
    for campo, tipo, clave in (
        ("sensorsOrError", "Sensors", "sensorState"),
        ("schedulesOrError", "Schedules", "scheduleState"),
    ):
        d = datos[campo]
        if d["__typename"] != tipo:
            raise ErrorDeDagster(_seguro(d.get("message", d["__typename"])))
        estado |= {x["name"]: x[clave]["status"] for x in d["results"]}
    return estado
