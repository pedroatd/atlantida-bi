"""Cómo el grafo de dbt se convierte en assets de Dagster (dagster-dbt): un asset por modelo,
semilla y snapshot, con las fuentes raw como dependencias (el linaje). El traductor decide el grupo,
el propietario y las etiquetas de cada asset; las claves son las de dagster-dbt por omisión
([esquema de su config, nombre] en los modelos, porque en Atlántida todos fijan +schema, y
[fuente, tabla] en las fuentes).

- Grupo = la capa del DWH: el esquema de su config (o el del nodo), como staging o marts_kpi.
- Propietario = el de esa capa en contratos/gobierno.yml (team:<actor>).
- Etiqueta «capa», además de las que pone dagster-dbt."""

from collections.abc import Mapping
from typing import Any

from dagster_dbt import DagsterDbtTranslator, DagsterDbtTranslatorSettings

from .contratos import cargar_gobierno


def _capa(props: Mapping[str, Any]) -> str:
    return (props.get("config") or {}).get("schema") or props["schema"]


class TraductorAtlantida(DagsterDbtTranslator):
    """Grupo = capa del DWH (staging, marts_kpi…); propietario = el de la capa en gobierno.yml.
    Los settings (por ejemplo, las pruebas de dbt como checks) los pasa quien lo construye."""

    def __init__(self, settings: DagsterDbtTranslatorSettings | None = None) -> None:
        super().__init__(settings)
        self._gobierno = cargar_gobierno()

    def get_group_name(self, dbt_resource_props: Mapping[str, Any]) -> str | None:
        return _capa(dbt_resource_props)

    def get_owners(self, dbt_resource_props: Mapping[str, Any]) -> list[str] | None:
        g = self._gobierno.get(_capa(dbt_resource_props))
        return [f"team:{g.propietario}"] if g else None

    def get_tags(self, dbt_resource_props: Mapping[str, Any]) -> Mapping[str, str]:
        return {**super().get_tags(dbt_resource_props), "capa": _capa(dbt_resource_props)}
