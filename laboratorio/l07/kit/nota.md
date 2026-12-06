# Nota de capa semántica, lakehouse y Data Vault: <tu proyecto>

Una página. Sustituye cada `<…>`; `nota_ejemplo.md` tiene una resuelta de otro dominio.

## Capa semántica

| KPI | Métrica | Tipo | Cómo se calcula | Por qué ese tipo |
|---|---|---|---|---|
| <el KPI de tu documento> | `<metrica>` | <simple, ratio o derived> | <medidas y fórmula> | <qué se suma y qué se divide> |

- *Time spine*: <qué modelo y qué días cubre>.
- <Qué pregunta has respondido con `make consultar` y qué te ha dicho.>

## Lakehouse

- Esquemas exportados: <cuáles>; columnas que salen como texto: <cuáles, o ninguna>.
- Consultas comparadas: <cuáles y qué responde cada una>.
- <Qué ganas y qué pierdes con DuckDB frente a PostgreSQL en tu proyecto.>

## Data Vault

- Proceso: <cuál y por qué ese>.
- Modelos: <hubs, links y satélites, con sus claves de negocio>.
- Columna de carga: <cuál y de dónde sale>.
- Prueba de cuadre: <qué comprueba>; `make vault`: <qué dijo>.

## Decisiones y limitaciones

- <Lo que el comprobador no ve: una métrica que responde pero mide otra cosa, una consulta que
  coincide por casualidad, un satélite que no guarda el atributo que importa…>
