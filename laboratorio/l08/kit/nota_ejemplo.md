# Nota de IA aplicada: Huerta Común (ejemplo de otro dominio)

Huerta Común es una red de huertos urbanos inventada: parcelas repartidas por barrios, socios que
las cultivan, riegos registrados por un contador en cada parcela y cosechas pesadas en la caseta.
Sus marts son `fct_riego`, `fct_cosecha`, `dim_parcela` y `dim_socio`, y su capa semántica tiene
las métricas `litros_riego` y `kilos_cosechados`. Esta nota no da ninguna cifra: las tuyas salen
de `make anomalias`, `make prevision` y `make texto-sql`.

## Ficha del detector

- Serie: litros de riego por día de toda la red (`sum(litros)` de `fct_riego` por día), con un
  ciclo semanal (temporada 7): los fines de semana hay menos socios y se riega menos.
- Método: el esperado de un día es la mediana del mismo día de la semana en las ocho semanas
  anteriores; la escala, 1,4826 veces la mediana de las desviaciones absolutas de los residuos de
  los 90 días anteriores, sin el propio día; un día es anomalía si su puntuación pasa de 3,5 en
  valor absoluto. Los tres números se fijaron antes de mirar la serie.
- Evaluación: el recall con picos de 6 escalas es alto y con picos de 4, menor, como cabe
  esperar; la precisión es una cota inferior porque las fugas reales cuentan como falsas alarmas.
  Las alertas por cada 1 000 días sin tocar dicen cuántas veces al año sonaría el aviso al
  coordinador de riego.
- Límites: no puntúa las primeras ocho semanas ni los días sin lectura del contador; una sequía
  que sube el riego poco a poco no es un pico y no la ve.

## Ficha del método

- Serie, horizonte y tramos: kilos cosechados por mes de toda la red (temporada 12), con un
  horizonte de seis meses y dos tramos, el primer trimestre y el segundo.
- Método: el mismo mes del año anterior multiplicado por el cociente entre lo cosechado en los
  últimos tres meses y en esos mismos meses del año anterior. Debería batir al estacional ingenuo
  cuando un año va mejor o peor que el anterior (más socios, una helada).
- Evaluación: MAE relativo por tramo frente al ingenuo; en el segundo trimestre el cociente
  pesa menos y la ventaja se reduce.
- Límites: un cambio de reglas (parcelas nuevas a mitad de año) rompe la comparación con el año
  anterior; con menos de dos años de historia no hay origen que evaluar.

## Regla de decisión del texto a SQL

Escrita antes de medir, con las n = 4 preguntas de prueba del conjunto (3 con respuesta y 1
rechazo): un traductor sobre la capa semántica de Huerta Común se pondría en manos de la junta
solo con a lo sumo 1 fallo de esas 4, y nunca en el rechazo. Con tan pocas preguntas, cada fallo
mueve mucho la exactitud: antes de fiarse, la junta escribiría más preguntas de prueba. Si no
llega, se amplían sus sinónimos mirando solo las preguntas de desarrollo y se vuelve a medir, y
si aun así no llega, la junta sigue pidiendo los informes al tesorero. `make texto-sql` validó
todas las preguntas de los dos conjuntos: la consulta semántica y la SQL escrita a mano dan lo
mismo en cada una.

## Base jurídica

Cada riego y cada cosecha están ligados a la parcela de un socio, así que sumarlos por día o por
mes ya es tratar datos personales (art. 4.2 del RGPD), aunque el resultado no los muestre. La base
es la del fin original: el artículo 6.1.b del RGPD, la relación de socio, que es un contrato y
incluye gestionar el riego y las cosechas de la red; vigilar el riego y planificar la cosecha es
un fin compatible con ese (art. 6.4). Lo que sale, los litros y kilos de toda la red, es anónimo
(considerando 26): no permite reconocer a ningún socio. Un agregado por parcela o por un barrio
con dos socios no lo sería. El texto a SQL podría responder por socio: solo para gestionar la
cuota y las parcelas, con la misma base; por eso el conjunto incluye rechazos para teléfonos y
deudas de socios.

## Reglamento de IA

Una mediana móvil con un umbral fijo y una corrección del año anterior probablemente no son
sistemas de IA (art. 3.1): siguen reglas escritas a mano. Si se tratasen como tales, ninguno de
los tres usos es una práctica prohibida ni está en los anexos I y III: por su finalidad (vigilar
riegos, planificar cosechas y consultar métricas) quedan sin obligaciones específicas, salvo la
transparencia del texto a SQL (artículo 50), que vale para quien interactúa con él, también la
junta: decir que la respuesta es automática y enseñar la consulta, como en el capítulo 17.
