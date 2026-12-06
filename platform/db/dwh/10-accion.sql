-- Cierre del ciclo de BI (capítulos 2, 13 y 20): alertas emitidas, filas escritas en el PMS por
-- reverse ETL (auditoría y reversión) y evaluación del impacto de las acciones. Las escribe
-- loader (atlantida-accion y Dagster, bajo el cerrojo del almacén); las leen bi_reader (paneles)
-- y transformer. Idempotente.
create table if not exists meta.alerta (
  id           bigint generated always as identity primary key,
  alerta_id    text not null,
  kpi          text not null,
  ambito       text not null,
  periodo_id   text not null,
  valor        double precision,
  umbral       double precision,
  accion_id    text,
  destinatario text not null,
  emitida_en   timestamptz not null default now(),
  estado       text not null default 'nueva'
    check (estado in ('nueva', 'accion_simulada', 'accion_escrita', 'sin_accion', 'saltada', 'revertida')),
  detalle      text,
  unique (alerta_id, ambito, periodo_id)
);
comment on table meta.alerta is
  'Alertas emitidas (una por regla de atlantida.yml, ámbito y periodo): valor, umbral, destinatario y qué se hizo.';
-- Por qué saltó (referencia del año anterior, margen y muestra): detalle guarda qué se hizo.
alter table meta.alerta add column if not exists contexto text;
comment on column meta.alerta.contexto is
  'Con qué se comparó: referencia del mismo mes del año anterior, margen y muestra del mes y de la referencia.';

create table if not exists meta.accion_pms (
  id           bigint generated always as identity primary key,
  lote         text not null,
  alerta_ref   bigint references meta.alerta (id),
  accion_id    text not null,
  epoca        text not null,
  tabla        text not null check (tabla in ('guest_flag', 'rate_restriction')),
  clave        jsonb not null,
  operacion    text not null check (operacion in ('insert', 'cierre', 'borrado')),
  fila         jsonb not null,
  aplicacion   text not null,
  escrita_en   timestamptz not null default now(),
  revertida_en timestamptz,
  estado       text not null default 'aplicada'
);
-- Dos fases: la auditoría se escribe «pendiente» antes de tocar el PMS y pasa a «aplicada» (o
-- «fallida») según lo que haya de verdad en el PMS, que manda; «obsoleta», de otra siembra.
alter table meta.accion_pms add column if not exists estado text not null default 'aplicada';
do $$
begin
  if not exists (select from pg_constraint where conname = 'accion_pms_estado_check') then
    alter table meta.accion_pms add constraint accion_pms_estado_check
      check (estado in ('pendiente', 'aplicada', 'fallida', 'obsoleta'));
  end if;
end $$;
create index if not exists accion_pms_lote on meta.accion_pms (lote);
-- Una sola fila viva de auditoría por fila del PMS (volver a aplicar tras una caída no duplica).
create unique index if not exists accion_pms_viva on meta.accion_pms (lote, epoca, tabla, clave)
  where operacion = 'insert' and revertida_en is null and estado in ('pendiente', 'aplicada');
comment on table meta.accion_pms is
  'Auditoría del reverse ETL: cada fila insertada, cerrada o borrada en el PMS, con su lote, la época de la siembra y su estado (pendiente, aplicada, fallida, obsoleta).';

create table if not exists meta.accion_evaluacion (
  accion_id       text not null,
  kpi             text not null,
  papel           text not null check (papel in ('exito', 'guardarrail')),
  metodo          text not null,
  grupos          jsonb not null default '{}',
  antes_piloto    double precision,
  despues_piloto  double precision,
  antes_control   double precision,
  despues_control double precision,
  efecto          double precision,
  placebo         double precision,
  meta            double precision,
  cumple          boolean,
  concluyente     boolean,
  estado          text not null check (estado in ('evaluada', 'no_evaluable')),
  motivo          text,
  desde           date,
  hasta           date,
  evaluada_en     timestamptz not null default now(),
  primary key (accion_id, kpi, papel)
);
-- Error honesto (raíz del error cuadrático medio de la distribución placebo) y diagnóstico del
-- método: placebos, comprobación de tendencias previas, avisos y acciones solapadas.
alter table meta.accion_evaluacion add column if not exists error_placebo double precision;
alter table meta.accion_evaluacion add column if not exists diagnostico jsonb not null default '{}';
comment on table meta.accion_evaluacion is
  'Impacto de cada acción de atlantida.yml (KPI de éxito y guardarraíles) con el método declarado, placebo y si es concluyente.';
-- Presentación (atlantida_accion.publicar.presentacion): cifras con la unidad de la comparación,
-- ventanas comparadas y grupos en texto, para leer una fila sin el código.
alter table meta.accion_evaluacion add column if not exists unidad text;
alter table meta.accion_evaluacion add column if not exists efecto_texto text;
alter table meta.accion_evaluacion add column if not exists tendencia_previa_texto text;
alter table meta.accion_evaluacion add column if not exists error_placebo_texto text;
alter table meta.accion_evaluacion add column if not exists meta_texto text;
alter table meta.accion_evaluacion add column if not exists ventana text;
alter table meta.accion_evaluacion add column if not exists ventana_antes text;
alter table meta.accion_evaluacion add column if not exists grupos_texto text;
comment on column meta.accion_evaluacion.placebo is
  'Tendencias previas: el mismo estimador con los mismos grupos entre los dos años anteriores (no es el error placebo).';

grant select, insert, update, delete on meta.alerta, meta.accion_pms, meta.accion_evaluacion to loader;
grant usage on sequence meta.alerta_id_seq, meta.accion_pms_id_seq to loader;
grant select on meta.alerta, meta.accion_pms, meta.accion_evaluacion to transformer, bi_reader;

-- Vista para el panel de impacto: cada fila con lo que hace creíble (o no) la medición, con
-- nombres que dicen lo que son. «tendencia_previa» es la columna placebo de la tabla (el mismo
-- estimador entre los dos años anteriores); el error placebo y el número de placebos salen de
-- la distribución placebo; sin_conclusion dice por qué «concluyente» queda vacío; solapes, las
-- acciones que pueden mezclarse con el efecto (mismo ámbito y KPI), y solapes_en_el_tiempo, las
-- que solo coinciden en el tiempo.
create or replace view meta.accion_evaluacion_panel as
select
  e.accion_id,
  e.kpi,
  e.papel,
  e.metodo,
  e.estado,
  e.ventana,
  e.ventana_antes,
  e.grupos_texto as grupos,
  e.unidad,
  e.efecto,
  e.efecto_texto,
  e.placebo as tendencia_previa,
  e.tendencia_previa_texto,
  e.error_placebo,
  e.error_placebo_texto,
  (e.diagnostico -> 'placebos' ->> 'n')::integer as n_placebos,
  e.meta,
  e.meta_texto,
  e.cumple,
  e.concluyente,
  e.diagnostico ->> 'sin_conclusion' as sin_conclusion,
  e.motivo,
  array_to_string(array(select jsonb_array_elements_text(coalesce(e.diagnostico -> 'solapes', '[]'))), ', ') as solapes,
  array_to_string(array(select jsonb_array_elements_text(coalesce(e.diagnostico -> 'solapes_en_el_tiempo', '[]'))), ', ') as solapes_en_el_tiempo,
  array_to_string(array(select jsonb_array_elements_text(coalesce(e.diagnostico -> 'avisos', '[]'))), '; ') as avisos,
  e.evaluada_en
from meta.accion_evaluacion as e;
comment on view meta.accion_evaluacion_panel is
  'Impacto de las acciones para el panel: ventanas, grupos, efecto con su unidad, tendencia previa, error placebo, número de placebos, meta, motivo de que no haya conclusión y solapes.';
grant select on meta.accion_evaluacion_panel to transformer, bi_reader;
