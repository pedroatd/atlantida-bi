{#
Plantilla de una prueba de origen (laboratorio L6, parte guiada).

Una prueba de origen convierte en regla algo que viste al explorar la fuente en el L1: un dato que
la fuente entrega mal, incompleto o incoherente. No arregla nada: avisa cada vez que llega.

Cómo usarla:
  1. Copia este fichero a platform/dbt/pruebas/origen/, con un nombre que diga la regla (por
     ejemplo, cosecha_tras_la_siembra.sql). Una regla por fichero; al menos tres.
  2. Cambia todo lo marcado con CAMBIA: la regla, su dimensión de calidad y la consulta.
  3. Deja el config como está: la etiqueta defectos_origen agrupa tus pruebas y severity='warn'
     hace que avisen sin parar la carga.
  4. Comprueba la forma con make -C platform l6-comprobar PIEZA=origen y ejecútalas con
     make -C platform dbt ARGS="test --select tag:defectos_origen".

La consulta devuelve las filas que incumplen la regla: sin filas, la prueba pasa. Lee un modelo
de staging con ref(), nunca la tabla cargada directamente. Este bloque, entre llaves y
almohadillas, es un comentario de Jinja: dbt no ejecuta nada de lo que hay dentro, así que puedes
dejarlo o borrarlo. En un comentario de SQL («--»), en cambio, dbt sí ejecuta lo que va entre
dobles llaves.

Un ejemplo de otro dominio, Huerta Común (una red de huertos urbanos):

  {{ config(tags=['defectos_origen'], severity='warn') }}
  -- Regla: una cosecha no se registra antes de la siembra de su parcela.
  -- Dimensión: consistencia
  select c.cosecha_id
  from {{ ref('stg_huerta__cosechas') }} as c
  join {{ ref('stg_huerta__siembras') }} as s using (siembra_id)
  where c.fecha_cosecha < s.fecha_siembra
#}
{{ config(tags=['defectos_origen'], severity='warn') }}
-- Regla: CAMBIA: la regla, en una frase.
-- Dimensión: CAMBIA: exactitud, completitud, consistencia, actualidad, unicidad o validez.
select *
from {{ ref('CAMBIA_modelo_de_staging') }}
where CAMBIA_condicion_que_incumple_la_regla
