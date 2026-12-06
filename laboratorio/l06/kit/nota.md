# Nota de calidad y gobierno: <tu proyecto>

Una página. Sustituye cada `<…>`; `nota_ejemplo.md` tiene una resuelta de otro dominio.

## Reglas

| Id | Regla | Dimensión | Prueba | Severidad | Por qué esa severidad |
|---|---|---|---|---|---|
| `<R1>` | <la regla, en una frase> | <una de las seis> | `<prueba>` | <error o warn> | <qué pasa si se incumple> |

<Qué reglas no has podido convertir en prueba (una conciliación con una fuente externa, algo que
solo sabe quien usa el dato) y quién las vigila.>

## Frescura

| Tabla | Avisa a | Error a | La carga tarda | Por qué |
|---|---|---|---|---|
| `<tabla>` | <warn_after> | <error_after> | <latencia> | <quién usa el dato y cuándo lo necesita> |

<Si tienes el kit del L5: ¿cabe el periodo de tu cron, más lo que tarda la carga, en error_after?>

## Contratos

- <Qué marts tienen contrato y qué cambio del SQL detendría `dbt build`.>

## Gobierno

| Capa | Propietario | Custodio |
|---|---|---|
| `raw` | <quién decide> | <quién lo mantiene> |

- Diccionario: <qué dice `meta.meta_diccionario` y de dónde sale>.

## Privacidad

- <Qué datos personales tiene tu contrato del L3, cómo salen de `raw` (seudónimo, generalizado o
  no salen) y qué no ve la comprobación.>

## Desarrollo y producción

- <Cómo pruebas un cambio en dev sin tocar prod, y qué dice `make dev-prod`.>

## Decisiones y limitaciones

- <lo que el comprobador no ve: una regla que acierta por casualidad, un dato personal
  transformado, una prueba que nadie mira cuando avisa…>
