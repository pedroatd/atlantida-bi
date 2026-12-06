-- Plantilla de prueba singular (L6): una regla de negocio de tu proyecto. Cópiala a tests/ del
-- kit del L4 con un nombre que diga la regla (assert_<regla>.sql) y cítala en calidad.yml (su
-- «prueba» es el nombre del fichero sin .sql). En Huerta Común, por ejemplo, «una cosecha no pesa
-- más de lo que da su parcela en un año». La prueba devuelve las filas que incumplen la regla: sin
-- filas, pasa.
-- Regla: COMPLETA: la regla, en una frase (la descripción de calidad.yml)
-- Dimensión: COMPLETA: exactitud, completitud, consistencia, actualidad, unicidad o validez
{{ config(severity='warn') }}  -- COMPLETA: error o warn, la severidad de la regla en calidad.yml
{{ hueco("escribe la consulta que devuelve las filas que incumplen la regla (con ref() a tus modelos)") }}
select
    -- COMPLETA: las columnas que identifican cada fila que incumple (su clave), para encontrarla.
    null::bigint as clave
where false
