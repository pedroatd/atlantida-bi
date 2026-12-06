# Nota de orquestación: <tu proyecto>

Una página. Sustituye cada `<…>`; `nota_ejemplo.md` tiene una resuelta de otro dominio.

## Grafo

- Assets de carga: <cuántos, uno por tabla del contrato del L3>; modelos de dbt: <cuántos, por
  capa>. <Tablas que cargas y aún no modelas, si las hay, y por qué.>
- Linaje: <de qué fuente de dbt a qué asset de carga; qué hace tu traductor con las claves y los
  grupos>.

## Cadencia

| Tabla | Latencia | Cron | Zona | Por qué |
|---|---|---|---|---|
| `<tabla>` | <latencia> | `<cron>` | <zona IANA> | <quién usa el dato y cuándo> |

<Si tus tablas tienen latencias distintas y una sola carga las trae todas, ¿cuál manda?>

## Job y planificación

- Job `<nombre>`: <qué selección y por qué cubre de raw a marts>.
- Planificación `<nombre>`: <cron y zona; qué pasa en el cambio de hora; arranca detenida o no>.

## Reintentos e idempotencia

- `retry_policy`: <cuántos reintentos, con qué espera y qué fallos arregla reintentar (y cuáles
  no)>.
- Idempotencia: <por qué dos ejecuciones dejan raw igual (la disposición de cada tabla del L3)>.

## Vigilancia

- <Sensor o frescura> sobre `<asset de marts>`: <por qué esa y no la otra; qué te avisa y
  cuándo>.

## Decisiones y limitaciones

- <lo que el comprobador no ve: un job que tarda más que su cadencia, una carga que falla de
  noche, los borrados del origen…>
