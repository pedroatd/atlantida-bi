-- Huésped (golden record) con historia del segmento (SCD2). Sin datos personales: país, año de
-- nacimiento e indicadores. La primera versión vale desde 1900-01-01. Solo el segmento es tipo 2:
-- país, año de nacimiento, número de fichas e indicadores son los del golden actual (tipo 1) y se
-- repiten en todas sus versiones. La historia se atribuye a la agrupación de fichas actual.
with versiones as (
    select
        *,
        row_number() over (partition by huesped_golden_id order by valido_desde) as n
    from {{ ref('int_huesped_versiones') }}
)

select
    {{ clave_sustituta(['v.huesped_golden_id', 'v.valido_desde']) }} as huesped_sk,
    v.huesped_golden_id,
    v.segmento,
    g.pais_codigo,
    g.anio_nacimiento,
    g.num_fichas,
    g.tiene_documento,
    g.es_contactable,
    case when v.n = 1 then '1900-01-01 00:00:00+00'::timestamptz else v.valido_desde end as valido_desde,
    v.valido_hasta,
    v.valido_hasta = '9999-12-31 00:00:00+00'::timestamptz as es_actual
from versiones as v
inner join {{ ref('int_huesped_golden') }} as g on v.huesped_golden_id = g.huesped_golden_id
union all
-- noqa: disable=AL03
-- Fila del miembro desconocido: las columnas toman el nombre de la primera consulta.
select
    -1,
    -1,
    'desconocido',
    null,
    null,
    0,
    false,
    false,
    '1900-01-01 00:00:00+00'::timestamptz,
    '9999-12-31 00:00:00+00'::timestamptz,
    true
