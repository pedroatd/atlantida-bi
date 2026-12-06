{#- Plantilla de satélite de Data Vault (cap. 12), para la pieza «vault» del laboratorio L7.

    Cópiala a platform/dbt/models/vault/ con el nombre sat_<concepto>.sql (el prefijo sat_ dice a
    make -C platform l7-comprobar PIEZA=vault que el modelo es un satélite) y cambia todo lo
    marcado con CAMBIA.

    Un satélite guarda los atributos descriptivos de una clave con su historia: una fila nueva
    solo cuando cambia su hashdiff (la huella de los atributos). La macro satelite_dv
    (platform/dbt/macros/vault.sql) escribe la consulta entera; recibe:

      1. el modelo de origen, con ref(): debe tener la columna de la clave de negocio, los
         atributos y las columnas cargado_en y actualizado_en;
      2. el nombre de la clave hash del satélite (hk_…), la de su hub;
      3. la columna de la clave de negocio en el origen;
      4. la lista de atributos.

    Si la clave de negocio de su hub no está en el modelo de staging, escribe antes un modelo
    auxiliar en models/vault/ que la añada (sin prefijo hub_, lnk_ ni sat_: de él solo se pide que
    compile; con config(materialized='view'), para que se rehaga entero en cada ejecución) y pásalo
    a satelite_dv con ref(), como cualquier otro modelo.

    Ejemplo de Huerta Común (no Atlántida): sat_parcela cuelga de hub_parcela y guarda la
    superficie y el tipo de suelo de cada parcela. Su origen es el propio stg_huerta__parcelas,
    que ya trae la clave de negocio del hub (codigo_parcela), los dos atributos y las columnas de
    carga, así que no hace falta auxiliar: a satelite_dv se le pasan ese modelo con ref(), la
    clave hk_parcela, la columna codigo_parcela y la lista con superficie_m2 y tipo_suelo.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- CAMBIA: qué guarda este satélite y de qué hub cuelga (una o dos líneas).
-- CAMBIA: origen_cambia es un origen de relleno, sin filas, con una clave y un atributo
-- inventados (clave_cambia, atributo_cambia) para que la plantilla compile: quita este bloque y
-- pasa a satelite_dv tu ref(), el nombre de la clave hash, la columna de la clave de negocio y
-- tus atributos.
{%- set origen_cambia -%}
    (
        select
            cast(null as text) as clave_cambia,
            cast(null as text) as atributo_cambia,
            cargado_en,
            actualizado_en
        from {{ ref('stg_pms__cancelaciones') }}
        where false
    ) as origen_cambia
{%- endset %}
-- CAMBIA: quita también el «select * from (» y el «) as s where false» que rodean la macro.
select * from (
    {{ satelite_dv(origen_cambia, 'hk_cambia', 'clave_cambia', ['atributo_cambia']) }}
) as s
where false
