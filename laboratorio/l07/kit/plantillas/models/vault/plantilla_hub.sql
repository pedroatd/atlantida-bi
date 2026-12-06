{#- Plantilla de hub de Data Vault para tu proyecto (laboratorio L7).

    Cópiala a models/vault/ del kit del L4 con el nombre hub_<concepto>.sql: el prefijo hub_ dice
    a make comprobar que es un hub (lnk_ es un link y sat_ un satélite; otro nombre es un modelo
    auxiliar). Completa cada COMPLETA y quita la llamada a hueco(…), que detiene dbt hasta que lo
    hagas.

    Un hub guarda una sola vez cada clave de negocio: su clave hash (clave_hash de la clave de
    negocio, macros/vault_kit.sql), la propia clave, la fecha de su primera carga y la fuente. Es
    de solo inserción: con is_incremental(), deja fuera las claves que ya tiene. Lee de staging
    con ref('stg_…'), nunca de raw con source(). La fecha de carga es la columna de staging que
    declaras en vault.columna_carga de l7.yml (_loaded_at si cargaste con dlt,
    _airbyte_extracted_at si cargaste con Airbyte).

    Ejemplo de Huerta Común (una red de huertos inventada, no tu proyecto): hub_parcela guarda
    cada parcela por su código, codigo_parcela, que llega en stg_huerta__parcelas; su clave,
    hk_parcela, es clave_hash(['codigo_parcela']), y si una parcela llega varias veces el hub se
    queda con su primera carga. Su fecha_carga es la columna que dice vault.columna_carga de su
    l7.yml.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- COMPLETA: qué guarda este hub y de dónde sale su clave de negocio (una o dos líneas).
with origen as (
    select
        -- COMPLETA: hk_<concepto>, el clave_hash de la clave de negocio
        {{ clave_hash(['clave_completa']) }} as hk_completa,
        -- COMPLETA: la clave de negocio y la columna de carga (vault.columna_carga de l7.yml)
        clave_completa,
        carga_completa as fecha_carga,
        'mi_fuente' as fuente_registro
    -- COMPLETA: el modelo de staging, con ref(); quita hueco(…) al completarlo
    from {{ hueco("el from: ref() al modelo de staging que trae la clave de negocio") }}
),

primera as (
    -- COMPLETA: hk_completa por el nombre de tu clave (aquí y abajo)
    select distinct on (hk_completa) * from origen
    order by hk_completa, fecha_carga
)

select * from primera
{% if is_incremental() %}
    where not exists (select 1 from {{ this }} as h where h.hk_completa = primera.hk_completa)
{% endif %}
