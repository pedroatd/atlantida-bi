# Mi proyecto de BI

<!-- Sustituye este texto por una presentación breve de tu proyecto: el dominio, para quién es y
qué preguntas responde. La ficha está en proyecto.yml. -->

## Estructura

- `proyecto.yml`: la ficha del proyecto (nombre, preguntas, actores y fuentes).
- `docs/`: la documentación; empieza por el documento de definición (`docs/definicion.md` o
  `.docx`).
- `datos/`: tus ficheros de datos. **No se versiona** (está en `.gitignore`): cada uno guarda sus
  datos en su equipo.
- `.env`: contraseñas y configuración local. **No se versiona** nunca.

## Cómo se comprueba

Desde el kit del laboratorio L0:

```sh
make comprobar PROYECTO=<ruta de esta carpeta>
```
