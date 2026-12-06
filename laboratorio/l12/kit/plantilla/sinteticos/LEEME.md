# sinteticos/

Aquí van tus **datos sintéticos**: el generador, su `README.md` y `verdad.json`. El SQL que genera
no: va a `datos/sinteticos/`, que git ignora, porque se regenera con la semilla.

- **El generador** (por ejemplo, `generar.py`), con su **semilla**: con la misma semilla da los
  mismos datos.
- **Su `README.md`**: qué tablas generas y por qué, los supuestos de volumen, estacionalidad y
  mezcla y de dónde salen, la semilla, cómo enlazan con tus datos originales (claves y periodo) y
  el **efecto sembrado**: qué acción, en qué grupo, desde cuándo y cuánto.
- **`verdad.json`**: ese efecto, escrito por el generador, en la forma que quieras (por ejemplo,
  `{"semilla": 7, "efecto": {"taller": "Centro", "desde": "2031-07-01", "factor_espera": 0.6}}`).
  En `resultados/evaluacion.yml`, `verdad.campo` es la ruta con puntos del valor que tu evaluación
  intenta recuperar (`efecto.factor_espera`).

El kit trae un generador de ejemplo, el de Rueda Libre (una red inventada de talleres de
bicicletas), en `ejemplo/generar_sinteticos.py`. `make sinteticos` lo ejecuta sobre tu proyecto:
deja los SQL en `datos/sinteticos/` y `verdad.json` aquí. Adáptalo a tu dominio y ejecuta el tuyo
con `make sinteticos GENERADOR=sinteticos/generar.py`: acepta `--semilla`, `--salida` y `--verdad`,
como el de ejemplo, y escribe `verdad.json` en la ruta de `--verdad`. Haz que cubra también tu
periodo base, para que la línea base salga de los mismos datos.

Si tu proyecto no tiene sintéticos, pon `sinteticos: null` en `entrega.yml` y quita esta carpeta.
