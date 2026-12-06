-- Tabla puente reserva ↔ huéspedes (titular y acompañantes). factor_ponderacion reparte cada
-- reserva entre sus huéspedes (suma 1) para no contarla varias veces al sumar por huésped.
-- es_titular distingue al titular: los indicadores de repetición cuentan solo titulares.
-- Cada huésped apunta a la versión de dim_huesped vigente cuando se hizo la reserva. Ninguna fila
-- del origen se pierde: un huésped sin ficha (o sin reserva conocida) va al miembro desconocido −1,
-- y el reparto del peso cuenta todas las filas de la reserva.
with rh as (
    select * from {{ ref('stg_pms__reservas_huespedes') }}
),

reservas as (
    select
        reserva_id,
        reservada_en
    from {{ ref('stg_pms__reservas') }}
),

grupos as (
    select
        huesped_id,
        huesped_golden_id
    from {{ ref('int_huespedes_grupos') }}
),

versiones as (
    select * from {{ ref('dim_huesped') }}
    where huesped_sk <> -1
)

select
    rh.reserva_id,
    rh.huesped_id,
    coalesce(g.huesped_golden_id, -1) as huesped_golden_id,
    coalesce(v.huesped_sk, -1) as huesped_sk,
    rh.es_titular,
    1.0 / count(*) over (partition by rh.reserva_id) as factor_ponderacion
from rh
left join reservas as r on rh.reserva_id = r.reserva_id
left join grupos as g on rh.huesped_id = g.huesped_id
left join versiones as v
    on
        g.huesped_golden_id = v.huesped_golden_id
        and r.reservada_en >= v.valido_desde
        and r.reservada_en < v.valido_hasta
