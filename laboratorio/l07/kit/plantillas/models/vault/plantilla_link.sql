{#- Plantilla de link de Data Vault para tu proyecto (laboratorio L7).

    Cópiala a models/vault/ del kit del L4 con el nombre lnk_<relación>.sql (el prefijo lnk_ dice a
    make comprobar que es un link), completa cada COMPLETA y quita la llamada a hueco(…).

    Un link guarda una sola vez cada relación entre claves de negocio: su clave hash
    (hk_lnk_<relación>: clave_hash de las claves de negocio de todos sus padres, siempre en el
    mismo orden), la clave hash de cada padre, calculada igual que en su hub (si no, no casa con
    ninguna fila del hub), la fecha de carga y la fuente. Como el hub, es de solo inserción. Si tu
    staging no trae la clave de negocio de un padre, obtenla uniendo con el staging de ese padre.

    Ejemplo de Huerta Común (no tu proyecto): lnk_parcela_socio relaciona cada parcela con el
    socio que la cultiva, y sus dos padres son hub_parcela y hub_socio. Cada fila de
    stg_huerta__parcelas ya trae las dos claves de negocio, codigo_parcela y codigo_socio, así
    que el link sale de ese modelo sin unir con nada. Su clave, hk_lnk_parcela_socio, es la
    clave_hash de esas dos columnas, siempre en ese orden; hk_parcela y hk_socio son las de sus
    hubs, con la misma expresión que en cada uno.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- COMPLETA: qué relación guarda este link (una o dos líneas).
with origen as (
    select
        -- COMPLETA: hk_lnk_<relación>, con las claves de negocio de todos los padres
        {{ clave_hash(['padre_uno_completa', 'padre_dos_completa']) }} as hk_lnk_completa,
        -- COMPLETA: la clave hash de cada padre, igual que en su hub
        {{ clave_hash(['padre_uno_completa']) }} as hk_padre_uno,
        {{ clave_hash(['padre_dos_completa']) }} as hk_padre_dos,
        carga_completa as fecha_carga,
        'mi_fuente' as fuente_registro
    -- COMPLETA: el modelo de staging (y lo que unas para llegar a las claves de negocio)
    from {{ hueco("el from: ref() al modelo de staging que trae la relación") }}
),

primera as (
    -- COMPLETA: hk_lnk_completa por el nombre de tu clave (aquí y abajo)
    select distinct on (hk_lnk_completa) * from origen
    order by hk_lnk_completa, fecha_carga
)

select * from primera
{% if is_incremental() %}
    where not exists (
        select 1 from {{ this }} as l where l.hk_lnk_completa = primera.hk_lnk_completa
    )
{% endif %}
