{{ config(materialized='incremental', incremental_strategy='append') }}
-- Satélite: atributos descriptivos con su historia. Solo se inserta una fila cuando el hashdiff
-- (huella de los atributos) cambia respecto a la versión anterior.
{{ satelite_dv(ref('stg_pms__hoteles'), 'hk_hotel', 'codigo', ['nombre', 'tipo_hotel', 'estrellas', 'isla']) }}
