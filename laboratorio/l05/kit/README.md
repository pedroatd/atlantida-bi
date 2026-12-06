# Kit del laboratorio L5: orquestación de tu proyecto con Dagster

Con este kit orquestas tu proyecto con Dagster: la carga en crudo del kit del L3 y el modelo
dimensional del kit del L4 pasan a ser un solo grafo de assets, de `raw` a `marts`, con un job
que lo recorre entero, una planificación con su zona horaria, reintentos en la carga y una
vigilancia de `marts` (un sensor o una política de frescura). Todo sobre la misma base
`proyecto` del kit del L3.

El kit **no trae la solución de tu proyecto**: `definiciones.py` lleva marcas `# COMPLETA:` que
completas tú, y `make comprobar` mira si tus definiciones cumplen lo que declaras en
`orquestacion.yml` y ejecuta tu job dos veces.

El zip se descomprime en una carpeta `l05-kit/`. Déjala **junto a `l03-kit/` y `l04-kit/`**
(en la organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella
(`cd l05-kit`) para todas las órdenes. Si tus kits están en otro sitio, añade
`L3_KIT=$HOME/ruta/al/l03-kit` o `L4_KIT=$HOME/ruta/al/l04-kit` a cada orden (con `$HOME`, no
con `~`: zsh no lo expande detrás de `=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`) y tu carga funcionando
  (`make cargar`).
- El kit del L4 con su sal (`make sal`), sus fuentes (`make fuentes`) y tu modelo completo
  (`make dbt` pasa).
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, Dagster, dagster-dbt y dbt con las
  versiones exactas de `uv.lock`; la primera ejecución las descarga, así que necesitas red) y
  `make`.

## Pasos

1. `make manifest` lee tu proyecto dbt del L4 (`dbt parse`, sin conectar a la base) y deja su
   *manifest* en `target/manifest.json` de este kit. Las demás órdenes lo regeneran, así que
   un cambio en el L4 se ve en la siguiente.
2. `make dagster` abre la interfaz en <http://127.0.0.1:3001> (`PUERTO=3002` si está ocupado;
   se sale con Ctrl+C). Con la plantilla sin tocar ya carga: mira el grafo en *Assets* (la
   carga y tus modelos) y qué falta.
3. Completa `definiciones.py`, marca a marca (ver «Lo que completas»), y borra cada marca al
   terminarla.
4. Declara en `orquestacion.yml` la cadencia de cada tabla de tu contrato (su latencia, su
   *cron* y su zona), el nombre del job y si vigilas `marts` con un sensor o con una política
   de frescura, y por qué. Escribe tu nota en `nota.md` (`nota_ejemplo.md` tiene una resuelta de
   otro dominio).
5. `make materializar` ejecuta el job una vez, sin la interfaz (la corrida queda en *Runs* de
   `make dagster`).
6. `make comprobar` (ver «Lo que comprueba `make comprobar`»).

`make` sin nada lista las órdenes. Dagster guarda sus corridas en `.dagster/` de este kit
(`DAGSTER_HOME`): bórrala para empezar de cero. `make` la vuelve a crear con su configuración,
`.dagster/dagster.yaml`, que activa la frescura (`freshness: enabled: true`): la documentación
de Dagster lo pide para que la interfaz enseñe el estado de una política de frescura; en 1.13.25
ya está activa por omisión, y así queda explícito.

Para ver qué campos tiene un nodo del *manifest* (lo que recibe el traductor como
`dbt_resource_props`), imprime uno de tus modelos:

```bash
uv run --locked python -c "import json; n = json.load(open('target/manifest.json'))['nodes']; print(json.dumps(next(v for v in n.values() if v['resource_type'] == 'model'), indent=2)[:2000])"
```

## Lo que completas

- **La carga (`carga_raw`).** Un *multi-asset* con un asset por tabla de tu contrato del L3: dlt
  carga todas las tablas en una sola ejecución de `make cargar`, así que se materializan juntas.
  El cuerpo ejecuta `make -C <kit del L3> cargar` (con `ejecutar(…)` y `kit_l3()`, que da el
  kit) y da un `MaterializeResult` por tabla. Añade su `retry_policy`.
- **El traductor (`Traductor`).** Cómo se ve cada nodo de dbt en Dagster: la clave de cada fuente
  `raw.<tabla>` debe ser la del asset de carga (`raw/<tabla>`), o el linaje se corta entre la
  carga y *staging*; y el grupo de cada modelo, su capa.
- **El job, la planificación y la vigilancia.** El job cubre la carga y el modelo; la
  planificación lo lanza con el *cron* y la zona (`execution_timezone`) de `orquestacion.yml`;
  y al menos un asset de `marts` tiene un sensor o una política de frescura.

El modelo (`modelo`) ya está: ejecuta `dbt build` en tu kit del L4 con `dbt_con_sal.sh`, que pone
la sal de los seudónimos en la conexión solo para el proceso de dbt. Por eso Dagster lanza dbt
siempre por ese guion, y la sal nunca está en `definiciones.py` ni en el entorno de Dagster.

## Lo que comprueba `make comprobar`

Una línea por comprobación, `OK`, `AVISO` o `FALLO`, con el asset, el job o el fichero y la
línea:

1. que las definiciones cargan (como las carga Dagster) y no les queda ninguna marca
   `# COMPLETA:`;
2. que hay un asset de carga por tabla de tu contrato del L3;
3. que cada fuente de dbt tiene su asset de carga, sin linaje cortado; avisa, sin fallar, de las
   tablas del contrato que ningún modelo usa (cargar una tabla que aún no modelas es legítimo:
   dilo en tu nota);
4. que cada modelo y cada *snapshot* del L4 es un asset, en el grupo de su capa (no en
   `default`);
5. que el job de `orquestacion.yml` cubre la carga y el modelo;
6. que una planificación sobre ese job tiene un *cron* válido y su `execution_timezone`, arranca
   detenida y coincide con una cadencia de `orquestacion.yml`; que cada *cron* cumple la latencia
   de su tabla (el mayor hueco entre dos lanzamientos no pasa de ella; el día de 25 horas del
   cambio de hora no cuenta), y que cada cadencia tiene una planificación que lanza al menos tan
   a menudo (una sola carga trae todas las tablas: la más frecuente manda);
7. que al menos un asset de `marts` tiene la vigilancia que declaras (un sensor o una política
   de frescura). Un sensor reacciona cuando llega algo: avisa de que no ve que `marts` deje de
   llegar, y de si no lanza ningún job;
8. que la carga tiene `retry_policy`;
9. la idempotencia: ejecuta tu job dos veces y mira que `raw` tiene los mismos recuentos tras las
   dos y que la segunda termina bien. Solo se ejecuta cuando todo lo anterior pasa, y tarda lo
   que tardan dos cargas y dos `dbt build`. Si la carga falla dentro del job, Dagster cumple tu
   `retry_policy` antes de dar el FALLO: el comprobador tarda entonces lo que sumen sus esperas;
10. que no hay secretos en el código: ningún valor de las claves secretas de los `.env` del L3 y
    del L4 (la contraseña, la sal) aparece en los ficheros del kit, ni hay una URL con usuario y
    contraseña. Dice el fichero y la línea, nunca el valor.

## Si algo falla

| Mensaje | Causa | Arreglo |
|---|---|---|
| «FALLO no encuentro …/l03-kit/.env y contrato.yml» | El kit del L3 no está al lado. | `L3_KIT=$HOME/ruta/al/l03-kit` en cada orden. |
| «FALLO no encuentro …/l04-kit/dbt_project.yml» | El kit del L4 no está al lado. | `L4_KIT=$HOME/ruta/al/l04-kit` en cada orden. |
| «no encuentro …/target/manifest.json» | Aún no hay *manifest*. | `make manifest`. |
| «depends on a source named 'raw.…' which was not found» | Falta `make fuentes` en el L4. | `make fuentes` en `l04-kit`. |
| «FALLO definiciones.py, línea N: sin completar» | Esa marca sigue en el fichero. | Complétala y borra la marca. |
| «FALLO definiciones: no cargan: definiciones.py, línea N: …» | Un error de Python en esa línea. | Lee el tipo de error y la línea. |
| «completa «carga_raw» en definiciones.py» al materializar | El cuerpo de la carga sigue sin completar. | Complétalo. |
| «FALLO linaje: la fuente raw.… de dbt (asset …) no tiene asset de carga» | La clave de la fuente no es la del asset de carga, o la tabla no está en tu contrato. | El traductor (`get_asset_key`) y el contrato del L3. |
| «FALLO planificación: … no tiene execution_timezone» | Sin zona, el *cron* va en UTC. | `execution_timezone="…"`, la de `orquestacion.yml`. |
| «FALLO planificación: «…»: su cron … no cumple la latencia» | El *cron* lanza menos a menudo de lo que pide la latencia de esa tabla. | Parte de la latencia: un *cron* más frecuente, o revisa la latencia. |
| «FALLO planificación: «…» arranca activa» | `default_status=dg.DefaultScheduleStatus.RUNNING`. | Déjala detenida (`STOPPED`) y actívala en la interfaz tras probar el job. |
| «FALLO modelo: … en el grupo «default»» | El traductor no da el grupo. | `get_group_name` del traductor: la capa de cada modelo. |
| «FALLO idempotencia: … falló en …» | La carga o dbt fallan dentro del job. | `make materializar` y lee la corrida en `make dagster`. |
| «dbt_con_sal.sh: no encuentro PROYECTO_SAL» | El kit del L4 no tiene sal. | `make sal` en `l04-kit`. |
| «Falta la sal de los seudónimos» | dbt lanzado a mano, sin `dbt_con_sal.sh`. | El recurso `dbt` de `definiciones.py` usa `dbt_con_sal()`. |
| «FALLO secretos: …, línea N: el valor de PROYECTO_CLAVE …» | Una contraseña escrita en el código. | Léela del entorno (`os.environ`), que prepara `make`. |
| «AVISO …: tiene finales de línea de Windows (CRLF)» | Lo guardaste con el Bloc de notas. | `sed -i 's/\r$//' <fichero>` y edítalo con nano o con VS Code desde WSL. |
| «SupersessionWarning: … Use 'dg dev' instead» al abrir la interfaz | Dagster anuncia su orden nueva, `dg`, que el kit no usa. | Nada: la interfaz arranca igual. |
| «address already in use» al abrir la interfaz | El 3001 está ocupado. | `make dagster PUERTO=3002`. |

La documentación de Dagster que se enlaza en el capítulo es la de la versión más reciente en
línea; el kit fija Dagster 1.13.25 y dagster-dbt 0.29.25 (`uv.lock`). Si algo no coincide,
manda la versión del kit.
