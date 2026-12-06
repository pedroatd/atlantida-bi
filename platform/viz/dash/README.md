# atlantida-dash

Aplicación Dash para la dirección general, en http://localhost:8050 (`DASH_PORT`). Tiene tres pestañas:

- el ***scorecard*** de los objetivos, con el índice de logro y el semáforo calculados con las reglas de `atlantida.yml`;
- el ***what-if***, un modelo simple con una elasticidad supuesta, que no es una previsión;
- el **informe** narrativo, generado de los datos, que termina con lo que no se puede afirmar todavía.

Tres piezas del laboratorio L10 viven en su propio módulo y la aplicación las carga al usarlas (`piezas.py`): `bala.py` (un gráfico de bala por criterio principal en el scorecard), `sensibilidad.py` (cuánto depende la conclusión del what-if del supuesto de la elasticidad: el supuesto ± `MARGEN`) y `cautelas.py` (el último párrafo del informe; la pieza se llama `informe`). Una pieza sin completar, rota o que no se puede importar nunca tumba la aplicación: su pestaña muestra lo de antes y una nota (`role="note"`) con la orden `make -C platform l10-comprobar PIEZA=<pieza>`, sin traza.

Lee el almacén solo con `bi_reader` y no pide usuario: escucha únicamente en `127.0.0.1`.

La guía para el alumnado (qué muestra cada pestaña, los supuestos del what-if y qué hacer si algo falla) está en [`platform/viz/README.md`](../README.md), apartado «Dash».

La prueba de humo (`make smoke`) ejecuta `python -m atlantida_dash.comprobar` dentro del contenedor. Lee el almacén con bi_reader, pide la página y el what-if por HTTP y comprueba que, sin cambios, el what-if da el mismo índice, semáforo y guardarraíles que el scorecard. De los guardarraíles incumplidos dice cuántos objetivos los tienen, no cuáles.
