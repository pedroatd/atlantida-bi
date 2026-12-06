"""`mf` (MetricFlow) sin la comprobación de versión en PyPI.

El CLI de MetricFlow pregunta a pypi.org en cada orden si hay una versión nueva
(update_checker), y no tiene ninguna opción para desactivarlo. La plataforma no usa la red en
ejecución salvo el LLM, así que la capa semántica lanza `python -m atlantida_dbt.mf …`, que
anula esa comprobación y después ejecuta el CLI de MetricFlow con los mismos argumentos.

MetricFlow lee además siempre `<proyecto>/target/semantic_manifest.json`, sin opción para otro
sitio: aquí lee el del `DBT_TARGET_PATH` del proceso (`atlantida_dbt.rutas.ruta_target`), el
mismo en el que escribe `dbt parse`, para que dos procesos no se pisen el fichero."""

import sys
from pathlib import Path


def _sin_comprobar(*_a, **_k):
    return None  # «no hay versión nueva»: lo mismo que devuelve sin red


def manifest_del_target(project_root: Path):
    """Sustituye a `dbtArtifacts.build_semantic_manifest_from_dbt_project_root`: el mismo
    análisis, con el semantic_manifest.json de `ruta_target()` (por omisión, el del proyecto)."""
    from dbt_metricflow.cli.cli_errors import LoadSemanticManifestException
    from dbt_metricflow.cli.dbt_connectors import dbt_config_accessor

    from .rutas import ruta_target

    del project_root  # ruta_target ya resuelve un DBT_TARGET_PATH relativo contra el proyecto
    ruta = (ruta_target() / "semantic_manifest.json").resolve()
    if not ruta.is_file():
        raise LoadSemanticManifestException(
            f"no existe {ruta}: ejecuta dbt parse con el mismo DBT_TARGET_PATH"
        )
    return dbt_config_accessor.parse_manifest_from_dbt_generated_manifest(
        manifest_json_string=ruta.read_text(encoding="utf-8")
    )


def main(argv: list[str] | None = None) -> None:
    import update_checker
    from dbt_metricflow.cli.dbt_connectors.dbt_config_accessor import dbtArtifacts

    update_checker.UpdateChecker.check = _sin_comprobar
    dbtArtifacts.build_semantic_manifest_from_dbt_project_root = staticmethod(manifest_del_target)
    from dbt_metricflow.cli.main import cli

    cli.main(args=sys.argv[1:] if argv is None else argv, prog_name="mf")


if __name__ == "__main__":
    main()
