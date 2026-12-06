# Inteligencia artificial en BI

Este directorio reúne lo que la plataforma hace con aprendizaje automático y con modelos de
lenguaje: leer las reseñas de los huéspedes, completar un dato que falta, prever la ocupación,
detectar días raros, agrupar huéspedes por comportamiento y responder preguntas de negocio en
lenguaje natural (capítulo 17 del manual). Cada pieza se evalúa y se documenta con sus límites:
un modelo sin una medida honesta de cuánto se equivoca no sirve para decidir.

## Qué hace y en qué modo

| Pieza | Qué produce | Dónde queda |
|---|---|---|
| Reseñas | aspectos mencionados y tono de cada reseña | `ml.resena_aspecto`, `ml.resena_sentimiento` |
| Imputación | recomendación estimada de las reseñas que no la traen (solo análisis) | `ml.resena_sentimiento` |
| Previsión | ocupación de los próximos tres meses con su *backtest* | `ml.prevision_ocupacion` |
| Anomalías | días raros de los KPI diarios | `ml.anomalia_kpi` |
| Segmentación | grupos de huéspedes por comportamiento | `ml.segmento_huesped`, `ml.segmento_perfil` |
| Texto a SQL | respuesta a una pregunta de negocio con la capa semántica (`make preguntar`, sin escribir nada); su evaluación con el conjunto fijo, una fila por pregunta | `ml.texto_sql_resultado` (solo la evaluación) |

Todo lo que se mide de los modelos (métricas, intervalos, fichas) se publica en
`ml.evaluacion_modelo` y `meta.modelo_ia`.

**Modos.** Cada orden de IA empieza con una línea `Modo IA:` que dice qué se va a usar y por qué:

- **Sin LLM** (perfil `lite`, o `LLM_PROVIDER=ninguno`): todo funciona con reglas y modelos
  clásicos. Es el modo por defecto y el que usa la integración continua.
- **IA local** (perfil `ai`): Ollama, un servidor de modelos que corre en tu máquina, sin que
  ningún texto salga de ella (siempre que `OLLAMA_URL` apunte a tu propio equipo o al contenedor
  `ollama`: si lo apuntas a otra máquina, el texto redactado viaja hasta ella).
- **API externa** (`LLM_PROVIDER=openai` o `anthropic`, con `LLM_API_KEY` y `LLM_MODEL`): solo si
  lo fijas tú de forma explícita. Si falta alguna variable, se vuelve al modo sin LLM y se dice.

En ningún modo el LLM decide un KPI: los indicadores usan siempre el modelo clásico (véase más
abajo). `make ia-modo` muestra qué modo se usaría ahora mismo, sin hacer nada más.

Con el perfil `ai`, el LLM es el traductor por omisión de `make preguntar`. Para usar las reglas
aunque Ollama esté en marcha: `LLM_PROVIDER=ninguno make preguntar PROFILE=ai P="…"`. Si el LLM
no responde, agota el tiempo, no devuelve una consulta válida o rechaza la pregunta (el modelo
por omisión es muy pequeño y rechaza a menudo preguntas que las reglas entienden), `preguntar`
recurre a las reglas y lo dice en una nota; solo falla (código de salida 1) si el LLM falló y
tampoco las reglas pueden responder. Un rechazo del guardián (que no llega a ningún traductor) o
de las reglas tras el del LLM no es un fallo (código 0). `make ia-evaluar` mide el LLM solo, sin
este respaldo.

## Uso

Desde el directorio `platform/` (o con `make -C platform`):

| Orden | Qué hace |
|---|---|
| `make pipeline` | Carga, **clasifica las reseñas** y construye el almacén. dbt se ejecuta en dos tramos: primero lo que no depende de la IA; después de clasificar, lo que sí (el semáforo de aspectos y los KPI que lo usan). |
| `make ia` | Reseñas, imputación, previsión, anomalías y segmentación, y publica las métricas. |
| `make ia-modo` | Qué modo de IA se usaría y por qué. |
| `make preguntar P="¿Qué tres hoteles tuvieron mayor RevPAR en 2025?"` | Responde una pregunta de negocio y enseña la consulta y el SQL que generó. |
| `make ia-evaluar` | Evalúa el texto a SQL con un conjunto fijo de preguntas y publica las métricas. |
| `make ia-modelo PROFILE=ai` | Con el perfil `ai`: descarga el modelo de Ollama y comprueba que es la versión fijada. |
| `make historico` | Reconstruye todo desde cero; al terminar ejecuta `tras-historico` (clasifica las reseñas y reconstruye lo que depende de ellas). |

Tras `make reseed` (otra escala o semilla) ejecuta `make pipeline REINICIAR=1`: el texto de las
reseñas cambia y hay que volver a cargar y clasificar todo. Si no cambió ninguna entrada, el
segundo tramo de dbt se omite y la orden lo dice; `REINICIAR=1` lo ejecuta siempre.

En Dagster, los activos de IA forman el grupo `ia`; la corrida diaria (`pipeline_diario`) los
actualiza, el cierre mensual (`cierre_mensual`) recalcula la segmentación y el trabajo manual
`evaluacion_ia` repite las evaluaciones. El *check* `resenas_clasificadas` avisa si quedan
reseñas sin clasificar. Las preguntas y las órdenes de IA nunca modifican el almacén operativo.

**Perfil `ai`.** `make up PROFILE=ai` añade Ollama (puerto 11434 por defecto, `OLLAMA_PORT`) y
`make ia-modelo PROFILE=ai` descarga el modelo. Añade ~1,5 GB de RAM (ver «Memoria y tiempos») y,
la primera vez, descarga la imagen `ollama/ollama`, que ocupa unos 9,4 GB en disco (medido con la
0.40.1), más unos cientos de MB del modelo en el volumen `ollama-modelos`. `make down` y
`make reset` paran también Ollama aunque no pases `PROFILE=ai`; `make reset` borra además el
volumen del modelo (vuelve a descargarlo con `make ia-modelo PROFILE=ai`). La imagen no se borra:
quítala con `docker rmi ollama/ollama:0.40.1` si ya no la necesitas. El
modelo por defecto es `qwen2.5:0.5b`, el más pequeño que sirve para probar; su versión se fija
con `OLLAMA_MODELO_DIGEST` y si no coincide se vuelve al modo sin LLM. Para cambiar de modelo,
pon otro en `OLLAMA_MODEL` y su nuevo *digest* en `OLLAMA_MODELO_DIGEST`. Un modelo pequeño se
equivoca más, y las respuestas del LLM nunca deciden un KPI. Si `OLLAMA_MODELO_DIGEST` está vacío
no se comprueba la versión del modelo: la orden avisa y la ficha del LLM guarda el *digest* en
uso. La muestra de reseñas que se
clasifica con el LLM se acota con `IA_LLM_MAX_RESENAS`, `IA_LLM_MAX_EVALUACION` e
`IA_LLM_MAX_SEGUNDOS`, y corre fuera de los tramos de dbt para no retrasar el almacén. Si el LLM
falla, `make ia` cuenta cuántas reseñas se enviaron, cuántas fallaron y por qué, y deja de enviar
tras varios fallos seguidos.

## Privacidad del texto que se envía a un modelo de lenguaje

Las reseñas y las preguntas son texto libre y pueden traer datos personales. Antes de enviar
cualquier texto a un modelo de lenguaje (local o externo), `atlantida_ia.privacidad`:

1. normaliza el texto (Unicode NFKC: letras y cifras de ancho completo, ligaduras…) y redacta
   correos, enlaces, IBAN, tarjetas, pasaportes, DNI/NIE, teléfonos, nombres con sus apellidos y
   números de habitación, fechas de nacimiento y matrículas (los sustituye por `[CORREO]`,
   `[TELEFONO]`, `[NOMBRE]`, etc.). Un «a nombre de …» cuenta como indicio de nombre. Los
   nombres se reconocen por un cargo o un tratamiento delante («la camarera», «el señor», «D.ª»),
   por el puesto detrás («… de recepción») o porque están en el nomenclátor
   (`datos/nomenclator_nombres.csv`: los nombres que puede escribir el simulador, sin meses,
   lugares del caso ni palabras comunes);
2. comprueba que no quede ningún secreto del entorno (claves, tokens, la sal de los seudónimos),
   también en mayúsculas, con espacios o caracteres invisibles intercalados, ni una cadena de
   conexión a una base de datos; si queda alguno, no se envía nada.

La redacción es heurística: reduce el riesgo, no lo elimina. Se mide de tres formas y las cifras
se publican junto al resto de métricas de los modelos:

- recall y precisión en un conjunto sintético escrito a mano (`datos/privacidad_casos.csv`, con
  negativos difíciles como lugares, fechas o códigos de hotel);
- recall de los nombres del personal en el corpus de reseñas del curso y proporción de reseñas en
  las que se redacta algo más (falsos positivos);
- recall sobre todos los nombres del nomenclátor en una frase tipo.

Que el recall esté cerca de 1 en esos conjuntos es un mínimo, no una garantía: por eso el modelo
oficial es local y la API externa solo se usa si se pide expresamente. El conjunto sintético
incluye casos que el redactor no detecta (los límites 14 a 17): cuentan en `recall_total` y
aparte se publica `recall_detectables`, que los excluye. El texto que se envía sale con los datos
personales redactados de forma heurística, no libre de ellos: puede quedar alguno.

### Límites conocidos

Lo que el redactor **no** detecta hoy (o detecta a medias):

1. Nombres que no están en el nomenclátor y no llevan cargo, tratamiento ni puesto («Gracias a
   Iratxe»), y nombres escritos todo en mayúsculas («MARÍA de recepción»).
2. Correos ofuscados: «juan arroba gmail punto com», «juan(at)gmail(dot)com», «juan @ gmail.com».
3. Teléfonos en palabras o con separadores raros: «seis uno dos…», «612  345  678» (dos
   espacios), «612/345/678», «(922) 123 456», números de menos de nueve cifras.
4. DNI mal formados o pegados: «1234Z5678», «1234-5678Z», «12 345 678 Z», «DNI12345678Z», un DNI
   sin letra, o con una letra de otro alfabeto que se parece a la latina.
5. Choques entre clases que dejan restos: «es91 2100 … 1332» (IBAN en minúscula) queda como
   «es91 [TARJETA] 1332»; una tarjeta American Express o con puntos se toma por un teléfono y
   deja cifras sueltas.
6. Pasaportes en minúscula o con la palabra en otro idioma («passport AB1234567»).
7. Usuarios de redes sociales y enlaces sin esquema ni «www» («@juanperez_92»,
   «instagram.com/juanperez»).
8. Habitaciones abreviadas o sin la palabra «habitación» («hab. 512», «la 512 era ruidosa»).
9. Letras de otros alfabetos que se parecen a las latinas dentro de un nombre («Ϳuan»): NFKC no
   las convierte.
10. Guardián de secretos: compara el valor exacto y su forma plana (sin mayúsculas, espacios ni
    caracteres invisibles), pero no detecta un secreto invertido, recortado, con guiones Unicode
    o letras de otro alfabeto, ni ninguna otra transformación del valor.
11. Guardián de secretos: no detecta secretos codificados (base64, hexadecimal o percent-encoding
    de todos los bytes); sí el percent-encoding habitual de una URL.
12. Textos patológicos muy largos (decenas de miles de caracteres diseñados para ello) tardan
    segundos en redactarse; las reseñas reales tienen unos cientos.
13. Falsos positivos aceptados porque, ante la duda, gana la redacción: «Calle San [NOMBRE]»,
    «Hospital Santa [NOMBRE]», «[NOMBRE] dijo» (Pablo Neruda), un código de reserva con forma de
    pasaporte, una referencia con forma de DNI o una cifra de nueve dígitos (se toma por un
    teléfono).
14. Direcciones postales y códigos postales («Calle Mayor 5, 3ºB, 28013 Madrid»).
15. Datos de salud («mi hijo es celíaco»). Son una categoría especial de datos (art. 9 del RGPD).
16. Creencias religiosas («soy musulmán»), también categoría especial.
17. Otras categorías especiales (origen étnico, orientación sexual, afiliación política o
    sindical) y cualquier dato que dependa del contexto: el redactor solo aplica reglas simples.
    Por eso, con datos reales, el análisis de reseñas necesita su base jurídica (art. 6 del RGPD),
    una excepción del art. 9.2 si revela categorías especiales y, probablemente, una evaluación
    de impacto (art. 35); enviarlo a una API externa añade el contrato de encargo y, si los datos
    van a un tercer país, el régimen de transferencias.

## Reseñas: qué modelo es el oficial y por qué

Para extraer el tono y los aspectos (limpieza, ruido…) de cada reseña hay varios candidatos:
un modelo de reglas (léxico con negación), un modelo clásico (TF-IDF y regresión logística), el
clásico con las salidas de las reglas como rasgos y un LLM opcional. Se evalúan con el corpus
etiquetado (`datos/corpus_resenas`), que es sintético: cada reseña se compone con frases de
plantillas.

- **Por qué no basta con la validación.** Un modelo aprendido memoriza la redacción de las
  plantillas que ha visto: con reseñas nuevas de plantillas vistas acierta casi todo y con frases
  nuevas se hunde. Por eso el oficial se elige con **validación cruzada con plantillas fuera**
  (`atlantida_ia.validacion_cruzada`): cada pliegue reserva plantillas de cada tipo, se entrena
  sin ninguna reseña que las contenga y solo se puntúa lo que generaron. Los intervalos de
  confianza remuestrean plantillas, no reseñas: las reseñas de una plantilla no son
  independientes.
- **Regla de decisión, escrita antes de medir.** Aspectos: F1 de pares aspecto-polaridad; tono:
  F1 macro. Gana el más sencillo salvo que otro sea claramente mejor (intervalo de la diferencia
  pareada por encima de cero). El conjunto de prueba no decide nada: se publica como informe.
- **Línea base para no engañarse.** Copiar el tono de la reseña en cada aspecto puntúa alto,
  porque el generador hace eso muchas veces, pero no distingue un aspecto del tono general; por
  eso se publica también la exactitud en los aspectos «discordantes» (polaridad distinta del tono).
- **Resultado.** El oficial es el clásico con las salidas de las reglas como rasgos, para los
  aspectos y para el tono. El tono se puntúa solo en reseñas con todas sus plantillas reservadas:
  en las mixtas, las frases de plantillas vistas llevan el tono de la reseña y el modelo las ha
  memorizado. Los resultados están en `evaluacion/vc_resenas.json` y, con las fichas de cada
  modelo, en `ml.evaluacion_modelo` y `meta.modelo_ia` (una sola ficha oficial por tarea). El
  nombre del oficial no se escribe a mano: se pide a `atlantida_ia.modelos.oficial()`. Límites:
  en los aspectos neutros dentro de reseñas con tono marcado, el oficial tiende a copiar el tono
  y las reglas aciertan más; en las quejas de un aspecto dentro de reseñas que no son negativas,
  que es lo que enciende el semáforo, el oficial iguala o supera a las reglas (véase la métrica
  de quejas más abajo). Los intervalos del
  conjunto de prueba son optimistas (muchos tipos tienen una sola plantilla; se publica la
  fracción como `celdas_una_plantilla`).
- **Resultado negativo.** Aumentar los datos con copias en estilo informal (minúsculas, sin
  tildes) no aporta nada: el vectorizador ya normaliza eso. Se conserva el código, desactivado.

### Cómo se guardan y se evalúan

- **Qué se guarda.** `ml.resena_aspecto` (un aspecto y su polaridad por reseña) y
  `ml.resena_sentimiento` (tono). Nunca se guarda el texto: solo su **huella** (un resumen
  criptográfico). Una clasificación vale mientras coincidan la huella del texto y la versión del
  modelo; si resiembras, el texto cambia, la huella también y la reseña se vuelve a clasificar.
- **Corpus etiquetado.** El corpus con el que se evalúa se genera con `atlantida-sim etiquetado`:
  texto sintético con las etiquetas del propio generador. Se parte por **plantillas**: la
  validación usa reseñas nuevas de plantillas ya vistas y la prueba, **plantillas reservadas**
  (ninguna reseña de ellas se usó para entrenar). Nunca se entrena con la prueba.
- **Qué mide de verdad.** La evaluación mide cuánto se recupera la forma de escribir del
  generador, **no** el rendimiento con reseñas reales. Las aperturas, los cierres y los
  conectores se comparten entre conjuntos, así que la exactitud del tono no mide generalización.
  Los saludos y las despedidas dependen solo del tono y el modelo los memoriza: la medida del
  tono con ellos está inflada, y sin ellos es bastante menor. Además, las etiquetas se pueden
  reconstruir con el código del simulador; con reseñas reales no existe ese extractor y las
  cifras serían más bajas.
  Por eso se publican el número de plantillas distintas por aspecto (`n_plantillas_*`) y los
  intervalos de confianza por plantilla (`f1_mencion_micro_ic95_*`).
- **La métrica que explica el KPI.** El semáforo usa la polaridad media por aspecto, así que se
  mide su **sesgo** (diferencia entre la polaridad media predicha y la etiquetada, por aspecto).
  Como el semáforo se enciende con quejas, se publican también: `recall_queja_resena_no_negativa`
  y `precision_queja_resena_no_negativa` (de las quejas de un aspecto en reseñas que no son
  negativas, cuántas se encuentran y cuántas de las que se dicen son ciertas, en total y por
  aspecto) y `tasa_queja_falsa_resena_negativa` (con qué frecuencia se inventa una queja en un
  aspecto positivo de una reseña negativa). Si un corte no tiene casos, la fila no se publica.
  Cada métrica lleva la versión del modelo (`version_modelo`) con la que se midió. De las
  tablas derivadas, solo las de reseñas guardan `version_modelo`; las demás guardan el método o
  el modelo que las produjo.
- **Cortes y sesgo.** Las métricas se desglosan por estilo (informal o formal) y por número de
  aspectos de la reseña: si el modelo funciona peor en un corte, se ve.
- **Aumento de datos.** Se probó aumentar el entrenamiento con variantes por reglas y se decidió
  con la validación cruzada agrupada por plantilla (véase arriba).
- **Idioma.** El modelo es solo español, entrenado y evaluado solo en español: las reseñas en otro
  idioma se filtran y no se clasifican. Con datos reales, eso sesgaría el indicador de aspectos
  contra los huéspedes extranjeros.
- **Fichas.** Cada ficha de `meta.modelo_ia` lleva un `modo` corto: `sin_llm`, `llm_local` o
  `llm_externo`. La ficha del LLM guarda el *digest* del modelo.
- **Dónde vive el modelo.** El modelo clásico entrenado se guarda en el volumen `ia-modelos`
  (un fichero *pickle*, que no debe cargarse si no es de confianza: solo lo escriben `elt` y
  `dagster-codigo`). `make pipeline` solo clasifica; las métricas las publican `make ia` y Dagster.

Consulta de ejemplo (polaridad media de cada aspecto en toda la cadena, en los últimos 30 días
con reseñas, con el modelo oficial; se ejecuta con `make psql-dwh`):

```sql
select a.aspecto, round(avg(a.polaridad), 2) as polaridad_media, count(*) as menciones
from ml.resena_aspecto a
join meta.modelo_ia m
  on m.modelo = a.modelo and m.version = a.version_modelo and m.oficial and m.tarea = 'resenas'
join staging.stg_pms__resenas r on r.resena_id = a.review_id
where r.fecha_publicacion >= (select max(fecha_publicacion) - 30 from staging.stg_pms__resenas)
group by 1
order by 1;
```

Las fichas se consultan igual: `select modelo, tarea, version, oficial from meta.modelo_ia;` y
`select modelo, conjunto, corte, metrica, valor from ml.evaluacion_modelo where tarea = 'resenas';`.

## Imputación de la recomendación

Algunas reseñas no traen la recomendación (0 a 10). `recomendacion_imputada` la estima a partir
de la puntuación y del tono. Se publica cuánto se equivoca (error absoluto medio) y el sesgo del
imputador sobre el NPS (`sesgo_nps_imputador`: compara el NPS imputado con el real en las reseñas
reservadas, como si se imputaran todas; no es cuánto movería el NPS real). Su validez supone que
la recomendación falta al azar (MCAR), algo que con datos reales no se puede comprobar.
**Nunca entra en el NPS oficial**, que solo cuenta respuestas reales: queda aparte, para análisis.

## Semáforo de aspectos y objetivo O4

El indicador «días con un aspecto en rojo» usa la polaridad por aspecto del **modelo oficial**.
Sus parámetros (ventana, umbral, menciones mínimas y huecos máximos) están en
`platform/definicion/atlantida.yml`, la fuente única, y cambiarlos es una versión nueva del
documento y una fila en `meta.kpi_version`.

- **Umbral confirmado con el periodo base.** El umbral se confirma solo con el **periodo base**
  (antes de aprobar el documento), con un criterio de falsas alarmas; después se comprueba con el
  periodo evaluado cómo se comporta el semáforo, sin ajustar nunca el umbral. La línea base de O4
  se calcula al final, con el semáforo ya fijado. Los valores de umbral y de menciones mínimas
  se confirmaron a escala 1: a una escala pequeña hay pocas menciones y pueden salir falsas
  alarmas.
- **Dónde mirarlo.** El indicador por día, hotel y aspecto está en
  `marts_experiencia.exp_aspectos_diario`; el objetivo O4 y su criterio, en
  `marts_kpi.objetivo_logro` y `marts_kpi.objetivo_criterio`. El semáforo no está en la capa
  semántica, así que `make preguntar` no lo responde: consúltalo con `make psql-dwh`.
- **`version_modelo`.** El umbral vale para una versión del modelo. Si el oficial cambia, una
  prueba avisa y hay que volver a confirmarlo.
- **Rachas.** Se cuentan dentro del periodo evaluado, no arrastran días anteriores.
- **Después de `make historico`** se ejecuta `tras-historico`; después de `make reseed`,
  `make pipeline REINICIAR=1`.
- Con el semáforo calculado, O4 deja de estar `sin_datos`.

## Previsión

Tres métodos sobre la ocupación: *pickup* aditivo (lo que ya hay en cartera más lo que suele
entrar a esa distancia de la noche), AutoETS (suavizado exponencial sobre lo realizado) y el
estacional ingenuo (la misma noche de la semana anterior), que es la referencia que hay que
batir. El *backtest* publica el error medio por tramo de horizonte. «Hoy» es el reloj simulado,
no el del ordenador.

## Anomalías

Un detector robusto: compara cada día con la mediana del mismo día de la semana y mide la
distancia con una escala resistente a los picos. Como no se entrena, se evalúa **inyectando**
picos de tamaño conocido: se publican qué fracción encuentra (recall), la precisión (una cota
inferior, porque las anomalías naturales cuentan como falsas alarmas) y las alertas por cada mil
días en series sin tocar.


## Segmentación de huéspedes: sin atributos protegidos

Se agrupa con k-medias. El número de grupos se elige con la silueta (la más sencilla que no se
distingue de la mejor), se mide su estabilidad con remuestreos y se compara con el segmento
declarado en la ficha del huésped.

Los segmentos se calculan solo con variables de comportamiento (estancias, noches, gasto,
extras, antelación, reserva directa y cancelación). País, nacionalidad, mercado, idioma, edad,
fecha de nacimiento, género y segmento declarado no entran en el modelo ni en los perfiles. El
mercado y la edad se leen solo para una auditoría agregada (la V de Cramér entre segmento y
atributo, que mide si el comportamiento hace de variable sustituta) y nunca se usan como
variables de entrada. Si la V de Cramér llega a 0,3 hay que revisar el uso del segmento antes de
aplicarlo a precios o trato; `make ia` avisa y la ficha lleva `umbral_v_cramer` y
`revision_necesaria`. La reserva directa puede hacer de variable sustituta del mercado, y la
auditoría es lo que lo vigila.

## Texto a SQL: preguntas en lenguaje natural sobre la capa semántica

`atlantida-ia preguntar "¿Qué tres hoteles tuvieron mayor RevPAR en 2025?"` traduce la pregunta a
una consulta semántica (métricas, dimensiones, fechas, orden, límite y, como mucho, un hotel), la
valida contra el catálogo y la ejecuta MetricFlow con el rol `bi_reader` en una sesión de solo
lectura, con 60 s y 1000 filas como máximo. Ningún modelo escribe SQL: el SQL lo genera
MetricFlow a partir de la consulta validada. Sin LLM (perfil lite, o `LLM_PROVIDER=ninguno`)
traduce un conjunto de reglas y sinónimos (`src/atlantida_ia/sinonimos.yml`), y lo dice al
empezar. Con el perfil `ai` traduce el LLM y, si falla, las reglas (véase «Qué hace y en qué
modo»).

Antes de traducir nada, un guardián rechaza las preguntas que piden datos personales, modificar
el almacén, leer tablas o esquemas concretos, seudónimos o secretos, o que intentan cambiar las
instrucciones. Si la consulta es válida pero no hay datos para ese periodo u hotel, se dice así.
La capa semántica solo conoce las métricas listadas en el rechazo «No reconozco ninguna
métrica…»; el semáforo de aspectos no está entre ellas.

### Límites conocidos

- **«mes a mes», «día a día» y «año a año».** Los sinónimos no los reconocen: «¿Cómo evolucionó
  el NPS mes a mes en 2025?» se agrupa por año. Es uno de los fallos del conjunto de prueba de
  `evaluacion/preguntas_texto_sql.yml`. Los sinónimos se escribieron con las preguntas de
  desarrollo, pero las 8 de prueba las vio el autor en un prototipo, así que la exactitud con
  ellas es optimista. Con solo 8 preguntas, el intervalo es muy ancho: una exactitud de 7/8
  es compatible con un valor real de entre la mitad y casi todas. Corregir los sinónimos ahora,
  viendo el fallo, inflaría aún más la medida. Ejercicio (laboratorio L8 del libro, paso 5 de la parte guiada): añade
  esas expresiones, vuelve a evaluar y publica las dos cifras, la anterior y la ajustada,
  explicando por qué no son comparables.
- **Un solo hotel por pregunta.** Si se nombran dos, se pide preguntar por cada uno o agrupar
  «por hotel» (antes que devolver en silencio el total de la cadena).
- **El guardián es conservador.** Puede rechazar alguna pregunta legítima que mencione, por
  ejemplo, «la tabla de los clientes». Reformúlala hablando de la métrica.

### Cómo se evalúa

`make ia-evaluar` ejecuta un conjunto fijo de preguntas (`evaluacion/preguntas_texto_sql.yml`)
dividido en `desarrollo` y `prueba` (8 preguntas). El fichero está congelado: una prueba
comprueba su suma de comprobación SHA-256, así que cambiar una pregunta obliga a actualizar la
suma y a volver a publicar las cifras. Los sinónimos de las reglas se ajustaron con las de
desarrollo; las de prueba ya se habían visto en un prototipo, así que la medida de
generalización es optimista (véanse los límites). Las respuestas esperadas se calculan en cada evaluación con el almacén (el fichero no
lleva cifras) y se rechazan correctamente las preguntas que piden datos personales, escribir en
el almacén, leer tablas, saltarse las instrucciones o consultar un KPI que no está en la capa
semántica. Con un LLM (Ollama o API) se compara con las reglas, con un reintento si la consulta
no valida.

## Laboratorio

**Piezas sin completar.** En el laboratorio L8, el detector de anomalías y la evaluación de la
previsión (`errores`) llegan con huecos que lanzan `NotImplementedError`. Mientras falte alguno:

- `make ia` clasifica las reseñas, imputa y segmenta igual que siempre, dice una línea
  «sin completar: …» por pieza y sale con 1. Sin `errores`, la previsión y su ficha se publican
  sin las métricas del *backtest*; sin el detector, no se escribe ninguna anomalía.
- En la corrida diaria de Dagster, `prevision_ocupacion` y `anomalias_kpi` avisan con la misma
  línea y terminan en verde (el resto de la corrida no se detiene); el check
  `anomalias_completas` queda en aviso (WARN).
- `make pipeline` no usa ninguna de las dos piezas.

**Un conjunto propio de preguntas.** Copia el formato de `evaluacion/preguntas_texto_sql.yml` en
un fichero nuevo de `evaluacion/` (ese no se toca: está congelado) y evalúalo con:

```bash
make ia-evaluar PREGUNTAS=preguntas_propias.yml
```

La primera línea dice «Conjunto propio: no se publica»: se imprime la exactitud por conjunto y
qué `id` falla, y no se escribe nada en `ml.texto_sql_resultado`, `ml.evaluacion_modelo` ni
`meta.modelo_ia`. Se usan las preguntas y los sinónimos (`src/atlantida_ia/sinonimos.yml`) de
tu copia del repositorio, montados de solo lectura. `PREGUNTAS` es
solo el nombre del fichero: con «/» o «..» se rechaza antes de arrancar nada. Sin
`PREGUNTAS`, `make ia-evaluar` evalúa el conjunto fijo y publica como siempre.

## Qué hay detrás del modelo oficial y qué no se sabe

Resumen honesto de lo que el modelo oficial puede y no puede decir:

- Se eligió con una regla escrita **antes de medir** y con validación cruzada con plantillas
  fuera; el conjunto de prueba solo informa.
- En los aspectos **discordantes** (aquellos cuya polaridad no coincide con el tono general de
  la reseña), el oficial copia el tono en los aspectos neutros y ahí las reglas aciertan más; en
  las quejas de un aspecto dentro de reseñas que no son negativas, que es lo que enciende el
  semáforo, el oficial iguala o supera a las reglas (métricas de queja). Su coste está en
  inventar alguna queja en los aspectos positivos de reseñas negativas
  (`tasa_queja_falsa_resena_negativa`).
- Los sinónimos del texto a SQL no entienden «mes a mes»; el redactor de datos personales tiene
  los límites listados arriba, incluidas las categorías especiales de datos.
- La IA no sustituye al diseño de evaluación: si una acción tiene un efecto pequeño frente al
  ruido de los datos, ningún modelo de este directorio lo vuelve concluyente (véase el capítulo
  de evaluación de acciones: grupo de control, periodo de comparación y potencia).

## Riesgos y gobierno

- **Recall del redactor.** Se mide con casos sintéticos (`tarea = 'privacidad'` en
  `ml.evaluacion_modelo`). Es un mínimo, no una garantía.
- **RGPD (minimización).** Antes de cualquier LLM el texto se **redacta** de forma heurística:
  correos, teléfonos, documentos, nombres, habitaciones y algunos datos más se sustituyen por
  marcas (puede quedar alguno) y se comprueba que no quede ningún secreto. La sal de los seudónimos y los identificadores nunca salen del almacén. Una **API
  externa** convierte a su proveedor en **encargado del tratamiento** (art. 4.8 del RGPD; no es un
  tercero, art. 4.10, ni su acceso es una comunicación de datos, art. 33.1 de la LOPDGDD):
  requiere una decisión expresa (`LLM_PROVIDER` fijado por ti), un contrato de encargo (art. 28)
  y, si los datos van a un tercer país, una decisión de adecuación o garantías adecuadas (arts. 45
  y 46). Si el proveedor usara el texto para sus propios fines (por ejemplo, entrenar), sería
  responsable de ese tratamiento (art. 28.10; art. 33.2 de la LOPDGDD) y entonces sí habría una
  comunicación. La plataforma jamás la activa sola, y la integración continua nunca llama a una.
- **RGPD (base legal y perfiles).** Tratar reseñas necesita una base jurídica (art. 6: por
  ejemplo, el interés legítimo, que no es lo mismo para reseñas públicas que para encuestas
  propias). La segmentación de huéspedes es elaboración de perfiles (art. 4.4) y el huésped
  puede oponerse (art. 21, sin excepción si es mercadotecnia directa). Esta plataforma usa
  datos sintéticos; el capítulo 17 lo desarrolla.
- **Reglamento de IA de la UE.** Estos usos (análisis de reseñas, previsión, consultas) no son de
  alto riesgo. La transparencia del art. 50 es una obligación del proveedor del sistema, y quien
  pone el texto a SQL en servicio para uso propio lo es: por eso dice que la respuesta es
  automática y enseña la consulta semántica y el SQL.
- **Alucinación (un modelo de lenguaje que alucina inventa aspectos, métricas o datos).** Las salidas del LLM se limitan con esquemas JSON y se validan contra el
  catálogo (los aspectos o métricas inventados se ignoran). El KPI no depende del LLM.
- **Sesgo.** Las métricas se miden por cortes (estilo y número de aspectos) y la segmentación no
  usa atributos protegidos (país, edad, género…), solo los vigila en una auditoría agregada con
  un umbral de revisión.
  Un modelo evaluado sobre texto sintético no demuestra ausencia de sesgo con reseñas reales.
- **Solo lectura.** Las consultas del texto a SQL usan `bi_reader`, sin permisos de escritura, en
  una transacción de solo lectura con límite de tiempo y de filas.
- **Reproducibilidad.** Versiones y *digest* fijados, semillas fijas y modelo clásico versionado
  (`version_modelo`).

## Memoria y tiempos

Medido a escala 1 con la semilla por defecto, en un equipo de 12 hilos con Ollama limitado a 4 CPU
(como un portátil de 4 núcleos) y el contexto de 4096 que pide el texto a SQL:

| Paso | Tiempo | Pico de RAM de la plataforma |
|---|---|---|
| `make pipeline` (primera carga, con la clasificación de ~94 500 reseñas) | ~27 min (reseñas, ~13) | ~6,5 GB |
| `make ia` (imputación, previsión, anomalías, segmentación) | ~2 min | ~6,3 GB |
| `make ia-evaluar` sin LLM | ~2 min | ~6 GB |
| `make pipeline` incremental (sin reseñas nuevas) | ~4,5 min | ~6,8 GB |
| `make orquestar` (`pipeline_diario` en Dagster) | ~7 min | ~7,4 GB |

| Modelo de Ollama | RAM de Ollama en reposo / pico | Segundos por reseña (mediana) | Texto a SQL, exactitud (desarrollo / prueba) |
|---|---|---|---|
| `qwen2.5:0.5b` (por omisión) | ~1,1 / ~1,5 GB | ~10 s | 0,21 / 0,25 |
| `qwen2.5:1.5b` | ~2,3 / ~2,4 GB | ~30 s (muchas superan el límite de 60 s por llamada) | 0,21 / 0,25 |

El modelo por omisión es el de 0,5B: el de 1,5B solo se adoptaría si mejorase en al menos 0,05
el F1 de mención en validación o la exactitud del texto a SQL, sin pasar de 3 GB sobre el perfil
`lite`. Cabe en memoria, pero no mejora ninguna de las dos y en CPU es unas tres veces más lento,
tanto que muchas reseñas agotan el tiempo máximo por llamada. Con cualquiera de los dos, las
reglas y el modelo clásico aciertan bastante más que el LLM (compáralo en
`ml.evaluacion_modelo`, conjuntos `*_muestra150`): es la razón de que el KPI nunca dependa del LLM.
Si cambias a un modelo mayor, sube también el `mem_limit` de `ollama` en `compose.yaml`.

## Si algo falla

| Mensaje | Qué significa y qué hacer |
|---|---|
| `Ollama no responde…` | El servicio no está en marcha (perfil `lite`): arranca `make up PROFILE=ai` o trabaja sin LLM. |
| `no tiene el modelo…` | Falta descargarlo: `make ia-modelo PROFILE=ai`. |
| `superó el tiempo máximo` | El LLM tardó más del límite por llamada (un portátil modesto lo alcanza con el contexto del texto a SQL). `make preguntar` recurre a las reglas y lo dice; si quieres evitar la espera, `LLM_PROVIDER=ninguno`. En `make ia` aparece como reseñas fallidas. |
| `digest distinto` | El modelo de Ollama no es la versión fijada: vuelve a descargar o actualiza `OLLAMA_MODELO_DIGEST` sabiendo lo que haces. |
| `LLM_PROVIDER=… sin LLM_API_KEY` | Falta la clave (o `LLM_MODEL`): se usa el modo sin LLM. |
| `FugaDeDatos` | El texto aún contenía un secreto del entorno o una cadena de conexión y no se envió: es el comportamiento esperado; revisa el origen. Los datos personales no bloquean el envío: se redactan. |
| `Historia corta…` | La previsión necesita más días de noches realizadas: carga más histórico. |
| `Solo N huéspedes…` | No hay huéspedes suficientes para segmentar (usa más escala). |
| `PipelineEnCurso` | Otra orden de IA o del almacén tiene el cerrojo: espera a que acabe. |
