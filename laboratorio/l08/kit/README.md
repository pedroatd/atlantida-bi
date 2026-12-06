# Kit del laboratorio L8: IA aplicada a tu proyecto

Con este kit llevas a tu proyecto tres usos de la IA del capítulo 17, evaluados como allí: un
**detector de anomalías** sobre una serie de tu proyecto, evaluado por inyección de picos; un
**método de previsión**, evaluado con un *backtest* frente al estacional ingenuo; y el **conjunto
de evaluación de un texto a SQL** sobre la capa semántica que construiste en el L7. Cierras con
una **nota** con la ficha del detector y la del método, la regla de decisión del texto a SQL y la
base jurídica y la clasificación por el Reglamento de IA del uso que propones. Todo sobre la misma
base `proyecto` del kit del L3 y tu proyecto dbt del kit del L4.

El kit **no trae la solución de tu proyecto**: las plantillas de `plantillas/` llevan huecos
(`COMPLETA` y funciones que lanzan `NotImplementedError("completa …")`) y las copias junto a
`l8.yml` y las completas tú. El kit **solo lee**: cada conexión a tu base es de solo lectura, con
60 s como mucho por consulta, y `dbt parse` y MetricFlow trabajan sobre una copia temporal de tu
proyecto en `target/` de **este** kit. Ninguna orden escribe en tu base, en el kit del L4 ni fuera
de esta carpeta.

El zip se descomprime en una carpeta `l08-kit/`. Déjala **junto a `l03-kit/`, `l04-kit/` y
`l07-kit/`** (en la organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella
(`cd l08-kit`) para todas las órdenes. Si tus kits están en otro sitio, añade
`L3_KIT=$HOME/ruta/al/l03-kit`, `L4_KIT=$HOME/ruta/al/l04-kit` o `L7_KIT=$HOME/ruta/al/l07-kit` a
cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`). Del L3 solo se lee su `.env`
  (la conexión): no hacen falta `contrato.yml`, el esquema `raw` ni `_loaded_at`. Si cargaste con
  Airbyte (`raw_airbyte`, `_airbyte_extracted_at`), el kit sirve igual: solo lee tus *marts* y tu
  capa semántica.
- El kit del L4 con tu modelo construido (`make dbt` pasa) y, para el texto a SQL, la capa
  semántica del L7 en él (`models/semantic/`, con tus métricas). Sin el kit del L7 al lado ni
  `models/semantic/` en tu proyecto, `make comprobar` da un AVISO («haz antes la transferencia del
  L7») y se salta esa parte; las otras dos siguen.
- Una serie de tu proyecto con historia suficiente: para el detector, al menos cuatro temporadas
  (cuatro semanas en una serie diaria, cuatro años en una mensual), y bastantes más para que tu
  detector puntúe al menos 30 periodos; para la previsión, al menos dos temporadas más el
  horizonte. Puede ser diaria, semanal o mensual.
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, numpy, pandas, dbt y MetricFlow con
  las versiones exactas de `uv.lock` la primera vez que ejecutas una orden; necesita red esa vez).
  El kit no usa scikit-learn ni statsforecast: tu detector y tu método se escriben con numpy y
  pandas.

## Pasos

1. **Copia las plantillas** junto a `l8.yml`:

   ```bash
   # desde l08-kit/
   cp plantillas/detector.py plantillas/metodo.py plantillas/preguntas.yml .
   ```

   `make comprobar` dice ahora «sin completar» en cada parte: es lo esperado.

2. **Declara tus series en `l8.yml`.** Cada `sql` es una sola consulta `select` (o `with`) sobre
   tus *marts* que devuelve exactamente dos columnas, `fecha` y `valor`, con una fila por periodo
   (`group by` la fecha del periodo, como `date_trunc('month', …)::date`). Un periodo sin fila o
   con valor nulo es un hueco: llega como `NaN` a tus funciones, con un AVISO. `temporada` es el
   número de periodos de un ciclo: 7 en una serie diaria con ciclo semanal, 12 en una mensual
   con ciclo anual. Para la previsión, además, el `horizonte` (cuántos periodos prevés) y los
   `tramos` en los que mides el error (`{"1-7": [1, 7], "8-28": [8, 28]}`: del periodo 1, el
   siguiente al origen, al 7, y del 8 al 28).

3. **Escribe tu detector** en `detector.py`: `puntuar(serie, temporada)` devuelve un DataFrame
   con el mismo índice que la serie y las columnas `esperado`, `puntuacion` y `es_anomalia`.
   Puedes partir de tu pieza de la parte guiada, pero con el ciclo de tu serie. Pruébalo:

   ```bash
   # desde l08-kit/
   make anomalias
   ```

4. **Escribe tu método** en `metodo.py`: `prever(historia, horizonte, temporada)` devuelve una
   Series sin `NaN` con las `horizonte` fechas siguientes a la historia como índice. Pruébalo:

   ```bash
   # desde l08-kit/
   make prevision
   ```

5. **Construir y validar el conjunto de evaluación de tu texto a SQL (doble referencia).** En
   `preguntas.yml`, preguntas de negocio sobre tu capa semántica del L7, cada una con su `id`, su
   `conjunto` (`desarrollo` o `prueba`), el texto, la consulta semántica `esperada` (métricas,
   agrupación y periodo, o `rechazo`) y una `sql` escrita a mano sobre tus *marts* que responde a
   lo mismo. Las dos son referencias: el kit ejecuta la esperada con MetricFlow y tu `sql`, y
   tienen que dar lo mismo. Así tu conjunto queda listo para medir un traductor de texto a SQL (eso
   queda para el proyecto final); el kit no evalúa ninguno. Para ver qué tablas y columnas tienes,
   abre la consola de tu base con `make -C ../l03-kit psql` y usa `\dt marts.*` y
   `\d marts.<tabla>` (`\q` sale). La base se llama `proyecto`; `PROYECTO_DATOS`, en el `.env`
   del L3, es la carpeta de tus ficheros, no el nombre de la base. Antes de medir, escribe en tu
   nota la regla de decisión. Después:

   ```bash
   # desde l08-kit/
   make texto-sql
   ```

6. **Escribe tu nota** en `nota.md`, de una página (`nota_ejemplo.md` tiene una de otro dominio):
   la ficha del detector y la del método (qué hacen, con qué datos, cómo se evaluaron y sus
   límites), la regla de decisión del texto a SQL (como «a lo sumo k fallos de las n preguntas
   de prueba», con su n), la base jurídica del uso que propones y su clasificación por el
   Reglamento de IA (capítulo 17). Calcular un agregado a partir de filas de personas ya es
   tratar datos personales (art. 4.2 del RGPD) y necesita su base (art. 6.1, o un fin compatible
   según el 6.4); solo el resultado, si es anónimo de verdad, queda fuera (considerando 26). La
   clasificación empieza por si es un sistema de IA (art. 3.1 del Reglamento).

7. **Comprueba todo**:

   ```bash
   # desde l08-kit/
   make comprobar
   ```

## Lo que comprueba `make comprobar`

Una línea por comprobación (OK, AVISO o FALLO), con la parte, el fichero y la línea, y al final un
resumen con una línea por parte (`anomalias`, `prevision`, `texto_sql` y `nota`): OK, sin
completar o FALLA. Nunca muestra un valor de tus datos ni un secreto: da recuentos, proporciones y
errores agregados. Sale con 0 si nada falla.

- **`l8.yml`**: YAML válido, sin ningún `COMPLETA`; cada `sql`, una sola sentencia `select` o
  `with` sin nada que escriba; `temporada`, `horizonte` y `tramos` con sentido.
- **`anomalias`** (`make anomalias`): la serie tiene dos columnas, `fecha` y `valor`, una fila por
  periodo y una frecuencia regular (diaria, semanal o mensual); AVISO por los huecos y si la
  temporada no es la habitual de esa frecuencia. Después, tu `puntuar`:
  - devuelve el DataFrame pedido;
  - es determinista (dos llamadas con la misma serie dan lo mismo);
  - **no mira el futuro**: con los valores posteriores a un periodo cambiados, ni ese periodo ni
    los anteriores cambian de esperado, puntuación ni alerta;
  - con picos inyectados de 4 y 6 veces una escala robusta de tu serie (1,4826 × la MAD de sus
    diferencias de una temporada) en el 2 % de los periodos que puntúa, cinco veces con semilla
    fija: `recall_k4`, `recall_k6`, `precision_k6` (una cota inferior: tus anomalías naturales
    cuentan como falsas alarmas) y `alertas_por_1000_dias` en la serie sin tocar.
- **`prevision`** (`make prevision`): un *backtest* con los últimos 24 orígenes, de uno en uno
  hasta el último que deja ver el horizonte entero (así caen en todas las fases del ciclo, no
  siempre en el mismo mes), con al menos dos temporadas de historia antes del primero. `prever`
  recibe **solo** la historia anterior a cada origen. Es FALLO si devuelve otro índice, algún
  `NaN`, tarda más de 10 s en un origen, no es determinista (dos llamadas con la misma historia
  dan previsiones distintas) o **mira el futuro de la serie del kit** (con los valores
  posteriores a cada origen cambiados en esa serie, en memoria, su previsión cambia). Lo que no
  puede ver: un `prever` que lee el futuro de tu base, de un fichero o de otra copia de la serie
  no cambia con eso; también es mirar el futuro. Después, por tramo, el MAE de tu método y el
  del estacional ingenuo (repetir el último ciclo observado) sobre los mismos periodos, y el MAE
  relativo (por debajo de 1, lo bates). Un MAE de 0 no es un FALLO; un MAE relativo casi 0 (por
  debajo de 1e-6) es un AVISO: sospechosamente perfecto, ¿lee valores futuros de fuera de la
  serie?
- **`texto_sql`** (`make texto-sql`): la forma de `preguntas.yml` (`id` único; `conjunto`;
  `pregunta`; `esperada` con `metricas`, `agrupar_por`, `periodo` y, si quieres, `orden` y
  `limite`, o `rechazo`; y `sql`, salvo en los rechazos) y los mínimos: 6 preguntas, 2 de
  desarrollo y 2 de prueba con respuesta (los rechazos no cuentan), 1 rechazo y 1 agrupada por
  una dimensión además del tiempo. Cada `sql` es una sola consulta `select` o `with` que no
  escribe ni cambia la sesión (nada de `set_config`). Después,
  cada esperada con MetricFlow (`mf query --csv`, por `mf_sin_red.py`, que no pregunta a PyPI) y
  cada `sql` en la sesión de solo lectura: las mismas columnas (por nombre si coinciden, si no por
  posición), las mismas filas una vez ordenadas y los números con una tolerancia relativa de
  1e-9. Da la validación por ejecución de cada conjunto: la fracción de sus preguntas cuyas dos
  referencias coinciden. No es la exactitud por ejecución de un traductor (aquí no hay ninguno):
  con OK vale siempre 1. Una que no coincide es un FALLO: una de las dos está mal.
- **`nota`**: sus cinco secciones con su título (`## Ficha del detector`, `## Ficha del método`,
  `## Regla de decisión del texto a SQL`, `## Base jurídica` y `## Reglamento de IA`), sin
  ningún `<…>` y con algo escrito; la base jurídica cita el artículo 6 del RGPD y la clasificación
  dice en qué nivel pones tu uso, o que no es un sistema de IA (art. 3.1).
- **`secretos`**: ningún fichero del kit contiene el valor de una contraseña, una sal o una clave
  de API de los `.env` del L3 y del L4 o del entorno, una URL con usuario y contraseña ni, en un
  YAML, una clave secreta con un valor escrito, tampoco dentro de un texto o de un literal de una
  `sql` (`password=…`, `pwd:…`, `contraseña=…`, `clave=…`). Dice el fichero y la línea, nunca
  el valor. Tiene un límite: con «: » detrás de la palabra solo marca valores con cifras o
  signos, y no marca una unión entre columnas en el código de la `sql` (`a.clave = b.clave`);
  no confíes en él para escribir contraseñas en ningún fichero.

## Las otras órdenes

- `make anomalias`, `make prevision` y `make texto-sql` comprueban cada parte por separado (lo
  mismo que esa parte de `make comprobar`), para ir más rápido mientras escribes. `make texto-sql`
  es la más lenta: `dbt parse` y una consulta a MetricFlow por pregunta.
- `make` sin nada lista las órdenes.

## Cómo se define el periodo de una pregunta

`periodo` filtra la fecha de tus métricas (`metric_time`) entre su primer y su último día, ambos
incluidos: `"2031"` va del 1 de enero al 31 de diciembre de 2031; `"2030..2031"`, del 1 de enero
de 2030 al 31 de diciembre de 2031; `"2031-07"`, el mes de julio entero. Tu `sql` filtra igual
(`where fecha between date '2031-01-01' and date '2031-12-31'`) y agrupa por el mismo tiempo,
como fecha: `date_trunc('year', fecha)::date as metric_time__year`. Con las columnas en el orden
de MetricFlow (primero las de `agrupar_por` y después las métricas) o con sus mismos nombres,
la comparación es directa.

## Si algo falla

- **«sin completar»**: queda un `COMPLETA` en `l8.yml`, en `preguntas.yml` o un `<…>` en tu nota,
  o tu `puntuar` o tu `prever` aún lanza `NotImplementedError("completa …")`. La línea dice dónde.
- **«puntuar mira el futuro»** o **«prever mira el futuro»**: algo de tu función usa periodos
  posteriores: una ventana centrada (`rolling(center=True)`), un estadístico de la serie entera
  (su media, su desviación), un `bfill`, o, en el método, la serie del kit leída por otra vía que
  la historia que recibe.
- **AVISO «sospechosamente perfecto»**: el MAE relativo de un tramo sale casi 0. Lo normal es que
  tu `prever` lea el futuro de fuera (tu base, un fichero): el kit no lo ve de otra forma. Usa solo
  la historia que recibe.
- **«puntuar no es determinista»** o **«prever no es determinista»**: usas azar sin semilla fija
  (`np.random.default_rng()` sin número, un remuestreo, una simulación): dos llamadas con la
  misma serie dan resultados distintos. Fija la semilla.
- **«precision_k6 sin calcular»**: tu detector no dio ninguna alerta en la serie con picos (mira
  también su recall).
- **«lanza ValueError: pruébala a mano»**: tu función falla con tu serie. El kit no muestra el
  mensaje (podría llevar un valor de tus datos): ejecútala tú en `uv run python` con la serie.
- **«la serie es corta»** o **«tu detector puntúa N periodos»**: hace falta más historia, o tu
  detector pide demasiada antes de puntuar.
- **«hay fechas con hora»** o **«fechas repetidas»**: agrupa por el periodo en tu consulta.
- **«N filas con MetricFlow y M con tu sql»** o **«difiere en la columna …»**: una de las dos
  referencias está mal. Prueba la esperada con `make consultar` del kit del L7 y tu `sql` en
  `psql`; mira el periodo (los dos extremos incluidos) y la agrupación.
- **AVISO «haz antes la transferencia del L7»**: el texto a SQL necesita la capa semántica del
  L7 en tu proyecto del L4.
- **«no se pudo conectar»**: levanta tu base con `make base` en el kit del L3.
