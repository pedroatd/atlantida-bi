{#- Plantilla de la prueba de cuadre de tu Data Vault con staging (laboratorio L7).

    Cópiala a tests/vault/ del kit del L4 (mkdir -p ../l04-kit/tests/vault) con un nombre que diga
    qué cuadra, como assert_vault_<concepto>_cuadra.sql; completa cada COMPLETA y quita la llamada
    a hueco(…). Una prueba singular de dbt pasa cuando su consulta devuelve cero filas: escribe la
    que devuelve lo que falta, las claves de staging que no llegaron a tu hub o a tu link. Si tu
    modelo deja fuera algunas filas a propósito, la prueba deja fuera las mismas.

    Ejemplo de Huerta Común (no tu proyecto): assert_vault_parcelas_cuadra.sql devuelve los
    codigo_parcela de stg_huerta__parcelas que no están en hub_parcela.
-#}
-- COMPLETA: qué comprueba esta prueba (una línea).
select *
from {{ hueco("la consulta que devuelve las claves de staging que faltan en tu vault") }}
