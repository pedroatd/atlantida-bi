"""Configuración de Superset para Atlántida (perfil lite; el perfil informes añade Celery,
Redis y Mailpit). Metadatos en la base superset del servidor del DWH; el almacén se lee con
bi_reader (lo importa aplicar.py). Paleta única de la plataforma: paleta.json, la copia local de
esta carpeta (la imagen la copia a /app/atlantida/paleta.json); una prueba la mantiene igual que
la del libro."""

import json
import logging
import os
import sys
from urllib.parse import quote

from celery.schedules import crontab

sys.path.insert(0, "/app/atlantida")
from construir import esquemas_de_color  # noqa: E402
from sql_prohibido import PROHIBIDAS, llamadas, no_consultas  # noqa: E402

SECRET_KEY = os.environ.get("SUPERSET_SECRET_KEY", "")
if len(SECRET_KEY) < 32:  # falla cerrado: nunca firma sesiones con una clave vacía o corta
    raise SystemExit("SUPERSET_SECRET_KEY vacía o corta: ejecuta make up (la genera en .env).")
_CLAVE_METADATOS = quote(os.environ["SUPERSET_METADATOS_PASSWORD"], safe="")
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://superset_meta:{_CLAVE_METADATOS}"
    f"@{os.environ.get('SUPERSET_META_HOST', 'dwh')}:5432/superset"
)
FEATURE_FLAGS = {
    "DASHBOARD_RBAC": True,
    "ALERT_REPORTS": True,
    "ENABLE_TEMPLATE_PROCESSING": False,
    "ALLOW_ADHOC_SUBQUERY": False,
}  # explícito: una subconsulta ad hoc podría saltarse la RLS
FAB_ADD_SECURITY_API = True
# Margen (s) al validar los tokens de la API (flask-jwt-extended): en WSL2 el reloj salta hacia
# atrás y un token recién emitido quedaba «not yet valid (iat)». No alarga su caducidad.
JWT_DECODE_LEEWAY = 10
PREVENT_UNSAFE_DB_CONNECTIONS = True
CACHE_CONFIG = {"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300}
DATA_CACHE_CONFIG = {"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300}
RATELIMIT_STORAGE_URI = "memory://"
SQLLAB_TIMEOUT = 55  # bi_reader corta a los 60 s
SUPERSET_WEBSERVER_TIMEOUT = 60
ROW_LIMIT = 50000
BABEL_DEFAULT_LOCALE = "es"
LANGUAGES = {"es": {"flag": "es", "name": "Español"}, "en": {"flag": "us", "name": "English"}}
# Números y fechas de los gráficos en español, también con la interfaz en inglés: coma decimal,
# punto de miles, euros detrás y meses y días en español (d3-format y d3-time-format).
D3_FORMAT = {"decimal": ",", "thousands": ".", "grouping": [3], "currency": ["", " €"]}
D3_TIME_FORMAT = {
    "dateTime": "%A, %e de %B de %Y, %X",
    "date": "%d/%m/%Y",
    "time": "%H:%M:%S",
    "periods": ["AM", "PM"],
    "days": ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"],
    "shortDays": ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"],
    "months": [
        "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
        "octubre", "noviembre", "diciembre",
    ],
    "shortMonths": [
        "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic",
    ],
}  # fmt: skip
with open("/app/atlantida/paleta.json", encoding="utf-8") as f:
    EXTRA_CATEGORICAL_COLOR_SCHEMES = esquemas_de_color(json.load(f))
# Sin THEME_DARK: el esquema de color se guarda en cada panel y no sigue al tema (construir.py).

# PROHIBIDAS (sql_prohibido.py): las funciones que ejecutan SQL recibido como cadena
# (SQL_DESDE_TEXTO; el almacén ya se las retira a PUBLIC en platform/db/dwh/12-sql-desde-texto.sql:
# esto es la segunda barrera) y set_config, que solo bloquea Superset.
# SQL Lab (solo el actor datos): la lista de Superset para cada motor, sin copiarla (no se queda
# vieja al actualizar Superset), y para postgresql ampliada con PROHIBIDAS. Superset carga
# este fichero al final de superset.config, cuando sus valores por omisión ya están definidos.
from superset.config import DISALLOWED_SQL_FUNCTIONS as _POR_OMISION  # noqa: E402

DISALLOWED_SQL_FUNCTIONS = {
    **_POR_OMISION,
    "postgresql": set(_POR_OMISION.get("postgresql", set())) | PROHIBIDAS,
}


def SQL_QUERY_MUTATOR(sql: str, **kwargs) -> str:  # noqa: N802
    """DISALLOWED_SQL_FUNCTIONS solo se comprueba en SQL Lab: los gráficos (POST
    /api/v1/chart/data, Explore y los informes) pasan por aquí, y la consulta de las alertas
    también (MUTATE_ALERT_QUERY) con el SQL ya compilado. Si llama a
    una función prohibida, la consulta no sale hacia el almacén. Falla cerrado: un SQL que no se
    puede analizar tampoco sale."""
    from superset.exceptions import SupersetDisallowedSQLFunctionException
    from superset.sql.parse import SQLScript

    base = kwargs.get("database")
    motor = base.db_engine_spec.engine if base is not None else "postgresql"
    prohibidas = DISALLOWED_SQL_FUNCTIONS.get(motor, set())
    if not prohibidas:
        return sql
    # Recorrido lineal con el léxico de PostgreSQL (literales, $$…$$, comentarios anidados):
    # ningún comentario ni comilla oculta una llamada y no hay regex con retroceso (ReDoS).
    halladas = llamadas(sql, {f.lower() for f in prohibidas})
    if not halladas and SQLScript(sql, motor).check_functions_present(prohibidas):
        halladas = prohibidas
    if halladas:
        error = SupersetDisallowedSQLFunctionException(halladas)
        error.status = 400  # petición rechazada, no fallo del servidor
        raise error
    # Solo consultas (SELECT o WITH … SELECT), con dos analizadores: el léxico propio y sqlglot.
    # En PREPARE/EXECUTE, DECLARE/FETCH, EXPLAIN… la comprobación por tabla de SQL Lab no ve
    # ninguna tabla: sin esto, datos leería cualquier tabla de bi_reader.
    problemas = no_consultas(sql)
    if not problemas:
        try:
            from sqlglot import exp

            for sentencia in SQLScript(sql, motor).statements:
                arbol = sentencia._parsed
                if not isinstance(arbol, exp.Query) or arbol.args.get("into"):
                    problemas.append(f"no es una consulta: {type(arbol).__name__}")
        except Exception as e:  # noqa: BLE001 (lo que no se puede analizar no sale: falla cerrado)
            problemas.append(f"no se pudo analizar ({type(e).__name__})")
    if problemas:
        from superset.errors import ErrorLevel, SupersetError, SupersetErrorType
        from superset.exceptions import SupersetErrorException

        error = SupersetErrorException(
            SupersetError(
                message="Solo se admiten consultas (SELECT o WITH … SELECT): "
                + "; ".join(problemas),
                error_type=SupersetErrorType.DML_NOT_ALLOWED_ERROR,
                level=ErrorLevel.ERROR,
            ),
            status=400,
        )
        raise error
    return sql


# Perfil informes (Alertas e informes): Celery con Redis y correo a Mailpit (http://localhost:8025).
class CeleryConfig:
    broker_url = "redis://redis:6379/0"
    result_backend = "redis://redis:6379/0"
    imports = ("superset.sql_lab", "superset.tasks.scheduler")
    worker_prefetch_multiplier = 1
    task_acks_late = False
    beat_schedule = {
        "reports.scheduler": {
            "task": "reports.scheduler",
            "schedule": crontab(minute="*", hour="*"),
        },
        "reports.prune_log": {"task": "reports.prune_log", "schedule": crontab(minute=0, hour=0)},
    }


CELERY_CONFIG = CeleryConfig
# La consulta de una alerta pasa también por SQL_QUERY_MUTATOR (por omisión, en 6.1, no).
MUTATE_ALERT_QUERY = True
# Cada alerta e informe se ejecuta como su propietario: el usuario de su actor (aplicar.py), nunca
# admin. Explícito: es el valor por omisión de 6.1, y la seguridad de los informes depende de él.
from superset.tasks.types import ExecutorType  # noqa: E402

ALERT_REPORTS_EXECUTORS = [ExecutorType.OWNER]
SMTP_HOST = "mailpit"
SMTP_PORT = 1025
SMTP_STARTTLS = False
SMTP_SSL = False
SMTP_USER = ""
SMTP_PASSWORD = ""
SMTP_MAIL_FROM = "superset@atlantida.invalid"
ALERT_REPORTS_NOTIFICATION_DRY_RUN = False
# El worker pide los datos CSV/TEXT de un gráfico (con su query_context) al servidor web.
WEBDRIVER_BASEURL = "http://superset:8088/"
# El enlace de los correos, con el puerto publicado en el anfitrión (SUPERSET_PORT de .env; dentro
# del contenedor SUPERSET_PORT es el de la imagen, 8088, así que llega con otro nombre).
WEBDRIVER_BASEURL_USER_FRIENDLY = (
    f"http://localhost:{os.environ.get('SUPERSET_PUERTO_PUBLICO') or '8088'}/"
)
# Superset 6.1 intenta detectar el formato de fecha de cada columna al refrescar un dataset y
# conecta a una base que se llama como el esquema («database "marts_kpi" does not exist»): solo
# deja trazas (los paneles no lo usan; el catálogo del dataset es el correcto). Se silencia ese
# registro y ningún otro.
logging.getLogger("superset.datasets.datetime_format_detector").setLevel(logging.CRITICAL)
