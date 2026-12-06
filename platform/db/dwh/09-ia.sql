-- Salidas del módulo de IA (capítulo 17). Las escribe ml_writer (atlantida-ia y Dagster) con COPY
-- dentro de una transacción (sin tablas temporales: ml_writer no tiene TEMP); las leen
-- transformer (dbt) y bi_reader (paneles). ml nunca guarda el texto de una reseña: solo su
-- huella (md5), para saber si una clasificación corresponde al texto actual. Lo que lee dbt (las
-- columnas añadidas a ml.resena_aspecto, ml.prevision_ocupacion, ml.anomalia_kpi y
-- meta.modelo_ia) se crea en 04-ml.sql, con el almacén.

create table if not exists ml.resena_sentimiento (
  review_id              bigint not null,
  modelo                 text not null,
  version_modelo         text not null,
  huella_texto           text not null,
  sentimiento            smallint not null check (sentimiento in (-1, 0, 1)),
  confianza              real,
  recomendacion_imputada smallint check (recomendacion_imputada between 0 and 10),
  pii_redactada          smallint not null default 0,
  procesado_en           timestamptz not null default now(),
  primary key (review_id, modelo)
);
comment on table ml.resena_sentimiento is
  'Tono general de cada reseña según un modelo (registro de lo ya clasificado) y la recomendación imputada a las reseñas sin ella (nunca entra en el NPS oficial).';

create table if not exists ml.segmento_huesped (
  huesped_golden_id bigint not null,
  modelo            text not null,
  segmento          smallint not null,
  distancia         real,
  procesado_en      timestamptz not null default now(),
  primary key (huesped_golden_id, modelo)
);
create table if not exists ml.segmento_perfil (
  modelo       text not null,
  segmento     smallint not null,
  nombre       text not null,
  huespedes    integer not null,
  perfil       jsonb not null,
  procesado_en timestamptz not null default now(),
  primary key (modelo, segmento)
);
comment on table ml.segmento_huesped is 'Segmento de comportamiento de cada huésped del golden record (k-medias, sin atributos protegidos).';

create table if not exists ml.texto_sql_resultado (
  pregunta_id       text not null,
  modelo            text not null,
  conjunto          text not null,
  correcta          boolean not null,
  consulta_esperada jsonb,
  consulta_obtenida jsonb,
  error             text,
  segundos          real,
  procesado_en      timestamptz not null default now(),
  primary key (pregunta_id, modelo)
);

create table if not exists ml.evaluacion_modelo (
  tarea        text not null,
  modelo       text not null,
  conjunto     text not null,
  corte        text not null,
  metrica      text not null,
  valor        double precision not null,
  n            integer not null,
  procesado_en timestamptz not null default now(),
  primary key (tarea, modelo, conjunto, corte, metrica)
);
comment on table ml.evaluacion_modelo is 'Métricas de evaluación de cada modelo de IA por tarea, conjunto y corte (total, informal, formal…).';
-- Versión del modelo que dio cada métrica (la de su ficha en meta.modelo_ia); '' en las filas
-- publicadas antes de existir la columna.
alter table ml.evaluacion_modelo add column if not exists version_modelo text not null default '';
comment on column ml.evaluacion_modelo.version_modelo is 'Versión del modelo evaluado (la de su ficha en meta.modelo_ia al publicar).';

grant usage on schema staging to ml_writer;
grant usage on schema meta to ml_writer;
grant select, insert, update, delete on ml.resena_aspecto, ml.resena_sentimiento,
  ml.prevision_ocupacion, ml.anomalia_kpi, ml.segmento_huesped, ml.segmento_perfil,
  ml.texto_sql_resultado, ml.evaluacion_modelo, meta.modelo_ia to ml_writer;
grant select on ml.resena_aspecto, ml.resena_sentimiento, ml.prevision_ocupacion, ml.anomalia_kpi,
  ml.segmento_huesped, ml.segmento_perfil, ml.texto_sql_resultado, ml.evaluacion_modelo,
  meta.modelo_ia to transformer, bi_reader;

-- Defensa en profundidad para bi_reader (paneles, lakehouse y texto a SQL de la IA): sesiones de
-- solo lectura y 60 s como máximo por sentencia, fijados en el servidor (no dependen de que el
-- cliente pase PGOPTIONS). La garantía principal siguen siendo los privilegios: bi_reader no
-- puede escribir en ningún esquema ni crear tablas temporales. Una sesión puede cambiarlos con
-- SET (no son un límite contra un usuario malicioso, sino contra un descuido). Idempotente.
alter role bi_reader set default_transaction_read_only = on;
alter role bi_reader set statement_timeout = '60s';
