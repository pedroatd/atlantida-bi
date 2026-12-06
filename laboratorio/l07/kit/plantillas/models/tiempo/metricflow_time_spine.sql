{#- Plantilla de la time spine de MetricFlow para tu proyecto (laboratorio L7): una fila por día,
    la tabla con la que MetricFlow agrupa por metric_time (día, mes, año). Sin ella, dbt parse no
    admite ninguna métrica.

    Cópiala, con _tiempo.yml, a models/tiempo/ del kit del L4. Completa el COMPLETA y quita la
    llamada a hueco(…). Si tu proyecto ya tiene una dimensión de fechas con una fila por día, no
    la necesitas: declara la tuya en su YAML con time_spine y standard_granularity_column (mira
    _tiempo.yml) y pon su nombre en semantica.tiempo de l7.yml.

    Ejemplo de Huerta Común (no tu proyecto): sus riegos empiezan en 2019, así que su calendario
    va del 1 de enero de 2019 al 31 de diciembre de 2035, con generate_series y un paso de un día.
-#}
{{ config(materialized='table') }}
-- COMPLETA: las fechas de inicio y de fin: que cubran todos tus datos y unos años más.
select cast(dia as date) as date_day
from {{ hueco("generate_series(fecha de inicio, fecha de fin, interval '1 day') as dia") }}
