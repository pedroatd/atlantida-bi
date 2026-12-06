{{ config(materialized='incremental', incremental_strategy='append') }}
-- Satélite: atributos descriptivos con su historia. Solo se inserta una fila cuando el hashdiff
-- (huella de los atributos) cambia respecto a la versión anterior.
-- Ya viene seudonimizado de staging: el Data Vault tampoco guarda datos en claro.
{{ satelite_dv(ref('stg_pms__huespedes'), 'hk_huesped', 'huesped_id', ['segmento', 'pais_codigo', 'seudonimo_email', 'seudonimo_telefono', 'seudonimo_documento']) }}
