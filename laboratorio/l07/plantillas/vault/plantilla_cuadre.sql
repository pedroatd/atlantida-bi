{{ config(meta={'dagster': {'ref': {'name': 'CAMBIA'}}}) }}
{#- Plantilla de la prueba de cuadre del vault con staging (cap. 12), para la pieza «vault» del
    laboratorio L7.

    Cópiala a platform/dbt/pruebas/vault/ (crea la carpeta) con un nombre que diga qué cuadra, p.
    ej. assert_vault_<concepto>_cuadra.sql, y cambia todo lo marcado con CAMBIA. Una prueba
    singular de dbt pasa cuando su consulta devuelve cero filas: escribe la consulta que devuelve
    lo que falta. Esta compara por reserva_id las reservas canceladas de stg_pms__cancelaciones
    con las que guardó tu vault, y debe devolver cero filas. Si tu modelo deja fuera algunas filas
    a propósito, la prueba deja fuera las mismas.

    Si la consulta cita dos o más modelos (staging y el tuyo), dagster-dbt no sabe a cuál unirla
    como check del asset: la línea config(meta=…) de arriba se lo dice. Pon en 'name' el nombre de
    tu modelo (el hub_, lnk_ o sat_ que comprueba).

    Ejemplo de Huerta Común (no Atlántida): assert_vault_parcelas_cuadra.sql devuelve los
    codigo_parcela de stg_huerta__parcelas que no están en hub_parcela, con 'name': 'hub_parcela'.
-#}
-- CAMBIA: la consulta entera; la de la plantilla solo cita staging y no devuelve filas.
select c.reserva_id
from {{ ref('stg_pms__cancelaciones') }} as c
where false
