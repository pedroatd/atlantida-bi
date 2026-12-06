{#- Macros del Data Vault de tu proyecto (laboratorio L7). Copia este fichero a macros/ del kit del
    L4 tal cual: no tiene huecos. make comprobar exige que las claves hk_… de tus hubs, links y
    satélites se calculen con clave_hash(). La huella de los atributos de un satélite (su
    hashdiff) es otra macro, huella_kit(), que satelite_kit ya usa: si escribes un satélite sin
    satelite_kit, calcula su hashdiff con huella_kit(), nunca con clave_hash().

    Ejemplo de Huerta Común (una red de huertos inventada): la clave de una parcela es
    clave_hash(['codigo_parcela']), y la de la relación entre una parcela y su socio,
    clave_hash(['codigo_parcela', 'codigo_socio']), siempre con las claves de negocio en el mismo
    orden. -#}

{% macro clave_hash(columnas) -%}
    {#- La clave hash de Data Vault: md5 de las claves de negocio como texto, sin espacios a los
        lados y en mayúsculas, unidas con «||». Da 32 caracteres hexadecimales; un nulo cuenta
        como texto vacío. La misma lista, en el mismo orden, da siempre la misma clave: así casan
        un hub y los links que apuntan a él. -#}
    md5(
    {%- for columna in columnas %}
        coalesce(upper(trim(cast({{ columna }} as text))), '')
        {%- if not loop.last %} || '||' ||{% endif %}
    {%- endfor %}
    )
{%- endmacro %}

{% macro huella_kit(columnas) -%}
    {#- La huella (hashdiff) de los atributos de un satélite: md5 de los atributos como texto,
        unidos con chr(31), un carácter de control que no aparece en los datos. A diferencia de
        clave_hash, NO normaliza: una clave de negocio «ab1 » es la misma que «AB1», pero en un
        atributo un cambio de mayúsculas o de espacios es un cambio real y debe quedar en la
        historia. Un nulo se marca con «∅», distinto del texto vacío: NULL → '' también es un
        cambio. Úsala solo para atributos; las claves, con clave_hash. -#}
    md5(
    {%- for columna in columnas %}
        coalesce(cast({{ columna }} as text), '∅')
        {%- if not loop.last %} || chr(31) ||{% endif %}
    {%- endfor %}
    )
{%- endmacro %}

{% macro satelite_kit(origen, clave, claves_negocio, atributos, columna_carga) -%}
    {#- La consulta entera de un satélite de solo inserción: una fila por cada cambio de su
        hashdiff (huella_kit de los atributos). Recibe el modelo de origen (con ref()), el nombre
        de la clave hash (la de su hub), la lista de claves de negocio (las mismas que en el hub),
        la lista de atributos y la columna de la fecha de carga del origen (vault.columna_carga
        de l7.yml), que pasa a llamarse fecha_carga. Úsala en un modelo incremental
        (materialized='incremental', incremental_strategy='append').

        Staging puede traer varias versiones de una clave (una carga por adición guarda cada
        carga): cada versión se compara con la anterior de su clave por fecha de carga, sea del
        mismo lote o la última ya guardada, y solo entra lo cargado después de lo guardado. Así,
        volver a construir no repite nada y A → B → A deja tres filas (y A → a → A, también:
        la huella no normaliza).

        Staging debe traer una sola fila por clave y fecha de carga: si trae dos, la macro se
        queda con una sin criterio de negocio (la de huella menor) y descarta la otra sin avisar.
        Ni el unique del satélite ni el cuadre por el hub lo ven. -#}
    with versiones as (
        -- Una versión por clave y fecha de carga (la clave del satélite es hk + fecha_carga).
        select distinct on (1, {{ columna_carga }})
            {{ clave_hash(claves_negocio) }} as {{ clave }},
            {{ columna_carga }} as fecha_carga,
            {{ huella_kit(atributos) }} as hashdiff,
            {%- for atributo in atributos %}
            {{ atributo }}{{ "," if not loop.last }}
            {%- endfor %}
        from {{ origen }}
        order by 1, {{ columna_carga }}, 3
    ),

    con_anterior as (
        select
            v.*,
            lag(v.hashdiff) over (partition by v.{{ clave }} order by v.fecha_carga) as anterior
        from versiones as v
    ),

    {%- if is_incremental() %}
    guardada as (
        -- La última versión guardada de cada clave.
        select distinct on ({{ clave }}) {{ clave }}, fecha_carga, hashdiff
        from {{ this }}
        order by {{ clave }}, fecha_carga desc
    ),
    {%- endif %}

    cambios as (
        select c.*
        from con_anterior as c
        {%- if is_incremental() %}
        left join guardada as g on g.{{ clave }} = c.{{ clave }}
        where (g.fecha_carga is null or c.fecha_carga > g.fecha_carga)
            and c.hashdiff is distinct from coalesce(c.anterior, g.hashdiff)
        {%- else %}
        where c.hashdiff is distinct from c.anterior
        {%- endif %}
    )

    select
        {{ clave }},
        fecha_carga,
        hashdiff,
        {%- for atributo in atributos %}
        {{ atributo }}{{ "," if not loop.last }}
        {%- endfor %}
    from cambios
{%- endmacro %}
