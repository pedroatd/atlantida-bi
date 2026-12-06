# Orquestación (Dagster)

## Qué es y por qué

Hasta ahora has lanzado las cargas y dbt a mano con `make pipeline`. En un caso real nadie
pulsa un botón cada mañana: una herramienta de **orquestación** decide cuándo se ejecuta cada paso, en
qué orden, qué hacer si algo falla y deja constancia de lo ocurrido (capítulos 11 y 14 del libro; la carga y su sensor de disponibilidad, en el capítulo 13).
Aquí usamos **Dagster**, que «envuelve» las cargas (dlt) y el almacén (dbt) sin cambiarlos.
`make pipeline` sigue existiendo y hace lo mismo sin Dagster: úsalo cuando solo quieras cargar.

Vocabulario mínimo:

- **Asset** (activo): un dato que el sistema produce y mantiene, como una tabla del almacén. Dagster
  sabe de qué otros assets depende cada uno.
- **Job**: un conjunto de assets que se construyen juntos. Cada ejecución de un job es una **corrida** (*run*).
- **Asset check**: una comprobación de calidad sobre un asset (¿está al día?, ¿ha llegado un volumen razonable?).
- **Planificación** (*schedule*): lanza un job a una hora fija, como un despertador.
- **Sensor**: lanza un job cuando observa algo; aquí, cuando el reloj del simulador pasa por una hora de disponibilidad.
- **Linaje** (*lineage*): el mapa de qué dato sale de cuál, desde el PMS hasta las tablas finales.
- **Mart**: tabla del almacén ya preparada para que un área (revenue, marketing…) o un KPI la consulte directamente.
- **Lakehouse**: aquí, una copia de los marts en ficheros que se leen sin servidor. **Parquet** es un formato de fichero por columnas, compacto y rápido de leer; **DuckDB** es una base de datos que funciona como un fichero y consulta Parquet con SQL (capítulo 12 del libro, sobre el *lakehouse*; Parquet y la ejecución columnar, en el capítulo 5).
- **Data contract** (contrato de datos): un acuerdo escrito y comprobable sobre cómo deben ser unos datos (frescura, volumen…); capítulo 15.
- **Compset**: el conjunto de hoteles competidores con el que se compara un hotel (glosario del [README raíz](../../README.md)).
- **Launchpad**: la pantalla de la interfaz donde, antes de lanzar un job, puedes editar su configuración.
- **Manifest** (de dbt): el fichero que describe todos los modelos y sus dependencias tras una construcción. **`--defer`**: orden de dbt para usar el manifest de otro entorno en lo que no has reconstruido.
- **Cerrojo**: marca que impide que dos ejecuciones escriban a la vez en el almacén.

Las órdenes `make` se lanzan desde `platform/` (o con `make -C platform …` desde la raíz del repositorio); las rutas `platform/…` y las órdenes `docker compose -f platform/compose.yaml …` se entienden desde la raíz.

Tres servicios nuevos en el perfil `lite`:

| Servicio | Qué hace |
|---|---|
| `dagster-codigo` | Contiene las definiciones (assets, jobs, checks) y ejecuta las corridas. |
| `dagster-web` | La interfaz web, en el puerto 3000. |
| `dagster-daemon` | Proceso de fondo: cola de corridas, planificaciones y sensor. |

Dagster guarda su historial (corridas, eventos) en una base propia llamada `dagster`, dentro del
servidor del DWH, con un rol propio (`orquestador`) que no puede tocar los datos del almacén.

## Abrir la interfaz

Con la plataforma levantada (`make up`), abre http://localhost:3000 (el puerto es `DAGSTER_PORT`
en `platform/.env`). No pide usuario ni contraseña: solo escucha en tu equipo (`127.0.0.1`).
Recorrido:

- **Catalog** (los datos, o *assets*): todos los datos, en un grupo por capa:
  - `cargas`: las tablas que cargan dlt y el rate shopper (`raw_pms` y `raw_ext`);
  - `staging`, `snapshots`, `intermediate` y los *marts* (`marts_core`, `marts_revenue`, `marts_marketing`,
    `marts_experiencia` y `marts_kpi`): el almacén de dbt;
  - `meta`: la carga registrada en `meta.carga`;
  - `ml`, si aparece: las tablas de `ml` que lee el almacén y que ningún asset de tu copia de la plataforma escribe
    (las escribe una capa que aún no tienes); se ven como assets externos, sin materializar.
  - `vault`: el Data Vault del proyecto dbt.
  - `ia`: los activos de inteligencia artificial (ver «Inteligencia artificial»).
  - `gobierno`: el diccionario, los propietarios y las versiones de los KPI en `meta` (ver «Gobierno»).
  - `lakehouse`: la copia de los marts en Parquet y DuckDB (ver «Lakehouse»).
  - `accion`: el impacto de las acciones (ver «Cierre del ciclo: alertas y acciones»).
- **Lineage**: el linaje completo, desde el PMS. Pulsa un asset para ver de quién depende y quién depende de él.
- **Runs**: cada corrida, con su registro paso a paso y su duración.
- **Automation**: planificaciones y sensor, con su estado.

## Materializar

*Materializar* un asset es construirlo (o reconstruirlo) y registrarlo. Tres formas:

| Forma | Cómo |
|---|---|
| Interfaz | Job `pipeline_diario` y botón **Materialize all**. |
| Terminal | `make orquestar` (elige otro job con `JOB=compset_semanal` o `JOB=cierre_mensual`). Espera el resultado y falla si la corrida falla. |
| Terminal, siguiendo la corrida | `make orquestar-ui`: lo mismo, para mirar la corrida en la interfaz mientras avanza. |

Para empezar desde cero (equivale a `REINICIAR=1` en `make pipeline`), lanza el job desde el
*Launchpad* de la interfaz. La opción está en tres operaciones y hay que ponerla en las tres; si solo la pones en una,
reinicias solo esa parte:

```yaml
ops:
  cargas_pms:
    config: {reiniciar: true}
  cargas_externas:
    config: {reiniciar: true}
  almacen:
    config: {reiniciar: true}
```

`make orquestar` escribe la dirección de la corrida (`http://localhost:3000/runs/<id>`, con tu `DAGSTER_PORT`) para
que la sigas en la interfaz mientras avanza.

**Solo una corrida a la vez.** La interfaz, las planificaciones, el sensor, `make orquestar` y
`make orquestar-ui` pasan por la cola de Dagster, que ejecuta una corrida cada vez; las demás esperan su turno.
También la vigilancia horaria: con una carga larga, sus *checks* esperan a que termine. Una corrida que pasa de dos
horas se da por fallida (`max_runtime_seconds` en `dagster.yaml`): si recreas `dagster-codigo` con una corrida en
marcha, puede quedarse en `STARTED` sin proceso y ocupar la cola hasta entonces; termínala antes en *Runs*
(*Terminate*).
Además, todo lo que escribe en el almacén (también `make pipeline`) toma un cerrojo: si otra
ejecución lo tiene, la tuya espera y lo dice. El cerrojo se toma por paso, así que `make pipeline` puede colarse
entre las cargas y dbt de una corrida de Dagster; es correcto porque cada paso es incremental.

## Inteligencia artificial

Los activos de IA (reseñas, imputación, previsión, anomalías, segmentación) forman el grupo `ia`.
La corrida diaria (`pipeline_diario`) los actualiza y `cierre_mensual` recalcula la segmentación;
el trabajo manual `evaluacion_ia` repite las evaluaciones y publica las métricas. El almacén va en
dos tramos de dbt (`almacen` y `almacen_tras_ia`): el segundo depende de las reseñas clasificadas
(semáforo de aspectos). El *check* `resenas_clasificadas` avisa si quedan reseñas sin clasificar.
Detalles en `platform/ai/README.md`.

## Calidad (asset checks)

Cada asset de carga tiene comprobaciones que ves en su ficha, pestaña *Checks*:

| Check | Qué comprueba |
|---|---|
| `ultima_carga_correcta` | La última carga de la tabla (registrada en `meta.carga`) no terminó en error. |
| `frescura` | Tiempo desde la última carga correcta (reloj real): cae dentro de la ventana esperada. La ventana sale de la latencia de los KPI que usan esa tabla en `platform/definicion/atlantida.yml` («D-1, a las 07:00», «semanal»…) más un margen. Se evalúa tras cada carga y también **sin cargar nada** con el job `vigilancia` (planificación `plan_vigilancia_horaria`, cada hora, o «Execute all» en la pestaña *Checks* del asset): así avisa si dejan de llegar cargas. |
| `volumen` | La tabla no ha encogido de forma anómala respecto de la carga anterior (una por cada tabla `raw`). |
| `cobertura_compset` | Hay informe de la competencia en una fracción suficiente de los días de cada hotel y mes completo. |
| Pruebas de dbt | Cada prueba de dbt aparece como check del modelo. Las pruebas configuradas como aviso no detienen la corrida, pero quedan señaladas en la pestaña. Ver «Un check en aviso: qué mirar». |

### Un check en aviso: qué mirar

Un aviso no es un error: la corrida termina bien, pero algo en los datos merece tu atención. Para averiguar qué:

1. Abre el check en la ficha del asset (pestaña *Checks*). Su **descripción** cuenta qué se observa en los datos, no por
   qué. Averiguar el porqué es parte del trabajo.
2. El nombre del check es el de la prueba de dbt: búscala con `make dbt ARGS="ls --select <nombre> --output path"`.
3. Mira cuántas filas y cuáles incumplen la prueba con `make dbt ARGS="test --select <nombre>"`; el apartado
   «Calidad» de [`platform/dbt/README.md`](../dbt/README.md) explica el resto.
4. Consulta esas filas en el almacén (`make psql-dwh`) y compáralas con el origen.

`contratos/calidad.yml` es el *data contract* operativo (capítulo 15): margen de frescura, tablas que pueden
estar vacías o reemplazarse enteras y la cobertura mínima. Es un fichero tuyo: cambia un umbral, reconstruye la imagen
con `make up` (el fichero viaja dentro de ella y Dagster no lee el del repositorio), vuelve a lanzar la corrida (o
`make orquestar JOB=vigilancia`) y observa qué checks cambian de estado.

Si el rate shopper está caído, su carga falla como **aviso**, no como error: el resto del almacén se construye igual
y el check lo deja señalado.

## Planificaciones y sensor

Una planificación por cada cadencia de disponibilidad de los KPI (las lee de `atlantida.yml`). Se lanzan antes de la
hora de disponibilidad, en hora de Canarias: la diaria, una hora antes; las semanales y mensuales, diez minutos después
de la diaria.

| Planificación | Cuándo (hora de Canarias, cron) | Job |
|---|---|---|
| `plan_diaria_0700` | `0 6 * * *` | `pipeline_diario` |
| `plan_semanal_lunes_0700` | `10 6 * * 1` | `compset_semanal` |
| `plan_mensual_dia1_0700` | `10 6 1 * *` | `cierre_mensual` |
| `plan_mensual_dia5_0700` | `10 6 5 * *` | `cierre_mensual` |
| `plan_vigilancia_horaria` | `0 * * * *` | `vigilancia` (solo los checks de las cargas) |

`pipeline_diario` ya incluye todo lo de `compset_semanal` (no todo lo de `cierre_mensual`, que además segmenta a los
huéspedes). Por eso una planificación no se lanza si su job, o uno que lo incluye, está en la cola o en marcha (o la
diaria de ese día ya terminó bien): el lunes a las 06:10 la semanal ve la diaria de las 06:00 y no repite el trabajo. En la interfaz aparece como un *tick* saltado, con el motivo. Si la que la cubría
aún estaba en marcha y después falla, el sensor `relanzar_cubiertos` lanza la semanal: la diaria lleva apuntado en su
etiqueta `atlantida/cubiertos` lo que se saltó por ella. Ese sensor solo ve las corridas que fallan (`FAILURE`): una
corrida que cubre un job y se cancela deja el job sin cubrir hasta su siguiente vencimiento. Si cancelas una así,
relánzala a mano (o lanza el job que cubría).

El reloj real no sirve con el simulador acelerado (un día simulado dura segundos): por eso existe el
sensor `reloj_simulado`, que mira el reloj de la simulación (el del PMS del que cargas) y lanza el job que toca cuando
el tiempo simulado pasa por una de esas mismas horas (06:00 la diaria y 06:10 las demás). Si en un mismo salto del reloj
tocan varias, lanza cada job una sola vez, y nada que ya incluya `pipeline_diario` si este va en el lote (la semanal).

Planificaciones y sensor **arrancan detenidos**, para que no lancen nada sin que lo decidas. Actívalos en
**Automation** (interruptor de cada uno) o desde la terminal:

```bash
make orquestar-activar                      # el sensor (sigue el reloj simulado)
make orquestar-activar QUE=planificaciones  # o las planificaciones (con el reloj real)
make orquestar-parar                        # detiene los sensores y todas las planificaciones
```

Activa **o** el sensor (con el reloj simulado) **o** las planificaciones (con el reloj real), nunca los dos a la vez:
lanzarían los mismos jobs dos veces. `make orquestar-activar` se encarga: al activar uno detiene el otro, activa
también la vigilancia horaria de las cargas (`plan_vigilancia_horaria`) y `relanzar_cubiertos`, y al final muestra qué ha quedado activo en
Dagster (y falla si no es lo pedido).

Por debajo usa la orden `dagster` con el *workspace* de la plataforma, que es lo que leen la interfaz y el daemon:

```bash
docker compose -f platform/compose.yaml exec dagster-codigo dagster sensor start reloj_simulado -w /opt/dagster/home/workspace.yaml
docker compose -f platform/compose.yaml exec dagster-codigo dagster schedule start plan_diaria_0700 -w /opt/dagster/home/workspace.yaml
```

Sin `-w` (por ejemplo, con `-m atlantida_orq.definiciones`) la orden responde «Started», pero guarda el estado en otra
ubicación de código: en **Automation** sigue detenido y no se lanza nada.

### Cierre del ciclo: alertas y acciones

El sensor `alertas_kpi` vigila que `pipeline_diario` o `cierre_mensual` terminen bien y entonces pide el job
`accion_pms`: evalúa las alertas de `atlantida.yml`, las registra en `meta.alerta` y aplica su acción de *reverse ETL*
en tu PMS local (lo mismo que `make accion`). Por omisión **simula**: solo escribe en el PMS con
`ACCION_ESCRIBIR_EN_PMS=1` en `platform/.env` (o lanzando `accion_pms` desde el Launchpad con `escribir: true`). Dagster recibe la variable al crear `dagster-codigo`: si la cambias, ejecuta `make up`. El
impacto de las acciones (`meta/accion_evaluacion`, grupo `accion`) se mide en `cierre_mensual` (o con `make impacto`).
Un lote por encima de `ACCION_MAX_FILAS`, o un PMS que no responde a tiempo, no detiene el job: ese lote se salta,
queda en `meta.alerta` con estado `saltada` y su motivo (columna `detalle`), y el registro de la corrida lo avisa («Acción saltada»). La guía
completa del ciclo (alertas, *reverse ETL*, impacto y sus límites) está en [`platform/accion/README.md`](../accion/README.md).

El sensor también arranca detenido y es independiente del reloj simulado y de las planificaciones: activarlo no
detiene nada, y activar uno de ellos no lo detiene a él (`make orquestar-parar` sí).

```bash
make orquestar-activar QUE=alertas          # el sensor de alertas
make orquestar-parar QUE=alertas            # solo el sensor de alertas (lo demás sigue igual)
```

## Entornos dev y prod

Para probar cambios de dbt sin tocar el almacén real:

```bash
make dbt ENTORNO=dev ARGS="build --select state:modified+"
```

Construye en esquemas `dev_*` (`dev_staging`, `dev_marts_core`…) solo los modelos modificados y lo que depende de ellos
(`state:modified+`); lo demás se toma del almacén de producción con `--defer`, apoyándose en el *manifest* de la última
construcción. Dagster trabaja siempre en `prod`.

## Gobierno

Necesita el almacén construido: ejecuta antes `make pipeline` o `make orquestar`.

`make gobierno` publica en el esquema `meta` el diccionario de datos y las versiones de los KPI (también lo hace el
job `pipeline_diario`). Consúltalos con `make psql-dwh`:

```sql
select tipo, nombre, formula from meta.diccionario where tipo = 'kpi' order by nombre;
select kpi_id, version_definicion, vigente_desde, vigente_hasta from meta.kpi_version order by kpi_id, vigente_desde;
select * from meta.propietario order by esquema;
```

- `meta.diccionario`: qué significa cada medida, KPI, tabla y columna documentada, con su fórmula y su propietario.
- `meta.kpi_version`: una fila por KPI y versión de la definición. Si una fórmula cambia en `atlantida.yml`, aparece una
  fila nueva y la anterior queda cerrada (`vigente_hasta`): así se ve **cuándo** cambió y qué decía antes. La primera
  publicación registra cada KPI con la versión vigente del documento. Publicar desde una versión anterior de
  `atlantida.yml` (otra rama, una imagen antigua) se rechaza, y una versión ya publicada no se reescribe.
- `meta.propietario`: quién responde de cada capa. Los propietarios también se ven en la ficha de cada asset de Dagster.
  Es el propietario **de la capa** (su esquema), no del KPI: un mart puede servir un KPI cuyo propietario es otro. Por
  ejemplo, `marts_experiencia` es de `dir_hotel` aunque `exp_repeticion_mensual` sirva la tasa de repetición, que en
  `atlantida.yml` es de `marketing`. El propietario de cada KPI está en `meta.diccionario` (tipo `kpi`).

Si `make gobierno` (o el asset `gobierno`) dice «sin completar: completa …», la pieza `versiones` del L6 está sin
completar: no se publica nada en `meta` (una sola transacción) y el resto de la corrida sigue.

### Contrato de la fuente

El check `esquema` (uno por tabla de `raw_pms`, del *multi asset check* `esquema_cargas_pms`) compara las columnas de
cada tabla cargada con el contrato de la fuente, `platform/definicion/contrato_pms.yml`. Solo mira nombres, nunca
valores:

- si falta una columna del contrato, falla con severidad ERROR (no detiene la corrida): lo que la usa se quedaría sin
  ella;
- si sobra una, aviso (WARN): la fuente ha cambiado y el contrato aún no lo recoge;
- una tabla sin cargar no incumple nada: se comprueba tras la primera carga;
- las columnas técnicas de la carga, las que empiezan por `_` (`_dlt_id`, `_loaded_at`, `_origen`), no cuentan.

Lee `information_schema.columns` con el rol `loader`. La regla está en `src/atlantida_orq/esquema.py`.

### Privacidad

El check `sin_datos_personales` (uno por *mart*) revisa cada columna entera si el *mart* tiene hasta 2 000 filas y, si
tiene más, 2 000 filas al azar (las primeras serían siempre las más antiguas). Lee como `bi_reader`, el rol de los
consumidores:

- una columna cuyo nombre es de un dato personal solo puede guardar seudónimos (64 caracteres hexadecimales, como los
  de la macro `seudonimo` de dbt);
- ningún texto corto puede tener forma de correo o de teléfono. El texto libre (largo) queda fuera, salvo que lo pidas.

Si falla, la descripción nombra el esquema, la tabla, la columna y cuántos valores de la muestra, **nunca el valor**.
Revisa los esquemas `marts_*`; `meta` no, porque lo escribe el propio gobierno. No depende del asset `gobierno`: se
evalúa aunque este falle.

`contratos/privacidad.yml` es tuyo: la lista `personales` (los nombres de dato personal de la ficha del huésped en el
PMS, los que les da *staging* y sus equivalentes en castellano), `texto_libre` y `esquemas`. Detecta una fuga, no la
impide: el *mart* ya está construido y concedido a `bi_reader` cuando se evalúa. Como con `calidad.yml`, cambia algo, reconstruye la imagen con `make up` y observa qué
checks cambian. La regla está en `src/atlantida_orq/privacidad.py`.

### Minimización

El check `minimizacion` (uno por *mart*, con la misma muestra y el mismo rol) mira otra cosa: un seudónimo no es un dato
en claro, pero un *mart* solo debería guardarlo si hace falta. Avisa de cada columna cuyos valores son todos seudónimos
(64 caracteres hexadecimales en minúsculas) y que no tiene un motivo en la clave opcional `seudonimos_permitidos` de
`contratos/privacidad.yml`, un mapa de `esquema.tabla.columna` a su motivo:

```yaml
seudonimos_permitidos:
  marts_core.mi_mart.huesped_ref: enlaza las estancias de un mismo huésped sin guardar quién es
```

Sin la clave, no hay ninguna columna permitida. Un motivo vacío, o una lista en lugar de un mapa, es un error al cargar
el fichero. El AVISO («AVISO minimización en `esquema.tabla`: …») es un aviso, no una fuga: nombra la tabla y las
columnas, nunca un valor, y pregunta si el seudónimo hace falta en el *mart*. Si hace falta, declara su motivo; si no,
quítalo del modelo. Los *marts* de la referencia no guardan seudónimos y no lo dan.

Los tres checks se evalúan en la corrida diaria (`make orquestar`) o con «Execute all» en la pestaña *Checks* del
asset («Execute», en un check suelto). Si una de las dos piezas está sin completar, su check queda en aviso «sin completar: completa …».

## Lakehouse

Como en el apartado anterior, primero hay que construir el almacén (`make pipeline` o `make orquestar`).

`make lakehouse` exporta los marts a ficheros Parquet y a una base DuckDB, y los copia a
`platform/lakehouse/actual/`: `atlantida.duckdb` y la carpeta `parquet/`. Son una copia de solo lectura para explorar sin
conectarte al servidor. Con Python (`uv run python`):

```python
import duckdb

con = duckdb.connect("platform/lakehouse/actual/atlantida.duckdb", read_only=True)
print(
    con.sql("""
    -- RevPAR del año por hotel: cociente de sumas, nunca la media de los RevPAR diarios
    select hotel_id, sum(ingreso_habitaciones) / sum(habitaciones_disponibles) as revpar
    from marts_core.agg_noches_hotel_mes
    where extract(year from mes) = 2025
    group by hotel_id order by revpar desc
""").df()
)
```

Ejercicio: cuenta filas y columnas de una tabla en el lakehouse y en el DWH (`make psql-dwh`) y compara. ¿Coinciden?
¿Qué ventaja tiene cada formato?

## Seguridad

- `dagster-codigo` lee el PMS con el rol de solo lectura `pms_el` (`PMS_EL_USER` y `PMS_EL_PASSWORD` en `.env`) y
  escribe en el DWH con los roles de las cargas y de dbt.
- Dagster guarda su historial con el rol `orquestador`, que solo tiene acceso a la base `dagster`.
- La sal de los seudónimos y las contraseñas las genera `make` al crear `.env`; no las copies a otro sitio. La sal llega a
  dbt por la conexión y nunca aparece en `target/`.
- La interfaz no tiene inicio de sesión y solo escucha en `127.0.0.1`: no abras el puerto a la red.

## Memoria

Con el PMS que sirve tu profesor (medido en la edición del alumnado, con los datos ya cargados), la plataforma ocupa
~1,25 GB en reposo, de ellos ~0,5 GB los tres servicios de Dagster, y llega a ~2,0–2,2 GB durante `make orquestar`
(`dagster-codigo`, que ejecuta la corrida, ~0,8 GB). Cada `make orquestar` tarda unos 2 minutos. Míralo con
`docker stats --no-stream`.

Cabe en un equipo de 8 GB si Docker dispone de al menos 4 GB y no tienes otras pilas levantadas. En Windows, Docker
Desktop sobre WSL2 da a su máquina virtual, por omisión, la mitad de la memoria del equipo (4 GB en uno de 8 GB). Si
instalaste Airbyte en el L3, su contenedor `airbyte-abctl-control-plane` arranca solo con Docker y pide mucha más
memoria: páralo con `docker stop airbyte-abctl-control-plane` (vuelve con `docker start airbyte-abctl-control-plane`).

**La escala no acelera la primera carga.** La carga de las tarifas de mercado (el rate shopper) domina el tiempo de la
primera corrida y no depende de la escala de los datos: con una escala baja la primera corrida puede tardar tanto como
con los datos completos. Se acorta con `RS_TARIFAS_DESDE`, que explica el [README de las cargas](../el/README.md).

Una corrida de Dagster tarda algo más que `make pipeline` porque además pasa las comprobaciones de calidad.
También publica el gobierno del dato.
Y exporta el *lakehouse*.
Con el reloj simulado avanzando y el sensor activo, las corridas pueden ir casi seguidas: como mucho una en marcha
y otra en cola.

## Catálogo

Con el perfil `lite` puedes explorar qué hay en el almacén con la interfaz de Dagster (assets, linaje y propietarios) y
con `make docs`, que genera la documentación de dbt (catálogo y linaje) en `platform/lakehouse/docs/index.html`
(necesita el almacén construido; ábrela en el navegador).
La tabla `meta.diccionario` (apartado «Gobierno») es otra forma.

El perfil `full` añade **OpenMetadata**, un catálogo completo. No se instala solo: necesita unos 8 GB de RAM más. Las
instrucciones (`make openmetadata-instalar`, crear el token y `make openmetadata-ingestar`) están en
[`platform/catalogo/openmetadata/README.md`](../catalogo/openmetadata/README.md).

## Si algo falla

| Síntoma | Qué hacer |
|---|---|
| La interfaz abre pero no carga el código (assets vacíos o error de definiciones) | `docker compose -f platform/compose.yaml logs dagster-codigo`; suele ser un error de configuración o que el servicio sigue arrancando. |
| Una corrida se queda «en cola» y no empieza | Comprueba que `dagster-daemon` está sano (`docker compose -f platform/compose.yaml ps`) y que no hay otra corrida en marcha. |
| `PipelineEnCurso` | Otra ejecución (`make pipeline`, otra corrida) tiene el cerrojo del almacén. Espera a que termine; si no hay ninguna, reintenta. |
| `SalCambiada` | La sal de los seudónimos de `.env` ya no coincide con la usada. Mira la sección de la sal en `platform/dbt/README.md`. |
| El sensor dice que el PMS aún no publica su reloj | El PMS del que cargas aún no tiene datos: si cargas de la API del profesor, espera a que los publique. |
| Los checks de frescura fallan en un entorno recién creado | Aún no se ha ejecutado ninguna carga: materializa `pipeline_diario` o ejecuta `make pipeline`. |

| Síntoma | Qué hacer |
|---|---|
| «Acción saltada» en una corrida de `accion_pms` | Un lote superaba `ACCION_MAX_FILAS` o el PMS no respondió a tiempo: el resto del ciclo siguió. Mira el motivo en `meta.alerta` (columna `detalle`) y en `platform/accion/README.md`. |
