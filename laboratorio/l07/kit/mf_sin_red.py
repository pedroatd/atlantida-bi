"""`mf` (MetricFlow) sin la comprobación de versión en PyPI.

El CLI de MetricFlow pregunta a pypi.org en cada orden si hay una versión nueva
(update_checker) y no tiene ninguna opción para desactivarlo. Este envoltorio anula esa
comprobación y después ejecuta el CLI de MetricFlow con los mismos argumentos: python
mf_sin_red.py query --metrics … (make consultar y make comprobar lo usan así)."""

from __future__ import annotations

import sys


def _sin_comprobar(*_a, **_k):
    return None  # «no hay versión nueva»: lo mismo que devuelve sin red


def sin_red() -> None:
    """Anula la consulta a PyPI de update_checker."""
    import update_checker

    update_checker.UpdateChecker.check = _sin_comprobar


def main(argv: list[str] | None = None) -> None:
    sin_red()
    from dbt_metricflow.cli.main import cli

    cli.main(args=sys.argv[1:] if argv is None else argv, prog_name="mf")


if __name__ == "__main__":
    main()
