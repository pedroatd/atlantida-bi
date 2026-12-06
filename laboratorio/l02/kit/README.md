# Kit del laboratorio L2: fuentes externas

Con este kit traes a tu proyecto datos que no produce tu organización (un calendario, un
padrón, unas estadísticas públicas…) de forma que cualquiera pueda **reproducirlos**:

- en `fuentes.yml`, el **catálogo**, describes cada fuente: proveedor, dirección, formato,
  licencia y atribución, frecuencia, grano, clave y cómo se une a tus datos;
- `descargar.py` guarda de cada fuente una **instantánea**: la respuesta tal cual llegó
  (inmutable y con fecha), un CSV con filas planas y su entrada en el manifiesto;
- `comprobar_fuentes.py` comprueba el catálogo, las huellas de las instantáneas, la clave y la
  **cobertura** de cada unión con tus datos (nunca si tus fuentes son las «buenas»: eso lo
  decides y lo justificas tú).

El zip se descomprime en una carpeta `l02-kit/`: entra en ella (`cd l02-kit`) para todas las
órdenes.

## Requisitos

`make` y [`uv`](https://docs.astral.sh/uv/) (instala Python 3.12 y las dependencias exactas de
`uv.lock`; la primera vez necesita red). `make descargar` necesita red; todo lo demás, no.

| Variable | Por omisión | Para qué |
|---|---|---|
| `L3_KIT` | `../l03-kit` | `make a-l3` copia ahí los CSV, en `datos/` |
| `DATOS` | `$(L3_KIT)/datos` | tus CSV, con los que `make comprobar` mide la cobertura de las uniones |
| `FUENTE` | (todas) | `make descargar FUENTE=nombre` descarga solo esa fuente |

Si tus carpetas están en otro sitio, dilo en la orden: `make a-l3 L3_KIT=../otra/l03-kit` (o
`$HOME/…`, mejor que `~/…`: zsh, el shell de macOS, no expande `~` tras `=`; el kit lo cambia
por tu carpeta personal igualmente). Si una ruta no existe, el kit dice qué variable fijar. Las
órdenes usan siempre `uv run --locked`: una variable `PYTHON` de tu entorno no lo cambia.

## Pasos con tu proyecto

1. **Catálogo.** Elige al menos una fuente externa que tu proyecto necesite y descríbela en
   `fuentes.yml`, sustituyendo cada `COMPLETA` (borra el ejemplo que no uses). En `union`, `con` es `tabla.columna` de tus
   datos, donde `tabla` es el nombre de tu CSV sin `.csv` (`socio.distrito` es la columna
   `distrito` de `socio.csv`).
2. **Claves de API.** Si una fuente pide clave, copia `.env.ejemplo` a `.env`, escribe ahí la
   clave y pon en `clave_api` el **nombre** de la variable. La clave va como parámetro de la
   URL (`api_key`, o el que digas en `parametro_clave`). `.env` no se versiona y el kit nunca
   muestra ni guarda la clave: el manifiesto lleva la URL sin ella y, si el proveedor la repite
   en su respuesta, en lo crudo se cambia por `***` antes de escribirlo (el manifiesto lo anota
   en `clave_retirada` y la descarga da un `AVISO`). Con una clave de menos de 8 caracteres
   que el proveedor repita, no se guarda nada: cambiarla por `***` podría alterar datos
   legítimos. Edita `.env` con `nano .env` o con VS Code desde WSL (`code .`), no con el Bloc
   de notas: si tiene finales de línea de Windows (CRLF), el kit lo lee pero avisa.
3. **Descarga.** `make descargar` (o `FUENTE=nombre`). Por cada fuente, una línea `OK` o
   `FALLO` con qué hacer: un error (sin red, 401, 404, 500, un formato que no es el del
   catálogo, un fallo de tu `registros()`) no para las demás. Cada petición tiene un tiempo
   máximo de 30 s por fase (conectar, enviar y cada lectura) y una respuesta de más de 200 MB
   no se guarda. Si la respuesta es idéntica a la del crudo más reciente, no se guarda otra
   copia: la línea dice «sin cambios desde …».
4. **El hueco: `registros(nombre, datos)`.** Para CSV ya funciona. Para una fuente JSON, la
   descarga guarda lo crudo y avisa de que falta completar `registros()` en `descargar.py`:
   pasar la respuesta a una lista de filas planas (un `dict` por fila, sin listas ni `dict`
   dentro). Mira la forma de la respuesta en `externas/crudo/`. Después, `make reconstruir` la
   convierte **sin volver a descargarla**.
5. **Comprobación.** `make comprobar` da un `FALLO` si al catálogo le falta algo, si falta lo
   crudo o el CSV de una fuente, si una huella no cuadra, si las columnas de `clave` o de
   `union` no están en el CSV o si la clave se repite. Da un `AVISO` si una unión no cubre la
   clave de la fuente (un padrón `[distrito, anio]` unido solo por `distrito`: cada fila tuya
   casaría con una por año, y la unión multiplicaría las filas) y un `INFO` con los periodos sin
   fila si la clave lleva una fecha (días, meses o años). Con tus datos (`DATOS`), informa de la
   cobertura de cada unión: el porcentaje de valores distintos de tu columna que están en la
   fuente (y, si la unión es de varias columnas, de sus combinaciones), con un `AVISO` por debajo
   del 50 %. No muestra tus valores. Si tu tabla no es un CSV de `DATOS` (tus datos están en una
   base), da un `AVISO`: mide la cobertura con una consulta y ponla en tu nota.
6. **Al L3.** `make a-l3` hace antes lo mismo que `make comprobar` y, si no hay ningún `FALLO`,
   copia el CSV de cada fuente **del catálogo** (`externas/<nombre>.csv`) a
   `$(L3_KIT)/datos/ext_<nombre>.csv`.
   Declara cada tabla `ext_<nombre>` en el `contrato.yml` del L3 (columnas, clave, disposición y
   `fichero: ext_<nombre>.csv`) y valídalo con `make contrato` en ese kit: la carga en `raw` es
   la del L3.
7. **Al repositorio de tu proyecto** van `fuentes.yml` y `externas/` entera (lo crudo, los CSV
   y `manifiesto.json`), siempre que la licencia de cada fuente permita redistribuir sus datos
   (si no, solo `fuentes.yml` y `manifiesto.json`), y nunca `.env`. En otro equipo, con
   `externas/` versionado, basta `make comprobar` (o `make reconstruir`, sin red). Si la
   licencia no permitió versionar lo crudo, `make descargar` lo baja de nuevo, y una huella
   distinta es otra versión de los datos, que debes anotar.

## Instantáneas

```
externas/
  crudo/<nombre>-<AAAAMMDDTHHMMSSZ>.<csv|json>   la respuesta tal cual, con su instante UTC
  <nombre>.csv                                   filas planas, UTF-8, separadas por comas
  manifiesto.json                                por fuente: url (sin clave), descargado,
                                                 crudo, sha256_crudo, sha256_csv, filas,
                                                 licencia, atribucion y, si
                                                 hizo falta, clave_retirada
```

- **Lo crudo no se sobrescribe nunca.** Cada descarga con una respuesta nueva añade un fichero
  con su instante; dos en el mismo segundo dan `…-2.csv`. Una respuesta idéntica a la del crudo
  más reciente no añade nada.
- **El manifiesto guarda una entrada por fuente: la de su último crudo.** Las anteriores
  quedan en la historia de git del manifiesto, y sus crudos, en `externas/crudo/`. Si
  `make reconstruir` encuentra un crudo más reciente sin entrada (copiado a mano, no descargado
  por el kit), lo convierte con un `AVISO`.
- **Lo crudo y el CSV no se editan a mano.** `make comprobar` lo detecta (la huella SHA-256 no
  cuadra) y `make reconstruir` no convierte un crudo cuya huella no cuadra. Para volver a la
  instantánea versionada: `git restore externas/`.
- **`make reconstruir` no usa la red:** rehace cada CSV desde su crudo más reciente. Así se
  reproducen tus datos aunque el proveedor cambie o desaparezca, y así se aplica un cambio en
  `registros()`.
- **Por qué instantáneas y no descargas en cada carga:** la descarga cambia con el día (el
  proveedor corrige, añade o retira datos). La instantánea versionada es la que reproduce los
  mismos datos para todos; una descarga nueva es una decisión, que queda en la historia de git.

## Formato de `fuentes.yml`

`version: 1` y una lista `fuentes`. Cada fuente lleva `nombre` (minúsculas, dígitos y `_`),
`proveedor`, `url`, `parametros` (opcional), `formato` (`csv` o `json`), `licencia`,
`atribucion`, `frecuencia` (cada cuánto publica: `diaria`, `semanal`, `mensual`, `trimestral`,
`anual`, `irregular` o `unica`), `grano` (texto: qué es una fila, por ejemplo «distrito × año»;
un catálogo anterior con `granularidad` se acepta con un `AVISO`), `clave` (lista de columnas
del CSV), `union` (lista de `{columna: …, con: tabla.columna}`; varias entradas con la misma
tabla son una unión de varias columnas) y, si hace falta, `clave_api` (el nombre de una variable
de `.env`) y `parametro_clave`. La plantilla trae dos ejemplos por completar.
