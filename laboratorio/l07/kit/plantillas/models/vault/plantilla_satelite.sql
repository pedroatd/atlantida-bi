{#- Plantilla de satélite de Data Vault para tu proyecto (laboratorio L7).

    Cópiala a models/vault/ del kit del L4 con el nombre sat_<concepto>.sql (el prefijo sat_ dice
    a make comprobar que es un satélite), completa cada COMPLETA y quita la llamada a hueco(…).

    Un satélite guarda los atributos descriptivos de una clave con su historia: una fila nueva
    solo cuando cambia su hashdiff (la huella de los atributos, con la macro huella_kit, que no
    normaliza: un cambio de mayúsculas es un cambio; nunca con clave_hash, que es para las
    claves). La macro satelite_kit (macros/vault_kit.sql) escribe la consulta entera, ya con
    huella_kit; recibe, en este orden:

      1. el modelo de staging, con ref();
      2. el nombre de la clave hash del satélite, la de su hub (hk_…);
      3. la lista de claves de negocio, las mismas que en el hub;
      4. la lista de atributos que guardas;
      5. la columna de carga de staging (vault.columna_carga de l7.yml).

    Staging debe traer una sola fila por clave y fecha de carga: si trae dos, la macro guarda una
    sin criterio y descarta la otra sin avisar.

    Ejemplo de Huerta Común (no tu proyecto): sat_parcela cuelga de hub_parcela y guarda la
    superficie y el socio de cada parcela; su llamada, entre dobles llaves, es
        satelite_kit(ref('stg_huerta__parcelas'), 'hk_parcela', ['codigo_parcela'],
                     ['superficie_m2', 'socio_id'], 'su_columna_de_carga')
    donde su_columna_de_carga es, entre comillas, la que dice vault.columna_carga de su l7.yml.
-#}
{{ config(materialized='incremental', incremental_strategy='append') }}
-- COMPLETA: qué guarda este satélite y de qué hub cuelga (una o dos líneas).
{{ satelite_kit(
    hueco("el origen: ref() al modelo de staging con los atributos"),
    'hk_completa',
    ['clave_completa'],
    ['atributo_completa'],
    'carga_completa'
) }}
