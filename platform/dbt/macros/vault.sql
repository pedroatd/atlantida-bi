{% macro satelite_dv(origen, clave, columna_clave, atributos) -%}
    {#- Cuerpo común de los satélites de Data Vault 2.0 (solo inserción). Cada versión se compara
        con la anterior de su misma clave, que puede estar en este mismo lote (lag) o ser la
        última ya guardada. Así, dos cambios en una carga dejan dos filas, y una repetición
        idéntica no deja ninguna. -#}
    with origen as (
        -- Un instante de carga por clave: si hubiera dos filas con el mismo, manda la modificada
        -- más tarde (así la clave hk + fecha_carga es única).
        select distinct on ({{ hash_dv([columna_clave]) }}, cargado_en)
            {{ hash_dv([columna_clave]) }} as {{ clave }},
            cargado_en as fecha_carga,
            {{ hashdiff_dv(atributos) }} as hashdiff,
            {{ atributos | join(', ') }}
        from {{ origen }}
        order by {{ hash_dv([columna_clave]) }} asc, cargado_en asc, actualizado_en desc
    ),

    secuencia as (
        select
            *,
            lag(hashdiff) over (partition by {{ clave }} order by fecha_carga) as hashdiff_previo
        from origen
    )

    {% if is_incremental() %}
    , ultimos as (
        select distinct on ({{ clave }})
            {{ clave }},
            fecha_carga,
            hashdiff
        from {{ this }}
        order by {{ clave }} asc, fecha_carga desc
    )

    select
        s.{{ clave }},
        s.fecha_carga,
        s.hashdiff,
        {% for a in atributos %}s.{{ a }}{{ ',' if not loop.last }}
        {% endfor %}
    from secuencia as s
    left join ultimos as u on s.{{ clave }} = u.{{ clave }}
    -- is distinct from (y no <>) porque trata NULL como un valor: sin versión previa, inserta.
    where s.hashdiff is distinct from coalesce(s.hashdiff_previo, u.hashdiff)
        and s.fecha_carga > coalesce(u.fecha_carga, '-infinity'::timestamptz)
    {% else %}
    -- Primera carga: se inserta la primera versión de cada clave y los cambios posteriores.
    select
        {{ clave }},
        fecha_carga,
        hashdiff,
        {{ atributos | join(', ') }}
    from secuencia
    where hashdiff is distinct from hashdiff_previo
    {% endif %}
{%- endmacro %}
