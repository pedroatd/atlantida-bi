"""Pieza 1 del laboratorio L5: cómo el grafo de dbt se convierte en assets de Dagster.

dagster-dbt lee el manifest de dbt y crea un asset por modelo, semilla y snapshot, con las fuentes
raw (raw_pms, raw_ext) como dependencias: el linaje del almacén, desde el PMS hasta los marts
(cap. 11, la arquitectura de referencia por capas, y su linaje en Dagster). Las claves de los
assets son las de dagster-dbt por omisión ([esquema de su config, nombre] en los modelos, porque
en Atlántida todos fijan +schema, y [fuente, tabla] en las fuentes) y no se tocan aquí. El
traductor decide el resto de lo que se ve en la interfaz:

- el grupo de cada asset, que es la capa del DWH (staging, intermediate, marts_kpi…);
- su propietario, el de esa capa en contratos/gobierno.yml, como «team:<actor>»;
- una etiqueta «capa» con la misma capa, además de las que ya pone dagster-dbt.

Mientras un método tenga su marca «COMPLETA», devuelve lo que da DagsterDbtTranslator por omisión:
todo en el grupo «default» y sin propietario. Las definiciones cargan igual y la interfaz funciona;
solo fallan las pruebas de la pieza (make -C platform l5-comprobar PIEZA=traductor). Al completar
un método, borra su marca. dbt_resource_props es el nodo del manifest (un dict) y self._gobierno,
el contenido de gobierno.yml.
"""

from collections.abc import Mapping
from typing import Any

from dagster_dbt import DagsterDbtTranslator, DagsterDbtTranslatorSettings

from .contratos import cargar_gobierno


class TraductorAtlantida(DagsterDbtTranslator):
    """Grupo = capa del DWH (staging, marts_kpi…); propietario = el de la capa en gobierno.yml.
    Los settings (por ejemplo, las pruebas de dbt como checks) los pasa quien lo construye."""

    def __init__(self, settings: DagsterDbtTranslatorSettings | None = None) -> None:
        super().__init__(settings)
        self._gobierno = cargar_gobierno()

    def get_group_name(self, dbt_resource_props: Mapping[str, Any]) -> str | None:
        """El grupo del asset: la capa del DWH a la que pertenece el nodo."""
        # COMPLETA: ¿dónde guarda el nodo su esquema cuando la config lo fija? ¿Y cuando no?
        return super().get_group_name(dbt_resource_props)

    def get_owners(self, dbt_resource_props: Mapping[str, Any]) -> list[str] | None:
        """El propietario del asset: el de su capa en gobierno.yml, como «team:<actor>»; None si
        la capa no está en gobierno.yml."""
        # COMPLETA: ¿qué dice gobierno.yml del propietario de la capa de este nodo?
        return super().get_owners(dbt_resource_props)

    def get_tags(self, dbt_resource_props: Mapping[str, Any]) -> Mapping[str, str]:
        """Las etiquetas de dagster-dbt más «capa»."""
        # COMPLETA: ¿qué etiquetas trae ya el traductor por omisión y cómo se conservan?
        return super().get_tags(dbt_resource_props)
