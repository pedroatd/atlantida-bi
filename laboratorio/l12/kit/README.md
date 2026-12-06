# Kit del laboratorio L12: proyecto final

Con este kit preparas y compruebas la **entrega** de tu proyecto final: el documento, las
transparencias y el código y la configuración de todas las herramientas, en el repositorio git de
tu proyecto (el que creaste con el kit del L0).

- `make preparar` copia a tu proyecto lo que le falte de `plantilla/`: `entrega.yml` (dónde está
  cada pieza y tus preguntas), `definicion/definicion.yml`, `resultados/evaluacion.yml` y un
  `LEEME.md` que dice qué va en `documento/`, `fuentes/`, `sinteticos/` y `transparencias/`;
- `make comprobar` mira la entrega por grupos y dice qué falta o qué arreglar;
- `make ejemplo` crea, junto a tu proyecto, la entrega de ejemplo de Atlántida Hoteles, para
  leerla y comprobarla;
- `make sinteticos` genera los datos sintéticos de ejemplo (Rueda Libre) en tu proyecto.

El zip se descomprime en una carpeta `l12-kit/`. Muévela a `laboratorios/` de tu proyecto, junto a
los kits que ya usaste, y entra en ella (`cd laboratorios/l12-kit`) para todas las órdenes. Así las
rutas por omisión ya valen:

| Variable | Por omisión | Qué es |
|---|---|---|
| `ENTREGA` | `../..` | la raíz de tu proyecto (su repositorio git) |
| `L0_KIT` | `../l00-kit` | el kit del L0, cuyo comprobador se ejecuta en el grupo `repositorio` |
| `PLATAFORMA` | `../../../atlantida-bi` | tu clon de la plataforma (solo para `make ejemplo`) |
| `DESTINO` | `../../../ejemplo-atlantida` | dónde crea `make ejemplo` la entrega de ejemplo |

Si tus carpetas están en otro sitio, fíjalas en la orden (`make comprobar
ENTREGA=$HOME/bi/mi-proyecto L0_KIT=$HOME/bi/l00-kit`). Una ruta que empieza por `~` (que zsh, en
macOS, no expande tras `=`) se toma como tu carpeta personal, y las rutas con espacios valen.

## Requisitos

`make`, `git` y [`uv`](https://docs.astral.sh/uv/), como en el L0 (uv instala Python 3.12 y la
versión exacta de PyYAML de `uv.lock`; la primera vez necesita red), y el kit del L0 descomprimido
(lo usa `make comprobar`). Para `make ejemplo`, además, `curl` y tu clon de la plataforma.

## Cómo organizar la entrega

Tu entrega es el repositorio de tu proyecto, con su historia (o su zip con la carpeta `.git/`).
`entrega.yml`, en la raíz, da la ruta de cada pieza, así que puedes organizarla como quieras. Por
omisión, las carpetas del guion de la entrega:

```text
mi-proyecto/
├── README.md                 qué hay, requisitos, cómo reproducirlo y cifras de control
├── proyecto.yml              la ficha del L0
├── entrega.yml               dónde está cada pieza y tus preguntas, con su trazabilidad
├── documento/                proyecto.pdf y su fuente
├── transparencias/           presentacion.pdf y su original
├── definicion/               definicion.yml (actores, objetivos, métricas base, KPI y acciones)
├── resultados/               evaluacion.yml (acciones que propones y evaluación de su efecto)
├── fuentes/                  LEEME.md de los datos originales: enlace, fecha y licencia
├── sinteticos/               el generador, su README.md y verdad.json
├── datos/                    ignorado por git: tus datos y el SQL generado (datos/sinteticos/)
├── carga/                    configuración de Airbyte exportada (o el código de dlt)
├── dbt/                      el proyecto dbt completo, sin target/ ni logs/
├── orquestacion/             el proyecto de Dagster (si lo usas)
├── ia/                       scripts, prompts versionados y conjunto etiquetado (si los usas)
├── cuadro-de-mando/          el código de Dash o la exportación de Superset
├── laboratorios/             los kits de los laboratorios (este, en laboratorios/l12-kit)
└── .env.example              las variables de entorno que hacen falta, sin valores reales
```

Hay dos diferencias con el guion del aula, porque el L0 obliga a que git ignore `datos/`: los
sintéticos van en `sinteticos/` (no en `datos/sinteticos/`), y los originales se describen en
`fuentes/LEEME.md`. Si tu código está en los kits de los laboratorios (`laboratorios/l03-kit` …
`l11-kit`), pon en `entrega.yml` `carga: laboratorios/l03-kit`, `transformacion:
laboratorios/l04-kit` y `orquestacion: laboratorios/l05-kit`, y los del L6 al L11 donde encajen,
por ejemplo `ia: laboratorios/l08-kit` y `cuadro_de_mando: laboratorios/l10-kit`. El del L11 no
tiene clave propia: su carpeta va en `laboratorios/l11-kit` y lo citas en el documento. `carga` y `transformacion` son obligatorias aunque prepares la entrega sin
la plataforma: la carga es la carpeta con lo que lleva tus datos a tu base (la configuración de
Airbyte exportada, el código de dlt o tu script de carga), y la transformación, tu proyecto dbt,
con su `dbt_project.yml` y sus modelos. Una pieza que está en otro repositorio se escribe
`{externo: <url>, carpeta: <ruta>, version: <texto>}`: el kit no la puede comprobar y da un AVISO.

## Pasos

1. `make preparar`. Solo escribe si `ENTREGA` es la raíz de un repositorio git con `proyecto.yml`
   (tu proyecto del L0). Copia lo que falte de `plantilla/` y nunca pisa nada:

   ```
   copiado definicion/definicion.yml
   se conserva entrega.yml
   ```

   Si das con `FALLO preparar: ENTREGA=… no es tu proyecto (sin proyecto.yml): mueve el kit a
   laboratorios/ o fija ENTREGA=…`, es que el kit no está en `laboratorios/` de tu proyecto (por
   ejemplo, lo descomprimiste en `~/bi/l12-kit`, y `../..` es tu carpeta personal): no se ha
   escrito nada. Tampoco escribe a través de un enlace simbólico que salga de tu proyecto (o esté
   roto): lo dice con una línea `FALLO preparar: no copio …` y copia el resto. Si usas la copia
   del kit que trae tu clon de la plataforma (`laboratorio/l12/kit`), `ENTREGA` cae dentro del
   clon: antes del `FALLO` sale `AVISO preparar: ENTREGA=… está dentro de tu clon de la
   plataforma (…)`, con la ruta resuelta. Usa el kit de `l12-kit.zip`, en `laboratorios/` de tu
   proyecto.
2. Completa cada `COMPLETA` de `entrega.yml`, `definicion/definicion.yml` y
   `resultados/evaluacion.yml`. Cada uno trae comentado un ejemplo completo de Café Duna, la
   cafetería inventada del guion.
3. `make comprobar`, o un solo grupo con `make comprobar SOLO=grupo`. Da una línea por problema:

   ```
   FALLO entrega.yml: preguntas[P1].kpis: «nps» no es ningún KPI de definicion.yml
   AVISO entrega.yml: piezas.documento: sin la fuente o el original junto al PDF en documento/ (…)
   ```

   Corrige cada `FALLO` (cada línea dice el fichero, la clave y qué hacer) y vuelve a ejecutarlo
   hasta que termine con `OK entrega: ../.. lista (N avisos)`: sale con 0 cuando no hay fallos. Con
   fallos, las últimas líneas dicen cuántos hay y por qué grupo empezar, en el orden de los pasos
   del capítulo (`Empieza por el grupo …: make comprobar SOLO=…`; con `SOLO=`, no se repite). Los `AVISO` no impiden entregar, pero léelos. Con `SOLO=`, la última
   línea acaba en `solo en el grupo …`: ese grupo pasa, pero la entrega solo está lista cuando
   pasa sin `SOLO`.

`make comprobar` mira el **índice de git**: lo que no esté en seguimiento (`git add`) no cuenta
como entregado. Después de corregir, vuelve a hacer `git add` antes de comprobar.

## Qué mira cada grupo

En este orden (`SOLO=` acepta cada nombre):

| Grupo | Qué mira |
|---|---|
| `repositorio` | Ejecuta el comprobador del kit del L0 (`L0_KIT`) sobre tu proyecto y copia sus líneas `FALLO` y `AVISO` tal cual: `.gitignore` con `.env` y `datos/`, nada de eso en seguimiento, ninguna contraseña, *token* o clave escrita tal cual (dice el fichero y la línea, nunca el valor), `proyecto.yml` válido y `docs/definicion.*` |
| `preguntas` | Entre 3 y 5 preguntas en `entrega.yml`, cada una trazable: su actor, su objetivo y sus KPI existen en `definicion.yml`, y sus columnas son `tabla.columna` |
| `definicion` | `definicion.yml`: el periodo base y el evaluado (años enteros, como `2030`; obligatorios: sin ellos, una meta no tiene periodo base ni horizonte), actores, métricas base, KPI (su fórmula usa exactamente sus métricas), objetivos (línea base, criterios y pesos que suman 1) y acciones (criterio de éxito, ventana, inicio y método). Sin guardarraíl, o con un criterio de éxito que va contra el sentido de su KPI, un AVISO |
| `resultados` | La respuesta y la evidencia de cada pregunta. Si una pregunta no está en `proyecto.yml`, un AVISO |
| `evaluacion` | `resultados/evaluacion.yml`: las acciones que propones (con inicio posterior al periodo evaluado) y cada evaluación, con su método y sus comprobaciones (cap. 20, «Del análisis a la acción»), atada al diseño de su acción y con la regla de «concluyente» del cap. 20 (ver más abajo). Si tienes sintéticos, al menos una evaluación compara con tu `verdad.json` |
| `codigo` | `README.md` con `## Qué hay`, `## Requisitos`, `## Cómo reproducirlo` (con las órdenes en un bloque de código) y `## Cifras de control`; cada pieza de código y de datos existe y está en seguimiento; la transformación tiene `dbt_project.yml`; ni `target/`, ni `logs/`, ni `.venv/`, ni `node_modules/` en seguimiento; versiones fijadas; `.env.example` si el código lee el entorno. Un SQL de más de 5 MB o un `.dump`, un AVISO |
| `documentos` | Un PDF de verdad (que empiece por `%PDF-`), en seguimiento, en `documento` y en `transparencias`, con su fuente al lado (si no, un AVISO) |

Sin el `.git/` de tu proyecto, el comprobador da una sola línea: `FALLO entrega: … no es un
repositorio git (falta la carpeta .git/): …`. Sin el kit del L0, `FALLO repositorio: no existe
L0_KIT=…: fija L0_KIT=ruta/al/l00-kit`.

## Resultados y evaluación

En `resultados/evaluacion.yml`, cada evaluación tiene `estado: evaluada` (por omisión) o `plan`
(solo el diseño: `notas_diseno` y aún sin estimación). Una evaluación de tus datos sintéticos
compara lo que estimas con el efecto que tú sembraste:

```yaml
verdad:
  fichero: sinteticos/verdad.json
  campo: efecto.factor_espera   # la ruta con puntos del valor en verdad.json
  valor: 0.6                    # el mismo valor que hay ahí: el kit lo comprueba
  en_unidad: -1.6               # tu conversión a la unidad de la estimación
```

El kit comprueba que `valor` coincide con `verdad.json` (y solo dice si coincide, nunca el valor).
`en_unidad` es tu conversión, que el kit no comprueba: la compara con tu `intervalo` para ver si
`recuperado` es coherente. Sin `en_unidad`, compara `valor` y da un AVISO: un factor (como el 0,6
de arriba) no está en la unidad de tu estimación; si tu efecto es aditivo, `en_unidad` es el mismo
valor. Si el intervalo contiene el 0, o es más de 4 veces más ancho que ese efecto (en valor
absoluto), `recuperado: true` da un AVISO: un intervalo así no distingue el efecto de ningún
efecto, así que el efecto no se rechaza, pero no se ha recuperado. Si el efecto conocido es 0
(unos sintéticos de control, sin efecto), basta con que el intervalo contenga el 0. Se valoran el
método y la explicación: recuperar el efecto cuenta, y no recuperarlo es un resultado válido si el
método era el adecuado y `explicacion` dice por qué (potencia, contaminación, especificación).

La recuperación se mide sobre tus sintéticos, con el efecto que sembró tu generador: aplica tu
método a esos datos y compara con su `verdad.json`. Una estimación hecha con datos sin ese efecto
(por ejemplo, el bloque del kit del L11 sobre tus datos reales) no prueba la recuperación: va con
`verdad: no_disponible` y su `motivo` (un AVISO), y no cuenta como la evaluación que compara con
`verdad.json`.

Además, el kit ata cada evaluación al diseño de su acción y aplica la regla del cap. 20:

- **Diseño.** El `inicio`, la `ventana_dias` y el `metodo` de la evaluación son los de la acción
  (en `definicion.yml` o en `propuestas`): la ventana se fija al diseñar la acción, no después de
  ver los datos. Si no coinciden, un AVISO (otro método puede ser un análisis de sensibilidad:
  explícalo en el documento).
- **Propuestas.** Una propuesta empieza después del periodo evaluado: no hay datos con los que
  evaluarla. Su evaluación es un plan (`estado: plan`) o, como en la entrega de ejemplo,
  ilustrativa (`ilustrativa: true`); evaluada sin más, FALLO.
- **Plan.** Un `estado: plan` no lleva resultados: ni `estimacion`, `intervalo`, `unidad`,
  `concluyente`, `verdad` ni `recuperado`.
- **Comprobaciones.** `tendencias_paralelas` (la tendencia previa de los dos grupos), `placebo`
  (fechas ficticias), `sensibilidad` (repites la estimación con otra especificación, por ejemplo
  sin las unidades o los días afectados por otra acción, y comparas) y `sin_contaminacion`:
  ninguna otra acción afecta a las mismas unidades en la ventana evaluada. Si otra coincide, no
  pongas `sin_contaminacion`: di el solape en el documento (o en `notas_diseno`) y añade
  `sensibilidad`.
- **Concluyente.** `true` exige la comprobación `placebo` (con `diferencias_en_diferencias`,
  también `tendencias_paralelas`). Si no se puede determinar, `concluyente: null` con
  `motivo_concluyente`. Si das también `tendencia_previa`, `error_placebo` (la raíz de la media de
  los cuadrados de los placebos) y `n_placebos`, el kit aplica la regla de la plataforma: es
  concluyente si |`estimacion`| supera 2 veces la mayor de |`tendencia_previa`| y `error_placebo`;
  con menos de 20 placebos o con el error placebo en 0, no se decide (`null`), y tampoco da
  `true` si faltan las comprobaciones que exige `true` (con `diferencias_en_diferencias`, también
  `tendencia_previa`). Si tu `concluyente` no coincide con la regla, un AVISO.

## Datos sintéticos de ejemplo

`make sinteticos` ejecuta `ejemplo/generar_sinteticos.py` (Rueda Libre, una red inventada de
talleres de bicicletas) sobre tu proyecto, con `SEMILLA=7`: deja `sinteticos.sql` y `cambios.sql`
en `datos/sinteticos/` (`SALIDA`, ignorado por git: se regeneran) y `verdad.json` en `sinteticos/`
(`VERDAD`), que sí se entrega. Como `preparar`, solo escribe en tu proyecto: `SALIDA` y `VERDAD`
se leen desde él y no pueden salir de él con `..` ni por un enlace simbólico (una ruta absoluta sí
vale). Cubren dos años, el periodo base (2030) y el evaluado (2031), con el efecto sembrado en el
evaluado: `make impacto` del kit del L11 los mide también con diferencias en diferencias o antes y
después, que comparan con la misma ventana un año antes. Pero con ellos `concluyente` queda `null`:
con dos años y tres talleres caben menos de 20 fechas placebo (cada una necesita su año de
comparación dentro de los datos y terminar antes del inicio) y, con diferencias en diferencias,
no hay un año más para la tendencia previa. Adapta el generador a tu dominio, cópialo a
`sinteticos/` y explica en su `README.md` la semilla y el efecto; si quieres que la regla decida,
haz que cubra más años antes de la ventana, los que den al menos 20 placebos y, con diferencias
en diferencias, la tendencia previa.

Para ejecutar el tuyo, `make sinteticos GENERADOR=sinteticos/generar.py` (la ruta, desde tu
proyecto y sin `..`). Tu generador acepta `--semilla N --salida CARPETA --verdad FICHERO`, como el
de ejemplo, escribe los SQL en `--salida` y `verdad.json` en `--verdad`, y se ejecuta con el Python
del kit (la biblioteca estándar y las dependencias de su `uv.lock`); si necesita otras, ejecútalo
tú con las mismas opciones. Si `verdad.json` ya existe, se sustituye, y la orden lo dice.

## La entrega de ejemplo

`make ejemplo` crea en `DESTINO` (una carpeta nueva o vacía; si no, no toca nada) la entrega de
ejemplo de Atlántida Hoteles, como repositorio git con todo añadido: copia `ejemplo-atlantida/`,
toma `definicion/definicion.yml` de tu clon de la plataforma (`PLATAFORMA`) y descarga los dos PDF
del libro (documento y transparencias). Sin el clon, una línea `FALLO` dice qué variable fijar; sin
red, el ejemplo queda creado y la línea `FALLO` dice de dónde copiar los dos PDF. Después,
`make comprobar ENTREGA=../../../ejemplo-atlantida`.

Usa el kit desde `laboratorios/` de tu proyecto, no desde la copia de tu clon de la plataforma
(`laboratorio/l12/kit`): desde ahí, `DESTINO` y `PLATAFORMA` caen dentro del clon, y `make
ejemplo` crearía en él un repositorio git anidado, que rompe el `git add -A` del clon. Por eso,
con `DESTINO` dentro de un clon (o en su raíz), da `FALLO ejemplo: DESTINO=… está dentro de tu
clon de la plataforma (…)`, con la ruta resuelta, y no escribe nada: fija `DESTINO` en una carpeta
fuera del clon. Con `PLATAFORMA` dentro del clon pero no en su raíz, da un `AVISO ejemplo:
PLATAFORMA=…`, que no cambia lo que hace la orden. Con `PLATAFORMA` en la raíz de tu clon y
`DESTINO` fuera de él, no hay aviso.

## Si corriges entregas

El comprobador lee la entrega sin ejecutar nada de ella y neutraliza la configuración de git que
traiga (`core.fsmonitor`, ganchos) y las variables de git del entorno (`GIT_DIR`…), pero una
entrega es código ajeno: compruébala en una copia desechable o en un contenedor, nunca en tu
carpeta de trabajo.
