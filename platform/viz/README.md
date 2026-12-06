# Visualización

Esta carpeta contiene los paneles de la plataforma. Cada actor del caso tiene los suyos en **Superset**. Todo está descrito como código: nada se configura a mano en la interfaz.

| Carpeta | Qué contiene |
|---|---|
| `superset/` | `paneles.yml` (los paneles), `construir.py` (convierte el YAML en el paquete de importación de Superset), `aplicar.py` (lo aplica por la API), `generado/semantica.yml` (las fórmulas de los KPI) y la imagen de Superset. Detalles técnicos en `superset/README.md`. |
| `capturas/` | `capturas.py`: entra como cada actor, abre sus paneles, busca errores y guarda capturas. |

La dirección tiene además una aplicación propia en **Dash**, el paquete `atlantida_dash` de `dash/`: scorecard, what-if e informe narrativo (apartado 12).


Esta guía se centra en cómo se usa todo esto. Los capítulos 18 y 19 del libro explican cómo se diseña un cuadro de mando y cómo se cuenta una historia con datos.

## 1. Qué hay y dónde

Con la plataforma levantada (`make -C platform up`), el PMS sembrado (`make -C platform seed`, o la API del profesor) y el almacén construido (`make -C platform pipeline`, que aplica también los paneles) tienes lo siguiente. El camino completo está en el inicio rápido del README raíz.

| Servicio | Dirección | Para quién |
|---|---|---|
| Superset | http://localhost:8088 (`SUPERSET_PORT`) | Un panel por actor: dirección, revenue, marketing, direcciones de hotel y datos (apartado 2). |
| Mailpit | http://localhost:8025 (`MAILPIT_PORT`) | Correo local de las alertas e informes de Superset. Solo funciona con el perfil `informes` (`make informes`). |

Dash, en http://localhost:8050 (`DASH_PORT`), es para la dirección general: scorecard de los objetivos, what-if e informe narrativo.


Los puertos solo se publican en `127.0.0.1`: nadie de tu red puede entrar.

### Entrar en Superset

Hay un usuario por actor y uno por dirección de hotel:

| Usuario | Quién es | Su contraseña, en `platform/.env` |
|---|---|---|
| `admin` | Administración (no es un actor del caso) | `SUPERSET_ADMIN_PASSWORD` |
| `direccion` | Dirección general | `SUPERSET_DIRECCION_PASSWORD` |
| `revenue` | Revenue manager | `SUPERSET_REVENUE_PASSWORD` |
| `marketing` | Dirección de marketing | `SUPERSET_MARKETING_PASSWORD` |
| `datos` | Analista e ingeniería de datos | `SUPERSET_DATOS_PASSWORD` |
| `director_tfn`, `director_adj`, `director_msp`, `director_tej`, `director_yai`, `director_jan` | Dirección de cada hotel | `SUPERSET_DIRECTOR_TFN_PASSWORD`, `SUPERSET_DIRECTOR_ADJ_PASSWORD`… |

Cada usuario tiene **su propia** contraseña, en una variable `SUPERSET_<USUARIO>_PASSWORD`. `make up` las genera al azar en tu `platform/.env` la primera vez y **la plataforma nunca las muestra**: ni `make` ni los registros las imprimen. Cada persona lee solo la suya, por ejemplo la de la dirección del hotel TFN (Atlántida Anaga Ciudad):

```bash
grep SUPERSET_DIRECTOR_TFN platform/.env
```

El contenedor `superset` **no** guarda estas contraseñas en su entorno: solo las recibe `aplicar.py` en el momento de aplicar (`make superset`, que usa `platform/scripts/aplicar_superset.sh`), y nunca van en la línea de órdenes. Por eso el usuario `admin` lo crea `aplicar.py` la primera vez que aplica (al final de `make up`); si cambias `SUPERSET_ADMIN_PASSWORD` en `.env`, `make superset` le pone la nueva.

No la pegues en capturas de pantalla ni en chats compartidos.

¿Por qué una por usuario y no una común? Con una contraseña compartida, cualquier director podría entrar como otro y ver su hotel: la seguridad a nivel de fila (apartado 5) no serviría de nada. Si cambias una contraseña en `.env`, basta con `make -C platform superset`: la pone en Superset.

### Dash no pide usuario

Dash no pide usuario ni contraseña. Escucha solo en `127.0.0.1` de tu equipo y muestra los datos de la cadena, que son los que ve la dirección general. En un despliegue compartido habría que ponerle delante un sistema de autenticación; queda fuera del alcance de la plataforma.

### El periodo por omisión

Al abrir un panel, el filtro de periodo muestra el **año evaluado** de `atlantida.yml`, fijado en `rango_tiempo` de `paneles.yml`, salvo en los paneles de frecuencia diaria (revenue y dirección de hotel): esos abren con **los dos últimos meses con datos**, desde el día 1 del mes anterior hasta el último día con datos de `kpi_base_diaria` (`periodo: {meses: 2, segun: kpi_base_diaria}` en el panel). `aplicar.py` calcula ese rango cada vez que aplica (`make superset`, y al final de `make pipeline`), así que avanza con los datos. Cada actor puede cambiar el periodo en el panel. El motivo del año evaluado es que los números grandes de la cabecera (RevPAR, GOPPAR, NPS…) se calculan sobre todo el periodo filtrado. Sobre toda la historia mezclarían meses ya maduros con meses cuyas reservas aún pueden cancelarse y con meses sin cierre contable, en los que no hay costes. En el año evaluado todos los periodos están maduros y cerrados.

Algunos gráficos no siguen ese filtro, y su descripción lo dice («No sigue el filtro de periodo…»). En `paneles.yml` llevan `periodo: false`. Son estos:

- los de **reloj real**, como las cargas, que se fechan con la hora real de tu equipo y no con la del simulador (`reloj: real`);
- la **previsión**, que trata de fechas futuras (`reloj: prevision`);
- las tablas que comparan años.

Los demás datasets llevan `reloj: simulado`.

### Cupos

En la jerga hotelera, los cupos (*allotments*) son bloques de habitaciones reservados a un turoperador. El PMS del caso no los registra, así que el panel de revenue muestra en su lugar la **ocupación por tipo de habitación**: noches vendidas entre las habitaciones de cada tipo, por hotel.

### Superset en español

La imagen compila el paquete de idioma español de Superset (`superset/idioma.py`), y las cifras usan coma decimal y punto de miles, como en el libro. Los códigos de los datos salen con su nombre (`valores` de `paneles.yml`: «Ámbar», «Acumulado del año», «Criterio de éxito»…) y una celda sin valor dice «Sin dato». `idioma.py` traduce además textos que la interfaz escribe sin pasar por la traducción: el buscador de las tablas («N registros…»), la paginación («1-2 de 2»), el filtro de periodo («AAAA-MM-DD ≤ fecha < AAAA-MM-DD») y la página de un panel que no existe o que no puedes ver («Página no encontrada»). Quedan en inglés textos menos visibles de Superset 6.1, como «Data error» (el título del aviso de error de un gráfico) y menús y avisos del explorador de gráficos. Si tras actualizar la plataforma aún ves en inglés la paginación o el buscador, es la caché de tu navegador: recarga sin caché (Ctrl+Mayús+R).

Dash usa el mismo formato de las cifras. Sus pestañas se llaman «Scorecard» y «What-if» (anglicismos del oficio; el encabezado de la segunda dice «¿Qué pasaría si…? (what-if)»).


## 2. Un panel por actor

| Panel | Usuarios | Nivel y frecuencia | Qué preguntas responde |
|---|---|---|---|
| Dirección general — objetivos y rentabilidad (`direccion`) | `direccion` | Estratégico, mensual | ¿Cómo va cada objetivo (índice de logro y semáforo), en el año y mes a mes? ¿Cómo evolucionan RevPAR, ADR, TRevPAR, GOPPAR, cuota directa, NPS, RGI y repetición? |
| Revenue manager — precio, demanda y competencia (`revenue`) | `revenue` | Táctico, diario | ¿Qué ocupación y precio llevo cada día? ¿Cómo va el pickup? ¿Dónde estoy frente al compset (MPI, ARI, RGI) y frente a las tarifas del mercado? ¿Qué segmentos cancelan más? ¿Cómo se ocupa cada tipo de habitación? ¿Qué ocupación se prevé? |
| Dirección de marketing — canales, campañas y clientes (`marketing`) | `marketing` | Táctico, semanal | ¿Qué peso tiene cada canal? ¿Cuánto se capta dentro y fuera de las campañas? ¿Cuánto cuesta adquirir una reserva? ¿Qué cuota tenemos en cada mercado emisor (ISTAC)? ¿Qué segmentos de huéspedes hay? |
| Dirección de hotel — mi hotel hoy (`dir-hotel`) | `director_tfn`, `director_adj`… | Operativo, diario | ¿Cómo va mi hotel: ocupación, ADR, TRevPAR, NPS? ¿Qué aspectos de las reseñas están en rojo? ¿Qué incidencias hay? Cada director solo ve su hotel. |
| Datos — calidad, frescura, KPI e IA (`datos`) | `datos` | Soporte, continuo | ¿Qué se ha cargado y cuándo? ¿Cuál es el valor canónico de cada KPI por periodo? ¿Qué modelos de IA hay y cómo se han evaluado? |

Con el cierre del ciclo hay un sexto panel, **Acciones e impacto — cierre del ciclo** (`acciones`), para `direccion`, `revenue`, `marketing` y `datos` (seguimiento): ¿qué alertas han saltado y qué se hizo con ellas? ¿Qué se escribió en el PMS? ¿Qué impacto se ha medido y si es concluyente? El panel de cada dirección de hotel enseña además las alertas de su hotel y las de la cadena. La guía de este ciclo está en `platform/accion/README.md`.


Los niveles y frecuencias son los de los actores del caso (`actores` en `atlantida.yml`).

## 3. Superset como código

Los paneles **no se editan en la interfaz**. Se describen en `superset/paneles.yml` y se aplican con una orden:

```bash
make -C platform superset
```

`make up`, `make pipeline` y `make historico` también la ejecutan al terminar. El proceso tiene dos partes:

1. `construir.py` lee `paneles.yml` y `generado/semantica.yml`, comprueba las reglas de diseño y de seguridad y genera el paquete de importación de Superset.
2. `aplicar.py` importa ese paquete por la API de Superset y crea los roles, los usuarios, las reglas de seguridad a nivel de fila, los permisos y las alertas e informes. Es **idempotente**: puedes repetirlo cuantas veces quieras.

### El formato de `paneles.yml`

```yaml
rango_tiempo: "2025-01-01 : 2026-01-01"   # periodo por omisión (fin excluido)
datasets:
  kpi_base_diaria: {esquema: marts_kpi, tabla: kpi_base_diaria, tiempo: fecha, reloj: simulado,
                    hotel: hotel, metricas: semantica, descripcion: "…"}
graficos:
  dir_revpar: {dataset: kpi_base_diaria, tipo: numero, titulo: RevPAR (EUR) — dirección,
               descripcion: RevPAR del periodo filtrado., metricas: [revpar]}
  dir_kpis_tabla: {dataset: kpi_base_diaria, tipo: tabla, titulo: KPI de dirección por mes y hotel (tabla),
                   descripcion: "…", metricas: [revpar, adr, nps], por: [fecha, hotel], grano: P1M}
paneles:
  direccion:
    titulo: Dirección general — objetivos y rentabilidad
    slug: direccion
    actor: direccion
    descripcion: Estratégico, mensual.
    filtro_hotel: kpi_base_diaria
    filas: [[dir_revpar], [dir_kpis_tabla]]
```

- Un **conjunto de datos** (*dataset*, como lo llama Superset; en adelante, dataset) es una tabla del almacén (solo `marts_*`, `ml` y `meta`). Declara su columna temporal (`tiempo`) y de qué reloj es (`reloj`), su columna de hotel (`hotel`) y sus métricas. `metricas: semantica` toma las fórmulas de los KPI de `generado/semantica.yml` (apartado 4).
- Un **gráfico** es de uno de cuatro tipos: `numero`, `linea`, `barras` o `tabla`. Lleva título con su unidad y una descripción, que es su texto alternativo.
- Un **panel** es una lista de filas de gráficos, para un `actor` (y otros en `tambien`).
- `etiquetas` da nombre visible a cada columna que se muestra; `informes` define las alertas e informes por correo (apartado 8).

Un texto con comas dentro de un mapa `{…}` tiene que ir entre comillas. Si no, YAML lo parte y `construir.py` lo rechaza («clave desconocida … ¿una coma sin comillas…?»).

### Un cambio en la interfaz se sobrescribe

Lo que cambies a mano en Superset en un gráfico, un panel o un permiso **se sobrescribe** en el siguiente `make superset`, y `make pipeline` lo ejecuta cada vez. Para que un cambio dure, llévalo al YAML:

1. Edita `platform/viz/superset/paneles.yml`.
2. Compruébalo sin Superset: `uv run python platform/viz/superset/construir.py --spec platform/viz/superset/paneles.yml --semantica platform/viz/superset/generado/semantica.yml --salida /tmp/paquete`. Si algo no cumple las reglas, lo dice.
3. Aplícalo: `make -C platform superset`. Superset lee tu `paneles.yml` directamente (la carpeta `platform/viz/superset` está montada de solo lectura en el contenedor), así que no hace falta reconstruir nada. Termina con «Superset al día»; si el contenedor se creó antes de ese montaje (una versión anterior de la plataforma), lo dice y no aplica nada: ejecuta `make -C platform up`, que lo recrea, y repite.
4. Solo si cambias `construir.py` o `aplicar.py` (el código, no el YAML) hay que reconstruir la imagen (`make imagen`, desde `platform/`): `make -C platform up` lo hace por sí mismo, recrea el contenedor y aplica los paneles.

Puedes explorar libremente en la interfaz (filtrar, ordenar, abrir un gráfico en el explorador): eso no cambia nada guardado.

### Tu panel: `paneles_propios.yml`

Tus paneles no van en `paneles.yml`, sino en un fichero propio al lado: `platform/viz/superset/paneles_propios.yml`. Es tuyo: `paneles.yml` es de la plataforma y cambia de una etapa a otra, así que, si tus paneles estuvieran en él, cada actualización de etapa chocaría con tus cambios. Ninguna etapa trae ni toca `paneles_propios.yml`, así que nunca choca en una fusión de etapa.

`construir.py` y `aplicar.py` lo unen a `paneles.yml` si existe; sin él, todo funciona igual que antes. Admite estas claves y nada más:

- `actores` e `informes`, que son listas y se añaden a las de `paneles.yml`;
- `etiquetas`, `valores`, `datasets`, `graficos` y `paneles`, que son mapas y se unen a los de `paneles.yml`.

Lo demás (`hoteles`, `rango_tiempo`, `base_de_datos`…) solo se define en `paneles.yml`. Un nombre que ya está en `paneles.yml` (un actor, un gráfico, un dataset, un panel, una etiqueta) no se puede reutilizar: elige otro. Sobre la unión se aplican las mismas reglas de diseño y de seguridad que a `paneles.yml`.

Para comprobarlo sin Superset, añade `--propios`:

```bash
uv run python platform/viz/superset/construir.py --spec platform/viz/superset/paneles.yml --propios platform/viz/superset/paneles_propios.yml --semantica platform/viz/superset/generado/semantica.yml --salida /tmp/paquete
```

Si no lo pones, `construir.py` toma el `paneles_propios.yml` que está al lado de `--spec`. `make -C platform superset` lo aplica igual que `paneles.yml`: la carpeta está montada en el contenedor, así que no hace falta reconstruir nada. Si el fichero no se puede unir o no cumple las reglas, la orden no aplica nada y sale con 1, con una línea por motivo (fichero y clave).

Cada actor nuevo es un usuario de Superset con su propia contraseña, `SUPERSET_<ACTOR>_PASSWORD` en `platform/.env`. La del actor del laboratorio L9, `SUPERSET_EXPERIENCIA_PASSWORD`, viene vacía en `.env.example`: `make -C platform up` la genera al azar y no la muestra. Si añades el actor antes de ejecutar `make up`, `make superset` te dice qué contraseña falta (por su nombre). `capturas/capturas.py` también entra con los usuarios de tus paneles.

### Las comprobaciones

`construir.py` rechaza un `paneles.yml` que incumpla alguna regla, con la lista de motivos tras «paneles.yml no cumple las reglas:». Algunos ejemplos:

- **Diseño:** «tipo … no permitido (sin doble eje ni tartas…)», «sin vista de tabla», «las métricas de … no están en su vista de tabla», «falta título o descripción (accesibilidad)», «colores propios; solo la paleta atlantida», «columnas sin nombre visible en «etiquetas»».
- **Seguridad y rendimiento:** «esquema … no permitido», «… es un hecho o un intermedio; usa un mart (60 s de bi_reader)», «código de hotel no válido», y las reglas de los datasets que ve una dirección de hotel (necesitan su columna de hotel).
- **Periodo:** «declara su reloj», o un gráfico de reloj real o de previsión sin `periodo: false`.

Con la plataforma en marcha hay dos comprobaciones más. CI ejecuta las dos; `make smoke` ejecuta `--comprobar`:

```bash
./platform/scripts/aplicar_superset.sh --comprobar
./platform/scripts/aplicar_superset.sh --medir
```

- `--comprobar` aplica y después entra como cada usuario. Comprueba que cada uno ve exactamente los paneles de sus roles y que cada dirección de hotel, en cada dataset y cada gráfico de su panel, solo ve su hotel. Termina con «cada dirección de hotel solo ve su hotel y cada usuario solo sus paneles».
- `--medir` cronometra la consulta de cada gráfico (apartado 7).

## 4. Una sola definición de cada KPI

La fórmula de cada KPI está **una sola vez** en `platform/definicion/atlantida.yml`. `atlantida-dbt generar` produce con ella las macros de dbt y también `platform/viz/superset/generado/semantica.yml`, la capa semántica de Superset. Ese fichero no se edita a mano: una prueba falla si está desactualizado (`uv run atlantida-dbt generar --comprobar`).

Las métricas de Superset se calculan sobre el mart `marts_kpi.kpi_base_diaria`: una fila por día y hotel con las **métricas base aditivas** (noches vendidas, habitaciones disponibles, ingreso de habitaciones…), con las reservas netas leídas en el corte de madurez de su año, como el valor oficial: un año agregado da la misma cifra que `marts_kpi.kpi_periodo` y el scorecard (en un mes suelto, la serie mensual oficial está en `kpi_periodo`). Cada KPI es un **cociente de sumas** sobre el periodo y los hoteles que filtres:

```
RevPAR = SUM(ingreso_habitaciones) / SUM(habitaciones_disponibles)
```

**Por qué no una media de cocientes.** Imagina un hotel ficticio con dos meses:

| Mes | Ingreso de habitaciones | Habitaciones disponibles | RevPAR del mes |
|---|---|---|---|
| Mes 1 | 10.000 € | 100 | 100 € |
| Mes 2 | 30.000 € | 500 | 60 € |

La media de los dos RevPAR mensuales es 80 €. Pero el RevPAR de los dos meses juntos es 40.000 / 600 = 66,67 €: el mes con más habitaciones pesa más, como debe. Por eso los KPI se reagregan sumando numeradores y denominadores, nunca promediando el KPI de cada día o de cada hotel.

**Seis KPI que no se reagregan con sumas** no están en `kpi_base_diaria`. Son estos, y la sección `fuera` de `semantica.yml` dice de dónde salen:

- `tasa_repeticion`: cuenta huéspedes distintos, que no se suman entre días ni hoteles (`marts_experiencia.exp_repeticion_mensual`);
- `dias_max_aspecto_en_rojo`: es el máximo de una racha, no una suma (`exp_aspectos_diario`);
- `pickup`: es una ventana móvil de 7 días por fecha de corte (`marts_revenue.rev_pickup`);
- `mpi`, `ari` y `rgi`: son cifras publicadas por el *compset* y ponderadas por inventario (`mv_rendimiento_mensual` y `rev_rendimiento_diario`).

Los paneles los muestran desde esos marts o desde `marts_kpi.kpi_periodo`, el valor canónico por periodo.

**La guarda del cierre contable.** Los costes solo existen cuando se ha cerrado el mes. Los KPI con costes, como el GOPPAR o el coste de adquisición, salen **vacíos** si algún día del filtro pertenece a un mes sin cierre. Si no fuera así, el coste contaría como 0 y el GOPPAR saldría inflado.

## 5. Seguridad a nivel de fila

Cada dirección de hotel solo debe ver su hotel. La seguridad a nivel de fila (*row-level security*, RLS) lo garantiza así:

- **Roles.** Cada hotel tiene un rol `bi_hotel_<código>` (`bi_hotel_tfn`…) y cada actor un rol `actor_<actor>`. Esos prefijos están **reservados** a `aplicar.py`: no asignes esos roles a mano ni crees roles con esos nombres.
- **Rol base sin escritura.** Todos los usuarios tienen además el rol `atl_lector`: los permisos de lectura de Gamma (ver, explorar, exportar, filtrar, enlaces permanentes) **sin** crear ni cambiar paneles, gráficos ni datasets. Con Gamma, un usuario podría crear su propio panel con su rol, enlazarle un gráfico o un filtro sobre un dataset que no tiene y leerlo (Superset abre los datasets de un panel a quien puede verlo). Por eso los usuarios de `paneles.yml` no crean ni guardan paneles ni gráficos, y todos los paneles y gráficos tienen al admin como único dueño. `atl_lector` es una **lista blanca** explícita (`LECTOR` en `construir.py`), no Gamma con permisos quitados: un permiso nuevo de una versión futura de Superset no entra solo. `--comprobar` falla si un usuario tiene un permiso fuera de esa lista o un rol que no es de `paneles.yml`, o si un panel o gráfico tiene otro dueño. Explorar un gráfico sigue permitido; guardarlo, no.
- **Paneles hechos a mano.** Un panel que crees a mano como `admin` no se borra, pero en cada aplicación (`make superset`, `make pipeline`…) pasa a tener al admin como único dueño y, si no está en `paneles.yml`, pierde los roles `actor_*` y `bi_hotel_*`: `aplicar.py` avisa de lo que cambia. Si un panel tiene que verlo un actor o una dirección de hotel, añádelo a `paneles.yml`.
- **Reglas.** Cada dataset que ve una dirección de hotel tiene una regla RLS que añade a cada consulta el filtro de su hotel.
- **Paneles.** Con `DASHBOARD_RBAC`, el panel `dir-hotel` solo se abre con un rol `bi_hotel_*`. Una dirección de hotel que intente abrir otro panel ve «Página no encontrada».
- **Sin SQL Lab.** Solo el actor `datos` tiene SQL Lab, el editor de SQL libre de Superset; las direcciones de hotel no. En SQL Lab, `datos` solo consulta las tablas de sus conjuntos de datos: cada conjunto lleva el catálogo del almacén para que su permiso cubra la tabla. Solo se admiten consultas (`SELECT` o `WITH … SELECT`). `PREPARE`/`EXECUTE`, `DECLARE`/`FETCH`, `EXPLAIN`, `SET` y similares se rechazan, porque en ellas Superset no ve qué tablas se leen. Tampoco se admiten las funciones que ejecutan SQL desde una cadena ni `set_config`, que cambiaría el esquema de las tablas comprobadas. SQL Lab usa la misma conexión de solo lectura que los paneles (`bi_reader`), que puede leer todos los marts. Un rol del almacén solo para SQL Lab, con `SELECT` únicamente en esas tablas, sería una barrera más; no se ha añadido porque pediría otra contraseña y otra conexión. La restricción la aplica Superset, en dos capas: la comprobación por tabla y el filtro que solo deja salir consultas. Por eso `datos` no tiene el rol `sql_lab` de Superset, sino sus permisos menos «estimar coste»: esa acción ejecuta `EXPLAIN` sin pasar por ninguna de las dos capas. `--comprobar` avisa si algún usuario lo recupera. El SQL libre se ejecuta con `bi_reader` y no pasa por las reglas RLS de los conjuntos de datos: con SQL Lab, un director vería toda la cadena.

`aplicar.py` falla **cerrado**: nunca deja una ventana en la que alguien vea más de lo debido.

- Crea las reglas RLS **antes** de conceder los permisos de un dataset.
- Mientras aplica, deja los paneles de hotel sin roles; si se corta a medias, nadie ve nada nuevo.
- Un usuario o un hotel que sale de `paneles.yml` se **desactiva, no se borra**: pierde el acceso y su rol se queda sin permisos. Si vuelve al YAML, se reactiva.

Las funciones de PostgreSQL que ejecutan SQL recibido como texto (`query_to_xml`, `ts_stat`…) podrían saltarse la RLS desde una métrica o un filtro. Están **bloqueadas en dos capas**: Superset rechaza cualquier consulta que las llame (`superset_config.py` con `sql_prohibido.py`) y el almacén no deja ejecutarlas (`platform/db/dwh/12-sql-desde-texto.sql`).

**Cómo comprobarlo.** Ejecuta `aplicar.py --comprobar` (apartado 3) o entra como `director_tfn` y abre su panel: en todas las tablas solo aparece TFN. Hay datasets marcados `filas_por_hotel: opcional`, como las incidencias y los aspectos de las reseñas, porque un hotel puede no tener filas en el periodo. Si una dirección no ve filas en ellos, `--comprobar` da un aviso en vez de fallar. Si ve filas de otro hotel, falla siempre.

**La RLS está solo en Superset.** En el almacén, `bi_reader` lee todos los hoteles. Quien tenga su contraseña (Superset, otra aplicación de la plataforma o tú con `make psql-dwh`) ve la cadena entera. Para tener RLS también en el almacén harían falta un rol de PostgreSQL por hotel y políticas `CREATE POLICY` sobre los marts, con Superset conectándose como cada uno. Es la lección del capítulo 16 sobre seguridad y no está implementado en la plataforma. Las alertas de Superset tampoco pasan por la RLS (apartado 8).

## 6. Reglas de diseño

`construir.py` impone estas reglas a todos los paneles (capítulos 18 y 19):

- **Sin doble eje**: dos escalas en un mismo gráfico invitan a ver relaciones que no existen. Las magnitudes distintas van en gráficos distintos, y un eje no mezcla unidades.
- **Sin tartas**: comparar ángulos es difícil; se usan barras.
- **Una sola paleta**, la del libro (`superset/paleta.json` es su copia), validada para daltonismo. El color nunca es la única pista: las series llevan leyenda y etiquetas, y los semáforos se escriben («verde», «ámbar», «rojo», «sin datos»).
- **Vista de tabla**: cada línea o barra tiene en su panel una tabla con los mismos datos, métricas, eje y grano. La necesita quien no puede leer el gráfico y quien quiere la cifra exacta.
- **Título con unidad y descripción** en cada gráfico y panel. La descripción es el texto alternativo y avisa si el gráfico no sigue algún filtro.
- **Jerarquía**: arriba los números grandes; después la evolución con su tabla y el detalle.

## 7. Rendimiento

Superset lee el almacén como `bi_reader`, que es de solo lectura y **corta toda consulta a los 60 s** en el servidor. Por eso los paneles solo leen marts (`marts_*`, `ml` y `meta`), que son tablas ya agregadas. `construir.py` rechaza un dataset sobre un hecho (`fct_*`) o un intermedio.

Para medir:

```bash
./platform/scripts/aplicar_superset.sh --medir --limite 20
```

Ejecuta la consulta de cada gráfico sin caché y falla si alguna da error o pasa del límite: 20 s por omisión, muy por debajo de los 60 s. `--salida /tmp/tiempos.json` guarda los tiempos **dentro del contenedor**; cópialos a tu equipo con `docker compose -f platform/compose.yaml cp superset:/tmp/tiempos.json .`. Con `--como director_tfn` (o cualquier usuario de `paneles.yml`) mide solo los gráficos de sus paneles y con su sesión, con su seguridad por filas: es lo que espera una dirección de hotel.

Si un gráfico tarda, crea un mart que lo precalcule (`platform/dbt/README.md`). **No subas el límite** de `bi_reader`: con más tiempo, una consulta lenta bloquearía el almacén para todos.

Superset limita también las peticiones a su API: 50 por segundo. `aplicar.py` deja un pequeño intervalo entre peticiones y, si aun así recibe un «429 Too Many Requests», espera y reintenta con un tope. Si lo ves en un script tuyo, espacia las peticiones.

## 8. Alertas e informes de Superset

Superset puede enviar por correo alertas (una consulta y una condición sobre su resultado) e informes periódicos (un gráfico en CSV o texto). Se definen en la sección `informes` de `paneles.yml` y se ejecutan con el perfil opcional `informes`:

```bash
make -C platform informes          # worker y planificador de Celery, Redis y Mailpit (~0,5 GB más)
make -C platform informes-parar
```

Los correos no salen de tu equipo. Mailpit los recibe todos, no reenvía ninguno y los muestra en http://localhost:8025. Las imágenes de Redis y Mailpit se descargan la primera vez.

Para comprobar la entrega de principio a fin, ejecuta `aplicar.py --probar-informes` (mismo `docker compose … exec` de arriba). Crea un informe temporal, espera su correo en Mailpit (hasta 5 minutos) y lo borra.

- **Sin RLS.** Superset ejecuta cada alerta e informe como su propietario. Por eso el propietario y el destinatario son el usuario de su actor (`<actor>@atlantida.invalid`), el gráfico tiene que estar en los paneles de ese actor y ninguno puede ser de una dirección de hotel.
- **Solo avisan.** Las alertas de Superset solo **avisan** por correo. La alerta de ejemplo de `paneles.yml` es un aviso de seguimiento de la meta anual de O3 en el último mes cerrado; no es AL1 de `atlantida.yml`, que compara cada mes con el mismo mes del año anterior (deterioro) y lleva acción.

**Diferencia con las alertas del ciclo.** Las alertas de `atlantida.yml`, que evalúan `make alertas` y el sensor `alertas_kpi` de Dagster, cierran el ciclo: pueden escribir una acción en el PMS y después se mide su impacto. Las del ciclo están en `platform/accion/README.md`.


## 9. Capturas

`capturas/capturas.py` entra en Superset como cada actor y como `director_tfn`, abre cada panel que puede ver y espera a que se dibujen los gráficos. Busca errores visibles (avisos de error, peticiones de datos que fallan, números «N/A», gráficos que siguen el periodo y salen vacíos) y guarda una captura de cada panel. Además comprueba que `director_tfn` no abre ningún panel ajeno. Tarda unos minutos.

Captura también las tres pestañas de Dash.


```bash
uv run playwright install chromium        # la primera vez
( set -a; . platform/.env; set +a; uv run python platform/viz/capturas/capturas.py --salida capturas )
```

Las contraseñas de los usuarios se leen del entorno; el paréntesis las deja solo en ese subproceso. Sale con 1 y la lista de errores si encuentra alguno.

Las capturas muestran resultados del análisis: **nunca se suben a git** (`capturas/` está en `.gitignore`). En CI, el trabajo `visualizacion` las sube como artefacto con retención de 7 días, privado mientras el repositorio lo sea.

## 10. Memoria

Medido a escala 1 en un equipo con la plataforma completa (metadatos de Superset en PostgreSQL, 8 hilos de gunicorn). Para `superset`, el límite es el pico del peor caso más un 25 %, redondeado a 128 MiB. El peor caso es el uso más pesado que permiten los paneles: una consulta de SQL Lab de 50 000 filas (el máximo, `ROW_LIMIT`) con su exportación CSV, la exportación CSV completa de un gráfico y cuatro sesiones de navegador recorriendo todos los paneles a la vez. Superset es un solo proceso: lo que guarda en caché y lo que exporta cuenta contra el mismo límite, y si lo supera se reinicia (unos 40 s sin paneles para nadie). Navegando de uno en uno, Superset no pasa de ~365 MiB. Los límites del perfil `informes` son los de su configuración y quedan muy por encima de lo medido.

| Servicio | Límite (`compose.yaml`) | En reposo | Pico |
|---|---|---|---|
| `superset` | 1408 MiB | ~260 MiB | ~1080 MiB (peor caso; ~365 MiB navegando) |
| `superset-worker` (perfil `informes`) | 768 MiB | ~275 MiB | — |
| `superset-beat` (perfil `informes`) | 384 MiB | ~220 MiB | — |
| `redis` y `mailpit` (perfil `informes`) | 128 MiB cada uno | ~8 MiB cada uno | — |

Toda la plataforma (`lite`, escala 1, medida con la edición completa):

| Momento | Memoria total | Superset |
|---|---|---|
| En reposo, recién arrancada | ~1,2 GB | ~260 MiB |
| `make seed` | ~4,2 GB | ~225 MiB |
| Primer `make pipeline` (unos 25 min) | ~7,0 GB | ~260 MiB |
| `make pipeline` incremental navegando por los paneles (unos 4,5 min) | ~7,0 GB | ~365 MiB |
| `make historico` (unos 29 min) | ~8,0 GB | ~355 MiB |
| Perfil `informes` además (worker, planificador, Redis y Mailpit) | ~0,5 GB más | — |

Superset ocupa unos 0,26 GB en reposo y apenas cambia los picos de la plataforma: la memoria la ponen PostgreSQL y las cargas. Por eso sigue en el perfil `lite`. Tarda unos 50 s en arrancar la primera vez (crea sus metadatos) y unos 40 s las siguientes. Su imagen ocupa ~1,3 GB (`atlantida-superset`).

Dash, con un worker de gunicorn y cuatro hilos, tiene el mismo criterio de límite (su peor caso suma ocho *what-if* a la vez). En los mismos momentos ocupa ~135 MiB en reposo, ~110 MiB en `make seed`, ~125 MiB en el primer `make pipeline` y ~150 MiB en el incremental y en `make historico`; con Superset suman unos 0,4 GB en reposo. Su imagen ocupa ~0,6 GB (`atlantida-dash`).

| Servicio | Límite (`compose.yaml`) | En reposo | Pico |
|---|---|---|---|
| `dash` | 256 MiB | ~135 MiB | ~155 MiB |


Tiempos a escala 1 (`aplicar.py --medir`, apartado 7), medidos con 71 gráficos: todos juntos tardan en total unos 7 s y el más lento, la tabla diaria de KPI del revenue manager, 0,2 s. Como cada dirección de hotel (`--como director_…`, con su seguridad por filas), ninguno pasa de 0,21 s.

## 11. Si algo falla

| Mensaje o síntoma | Qué pasa y qué hacer |
|---|---|
| `Superset: faltan N tablas del almacén (…); se aplicará tras make pipeline.` | El almacén aún no tiene los marts (recién creado o actualizado). Ejecuta `make -C platform pipeline`, que aplica los paneles al terminar. |
| `Superset: el almacén no responde a bi_reader (…)` | El DWH está parado o arrancando. `make -C platform ps`; cuando esté sano, `make -C platform superset`. |
| `Superset no está en marcha` / `aún está arrancando` / `AVISO: Superset no está sano` | Lo dicen `make up` y `make pipeline` sin fallar: los paneles se aplicarán después. Espera y ejecuta `make -C platform superset`; si sigue enfermo, `docker compose -f platform/compose.yaml logs superset`. |
| Tras entrar en Superset vuelves a la página de login, o una sesión abierta pasa a pedir login de repente (con el servidor muy cargado) | Es una limitación conocida de Superset. La página de login pide el paquete de idioma al cargar y envía el registro de eventos al salir, justo cuando se envía el formulario. Si alguna de esas peticiones, aún anónimas, termina después de entrar, su respuesta trae una cookie de sesión anónima que sustituye a la recién abierta. Con el servidor ocupado (varias exportaciones o consultas largas a la vez) tardan más y pasa más. Espera a que la página de login termine de cargar y entra de nuevo. Las capturas automáticas lo evitan así: no envían el registro de eventos, usan una página nueva por usuario, esperan a que la red quede quieta, comprueban la sesión tras entrar y reintentan una vez. |
| Quieres que SQL Lab no pueda leer más que las tablas de `datos`, aunque falle Superset | Hoy SQL Lab usa `bi_reader`, que puede leer todos los marts. La barrera es Superset (apartado 5). El refuerzo previsto es un rol del almacén solo para SQL Lab (`datos_reader`), con `SELECT` únicamente en las tablas de los conjuntos de datos de `datos` y su propia conexión en Superset. Así PostgreSQL negaría lo demás aunque una consulta burlara a Superset. |
| `paneles.yml no cumple las reglas:` (o `paneles_propios.yml no cumple las reglas:`) | Tu cambio en ese YAML incumple una regla de diseño o de seguridad: la lista dice cuál (apartado 3). |
| `La importación no creó …` | Superset aceptó el paquete pero falta algo. Revisa `docker compose -f platform/compose.yaml logs superset` y repite `make -C platform superset`. |
| `Faltan las contraseñas …: aplica con make superset` | Has ejecutado `aplicar.py` a mano, sin las contraseñas: usa `make -C platform superset` (o `platform/scripts/aplicar_superset.sh`). Si son variables nuevas, `make -C platform up` las genera en `.env`. |
| `Faltan las contraseñas … en platform/.env (un actor nuevo)` | Lo dice `make superset` con un actor nuevo en `paneles_propios.yml`: `make -C platform up` genera su contraseña en `.env` si la variable está en `.env.example` (si no, añádela tú a `platform/.env`); después, repite `make -C platform superset`. |
| `Superset no ve tu platform/viz/superset/paneles.yml…` | El contenedor es de una versión anterior, sin el montaje de `paneles.yml`: `make -C platform up` y repite `make -C platform superset`. |
| `ERROR de la API de Superset 429: demasiadas peticiones…` | Superset limita las peticiones por segundo; espera un momento y repite. |
| `Gráficos con error o por encima de 20 s` (con `--medir`) | Un gráfico da error o es lento: crea un mart que lo precalcule (apartado 7). |
| `Superset: la seguridad por filas NO se cumple:` (con `--comprobar`) | Alguien ve lo que no debe, o una regla o un panel se han cambiado a mano. Ejecuta `make -C platform superset` y vuelve a comprobar; si persiste, no compartas la plataforma hasta resolverlo. |
| Una dirección de hotel ve «Página no encontrada» | Es lo esperado si intenta abrir un panel que no es el suyo (`dir-hotel`). |
| Un gráfico de cargas sale vacío | Esos datos usan la hora real y aparecen cuando ejecutas cargas. Esas tablas no pasan por la caché de Superset: recarga el panel y salen al momento. |
| Tras `make pipeline`, un panel sigue con los números de antes | Superset guarda 5 minutos el resultado de cada gráfico. `make pipeline` termina aplicando los paneles y eso renueva la caché; si aun así lo ves, usa «⋯» → «Forzar actualización» en el panel. |

Lo mismo pasa con un gráfico de alertas o de lotes vacío: aparecen cuando ejecutas el ciclo de acciones (`platform/accion/README.md`), y tampoco pasan por la caché.


Si Dash dice «El almacén no responde o aún no tiene los marts…», es igual que en Superset: `make -C platform pipeline` y recarga la página (hasta 60 s después).

## 12. Dash

Dash (http://localhost:8050) tiene tres pestañas. Lee el almacén con `bi_reader` y guarda lo leído 60 s, así que tras un `make pipeline` la página puede tardar un minuto en mostrar lo nuevo.

- ***Scorecard*.** Arriba, el índice de logro y el semáforo de cada objetivo de la cadena (gráfico y tabla) con las reglas de `atlantida.yml` (`atlantida_def.logro`, las mismas que `marts_kpi.objetivo_logro`). Debajo, un **gráfico de bala** por criterio principal, en las unidades de su KPI: la barra es el valor medido, la raya es la meta y las bandas grises, los tramos del semáforo (dónde empiezan el ámbar y el verde) traducidos a esas unidades; el eje se invierte cuando menos es mejor, y su vista de tabla va debajo. Después, una tarjeta por objetivo con la tabla de criterios de cada objetivo, con su meta, si se cumple y los guardarraíles. «Provisional» indica que faltan datos o madurez.
- ***What-if*.** ¿Qué pasaría con los objetivos si cambia el precio (ADR), la cuota directa o la cancelación OTA? Es un **modelo simple, no una previsión**:
  - la ocupación responde al precio con una **elasticidad** precio-ocupación constante: ocupación × (1 + ΔADR)^elasticidad, como mucho 100 %;
  - el ingreso de habitaciones extra llega entero al TRevPAR y al GOPPAR, sin coste variable;
  - la cuota directa y la cancelación OTA se mueven en puntos porcentuales;
  - la cuota directa ganada sale de los canales intermediados y sus comisiones bajan en proporción (coste constante por noche intermediada). Como `atlantida.yml` suma las comisiones al CAC y a los costes operativos del GOPPAR, el CAC baja y el GOPPAR sube; el marketing atribuido, las reservas netas y el resto de KPI no cambian. Es un **supuesto**: si un canal cobra más que otro, el efecto real será distinto.

  El logro se recalcula con la misma regla que el scorecard: sin cambios, el what-if da el mismo índice y semáforo.

  La elasticidad es un **supuesto, no una estimación**: el valor con el que arranca (−0,5) sirve para que el what-if funcione desde el principio, no se ha medido en los datos. Estimarla con los datos de un hotel no es fiable, porque el precio sube cuando sube la demanda (lo explica el laboratorio L10). Cámbialo en el deslizador o en su caja (admite coma decimal) para ver cuánto depende el resultado de él.

  Debajo, la **sensibilidad** al supuesto: el what-if repetido con elasticidades entre el supuesto menos un margen y el supuesto más el margen (deslizador «Margen del supuesto (±)»), dibujado como una banda de la variación del RevPAR frente al cambio del ADR, con su tabla. La frase de debajo dice si, con el cambio del ADR elegido, el RevPAR sube o baja en todo el rango o si la conclusión **depende del supuesto**.
- **Informe.** Es un texto **generado de los datos**, nunca escrito a mano: describe el valor de los KPI y el estado de cada objetivo frente a su meta («cumple» o «no cumple» en cada criterio), sin atribuir causas. Las cifras tienen el mismo formato que en Superset. Termina con **«Lo que no se puede afirmar todavía»**: los objetivos provisionales, los KPI sin dato, los objetivos cuyos criterios principales se cumplen con algún guardarraíl incumplido (eso no es un logro), que las variaciones no se atribuyen a causas y que el what-if parte de un supuesto.

La bala, la sensibilidad y las cautelas del informe son las piezas del laboratorio L10, cada una en su módulo (`bala.py`, `sensibilidad.py` y `cautelas.py` de `atlantida_dash`). La aplicación las carga al usarlas: si una pieza está sin completar, falla o no se puede importar, su pestaña sigue como estaba y muestra una nota con la orden que la comprueba (`make -C platform l10-comprobar PIEZA=<pieza>`, con `bala`, `sensibilidad` o `informe`, la de `cautelas.py`), nunca una traza.

`make smoke` comprueba que Dash lee el almacén y que el what-if sin cambios coincide con el scorecard, en proceso y por HTTP (`python -m atlantida_dash.comprobar` dentro del contenedor). Dice cuántos objetivos tienen algún guardarraíl incumplido, no cuáles.

