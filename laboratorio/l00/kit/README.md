# Kit del laboratorio L0: puesta en marcha

Con este kit dejas listo tu equipo para el curso y creas el repositorio de tu proyecto propio:

- `diagnostico.sh` comprueba tu equipo (Docker, `docker compose`, `make`, `git`, `uv`, memoria,
  disco, la carpeta de trabajo en WSL2 y los puertos de la plataforma) y te dice qué arreglar;
- `make nuevo` crea el repositorio de tu proyecto desde `plantilla/`;
- `make comprobar` mira que ese repositorio no versiona lo que no debe (`.env`, `datos/`,
  contraseñas) y que su ficha, `proyecto.yml`, está completa.

El zip se descomprime en una carpeta `l00-kit/`: entra en ella (`cd l00-kit`) para todas las
órdenes.

## Requisitos

Para el diagnóstico, solo `sh` (cualquier Linux, macOS o WSL2): precisamente comprueba si tienes
lo demás. Para crear y comprobar tu proyecto, `make`, `git` y [`uv`](https://docs.astral.sh/uv/)
(instala Python 3.12 y la dependencia exacta de `uv.lock`; la primera vez necesita red).

En Windows, trabaja dentro de WSL2 (Ubuntu) y guarda el kit y tu proyecto en tu carpeta de Linux
(`~/…`), no en `/mnt/c/…`: ahí todo va más lento y `chmod` no tiene efecto.

## Pasos

1. `sh diagnostico.sh` (o `make diagnostico`). Da una línea por comprobación:

   ```
   OK docker: el daemon responde (versión …)
   AVISO memoria: 6 GB; el perfil lite pide 8 GB y el full, 16 GB (…)
   FALLO uv: no está; instálalo con: curl -LsSf https://astral.sh/uv/install.sh | sh (…)
   ```

   Corrige cada `FALLO` (cada línea dice cómo) y vuelve a ejecutarlo hasta que no quede ninguno:
   sale con 0 cuando no hay fallos. Los `AVISO` no impiden seguir, pero léelos. Los puertos
   comprobados son los de la plataforma (`5433,5434,8050,8088,3000`); para otros:
   `sh diagnostico.sh --puertos 5433,5434`.
2. `make nuevo DESTINO=../mi-proyecto` copia `plantilla/` a esa carpeta (que debe estar vacía, no
   existir o tener solo la carpeta `laboratorios/` con los kits que ya usaste, como el del L3:
   nunca pisa nada) y la convierte en un repositorio git en la rama `main`. No hace ningún
   commit: los haces tú. Una ruta que empieza por `~` (que zsh, en macOS, no expande tras `=`)
   se toma como tu carpeta personal; nunca se crea una carpeta llamada `~`.
3. Completa `proyecto.yml` (la ficha: nombre, dominio, responsable, al menos tres preguntas de
   negocio, los actores con sus decisiones y las fuentes de datos). Trae comentado un ejemplo de
   otro dominio.
4. Guarda el documento de definición de tu sistema en `docs/definicion.md` (o `.docx`), con la
   plantilla del anexo del libro.
5. `make comprobar PROYECTO=../mi-proyecto`. Da un `FALLO` si:
   - la carpeta no es la raíz de un repositorio git;
   - `.gitignore` no ignora `.env` y `datos/`, o alguno de ellos está en seguimiento;
   - una línea en seguimiento parece una contraseña, un *token* o una clave de API escrita tal
     cual (dice el fichero y la línea, nunca el valor);
   - `proyecto.yml` no es válido (dice qué campo).

   Y un `AVISO` si aún no está `docs/definicion.*`. Cuando no quede ningún `FALLO`, haz tu primer
   commit (`git add -A` y `git commit`) y súbelo a tu repositorio remoto.

## Secretos y datos

Lo que va en seguimiento (`git add`) acaba en la historia de git, y borrarlo después no lo quita
de ahí. Por eso:

- las contraseñas, los *tokens* y las claves de API van en `.env`, que nunca se versiona; en el
  código y en la configuración se lee la variable (`password: ${CLAVE}`,
  `os.environ["CLAVE"]`), que no es un secreto;
- un fichero de ejemplo (`.env.ejemplo`, `.env.example`) lleva los nombres de las variables con
  el valor vacío;
- tus datos van en `datos/`, que tampoco se versiona.

`make comprobar` mira el **índice de git** (lo que entrará en el próximo commit, tras `git add`),
no la copia de trabajo: si corriges una línea, vuelve a hacer `git add` antes de comprobar. Un
`.env.local`, `.env.produccion` o cualquier `.env.*` en seguimiento es un `FALLO` por su nombre
(salvo `.env.ejemplo` y `.env.example`).

Deliberadamente **no** se marcan como secreto:

- los valores vacíos o que son solo un comentario (`DB_PASSWORD=`, `TOKEN=  # pon el tuyo`);
- las referencias inequívocas a otro sitio: `${CLAVE}`, `$CLAVE` (en mayúsculas, como valor
  entero), `{{ env_var('CLAVE') }}`, `<tu-clave>` y `%CLAVE%`;
- las llamadas e índices (`os.environ["CLAVE"]`, `leer_clave()`), las anotaciones de tipo
  (`clave: str = …`) y las listas de nombres (`clave: [id]`, la clave de una tabla);
- en el código (`.py`, `.js`…), todo lo que no sea una cadena entre comillas sin espacios: una
  variable, un número, una tupla o una lista (`clave = (tabla, columna)`, `token=config.token`),
  un texto con espacios o un *f-string*; y, de las cadenas, los nombres cortos de solo letras y
  `_`, como `"api_key"`. Por eso el código de los kits del curso, que usa «clave»
  en el sentido de clave de una tabla, no da falsos positivos dentro de `laboratorios/`;
- en la prosa (`.md`, `.qmd`, `.txt`) y en medio de una línea («sin clave: solo…»), lo que no
  parece un secreto: hace falta un valor de 8 o más caracteres seguidos con alguna cifra o símbolo.
  Pero en la prosa, una variable con su valor a principio de línea, con el nombre en mayúsculas
  acabado en `PASSWORD`, `PASSWD`, `CLAVE`, `TOKEN`, `SECRET` o `API_KEY` (`PROYECTO_CLAVE=…`,
  también tras `export`), da un `AVISO` aunque el valor sea solo letras: si no es un secreto,
  añade `no-es-secreto` en la línea.

Si `make comprobar` marca una línea que no es un secreto (por ejemplo, `clave: id_socio` al
principio de una línea), añade al final de esa línea un comentario con `no-es-secreto`. Si ya
hiciste un commit con una contraseña real, cámbiala: sacarla del repositorio no basta.

## Si algo falla

- **`FALLO docker: el daemon no responde`.** Arranca Docker Desktop y espera a que diga que está
  en marcha. En WSL2, activa además la integración con tu distribución (Settings > Resources >
  WSL integration). Con Docker Engine en Linux: `sudo systemctl start docker`, y añade tu usuario
  al grupo `docker` (`sudo usermod -aG docker $USER` y vuelve a entrar).
- **`FALLO docker compose`.** Hace falta la v2 (`docker compose`, sin guion); la v1
  (`docker-compose`) no sirve.
- **`FALLO puerto …: ocupado`.** Otro programa (a menudo otro PostgreSQL) usa ese puerto; la
  línea dice cuál si se puede saber sin privilegios (si no, `sudo ss -ltnp`). Páralo, o cambia el
  puerto en la configuración de la plataforma. Si lo publica un contenedor de Docker, la línea es
  un `AVISO` con su nombre: si es tu plataforma o tu kit ya levantados, está bien.
- **`make: command not found`.** El diagnóstico funciona sin `make` (`sh diagnostico.sh`) y te dice
  cómo instalarlo.
