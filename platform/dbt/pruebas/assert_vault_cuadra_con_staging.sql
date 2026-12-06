{{ config(meta={'dagster': {'ref': {'name': 'sat_reserva'}}}) }}
-- En Dagster, esta prueba es un check del asset sat_reserva: tiene varios padres
-- y dagster-dbt no sabe a cuál unirla.
-- El estado vigente de cada reserva en el Data Vault (último satélite) es el de staging.
with vigente as (
    select distinct on (hk_reserva)
        hk_reserva,
        estado
    from {{ ref('sat_reserva') }}
    order by hk_reserva asc, fecha_carga desc
)

select
    r.localizador,
    r.estado,
    v.estado as estado_vault
from {{ ref('stg_pms__reservas') }} as r
left join vigente as v on {{ hash_dv(['r.localizador']) }} = v.hk_reserva
where v.estado is distinct from r.estado
