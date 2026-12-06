{{ config(materialized='incremental', incremental_strategy='append') }}
-- Hub de reserva: la clave de negocio es el localizador que ve el cliente.
-- Solo inserta (un hub nunca se actualiza ni se borra): en cada ejecución entran únicamente las
-- claves que aún no están, con la fecha de su primera carga.
with reales as (
    select distinct on (localizador)
        {{ hash_dv(['localizador']) }} as hk_reserva,
        localizador,
        cargado_en as fecha_carga,
        'pms' as fuente_registro
    from {{ ref('stg_pms__reservas') }}
    order by localizador, cargado_en
),

fuente as (
    select * from reales
),

nuevas as (
    select * from fuente
)

select * from nuevas
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as t where t.hk_reserva = nuevas.hk_reserva)
{% endif %}
