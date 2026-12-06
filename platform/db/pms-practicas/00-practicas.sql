-- PMS de prácticas del laboratorio L11 (capítulos 13 y 20): una base aparte del servidor pms-db
-- con solo lo que el reverse ETL lee y escribe. La crea make pms-practicas (atlantida-accion
-- pms-practicas) como propietario, en una sola transacción, y la llena desde la copia del PMS que
-- ya está en tu almacén (raw_pms); el rol pms_reverse y su seguridad a nivel de fila los pone
-- después db/pms-reverse/rol_reverse.sh, el mismo guion que en el PMS completo.
--
-- Las columnas, los tipos, las claves y las comprobaciones son las del PMS (las fija la prueba
-- test_pms_practicas_ddl_igual_que_el_pms). No hay huéspedes: guest_flag guarda solo el guest_id
-- de cada marca, sin ningún dato personal. Ninguna sentencia de este fichero puede crear ni borrar
-- bases: se ejecuta dentro de una transacción.

create schema if not exists sim;
create schema if not exists practicas;

-- Marca de la base: solo se rehace (make pms-practicas otra vez) una base que la lleve.
create table practicas.marca (
    epoca text primary key check (epoca like 'practicas:%'),
    creada_en timestamptz not null default now()
);

-- Reloj del PMS de prácticas: el corte de tu última carga (meta.carga) y la época, con el prefijo
-- «practicas:», que el reverse ETL comprueba antes de escribir.
create table sim.reloj (
    id smallint not null default 1 check (id = 1),
    corte timestamptz not null,
    sembrado_en text not null,
    constraint reloj_pkey primary key (id)
);

create table public.hotel (
    hotel_id bigint not null,
    code text not null,
    constraint pk_hotel primary key (hotel_id),
    constraint uq_hotel_code unique (code)
);

create table public.channel (
    channel_id bigint not null,
    channel_type text not null,
    constraint pk_channel primary key (channel_id),
    constraint ck_channel_channel_type
        check (channel_type = any (array['direct', 'ota', 'tour_operator', 'agency']))
);

create table public.guest_flag (
    guest_id bigint not null,
    flag text not null,
    reason text not null,
    set_at timestamptz not null,
    set_by text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint pk_guest_flag primary key (guest_id, flag),
    constraint ck_guest_flag_flag check (flag = 'vip')
);

create table public.rate_restriction (
    hotel_id bigint not null,
    channel_id bigint not null,
    rate_plan_id bigint,
    from_date date not null,
    to_date date,
    rule text not null,
    parametro integer not null,
    set_at timestamptz not null,
    set_by text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint uq_rate_restriction_clave
        unique nulls not distinct (hotel_id, channel_id, rate_plan_id, from_date, rule),
    constraint ck_rate_restriction_rule
        check (rule = any (array['deposito_obligatorio', 'estancia_minima'])),
    constraint fk_rate_restriction_hotel_id foreign key (hotel_id) references public.hotel (hotel_id),
    constraint fk_rate_restriction_channel_id
        foreign key (channel_id) references public.channel (channel_id)
);
