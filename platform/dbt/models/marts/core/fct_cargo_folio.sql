{{ config(
    materialized='incremental',
    unique_key='cargo_id',
    incremental_strategy='delete+insert',
    on_schema_change='fail',
    indexes=[{'columns': ['fecha_servicio']}]
) }}
-- Otros ingresos (cargos de folio) por fecha de servicio, sin las repeticiones de una carga
-- duplicada. Hechos que llegan tarde: un cargo puede anotarse días después del servicio y entrar
-- en una carga posterior; el modelo incremental vuelve a procesar los últimos
-- var('ventana_reproceso_dias') días de carga y lo coloca en su fecha de servicio, así que el
-- ingreso de un mes ya cerrado puede cambiar (y se ve en cargado_en cuándo llegó).
select
    c.cargo_id,
    c.reserva_id,
    coalesce(h.hotel_sk, -1) as hotel_sk,
    c.hotel_id,
    c.fecha_servicio,
    c.fecha_registro,
    c.departamento,
    c.importe,
    c.dias_retraso,
    c.es_tardio,
    c.cargado_en
from {{ ref('int_cargos_folio') }} as c
left join {{ ref('dim_hotel') }} as h
    on
        c.hotel_id = h.hotel_id
        and {{ inicio_dia_local('c.fecha_servicio') }} >= h.valido_desde
        and {{ inicio_dia_local('c.fecha_servicio') }} < h.valido_hasta
where
    not c.es_repeticion
{% if is_incremental() %}
    and c.cargado_en > (
        select
            coalesce(max(t.cargado_en), '1900-01-01'::timestamptz)
            - interval '{{ var("ventana_reproceso_dias") }} days'
        from {{ this }} as t
    )
{% endif %}
