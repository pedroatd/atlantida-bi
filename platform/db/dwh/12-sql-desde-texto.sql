-- Funciones del catálogo que ejecutan SQL recibido como cadena (query_to_xml, ts_stat…) o leen
-- una tabla, un esquema o la base enteros por su nombre (table_to_xml…). PostgreSQL se las da a
-- PUBLIC. En una métrica o un filtro «SQL personalizado» de Superset, su consulta interna no pasa
-- por la seguridad por filas del panel (Superset solo añade la cláusula a la consulta exterior) y
-- bi_reader lee todos los marts: una dirección de hotel vería los demás hoteles. Nadie del
-- almacén las necesita; se retiran a PUBLIC (y por tanto a todos los roles sin superusuario).
-- Ver capítulo 16: la seguridad por filas solo en la capa BI es frágil. Idempotente (make migrar).
revoke execute on function
  pg_catalog.query_to_xml(text, boolean, boolean, text),
  pg_catalog.query_to_xmlschema(text, boolean, boolean, text),
  pg_catalog.query_to_xml_and_xmlschema(text, boolean, boolean, text),
  pg_catalog.cursor_to_xml(refcursor, integer, boolean, boolean, text),
  pg_catalog.cursor_to_xmlschema(refcursor, boolean, boolean, text),
  pg_catalog.table_to_xml(regclass, boolean, boolean, text),
  pg_catalog.table_to_xmlschema(regclass, boolean, boolean, text),
  pg_catalog.table_to_xml_and_xmlschema(regclass, boolean, boolean, text),
  pg_catalog.schema_to_xml(name, boolean, boolean, text),
  pg_catalog.schema_to_xmlschema(name, boolean, boolean, text),
  pg_catalog.schema_to_xml_and_xmlschema(name, boolean, boolean, text),
  pg_catalog.database_to_xml(boolean, boolean, text),
  pg_catalog.database_to_xmlschema(boolean, boolean, text),
  pg_catalog.database_to_xml_and_xmlschema(boolean, boolean, text),
  pg_catalog.ts_stat(text),
  pg_catalog.ts_stat(text, text),
  pg_catalog.ts_rewrite(tsquery, text)
from public;
