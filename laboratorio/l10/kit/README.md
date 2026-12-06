# Kit del laboratorio L10: el cuadro de mando narrativo de tu proyecto

Con este kit llevas a tu proyecto las tres piezas que construyes en la parte guiada con la
aplicación Dash de la plataforma, **con las mismas firmas**: la **bala** de cada criterio
principal (capítulo 18, «Gráfico de bala»), la **sensibilidad** del *what-if* a su supuesto
(capítulo 17, «Simulación *what-if*») y el párrafo de **cautelas** que cierra el informe para la
dirección (capítulo 19). Cierras con una **nota** con el actor y la decisión, por qué la bala, tu
supuesto del *what-if* y su margen, el informe para la dirección de tu proyecto (con su idea
principal en una frase) y tus respuestas de la parte guiada. Todo sobre la misma base `proyecto`
del kit del L3, con los *marts* de tu L4 y la `definicion.yml` de tu proyecto (la del L12).

El kit **no trae la solución**: `piezas.py` lleva cinco huecos (`# COMPLETA:`) que completas tú;
puedes partir de tu solución de la parte guiada, cambiando solo los `import` (las utilidades del
kit están en `comun.py`). `pruebas_piezas.py` tiene las mismas reglas que las pruebas de la parte
guiada, con datos de Huerta Común, una red de huertos urbanos inventada; no las cambies. El kit
**solo lee**: cada conexión a tu base es de solo lectura, con 60 s como mucho por consulta, y
ninguna orden escribe fuera de esta carpeta (lo que sale de tus datos va a `salida/`, que git
ignora).

El zip se descomprime en una carpeta `l10-kit/`. Déjala **junto a `l03-kit/`** (en la
organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella (`cd l10-kit`)
para todas las órdenes. Si tu kit del L3 está en otro sitio, añade `L3_KIT=$HOME/ruta/al/l03-kit`
a cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`). Del L3 solo se lee su `.env`
  (la conexión): no hacen falta `contrato.yml`, el esquema `raw` ni `_loaded_at`. Si cargaste con
  Airbyte, el kit sirve igual: solo lee tus *marts*.
- Tus *marts* del L4 construidos y una consulta que dé, para cada KPI de tus criterios, su valor
  en el periodo base y en el evaluado.
- La `definicion.yml` de tu proyecto, la del L12 (KPI, objetivos, criterios, pesos y línea base),
  completa: compruébala antes con el kit del L12. Si aún no la tienes, parte de su plantilla
  (`plantilla/definicion/definicion.yml` del kit del L12); este kit solo lee los KPI (`id`,
  `nombre` y `unidad`) y los objetivos (`id`, `enunciado`, `linea_base` y `criterios`).
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, Dash, Plotly, pandas, psycopg y PyYAML
  con las versiones exactas de `uv.lock` la primera vez que ejecutas una orden; necesita red esa
  vez). Las figuras que escribe el kit llevan Plotly dentro: se abren sin red.

## Pasos

1. **La declaración (`l10.yml`).** La ruta de tu `definicion.yml`; los umbrales del semáforo (los
   de la parte guiada son un punto de partida); en `valores.sql`, una sola consulta `select` o
   `with` que devuelve `kpi`, `base` y `actual`, una fila por KPI de tus criterios (con `base`
   nula, el kit usa la `linea_base` del objetivo); y en `whatif`, tu palanca y tu resultado (sus
   nombres y una consulta con sus valores actuales, `palanca` y `resultado`), tu elasticidad
   supuesta y su margen. La palanca es un precio por unidad que decide el responsable (un precio,
   una tarifa, una cuota, un precio de entrada…), porque el modelo del kit es resultado =
   palanca × volumen, con una elasticidad negativa. Si tu proyecto no tiene un precio así,
   escribe `whatif: null` y explica por qué en tu nota. La cabecera de
   `l10.yml` trae el ejemplo de Huerta Común. Los textos con «: » van entre comillas.

2. **La bala (`filas_bala` y `figura_bala`).** Una fila por criterio principal, con la meta y las
   bandas de progreso en las unidades de su KPI, y una bala por fila. Compruébala con `make
   bala`: ejecuta sus pruebas y, con tus datos, sus reglas, y escribe `salida/scorecard.html`.

3. **La sensibilidad (`banda` y `conclusion`).** El *what-if* del kit tiene la forma del de la
   parte guiada: el volumen responde a la palanca con una elasticidad constante y el resultado es
   palanca × volumen. `banda` lo repite para cada elasticidad del rango (tu supuesto ± el margen) y
   `conclusion` dice si el resultado sube, baja o depende del supuesto. Compruébala con `make
   sensibilidad`: escribe `salida/sensibilidad.html` y te dice en la terminal la conclusión para
   una subida y una bajada del 10 % de tu palanca. Si tu supuesto ± el margen se sale de
   [−3, 0], el rango se recorta a esos límites y un AVISO lo dice.

4. **El informe (`cautelas`).** El párrafo «Lo que no se puede afirmar todavía»: lo provisional,
   lo que no tiene dato, los objetivos con un guardarraíl incumplido y las frases fijas, sin
   atribuir causas. Compruébalo con `make informe`: escribe `salida/informe.md`, el borrador del
   informe para la dirección de tu nota.

5. **La nota (`nota.md`).** Sustituye cada `<…>`. En «Informe para la dirección», la línea `Idea
   principal:` lleva una sola frase. `nota_ejemplo.md` tiene una resuelta de Huerta Común. Si
   haces la transferencia sin la plataforma de Atlántida, la sección de la parte guiada dice «No
   aplica» y por qué.

6. **`make comprobar`**, hasta que todas las partes den OK (un AVISO no es un fallo). Es lo que entregas para el L12, en la
   carpeta `cuadro-de-mando/` de tu proyecto (copia `l10.yml`, `piezas.py` y `nota.md`).

7. **(Opcional) `make app`**: tu cuadro de mando en Dash, con tres pestañas (*scorecard*,
   *what-if* e informe), en `http://127.0.0.1:8051` (o el puerto de `make app PUERTO=8052`). Solo
   escucha en tu equipo; `Ctrl+C` lo para.

## Lo que comprueba `make comprobar`

| Parte | Qué comprueba |
|---|---|
| `l10.yml` | YAML válido, sin ningún `COMPLETA`; la definición, el semáforo, `valores.sql` (solo `select` o `with`) y el *what-if* (o `null`); el puerto de la aplicación |
| bala | tus `filas_bala` y `figura_bala` con sus pruebas (`test_bala_*`); con tus datos, una fila por criterio principal en orden, la meta y las bandas de progreso coherentes con la regla del índice de logro y una subfigura por fila. AVISO si `valores.sql` no trae un KPI de tus criterios o lo trae sin `actual`, si trae una columna que el kit no usa y si un criterio principal no tiene base |
| sensibilidad | tus `banda` y `conclusion` con sus pruebas (`test_sensibilidad_*`); con tu *what-if*, una fila por cambio de la palanca (de −20 % a +20 %), cada una con el mínimo, el central y el máximo del rango, 0 sin cambios y la conclusión con la regla del signo. AVISO con `whatif: null`, que dice si esa sección de tu nota tiene texto (no si la razón es buena), y si el rango se recorta |
| informe | tu `cautelas` con sus pruebas (`test_informe_*`); con tus datos, el título, las frases fijas al final (con `whatif: null`, basta la de las causas), cada provisional, cada KPI sin dato y cada guardarraíl incumplido nombrados, sin vocabulario causal y siempre igual |
| nota | las cinco secciones, con su título y algo escrito (la de la parte guiada puede decir «No aplica»), sin los huecos `<…>` de la plantilla, y la idea principal en una sola frase |
| secretos | ningún valor secreto del `.env` ni del entorno, ni una contraseña escrita, en los ficheros del kit: dice el fichero y la línea, nunca el valor |

Ningún mensaje muestra un valor de tus datos: dicen la parte, el fichero, la línea, la función,
la prueba, el objetivo, el KPI y la regla. Tus resultados están en `salida/` y la conclusión de
tu *what-if*, en la terminal de `make sensibilidad`. Para comprobar sin tu base (tus piezas con
sus pruebas, `l10.yml` y tu nota): `uv run --locked python comprobar_l10.py --sin-base`.

## Si algo falla

- **FALLO no encuentro …/l03-kit/.env**: descomprime el kit junto a `l03-kit/` o di dónde está
  (`make comprobar L3_KIT=$HOME/ruta/al/l03-kit`).
- **no se pudo conectar**: levanta tu base (`make base` en `l03-kit`).
- **sin completar: l10.yml, línea N: escribe …**: a esa línea le queda el `COMPLETA` de la
  plantilla; cámbialo por lo tuyo (un dato tuyo que lleve «COMPLETA» dentro, como un estado
  `'COMPLETADO'`, no cuenta).
- **sin completar: piezas.py, línea N: completa …**: esa función aún tiene su hueco; cuando la
  completes, borra su marca `# COMPLETA:`.
- **piezas.py no carga**: el fichero y la línea del error (de sintaxis, un nombre que no
  existe…); ninguna parte se comprueba hasta arreglarlo.
- **no encuentro definicion.yml**: la ruta de `definicion` de `l10.yml` es relativa a esta
  carpeta (o empieza por `$HOME`); el mensaje dice cómo la ha leído el kit.
- **a la consulta le faltan las columnas …**: nómbralas con `as` (`select … as kpi, … as base,
  … as actual`).
- **el puerto … está ocupado**: otra aplicación (quizá otro `make app`) lo usa; ciérrala o usa
  `make app PUERTO=8052`.
