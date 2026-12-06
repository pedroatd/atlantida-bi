# Nota de orquestación de ejemplo: una red de bicicletas compartidas (dominio ficticio)

Un ejemplo de la forma de la nota, en un dominio que no es el tuyo: «Rueda», una red de
bicicletas compartidas, con sus estaciones, sus bicicletas y los viajes de una estación a otra.
Tu nota decide por tu proyecto: copiar esta, con otros nombres, no es una nota tuya.

## Grafo

- Assets de carga: 3, uno por tabla del contrato del L3 (`estacion`, `bicicleta`, `viaje`);
  modelos de dbt: 3 de *staging*, 1 *snapshot* y 3 de `marts` (`dim_estacion`, `dim_bicicleta`
  y `fct_viaje`). Todas las tablas cargadas se modelan.
- Linaje: en el proyecto dbt de Rueda la fuente se llama `operador` (el sistema de la empresa
  que gestiona los anclajes), así que sin traductor dbt nombraría `operador/viaje` a lo que la
  carga deja en `raw/viaje`, y habría dos grafos. El traductor da a cada fuente la clave de su
  asset de carga y agrupa los modelos por la carpeta del proyecto dbt (`staging`, `marts`, y
  `historico` para el *snapshot*).

## Cadencia

| Tabla | Latencia | Cron | Zona | Por qué |
|---|---|---|---|---|
| `estacion` | 1 día | `5 6 * * *` | Europe/Madrid | Se abren y cierran estaciones pocas veces al mes: basta con tenerlas antes de que salgan las furgonetas. |
| `bicicleta` | 1 día | `5 6 * * *` | Europe/Madrid | Las altas y bajas del taller no corren prisa. |
| `viaje` | 1 hora | `5 * * * *` | Europe/Madrid | Las furgonetas de reparto rellenan durante el día las estaciones que se vacían: con los viajes de hace una hora saben adónde ir. |

Manda `viaje`: una sola carga trae las tres tablas, así que la planificación de cada hora trae
también las otras dos, más a menudo de lo que piden. Son pequeñas (unas 200 estaciones y 3000
bicicletas) y recargarlas cada hora no cuesta nada; si un día `viaje` dejara de necesitarse cada
hora, la cadencia de las otras dos ya está dicha.
El minuto 5 deja que el operador termine de escribir la hora anterior.

## Job y planificación

- Job `cada_hora`: los grupos `raw`, `staging`, `historico` y `marts`, que son las capas que
  pone el traductor. El grupo `pruebas`, donde el equipo de datos deja modelos a medio hacer,
  queda fuera: no tiene que correr cada hora ni romper el reparto.
- Planificación `reparto_diurno`: `5 * * * *` en `Europe/Madrid`. El día del cambio de hora hay
  una corrida de menos (marzo) o una de más (octubre); como la carga es idempotente, la de más
  no duplica nada. Arranca detenida: la red cierra de diciembre a febrero y se activa al abrir
  la temporada.

## Reintentos e idempotencia

- `retry_policy`: 1 reintento a los 5 minutos, sin espera creciente. Con una corrida cada hora,
  si el reintento también falla, la siguiente corrida trae lo que faltaba; más reintentos se
  meterían en la hora siguiente. Un fichero del operador con otro formato no se arregla
  reintentando: falla, y el aviso llega en la misma hora.
- Idempotencia: `estacion` y `bicicleta` se reemplazan enteras (son pequeñas); `viaje` hace
  `merge` sobre `viaje_id`, porque cada carga pide también los últimos 15 minutos de la hora
  anterior, por si llegaron tarde. Dos ejecuciones seguidas dejan los mismos recuentos en `raw`.

## Vigilancia

- Sensor sobre `fct_viaje`: espera a que se materialice y entonces lanza el aviso a las
  furgonetas con las estaciones vacías. Lo que vigila es el evento que le importa al reparto (un
  `fct_viaje` nuevo), no la hora: si una corrida llega tarde, el aviso sale tarde, pero nunca
  con los viajes de la hora anterior. Con una política de frescura se enteraría el equipo de
  datos, no quien conduce la furgoneta.

## Decisiones y limitaciones

- Si una corrida tarda más de una hora, la siguiente empieza con ella en marcha. El comprobador
  no lo ve; habría que limitar la cola a una corrida de este job.
- El sensor no avisa si no llega ningún `fct_viaje`: un día sin corridas no lanza nada. Es la
  limitación de vigilar el evento en vez del tiempo.
- Las bicicletas dadas de baja desaparecen de `raw` al reemplazar la tabla: el *snapshot*
  conserva su historia.
