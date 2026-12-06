# Kit del laboratorio L6: calidad y gobierno de tu proyecto

Con este kit añades a tu proyecto dbt del kit del L4 lo que hace falta para fiarse de él y para
saber de quién es cada cosa: pruebas de las claves y de tus reglas de negocio, frescura de las
fuentes, contratos de los *marts*, el gobierno en el esquema `meta` (propietarios y diccionario),
la comprobación de que ningún dato personal sale en claro de `raw` y dos destinos de dbt,
desarrollo (`dev`) y producción (`prod`). Todo sobre la misma base `proyecto` del kit del L3.

El kit **no trae la solución de tu proyecto** ni escribe en él: las plantillas de `plantillas/`
llevan huecos (`hueco(…)` y `COMPLETA`) y las copias o editas tú en el kit del L4, siguiendo los
pasos. `make comprobar` mira tu proyecto frente a lo que declaras en `calidad.yml` **sin escribir
nada**: lee la base con una conexión de solo lectura y analiza el proyecto con `dbt parse`, que
deja lo que genera en `target/` y `logs/` de **este** kit. Solo `make dev-prod` lanza dbt, y
construye en los esquemas `dev_*`.

El zip se descomprime en una carpeta `l06-kit/`. Déjala **junto a `l03-kit/` y `l04-kit/`** (y
`l05-kit/`, si lo tienes; en la organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y
entra en ella (`cd l06-kit`) para todas las órdenes. Si tus kits están en otro sitio, añade
`L3_KIT=$HOME/ruta/al/l03-kit`, `L4_KIT=$HOME/ruta/al/l04-kit` o `L5_KIT=$HOME/ruta/al/l05-kit` a
cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`) y tu carga hecha (`make cargar`).
- El kit del L4 con su sal (`make sal`), sus fuentes (`make fuentes`) y tu modelo completo
  (`make dbt` y `make comprobar` pasan).
- Opcional: el kit del L5. Si está, `make comprobar` compara sus crones con tus plazos de
  frescura.
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12 y dbt con las versiones exactas de
  `uv.lock`; la primera ejecución las descarga, así que necesitas red) y `make`.

## Pasos

Son los diez de la transferencia del capítulo, con sus mismos números y nombres; el capítulo
manda. Los pasos 2 a 8 cambian ficheros del kit del L4: tu proyecto es tuyo, así que los copias o
los editas tú (nunca con `cp` encima de un fichero que ya tienes). Al terminar cada uno, `make
dbt` en `l04-kit` debe seguir pasando, y `make comprobar`, aquí, da OK en lo de ese paso (ver «Lo
que comprueba `make comprobar`»).

1. **Conecta los kits.** Con la base del L3 levantada (`make -C ../l03-kit base`), `make
   comprobar`: casi todo falla, pero sale «OK dbt: tu proyecto del L4 se lee».
2. **Los destinos `dev` y `prod`.** Edita `profiles.yml` del L4 como dice
   `plantillas/profiles_fragmento.yml`: el destino que tenías pasa a llamarse `prod`, con los
   mismos esquemas, y es el destino por omisión (`target: prod`); `dev` es uno nuevo con
   `schema: dev_staging`. Así `make dbt` y `make comprobar` del L4 y el job del L5 siguen
   construyendo y leyendo lo mismo. Sustituye el contenido de `macros/esquemas.sql` del L4 por
   `plantillas/macros/esquemas_dev.sql` y completa su hueco: en `dev`, cada esquema con `dev_`
   delante. Añade a `dbt_project.yml` los bloques `models` y `seeds` del fragmento
   (`plantillas/dbt_project_fragmento.yml`): llevan `meta_diccionario` y la semilla de
   propietarios al esquema `meta` y activan `+persist_docs` en los *marts* (paso 7).
3. **Claves y relaciones.** dbt solo admite una descripción por modelo: si ya describes tus
   *marts* en un YAML (el `_marts.yml` del L4, por ejemplo), escribe allí lo de este paso y del 6;
   si no, copia `plantillas/models/_contratos.yml` a `models/marts/` del L4. Una entrada por
   *mart*, con `unique` y `not_null` en la clave de cada dimensión y en el grano de cada hecho
   (los de `modelo.yml`; con un grano de varias columnas, `not_null` en cada una y un `unique`
   sobre la expresión), y `relationships` en cada clave ajena.
4. **Reglas y severidad.** Escribe en `calidad.yml` tus reglas: qué dice cada una, su dimensión
   (exactitud, completitud, consistencia, actualidad, unicidad o validez), la prueba de dbt que la
   comprueba, su severidad (`error`: `dbt build` salta lo que depende del modelo, que ya está
   construido; `warn` avisa y sigue) y por qué esa severidad. Sin `severity`, una prueba es
   `error`; para `warn`, `config: {severity: warn}` en la prueba (lo muestra
   `plantillas/models/_contratos.yml`). Al menos dos son reglas de negocio con una prueba singular: copia
   `plantillas/pruebas/plantilla_regla.sql` a `tests/` del L4 (`mkdir -p ../l04-kit/tests` si no
   existe), una vez por regla, con un nombre que diga la regla (`assert_<regla>.sql`), y
   complétala.
5. **Frescura.** Escribe en `calidad.yml` los plazos de cada tabla de `raw` (`warn_after`,
   `error_after` y lo que tarda tu carga, `latencia`). Añade a `dbt_project.yml` del L4 el bloque
   `sources` del fragmento, con esos mismos plazos (los del fragmento son un ejemplo), y a la
   fuente `raw` de `models/staging/_fuentes.yml` la línea que dice qué columna fecha la carga,
   debajo de `schema: raw`:

   ```yaml
     config: {loaded_at_field: _loaded_at}
   ```

   `make fuentes` reescribe ese fichero: si lo vuelves a ejecutar, vuelve a añadirla (`make
   comprobar` te lo recuerda). Los plazos están en `dbt_project.yml` para que no se pierdan.
   `make comprobar` mira que estén declarados; los evalúa `dbt source freshness`, que ejecuta
   `make dev-prod` (paso 9) o, cuando quieras, `make -C ../l04-kit dbt ARGS="source freshness"`:
   PASS, WARN o ERROR STALE por tabla, según `max(_loaded_at)`.
6. **Contratos.** En el YAML del paso 3, cada *mart* lleva su contrato (`contract: {enforced:
   true}`) y cada columna su `data_type`, el tipo de PostgreSQL (`\d marts.<tabla>` en `make psql`
   del L3).
7. **Gobierno en `meta`.** Copia `plantillas/seeds/propietarios.csv` a `seeds/` y
   `plantillas/models/meta/meta_diccionario.sql` a `models/meta/` del L4 (créalas con `mkdir -p`
   si no existen), y complétalos. Pon `meta: {propietario: …}` en cada *mart* (en el YAML del
   paso 3) y el propietario y el custodio de cada capa en `calidad.yml`. Después, `make dbt` en
   `l04-kit`: construye en `prod`, con la semilla y el diccionario.
8. **Privacidad.** Con la base, `make comprobar` busca tus datos personales en claro fuera de
   `raw`. Si sale alguno, seudonimízalo en *staging* con `seudonimo()` o no lo lleves más allá de
   `raw`. Los esquemas de la carga cuentan como `raw`: `raw_staging` (dlt) y, si cargaste también
   con Airbyte (parte opcional del L3), `raw_airbyte` y `airbyte_internal`.
9. **Desarrollo y producción.** `(set -o pipefail; make dev-prod 2>&1 | tee dev-prod.txt)`
   construye tu proyecto en `dev_*`, comprueba que `prod` no ha cambiado, evalúa la frescura
   de tus fuentes (`dbt source freshness`, de solo lectura) y guarda la salida.
10. **Comprueba y escribe la nota.** `(set -o pipefail; make comprobar | tee salida.txt)` y tu
    nota en `nota.md` (`nota_ejemplo.md` tiene una resuelta de otro dominio).

`make` sin nada lista las órdenes.

## Lo que comprueba `make comprobar`

Una línea por comprobación, `OK`, `AVISO` o `FALLO`, con el modelo, el fichero y la línea:

1. que `calidad.yml` es válido y no le queda ningún `COMPLETA`;
2. que la clave de cada dimensión y el grano de cada hecho de tu `modelo.yml` del L4 tienen
   `unique` y `not_null` (una prueba o una restricción del contrato), y cada clave ajena,
   `relationships` hacia su dimensión;
3. que al menos dos reglas de `calidad.yml` tienen su prueba singular en `tests/`, con la
   severidad de la regla, y que cada prueba citada existe;
4. que cada tabla de la fuente `raw` tiene `loaded_at_field: _loaded_at` y `freshness`, con los
   plazos de `calidad.yml`. Si está el kit del L5, avisa cuando el periodo de tu *cron* (con el día
   del mes, el mes y el día de la semana en `*`: un día si la hora es un número; una hora si la
   hora es `*`) más lo que tarda la carga pasa
   de `error_after`: la frescura fallaría cada día sin que nada fuera mal. De otros *crones* dice
   que no puede estimar el periodo;
5. que cada *mart* tiene contrato forzado y `data_type` en cada columna;
6. el gobierno: `meta.propietario` en cada *mart*, con una fila en `seeds/propietarios.csv`; la
   semilla y `meta_diccionario` en el esquema `meta`, y `persist_docs` en los *marts*;
7. con la base: que ningún dato personal (`personales` del contrato del L3) está en claro fuera de
   `raw`, en ningún esquema (tampoco en `dev_*` ni en `meta`), y que `meta_diccionario` describe
   todos los *marts*. Dice el esquema, la tabla, la columna y cuántos valores, **nunca cuáles**.
   Busca valores iguales a los de `raw`: un dato transformado (en mayúsculas, recortado) no lo ve,
   y tampoco uno de pocos valores distintos, de valores cortos (menos de seis caracteres de
   media: la edad, el código postal) o muy repetido (más de cuatro filas por valor: el pueblo)
   copiado con otro nombre de columna; así no da falsos fallos con columnas de otro significado
   (la semana del año, un municipio). Revisa tú las columnas que vienen de `personales`;
8. los destinos: `prod` por omisión (si no, avisa), `dev` existe, y en `dev` cada modelo va a un
   esquema `dev_…` que no es de `prod`;
9. que no hay secretos en los ficheros del L4 ni de este kit: ninguna contraseña escrita en
   `profiles.yml` y ningún valor de las claves secretas de los `.env` del L3 y del L4. Dice el
   fichero y la línea, nunca el valor.

## Si algo falla

| Mensaje | Causa | Arreglo |
|---|---|---|
| «FALLO no encuentro …/l03-kit/.env y contrato.yml» | El kit del L3 no está al lado. | `L3_KIT=$HOME/ruta/al/l03-kit` en cada orden. |
| «FALLO no encuentro …/l04-kit/dbt_project.yml» | El kit del L4 no está al lado. | `L4_KIT=$HOME/ruta/al/l04-kit` en cada orden. |
| «FALLO calidad.yml, línea N: sin completar» | Ese `COMPLETA` sigue en el fichero. | Complétalo. |
| «FALLO dbt: tu proyecto del L4 no se lee (dbt parse)» | Un error en un YAML o un SQL del L4. | Lee el mensaje de dbt; `make dbt ARGS=parse` en `l04-kit` da el detalle. |
| «FALLO pruebas: … cita la prueba «…», que no está en tu proyecto dbt» | El nombre de la prueba no es el de su fichero. | El fichero de `tests/` sin `.sql`. |
| «FALLO claves: …: sin relationships hacia …» | Falta la prueba de la clave ajena. | `relationships` con `arguments: {to: "ref('dim_…')", field: …}`. |
| «FALLO frescura: raw.…: sin loaded_at_field: _loaded_at» | `make fuentes` reescribió `_fuentes.yml`. | Vuelve a añadir la línea del paso 5. |
| «FALLO contratos: …: sin data_type» | Una columna del contrato sin tipo. | Su tipo de PostgreSQL (`\d marts.<tabla>` en `make psql` del L3). |
| «FALLO destinos: en dev, … van a esquemas de prod» | `generate_schema_name` sin el hueco completado. | El paso 2. |
| «FALLO privacidad: …: N valores de raw.… en claro» | Un dato personal sin seudonimizar fuera de `raw`. | `seudonimo()` en *staging*, o no lo uses. |
| «FALLO privacidad: no hay esquema raw en tu base» | No has cargado con el kit del L3 (o solo con Airbyte). | `make cargar` en `l03-kit`. |
| «FALLO contratos: …: sin contrato forzado» | El *mart* no tiene `contract: {enforced: true}`. | El paso 6. |
| «FALLO gobierno: … no describe …» | `meta_diccionario` no tiene filas de esos *marts*. | Completa su hueco y `make dbt` en `l04-kit` (paso 7). |
| «AVISO frescura: raw.…: tu cron … carga cada día …» | El periodo del *cron* del L5 más la latencia pasa de `error_after`. | Sube `error_after` o carga más a menudo (paso 5). |
| «AVISO frescura: dbt source freshness terminó con el código N» (en `make dev-prod`) | Una tabla pasa de `error_after` (ERROR STALE): tus datos son más viejos que el plazo. | Vuelve a cargar, o revisa el plazo (paso 5). No cambia el resultado de `dev-prod`. |
| «FALLO secretos: profiles.yml, línea N: una contraseña escrita» | La contraseña en el fichero. | `password: "{{ env_var('PROYECTO_CLAVE') }}"`. |
| «FALLO dev-prod: en dev, tu proyecto escribiría en …» | `dev` va a esquemas de `prod`. | El paso 2: el kit no lanza dbt así. |
| «FALLO dev-prod: la base respondió con un error (…)» | Tu usuario no puede leer una tabla de `prod` (otra la creó). | Lee el mensaje; `make psql` en el L3 para ver de quién es. |

El propietario y el custodio de cada capa de `calidad.yml` solo los lee `make comprobar`: a
`meta` llegan los propietarios de `seeds/propietarios.csv` y los de cada *mart*.

La documentación de dbt que se enlaza en el capítulo es la de la versión más reciente en línea;
el kit fija dbt-core 1.12.5 y dbt-postgres 1.11.0 (`uv.lock`). Si algo no coincide, manda la
versión del kit.
