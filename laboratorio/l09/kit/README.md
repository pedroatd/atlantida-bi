# Kit del laboratorio L9: el cuadro de mando de tu proyecto

Con este kit llevas a tu proyecto lo que el capítulo 18 y el 16 piden a un cuadro de mando: un
**panel para un actor**, escrito como código y con las reglas de diseño de la plataforma; la
**seguridad a nivel de fila** (RLS) sobre la dimensión que elijas, comprobada rol a rol; y una
**alerta** evaluada sobre tus periodos pasados, para ver si avisaría de algo o cansaría. Cierras
con una **nota** con el actor y la decisión, el diseño del panel, tus respuestas sobre la RLS y el
umbral de la alerta con el coste de cada error. Todo sobre la misma base `proyecto` del kit del
L3, con los *marts* que construiste en el L4.

El kit **no trae la solución de tu proyecto**: las plantillas de `plantillas/` llevan huecos
(`COMPLETA` y `-- COMPLETA:`) y las copias junto a `l9.yml` y las completas tú. El kit **solo
lee**: cada conexión a tu base es de solo lectura, con 60 s como mucho por consulta, salvo la de
`make rls`, que aplica tu `rls.sql` dentro de una transacción que **siempre se revierte** (`BEGIN
… ROLLBACK`) y comprueba después que no queda ningún rol, ninguna política ni la seguridad por
filas activada. Ninguna orden escribe fuera de esta carpeta ni en el kit del L4.

El zip se descomprime en una carpeta `l09-kit/`. Déjala **junto a `l03-kit/` y `l04-kit/`** (en
la organización del L0, en `$HOME/bi/mi-proyecto/laboratorios/`) y entra en ella (`cd l09-kit`)
para todas las órdenes. Si tus kits están en otro sitio, añade `L3_KIT=$HOME/ruta/al/l03-kit` o
`L4_KIT=$HOME/ruta/al/l04-kit` a cada orden (con `$HOME`, no con `~`: zsh no lo expande detrás de
`=`).

## Requisitos

- El kit del L3 con tu base levantada (`make base` en `l03-kit`). Del L3 solo se lee su `.env`
  (la conexión): no hacen falta `contrato.yml`, el esquema `raw` ni `_loaded_at`. Si cargaste con
  Airbyte (`raw_airbyte`, `_airbyte_extracted_at`), el kit sirve igual: solo lee tus *marts*.
- Tu modelo del L4 construido (`make dbt` en `l04-kit`): el panel y la alerta leen tus *marts*.
  Del kit del L4 solo se leen, si están, los nombres de las métricas de tu capa semántica del L7
  (`models/semantic/`), para avisar de un `kpi` que no es una de ellas. Sin ella, no se compara.
- Para `make rls`, que tu usuario de la base sea **dueño** de las tablas que proteges y pueda
  **crear roles** (`CREATEROLE`), como el usuario `proyecto` del kit del L3. Si no, `make rls`
  dice qué pedir a quien administra la base.
- [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12, psycopg y PyYAML con las versiones
  exactas de `uv.lock` la primera vez que ejecutas una orden; necesita red esa vez). El kit no
  usa dbt ni MetricFlow.

## Pasos

1. **Copia las plantillas** junto a `l9.yml`:

   ```bash
   # desde l09-kit/
   cp plantillas/panel.yml plantillas/rls.sql plantillas/alerta.yml .
   ```

   `make comprobar` dice ahora «sin completar» en cada parte: es lo esperado.

2. **El panel (`panel.yml`).** Elige un actor de tu proyecto y una decisión que tome con
   frecuencia, y escribe su panel: nivel, frecuencia, título, descripción, las filas y cada
   gráfico (`numero`, `linea`, `barras` o `tabla`) con su título (con la unidad entre
   paréntesis), su descripción y su `sql`, una sola consulta `select` o `with` sobre tus *marts*.
   Toda línea o barras lleva su vista de tabla (`tipo: tabla` con `tabla_de:`); como mucho seis
   series; la primera fila, con las cifras clave. Las reglas están en la cabecera de
   `plantillas/panel.yml`. Compruébalo con `make panel`.

3. **La RLS (`l9.yml` y `rls.sql`).** En la sección `rls` de `l9.yml`, la dimensión por la que
   separas (`tabla` y `columna`), las tablas que proteges (con la columna, o con `via` si la
   columna solo está en la dimensión), al menos dos roles con el valor que ve cada uno y el
   `lector`, el rol con el que lee tu herramienta de paneles, que debe verlo todo. En `rls.sql`,
   los roles (si no existen), sus permisos, la seguridad por filas de cada tabla y sus políticas,
   idempotente (que se puede aplicar dos veces sin error). Compruébalo con `make rls`: lo aplica
   dos veces dentro de una transacción que se revierte y mira qué ve cada rol, el lector y el
   dueño. Mientras dura, otras sesiones que escriben en esas tablas esperan unos segundos.

   - **La consola**: `make -C ../l03-kit psql` abre `psql` en tu base. Ahí, `\dp esquema.tabla`
     dice quién la lee: cada línea de «Access privileges» es `rol=permisos/quien_los_dio`, y una
     `r` en los permisos es SELECT.
   - **Los valores de tu dimensión**: en esa consola, `select distinct barrio from
     marts.dim_parcela;` (con tu tabla y tu columna). Escríbelos en `roles` tal cual salen.
   - **El actor y la dimensión**: la dimensión separa a quien mira el panel (cada rol, un valor),
     con al menos dos valores con filas; protege las tablas de tu panel que la llevan o que
     llegan a ella por una clave.
   - **Una tabla sin la columna ni una clave que llegue a la dimensión** no se declara en
     `tablas`: no se puede separar por ella. Di en tu nota qué harías con ella.
   - **Sin herramienta de paneles**, o si la tuya se conecta con el dueño de las tablas, pon en
     `lector` un rol de lectura que crees en `rls.sql` (como `huerta_lector`): es el que usaría
     tu herramienta.
   - **Una vista** no lleva la RLS de sus tablas: sin `security_invoker = true` se ejecuta como
     su dueño y enseña todas las filas a quien la lee. No des SELECT a estos roles en vistas así.

4. **La alerta (`alerta.yml`).** Sobre un gráfico de tu panel: una consulta `select` que
   devuelve un número, el operador, el umbral (justificado por el coste de cada error, no por
   lo que ves en tus datos) y el histórico: la misma consulta para un periodo (`%(periodo)s`) y
   la lista de tus periodos cerrados. Compruébala con `make alerta`: dice si saltaría con el
   último dato y en cuántos de tus periodos cerrados (los 24 últimos como mucho). Si salta en
   todos o en ninguno, un AVISO para que lo compares con la frecuencia que esperabas al
   justificarlo: «0 de N» no prueba que no salte nunca (con N periodos sin saltos, la frecuencia
   aún puede rondar 3 de N). Con menos de 12 periodos, el AVISO es que son pocos para contrastar.
   Si no encaja, revisa la justificación (y con ella, si cambia, el número; nunca el número solo
   para quitar el AVISO) y explica en tu nota qué decides. El operador va entre comillas (`">"`).

5. **La nota (`nota.md`).** Sustituye cada `<…>`: el actor y la decisión, el diseño del panel,
   tus respuestas sobre la RLS (filas comunes, tabla sin la columna, dueño y superusuario,
   conexión de la herramienta y dónde iría para que persista) y el umbral de la alerta con el
   coste de cada error. `nota_ejemplo.md` tiene una resuelta de Huerta Común, un proyecto
   inventado de otro dominio.

6. **`make comprobar`**, hasta que no quede ningún FALLO. Es lo que entregas para el L12, en la
   carpeta `cuadro-de-mando/` de tu proyecto (copia `panel.yml`, `rls.sql`, `alerta.yml`, `l9.yml`
   y `nota.md`).

## Lo que comprueba `make comprobar`

| Parte | Qué comprueba |
|---|---|
| `l9.yml` | YAML válido, sin ningún `COMPLETA`; la sección `rls` con su dimensión, tablas, al menos dos roles y el lector |
| panel | `panel.yml` con las reglas de diseño; cada consulta, en solo lectura y en menos de 60 s; las vistas de tabla con las mismas columnas que su gráfico; como mucho seis series; un número, una fila y una columna. AVISO si la primera fila no son números, si hay más de 12 gráficos o si un `kpi` no está en tu capa semántica |
| rls | el texto de `rls.sql` (solo las sentencias admitidas, con su línea); las tablas existen, no son vistas, tienen las columnas de `l9.yml` y eres su dueño; el lector existe (o lo crea `rls.sql`); puedes crear los roles; el valor de cada rol está en la dimensión; aplicado dos veces sin error; cada rol ve solo su valor y todo su valor, y no puede leer otra tabla o vista que deje ver otros valores; el lector y el dueño lo ven todo, y cada otro rol que ya leía una tabla sigue viendo lo que veía; no queda nada. AVISO si la dimensión tiene un solo valor |
| alerta | la forma de `alerta.yml` (solo `select`, el gráfico existe en `panel.yml`, el histórico); con el último dato, si saltaría; en tus periodos cerrados, en cuántos. AVISO si salta en todos o en ninguno, o si hay menos de 12 periodos |
| nota | las cuatro secciones, con su título y algo escrito, sin los huecos `<…>` de la plantilla |
| secretos | ningún valor secreto de los `.env` ni del entorno, ni una contraseña escrita, en los ficheros del kit: dice el fichero y la línea, nunca el valor |

Ningún mensaje muestra un valor de tus datos: ni el resultado de una consulta, ni los valores de
la dimensión de tu RLS (los de `roles`), ni recuentos de filas. Dicen la parte, el fichero, la
línea, la clave, la tabla, el rol y la regla. `make comprobar --sin-base` no se puede pedir por
make; para comprobar solo la forma, sin tu base: `uv run --locked python comprobar_l9.py
--sin-base`.

## Las otras órdenes

- `make panel`, `make rls` y `make alerta`: cada parte por separado, con su línea final (`panel:
  OK`, `rls: sin completar`…).
- `make` sin nada: la lista de órdenes.

## Si algo falla

- **FALLO no encuentro …/l03-kit/.env**: descomprime el kit junto a `l03-kit/` o di dónde está
  (`make comprobar L3_KIT=$HOME/ruta/al/l03-kit`).
- **no se pudo conectar**: levanta tu base (`make base` en `l03-kit`).
- **no eres dueño de …** o **tu usuario no puede crear roles (CREATEROLE)**: pide a quien
  administra la base que te ceda las tablas o te dé `CREATEROLE`, o que aplique él el fichero.
- **… es una vista**: la seguridad por filas no se pone en una vista, y una vista sin
  `security_invoker = true` muestra todas las filas a quien la lee. Declara la tabla de la que
  lee (y crea la vista `WITH (security_invoker = true)`) o materialízala como tabla en dbt.
- **… puede leer …, que no tiene RLS y deja ver otros valores**: quita ese GRANT de `rls.sql`
  (o, si es una vista, créala con `security_invoker = true`).
- **el valor del rol … no está en …**: escríbelo en `roles` tal como sale en tus datos.
- **otra sesión usa la tabla**: espera a que termine `make dbt` o tu orquestador y repite.
