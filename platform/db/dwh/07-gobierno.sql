-- Gobierno del dato en la base de metadatos (capítulo 16): diccionario, versiones de los KPI y
-- propietario de cada capa. Los genera atlantida-orq gobierno a partir de atlantida.yml y del
-- manifest de dbt (no se editan a mano). Escribe loader (contrato C4: meta es suyo).
create table if not exists meta.diccionario (
  termino            text primary key,
  tipo               text not null check (tipo in ('medida_raw', 'metrica_base', 'kpi', 'tabla', 'columna')),
  nombre             text not null,
  descripcion        text,
  formula            text,
  unidad             text,
  propietario        text,
  custodio           text,
  origen             text not null,
  version_definicion text not null,
  actualizado_en     timestamptz not null default now()
);
create table if not exists meta.kpi_version (
  kpi_id             text not null,
  version_definicion text not null,
  huella             text not null,
  nombre             text not null,
  definicion         text not null,
  formula            text not null,
  unidad             text not null,
  sentido            text not null,
  propietario        text not null,
  latencia           text not null,
  vigente_desde      timestamptz not null default now(),
  vigente_hasta      timestamptz,
  primary key (kpi_id, vigente_desde)
);
create unique index if not exists kpi_version_una_vigente
  on meta.kpi_version (kpi_id) where vigente_hasta is null;
-- Una fila por (KPI, versión del documento): una versión nueva del documento con la definición
-- cambiada cierra la anterior; no puede haber dos filas del mismo KPI en la misma versión.
create unique index if not exists kpi_version_una_por_version
  on meta.kpi_version (kpi_id, version_definicion);
-- Los periodos en que un KPI estuvo retirado de atlantida.yml antes de volver con la misma
-- versión (se reabre su fila de kpi_version y su vigente_hasta se borra): aquí no se pierden.
create table if not exists meta.kpi_retiro (
  kpi_id             text not null,
  version_definicion text not null,
  retirado_desde     timestamptz not null,
  retirado_hasta     timestamptz not null,
  primary key (kpi_id, retirado_desde)
);
create table if not exists meta.propietario (
  esquema     text primary key,
  propietario text not null,
  custodio    text not null,
  descripcion text not null
);
comment on table meta.diccionario is 'Diccionario de datos: medidas, métricas, KPI, tablas y columnas documentadas.';
comment on table meta.kpi_version is 'Versiones de cada KPI: una fila nueva cuando cambia su definición en atlantida.yml.';
comment on table meta.propietario is 'Propietario (actor que responde del dato) y custodio de cada capa del DWH.';
grant select, insert, update, delete on meta.diccionario, meta.kpi_version, meta.propietario to loader;
grant select on meta.diccionario, meta.kpi_version, meta.propietario to transformer, bi_reader;
comment on table meta.kpi_retiro is 'Periodos en que un KPI estuvo retirado de atlantida.yml antes de volver con la misma versión.';
grant select, insert on meta.kpi_retiro to loader;
grant select on meta.kpi_retiro to transformer, bi_reader;
