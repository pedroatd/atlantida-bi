# Kit del laboratorio L1: explorar los datos

Con este kit miras qué hay en unos datos antes de decidir nada sobre ellos:

- `perfilar.py` saca el **perfil** de cada tabla: filas, candidatas a clave y, por columna, el
  tipo, los nulos, los valores distintos, el mínimo, el máximo y los más frecuentes;
- `diccionario.py` genera desde el perfil el esqueleto del **diccionario de datos**, que
  completas tú;
- en `hallazgos.yml` anotas tus **hallazgos**: lo que has visto que afecta a la calidad de los
  datos, con su evidencia y lo que harás;
- `comprobar_diccionario.py` comprueba la forma del diccionario y de los hallazgos (nunca si tus
  respuestas son las «buenas»: eso lo decides y lo justificas tú).

El zip se descomprime en una carpeta `l01-kit/`: entra en ella (`cd l01-kit`) para todas las
órdenes.

## Requisitos

`make` y [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12 y las dependencias exactas de
`uv.lock`; la primera vez necesita red). El kit lee, sin cambiar nada, dos carpetas vecinas:

| Variable | Por omisión | Qué lee de ahí |
|---|---|---|
| `L3_KIT` | `../l03-kit` | `.env` (la conexión a la base de tu proyecto), `contrato.yml` (sus columnas `personales`) y `datos/` |
| `DATOS` | `$(L3_KIT)/datos` | los CSV de tu proyecto |
| `PLATAFORMA` | `../../../atlantida-bi` | `platform/.env` de tu clon de la plataforma del curso (`DWH_PORT`, `DWH_USER`, `DWH_PASSWORD` y `DWH_DB`) |

Los valores por omisión son los de la organización que recomienda el L0: el clon en
`~/bi/atlantida-bi` y los kits en `~/bi/mi-proyecto/laboratorios/` (`l01-kit/`, `l03-kit/`…, uno
al lado del otro). Si tus carpetas están en otro sitio, dilo en la orden:
`make perfil L3_KIT=../otra/l03-kit` o `make perfil-atlantida PLATAFORMA=$HOME/otra/atlantida-bi`
(mejor `$HOME/…` que `~/…`: zsh, el shell de macOS, no expande `~` tras `=`; el kit lo cambia
por tu carpeta personal igualmente). Si una ruta no existe, el kit dice qué variable fijar.

## Pasos con la plataforma del curso (parte guiada)

1. Con el almacén de tu clon levantado y su esquema `raw_pms` cargado (L3), ejecuta
   `make perfil-atlantida`. Escribe `perfil-atlantida/perfil.md` y `perfil-atlantida/perfil.json`
   con **todas** las tablas del esquema. Para otro esquema: `ESQUEMA=…`. Como sus tablas son
   grandes, las estadísticas de columna salen por omisión de una muestra del 5 % (el número de
   filas es exacto); `MUESTRA=100` lee las tablas enteras, más despacio.
2. Lee el perfil tabla por tabla y, con las preguntas de cada dimensión de calidad del capítulo,
   anota al menos tres hallazgos en un fichero propio (copia `hallazgos.yml` a, por ejemplo,
   `hallazgos-atlantida.yml`). Cada uno lleva la evidencia que lo muestra: una consulta SQL que
   puedas repetir o una métrica del perfil.
3. `make comprobar-hallazgos HALLAZGOS=hallazgos-atlantida.yml` comprueba su forma.

## Pasos con tu proyecto

1. Si aún no tienes los datos de tu proyecto, genera los del proyecto de ejemplo con el kit del
   L3 (`uv run python ejemplo/generar.py --salida datos-ejemplo --semilla 7`, desde `l03-kit/`)
   y copia sus CSV a `l03-kit/datos/` (lo explica `l03-kit/ejemplo/README.md`).
2. `make perfil` perfila los CSV de `DATOS` y, si el kit del L3 tiene su base (`.env`, tras
   `make base`), las tablas de `proyecto_origen` y las de `proyecto.raw`. Escribe `perfil/`.
3. `make diccionario` genera `diccionario.yml`, con **una entrada por tabla** aunque esté en
   varios sitios (su CSV, `proyecto_origen` y `proyecto.raw`): `ubicaciones` lista dónde está,
   y se agrupan por el nombre que deja dlt (`Préstamos.csv` y `raw.prestamos`; las columnas,
   `Fecha Alta` y `fecha_alta`). Sustituye cada `COMPLETA`:
   - por tabla: `descripcion`, `grano` (qué representa una fila), `clave` (lista de columnas) y
     `origen` (qué sistema o persona produce los datos y cómo llegan);
   - por columna: `descripcion`, `tipo_semantico`, `unidad` (o `-`), `personal` y
     `admite_nulos` (`true` o `false`) y, en las de pocos valores distintos, `valores`: los
     permitidos, una lista (`valores: [a, b]`) o un rango entre comillas
     (`valores: "rango: 0–120"`: sin ellas, el YAML no es válido).

   Las columnas técnicas de la carga (`_dlt_*`, `_airbyte_*`, `_loaded_at`, `_origen`, `_fila`)
   ya vienen rellenas. No cambies `ubicaciones`, salvo para juntar en una entrada dos que el kit
   no ha sabido unir (un CSV con otro nombre que su tabla de raw). Si vuelves a generar el
   diccionario, el tuyo no se pisa: el esqueleto nuevo va a `diccionario-nuevo.yml`.
4. Anota en `hallazgos.yml` al menos tres hallazgos de tus datos, de más de una dimensión.
5. `make comprobar` da un `FALLO` si el diccionario no cubre exactamente las tablas y columnas
   del perfil, si queda algún `COMPLETA` o si un hallazgo no tiene la forma pedida. Da un
   `AVISO` si hay menos de tres hallazgos o todos son de una dimensión, si una `clave` tiene
   nulos o repetidos en una tabla leída entera, si una categoría no dice sus `valores` y, con el
   `contrato.yml` del kit del L3 al lado, si la `clave` o las columnas con `personal: true` no
   son las del contrato. Copia `diccionario.yml` y `hallazgos.yml` al repositorio de tu
   proyecto (`docs/`).

## Muestras, tiempos y datos personales

- Con `MUESTRA=5`, las estadísticas de columna de las tablas de más de 10 000 filas salen del
  5 % de sus páginas (`TABLESAMPLE SYSTEM`, la misma muestra cada vez) y el perfil lo marca; el
  número de filas es exacto. El perfil da también las filas de la muestra, y los nulos en
  porcentaje de la muestra: no los dividas entre las filas exactas. Úsalo si una tabla tarda
  demasiado. Si la muestra sale vacía, se repite una vez con diez veces más.
- Cada consulta tiene un tiempo máximo (60 s). Si una tabla no responde a tiempo, el perfil lo
  dice en esa tabla (por ejemplo, «Filas: desconocidas (no ha respondido)»), conserva lo que sí
  se ha podido saber y sigue con las demás.
- El perfilador **nunca escribe** en la base: sus conexiones son de solo lectura.
- No muestra valores (ni frecuentes, ni mínimo, ni máximo) de las columnas personales —las
  `personales` de `contrato.yml` y las que añadas con `PERSONALES=columna,tabla.columna`; en los
  CSV, con la cabecera normalizada como la deja dlt en raw (`Nombre Completo` es
  `nombre_completo`) y en los ficheros que da el `fichero` de cada tabla del contrato— ni de
  las de texto (o JSON, listas…) en las que más de la mitad de los valores no nulos son
  distintos, que suelen ser nombres, correos o texto libre: el perfil dice `(ocultos)`. Tampoco
  lista valores frecuentes de una columna sin repetidos. Los datos personales numéricos
  (teléfonos, códigos postales, fechas de nacimiento) no se detectan solos: decláralos en
  `contrato.yml` o con `PERSONALES=…`. Aun así, `perfil/` y `perfil-atlantida/` no se versionan
  (`.gitignore`).
- No imprime contraseñas, tampoco en los mensajes de error.
- Las tablas internas de dlt y de Airbyte (`_dlt_*`, `_airbyte_*`) y el esquema
  `airbyte_internal` no se perfilan. Las columnas que añade la carga (`_dlt_*`, `_airbyte_*`,
  `_loaded_at`, `_origen`, `_fila`) salen marcadas como técnicas y no cuentan como candidatas a
  clave: son únicas por fila, pero no identifican nada del negocio.
- En un CSV, avisa de las celdas con `NULL`, `NA`, `-` o solo espacios: pueden ser nulos
  disfrazados, que aquí cuentan como valores.
- Si un `.env` tiene finales de línea de Windows (CRLF, por ejemplo tras guardarlo con el Bloc de
  notas), lo lee, pero avisa: en la terminal, `set -a; . fichero` dejaría un retorno de carro en
  cada valor. Edítalos con `nano` o con VS Code desde WSL (`code .`).

## Formato de `hallazgos.yml`

`version: 1` y una lista `hallazgos`. Cada hallazgo tiene `tabla`, `columna` (opcional),
`dimension` (`exactitud`, `completitud`, `consistencia`, `actualidad`, `unicidad` o `validez`),
`descripcion`, `evidencia`, `decision` (qué harás y en qué capa) y `alcance` (opcional: cuánto
afecta, «312 filas, el 0,4 %», para priorizar). La plantilla trae un ejemplo comentado de otro
dominio.
