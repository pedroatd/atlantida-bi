{{ config(materialized='incremental', incremental_strategy='append') }}
-- Link: la relación entre reserva, huésped titular, hotel y canal (una fila por combinación).
-- Left join: una reserva a la que le falta el hotel o el canal no se pierde; su padre es el
-- registro fantasma de Data Vault 2.0 (clave de ceros), que existe en el hub correspondiente.
-- La clave del link hashea las claves de los padres siempre en el mismo orden (reserva, huésped,
-- hotel, canal): otro orden daría otro hash para la misma relación.
with fuente as (
    select
        {{ hash_dv(['r.localizador', 'r.huesped_id', 'h.codigo', 'c.codigo']) }} as hk_lnk_reserva,
        {{ hash_dv(['r.localizador']) }} as hk_reserva,
        case when r.huesped_id is null then {{ hk_fantasma() }} else {{ hash_dv(['r.huesped_id']) }} end as hk_huesped,
        case when h.hotel_id is null then {{ hk_fantasma() }} else {{ hash_dv(['h.codigo']) }} end as hk_hotel,
        case when c.canal_id is null then {{ hk_fantasma() }} else {{ hash_dv(['c.codigo']) }} end as hk_canal,
        r.cargado_en as fecha_carga,
        'pms' as fuente_registro
    from {{ ref('stg_pms__reservas') }} as r
    left join {{ ref('stg_pms__hoteles') }} as h on r.hotel_id = h.hotel_id
    left join {{ ref('stg_pms__canales') }} as c on r.canal_id = c.canal_id
),

unicos as (
    select distinct on (hk_lnk_reserva) * from fuente
    order by hk_lnk_reserva, fecha_carga
)

select * from unicos
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as t where t.hk_lnk_reserva = unicos.hk_lnk_reserva)
{% endif %}
