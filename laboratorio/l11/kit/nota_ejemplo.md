# Nota del cierre del ciclo: Huerta Común (ejemplo inventado)

Una nota resuelta de otro dominio, para ver la forma: Huerta Común es una red de huertos urbanos
inventada, con parcelas, socios, cosechas y un puesto en el mercadillo. Sus cifras no se dan: las
tuyas salen de tu `salida/`.

## Regla y fatiga

La regla vigila la merma de la cosecha de cada parcela frente al mismo mes del año anterior, y
salta si empeora más que el margen. La recibe la coordinación de la huerta, que revisa el riego
de esa parcela la semana siguiente. El margen se eligió por el coste de cada error: una alerta
que no salta deja perder una cosecha entera, y una que salta sin motivo cuesta una visita de una
mañana; por eso el margen es estrecho, pero no tanto que salte con la merma normal de un mes
lluvioso. El historial de make alerta dice que calla casi siempre, como debe; si saltara más de
una vez de cada cinco, la revisaríamos.

## Acción y reversión

La acción fija un turno mínimo de riego en las parcelas que empeoran: una fila de la tabla regla
por parcela y canal de reparto, con el lote en set_by. No toca las parcelas de control mientras
dura su evaluación, porque regarlas destruiría la comparación. Es idempotente: la segunda vez el
plan omite los turnos que ya están vigentes y no escribe nada nuevo. make revertir cierra los
turnos del lote con la fecha del reloj y borra sus marcas; no borra la auditoría ni deshace lo
que la coordinación ya hizo en el huerto con ese turno.

## Impacto

Solapes: el taller de compostaje coincide con la ventana en una parcela del piloto y puede mover
la merma; la feria del mercadillo solo coincide en el tiempo.

El método es diferencias en diferencias: las parcelas con el turno frente a las de control, en la
ventana evaluada y en la misma ventana un año antes. La tendencia previa es pequeña frente al
efecto, y los placebos en fechas ficticias dan el ruido con el que se compara. El guardarraíl es
el agua consumida, que no debe subir. Se puede afirmar que la merma bajó más en el piloto que en
el control; no que el turno sea la única causa, porque el taller de compostaje toca una parcela
del piloto.

## Goodhart

La coordinación podría hacer callar la alerta registrando la merma solo de las mejores cajas, o
ampliando el margen tras un mal mes. Lo haría visible comparar la merma con los kilos vendidos en
el puesto y versionar el margen con su justificación.

## Atlántida (parte guiada)

Las respuestas de la parte guiada están en el cuaderno del grupo: los pasos, el impacto de A1 con
las seis preguntas del capítulo 20 y los solapes de A6 escritos como hechos del calendario.
