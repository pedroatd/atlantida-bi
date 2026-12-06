# Kit del laboratorio L7: capa semántica, lakehouse ligero y Data Vault de tu proyecto

Con este kit añades a tu proyecto dbt del kit del L4 tres cosas: una **capa semántica** de
MetricFlow (una *time spine*, un modelo semántico por hecho y una métrica por KPI de tu documento
de definición), un ***lakehouse* ligero** (tus *marts* exportados a Parquet y a un fichero de
DuckDB, con consultas que dan lo mismo en los dos motores) y un ejercicio de **Data Vault** (al
menos un *hub* y un satélite de un proceso de tu proyecto, incrementales de solo inserción). Todo
sobre la misma base `proyecto` del kit del L3.

El kit **no trae la solución de tu proyecto** ni escribe en él: las plantillas de `plantillas/`
llevan huecos (`hueco(…)` y `COMPLETA`) y las copias o editas tú en el kit del L4, siguiendo los
pasos. `make comprobar` mira tu proyecto frente a lo que declaras en `l7.yml` **sin escribir en
ninguna base**: lee con conexiones de solo lectura y analiza el proyecto con `dbt parse` sobre una
copia temporal, en `target/` de **este** kit. Solo escriben `make lakehouse` (en `lakehouse/` de
este kit) y `make vault` (los esquemas `dev_…` de tu vault, con el destino `dev` del L6).

El zip se descomprime en una carpeta `l07-kit/`. Déjala **junto a `l03-kit/`, `l04-kit/` y
`l06-kit/`** (en la organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella
(`cd l07-kit`) para todas las órdenes. Si tus kits están en otro sitio, añade
`L3_KIT=$HOME/ruta/al/l03-kit`, `L4_KIT=$HOME/ruta/al/l04-kit` o `L6_KIT=$HOME/ruta/al/l06-kit` a
cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`). Del L3 solo se lee su `.env`
  (la conexión): no hacen falta `contrato.yml`, el esquema `raw` ni `_loaded_at`. Si cargaste con
  Airbyte (`raw_airbyte`, `_airbyte_extracted_at`), el kit sirve igual: en
  `models/staging/_fuentes.yml` del L4, `schema: raw_airbyte` en lugar de `schema: raw`, y
  `columna_carga: auto` toma `_airbyte_extracted_at`. El `modelo.yml` y el `make comprobar` del L4
  sí leen el `contrato.yml` del L3 (o el que diga `contrato:` en `modelo.yml`): si no lo tienes,
  escribe en `l03-kit/` uno mínimo con el nombre de cada tabla que cargaste,
  `tablas: {<tabla>: {}, <otra>: {}}`, y basta. Sin `personales`, el kit del L4 no comprueba datos
  personales; si los declaras, da ERROR en ellos, porque los busca en `raw` y cuenta `raw_airbyte`
  como fuera de `raw`. Es un límite de ese kit, aún sin arreglo, que no cuenta en el L7 (anótalo
  en tu nota).
- El kit del L4 con tu modelo completo (`make dbt` y `make comprobar` pasan; con Airbyte, con el
  contrato mínimo de arriba y salvo esos ERROR de datos personales) y las ediciones del
  L6: los destinos `prod` y `dev`. `make vault` construye en `dev` y necesita que *staging* esté
  ya construido en `dev_*` (`make dev-prod` en el kit del L6).
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, dbt, MetricFlow y DuckDB con las
  versiones exactas de `uv.lock`; la primera ejecución las descarga, así que necesitas red) y
  `make`.

## Pasos

Son los de la transferencia del capítulo, con sus mismos números; el capítulo manda. Los pasos 2
a 5 cambian ficheros del kit del L4: tu proyecto es tuyo, así que los copias o los editas tú
(nunca con `cp` encima de un fichero que ya tienes). Al terminar cada uno, `make dbt` en
`l04-kit` debe seguir pasando, y `make comprobar`, aquí, da OK en lo de ese paso.

1. **Conecta los kits y declara.** Completa `l7.yml`: tu *time spine*, al menos tres métricas
   (una por KPI de tu documento de definición, y al menos una de cociente, `tipo: ratio`), los
   esquemas de tus *marts* y el proceso que guardará tu vault. Con la base levantada, `make
   comprobar`: casi todo falla, pero sale «OK dbt: tu proyecto del L4 se lee».
2. **La *time spine*.** Añade a `dbt_project.yml` del L4 el bloque de
   `plantillas/dbt_project_fragmento.yml` (lleva la *time spine* al esquema `tiempo` y tu vault al
   esquema `vault`). Copia `plantillas/models/tiempo/` a `models/tiempo/` del L4 y completa el
   hueco: un día por fila, que cubra todos tus datos. Si ya tienes una dimensión de fechas con un
   día por fila, decláralo en su YAML con `time_spine` y no copies la plantilla. `make dbt` en
   `l04-kit` la construye.
3. **La capa semántica.** Copia `plantillas/models/semantic/_semantica.yml` a `models/semantic/`
   del L4, quita los `#` de cada bloque y complétalo: un modelo semántico por hecho de tu
   `modelo.yml`, con su dimensión de tiempo (`agg_time_dimension`), su entidad primaria (el grano)
   y una foránea por cada clave hacia una dimensión, y sus medidas; después, una métrica por KPI,
   con el `name` que pusiste en `l7.yml`. Un KPI que es un cociente es `type: ratio` (numerador y
   denominador), nunca la media (`agg: average`) de una columna de cocientes (sí, de una
   columna aditiva). Consulta tus
   métricas con `make consultar METRICAS=una,otra POR=mes` (o `POR=dia`, `POR=anio`).
4. **El Data Vault.** Copia `plantillas/macros/vault_kit.sql` a `macros/` del L4, tal cual. Elige
   un proceso de tu proyecto y copia a `models/vault/` del L4 la plantilla de *hub*
   (`hub_<concepto>.sql`), la de satélite (`sat_<concepto>.sql`) y, si tu proceso relaciona dos
   claves, la de *link* (`lnk_<relación>.sql`), y `_vault.yml` con las pruebas de sus claves.
   Complétalas: leen *staging* con `ref('stg_…')`, nunca `raw` con `source()`; sus claves hash se
   calculan con `clave_hash()`, y la huella de los atributos de un satélite (su *hashdiff*), con
   `huella_kit()`, que no normaliza (la usa `satelite_kit`). La clave de un *link* se llama
   `hk_lnk_<relación>`, y la fecha de carga de cada modelo, `fecha_carga`: el comprobador las
   busca por esos nombres. Su fecha de carga sale de la columna de `vault.columna_carga`. Si tu
   *staging* no la tiene (el L4 no la pedía), añade `_loaded_at` (o `_airbyte_extracted_at`) al
   `select` de su modelo de *staging*: está en `raw`.
5. **La prueba de cuadre.** Copia `plantillas/pruebas/vault/plantilla_cuadre.sql` a
   `tests/vault/` del L4 (`mkdir -p ../l04-kit/tests/vault`) con un nombre que diga qué cuadra y
   complétala: devuelve las claves de *staging* que no llegaron a tu vault. `make dbt` en
   `l04-kit` construye el vault y ejecuta sus pruebas.
6. **Idempotencia del vault.** `make dev-prod` en `l06-kit` (construye *staging* en `dev_*`) y,
   aquí, `make vault`: construye tu vault en `dev` dos veces, la primera desde cero
   (`--full-refresh`) y la segunda incremental, y comprueba que la segunda no añade filas. Si
   cargaste con Airbyte y no tienes el `contrato.yml` completo del L3, `make dev-prod` puede no
   arrancar: en su lugar, construye solo
   *staging* en `dev` con el kit del L4,
   `make -C ../l04-kit dbt ARGS="build --target dev --select staging"`.
7. **El *lakehouse*.** `make lakehouse` exporta las tablas de los esquemas de `l7.yml` a
   `lakehouse/<esquema>/<tabla>.parquet` y a `lakehouse/proyecto.duckdb`. Copia
   `plantillas/consultas/plantilla_consulta.sql` a `consultas/` de este kit, al menos dos veces,
   con dos preguntas de tu proyecto, y `make comparar`: cada consulta, en PostgreSQL y en DuckDB.
8. **Comprueba y escribe la nota.** `(set -o pipefail; make comprobar | tee salida.txt)` y tu
   nota en `nota.md` (`nota_ejemplo.md` tiene una resuelta de otro dominio).

`make` sin nada lista las órdenes.

## Lo que comprueba `make comprobar`

Una línea por comprobación, `OK`, `AVISO` o `FALLO`, con el modelo, el fichero y la línea:

1. que `l7.yml` es válido y no le queda ningún `COMPLETA`;
2. que hay una *time spine*: un modelo con `time_spine` y su `standard_granularity_column`, o uno
   que se llama `metricflow_time_spine`, y que es el que dice `semantica.tiempo`;
3. que cada hecho de tu `modelo.yml` del L4 tiene su modelo semántico, con `agg_time_dimension`
   y entidades primaria y foránea;
4. que cada métrica de `l7.yml` está en tu capa semántica (`semantic_manifest.json`, que escribe
   `dbt parse`) con el tipo que declaras. Si declaras `tipo: ratio`, la métrica debe ser `ratio`
   o `derived`. Una media (`agg: average`), sea la métrica o una de las de entrada de una `ratio`
   o una `derived`, da AVISO: si la columna ya es un cociente por fila, la media de cocientes no
   es el cociente de las sumas, y se declara como `ratio`; si es una columna aditiva (un importe
   por fila), la media es correcta. El kit no adivina cuál es: lo decides tú;
5. con la base: que cada métrica responde a `mf query` por meses (`metric_time__month`), en una
   sesión de solo lectura, y que tu *time spine* cubre las fechas de cada hecho (si no, AVISO);
6. con la base, el *lakehouse*: que existe `lakehouse/proyecto.duckdb`, que tiene las tablas de
   los esquemas declarados (ni más ni menos) con los mismos recuentos que en PostgreSQL, que hay
   al menos dos consultas en `consultas/` y que cada una da lo mismo en los dos motores (vuelve a
   ejecutar `make comparar`);
7. el Data Vault: al menos un *hub* (`hub_…`) y un satélite (`sat_…`) en `models/vault/`; que sus
   claves usan `clave_hash()` (o `satelite_kit`); que son `materialized='incremental'` con
   `incremental_strategy='append'`; que leen *staging* (`ref('stg_…')`), nunca `source()` ni
   *marts*; que la columna de carga existe en el *staging* que leen (la busca entre `_loaded_at`,
   `_airbyte_extracted_at` y la de `vault.columna_carga`, en su SQL o en su YAML); que cada *hub*
   y *link* tiene `unique` y `not_null` en su clave hash y cada satélite un `unique` de su clave
   con `fecha_carga`, y que hay una prueba de cuadre en `tests/vault/` que lee tu vault y
   *staging* y no termina en `where false` (si compara lo que debe, lo juzga la corrección); que
   ningún YAML de `models/vault/` conserva un bloque `plantilla_…`. Un modelo
   de `models/vault/` sin esos prefijos es auxiliar: solo se le pide que no lea `raw`. Si no
   encuentra el kit del L6, avisa: `make vault` necesita su destino `dev`;
8. que no hay secretos en los ficheros del L4 ni de este kit: ninguna contraseña escrita en
   `profiles.yml`, ninguna clave secreta (`password`, `contraseña`, `token`, `clave`, `secret`,
   `api_key`…) con un valor escrito en `l7.yml` o en otro YAML de este kit (`env_var(…)` y
   `${…}` sí valen) y ningún valor de las claves secretas de los `.env` del L3 y del L4. Dice el
   fichero y la línea, nunca el valor.

Una plantilla completada puede conservar su cabecera y sus líneas `-- COMPLETA`: el comprobador
no mira los comentarios de Jinja (`{# … #}`) ni el texto de un comentario `--`. Pero un `{{ … }}`
dentro de un comentario `--` se ejecuta igual: borra la llamada a `hueco(…)`, no la comentes.

## Las otras órdenes

- **`make lakehouse`** usa la extensión `postgres` de DuckDB: DuckDB se conecta a tu base en solo
  lectura (`ATTACH … READ_ONLY`, y la sesión de PostgreSQL con
  `default_transaction_read_only=on`) y copia cada tabla con `COPY … TO … (FORMAT parquet,
  COMPRESSION zstd)`. Es la otra vía, a propósito: la plataforma del curso convierte los tipos con
  `pyarrow` precisamente para no descargar nada de Internet, y este kit enseña el camino corto y
  su coste. La primera vez, DuckDB **descarga** esa extensión a `.duckdb/extensiones` de este kit
  (lo dice en una línea; sin red, falla con una línea que dice qué hacer); después ya no la
  necesita. Las columnas `jsonb`, `json`, `interval` y las listas salen como texto (`col::text`,
  calculado por PostgreSQL), con un AVISO por columna: DuckDB y Parquet sí tienen esos tipos, pero
  su texto no es el mismo que el de PostgreSQL. Para que los dos motores comparen lo mismo, en
  tus consultas conviértelas también: `cast(col as text)`. Un `numeric` sin precisión o con más
  de 38 dígitos sale como `DOUBLE`, con su AVISO, en `make lakehouse` y en `make comprobar`:
  puede perder precisión; declara `numeric(p,s)` en tu modelo, con `p` de 38 o menos. Escribe
  primero en `lakehouse.nuevo/` y solo al final sustituye `lakehouse/`: si falla a mitad, la
  exportación anterior sigue entera.
- **`make comparar`** ejecuta cada `consultas/*.sql`, con el mismo texto, en PostgreSQL y en
  `lakehouse/proyecto.duckdb`, ordena las filas y las compara (los números, con una tolerancia
  relativa de 1e-9). Dice «iguales» o qué consulta difiere y en qué: las columnas, el recuento o
  la primera fila distinta, por su posición y su columna; **nunca los valores**. Escribe SQL que
  entiendan los dos motores (`cast(x as …)` en vez de `x::…`) y pon nombre a cada columna
  calculada con «as» (`count(*) as envios`): sin él, PostgreSQL la llama `count` y DuckDB
  `count_star()`.
- **`make vault`** comprueba antes, en el catálogo, que lo que leen tus modelos del vault existe en
  `dev_*` (si no, te remite a `make dev-prod` del L6: este kit no reconstruye *staging*); después
  construye `path:models/vault` dos veces en `dev`, con sus pruebas, sobre una copia del proyecto.
  No lee tu sal de los seudónimos: la sesión lleva una al azar, así que en `dev_vault` un
  seudónimo no es el real.
- **`make consultar METRICAS=… POR=dia|mes|anio`** pregunta a MetricFlow (`mf query`) por esas
  métricas agrupadas por día, mes o año, en una sesión de solo lectura. El kit lanza MetricFlow
  con `mf_sin_red.py`, que anula la pregunta a PyPI que hace `mf` en cada orden.

## Si algo falla

| Mensaje | Causa | Arreglo |
|---|---|---|
| «FALLO no encuentro …/l03-kit/.env» | El kit del L3 no está al lado. | `L3_KIT=$HOME/ruta/al/l03-kit` en cada orden. |
| «FALLO no encuentro …/l04-kit/dbt_project.yml» | El kit del L4 no está al lado. | `L4_KIT=$HOME/ruta/al/l04-kit` en cada orden. |
| «FALLO l7.yml, línea N: sin completar» | Ese `COMPLETA` sigue en el fichero. | Complétalo. |
| «FALLO dbt: tu proyecto del L4 no se lee (dbt parse)» | Un error en un YAML o un SQL del L4. | Lee el mensaje de dbt; `make dbt ARGS=parse` en `l04-kit` da el detalle. |
| «FALLO tiempo: sin time spine» | Hay métricas y ningún modelo con `time_spine`. | El paso 2. |
| «FALLO semantica: … sin modelo semántico» | Un hecho de `modelo.yml` sin el suyo. | El paso 3. |
| «FALLO metricas: … no está en tu capa semántica» | El `name` de la métrica no es el de `l7.yml`. | Que digan lo mismo. |
| «AVISO metricas: … es la media (agg: average) de una columna» | Una media, que solo está mal si la columna ya es un cociente. | Si lo es, `type: ratio`, con numerador y denominador. |
| «FALLO vault: …: lee raw con source()» | El modelo lee `raw`. | `ref('stg_…')`. |
| «FALLO vault: … no tiene la columna de carga» | Tu *staging* no trae `_loaded_at` (o la tuya). | Añádela al `select` de *staging* (paso 4); si su `select` es `select *`, declárala en `columns` de su YAML; o declara otra en `vault.columna_carga`. |
| «FALLO vault: sin prueba de cuadre» | No hay prueba en `tests/vault/`. | El paso 5. |
| «FALLO vault: faltan en dev …» (en `make vault`) | *Staging* no está construido en `dev_*`. | `make dev-prod` en el kit del L6 (sin `contrato.yml`, la orden del paso 5 en el del L4). |
| «FALLO vault: la segunda pasada cambia …» | Un modelo vuelve a añadir lo que ya tiene. | `is_incremental()` y `not exists`, o `satelite_kit`. |
| «FALLO lakehouse: no se pudo descargar la extensión postgres» | Sin red la primera vez. | Conéctate y vuelve a ejecutar `make lakehouse`. |
| «FALLO comparar: consultas/…: N filas en PostgreSQL y M en DuckDB» | El *lakehouse* es viejo o la consulta usa algo que DuckDB lee distinto. | `make lakehouse` otra vez; revisa la consulta. |
| «FALLO secretos: …, línea N» | Una contraseña o una clave escrita en un fichero. | Léela del entorno (`env_var`). |

La documentación de dbt y de MetricFlow que se enlaza en el capítulo es la de la versión más
reciente en línea; el kit fija dbt-core 1.12.5, dbt-postgres 1.11.0, dbt-metricflow 0.15.0 y
DuckDB 1.5.6 (`uv.lock`). Si algo no coincide, manda la versión del kit.
