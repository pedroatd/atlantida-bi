{{ config(materialized='incremental', incremental_strategy='append') }}
-- Hub de huésped: la clave de negocio es la ficha del PMS. El golden record (MDM) es una vista
-- de negocio que se construye encima, no una clave de negocio del sistema origen.
-- Solo inserta (un hub nunca se actualiza ni se borra): en cada ejecución entran únicamente las
-- claves que aún no están, con la fecha de su primera carga.
with reales as (
    select distinct on (huesped_id)
        {{ hash_dv(['huesped_id']) }} as hk_huesped,
        huesped_id,
        cargado_en as fecha_carga,
        'pms' as fuente_registro
    from {{ ref('stg_pms__huespedes') }}
    order by huesped_id, cargado_en
),

fuente as (
    select * from reales
    union all

    -- Registro fantasma: la clave «desconocido» a la que apuntan los links sin padre.
    select
        {{ hk_fantasma() }} as hk_huesped,
        '-1' as huesped_id,
        '1900-01-01'::timestamptz as fecha_carga,
        'sistema' as fuente_registro
),

nuevas as (
    select * from fuente
)

select * from nuevas
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as t where t.hk_huesped = nuevas.hk_huesped)
{% endif %}
