# Nota de calidad y gobierno de ejemplo: una red de huertos urbanos (dominio ficticio)

Un ejemplo de la forma de la nota, en un dominio que no es el tuyo: «Huerta Común», una red de
huertos urbanos con sus parcelas, sus socios, los riegos de cada parcela y las cosechas que se
pesan al recogerlas. Tu nota decide por tu proyecto: copiar esta, con otros nombres, no es una
nota tuya.

## Reglas

| Id | Regla | Dimensión | Prueba | Severidad | Por qué esa severidad |
|---|---|---|---|---|---|
| R1 | Una cosecha no pesa más de lo que da su parcela en un año. | Validez | `assert_cosecha_dentro_del_rendimiento` | warn | Casi siempre es un error de la báscula o un cero de más; se corrige a mano en la reunión semanal y no debe parar el informe de riego. |
| R2 | No se riega una parcela que no tiene socio asignado. | Consistencia | `assert_riego_con_socio` | error | Un riego sin socio es agua que nadie paga: si pasa, el reparto del recibo de agua sale mal, y es mejor no publicarlo. |
| R3 | Cada parcela aparece una sola vez. | Unicidad | la genérica `unique` de `parcela_sk` | error | Una parcela repetida duplica sus riegos en todos los totales. |

La exactitud de los kilos solo se puede comprobar contra la libreta de la báscula: es una
conciliación mensual que hace la coordinación, fuera de dbt.

## Frescura

| Tabla | Avisa a | Error a | La carga tarda | Por qué |
|---|---|---|---|---|
| `parcela` | 2 días | 7 días | 10 minutos | Las parcelas cambian de socio dos veces al año. |
| `socio` | 2 días | 7 días | 10 minutos | Las altas se tramitan en la asamblea mensual. |
| `riego` | 25 horas | 30 horas | 30 minutos | El turno de riego de la mañana se decide con los riegos del día anterior. |
| `cosecha` | 2 días | 8 días | 30 minutos | Se pesa los sábados; el informe se mira el lunes. |

La carga es diaria, a las 5:15, y tarda media hora: justo antes de la siguiente, el riego más
reciente tiene 24 horas y media. Avisar a las 12 horas sería avisar todos los días sin que nada
fallara. `riego` avisa a las 25 horas (la carga de hoy no ha llegado) y es un error a las 30 (ya
no llega al turno de la mañana).

## Contratos

- `dim_parcela`, `dim_socio`, `fct_riego` y `fct_cosecha` tienen contrato forzado: si alguien
  cambia los litros a texto o quita una columna, `dbt build` se detiene antes de tocar la tabla
  que lee el panel de riego.

## Gobierno

| Capa | Propietario | Custodio |
|---|---|---|
| `raw` | coordinación de huertos | voluntariado de datos |
| `staging` | voluntariado de datos | voluntariado de datos |
| `marts` | coordinación de huertos | voluntariado de datos |

- `fct_cosecha` es de la comisión de cosecha, no de la coordinación: ella decide qué es un kilo
  «recogido» (con o sin hojas). Está así en `meta.propietario` del modelo y en la semilla.
- Diccionario: `meta.meta_diccionario` sale de las descripciones del YAML de los *marts*, así que
  dice lo mismo que la documentación de dbt y que los comentarios de la base (`persist_docs`).

## Privacidad

- El contrato marca como personales el nombre y el teléfono de cada socio. El nombre no sale de
  `raw`; el teléfono sale seudonimizado, para contar socios distintos sin verlo. La comprobación
  busca valores iguales a los de `raw`: un teléfono escrito con espacios no lo vería.

## Desarrollo y producción

- `make dev-prod` construye en `dev_staging`, `dev_marts` y `dev_meta` y deja `marts` como
  estaba. Un cambio de la regla R1 se prueba así antes de que lo vea la coordinación.

## Decisiones y limitaciones

- R2 se escribió tras un mes de recibos mal repartidos: hasta entonces nadie había dicho que un
  riego sin socio fuera un problema. Las reglas salen de quien usa el dato.
- Una prueba en warn que avisa cada semana deja de mirarse: si R1 avisa más de un mes seguido,
  la regla o la báscula están mal, y se revisa.
