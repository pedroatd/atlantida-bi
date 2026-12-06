"""Orquestación de Atlántida Hoteles con Dagster: envuelve las cargas (atlantida_el) y el almacén
(dbt) como assets con linaje, comprueba la calidad de las cargas y las planifica. Cada capa
posterior añade lo suyo en definiciones.py."""

import os

# Perfil lite sin red: Dagster no envía telemetría, se use como se use el paquete.
os.environ.setdefault("DAGSTER_DISABLE_TELEMETRY", "1")

__version__ = "0.1.0"
