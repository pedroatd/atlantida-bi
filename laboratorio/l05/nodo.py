"""Imprime un nodo del manifest de dbt de la imagen (make -C platform l5-nodo NODO=…): el
diccionario que el traductor recibe como dbt_resource_props, para ver qué campos tiene.

NODO es el nombre de un modelo, semilla o snapshot (stg_pms__reservas) o su unique_id
(model.atlantida.stg_pms__reservas); también en la variable L5_NODO. Sin el SQL del nodo
(raw_code), que es largo y no hace falta para el traductor.

Uso: python nodo.py [NODO]"""

from __future__ import annotations

import json
import os
import sys


def buscar(nodos: dict, nombre: str) -> dict | None:
    if nombre in nodos:
        return nodos[nombre]
    return next((n for n in nodos.values() if n.get("name") == nombre), None)


def main(argv: list[str] | None = None) -> int:
    from atlantida_orq.conexiones import ruta_manifest

    args = sys.argv[1:] if argv is None else argv
    nombre = (args[0] if args else os.environ.get("L5_NODO", "")) or "stg_pms__reservas"
    nodos = json.loads(ruta_manifest().read_text(encoding="utf-8"))["nodes"]
    nodo = buscar(nodos, nombre)
    if nodo is None:
        print(f"No hay ningún nodo «{nombre}» en el manifest (prueba con stg_pms__reservas).")
        return 1
    print(json.dumps({k: v for k, v in nodo.items() if k != "raw_code"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
