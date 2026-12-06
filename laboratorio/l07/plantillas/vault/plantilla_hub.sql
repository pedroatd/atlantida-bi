{#- Plantilla de hub de Data Vault (cap. 12), para la pieza «vault» del laboratorio L7.

    Cópiala a platform/dbt/models/vault/ con el nombre hub_<concepto>.sql: el prefijo hub_ es lo
    que dice a make -C platform l7-comprobar PIEZA=vault que el modelo es un hub (lnk_ es un link y
    sat_ un satélite; cualquier otro nombre es un modelo auxiliar, del que solo se pide que
    compile). Después cambia todo lo marcado con CAMBIA.

    Un hub guarda una sola vez cada clave de negocio: su clave hash (hash_dv de la clave de
    negocio; mira la macro en platform/dbt/macros/claves.sql), la propia clave, la fecha de su
    primera carga y la fuente. Es de solo inserción: cada ejecución añade las claves que aún no
    están y nunca actualiza ni borra; por eso es incremental y, con is_incremental(), deja fuera
    lo que ya tiene. Si algún link va a apuntar a una clave que puede faltar, el hub lleva además
    un registro fantasma (hk_fantasma()), como algunos de los hubs publicados en models/vault/.

    Ejemplo de Huerta Común (una red de huertos inventada, no Atlántida): hub_parcela guarda cada
    parcela por su código, codigo_parcela, que llega en stg_huerta__parcelas; su clave es
    hash_dv(['codigo_parcela']) y se llama hk_parcela. Si una parcela llega varias veces, el hub
    se queda con la primera carga.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- CAMBIA: qué guarda este hub y de dónde sale su clave de negocio (una o dos líneas).
with fuente as (
    select
        -- CAMBIA: hk_<concepto>, el hash de la clave de negocio con hash_dv
        {{ hash_dv(["'CAMBIA'"]) }} as hk_cambia,
        -- CAMBIA: la clave de negocio
        cast(null as text) as clave_cambia,
        cargado_en as fecha_carga,
        'pms' as fuente_registro
    -- CAMBIA: el modelo de staging de donde sale la clave
    from {{ ref('stg_pms__cancelaciones') }}
    -- CAMBIA: quita esta línea (está para que la plantilla sin tocar no devuelva filas)
    where false
)

select * from fuente
{% if is_incremental() %}
    -- CAMBIA: hk_cambia por el nombre de tu clave
    where not exists (select 1 from {{ this }} as t where t.hk_cambia = fuente.hk_cambia)
{% endif %}
