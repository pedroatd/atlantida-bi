# Superset como código

Los paneles de Superset de cada actor se describen en `paneles.yml`. `construir.py` genera con él el paquete de importación y `aplicar.py` lo aplica por la API: importa el paquete y crea los roles, los usuarios, las reglas de seguridad por filas y los roles de cada panel. Para aplicarlo, ejecuta `make superset` (también lo hacen `make up`, `make pipeline` y `make historico`).

## Tu panel: `paneles_propios.yml`

Tus paneles van en `paneles_propios.yml`, en esta misma carpeta, y no en `paneles.yml`. El fichero es tuyo: ninguna etapa lo trae ni lo cambia, así que no choca con `paneles.yml` cuando fusionas una etapa nueva. `construir.cargar_spec` lo une a `paneles.yml` si existe. Admite `actores` e `informes` (listas, que se añaden) y `etiquetas`, `valores`, `datasets`, `graficos` y `paneles` (mapas, que se unen). Cualquier otra clave, o un nombre que ya está en `paneles.yml`, se rechaza con una línea por motivo y no se aplica nada. La unión pasa las mismas reglas que `paneles.yml`. `construir.py --propios RUTA` lo indica a mano; sin `--propios`, toma el que está al lado de `--spec`. `aplicar.py` lo lee de la carpeta montada y lo incluye en la huella que compara con la de tu copia. Cada actor nuevo necesita su contraseña, `SUPERSET_<ACTOR>_PASSWORD`, en `platform/.env`; la del actor del laboratorio L9 la genera `make up`. Más detalles en el apartado 3 de `platform/viz/README.md`.

## Roles reservados

Los roles que empiezan por `actor_` o `bi_hotel_` son de `aplicar.py`. Los crea, les da permisos y se los quita según `paneles.yml`, y en cada ejecución:

- desactiva (no borra) a los usuarios que solo tienen esos roles y el básico que les da `aplicar.py` (`atl_lector`; `Gamma` o `sql_lab` en versiones anteriores) cuando dejan de estar en `paneles.yml`;
- deja sin permisos los roles `actor_*` y `bi_hotel_*` que ya no están en `paneles.yml`;
- quita a cualquier otro usuario los roles `actor_*` y `bi_hotel_*` que ya no están en `paneles.yml`.

Todos los usuarios de `paneles.yml` tienen el rol base `atl_lector` (no Gamma): una lista blanca explícita de permisos de lectura (`construir.LECTOR`), sin crear ni cambiar paneles, gráficos ni datasets. `aplicar.py` lo pone al día en cada ejecución, falla si a esta versión de Superset le falta algún permiso de la lista y deja todos los paneles y gráficos con el admin como único dueño (avisa de los que cambia; no borra nada). `--comprobar` falla con cualquier permiso fuera de la lista.

No asignes a mano esos roles ni crees roles con esos prefijos. Si quieres dar a un usuario tuyo acceso a algo, crea un rol con otro nombre.

**Paneles creados a mano.** En cada aplicación, todos los paneles y gráficos pasan a tener al admin como único dueño, y los paneles que no están en `paneles.yml` pierden los roles `actor_*` y `bi_hotel_*` (conservan los demás). No se borra nada y `aplicar.py` avisa de cada cambio. Un panel hecho a mano que deban ver los usuarios gestionados (un actor o una dirección de hotel) tiene que añadirse a `paneles.yml`; si no, deja de serles visible en el siguiente `make superset` (o `make pipeline`).

## Seguridad por filas

Cada dirección de hotel (`director_<hotel>`) solo ve su hotel, por dos barreras:

- Superset filtra cada consulta con una regla RLS.
- Las funciones de PostgreSQL que ejecutan SQL recibido como cadena (`query_to_xml`, `ts_stat`…) quedan bloqueadas:
  - Superset rechaza las consultas que las llaman (`superset_config.py` con `sql_prohibido.py`);
  - el almacén no deja ejecutarlas (`platform/db/dwh/12-sql-desde-texto.sql`).

`aplicar.py --comprobar` lo verifica por la API: entra como cada usuario (solo ve los paneles de sus roles) y, como cada dirección de hotel, consulta cada dataset y cada gráfico de su panel (solo su hotel).

`aplicar.py --medir [--limite 20] [--salida tiempos.json]` mide la consulta de cada gráfico (sin caché) y falla si alguno da error o llega al límite; un gráfico sin filas se mide igual. Con `--como director_tfn` (o cualquier usuario de `paneles.yml`) mide solo los gráficos de sus paneles y con su sesión, es decir, con su seguridad por filas. Si todo está importado, no vuelve a importar. `make smoke` ejecuta `--comprobar` (scripts/smoke_h07.sh).

En un dataset marcado `filas_por_hotel: opcional` en `paneles.yml` (incidencias y aspectos de las reseñas: un hotel puede no tener filas en el periodo), `--comprobar` avisa si una dirección no ve ninguna fila allí en vez de fallar; si ve las de otro hotel, falla igual. En los demás datasets exige filas de cada hotel.

## Alertas e informes

La sección `informes` de `paneles.yml` describe las alertas (una consulta `select` y una condición sobre su resultado) y los informes periódicos (un gráfico en CSV o en texto) que Superset envía por correo. `aplicar.py` los marca como suyos y los crea o los reemplaza por su nombre y tipo; uno que sale de `paneles.yml` se desactiva, no se borra. Los creados a mano en Superset no se tocan: si uno se llama como un informe de `paneles.yml`, ese informe no se aplica, `make superset` lo avisa y `--comprobar` falla.

- Superset ejecuta cada alerta e informe como su propietario y sin la seguridad por filas. Por eso el propietario y el destinatario son el usuario de su `actor` (`<actor>@atlantida.invalid`), el gráfico debe estar en los paneles de ese actor y ninguno puede ser de una dirección de hotel.
- Solo CSV o texto: el *worker* no lleva navegador, así que no hay capturas en PNG ni PDF.
- Superset 6.1 exige un gráfico en cada alerta e informe; su consulta guardada es la que se envía.
- La consulta de una alerta es una sola sentencia `select`, sin `;` ni funciones que ejecuten SQL desde una cadena (`query_to_xml`…). Al ejecutarla, Superset la pasa también por el mismo filtro que las consultas de los gráficos (`MUTATE_ALERT_QUERY`). Solo admin puede crear alertas e informes en Superset.
- Riesgo aceptado: Redis, la cola de Celery, no tiene contraseña y comparte la red interna de la plataforma con los demás servicios (no se publica en el equipo). Quien ya esté dentro de otro contenedor podría encolar tareas de informes existentes. Es una plataforma local de prácticas; en un despliegue real, Redis iría en una red propia y con contraseña.

Se ejecutan con el perfil opcional `informes` (`make informes`; `make up` no lo arranca): un *worker* y un planificador de Celery con la imagen de Superset, Redis como cola y Mailpit como servidor de correo local. Mailpit recibe todos los correos, no reenvía ninguno y los muestra en http://localhost:8025 (`MAILPIT_PORT`). `make informes-parar` lo detiene.

`aplicar.py --probar-informes` comprueba la entrega de principio a fin: crea un informe temporal que se ejecuta cada minuto, espera su correo en Mailpit (hasta 5 minutos) y lo borra.
