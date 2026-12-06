# Nota de capa semántica, lakehouse y Data Vault de ejemplo: una red de huertos urbanos (dominio ficticio)

Un ejemplo de la forma de la nota, en un dominio que no es el tuyo: «Huerta Común», una red de
huertos urbanos con sus parcelas, sus socios, los riegos de cada parcela y las cosechas que se
pesan al recogerlas. Tu nota decide por tu proyecto: copiar esta, con otros nombres, no es una
nota tuya.

## Capa semántica

| KPI | Métrica | Tipo | Cómo se calcula | Por qué ese tipo |
|---|---|---|---|---|
| Riegos del periodo | `riegos` | simple | Suma de 1 por riego (`fct_riego`). | Es un recuento: se suma en cualquier agrupación. |
| Litros por riego | `litros_por_riego` | ratio | `litros` entre `riegos`. | Un cociente: primero se suman litros y riegos del periodo, y después se divide. La media de una columna «litros del riego» daría lo mismo aquí, pero no con «litros por metro cuadrado», que pesa igual una parcela de 10 m² que una de 200. |
| Kilos cosechados por parcela activa | `kilos_por_parcela` | derived | `kilos / parcelas_activas`, dos métricas simples. | Una fórmula de dos métricas de hechos distintos (`fct_cosecha` y `fct_riego`). |

- *Time spine*: `metricflow_time_spine`, del 1 de enero de 2019 (el primer riego) al 31 de
  diciembre de 2035.
- `make consultar METRICAS=litros_por_riego POR=mes` dice que en agosto se riega el doble de
  litros por riego que en abril: el turno de la tarde se alarga.

## Lakehouse

- Esquemas exportados: `marts`; ninguna columna sale como texto.
- Consultas comparadas: `litros_por_parcela_y_mes.sql` (litros por parcela y mes) y
  `kilos_por_socio.sql` (kilos cosechados por socio). Las dos, «iguales».
- DuckDB lee el año entero de riegos en una fracción de lo que tarda PostgreSQL, y el fichero
  cabe en un correo para la coordinación; a cambio, es una foto: no ve los riegos de hoy hasta el
  siguiente `make lakehouse`.

## Data Vault

- Proceso: los riegos, porque las parcelas cambian de socio dos veces al año y la coordinación
  quiere saber quién regaba cada parcela cuando se regó.
- Modelos: `hub_parcela` (por `codigo_parcela`), `hub_socio` (por `socio_id`),
  `lnk_parcela_socio` y `sat_parcela` (superficie y turno, con su historia).
- Columna de carga: `_loaded_at`, que el L4 no llevaba a *staging*: la añadimos al `select` de
  `stg_huerta__parcelas`.
- Prueba de cuadre: `assert_vault_parcelas_cuadra.sql`, los códigos de parcela de *staging* que
  no están en el *hub*. `make vault` dijo los mismos recuentos en las dos pasadas.

## Decisiones y limitaciones

- El comprobador no ve si `kilos_por_parcela` cuenta las parcelas en barbecho: responde a `mf
  query` igual. Lo miramos a mano contra la libreta de la coordinación.
- Una consulta que da «iguales» en los dos motores puede estar mal en los dos: comparar motores
  prueba la exportación, no la pregunta.
