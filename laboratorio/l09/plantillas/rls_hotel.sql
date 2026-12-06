-- Seguridad a nivel de fila en el almacén (laboratorio L9, ejercicio 3 del capítulo 16): cada
-- dirección de hotel, como rol de PostgreSQL, ve en el almacén lo mismo que Superset le deja ver.
-- Cópialo a platform/db/dwh/laboratorio/rls_hotel.sql (una subcarpeta: make migrar no lo aplica) y
-- completa cada «-- COMPLETA:» (borra la marca cuando lo hagas). Compruébalo con
--   make -C platform l9-comprobar PIEZA=rls
-- que lo aplica dos veces dentro de una transacción que siempre se revierte (BEGIN … ROLLBACK):
-- no queda nada en el almacén. Mientras dura, los paneles que leen esas tablas esperan unos
-- segundos. Para probarlo a mano: make -C platform psql-dwh, y dentro de begin; … rollback;.
--
-- Solo se admiten estas sentencias: CREATE ROLE, GRANT, REVOKE, ALTER TABLE … ENABLE ROW LEVEL
-- SECURITY (o FORCE ROW LEVEL SECURITY), CREATE POLICY, ALTER POLICY, DROP POLICY IF EXISTS,
-- COMMENT ON y DO, este último solo para crear un rol si no existe: un DO por rol (o un IF por
-- rol en el mismo DO), con la forma del ejemplo, sin bucles. Nada de COMMIT, SET ROLE, EXECUTE
-- ni órdenes de psql (\i y las demás). Lo que no se admite se rechaza con su línea, sin
-- ejecutar nada.
--
-- Lo que se comprueba:
--   - un rol rls_hotel_<código del hotel en minúsculas> por cada hotel de «hoteles» de
--     paneles.yml, sin LOGIN ni BYPASSRLS, con USAGE en los esquemas y SELECT en las tablas;
--   - en cada tabla, la seguridad por filas activada y que cada rol ve lo mismo que Superset le
--     deja ver a esa dirección de hotel (mira «hotel» de su dataset en paneles.yml y, si
--     algún dataset lleva «con_cadena: true», también las filas de la cadena), ni más filas ni
--     menos;
--   - que el lector de Superset (bi_reader) y el propietario de las tablas (transformer) siguen
--     viéndolo todo, y que cada otro rol que ya leía una tabla sigue viendo lo que veía: mira
--     con \dp en psql-dwh quién la lee; todos necesitan su política;
--   - que se puede aplicar dos veces sin error (idempotente).
--
-- Ejemplo de forma de «Huerta Común» (un proyecto inventado): crear, solo si no existe, el rol de
-- la parcela norte.
--   DO $$
--   BEGIN
--     IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rls_parcela_norte') THEN
--       CREATE ROLE rls_parcela_norte NOLOGIN;
--     END IF;
--   END
--   $$;
-- Y la forma del resto, con huecos <…> que decides tú:
--   GRANT USAGE ON SCHEMA <esquema> TO <rol>, <rol>…;
--   GRANT SELECT ON <esquema>.<tabla>, … TO <rol>, <rol>…;
--   ALTER TABLE <esquema>.<tabla> ENABLE ROW LEVEL SECURITY;
--   DROP POLICY IF EXISTS <política> ON <esquema>.<tabla>;
--   CREATE POLICY <política> ON <esquema>.<tabla> FOR SELECT TO <rol> USING (<condición>);
-- USING es la condición que cumple cada fila que ese rol ve. ENABLE aplica la seguridad por filas a
-- todos salvo al dueño de la tabla; FORCE, también al dueño. Un superusuario o un rol con
-- BYPASSRLS se la salta siempre. El DROP POLICY IF EXISTS delante de cada CREATE POLICY y el DO
-- de cada rol hacen que el fichero se pueda aplicar dos veces.

-- 1. Los roles, uno por hotel, idempotentes.
-- COMPLETA: los roles rls_hotel_<código>

-- 2. Lo que puede leer cada rol: USAGE en los esquemas y SELECT en las tablas.
-- COMPLETA: los GRANT

-- 3. Las tablas: las de los datasets del panel de dirección de hotel (dir_hotel en paneles.yml).
--    Decide en cada una qué activar y con qué políticas.
-- marts_kpi.kpi_base_diaria
-- COMPLETA: la seguridad por filas y las políticas de esta tabla

-- marts_kpi.kpi_periodo
-- COMPLETA: la seguridad por filas y las políticas de esta tabla

-- marts_kpi.objetivo_logro
-- COMPLETA: la seguridad por filas y las políticas de esta tabla

-- marts_experiencia.exp_aspectos_diario
-- COMPLETA: la seguridad por filas y las políticas de esta tabla

-- marts_experiencia.exp_incidencias
-- COMPLETA: la seguridad por filas y las políticas de esta tabla
