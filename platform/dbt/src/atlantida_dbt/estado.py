"""Manifests de dbt fuera de target/. `dbt parse --target prod` no necesita la base de datos y
fija los nombres de las relaciones de prod (con la DWH_DB del entorno en que se ejecuta)."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from .ejecutar import dbt
from .rutas import estado_prod, manifest_codigo

# I2: en una máquina cargada, `dbt parse` puede dejar modelos sin dependencias (depends_on vacío
# o con menos nodos de los que el modelo cita). Un manifest así rompe el linaje de Dagster, la
# huella del libro y state:modified, así que se valida y, si sale incompleto, se repite.
RE_DEPENDENCIA: re.Pattern[str] = re.compile(
    r"\b(?:ref|source)\s*\(\s*(['\"])(?:\\.|(?!\1).)*\1|(['\"])(?:\\.|(?!\2).)*\2", re.DOTALL
)
# Un ref o un source dentro de un comentario Jinja no es una dependencia. Limitación conocida: una
# macro que envuelve ref no casa con RE_DEPENDENCIA (falso negativo si dbt no da tampoco refs).
_RE_COMENTARIO_JINJA = re.compile(r"\{#.*?#\}", re.DOTALL)
_RE_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
INTENTOS_PARSE: int = 3
PAUSA_REINTENTO: float = 2.0  # segundos entre dos intentos (que la carga de la máquina baje)
_TIPOS_CON_DEPENDENCIAS = ("model", "snapshot")
_NOMBRES_MAXIMOS = 3  # nombres de modelo que se citan en un aviso o un fallo


class ManifestIncompleto(RuntimeError):
    """dbt parse dejó modelos sin sus dependencias en todos los intentos. El mensaje no dice qué
    orden repetir: lo añade cada llamador (en la imagen, make up)."""

    def __init__(self, modelos: list[str], intentos: int = INTENTOS_PARSE) -> None:
        self.modelos = modelos
        self.intentos = intentos
        super().__init__(f"dbt parse dejó {_modelos(modelos)} tras {intentos} intentos")


def _modelos(modelos: list[str]) -> str:
    """«N modelos sin dependencias (a, b, c)» («1 modelo» en singular), con como mucho tres
    nombres."""
    citados = ", ".join(modelos[:_NOMBRES_MAXIMOS])
    return f"{len(modelos)} modelo{'' if len(modelos) == 1 else 's'} sin dependencias ({citados})"


def dependencias_ausentes(manifest: dict) -> list[str]:
    """Los unique_id (ordenados) de los modelos y snapshots incompletos (R2): depends_on vacío
    aunque el código cite ref o source (o el manifest le dé refs o sources), o con menos nodos
    que refs distintos más sources distintos (pérdida parcial). Los refs se distinguen por nombre
    y versión, no por paquete (ref('x') y ref('atlantida', 'x') son el mismo nodo), y del código
    solo cuentan las llamadas de Jinja (_cita_dependencia)."""
    ausentes = []
    for uid, nodo in manifest.get("nodes", {}).items():
        if nodo.get("resource_type") not in _TIPOS_CON_DEPENDENCIAS:
            continue
        nodos = set(nodo.get("depends_on", {}).get("nodes") or [])
        refs = {_clave_ref(r) for r in nodo.get("refs") or []}
        fuentes = {tuple(s) for s in nodo.get("sources") or []}
        cita = bool(refs or fuentes or _cita_dependencia(nodo.get("raw_code") or ""))
        if (not nodos and cita) or len(nodos) < len(refs) + len(fuentes):
            ausentes.append(uid)
    return sorted(ausentes)


def _cita_dependencia(codigo: str) -> bool:
    """¿Llama el código a ref o source desde Jinja ({{ … }} o {% … %}, sin comentarios Jinja)?
    Un ref o un source dentro de un literal (el texto de hueco("…")) o fuera de Jinja no cuenta:
    RE_DEPENDENCIA casa la llamada con su primer argumento (grupo 1) o un literal entero."""
    for bloque in _RE_JINJA.findall(_RE_COMENTARIO_JINJA.sub("", codigo)):
        if any(m.group(1) for m in RE_DEPENDENCIA.finditer(bloque)):
            return True
    return False


def _clave_ref(ref) -> str:
    """(name, version) de un ref del manifest (un dict; en manifests antiguos, una lista)."""
    if isinstance(ref, dict):
        return json.dumps([ref.get("name"), ref.get("version")])
    return json.dumps(list(ref)[-1:])


def _nombres(manifest: dict, ausentes: list[str]) -> list[str]:
    nodos = manifest.get("nodes", {})
    return [nodos.get(u, {}).get("name") or u.split(".")[-1] for u in ausentes]


def _leer(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


def parsear(
    destino_dbt: str,
    carpeta: Path,
    entorno: Mapping[str, str] | None = None,
    intentos: int = INTENTOS_PARSE,
    completo_al_final: bool = False,
) -> Path:
    """dbt parse en carpeta, validado: si el manifest sale incompleto, lo repite (hasta intentos
    veces, siempre sin partial parse, con PAUSA_REINTENTO segundos entre dos) y, si ninguno sale
    completo, lanza ManifestIncompleto. Con completo_al_final, el último intento usa el analizador
    completo (--no-static-parser); nunca para el estado de prod (ver abajo)."""
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "manifest.json"
    modelos: list[str] = []
    for intento in range(1, intentos + 1):
        # Por omisión, sin --no-static-parser (medido: 60 parses en tandas de 4 en
        # paralelo dieron 4 incompletos sin la opción y 0 con ella, con el mismo tiempo medio).
        # No se adopta siempre: el analizador completo escribe otro unrendered_config que el
        # estático de dbt build y ls (p. ej. indexes como texto), y state:modified marcaría
        # modelos sin cambios frente a un estado de prod hecho con parse. Solo como último recurso
        # donde nadie compara el unrendered_config (el manifest de la imagen y el del Libro).
        opciones = ["--no-static-parser"] if completo_al_final and intento == intentos else []
        dbt(
            [
                "parse",
                "--target",
                destino_dbt,
                "--target-path",
                str(carpeta),
                "--no-partial-parse",
                *opciones,
            ],
            entorno={**(entorno or {}), "DBT_TARGET": destino_dbt},
        )
        manifest = _leer(ruta)
        ausentes = dependencias_ausentes(manifest)
        if not ausentes:
            return ruta
        modelos = _nombres(manifest, ausentes)
        if intento < intentos:
            print(
                f"AVISO dbt parse: {_modelos(modelos).replace(' (', ' (p. ej. ', 1)}; se repite "
                f"(intento {intento + 1} de {intentos})",
                file=sys.stderr,
            )
            time.sleep(PAUSA_REINTENTO)
    raise ManifestIncompleto(modelos, intentos)


def generar_manifest_codigo(carpeta: Path | None = None) -> Path:
    destino = carpeta or manifest_codigo()
    with tempfile.TemporaryDirectory(prefix="dbt-codigo-") as t:
        manifest = parsear("prod", Path(t), completo_al_final=True)
        destino.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, destino / "manifest.json")
    return destino / "manifest.json"


ARTEFACTOS = ("manifest.json", "run_results.json")


def guardar_estado_prod(
    target: Path, destino: Path | None = None, ausentes: list[str] | None = None
) -> Path | None:
    """Copia el manifest (y los resultados) de una ejecución correcta en prod al estado de prod.
    Cada fichero se escribe aparte y se renombra: quien lo lea nunca ve uno a medias. Es lo que
    compara state:modified en dev: el código editado frente a lo que de verdad se construyó.
    También se guarda tras una construcción parcial (--select): el manifest es el del proyecto
    entero, así que un modelo editado y aún sin construir deja de contar como modificado; para
    una comparación completa, construye prod entero. Es el compromiso asumido.

    Con `ausentes` (una lista), la llena con los unique_id de los modelos sin dependencias del
    manifest guardado (R-F5: así Dagster lo dice en su registro); el AVISO va a stderr igual."""
    if not (target / "manifest.json").is_file():
        return None
    encontrados = _avisar_si_incompleto(target / "manifest.json")
    if ausentes is not None:
        ausentes.extend(encontrados)
    destino = destino or estado_prod()
    destino.mkdir(parents=True, exist_ok=True)
    for nombre in ARTEFACTOS:
        if (target / nombre).is_file():
            temporal = destino / f".{nombre}.nuevo"
            shutil.copyfile(target / nombre, temporal)
            temporal.replace(destino / nombre)
        else:  # sin resultados nuevos, los viejos no casarían con el manifest nuevo
            (destino / nombre).unlink(missing_ok=True)
    return destino / "manifest.json"


def _avisar_si_incompleto(ruta: Path) -> list[str]:
    """F10: el estado de prod es el de una construcción que sí terminó, así que se guarda igual;
    solo se avisa de que state:modified y --defer lo leerán incompleto. Devuelve los unique_id
    de los modelos sin dependencias."""
    try:
        manifest = _leer(ruta)
    except (OSError, ValueError):
        return []
    if ausentes := dependencias_ausentes(manifest):
        modelos = _modelos(_nombres(manifest, ausentes))
        print(
            f"AVISO estado prod: el manifest guardado tiene {modelos}; state:modified y --defer "
            "pueden equivocarse hasta que construyas prod de nuevo",
            file=sys.stderr,
        )
    return ausentes


def generar_estado_prod(
    entorno: Mapping[str, str] | None = None,
    destino: Path | None = None,
    forzar: bool = False,
) -> Path | None:
    """Antes de la primera construcción en prod: el estado sale de dbt parse en este entorno (con
    su DWH_DB, para que --defer apunte a la base correcta). Si ya hay un estado (de una
    construcción real) no se toca, salvo con forzar: un parse no sustituye a lo construido."""
    existente = (destino or estado_prod()) / "manifest.json"
    if existente.is_file() and not forzar:
        return existente
    with tempfile.TemporaryDirectory(prefix="dbt-prod-") as t:
        return guardar_estado_prod(parsear("prod", Path(t), entorno).parent, destino)
