{#- Plantilla de link de Data Vault (cap. 12), para la pieza «vault» del laboratorio L7.

    Cópiala a platform/dbt/models/vault/ con el nombre lnk_<relación>.sql (el prefijo lnk_ dice a
    make -C platform l7-comprobar PIEZA=vault que el modelo es un link) y cambia todo lo marcado
    con CAMBIA.

    Un link guarda una sola vez cada relación entre claves de negocio: su propia clave hash (el
    hash_dv de las claves de negocio de todos sus padres, siempre en el mismo orden: otro orden
    daría otro hash para la misma relación), la clave hash de cada padre, la fecha de carga y la
    fuente. Como el hub, es de solo inserción. Su propia clave se llama hk_lnk_<relación> (así la
    distingue make -C platform l7-comprobar de las de sus padres, que llevan relationships).

    La clave de cada padre se calcula igual que en su hub; si no, no casa con ninguna fila del hub
    y la prueba relationships que declares lo dirá. En particular, la clave hacia una reserva se
    calcula como en hub_reserva: hash_dv del localizador. Las cancelaciones de staging traen
    reserva_id, no el localizador; el localizador se obtiene de stg_pms__reservas.

    Ejemplo de Huerta Común (no Atlántida): lnk_parcela_socio relaciona cada parcela con el socio
    que la cultiva, y sus dos padres son hub_parcela y hub_socio. Cada fila de
    stg_huerta__parcelas ya trae las dos claves de negocio, codigo_parcela y codigo_socio, así
    que el link sale de ese modelo sin unir con nada. Su clave, hk_lnk_parcela_socio, es el
    hash_dv de esas dos columnas, siempre en ese orden; hk_parcela y hk_socio son las de sus hubs,
    con la misma expresión que en cada uno.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- CAMBIA: qué relación guarda este link (una o dos líneas).
with fuente as (
    select
        -- CAMBIA: hk_lnk_<relación>, el hash de las claves de negocio de los padres
        {{ hash_dv(["'CAMBIA'"]) }} as hk_lnk_cambia,
        -- CAMBIA: la clave del padre reserva, calculada como en hub_reserva
        {{ hash_dv(["'CAMBIA'"]) }} as hk_reserva,
        c.cargado_en as fecha_carga,
        'pms' as fuente_registro
    -- CAMBIA: une con lo que necesites para llegar a las claves de negocio
    from {{ ref('stg_pms__cancelaciones') }} as c
    -- CAMBIA: quita esta línea (está para que la plantilla sin tocar no devuelva filas)
    where false
),

unicos as (
    -- CAMBIA: hk_lnk_cambia por el nombre de tu clave (aquí y abajo)
    select distinct on (hk_lnk_cambia) * from fuente
    order by hk_lnk_cambia, fecha_carga
)

select * from unicos
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as t where t.hk_lnk_cambia = unicos.hk_lnk_cambia)
{% endif %}
