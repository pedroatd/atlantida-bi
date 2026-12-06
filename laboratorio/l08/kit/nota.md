# Nota de IA aplicada: <tu proyecto>

Una página. Sustituye cada `<…>`; `nota_ejemplo.md` tiene una resuelta de otro dominio.
`make comprobar` busca las cinco secciones de abajo, con su título, y que no les quede ningún
`<…>`. Es material para el proyecto final (L12).

## Ficha del detector

- Serie: <qué mide, de qué marts sale, con qué frecuencia y qué temporada>.
- Método: <cómo calculas el esperado, la escala y la puntuación, y el umbral, fijado de antemano>.
- Evaluación: <recall_k4, recall_k6, precision_k6 y alertas_por_1000_dias de make anomalias, y qué
  significan para quien recibiría las alertas>.
- Límites: <qué no detecta, qué hace con los huecos y cuánta historia necesita>.

## Ficha del método

- Serie, horizonte y tramos: <cuáles y por qué esos>.
- Método: <qué hace prever y por qué esperas que bata al estacional ingenuo>.
- Evaluación: <MAE y MAE relativo por tramo de make prevision; dónde bate al ingenuo y dónde no>.
- Límites: <qué no puede prever y cuándo dejarías de fiarte de él>.

## Regla de decisión del texto a SQL

<Escrita ANTES de medir: cuántos fallos le aceptarás a un traductor de texto a SQL sobre tu capa
semántica en el conjunto de prueba para ponerlo en manos de negocio, como «a lo sumo k fallos de
las n preguntas de prueba», con su n (con pocas preguntas, la exactitud va a saltos: con 4, de
0,25 en 0,25), y qué harás si no llega. Después, cuántas preguntas validó make texto-sql en cada
conjunto.>

## Base jurídica

<Para el uso que propones (quién usa qué resultado y para qué): ¿qué datos personales usa el
cálculo? Calcular un agregado a partir de filas de personas ya es tratarlos (art. 4.2 del RGPD):
¿con qué base del artículo 6.1, o con qué fin compatible según el 6.4, y por qué? ¿Es anónimo de
verdad lo que sale (considerando 26), o un agregado sobre muy pocas personas permitiría
reconocerlas?>

## Reglamento de IA

<Primero, ¿es un sistema de IA (art. 3.1 del Reglamento (UE) 2024/1689)? Si no lo es, di por qué
queda fuera. Si lo es, cómo clasificas tu uso por el enfoque por riesgo (práctica prohibida, alto
riesgo, obligaciones de transparencia o sin obligaciones específicas), por su finalidad y no por
la técnica, y qué obligación concreta tendría.>
