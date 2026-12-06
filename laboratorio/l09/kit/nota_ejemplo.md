# Nota del cuadro de mando: Huerta Común (ejemplo de otro dominio)

Huerta Común es una red de huertos urbanos inventada: parcelas repartidas por barrios, socios que
las cultivan, riegos registrados por un contador en cada parcela y cosechas pesadas en la caseta.
Sus marts son `fct_riego`, `fct_cosecha`, `dim_parcela` y `dim_socio`, y su capa semántica tiene
las métricas `litros_riego` y `kilos_cosechados`. Esta nota no da ninguna cifra de sus datos: las
tuyas salen de `make panel`, `make rls` y `make alerta`.

## Actor y decisión

La coordinación de riego de cada barrio mira el panel cada lunes. Con él decide si abre turnos de
riego de más esa semana, a qué socios llama porque su parcela gasta mucho más que las vecinas y
si pide a la junta revisar el contrato de agua. Es un panel táctico: semanal, por barrio, y lleva
a acciones de la semana, no a la estrategia del año.

## Diseño del panel

Arriba, dos números: los litros de la última semana cerrada y los kilos cosechados en la
temporada, cada uno con su unidad en el título. Debajo, una línea de litros por mes y barrio (una
serie por barrio, cuatro en total) con su vista de tabla al lado, para leer las cifras exactas,
y unas barras de litros por parcela del último mes con su tabla. Quedó fuera una tarta del reparto
por cultivo: compara mal partes parecidas y las barras ya lo dicen. Los números enseñan las
métricas `litros_riego` y `kilos_cosechados` de la capa semántica.

## RLS

La dimensión es el barrio de `dim_parcela`. Las parcelas comunes de la caseta no tienen barrio:
ningún rol de barrio las ve, solo el lector y la junta, y está decidido así. `fct_cosecha` lleva el
barrio y su política lo usa directamente; `fct_riego` solo tiene `parcela_sk`, así que su política
busca el barrio en `dim_parcela` con una subconsulta. El dueño de las tablas (el usuario con el
que construye dbt) no pasa por las políticas salvo con FORCE ROW LEVEL SECURITY, y un
superusuario nunca: por eso ninguno de los dos sirve para probarla. La herramienta de paneles se
conecta con `huerta_lector`, que lo ve todo; para que la RLS sirviera a cada coordinación, cada
una tendría que conectarse con su rol (o la herramienta cambiar de rol por usuario). make rls no
deja nada; para que persista, iría en un post-hook de dbt que la vuelva a aplicar tras cada
construcción, porque dbt recrea las tablas.

## Alerta

Avisa a la coordinación de riego si el mes pasado se regó más que el tope del contrato de agua:
el umbral es el del contrato, no un valor sacado de los datos. Un falso positivo cuesta una
revisión de contadores que no hacía falta; un falso negativo, pagar el exceso de agua sin saber de
qué parcelas viene. Por eso se prefiere avisar de más. `make alerta` dice en cuántos meses
cerrados habría saltado: si saltara casi siempre, el tope estaría mal elegido o el consumo habría
cambiado, y la alerta dejaría de leerse.
