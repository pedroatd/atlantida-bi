# atlantida-accion: el cierre del ciclo

Este paquete cierra el ciclo de BI de Atlántida (capítulos 2, 13 y 20). Hace tres cosas: evalúa las **alertas** sobre los KPI de `atlantida.yml`, devuelve al PMS la **acción** de cada alerta (*reverse ETL*) y **mide el impacto** de las acciones del caso.

## 1. El ciclo cerrado

El capítulo 2 describe el ciclo de BI: **medida → análisis → *insight* → acción**, y vuelta a medir. En la plataforma, cada paso vive en un sitio:

| Paso | Dónde está |
|---|---|
| Medida | Las cargas y dbt (`make pipeline`) calculan los KPI de `atlantida.yml` en `marts_kpi`. |
| Análisis | Los paneles de Superset y Dash (`platform/viz/README.md`), la IA (`platform/ai`) y tus consultas. |
| Insight | Las **alertas**: una regla de `atlantida.yml` dice cuándo un KPI merece atención y a quién avisar (`make alertas`, `meta.alerta`). |
| Acción | El ***reverse ETL***: la acción de la alerta se escribe en el PMS, donde trabaja el hotel (`make accion`, `meta.accion_pms`). |
| Vuelta a medir | La **medición del impacto**: ¿funcionó la acción? (`make impacto`, `meta.accion_evaluacion`). |

Las órdenes se ejecutan desde la raíz con `make -C platform …`, o desde `platform/` con `make …`. Los resultados se ven en el panel «Acciones e impacto» de Superset.

## 2. Alertas

Las reglas están en la sección `alertas` de `platform/definicion/atlantida.yml`. Su esquema lo explica `platform/definicion/README.md`.

| Regla | Cuándo salta | Destinatario | Acción |
|---|---|---|---|
| AL1 | La cancelación OTA de un hotel en el último mes cerrado supera la del mismo mes del año anterior en más de 5 puntos, con al menos 50 reservas OTA en los dos meses | Revenue manager | A1: depósito obligatorio en las reservas OTA de ese hotel con la antelación de A1 (`rate_restriction`), salvo en un hotel de control con la evaluación abierta (apartado 3) |
| AL2 | El NPS de la cadena en el último mes cerrado queda más de 5 puntos por debajo del mismo mes del año anterior, con al menos 50 respuestas en los dos meses | Direcciones de hotel | A7: marcar como VIP a los huéspedes de alto valor (`guest_flag`) |
| AL3 | Un día anómalo de RevPAR en un hotel (`ml.anomalia_kpi`, módulo de IA) | Revenue manager | Ninguna: solo avisa |

```bash
make alertas                  # evalúa las reglas en el último mes cerrado y registra lo que salta
make alertas MES=AAAA-MM      # las reglas mensuales en otro mes cerrado (reproduce el pasado)
make accion MES=AAAA-MM       # lo mismo y su acción (simulada; ESCRIBIR=1 para escribir)
```

**Tus propias reglas (laboratorio L11).** Las reglas de `atlantida.yml` no se tocan. Una regla tuya va en `platform/accion/alertas_propias.yml` (no existe hasta que lo creas; la plantilla está en `laboratorio/l11/plantillas/`), con el mismo esquema y estas condiciones: un id `AL<n>` que no esté en `atlantida.yml` ni se repita; de deterioro o de umbral; sobre un KPI de `atlantida.yml` que aún no tenga alerta; con una acción de reverse ETL del catálogo o `accion: null` (solo avisa); la muestra mínima, una métrica base de ese KPI; y un destinatario que consulte el KPI. Las cadenas que empiezan por un operador van entre comillas. `make alertas`, `make accion` y Dagster suman tus reglas a las oficiales y las registran en `meta.alerta` como cualquier otra. Si el fichero no vale, lo dicen en una línea por problema (`alertas_propias.yml: alertas[i].<clave>: <qué hacer>`), evalúan solo las oficiales y la orden sale con 1. En la imagen `elt` el fichero se lee de `ALERTAS_PROPIAS` (`/opt/atlantida/accion/alertas_propias.yml`), y `make up` lo lleva allí.

```bash
make alertas-historial REGLA=AL4   # cuántas veces saltaría tu regla en los meses cerrados
```

`make alertas-historial` evalúa una regla de `alertas_propias.yml` en todos los meses cerrados de cada ámbito y dice solo «AL4: salta en k de n; sin referencia: r; muestra insuficiente: m», con un aviso de fatiga («nunca salta» o «salta demasiado», si salta en más de una de cada cinco evaluaciones con referencia y muestra). Un mes sin valor del KPI no es una evaluación: no entra en la n ni en el aviso, y la línea lo cuenta aparte («(s meses sin dato)»). No dice en qué mes ni en qué ámbito, y no admite ni mes ni ámbito. Con una regla de `atlantida.yml`, remite a `make alertas MES=…` y sale con 2. Justifica el margen por el coste de una falsa alarma frente al de un aviso perdido, no por lo que salga en el historial.

**Reproducir un mes.** `make alertas MES=AAAA-MM` evalúa las reglas mensuales en otro mes cerrado; `make accion MES=AAAA-MM`, también su acción (simulada; `ESCRIBIR=1` para escribir). Lo que escribe en el PMS lleva la fecha de hoy del reloj simulado: es reproducir la decisión, no cambiar el pasado. Para practicar el reverse ETL sin depender de ninguna regla, está el disparo de ejercicio (apartado 3).

Con `MES`, las anomalías (AL3, diarias) no se evalúan. El sensor de Dagster evalúa siempre el último mes cerrado; para otro mes, lanza el job `accion_pms` desde el Launchpad con `mes: AAAA-MM`.

- **Deterioro, no meta.** AL1 y AL2 comparan cada ámbito consigo mismo, el mismo mes del año anterior: así la estacionalidad y el nivel propio de cada hotel quedan en la referencia. Comparar el mes de un hotel con la meta anual de la cadena hacía saltar las alertas casi todos los meses, y una alerta que salta siempre no informa (fatiga de alertas). El margen es el cambio que `atlantida.yml` ya considera material en ese KPI: el criterio de éxito de la acción que disparan. Si la meta se cumple o no, lo dice el cuadro de objetivos, no una alerta.
- **Muestra mínima.** Con menos de 50 unidades (reservas OTA, respuestas) en el mes o en su referencia, la alerta no salta: el KPI de un mes con pocas reservas varía varios puntos solo por azar. Es la misma muestra mínima que exige la medición del impacto. A escala pequeña (`ESCALA=0.02`, la de la CI) ningún mes llega a ese mínimo y no salta ninguna alerta; a escala 0,1, solo los hoteles con más reservas OTA. La CI, para probar el ciclo completo, pone `ALERTAS_SIN_MUESTRA_MINIMA=1` (en `.env`), que ignora el mínimo: nunca lo uses para analizar.
- `meta.alerta.contexto` dice con qué se comparó: la referencia del año anterior, el margen y la muestra de los dos meses. Elegir el margen y el mínimo de una regla propia es parte del análisis (no hace falta volver a sembrar ni cargar).
- Un mes **incompleto** (sin cerrar) o **sin dato**, o sin referencia del año anterior, nunca dispara una alerta. Tampoco la dispara un valor igual al umbral.
- Cada alerta se registra **una sola vez** por regla, ámbito y periodo: repetir `make alertas` no duplica nada (es idempotente).
- `meta.alerta` guarda el valor, el umbral, el destinatario, la acción y su **estado**: `nueva`, `accion_simulada`, `accion_escrita`, `revertida`, `sin_accion` o `saltada` (con el motivo en `detalle`).

**Automáticamente con Dagster.** El sensor `alertas_kpi` hace lo mismo cada vez que termina bien `pipeline_diario` o `cierre_mensual`. Arranca **parado**: actívalo con `make orquestar-activar QUE=alertas` (apartado 7).

## 3. Reverse ETL: devolver la acción al PMS

El reverse ETL escribe en el PMS **solo dos tablas**, las del contrato (`platform/definicion/contrato_pms.yml`):

- `rate_restriction`: reglas comerciales. A1 escribe un depósito obligatorio en los canales OTA del hotel de la alerta.
- `guest_flag`: marcas de huésped. A7 marca como `vip` a los huéspedes de alto valor del grupo de tratamiento, según la selección pública de `regla_pms.seleccion`. La marca se pone en **todas las fichas** del *golden record* del titular, porque un mismo huésped puede tener varias fichas en el PMS.

¿Por qué solo esas dos? Son el punto de entrada que el PMS ofrece para que otro sistema le devuelva decisiones. Escribir en reservas, tarifas o huéspedes desde el almacén mezclaría el sistema operacional con el analítico. Además, con un error, el almacén podría corromper el sistema del que depende el negocio.

### El rol `pms_reverse`

El reverse ETL se conecta al PMS con su propio rol, `pms_reverse`, con el **mínimo privilegio**. `make up`, `make seed` y `make reseed` lo crean, y su contraseña (`PMS_REVERSE_PASSWORD`) se genera en tu `.env`.

- Solo puede escribir en `rate_restriction` (insertar y actualizar) y en `guest_flag` (insertar, actualizar y borrar). Del resto del PMS solo lee los hoteles, los canales y el reloj simulado.
- La **seguridad a nivel de fila** (RLS) del PMS solo le deja tocar sus propias filas, las que llevan `set_by = 'almacen:<lote>'`. Nunca puede modificar ni borrar las filas que escribió el simulador.
- No puede desactivar la RLS ni cambiar sus políticas, y sus consultas tienen límite de tiempo.

### Simulado por omisión

```bash
make accion               # alertas + acción SIMULADA: dice qué escribiría, no escribe nada
make accion ESCRIBIR=1    # escribe de verdad en tu PMS local (o en tu PMS de prácticas, §4)
make accion-estado        # lotes escritos (vigente o revertido)
make revertir LOTE=<lote> ESCRIBIR=1   # deshace un lote (sin ESCRIBIR=1, solo cuenta qué haría)
```

- **Simulado por omisión.** Sin `ESCRIBIR=1`, cada lote sale como «SIMULADO» con las filas que escribiría y en qué tabla, y no se escribe nada; la alerta queda en `accion_simulada`. El sensor de Dagster también simula, salvo que pongas `ACCION_ESCRIBIR_EN_PMS=1` en `platform/.env` y recrees Dagster con `make -C platform up` (apartado 7).
- **Idempotente.** Las reglas ya vigentes y los huéspedes ya marcados se omiten, sin sobrescribirlos. Ejecutar dos veces la misma acción no duplica nada: la segunda vez el lote sale como «SIN CAMBIOS» (ninguna fila nueva) y no hay nada que revertir.
- **Respeta los grupos de control mientras se miden.** La acción automática no escribe en un hotel que es de control de una acción con diferencias en diferencias (también la propia) mientras la evaluación de esa acción siga abierta: desde antes de que empiece hasta el corte de su ventana (`evaluacion.corte` en `atlantida.yml`). Tratarlo entonces destruiría el contrafactual de la comparación. Si la alerta salta en uno de esos hoteles, el lote sale sin filas, dice qué hotel se dejó sin tocar y hasta cuándo, y la alerta queda en `sin_accion` con el motivo en `detalle`. Cerrada la evaluación, la regla sí se escribe: AL1 en un antiguo hotel de control de A1 extiende A1 a ese hotel, y el lote lo dice («extiende A1 a sus antiguos hoteles de control»). Si conviene o no extender así una acción es una decisión que el laboratorio pide valorar; si decides no hacerlo, revierte el lote. Desde ese momento, la medición del impacto trata a ese hotel como tratado por A1 (lo lee de `meta.accion_pms`, desde la fecha de la regla hasta su reversión): sus celdas dejan de ser placebos o controles limpios de los KPI que A1 puede mover, y A1 aparece en los solapes de las comparaciones que coincidan.
- **Auditado.** Cada fila insertada, cerrada o borrada queda en `meta.accion_pms` con su lote, su estado (`pendiente`, `aplicada`, `fallida` u `obsoleta`) y la siembra del PMS en que se escribió. La auditoría nunca se borra. Si algo se corta a medias, `make accion-estado` concilia la auditoría con lo que de verdad hay en el PMS antes de listar.
- **Reversible.** `make revertir LOTE=<lote> ESCRIBIR=1` cierra las reglas del lote (fecha de fin = la fecha del reloj simulado) y borra sus marcas. Solo toca filas del almacén. El nombre del lote sale de `make accion-estado`.
- **Con tope.** Un lote de más de `ACCION_MAX_FILAS` filas (20 000 por omisión, en `.env`) no se escribe: se salta y queda en `meta.alerta` como `saltada`, con su motivo. Revisa la alerta y la selección antes de subir el tope. El lote mayor, el de la acción A7, cabe con margen bajo el tope: escribirlo es una transacción de segundos en el PMS (`make accion ESCRIBIR=1`) y revertirlo, también, muy por debajo de los límites de espera de cada sentencia.
- **Resiembra.** `make reseed` vacía todo el PMS, también lo que escribió el reverse ETL. Las filas de `meta.accion_pms` de la siembra anterior ya no existen en el PMS. Para marcarlas como obsoletas, ejecuta `make revertir LOTE=<lote> ESCRIBIR=1 OLVIDAR=1`.

### La guarda del plan

La RLS solo protege las filas del simulador: no sabe qué hotel es de control ni qué huésped es de alto valor. Por eso, entre planificar un lote y aplicarlo, el ciclo (`ciclo.ejecutar_ciclo`, el camino de `make accion` y de Dagster) pasa el plan por una guarda, `reverse_etl.validar_plan`, que lo juzga con sus propias reglas, también en simulado:

- el plan es de la acción y de la alerta que lo disparan, en la tabla de su `regla_pms` y con el nombre de lote del disparo;
- cada fila escribe exactamente las columnas de `COLUMNAS_PLAN`, con las claves y los tipos de `CLAVES_PLAN`, el `set_by` del lote y el instante del reloj del PMS;
- en `rate_restriction`: el valor y el parámetro de la `regla_pms`, desde hoy y sin fecha de fin ni plan de tarifa, en un hotel del ámbito del disparo que no sea de control con su evaluación abierta, y en un canal OTA;
- en `guest_flag`: el valor de la `regla_pms`, para un candidato del almacén de alto valor, del grupo de tratamiento y que aún no sea VIP;
- ninguna clave repetida ni ya vigente (o ya marcada) en el PMS, y no más de `ACCION_MAX_FILAS` filas.

Si algo falla, el lote no se escribe: queda `saltada`, con una línea por regla incumplida (sin hoteles, huéspedes ni cifras), y `make accion` sale con 1.

La guarda protege los hoteles de control, no los pilotos de otra evaluación abierta: escribir en uno de ellos es un solape, que en la edición completa `make impacto` registra (lo escrito cuenta como tratamiento, `tratamientos_escritos`); con la API del profesor, lo escrito en tu PMS de prácticas no cuenta.

### El disparo de ejercicio

```bash
make accion-ejercicio              # simulado: el lote de ejercicio que escribiría
make accion-ejercicio ESCRIBIR=1   # lo escribe en tu PMS de prácticas
```

Para practicar el reverse ETL sin depender de que salte ninguna regla, `make accion-ejercicio` fuerza un disparo de A1 sobre toda la cadena en el mes de hoy del reloj, sin leer ningún KPI (los hoteles de control con su evaluación abierta siguen protegidos). Se planifica, pasa la guarda y se aplica como cualquier lote, con el lote `EJERCICIO-CADENA-<mes>`, y se revierte igual (`make revertir LOTE=EJERCICIO-… ESCRIBIR=1`). Solo escribe en tu PMS de prácticas (apartado 4): con `ORIGEN_PMS=pms` o contra otra base se niega sin conectar. No es una alerta: no va a `meta.alerta`, `make accion-estado` lo rotula «(ejercicio)» y nunca cuenta como tratamiento en `make impacto` ni sale en el panel.

Lo escrito llega al almacén con la siguiente carga (`make pipeline`): las reglas en `staging.stg_pms__restricciones_tarifa` y las marcas en `stg_pms__marcas_huesped` y `marts_marketing.mkt_marca_huesped`.

## 4. Con la API del profesor

Si cargas el PMS desde la API de cambios del profesor (`ORIGEN_PMS=api`, ver `platform/el/README.md`), no tienes un PMS propio donde escribir: la API es de **solo lectura**. El reverse ETL escribe entonces en tu **PMS de prácticas**: una base aparte (`pms_practicas`) del servidor `pms-db` de tu copia, con solo lo que lee y escribe (hoteles, canales, reglas comerciales y marcas de huésped, sin ningún dato de huéspedes), el mismo rol `pms_reverse` y la misma seguridad a nivel de fila que el PMS completo.

```
make pipeline              # tu almacén, con la copia del PMS en raw_pms
make pms-practicas         # crea tu PMS de prácticas desde esa copia: «PMS de prácticas listo»
make accion                # simulado: qué escribiría en tu PMS de prácticas
make accion ESCRIBIR=1     # lo escribe
make accion-ejercicio      # el disparo de ejercicio (apartado 3), solo en tu PMS de prácticas
make psql-pms-practicas    # consola SQL de tu PMS de prácticas
```

- **De dónde sale.** De la copia del PMS que ya está en tu almacén (`raw_pms`), nunca de la API ni del simulador. Su reloj (`sim.reloj.corte`) es el corte de tu última carga (`meta.carga`). Si después cargas datos más recientes, `make accion` avisa: «tu PMS de prácticas es del …: rehazlo con make pms-practicas».
- **Lo escrito no vuelve.** La carga lee la API del profesor, no tu PMS de prácticas: lo que escribes ahí no llega a `raw_pms` ni a `staging` con la siguiente carga, y **no cuenta como tratamiento en `make impacto`** (la medida es la misma para toda la clase). Sí queda en `meta.accion_pms` y en `meta.alerta`, y `make accion-estado` y `make revertir LOTE=… ESCRIBIR=1` funcionan igual que con el PMS completo.
- **Lo que no es tuyo.** Las filas que el almacén del profesor escribió en su PMS llegan como `profesor:almacen:…`: `pms_reverse` solo puede tocar filas `almacen:…`, así que no puedes cerrarlas ni borrarlas.
- **Rehacerlo.** `make pms-practicas` otra vez rehace la base desde la copia y cambia su época, como una resiembra: los lotes escritos en la anterior ya no existen y se cierran con `make revertir LOTE=… ESCRIBIR=1 OLVIDAR=1`.
- **Nunca el PMS real.** El nombre (`PMS_PRACTICAS_DB` en `.env`, por omisión `pms_practicas`) debe ser `pms_practicas` o `pms_practicas_<sufijo>` (minúsculas y cifras) y distinto de `PMS_DB`. Solo se rehace una base que lleve la marca de PMS de prácticas: si existe otra con ese nombre, la orden dice «… no es un PMS de prácticas: no la toco» y no hace nada. Con `ORIGEN_PMS=pms` (tienes un PMS local) se niega salvo `FORZAR=1`, y aun así nunca toca `PMS_DB`. `PMS_REVERSE_DB` no va en `.env`: solo lo fija la receta de `make pms-practicas` para dar el rol en esa base.

Códigos de salida de `make accion` (make dirá «Error N»):

- **3**: el reverse ETL no está disponible. Las alertas se registran igualmente y sus acciones quedan `saltada` con este mensaje:

  ```
  Tu PMS de prácticas no existe: make -C platform pms-practicas (tras make pipeline).
  ```

  `make revertir` termina también con 3 sin PMS de prácticas.
- **1**: algún lote se saltó porque su plan no se puede usar (la pieza del laboratorio no está disponible o la guarda del plan lo rechaza), o `ORIGEN_PMS` o `PMS_PRACTICAS_DB` no son válidos, o un error de la base que no es un bloqueo (por ejemplo, un PMS sin `sim.reloj` con `ORIGEN_PMS=pms`): el lote queda `saltada` con una línea que dice qué hacer.
- **0**: lo demás (también un lote saltado por el tope de filas o por un PMS ocupado, que el ciclo siguiente reintenta).

`make alertas` y `make impacto` funcionan igual con los dos orígenes.

## 5. El simulador no reacciona a tus acciones

El simulador **nunca lee** lo que escribe el reverse ETL. La historia simulada (hasta `SIM_END`) ya incluye las acciones A1–A7 del caso, con sus fechas de `atlantida.yml`: lo que hicieron, o no hicieron, ya está en los datos. Lo que tú escribes en el PMS es el **registro de la decisión**, que las cargas y dbt llevan al almacén. Compruébalo tras `make pipeline` con `make psql-dwh`:

```sql
-- tus reglas (las del simulador llevan otro fijada_por), de la más reciente a la más antigua
select hotel_id, canal_id, regla, parametro, fecha_desde, fecha_hasta, fijada_por, fijada_en
from staging.stg_pms__restricciones_tarifa
where fijada_por like 'almacen:%'
order by fijada_en desc
limit 10;
```

Las marcas de huésped, igual en `marts_marketing.mkt_marca_huesped` (`where marcada_por like 'almacen:%'`).

**Aviso para el laboratorio de impacto.** Si mides el impacto de una acción que has escrito tú, el efecto será nulo, porque el simulador no la aplica. El impacto que tiene sentido medir es el de las acciones A1–A7 del caso, que es lo que hace `make impacto`.

**AL2 cada mes.** AL2 se evalúa cada mes. Cada vez que salta crea un lote nuevo de A7 con los huéspedes de alto valor que aún no están marcados; los ya marcados se omiten. Es una decisión de negocio documentada, no un error: A7 se actualiza cada mes.

## 6. Medir el impacto

```bash
make impacto     # evalúa todas las acciones de atlantida.yml y publica en meta.accion_evaluacion
```

Cada acción de `atlantida.yml` declara su KPI de éxito, sus guardarraíles, su ventana y su método de evaluación. `make impacto` los aplica todos y deja una fila por acción y criterio en `meta.accion_evaluacion`: el efecto estimado, el placebo, el error placebo, si cumple la meta, si es concluyente y un diagnóstico (`diagnostico`, en JSON). Si un criterio no se puede evaluar, la fila lo dice (`estado = no_evaluable`) con su motivo. La vista `meta.accion_evaluacion_panel` presenta cada fila para leerla sin el código: las ventanas comparadas (`ventana` y `ventana_antes`), los grupos, el efecto con la unidad de su comparación (`efecto_texto`: puntos porcentuales, %, días, puntos o €), la tendencia previa (`tendencia_previa`), el error placebo y el número de placebos, la meta, por qué no hay conclusión (`sin_conclusion`) y las acciones que pueden mezclarse con el efecto (`solapes`). Es la fuente del panel «Acciones e impacto».

### Cómo leer las tablas del panel

El panel «Acciones e impacto» tiene dos tablas sobre esa vista, con una fila por acción y KPI:

- **«Impacto de las acciones»**: el papel del KPI (criterio de éxito o guardarraíl), el método, el **efecto** con su unidad, la **meta** con su sentido (≥ o ≤), si **cumple** la meta, si es **concluyente** y, si no hay conclusión, **por qué** (el motivo de que no se pudiera evaluar o `sin_conclusion`; «—» si la hay).
- **«Cómo se midió el impacto»**: la **ventana** evaluada y la del año anterior con la que se compara, los **grupos** (hoteles piloto y de control, o tamaños de los grupos de huéspedes), la **tendencia previa** (con grupos de hoteles, el mismo estimador entre los dos años anteriores; con grupos de huéspedes, A3 y A7, la comprobación previa: la misma diferencia entre los mismos grupos un año antes), el **error placebo** y el **número de placebos** con que se estimó, los **solapes** (acciones que pueden mezclarse con el efecto) y los **avisos** del método.

Para leer una fila:

1. **Unidad.** El efecto, la meta, la tendencia previa y el error placebo van en la unidad de la comparación del criterio: puntos porcentuales (p. p.) si la meta es una diferencia de proporciones, % si es una variación relativa, días, puntos o €. Compara cifras de la misma fila, nunca de filas distintas.
2. **¿Cumple?** Compara el efecto con la meta. Un criterio de umbral (un nivel, no una variación) no tiene ventana del año anterior ni tendencia previa.
3. **¿Es creíble?** «Concluyente: sí» exige que el efecto supere el doble de la tendencia previa y el doble del error placebo (apartado siguiente). «No» quiere decir que el efecto no se distingue de lo que sale donde no hubo acción. Vacío quiere decir que no se puede decidir, y la columna «Por qué no hay conclusión» lo explica (pocos placebos, muestra insuficiente, error nulo…).
4. **¿Qué más pudo influir?** Mira los solapes y los avisos antes de atribuir el efecto a la acción.

«Cumple» y «concluyente» son independientes: un criterio puede cumplir su meta sin que el resultado sea concluyente, y al revés. Las tablas no dicen si la acción funcionó: eso es tu análisis.

### Los tres métodos

- **Antes y después.** Compara la ventana de la acción con **la misma ventana un año antes**, en los mismos hoteles. Se usa el mismo tramo del calendario para no confundir el efecto con la estacionalidad: en hostelería, comparar un verano con la primavera anterior medirá sobre todo la temporada. Aun así, todo lo demás que cambió en un año (el mercado, la competencia, otras acciones) se atribuye a la acción. Es el método más débil.
- **Grupo de control.** Compara a quienes recibieron la acción con un grupo de control parecido que no la recibió, en el mismo periodo. Si el grupo se eligió al azar, la diferencia se puede atribuir a la acción.
- **Diferencias en diferencias.** Combina los dos anteriores: a la variación antes y después de los hoteles piloto le resta la de los hoteles de control. Así descuenta lo que habría cambiado igualmente. Funciona si, sin la acción, los dos grupos habrían evolucionado en paralelo; por eso se comprueban las tendencias previas.

### Placebo y conclusión

- Un **placebo** aplica el mismo estimador donde no hubo ninguna acción: en otros hoteles o en fechas anteriores. Si el placebo sale tan grande como el efecto, el «efecto» puede ser ruido. Con los placebos se calcula también el **error placebo**.
- Un resultado es **concluyente** si el efecto supera el doble de las tendencias previas y del error placebo. Es una regla práctica, no una prueba de significación. Si no hay placebos suficientes, la muestra es pequeña o el error es nulo, queda vacío (ni sí ni no) y el diagnóstico dice por qué.

### Lo que puede engañar

- **Acciones simultáneas.** Varias acciones del caso coinciden en parte en el tiempo y en los hoteles, así que sus efectos pueden **contaminarse**: lo que mide una puede ser en parte de otra. El diagnóstico separa las acciones que coinciden con la ventana y además tratan a los hoteles comparados y pueden mover ese KPI (`diagnostico.solapes`: su efecto puede mezclarse con el evaluado) de las que solo coinciden en el tiempo (`diagnostico.solapes_en_el_tiempo`: otro ámbito u otros KPI). Es la misma regla que descarta celdas placebo.
- **Grupos que no se eligen al azar.** Cuando quien recibe la acción decide entrar, o la elige el propio dato que se quiere mejorar, los grupos pueden diferir antes de cualquier acción, o un valor extremo puede volver hacia su nivel habitual sin que se haga nada (**sesgo de selección**, **regresión a la media**). La plataforma publica aparte la comprobación previa (los mismos grupos antes de la acción), las tendencias previas y la distribución placebo. Decidir si una acción del caso está en esa situación, y qué hacer con esas cifras, es parte del análisis.
- **Goodhart.** «Cuando una medida se convierte en objetivo, deja de ser una buena medida». Si el equipo pasa a trabajar para que no salte la alerta (por ejemplo, rechazando reservas OTA para bajar la cancelación), el KPI mejora sin que mejore el negocio. Por eso cada acción lleva **guardarraíles**, KPI que no deben empeorar, y la evaluación los mide también.

### Cómo se calcula

Esta sección es la referencia del método. `atlantida_accion.publicar.evaluar_todo` mide cada acción de `atlantida.yml` (KPI de éxito y guardarraíles) con su método declarado, leyendo el almacén como `bi_reader`; `publicar` deja el resultado en `meta.accion_evaluacion` (rol `loader`, bajo el cerrojo del almacén). Nada se guarda en ficheros: se recalcula en cada ejecución. Grupos, ventanas y hoteles piloto salen siempre de `atlantida.yml` (o de los datos, cuando la acción define un criterio público para elegirlos).

Con grupos de hoteles (`impacto.py`):

- **Antes/después** compara la ventana evaluada con las mismas fechas del año anterior; **diferencias en diferencias** resta además la variación de los hoteles de control.
- **Tendencias previas** (columna `placebo` de la tabla; `tendencia_previa` en la vista del panel; con grupos de huéspedes esa columna guarda la comprobación previa, abajo): el mismo estimador, con los mismos grupos, entre los dos años anteriores. Si ya se separaban sin acción, la comparación no es creíble (`diagnostico.tendencias_previas.paralelas`).
- **Distribución placebo** (`diagnostico.placebos`): el mismo estimador donde no hubo ninguna acción. Usa grupos del mismo tamaño formados por hoteles sin acción en la fecha real, y todos los grupos posibles en fechas ficticias (cada cuatro semanas). Se descarta cualquier celda (hoteles × ventana) en la que actúe una acción de `atlantida.yml` que pueda mover el KPI evaluado, no solo la evaluada. Qué KPI puede mover cada acción sale de `atlantida.yml` (`impacto.kpis_relacionados`): su KPI de éxito, sus guardarraíles, los criterios de los objetivos a los que sirve y todo KPI que se calcula con alguna de las mismas métricas base que uno de esos (si una acción puede mover el ADR, también el RevPAR o el RGI, que comparten el ingreso de habitaciones). Solo no cuentan las cifras que publica el compset. Ante la duda se descarta la celda: un placebo de menos deja los de otras fechas, pero una celda contaminada sesga el error placebo. Las acciones sobre huéspedes (A3, A7) tratan a toda la cadena, pero solo descartan celdas de los KPI que pueden mover: no vacían, por ejemplo, el calendario de placebos de la cancelación OTA. También se descartan las celdas con menos de 50 unidades de muestra: reservas, reseñas o huéspedes. La raíz del error cuadrático medio de esa distribución es el **error placebo** (`error_placebo`). Es más honesto que un error de muestreo, porque incluye las diferencias persistentes entre hoteles. En diferencias en diferencias, cada partición y su complementaria dan valores opuestos, así que la media de la distribución no es un diagnóstico.
- **Ponderación.** Los KPI de grupo son cocientes de sumas, así que el estimador pondera cada hotel por su volumen, como la definición del KPI. No da a cada hotel el mismo peso.
- **Concluyente** si el efecto supera el doble de las tendencias previas y del error placebo. Es una regla práctica, no una prueba de significación. Queda **vacío** (ni sí ni no) en estos casos, y el motivo queda en `diagnostico.sin_conclusion`:
  - hay menos de 20 placebos (con menos, la propia estimación del error es demasiado inestable para la regla del doble);
  - el error es nulo;
  - la muestra es insuficiente.
- **Con seis hoteles, la inferencia es frágil.** Los placebos combinan los mismos hoteles y ventanas que se solapan, así que no son independientes. Cada fila lo avisa (`diagnostico.avisos`) y enumera las acciones que coinciden con la ventana evaluada o con la del año anterior: las que pueden mezclarse con el efecto (`diagnostico.solapes`) y las que solo coinciden en el tiempo (`diagnostico.solapes_en_el_tiempo`).

Con grupos de huéspedes (`impacto_huespedes.py`):

- **Fidelización (retorno).** Ambos grupos usan la regla pública del programa:
  - **Base:** huéspedes identificables cuya primera fecha de elegibilidad cae en la ventana. La elegibilidad es el día 1 de un mes, con una estancia terminada en los dos años anteriores.
  - **Referencia:** esa fecha de elegibilidad, para los dos grupos, también para quien entra el día del lanzamiento.
  - **Tratamiento:** quien se da de alta entonces. **Control:** quien nunca se da de alta.
  - **Retorno:** solo cuenta una llegada posterior a la referencia, así que la estancia que hace elegible nunca cuenta.

  El alta es voluntaria (depende de aceptar las comunicaciones), así que los grupos no se forman al azar. La **comprobación previa** aplica las mismas definiciones con el lanzamiento y la ventana un año antes, con los grupos de la decisión real, y mide su retorno antes del programa. Es una prueba de falsación sobre otra población (quienes ya eran huéspedes entonces). Se publica aparte del efecto, en la columna `placebo` (la «tendencia previa» del panel), y entra en la regla de «concluyente»: sin ella, el resultado no se declara concluyente. Interpretarla es parte de tu análisis.
- **Marca VIP (NPS).** Los grupos salen de la selección pública de `atlantida.yml`: percentil de valor en los meses previos al inicio, fracción de control y un hash del golden record con la sal secreta del almacén (`marts_marketing.mkt_grupo_a7`, el mismo grupo que usa el reverse ETL): reproducible en el almacén, pero quien solo conoce el id de un huésped no puede saber si es de control. Cambiar la sal (`DWH_SEUDONIMO_SAL`) reparte de nuevo los grupos de A7, como cambia los seudónimos: las marcas VIP que el reverse ETL ya escribió con la sal anterior quedan repartidas entre los grupos nuevos (lo verás en `ya_vip` y en el cumplimiento). Tras cambiarla, revierte los lotes de A7 (`make revertir LOTE=…`) o vuelve a sembrar. Se excluye a los huéspedes que ya eran VIP antes del inicio.
  - Se compara por **intención de tratar**.
  - Que un huésped esté en el grupo de tratamiento no garantiza que tenga la marca, ni estar en el de control que no la tenga: `diagnostico.cumplimiento` cuenta, por grupo, cuántos tienen de verdad una marca VIP en la ventana y cuántas puso el almacén. Interpretarlo es parte del análisis.
  - La comprobación previa es la diferencia entre los mismos grupos un año antes (columna `placebo`, «tendencia previa» en el panel). Los placebos son esa diferencia en ventanas anteriores sin ninguna acción que pueda mover el KPI (la misma regla que con hoteles).
- **Muestra mínima:** 50 unidades de la muestra del resultado en cada grupo y celda (respuestas de recomendación para el NPS, huéspedes de la base para el retorno). Por debajo, no se evalúa.

## 7. Dagster

El ciclo también corre en Dagster (`platform/orchestration/README.md`):

- El job **`accion_pms`** hace lo mismo que `make accion`: evalúa las alertas, las registra y aplica su acción. Lanzado a mano (desde el Launchpad) simula, salvo que pongas `escribir: true` en su configuración; ignora `ACCION_ESCRIBIR_EN_PMS`.
- El sensor **`alertas_kpi`** pide `accion_pms` cada vez que `pipeline_diario` o `cierre_mensual` terminan bien. Es el único que lee `ACCION_ESCRIBIR_EN_PMS`: con `1` en `platform/.env`, sus corridas escriben en el PMS; si no, simulan. Dagster recibe esa variable (y `ACCION_MAX_FILAS`) al crear su contenedor: si la cambias en `.env`, ejecuta `make -C platform up` para que la vea. Arranca parado:

  ```bash
  make orquestar-activar QUE=alertas    # activa el sensor de alertas
  make orquestar-parar QUE=alertas      # lo detiene (lo demás sigue igual)
  ```

- El *asset* **`meta/accion_evaluacion`** (grupo `accion`) mide el impacto. Está en el job `cierre_mensual`, porque el impacto se mide sobre meses cerrados.
- Un lote por encima de `ACCION_MAX_FILAS` (o un PMS que no responde a tiempo) **no para el ciclo**: ese lote se salta, queda en `meta.alerta` con estado `saltada` y su motivo, y el resto sigue. En el ciclo siguiente se vuelve a intentar. Un error de conexión con el almacén sí detiene la corrida.

En CI, `scripts/sensor_alertas.sh` prueba el sensor en un Dagster de verdad: activa el sensor, lanza `pipeline_diario` y comprueba que aparecen alertas nuevas con su acción simulada y que no se escribe nada en el PMS. Solo actúa con `SMOKE_DAGSTER=1`. Al salir detiene el sensor de alertas, y solo si no estaba activo antes. La prueba de humo `make smoke` comprueba además, con `SMOKE_ACCION=1` (tras `make accion ESCRIBIR=1`, `make pipeline` y `make impacto`), que la acción llegó al PMS y al almacén y que el impacto está evaluado. Nunca escribe en el PMS.

Con `alertas_propias.yml` que no vale, el job `accion_pms` lo avisa y evalúa solo las reglas de `atlantida.yml`; con una pieza del laboratorio L11 sin completar o rota (apartado 9), su lote queda `saltada` y sus filas de impacto, `no_evaluable`, con el motivo, y la corrida sigue.

## 8. Simplificaciones

- **Una sola elasticidad.** El *what-if* de Dash (`platform/viz/README.md`) usa como elasticidad precio-ocupación un único valor supuesto para toda la cadena.
- **El retorno de A3** se mide con un seguimiento fijo tras una estancia de referencia: la fecha en que el huésped se vuelve elegible. Así, quien se da de alta y quien no tienen el mismo tiempo para volver.
- **Una regla de decisión simple.** «Concluyente» es una regla práctica del doble del error placebo, no una prueba estadística formal. Con seis hoteles, la inferencia es frágil (ver arriba).

## 9. Las piezas del laboratorio L11

Tres piezas del ciclo viven en módulos propios de `src/atlantida_accion/`, y el laboratorio L11 las construye:

| Pieza | Módulo | Qué hace | Quién la usa |
|---|---|---|---|
| `alerta` | `fatiga.py` | `historial` (una regla en cada mes cerrado de cada ámbito) y `fatiga` (cuántas veces salta y su aviso, con `MAX_PROPORCION`) | `make alertas-historial` |
| `accion` | `plan.py` | `planificar`: las filas que la acción de un disparo escribiría en el PMS | `make accion`, `make accion-ejercicio` y el job `accion_pms` |
| `impacto` | `contraste.py` | `estimar` (antes y después, diferencias en diferencias), `limpia` (celdas placebo) y `solapes` (acciones que coinciden con la comparación) | `make impacto` y el *asset* `meta/accion_evaluacion` |

Lo demás es de la referencia y no cambia: evaluar y registrar las alertas, la auditoría, escribir y revertir, la guarda del plan (apartado 3), los grupos, las ventanas, los placebos, las tendencias previas y la regla de «concluyente».

`piezas.py` carga cada pieza solo cuando se usa: ningún módulo de la referencia la importa al cargarse. Una pieza sin completar, rota o que no importa (un error de sintaxis, por ejemplo) nunca tumba `make up`, `make pipeline`, `make smoke`, `make alertas`, `make accion-estado`, `make revertir` ni Dagster. Lo que la usa lo dice en una línea, «La pieza <pieza> del laboratorio L11 está sin completar (…): make -C platform l11-comprobar PIEZA=<pieza>», sin traza:

- `make accion` salta cada lote con ese motivo y sale con 1;
- `make impacto` publica las filas de cada acción como `no_evaluable` con ese motivo y sale con 1;
- `make alertas-historial` sale con 1;
- en Dagster, el lote queda `saltada` o la fila `no_evaluable`, y la corrida sigue.
