-- Plantilla del diccionario de datos (L6): una fila por columna de cada mart, con su descripción
-- y su propietario, en el esquema meta. Cópiala a models/meta/ del kit del L4. Sale de lo que
-- declaras en el YAML de tus marts (descriptions y meta.propietario), no de la base: así el
-- diccionario dice lo mismo que la documentación de dbt. En Huerta Común, por ejemplo, la fila
-- de fct_cosecha.kilos dice «kilos recogidos en la parcela ese día» y su propietario.
{#- Un ejemplo resuelto de Jinja sobre graph.nodes, de otro uso: una fila por semilla del
    proyecto, con su descripción (no es el diccionario, que va por columnas de los marts).
    graph solo está lleno al ejecutar (execute); al analizar el proyecto está vacío.

    {% set semillas = [] %}
    {% if execute %}
      {%- for semilla in graph.nodes.values() | selectattr('resource_type', 'equalto', 'seed') -%}
        {%- set texto = (semilla.description or '') | replace("'", "''") -%}
        {%- do semillas.append("('" ~ semilla.name ~ "', '" ~ texto ~ "')") -%}
      {%- endfor %}
    {%- endif %}
    select * from (values {{ semillas | join(', ') or "(null, null)" }}) as t (semilla, descripcion)

    replace("'", "''") duplica cada comilla simple: así «l'horta» llega a SQL como 'l''horta'. -#}
{{ hueco("recorre graph.nodes (solo con execute) y da una fila por columna de cada modelo de marts") }}
select
    -- COMPLETA: modelo (el nombre del mart: make comprobar lo busca en esta columna), columna,
    --   tipo (data_type), descripcion y propietario (meta.propietario del modelo).
    --   Pista: un bloque «if execute» con un «for nodo in graph.nodes.values()» (cada nodo tiene
    --   name, resource_type, config.schema, columns y config.meta) y un «values (…), (…)» con
    --   una fila por columna; escapa las comillas de las descripciones.
    null::text as modelo,
    null::text as columna,
    null::text as tipo,
    null::text as descripcion,
    null::text as propietario
where false
