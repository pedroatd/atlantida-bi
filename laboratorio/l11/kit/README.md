# Kit del laboratorio L11: el cierre del ciclo en tu proyecto

Con este kit llevas a tu proyecto las tres piezas que construyes en la parte guiada con la
plataforma de Atlántida, **con los mismos nombres y el mismo orden de parámetros**, una por
transición del ciclo: la **alerta** (medida → *insight*: tu regla en cada mes cerrado y su fatiga;
capítulo 18, «Alertas y umbrales»), la **acción** (*insight* → acción: el plan del lote que tu
acción escribiría, sin lo que ya está y sin tocar las unidades de control; capítulos 13 y 20) y
el **impacto** (acción → medida: el efecto con su tendencia previa, sus placebos y sus solapes;
capítulo 20). Cierras con una **nota** que es material del L12. Todo sobre la misma base
`proyecto` del kit del L3, con los *marts* de tu L4 y la `definicion.yml` de tu proyecto (la del
L12).

El kit **no trae la solución**: `piezas.py` lleva cinco huecos (`# COMPLETA:`) que completas tú;
puedes partir de tu solución de la parte guiada, cambiando los `import` (las utilidades del kit
están en `comun.py`) y los nombres que el kit dice de otra forma (los dice `piezas.py`: hoteles →
unidades, por ejemplo). `estimar` tiene una rama más que en la guiada, `grupo_control`, porque el
L12 admite ese método. `pruebas_piezas.py` tiene las mismas reglas que las pruebas de la parte
guiada, con datos de Huerta Común, una red de huertos urbanos inventada; no las cambies.

El kit **solo lee tu base**: cada conexión es de solo lectura, con 60 s como mucho por consulta.
Lo que escribe va a `salida/` (que git ignora), también tu **destino de prácticas**,
`salida/destino.sqlite`: un fichero de esta carpeta con las tablas `regla` y `marca` (las
columnas del PMS de la parte guiada), su `auditoria` y su `reloj`, donde `make accion ESCRIBIR=1`
escribe el lote de tu acción como el *reverse ETL* de la guiada escribe en el PMS de prácticas.
Nunca se escribe en tu base ni fuera de esta carpeta.

El zip se descomprime en una carpeta `l11-kit/`. Déjala **junto a `l03-kit/`** (en la
organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella (`cd l11-kit`)
para todas las órdenes. Si tu kit del L3 está en otro sitio, añade `L3_KIT=$HOME/ruta/al/l03-kit`
a cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`). Del L3 solo se lee su `.env`
  (la conexión): no hacen falta `contrato.yml`, el esquema `raw` ni `_loaded_at`. Si cargaste con
  Airbyte, el kit sirve igual: solo lee tus *marts*.
- Tus *marts* del L4 con una serie mensual de tus KPI (para la alerta) y una serie diaria o
  mensual por unidad del KPI de éxito de tu acción (para el impacto), de más de un año: la regla
  de deterioro y el impacto se comparan con el año anterior. Con menos de 13 meses, una regla de
  deterioro no tiene referencia: usa una de umbral.
- La `definicion.yml` de tu proyecto, la del L12, con sus KPI y sus acciones (`id`, `inicio`,
  `ventana_dias`, `metodo_evaluacion`, `kpi_exito`, `criterio_exito` y `guardarrailes`):
  compruébala antes con el kit del L12.
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, pandas, psycopg y PyYAML con las
  versiones exactas de `uv.lock` la primera vez que ejecutas una orden; necesita red esa vez).

## Pasos

1. **La declaración (`l11.yml`).** La ruta de tu `definicion.yml`; en `valores.sql`, una consulta
   `select` o `with` con `periodo_id` (el mes), `ambito` (el código de cada unidad o `TOTAL`),
   `kpi`, `valor` y `muestra`; tu `regla`; tu `accion` (de qué tipo es, qué escribe, la unidad del
   ejercicio, sus candidatos y tus unidades de control); y tu `impacto` (la acción que mides, sus
   grupos y la serie de su KPI). La cabecera de `l11.yml` trae el ejemplo de Huerta Común. Los
   textos con «: » van entre comillas.

2. **La alerta (`historial` y `fatiga`).** Tu regla en cada mes cerrado y cuántas veces saltaría.
   Compruébala con `make alerta`: ejecuta sus pruebas y, con tus datos, sus reglas; escribe
   `salida/historial.csv` y te dice en la terminal «salta en k de n», con el aviso si nunca salta
   o salta demasiado. Justifica el margen en tu nota por el coste de cada error, nunca para que la
   regla salte.

3. **La acción (`planificar`).** `make accion` arma un lote de ejercicio (rotulado `EJERCICIO`, en
   la unidad de `accion.unidad`): no depende de que tu regla salte. La guarda del kit juzga el
   plan de tu pieza antes de escribir; simulado, dice si escribiría filas y deja el detalle en
   `salida/accion.md`. Después: `make accion ESCRIBIR=1` lo escribe en tu destino de prácticas;
   repítelo para ver que no duplica nada; `make accion-estado` lista tus lotes, y
   `make revertir LOTE=… ESCRIBIR=1` deshace uno. `make destino-nuevo ESCRIBIR=1` vacía el destino
   y empieza otra época (la auditoría se queda; un lote de otra época se marca como obsoleto con
   `make revertir LOTE=… ESCRIBIR=1 OLVIDAR=1`). El mes del nombre del lote es el del reloj del
   destino (cuándo lo ejecutas), no el de tus datos. En una marca, `unidad` es `TOTAL` y
   `sql_candidatos` trae la `unidad` de cada individuo si tu acción se mide con control: la guarda
   no deja marcar a nadie de tus unidades de control, aunque su `grupo` diga `tratamiento`. Si
   `salida/destino.sqlite` se daña, `make destino-nuevo ESCRIBIR=1` lo guarda aparte y crea otro.

4. **El impacto (`estimar` y `solapes`).** Escribe en tu nota los solapes de tu acción **antes**
   de mirar el efecto. `make impacto` escribe `salida/impacto.md`: el efecto, la tendencia previa
   (el mismo estimador entre los dos años anteriores), los placebos en fechas ficticias (cada 28
   días, sin las ventanas en que otra de tus acciones puede mover el KPI, como la plataforma), el
   error placebo, el intervalo efecto ± 2 · la mayor de la tendencia previa (en valor absoluto) y
   el error placebo (la regla del doble del capítulo 20: excluye el 0 solo si el efecto es
   concluyente; no es un intervalo de confianza), los solapes y la decisión del capítulo 20, con
   un bloque listo para `resultados/evaluacion.yml` del L12 (completa allí `verdad` y
   `recuperado`). El kit no sabe a qué unidades tratan tus otras acciones: las cuenta en todas.
   Los KPI que puede mover cada una son su KPI de éxito y los de sus guardarraíles (la plataforma
   añade los que comparten métricas base): si otra acción mueve tu KPI por otra vía, dilo en tu
   nota. Con una serie mensual, las fechas ficticias, a 28 días unas de otras, comparten casi
   todos sus meses: los placebos no son independientes y el error placebo es orientativo; dilo en
   tu nota. Con un `criterio_exito` de tipo
   umbral, el kit mide solo el nivel del KPI en la ventana (sin antes, tendencia previa ni
   placebos): no es un efecto, y el bloque deja el método por completar. `resultados/evaluacion.yml`
   lo crea `make preparar` del kit del L12 en tu proyecto del L0 (un repositorio git con
   `proyecto.yml`, con el kit en `laboratorios/l12-kit/`); si tu carpeta no lo es, copia a mano
   `plantilla/resultados/evaluacion.yml` del kit del L12 a `resultados/`.

5. **La nota (`nota.md`).** Sustituye cada `<…>`; en «Impacto», la línea `Solapes:` lleva las
   otras acciones que coinciden con la tuya (o «ninguno»). `nota_ejemplo.md` tiene una resuelta
   de Huerta Común. Si haces la transferencia sin la plataforma de Atlántida, la sección de la
   parte guiada dice «No aplica» y por qué.

6. **`make comprobar`**, hasta que todas las partes den OK (un AVISO no es un fallo). Es lo que
   entregas para el L12: este kit, con tus `l11.yml`, `piezas.py` y `nota.md`, va en
   `laboratorios/l11-kit/` de tu proyecto.

## Lo que comprueba `make comprobar`

| Parte | Qué comprueba |
|---|---|
| `l11.yml` | YAML válido, sin ningún `COMPLETA`; la definición, `valores.sql`, la regla, la acción y el impacto, cada consulta solo `select` o `with` |
| alerta | tus `historial` y `fatiga` con sus pruebas (`test_alerta_*`); con tus datos, una fila por ámbito y mes cerrado del KPI de tu regla, con su referencia, su umbral, su muestra y si salta según la regla de la plataforma, y su fatiga coherente. FALLO si tu serie no tiene ningún mes con su año anterior (en deterioro); AVISO si trae una columna que el kit no usa |
| accion | tu `planificar` con sus pruebas (`test_accion_*`); con tus datos, el plan del lote de ejercicio pasa la guarda del kit (columnas y claves exactas, el lote, el reloj, las unidades de control protegidas, nada repetido) y trae todas las filas que pide tu acción; y el mismo lote con el reloj en el primer día de la evaluación de tu acción no toca ninguna unidad de control, aunque hoy ya se haya cerrado. Siempre simulado |
| impacto | tus `estimar` y `solapes` con sus pruebas (`test_impacto_*`); con tus datos, las identidades del método y el ejemplo de `piezas.py`, que fija su fórmula, los solapes coherentes con los tratamientos de tus acciones y la medida completa. AVISO con una sola unidad en el piloto o sin dos años antes de la ventana |
| nota | las cinco secciones, con su título y algo escrito (la de la parte guiada puede decir «No aplica»), sin los huecos `<…>` de la plantilla, y la línea `Solapes:` en «Impacto» |
| secretos | ningún valor secreto del `.env` ni del entorno, ni una contraseña escrita, en los ficheros del kit: dice el fichero y la línea, nunca el valor |

Ningún mensaje muestra un valor de tus datos: dicen la parte, el fichero, la línea, la función,
la prueba, la clave y la regla. Tus cifras están en `salida/` y en la línea «salta en k de n» de
`make alerta`. `make comprobar` no escribe en `salida/` ni en tu destino. Para comprobar sin tu
base (tus piezas con sus pruebas, `l11.yml` y tu nota): `uv run --locked python comprobar_l11.py
--sin-base`.

## Si algo falla

- **FALLO no encuentro …/l03-kit/.env**: descomprime el kit junto a `l03-kit/` o di dónde está
  (`make comprobar L3_KIT=$HOME/ruta/al/l03-kit`).
- **no se pudo conectar**: levanta tu base (`make base` en `l03-kit`).
- **sin completar: l11.yml, línea N: escribe …**: a esa línea le queda el `COMPLETA` de la
  plantilla; cámbialo por lo tuyo (un dato tuyo que lleve «COMPLETA» dentro, como un estado
  `'COMPLETADO'`, no cuenta).
- **sin completar: piezas.py, línea N: completa …**: esa función aún tiene su hueco; cuando la
  completes, borra su marca `# COMPLETA:`.
- **piezas.py no carga**: el fichero y la línea del error; ninguna parte se comprueba hasta
  arreglarlo.
- **no encuentro definicion.yml**: la ruta de `definicion` de `l11.yml` es relativa a esta
  carpeta (o empieza por `$HOME`); el mensaje dice cómo la ha leído el kit.
- **a la consulta le faltan las columnas …**: nómbralas con `as`.
- **ningún mes cerrado de tu serie tiene el mismo mes del año anterior**: tu regla de deterioro
  no tiene con qué compararse; amplía `valores.sql` o usa una regla de umbral.
- **la guarda del kit rechaza el plan**: la regla que incumple tu `planificar`; nada se escribe.
- **salida/destino.sqlite está bloqueado**: ciérralo en el otro programa que lo tiene abierto;
  **no se puede leer**: rehazlo con `make destino-nuevo ESCRIBIR=1` (guarda el dañado aparte).
- **«controles» está vacío** o **no trae todas las unidades de impacto.grupos.control**: tu acción
  se mide con control; pon en `accion.controles` esas unidades, que el lote no toca.
- **ese lote es de otra época del destino**: vaciaste el destino con `make destino-nuevo`; márcalo
  como obsoleto con `make revertir LOTE=… ESCRIBIR=1 OLVIDAR=1`.
