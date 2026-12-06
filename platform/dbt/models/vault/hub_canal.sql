{{ config(materialized='incremental', incremental_strategy='append') }}
-- Hub de canal: la clave de negocio es el código tal como lo registra el PMS (también los
-- códigos heredados de canales que ya no se usan: siguen existiendo en reservas antiguas).
-- Solo inserta (un hub nunca se actualiza ni se borra): en cada ejecución entran únicamente las
-- claves que aún no están, con la fecha de su primera carga.
with reales as (
    select distinct on (codigo)
        {{ hash_dv(['codigo']) }} as hk_canal,
        codigo,
        cargado_en as fecha_carga,
        'pms' as fuente_registro
    from {{ ref('stg_pms__canales') }}
    order by codigo, cargado_en
),

fuente as (
    select * from reales
    union all

    -- Registro fantasma: la clave «desconocido» a la que apuntan los links sin padre.
    select
        {{ hk_fantasma() }} as hk_canal,
        '-1' as codigo,
        '1900-01-01'::timestamptz as fecha_carga,
        'sistema' as fuente_registro
),

nuevas as (
    select * from fuente
)

select * from nuevas
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as t where t.hk_canal = nuevas.hk_canal)
{% endif %}
