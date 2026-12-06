{% macro generate_schema_name(custom_schema_name, node) -%}
    {#- Esquemas de cada capa (L6). Sustituye con esto el contenido de macros/esquemas.sql del
        kit del L4 (dbt admite un solo generate_schema_name). En prod (el destino de siempre),
        cada capa sigue en su esquema fijo: staging, snapshots, marts y meta. En dev, el mismo
        esquema con el prefijo dev_ delante (dev_marts…), para probar un cambio sin tocar lo que
        se usa. En Huerta Común, por ejemplo, fct_riego va a marts en prod y a dev_marts en dev.
        dbt llama a la macro con cada modelo, en dos casos:
          - si el modelo no tiene +schema propio, custom_schema_name es none y el esquema es el
            del destino (target.schema): staging en prod y dev_staging en dev, que ya lleva dev_;
          - si lo tiene (marts, meta), custom_schema_name es ese nombre, el mismo en los dos
            destinos: es el que necesita dev_ delante en dev.
        COMPLETA: si el destino es dev (target.name), antepón «dev_» al esquema; si no, déjalo
        igual. Cuidado con no anteponerlo dos veces (el schema de dev en profiles.yml ya lo
        lleva). -#}
    {%- set esquema = (custom_schema_name or target.schema) | trim -%}
    {{ esquema }}
{%- endmacro %}
