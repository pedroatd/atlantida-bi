"""Aplica Superset como código (make superset; lo llaman make up, make pipeline y make
historico). Idempotente y sin dejar nunca la RLS abierta:

1. Comprueba que las tablas de los datasets existen y bi_reader las lee. Si falta alguna (DWH
   recién creado, actualización desde h06, CI antes de la siembra) o el almacén no responde, lo
   dice en una línea, solo retira lo que salió de paneles.yml (solo_retirar) y termina con 0 (1
   con --comprobar o si la retirada falla, también a medias): make pipeline lo vuelve a intentar.
   Con el almacén parado la retirada falla y sale con 1: Superset guarda sus metadatos en el
   mismo almacén (la línea lo dice; basta repetir make superset cuando responda).
   Un panel que no es de paneles.yml queda en borrador (solo lo ve el admin), nunca se borra.
2. Construye el paquete (construir.py) e importa con POST /api/v1/assets/import/ (errores HTTP de
   verdad; la clave de bi_reader va en «passwords», nunca en el YAML).
3. Comprueba que existe todo, sincroniza las columnas de cada dataset y guarda el query_context de
   cada gráfico (los informes de Superset lo necesitan).
4. Seguridad, en un orden que nunca deja a una dirección de hotel leer un dataset sin su regla:
   roles (vacíos si son nuevos) → reglas RLS (upsert que solo amplía tablas) → retirada de lo que
   ya no está en la spec (usuarios desactivados y roles vaciados: desactivar, no eliminar) →
   permisos de dataset → usuarios (una contraseña por usuario, de SUPERSET_<USUARIO>_PASSWORD) →
   reglas exactas y borrado de las sobrantes → roles de cada panel y alcance de los filtros.
5. Alertas e informes (informes): por nombre, reemplazados en su sitio; los que salen de
   paneles.yml se desactivan. Si Superset los rechaza, avisa y no falla (sí con --comprobar).
   Se ejecutan con el perfil informes (make informes: Celery, Redis y Mailpit).
Ejecución:
  docker compose exec -T superset python /app/atlantida/aplicar.py [--spec …] [--comprobar]
      [--medir [--limite S] [--salida JSON] [--como USUARIO]] [--probar-informes]
--comprobar entra como cada usuario (comprobar_rls) y lee de vuelta reglas y paneles; --medir
mide la consulta de cada gráfico (medir; con --como, los de los paneles de ese usuario y con su
sesión, por ejemplo una dirección de hotel con su seguridad por filas); --probar-informes
comprueba la entrega de un informe de verdad en Mailpit (probar_informes)."""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import io
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DIR = (
    Path(__file__).resolve().parent
)  # /app/atlantida en la imagen; platform/viz/superset en el repositorio
sys.path.insert(0, str(DIR))
import construir  # noqa: E402

BASE = "http://127.0.0.1:8088"
URI_SIN_CLAVE = "postgresql+psycopg2://bi_reader:XXXXXXXXXX@{host}:5432/{base}"
# Roles que crea y gestiona aplicar.py (construir.roles): nunca toca Admin, Gamma ni otros roles.
# Además pone al día el rol base atl_lector (construir.ROL_BASE: Gamma sin escritura).
PREFIJOS_GESTIONADOS = ("actor_", "bi_hotel_")


# Superset limita las peticiones por dirección (Flask-Limiter, «50 per 1 second»): aplicar.py hace
# cientos seguidas (71 gráficos). Se espacian un poco y, si aun así llega un 429, se reintenta con
# espera exponencial (respetando Retry-After) hasta ESPERA_MAX_429 segundos en total. Reintentar es
# seguro con cualquier método: Flask-Limiter rechaza la petición antes de ejecutar la vista, así que
# un 429 no ha cambiado nada.
INTERVALO_MIN = 0.025  # ≤ 40 peticiones por segundo
INTENTOS_429 = 6
# Un salto atrás del reloj (WSL2: ~1 s cada ~30 s) deja un instante «del futuro» el token (422
# «not yet valid (iat)») o la cookie de sesión (sin CSRF: redirige a /login/). Se espera esto y
# se repite la petición una vez (JWT_DECODE_LEEWAY de superset_config.py cubre el token).
RELOJ_ATRAS = 2.0
ESPERA_MAX_429 = 60.0


class AlmacenNoResponde(Exception):
    """bi_reader no puede conectar al almacén (caído, arrancando o clave distinta)."""


class ErrorApi(Exception):
    def __init__(self, estado: int, texto: str):
        super().__init__(f"{estado}: {texto[:300]}")
        self.estado = estado


def _espera_429(e: urllib.error.HTTPError, intento: int) -> float:
    """Segundos antes de reintentar: Retry-After si lo trae (en segundos), si no 0,5·2^(n−1);
    nunca más de 15 s de una vez."""
    try:
        pedida = float(e.headers.get("Retry-After", "")) if e.headers else None
    except ValueError:
        pedida = None
    return min(15.0, max(pedida or 0.0, 0.5 * 2 ** (intento - 1)))


class Api:
    def __init__(self, base: str, usuario: str, clave: str, csrf: bool = True):
        self.base = base.rstrip("/")
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.token = self._pedir(
            "POST",
            "/api/v1/security/login",
            {"username": usuario, "password": clave, "provider": "db", "refresh": False},
        )["access_token"]
        self.csrf = self._pedir("GET", "/api/v1/security/csrf_token/")["result"] if csrf else None

    def _pedir(
        self,
        metodo: str,
        ruta: str,
        cuerpo=None,
        datos: bytes | None = None,
        tipo: str = "application/json",
    ):
        h = {"Referer": self.base}
        if getattr(self, "token", None):
            h["Authorization"] = f"Bearer {self.token}"
        if getattr(self, "csrf", None):
            h["X-CSRFToken"] = self.csrf
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode()
        if datos is not None:  # sin cuerpo, sin Content-Type: GET …/data/ con JSON vacío da 400
            h["Content-Type"] = tipo
        esperado = 0.0
        reloj = False  # ya se repitió por un salto atrás del reloj
        intento = 0
        while intento < INTENTOS_429:
            intento += 1
            pausa = INTERVALO_MIN - (time.monotonic() - getattr(self, "_ultima", 0.0))
            if pausa > 0:
                time.sleep(pausa)
            self._ultima = time.monotonic()
            try:
                with self.op.open(
                    urllib.request.Request(self.base + ruta, data=datos, headers=h, method=metodo),
                    timeout=120,
                ) as r:
                    texto = r.read()
                    entrada = "/login/" in urllib.parse.urlsplit(r.geturl()).path
                if entrada and "/login/" not in ruta:
                    # La sesión no valió (sin CSRF) y Superset redirigió a la página de entrada.
                    if not reloj:
                        reloj, intento = True, intento - 1
                        time.sleep(RELOJ_ATRAS)
                        continue
                    raise ErrorApi(
                        401,
                        "Superset respondió con la página de entrada: la sesión no vale "
                        "(¿ha saltado el reloj del equipo?)",
                    )
                return json.loads(texto) if texto else {}
            except urllib.error.HTTPError as e:
                cuerpo = e.read().decode(errors="replace")
                if e.code == 422 and "not yet valid" in cuerpo and not reloj:
                    reloj, intento = True, intento - 1
                    time.sleep(RELOJ_ATRAS)
                    continue
                espera = _espera_429(e, intento)
                if e.code != 429 or intento == INTENTOS_429 or esperado + espera > ESPERA_MAX_429:
                    if e.code == 429:
                        cuerpo = f"demasiadas peticiones tras {intento} intentos ({cuerpo})"
                    raise ErrorApi(e.code, cuerpo) from None
                esperado += espera
                time.sleep(espera)
        raise AssertionError("inalcanzable")

    def get(self, ruta):
        return self._pedir("GET", ruta)

    def post(self, ruta, cuerpo):
        return self._pedir("POST", ruta, cuerpo)

    def put(self, ruta, cuerpo):
        return self._pedir("PUT", ruta, cuerpo)

    def delete(self, ruta):
        return self._pedir("DELETE", ruta)

    def subir(self, ruta: str, campos: dict[str, str], ficheros: dict[str, tuple[str, bytes]]):
        """multipart/form-data (la API de importación)."""
        frontera = "----atlantida" + secrets.token_hex(8)
        partes = []
        for k, v in campos.items():
            partes.append(
                f'--{frontera}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode()
                + f"{v}\r\n".encode()
            )
        for k, (nombre, contenido) in ficheros.items():
            partes.append(
                f'--{frontera}\r\nContent-Disposition: form-data; name="{k}"; '
                f'filename="{nombre}"\r\n'
                f"Content-Type: application/zip\r\n\r\n".encode()
                + contenido
                + b"\r\n"
            )
        partes.append(f"--{frontera}--\r\n".encode())
        return self._pedir(
            "POST", ruta, datos=b"".join(partes), tipo=f"multipart/form-data; boundary={frontera}"
        )

    def todos(self, recurso: str, columnas: str = "") -> list[dict]:
        """Todas las filas, página a página hasta «count» (el servidor puede servir páginas más
        cortas que las pedidas): una lista incompleta dejaría usuarios o roles sin revisar."""
        salida, pagina = [], 0
        while True:
            q = f"(page:{pagina},page_size:100{',columns:!(' + columnas + ')' if columnas else ''})"
            r = self.get(f"/api/v1/{recurso}/?q={q}")
            salida += r["result"]
            if len(salida) >= r["count"]:
                return salida
            if not r["result"]:
                raise ErrorApi(0, f"{recurso}: {len(salida)} de {r['count']} filas")
            pagina += 1


# El administrador lo crea (o le repone la contraseña de .env) aplicar.py, no el arranque del
# servicio: solo aplicar.py recibe las contraseñas (scripts/aplicar_superset.sh). Se hace con la
# aplicación de Superset en un proceso aparte que lee la clave de su entorno: nunca en un argumento.
_PONER_ADMIN = """
import os
from superset.app import create_app

app = create_app()
with app.app_context():
    from superset import security_manager as sm

    clave = os.environ["SUPERSET_ADMIN_PASSWORD"]
    u = sm.find_user(username="admin")
    if u is None:
        nuevo = sm.add_user(
            "admin", "Admin", "Atlantida", "admin@atlantida.invalid", sm.find_role("Admin"),
            password=clave,
        )
        if not nuevo:
            raise SystemExit("Superset no creó el usuario admin")
    else:
        sm.reset_password(u.id, clave)
        if not u.active:
            u.active = True
            sm.update_user(u)
"""


def poner_admin() -> None:
    """Crea el usuario admin o le repone la contraseña de SUPERSET_ADMIN_PASSWORD."""
    clave = os.environ["SUPERSET_ADMIN_PASSWORD"]
    try:
        r = subprocess.run(
            [sys.executable, "-c", _PONER_ADMIN],
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        raise ErrorApi(0, "el administrador de Superset no se pudo poner al día en 300 s") from None
    if r.returncode:
        ultima = ((r.stderr or r.stdout).strip().splitlines() or ["sin detalle"])[-1]
        raise ErrorApi(
            0,
            "no se pudo crear o poner al día el administrador de Superset "
            f"({ultima.replace(clave, construir.MASCARA) if clave else ultima})",
        )


def entrar_como_admin(base: str | None = None) -> Api:
    """Sesión de admin; si no puede entrar (instalación nueva o contraseña cambiada en .env), pone
    el administrador al día y vuelve a intentarlo una vez."""
    clave, base = os.environ["SUPERSET_ADMIN_PASSWORD"], base or BASE
    try:
        return Api(base, "admin", clave)
    except ErrorApi as e:
        if e.estado != 401:
            raise
    poner_admin()
    return Api(base, "admin", clave)


def rutas_por_omision() -> tuple[Path, Path, Path | None]:
    """paneles.yml, semantica.yml y paneles_propios.yml (None si no está) que aplica make
    superset: los de la copia de trabajo, montados de solo lectura en /app/atlantida/fuente
    (compose.yaml), para que un cambio en paneles.yml se aplique sin reconstruir la imagen; sin
    montaje (pruebas), los de la imagen."""
    fuente = DIR / "fuente"
    base = fuente if (fuente / "paneles.yml").is_file() else DIR
    spec = base / "paneles.yml"
    return spec, base / "generado" / "semantica.yml", construir.propios_de(spec)


def huella_de_paneles(spec: Path, propios: Path | None) -> str:
    """Huella de lo que se aplica (F13): sin paneles_propios.yml, la de paneles.yml; con él, la de
    los dos separados por un byte nulo. aplicar_superset.sh la calcula igual en la copia."""
    datos = Path(spec).read_bytes()
    if propios is not None:
        datos += b"\0" + Path(propios).read_bytes()
    return hashlib.sha256(datos).hexdigest()


def marcar_datos_nuevos(api: Api, ids: dict[str, int], momento: str) -> None:
    """Cambia la marca de cada dataset (changed_on, que forma parte de la clave de la caché de
    Superset): tras make pipeline, que termina aplicando, ningún panel enseña datos anteriores
    durante los 5 minutos de la caché."""
    for i in ids.values():
        api.put(f"/api/v1/dataset/{i}", {"extra": json.dumps({"datos_de": momento})})


def tablas_que_faltan(spec: dict) -> list[str]:
    """Tablas de los datasets que bi_reader no ve (no existen o no tiene permiso)."""
    import psycopg2  # está en la imagen de Superset; las pruebas del workspace no lo llaman

    clave = os.environ["BI_READER_PASSWORD"]
    try:
        c = psycopg2.connect(
            host=os.environ.get("SUPERSET_DWH_HOST", "dwh"),
            port=5432,
            dbname=os.environ.get("DWH_DB", "dwh"),
            user="bi_reader",
            password=clave,
            connect_timeout=10,
        )
    except psycopg2.Error as e:
        linea = (str(e).strip().splitlines() or ["sin detalle"])[0]
        raise AlmacenNoResponde(
            linea.replace(clave, construir.MASCARA) if clave else linea
        ) from None
    try:
        with c.cursor() as cur:
            cur.execute("select table_schema || '.' || table_name from information_schema.tables")
            vistas = {x for (x,) in cur.fetchall()}
    finally:
        c.close()
    return sorted({f"{d['esquema']}.{d['tabla']}" for d in spec["datasets"].values()} - vistas)


def ultimos_dias(spec: dict) -> dict[str, str]:
    """Último día con datos de cada dataset que fija el periodo de un panel («periodo: {meses,
    segun}»), con bi_reader. Si el almacén no responde o el dataset está vacío, ese panel se queda
    con el periodo global (resolver_periodos)."""
    import psycopg2  # está en la imagen de Superset; las pruebas del workspace no lo llaman

    pedidos = {p["periodo"]["segun"] for p in spec["paneles"].values() if p.get("periodo")}
    if not pedidos:
        return {}
    salida = {}
    try:
        c = psycopg2.connect(
            host=os.environ.get("SUPERSET_DWH_HOST", "dwh"),
            port=5432,
            dbname=os.environ.get("DWH_DB", "dwh"),
            user="bi_reader",
            password=os.environ["BI_READER_PASSWORD"],
            connect_timeout=10,
        )
    except psycopg2.Error:
        return {}
    try:
        with c.cursor() as cur:
            for d in sorted(pedidos):
                ds = spec["datasets"][d]
                partes = (ds["tiempo"], ds["esquema"], ds["tabla"])
                if not all(construir.IDENTIFICADOR.fullmatch(x) for x in partes):
                    continue  # validar ya lo rechaza; aquí nunca se arma SQL con otra cosa
                cur.execute('select max("{}")::text from "{}"."{}"'.format(*partes))
                (ultimo,) = cur.fetchone()
                if ultimo:
                    salida[d] = ultimo
    except psycopg2.Error:
        return {}
    finally:
        c.close()
    return salida


def importar(api: Api, spec: dict, sem: dict) -> None:
    errores = construir.validar(spec, sem)
    if errores:
        raise SystemExit("paneles.yml no cumple las reglas:\n  " + "\n  ".join(errores))
    # SUPERSET_URI_DWH (opcional) también con la clave enmascarada: construir() lo exige.
    uri = os.environ.get("SUPERSET_URI_DWH") or URI_SIN_CLAVE.format(
        host=os.environ.get("SUPERSET_DWH_HOST", "dwh"), base=os.environ.get("DWH_DB", "dwh")
    )
    zona = io.BytesIO()
    with zipfile.ZipFile(zona, "w") as z:
        for ruta, texto in construir.construir(spec, sem, uri).items():
            z.writestr(f"atlantida/{ruta}", texto)
    api.subir(
        "/api/v1/assets/import/",
        {
            "passwords": json.dumps(
                {"databases/atlantida_dwh.yaml": os.environ["BI_READER_PASSWORD"]}
            )
        },
        {"bundle": ("atlantida.zip", zona.getvalue())},
    )


def comprobar(api: Api, spec: dict) -> tuple[dict[str, int], dict[str, int]]:
    """Lo importado existe; sincroniza columnas. Devuelve ids de datasets y de gráficos (por
    clave)."""
    ds = {
        (d["schema"], d["table_name"]): d["id"]
        for d in api.todos("dataset", "id,schema,table_name")
    }
    graficos = {g["slice_name"]: g["id"] for g in api.todos("chart", "id,slice_name")}
    paneles = {p["slug"] for p in api.todos("dashboard", "id,slug")}
    faltan = [k for k, x in spec["datasets"].items() if (x["esquema"], x["tabla"]) not in ds]
    faltan += [k for k, g in spec["graficos"].items() if g["titulo"] not in graficos]
    faltan += [k for k, p in spec["paneles"].items() if p["slug"] not in paneles]
    if faltan:
        raise SystemExit(
            f"La importación no creó {faltan}: revisa la respuesta de /api/v1/assets/import/."
        )
    ids = {k: ds[(x["esquema"], x["tabla"])] for k, x in spec["datasets"].items()}
    for i in ids.values():
        api.put(f"/api/v1/dataset/{i}/refresh", {})
    return ids, {k: graficos[g["titulo"]] for k, g in spec["graficos"].items()}


def guardar_consultas(api: Api, spec: dict, ids: dict[str, int], graficos: dict[str, int]) -> None:
    for k, g in spec["graficos"].items():
        qc = construir.consulta_de(spec, k, ids[g["dataset"]])
        api.put(
            f"/api/v1/chart/{graficos[k]}",
            {"query_context": json.dumps(qc), "query_context_generation": True},
        )


def _gestionado(rol: str) -> bool:
    return rol.startswith(PREFIJOS_GESTIONADOS)


def _de_aplicar(roles_usuario: list[dict], spec: dict) -> bool:
    """Usuario de aplicar.py: todos sus roles son gestionados o de los básicos que aplicar.py da a
    sus usuarios (Gamma). Uno con cualquier otro rol (Admin, Alpha, uno hecho a mano) no
    es suyo: nunca se desactiva, solo pierde los roles gestionados que salen de la spec."""
    basicos = {r for u in construir.usuarios(spec) for r in u["roles"] if not _gestionado(r)}
    basicos.add("sql_lab")  # lo daban versiones anteriores al actor datos
    basicos.add("Gamma")  # el rol base de las versiones anteriores (antes de atl_lector)
    nombres = [x["name"] for x in roles_usuario]
    return (
        bool(nombres)
        and any(map(_gestionado, nombres))
        and all(_gestionado(n) or n in basicos for n in nombres)
    )


def rol_base(api: Api) -> int:
    """Crea (si falta) el rol base atl_lector y le da los permisos de Gamma que pasan
    construir.permiso_de_lector: leer, explorar y exportar, sin crear ni cambiar paneles,
    gráficos ni datasets. Devuelve su id."""
    roles = {r["name"]: r["id"] for r in api.todos("security/roles")}
    if "Gamma" not in roles:
        raise SystemExit("Superset no tiene el rol Gamma (superset init lo crea).")
    i = (
        roles.get(construir.ROL_BASE)
        or api.post("/api/v1/security/roles/", {"name": construir.ROL_BASE})["id"]
    )
    gamma = _permisos(api, roles["Gamma"])
    faltan = construir.LECTOR - {(p["permission_name"], p["view_menu_name"]) for p in gamma}
    if faltan:
        # otra versión de Superset: no se aplica un rol base a medias (la interfaz se rompería)
        raise SystemExit(
            "Superset no tiene los permisos de la lista blanca de atl_lector: "
            + ", ".join(f"{a} on {b}" for a, b in sorted(faltan))
            + " (revisa construir.LECTOR para esta versión)."
        )
    permisos = [
        p["id"]
        for p in gamma
        if construir.permiso_de_lector(p["permission_name"], p["view_menu_name"])
    ]
    api.post(f"/api/v1/security/roles/{i}/permissions", {"permission_view_menu_ids": permisos})
    return i


def comprobar_permisos(api: Api, spec: dict) -> list[str]:
    """Lista blanca de lo que puede cada usuario de paneles.yml: solo sus roles de paneles.yml
    (atl_lector y el suyo: un Gamma o un rol a mano sobrante es un problema); en atl_lector, solo
    construir.LECTOR; en su rol de actor u hotel, solo datasource_access a sus datasets (y SQL
    Lab sin lo retirado, en el actor datos); nunca all_datasource_access ni similares. Y todo
    panel y gráfico es del admin (uno de otro dueño, creado antes del rol base, se le abriría con
    DASHBOARD_RBAC)."""
    problemas = []
    roles = {r["name"]: r["id"] for r in api.todos("security/roles")}
    esperados = {u["username"]: set(u["roles"]) for u in construir.usuarios(spec)}
    datasets = construir.roles(spec)
    con_sql = construir.con_sql_lab(spec)
    vistos: dict[str, list] = {}
    sql_lab: set | None = None
    usuarios_ss = api.todos("security/users")

    def permitido(rol: str, par: tuple[str, str]) -> bool:
        nonlocal sql_lab
        if par in construir.PROHIBIDOS:
            return False
        if rol == construir.ROL_BASE:
            return par in construir.LECTOR
        if rol in datasets:
            if par[0] == "datasource_access":
                tablas = {spec["datasets"][d]["tabla"] for d in datasets[rol]}
                return any(f"].[{t}](id:" in par[1] for t in tablas)
            if rol in con_sql:
                if sql_lab is None:
                    sql_lab = {
                        (x["permission_name"], x["view_menu_name"])
                        for x in (_permisos(api, roles["sql_lab"]) if "sql_lab" in roles else [])
                    } - construir.SQL_LAB_RETIRADOS
                return par in sql_lab
        return False

    if construir.ROL_BASE in roles:
        tiene = {
            (p["permission_name"], p["view_menu_name"])
            for p in _permisos(api, roles[construir.ROL_BASE])
        }
        problemas += [
            f"al rol {construir.ROL_BASE} le falta {a} on {b} (lista blanca)"
            for a, b in sorted(construir.LECTOR - tiene)
        ]
    else:
        problemas.append(f"falta el rol {construir.ROL_BASE}")
    for u in usuarios_ss:
        if u["username"] not in esperados:
            continue
        for r in (x["name"] for x in u["roles"]):
            if r not in esperados[u["username"]]:
                problemas.append(f"{u['username']} tiene el rol {r}, que no es de paneles.yml")
            if r not in vistos:
                vistos[r] = _permisos(api, roles[r]) if r in roles else []
            for p in vistos[r]:
                par = (p["permission_name"], p["view_menu_name"])
                # un rol que no es suyo (Gamma de una versión anterior, uno a mano): además de
                # avisarlo arriba, cada permiso que no sea de lector
                propio = r in esperados[u["username"]]
                if (propio and not permitido(r, par)) or (
                    not propio and par not in construir.LECTOR
                ):
                    problemas.append(f"{u['username']} puede {par[0]} on {par[1]} (rol {r})")
    slugs = {p["slug"] for p in spec["paneles"].values()}
    for d in api.todos("dashboard", "id,slug,published"):
        if d.get("slug") not in slugs:
            nombre = d.get("slug") or "id " + str(d["id"])
            roles_d = api.get(f"/api/v1/dashboard/{d['id']}")["result"]["roles"]
            gestionados = sorted(r["name"] for r in roles_d if _gestionado(r["name"]))
            if gestionados:
                problemas.append(
                    f"el panel {nombre} no es de paneles.yml y tiene los roles {gestionados}"
                )
            if d["published"]:
                problemas.append(f"el panel {nombre} no es de paneles.yml y está publicado")
    admin = {u["id"] for u in usuarios_ss if u["username"] == "admin"}
    nombres = {u["id"]: u["username"] for u in usuarios_ss}
    for recurso, texto in (("dashboard", "panel"), ("chart", "gráfico")):
        for x in api.todos(recurso, "id,owners.id"):
            otros = {o["id"] for o in x.get("owners") or []} - admin
            if otros:
                problemas.append(
                    f"el {texto} {x['id']} es de {sorted(nombres.get(o, str(o)) for o in otros)}: "
                    "solo admin puede ser dueño (bórralo o pásalo a admin)"
                )
    return problemas


def duenos_solo_admin(api: Api) -> list[str]:
    """Todo panel y gráfico pasa a tener solo al admin de dueño. Con DASHBOARD_RBAC, el dueño de
    un panel con roles (o de un gráfico, que sobrescribe desde explore con save_to_dashboard_id)
    puede abrir cualquier dataset; una pila anterior al rol base pudo dejar objetos de usuarios.
    Desactivar, no eliminar: no se borra nada, solo pierden los dueños. Devuelve lo cambiado."""
    usuarios_ss = api.todos("security/users", "id,username")
    nombres = {u["id"]: u["username"] for u in usuarios_ss}
    admin = next(u["id"] for u in usuarios_ss if u["username"] == "admin")
    cambiados = []
    for recurso, texto, titulo in (
        ("dashboard", "panel", "dashboard_title"),
        ("chart", "gráfico", "slice_name"),
    ):
        for x in api.todos(recurso, f"id,{titulo},owners.id"):
            otros = sorted({o["id"] for o in x.get("owners") or []} - {admin})
            if otros:
                api.put(f"/api/v1/{recurso}/{x['id']}", {"owners": [admin]})
                de = ", ".join(nombres.get(o, str(o)) for o in otros)
                cambiados.append(f"{texto} {x['id']} «{x.get(titulo)}» (era de {de})")
    return cambiados


def roles_fuera_de_paneles(api: Api, spec: dict) -> list[str]:
    """Los paneles que no son de paneles.yml pierden los roles actor_* y bi_hotel_* (conservan
    los demás; no se borran): con DASHBOARD_RBAC, quien tiene el rol de un panel lee los
    datasets de sus gráficos, y uno de una pila anterior pudo quedar con gráficos ajenos.
    Devuelve los cambiados."""
    slugs = {p["slug"] for p in spec["paneles"].values()}
    cambiados = []
    for d in api.todos("dashboard", "id,slug"):
        if d.get("slug") in slugs:
            continue
        roles = api.get(f"/api/v1/dashboard/{d['id']}")["result"]["roles"]  # sin clave: error
        gestionados = [r["name"] for r in roles if _gestionado(r["name"])]
        if gestionados:
            quedan = [r["id"] for r in roles if not _gestionado(r["name"])]
            api.put(f"/api/v1/dashboard/{d['id']}", {"roles": quedan})
            cambiados.append(
                f"panel {d.get('slug') or 'id ' + str(d['id'])} (pierde {gestionados})"
            )
    return cambiados


def paneles_ajenos_a_borrador(api: Api, spec: dict) -> list[str]:
    """Los paneles publicados que no son de paneles.yml (la solución retirada del L9, uno hecho a
    mano) pasan a borrador: solo los ve su dueño, el admin. Desactivar, no eliminar: no se borran
    y, si vuelven a la spec, la importación los publica otra vez. Devuelve los cambiados."""
    slugs = {p["slug"] for p in spec["paneles"].values()}
    cambiados = []
    for d in api.todos("dashboard", "id,slug,published"):
        if d.get("slug") in slugs or not d["published"]:  # sin «published», error
            continue
        api.put(f"/api/v1/dashboard/{d['id']}", {"published": False})
        cambiados.append(f"panel {d.get('slug') or 'id ' + str(d['id'])} (pasa a borrador)")
    return cambiados


def crear_roles(api: Api, spec: dict) -> dict[str, int]:
    """Ids de los roles de la spec; los nuevos se crean sin permisos (se conceden tras la RLS)."""
    existentes = {r["name"]: r["id"] for r in api.todos("security/roles")}
    rid = {}
    for rol in construir.roles(spec):
        if not _gestionado(rol):
            raise SystemExit(f"rol {rol!r} sin prefijo gestionado {PREFIJOS_GESTIONADOS}")
        rid[rol] = existentes.get(rol) or api.post("/api/v1/security/roles/", {"name": rol})["id"]
    return rid


def reglas(api: Api, spec: dict, ids: dict[str, int], rid: dict[str, int], ampliar: bool) -> None:
    """Upsert de las reglas RLS por nombre. Con ampliar=True cada regla conserva además las tablas
    que ya tenía (su rol puede seguir leyéndolas hasta que se le retiren los permisos); con
    ampliar=False queda exacta y se borran las sobrantes. Así ninguna dirección de hotel ve otro
    hotel mientras se aplica."""
    existentes = {
        r["name"]: r["id"]
        for r in api.todos("rowlevelsecurity", "id,name")
        if r["name"].startswith("atl_")
    }
    deseadas = set()
    for r in construir.reglas_rls(spec):
        tablas = {ids[d] for d in r["datasets"]}
        if ampliar and r["nombre"] in existentes:
            actual = api.get(f"/api/v1/rowlevelsecurity/{existentes[r['nombre']]}")["result"]
            tablas |= {x["id"] for x in actual["tables"]}  # sin «tables», error: no se adivina
        cuerpo = {
            "name": r["nombre"],
            "filter_type": "Regular",
            "tables": sorted(tablas),
            "roles": [rid[r["rol"]]],
            "clause": r["clausula"],
            "group_key": "",
        }
        deseadas.add(r["nombre"])
        if r["nombre"] in existentes:
            api.put(f"/api/v1/rowlevelsecurity/{existentes[r['nombre']]}", cuerpo)
        else:
            api.post("/api/v1/rowlevelsecurity/", cuerpo)
    if not ampliar:
        for nombre, i in existentes.items():
            if nombre not in deseadas:
                api.delete(f"/api/v1/rowlevelsecurity/{i}")


def _permisos(api: Api, rol_id: int) -> list:
    """Permisos de un rol; si la respuesta no los trae, error (nunca «sin permisos»)."""
    return api.get(f"/api/v1/security/roles/{rol_id}/permissions/")["result"]


def retirar(api: Api, spec: dict) -> tuple[list[str], list[str], list[str]]:
    """Lo gestionado que ya no está en la spec (hotel o actor retirado): el rol se queda sin
    permisos y el usuario, desactivado. Desactivar, no eliminar: se conservan para reactivarlos.
    Antes de borrar ninguna regla RLS. Devuelve (roles vaciados, usuarios desactivados, usuarios
    propios que solo pierden roles retirados)."""
    roles_spec = set(construir.roles(spec))
    usuarios_spec = {u["username"] for u in construir.usuarios(spec)}
    vaciados, desactivados, recortados = [], [], []
    for r in api.todos("security/roles"):
        if _gestionado(r["name"]) and r["name"] not in roles_spec and _permisos(api, r["id"]):
            api.post(
                f"/api/v1/security/roles/{r['id']}/permissions", {"permission_view_menu_ids": []}
            )
            vaciados.append(r["name"])
    for u in api.todos("security/users"):
        if u["username"] in usuarios_spec:
            continue  # los de la spec los pone al día usuarios()
        roles_u = u["roles"]  # sin roles en la respuesta, error: no se da a nadie por revisado
        if _de_aplicar(roles_u, spec):
            # Usuario de aplicar.py que salió de la spec: se desactiva (no se borra).
            if u["active"]:
                api.put(f"/api/v1/security/users/{u['id']}", {"active": False})
                desactivados.append(u["username"])
        elif any(_gestionado(x["name"]) and x["name"] not in roles_spec for x in roles_u):
            # Usuario con algún rol propio (Admin, uno hecho a mano…): nunca se desactiva; solo
            # pierde los roles gestionados que ya no existen en la spec.
            viejos = sorted(
                x["name"] for x in roles_u if _gestionado(x["name"]) and x["name"] not in roles_spec
            )
            quedan = [x["id"] for x in roles_u if x["name"] not in viejos]
            api.put(f"/api/v1/security/users/{u['id']}", {"roles": quedan})
            recortados.append(f"{u['username']} (pierde {viejos})")
    return vaciados, desactivados, recortados


def cerrar_paneles_de_hotel(api: Api) -> list[str]:
    """Antes de importar: los paneles con algún rol bi_hotel_* se quedan sin roles. Con
    DASHBOARD_RBAC, un gráfico que la importación añada a un panel con roles sería legible por
    esos roles a través del panel (dashboardId/slice_id) antes de que exista la regla RLS de su
    dataset. Sin roles, el panel vuelve a exigir el permiso de cada dataset, que solo se concede
    después de la regla. paneles() repone los roles al final. Falla cerrado si aplicar se corta."""
    cerrados = []
    for d in api.todos("dashboard", "id,slug"):
        roles = api.get(f"/api/v1/dashboard/{d['id']}")["result"]["roles"]  # sin clave: error
        if any(r["name"].startswith("bi_hotel_") for r in roles):
            api.put(f"/api/v1/dashboard/{d['id']}", {"roles": []})
            cerrados.append(d["slug"] or str(d["id"]))
    return cerrados


def conceder(api: Api, spec: dict, ids: dict[str, int], rid: dict[str, int]) -> None:
    """Permisos de cada rol: solo datasource_access a los datasets de sus paneles (FAB sustituye
    la lista entera)."""
    permisos = api.todos("security/permissions-resources")
    bd = spec["base_de_datos"]["nombre"]

    def acceso(clave: str) -> int:
        nombre = f"[{bd}].[{spec['datasets'][clave]['tabla']}](id:{ids[clave]})"
        for p in permisos:
            if p["permission"]["name"] == "datasource_access" and p["view_menu"]["name"] == nombre:
                return p["id"]
        raise SystemExit(f"Superset no tiene el permiso datasource_access de {nombre}.")

    sql_lab = _ids_sql_lab(api) if construir.con_sql_lab(spec) else []
    for rol, datasets in construir.roles(spec).items():
        extra = sql_lab if rol in construir.con_sql_lab(spec) else []
        api.post(
            f"/api/v1/security/roles/{rid[rol]}/permissions",
            {"permission_view_menu_ids": [acceso(d) for d in datasets] + extra},
        )


def _ids_sql_lab(api: Api) -> list[int]:
    """Permisos del rol sql_lab de Superset menos SQL_LAB_RETIRADOS (para el rol del actor datos;
    a nadie se le da el rol sql_lab, que «superset init» repone entero en cada arranque)."""
    roles = {r["name"]: r["id"] for r in api.todos("security/roles")}
    if "sql_lab" not in roles:
        raise SystemExit("Superset no tiene el rol sql_lab (superset init lo crea).")
    return [
        p["id"]
        for p in _permisos(api, roles["sql_lab"])
        if (p["permission_name"], p["view_menu_name"]) not in construir.SQL_LAB_RETIRADOS
    ]


def comprobar_sql_lab(api: Api, spec: dict) -> list[str]:
    """Ningún usuario de la spec tiene el rol sql_lab de Superset ni, por ninguno de sus roles,
    un permiso de SQL_LAB_RETIRADOS (estimar coste se salta las barreras de SQL Lab)."""
    problemas = []
    ids = {r["name"]: r["id"] for r in api.todos("security/roles")}
    suyos = {u["username"] for u in construir.usuarios(spec)}
    vistos: dict[str, list] = {}
    for u in api.todos("security/users"):
        if u["username"] not in suyos:
            continue
        for r in (x["name"] for x in u["roles"]):
            if r == "sql_lab":
                problemas.append(f"{u['username']} tiene el rol sql_lab de Superset")
            if r not in vistos:
                vistos[r] = _permisos(api, ids[r]) if r in ids else []
            for p in vistos[r]:
                if (p["permission_name"], p["view_menu_name"]) in construir.SQL_LAB_RETIRADOS:
                    problemas.append(
                        f"{u['username']} puede {p['permission_name']} on "
                        f"{p['view_menu_name']} (rol {r})"
                    )
    return problemas


def usuarios(api: Api, spec: dict) -> None:
    base = {r["name"]: r["id"] for r in api.todos("security/roles")}
    existentes = {u["username"]: u["id"] for u in api.todos("security/users", "id,username")}
    for u in construir.usuarios(spec):
        datos = {
            "first_name": u["nombre"],
            "last_name": u["apellidos"],
            "email": u["email"],
            "active": True,
            "roles": [base[r] for r in u["roles"]],
            "password": os.environ[construir.variable_clave(u["username"])],
        }
        if u["username"] in existentes:
            api.put(f"/api/v1/security/users/{existentes[u['username']]}", datos)
        else:
            api.post("/api/v1/security/users/", datos | {"username": u["username"]})


def roles_y_usuarios(api: Api, spec: dict, ids: dict[str, int]) -> dict[str, int]:
    """Toda la seguridad en el orden sin intervalos (ver el docstring del módulo)."""
    rid = crear_roles(api, spec)
    rol_base(api)  # antes de usuarios(): es su rol base
    reglas(api, spec, ids, rid, ampliar=True)
    vaciados, desactivados, recortados = retirar(api, spec)
    conceder(api, spec, ids, rid)
    usuarios(api, spec)
    reglas(api, spec, ids, rid, ampliar=False)
    if vaciados or desactivados or recortados:
        print(
            f"Superset: retirados de paneles.yml (desactivados, no borrados): roles sin permisos "
            f"{vaciados or '-'}, usuarios desactivados {desactivados or '-'}, usuarios propios "
            f"sin los roles retirados {recortados or '-'}."
        )
    return rid


def sobrantes_activos(api: Api, spec: dict) -> list[str]:
    """Usuarios activos o roles con permisos gestionados que ya no están en la spec."""
    roles_spec = set(construir.roles(spec))
    usuarios_spec = {u["username"] for u in construir.usuarios(spec)}
    problemas = []
    for u in api.todos("security/users"):
        roles_u = u["roles"]
        if u["username"] in usuarios_spec:
            continue
        if u["active"] and _de_aplicar(roles_u, spec):
            problemas.append(f"{u['username']} sigue activo y ya no está en paneles.yml")
        viejos = [
            x["name"] for x in roles_u if _gestionado(x["name"]) and x["name"] not in roles_spec
        ]
        if viejos and u["active"]:
            problemas.append(f"{u['username']} conserva los roles retirados {viejos}")
    problemas += [
        f"el rol {r['name']} conserva permisos y ya no está en paneles.yml"
        for r in api.todos("security/roles")
        if _gestionado(r["name"]) and r["name"] not in roles_spec and _permisos(api, r["id"])
    ]
    return problemas


def comprobar_estado(api: Api, spec: dict, ids: dict[str, int]) -> list[str]:
    """Lo aplicado, leído de vuelta: cada regla RLS con su cláusula, su rol y sus tablas exactas,
    y cada panel con los roles que le tocan (un panel de hotel sin roles es un aplicar cortado)."""
    problemas = []
    roles = {r["name"]: r["id"] for r in api.todos("security/roles")}
    existentes = {r["name"]: r["id"] for r in api.todos("rowlevelsecurity", "id,name")}
    for r in construir.reglas_rls(spec):
        if r["nombre"] not in existentes:
            problemas.append(f"falta la regla RLS {r['nombre']}")
            continue
        x = api.get(f"/api/v1/rowlevelsecurity/{existentes[r['nombre']]}")["result"]
        if (
            x["filter_type"] != "Regular"  # «Base» invertiría la regla: todos menos el rol
            or x["clause"] != r["clausula"]
            or {t["id"] for t in x["tables"]} != {ids[d] for d in r["datasets"]}
            or {o["id"] for o in x["roles"]} != {roles.get(r["rol"])}
        ):
            problemas.append(f"la regla RLS {r['nombre']} no es la de paneles.yml")
    por_slug = {p["slug"]: p["id"] for p in api.todos("dashboard", "id,slug")}
    for slug, esperados in _roles_de_panel(spec).items():
        actuales = {
            o["name"] for o in api.get(f"/api/v1/dashboard/{por_slug[slug]}")["result"]["roles"]
        }
        if actuales != esperados:
            problemas.append(
                f"el panel {slug} tiene los roles {sorted(actuales)}, no {sorted(esperados)}"
            )
    return problemas


def _roles_de_panel(spec: dict) -> dict[str, set[str]]:
    salida: dict[str, set[str]] = {p["slug"]: set() for p in spec["paneles"].values()}
    for rol, slugs in construir.paneles_de_rol(spec).items():
        for s in slugs:
            salida[s].add(rol)
    return salida


def paneles(api: Api, spec: dict, rid: dict[str, int], graficos: dict[str, int]) -> None:
    """Roles de cada panel (DASHBOARD_RBAC) y alcance de sus filtros nativos con los ids reales."""
    por_slug = {p["slug"]: p["id"] for p in api.todos("dashboard", "id,slug")}
    por_panel: dict[str, list[int]] = {}
    for rol, slugs in construir.paneles_de_rol(spec).items():
        for s in slugs:
            por_panel.setdefault(s, []).append(rid[rol])
    for clave, p in spec["paneles"].items():
        i = por_slug[p["slug"]]
        meta = json.loads(api.get(f"/api/v1/dashboard/{i}")["result"]["json_metadata"] or "{}")
        excl = construir.exclusiones(spec, clave)
        for f in meta.get("native_filter_configuration", []):
            f["scope"]["excluded"] = sorted(graficos[g] for g in excl.get(f["id"], []))
        api.put(
            f"/api/v1/dashboard/{i}",
            {"roles": sorted(por_panel.get(p["slug"], [])), "json_metadata": json.dumps(meta)},
        )


MAILPIT = os.environ.get("MAILPIT_URL", "http://mailpit:8025")


def _extra(x: dict) -> dict:
    e = x.get("extra") or {}
    return json.loads(e) if isinstance(e, str) else e


class InformesHomonimos(ErrorApi):
    """Informes de paneles.yml que no se aplicaron porque ya hay uno hecho a mano con su nombre
    (los demás sí: «aplicados»)."""

    def __init__(self, nombres: list[str], aplicados: int):
        super().__init__(
            0,
            f"ya hay en Superset un informe hecho a mano con el nombre de {nombres}: no se toca; "
            "cambia el nombre en paneles.yml o en Superset",
        )
        self.aplicados = aplicados


def _gestionado_informe(x: dict) -> bool:
    return _extra(x).get("atlantida") == construir.MARCA_INFORME["atlantida"]


def informes(api: Api, spec: dict, graficos: dict[str, int]) -> int:
    """Alertas e informes de paneles.yml (construir.informes). Los de aplicar.py llevan la marca
    extra.atlantida y se identifican por nombre y tipo: el que existe se reemplaza en su sitio
    (PUT: conserva id e historial), el nuevo se crea, y el marcado que salió de paneles.yml (o
    cambió de tipo) se desactiva (desactivar, no eliminar). Los hechos a mano no se tocan nunca;
    si uno tiene el nombre de un informe de paneles.yml, ese no se aplica y al final se lanza
    InformesHomonimos. Propietario = usuario del actor: Superset ejecuta cada informe como su
    propietario; sin ese usuario no se crea (nunca a nombre de admin)."""
    cuerpos = construir.informes(spec)
    existentes = api.todos("report", "id,name,type,active,extra")
    if cuerpos:
        bd = next(
            d["id"]
            for d in api.todos("database", "id,database_name")
            if d["database_name"] == spec["base_de_datos"]["nombre"]
        )
        usuarios_ss = {u["username"]: u["id"] for u in api.todos("security/users", "id,username")}
    nuestros = {(r["name"], r["type"]): r["id"] for r in existentes if _gestionado_informe(r)}
    a_mano = {r["name"] for r in existentes if not _gestionado_informe(r)}
    homonimos, aplicados = [], set()
    for cuerpo in cuerpos:
        if cuerpo["name"] in a_mano:
            homonimos.append(cuerpo["name"])
            continue
        actor = cuerpo["owners"][0]
        if actor not in usuarios_ss:
            raise ErrorApi(0, f"informe «{cuerpo['name']}»: falta el usuario {actor} en Superset")
        cuerpo = cuerpo | {"chart": graficos[cuerpo["chart"]], "owners": [usuarios_ss[actor]]}
        if cuerpo["type"] == "Alert":
            cuerpo |= {
                "database": bd,
                "validator_config_json": json.loads(cuerpo["validator_config_json"]),
            }  # la API pide un objeto
        clave = (cuerpo["name"], cuerpo["type"])
        if clave in nuestros:
            api.put(f"/api/v1/report/{nuestros[clave]}", cuerpo)
        else:
            api.post("/api/v1/report/", cuerpo)
        aplicados.add(clave)
    for r in existentes:
        if _gestionado_informe(r) and r.get("active") and (r["name"], r["type"]) not in aplicados:
            if r["name"] not in homonimos:
                api.put(f"/api/v1/report/{r['id']}", {"active": False})
    if homonimos:
        raise InformesHomonimos(homonimos, len(aplicados))
    return len(aplicados)


def informes_o_aviso(api: Api, spec: dict, graficos: dict[str, int], estricto: bool) -> int:
    """Si Superset rechaza los informes (o uno choca con uno hecho a mano), make superset avisa y
    sigue (los paneles ya están); con --comprobar, falla."""
    try:
        return informes(api, spec, graficos)
    except ErrorApi as e:
        if estricto:
            raise
        print(
            f"AVISO: las alertas e informes de Superset no se aplicaron ({e}); los paneles sí.",
            file=sys.stderr,
        )
        return getattr(e, "aplicados", 0)


def _asuntos_en_mailpit() -> list[dict]:
    with urllib.request.urlopen(f"{MAILPIT}/api/v1/messages", timeout=10) as m:
        return json.loads(m.read()).get("messages") or []


def probar_informes(api: Api, spec: dict, graficos: dict[str, int], espera: float = 300.0) -> None:
    """Entrega real (perfil informes): un informe CSV temporal cada minuto, de datos (o del primer
    actor con una tabla en sus paneles); espera su correo en Mailpit y lo borra pase lo que pase."""
    actor, clave = next(
        (a, g)
        for a in sorted(spec["actores"], key=lambda a: a != "datos")
        if a != construir.ACTOR_HOTEL
        for p in construir._paneles_de_actor(spec, a)
        for fila in spec["paneles"][p]["filas"]
        for g in fila
        if spec["graficos"][g]["tipo"] == "tabla"
    )
    nombre = f"Prueba de entrega {secrets.token_hex(3)}"
    prueba = {"nombre": nombre, "tipo": "informe", "actor": actor, "cron": "* * * * *",
              "grafico": clave, "formato": "CSV"}  # fmt: skip
    (cuerpo,) = construir.informes({"actores": spec["actores"], "informes": [prueba]})
    usuarios_ss = {u["username"]: u["id"] for u in api.todos("security/users", "id,username")}
    if actor not in usuarios_ss:
        raise ErrorApi(0, f"falta el usuario {actor} en Superset")
    r = api.post(
        "/api/v1/report/", cuerpo | {"chart": graficos[clave], "owners": [usuarios_ss[actor]]}
    )
    try:
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            try:
                asuntos = _asuntos_en_mailpit()
            except (urllib.error.URLError, OSError):
                asuntos = []  # Mailpit aún arrancando: se reintenta hasta el plazo
            if any(nombre in x.get("Subject", "") for x in asuntos):
                print(f"Informe entregado en Mailpit: «{nombre}» ({actor}@atlantida.invalid).")
                return
            time.sleep(10)
        raise SystemExit(
            f"El informe «{nombre}» no llegó a Mailpit en {espera:.0f} s "
            "(make informes; docker compose logs superset-worker)."
        )
    finally:
        try:
            api.delete(f"/api/v1/report/{r['id']}")
        except (ErrorApi, urllib.error.URLError, OSError) as e:
            # Sin tapar el error de la prueba; lleva la marca, así que el próximo make superset
            # lo desactiva.
            print(
                f"AVISO: no se pudo borrar el informe temporal «{nombre}» ({e}); "
                "make superset lo desactivará.",
                file=sys.stderr,
            )


def claves_que_faltan(spec: dict) -> list[str]:
    """Variables de contraseña de usuario sin valor (se nombran, nunca se muestran valores)."""
    nombres = ["SUPERSET_ADMIN_PASSWORD"]
    nombres += [construir.variable_clave(u["username"]) for u in construir.usuarios(spec)]
    return [v for v in nombres if not os.environ.get(v)]


FUGA = "MAX(query_to_xml('select 1', true, false, '')::text)"


def _ids_de_datasets(admin: Api, spec: dict) -> dict[str, int]:
    """Id en Superset de cada dataset de la spec (por esquema y tabla); si falta alguno, error."""
    ds = {
        (d["schema"], d["table_name"]): d["id"]
        for d in admin.todos("dataset", "id,schema,table_name")
    }
    faltan = [k for k, x in spec["datasets"].items() if (x["esquema"], x["tabla"]) not in ds]
    if faltan:
        raise SystemExit(f"Superset no tiene los datasets {faltan}: aplica antes (make superset).")
    return {k: ds[(x["esquema"], x["tabla"])] for k, x in spec["datasets"].items()}


def _ids_de_graficos(admin: Api, spec: dict) -> dict[str, int]:
    """Id en Superset de cada gráfico de la spec (por título, únicos); si falta alguno, error."""
    por_titulo = {g["slice_name"]: g["id"] for g in admin.todos("chart", "id,slice_name")}
    faltan = [k for k, g in spec["graficos"].items() if g["titulo"] not in por_titulo]
    if faltan:
        raise SystemExit(f"Superset no tiene los gráficos {faltan}: aplica antes (make superset).")
    return {k: por_titulo[g["titulo"]] for k, g in spec["graficos"].items()}


def _recuento_por(dataset_id: int, col: str, expresion: str = "COUNT(*)") -> dict:
    """Consulta mínima por la API: una fila por valor de «col» (la RLS se aplica igual)."""
    return {
        "datasource": {"id": dataset_id, "type": "table"},
        "force": True,
        "result_format": "json",
        "result_type": "full",
        "queries": [
            {
                "columns": [col],
                "metrics": [{"expressionType": "SQL", "sqlExpression": expresion, "label": "n"}],
                "orderby": [],
                "row_limit": 1000,
            }
        ],
    }


def aviso_fila_opcional(dataset: str) -> str:
    """Aviso de un dataset con «filas_por_hotel: opcional» sin filas para alguna dirección de
    hotel. No nombra al usuario ni al hotel: diría qué hotel no tiene filas en el periodo."""
    return (
        f"una dirección de hotel no ve ninguna fila de {dataset} (filas por hotel opcionales): "
        "RLS sin comprobar ahí"
    )


def comprobar_rls(
    base: str,
    spec: dict,
    claves: dict[str, str],
    clave_admin: str,
    avisos: list[str] | None = None,
) -> list[str]:
    """Entra por la API como cada usuario de la spec (claves: su contraseña) y devuelve los
    problemas; vacío = todo bien:
    - cada usuario ve exactamente los paneles de sus roles (ningún otro);
    - cada dirección de hotel, en cada dataset suyo, pide el recuento por hotel (como haría
      Explore): solo debe ver su hotel, y sin filas no se ha comprobado nada (problema), salvo en
      un dataset con «filas_por_hotel: opcional», donde es un aviso (se añade a «avisos»);
    - y en cada gráfico de esos datasets, con sus filtros y su periodo, solo la columna de hotel:
      ninguna fila de otro hotel (sin filas es legítimo: el filtro del gráfico puede vaciarlo);
    - una métrica SQL con query_to_xml (SQL dentro de una cadena, que la RLS no filtra) debe
      recibir el rechazo de la función (400 «disallowed function»), no otro error."""
    problemas = []
    ids = _ids_de_datasets(Api(base, "admin", clave_admin), spec)
    datasets = construir.roles(spec)
    paneles = construir.paneles_de_rol(spec)
    for u in construir.usuarios(spec):
        if not claves.get(u["username"]):
            problemas.append(f"sin contraseña para {u['username']}: no se ha comprobado")
            continue
        api = Api(base, u["username"], claves[u["username"]], csrf=False)
        esperados = {s for r in u["roles"] for s in paneles.get(r, [])}
        vistos_paneles = {
            d["slug"] or f"panel id {d['id']}" for d in api.todos("dashboard", "id,slug")
        }
        if vistos_paneles != esperados:
            problemas.append(
                f"{u['username']} ve los paneles {sorted(vistos_paneles)}, no {sorted(esperados)}"
            )
        rol = next((r for r in u["roles"] if r.startswith("bi_hotel_")), None)
        if rol is None:
            continue
        hotel = rol.removeprefix("bi_hotel_").upper()
        for d in datasets[rol]:
            col = spec["datasets"][d]["hotel"]
            try:
                filas = api.post("/api/v1/chart/data", _recuento_por(ids[d], col))
            except ErrorApi as e:
                problemas.append(f"{u['username']} no puede consultar {d} ({e})")
                continue
            vistos = {f[col] for f in filas["result"][0]["data"]}
            suyos = construir.hoteles_visibles(spec, d, hotel)  # su hotel (y CADENA, si procede)
            if vistos - suyos:
                problemas.append(f"{u['username']} ve {sorted(vistos - suyos)} en {d}")
            elif not vistos and spec["datasets"][d].get("filas_por_hotel") == "opcional":
                aviso = aviso_fila_opcional(d)
                if avisos is not None and aviso not in avisos:
                    avisos.append(aviso)
            elif not vistos:  # sin filas no se ha comprobado nada: no cuenta como bien
                problemas.append(f"{u['username']} no ve ninguna fila de {d}: RLS sin comprobar")
            try:
                api.post("/api/v1/chart/data", _recuento_por(ids[d], col, FUGA))
                problemas.append(f"{u['username']} ejecuta query_to_xml en una métrica de {d}")
            except ErrorApi as e:
                # Solo vale el rechazo de la función; otro error (403, 500, columnas…) no
                # demuestra que la barrera funcione.
                if e.estado != 400 or "disallowed function" not in str(e):
                    problemas.append(
                        f"{u['username']}: query_to_xml en {d} sin el rechazo esperado ({e})"
                    )
        for g, x in spec["graficos"].items():
            if x["dataset"] not in datasets[rol]:
                continue
            col = spec["datasets"][x["dataset"]]["hotel"]
            q = construir.consulta_de(spec, g, ids[x["dataset"]])
            consulta = q["queries"][0]
            consulta.update(_recuento_por(0, col)["queries"][0])  # sus filtros y su periodo
            consulta["extras"] = {}
            for k in ("series_columns", "series_limit", "series_limit_metric", "order_desc"):
                consulta.pop(k, None)  # solo la columna de hotel: sin las series de una línea
            try:
                filas = api.post("/api/v1/chart/data", q)["result"][0]["data"]
            except ErrorApi as e:
                problemas.append(f"{u['username']} no puede consultar {g} ({e})")
                continue
            otros = {f[col] for f in filas} - construir.hoteles_visibles(spec, x["dataset"], hotel)
            if otros:
                problemas.append(f"{u['username']} ve {sorted(otros)} en {g}")
    return problemas


def _graficos_de_usuario(spec: dict, usuario: str) -> list[str]:
    """Gráficos de los paneles que ve «usuario» (por sus roles), en el orden de la spec."""
    u = next((u for u in construir.usuarios(spec) if u["username"] == usuario), None)
    if u is None:
        raise SystemExit(f"{usuario} no es un usuario de paneles.yml.")
    slugs = {s for r in u["roles"] for s in construir.paneles_de_rol(spec).get(r, [])}
    suyos = {
        g
        for p in spec["paneles"].values()
        if p["slug"] in slugs
        for fila in p["filas"]
        for g in fila
    }
    return [g for g in spec["graficos"] if g in suyos]


def medir(
    base: str,
    spec: dict,
    clave_admin: str,
    limite: float = 20.0,
    usuario: str | None = None,
    clave: str | None = None,
) -> dict[str, float]:
    """Segundos de cada gráfico con su consulta (consulta_de, force: sin caché de Superset), como
    admin; con «usuario» (y su clave), los gráficos de sus paneles con su sesión, es decir, con
    su seguridad por filas (una dirección de hotel). Un gráfico sin filas (reloj real o previsión
    fuera del periodo, tabla aún vacía) es legítimo y se mide igual; falla (SystemExit 1) si
    alguno da error o llega al límite."""
    import time

    admin = Api(base, "admin", clave_admin)
    ids = _ids_de_datasets(admin, spec)
    graficos = list(spec["graficos"]) if usuario is None else _graficos_de_usuario(spec, usuario)
    sesion = admin if usuario is None else Api(base, usuario, clave, csrf=False)
    tiempos: dict[str, float] = {}
    malos = []
    for g in graficos:
        x = spec["graficos"][g]
        t0 = time.monotonic()
        try:
            sesion.post("/api/v1/chart/data", construir.consulta_de(spec, g, ids[x["dataset"]]))
        except ErrorApi as e:
            malos.append(f"{g}: error {e}")
            continue
        finally:
            tiempos[g] = round(time.monotonic() - t0, 2)
        if tiempos[g] >= limite:
            malos.append(f"{g}: {tiempos[g]} s")
    if malos:
        print(
            f"Gráficos con error o por encima de {limite} s (bi_reader corta a los 60 s):\n  "
            + "\n  ".join(malos),
            file=sys.stderr,
        )
        raise SystemExit(1)
    return tiempos


def solo_retirar(spec: dict, almacen_caido: bool = False) -> bool:
    """Sin almacén no se importa ni se concede nada, pero sí se retira lo que paneles.yml ya no
    tiene (usuarios desactivados, roles sin permisos, paneles en borrador): solo quita acceso y no
    toca las reglas RLS. Si Superset no responde o falla a medias, lo dice en una línea y devuelve
    False (main sale con 1: hay que repetirlo). Superset guarda sus metadatos en el almacén: con
    almacen_caido, un 5xx o una conexión fallida se achacan a eso en la línea."""
    try:
        api = entrar_como_admin()
        vaciados, desactivados, recortados = retirar(api, spec)
        borradores = paneles_ajenos_a_borrador(api, spec)
    except (ErrorApi, urllib.error.URLError, OSError, KeyError) as e:
        # De la respuesta de Superset, solo el código de estado (nunca su cuerpo, GR27).
        if isinstance(e, ErrorApi):
            motivo = f"HTTP {e.estado}" if e.estado else str(e).removeprefix("0: ")
        else:
            motivo = e.reason if isinstance(e, urllib.error.URLError) else e
        sin_metadatos = almacen_caido and (
            e.estado >= 500 if isinstance(e, ErrorApi) else not isinstance(e, KeyError)
        )
        if sin_metadatos:
            print(
                f"Superset: no se pudo retirar lo que salió de paneles.yml ({motivo}: Superset "
                "guarda sus metadatos en el almacén, que no responde); repite make superset "
                "cuando el almacén responda."
            )
        else:
            print(
                f"Superset: no se pudo retirar lo que salió de paneles.yml ({motivo}); "
                "repite make superset."
            )
        return False
    if vaciados or desactivados or recortados or borradores:
        print(
            f"Superset: retirados de paneles.yml: roles sin permisos {vaciados or '-'}, "
            f"usuarios desactivados {desactivados or '-'}, "
            f"usuarios propios sin esos roles {recortados or '-'}, "
            f"paneles en borrador {borradores or '-'}."
        )
    return True


def _ya_aplicado(api: Api, spec: dict) -> bool:
    """Datasets, gráficos y paneles de la spec ya en Superset (sin tocar nada)."""
    try:
        ds = {(d["schema"], d["table_name"]) for d in api.todos("dataset", "schema,table_name")}
        graficos = {g["slice_name"] for g in api.todos("chart", "slice_name")}
        slugs = {p["slug"] for p in api.todos("dashboard", "slug")}
    except ErrorApi:
        return False
    return (
        all((x["esquema"], x["tabla"]) in ds for x in spec["datasets"].values())
        and all(g["titulo"] in graficos for g in spec["graficos"].values())
        and all(p["slug"] in slugs for p in spec["paneles"].values())
    )


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--spec", help="Por omisión, el paneles.yml montado de la copia de trabajo")
    a.add_argument("--semantica")
    a.add_argument(
        "--comprobar", action="store_true", help="Falla si algo no está aplicado (humo y CI)"
    )
    a.add_argument(
        "--medir",
        action="store_true",
        help="Mide los segundos de la consulta de cada gráfico (falla si alguno da error o pasa "
        "de --limite); si todo está ya importado, no vuelve a importar",
    )
    a.add_argument("--limite", type=float, default=20.0, help="Segundos por gráfico (20)")
    a.add_argument("--salida", help="Con --medir, escribe los tiempos en este JSON")
    a.add_argument(
        "--como",
        metavar="USUARIO",
        help="Con --medir, mide los gráficos de los paneles de ese usuario con su sesión (por "
        "ejemplo, director_tfn: con su seguridad por filas); su contraseña, de su variable",
    )
    a.add_argument(
        "--probar-informes",
        action="store_true",
        help="Perfil informes: crea un informe temporal cada minuto, espera su correo en Mailpit "
        "(hasta 5 min) y lo borra",
    )
    args = a.parse_args(argv)
    if args.como and not args.medir:
        a.error("--como solo vale con --medir")
    estricto = args.comprobar or args.medir
    ruta_spec, ruta_sem, ruta_propios = rutas_por_omision()
    if args.spec:  # con su paneles_propios.yml al lado, si lo hay (como construir.py)
        ruta_spec = Path(args.spec)
        ruta_propios = construir.propios_de(ruta_spec)
    ruta_sem = args.semantica or ruta_sem
    esperada = os.environ.get("ATLANTIDA_PANELES_SHA256")  # la de la copia (aplicar_superset.sh)
    try:
        huella = huella_de_paneles(ruta_spec, ruta_propios) if esperada else None
    except OSError as e:  # un fichero que no se puede leer: una línea, sin traza (F3)
        nombre = Path(e.filename).name if e.filename else "paneles.yml"
        raise SystemExit(f"{nombre}: no se puede leer ({e.strerror or e})") from None
    if esperada and esperada != huella:
        print(
            "Superset no ve tu platform/viz/superset/paneles.yml (este contenedor se creó sin "
            "montarlo): ejecuta make up, que lo recrea, y repite make superset. No se ha "
            "aplicado nada.",
            file=sys.stderr,
        )
        return 1
    try:
        spec = construir.cargar_spec(ruta_spec, ruta_propios)
        sem = construir.cargar(ruta_sem)
    except (ValueError, construir.yaml.YAMLError) as e:
        # Un paneles_propios.yml que no se une falla cerrado: una línea por motivo, sin traza y
        # sin aplicar nada (F3).
        raise SystemExit(str(e)) from None
    errores = construir.validar(spec, sem)
    if errores:  # antes de tocar el almacén o Superset: no se aplica nada (F3)
        cabecera = construir.no_cumple(ruta_spec, ruta_propios, sem)
        raise SystemExit(cabecera + "\n  " + "\n  ".join(errores))
    # El usuario de --como se valida antes de entrar en Superset (SystemExit si no está).
    if args.como and not _graficos_de_usuario(spec, args.como):
        print(f"Superset: {args.como} no tiene ningún gráfico que medir.", file=sys.stderr)
        return 1
    try:
        faltan = tablas_que_faltan(spec)
    except AlmacenNoResponde as e:
        print(f"Superset: el almacén no responde a bi_reader ({e}); se aplicará cuando responda.")
        retirado = solo_retirar(spec, almacen_caido=True)  # siempre, también con --comprobar
        return 1 if estricto or not retirado else 0
    if faltan:
        print(
            f"Superset: faltan {len(faltan)} tablas del almacén ({', '.join(faltan[:5])}"
            f"{'…' if len(faltan) > 5 else ''}); se aplicará tras make pipeline."
        )
        retirado = solo_retirar(spec)  # siempre, también con --comprobar
        return 1 if estricto or not retirado else 0
    # periodo por omisión de los paneles diarios: desde el último día con datos del almacén
    spec = construir.resolver_periodos(spec, ultimos_dias(spec))
    sin_clave = claves_que_faltan(spec)
    if sin_clave and esperada:
        # Desde make superset (aplicar_superset.sh pasa la huella y todas las del .env): faltan
        # en platform/.env, como la de un actor nuevo de paneles_propios.yml.
        raise SystemExit(
            f"Faltan las contraseñas {', '.join(sin_clave)} en platform/.env (un actor nuevo): "
            "ejecuta make -C platform up, que las genera si están en .env.example (si no, añádelas "
            "tú a platform/.env), y repite make -C platform superset."
        )
    if sin_clave:
        raise SystemExit(
            f"Faltan las contraseñas {', '.join(sin_clave)}: aplica con make superset "
            "(platform/scripts/aplicar_superset.sh se las pasa a aplicar.py; make up las genera "
            "en .env)."
        )
    clave_admin = os.environ["SUPERSET_ADMIN_PASSWORD"]
    api = entrar_como_admin()
    # --comprobar siempre aplica (idempotente): así retira lo que salió de paneles.yml y repone
    # lo que se haya desviado antes de comprobarlo. --medir solo, sin reimportar si ya está todo.
    n_informes = 0
    if args.comprobar or not args.medir or not _ya_aplicado(api, spec):
        cerrar_paneles_de_hotel(api)  # antes de que la importación añada nada a esos paneles
        heredados = (
            duenos_solo_admin(api)
            + roles_fuera_de_paneles(api, spec)
            + paneles_ajenos_a_borrador(api, spec)
        )
        if heredados:
            print(
                "Superset: paneles y gráficos de otro dueño pasan a ser solo del admin, y los "
                "paneles que no son de paneles.yml pierden los roles actor_* y bi_hotel_* y quedan "
                "en borrador (solo los ve el admin; no se borra nada):\n  " + "\n  ".join(heredados)
            )
        importar(api, spec, sem)
        ids, graficos = comprobar(api, spec)
        marcar_datos_nuevos(api, ids, time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        guardar_consultas(api, spec, ids, graficos)
        rid = roles_y_usuarios(api, spec, ids)
        paneles(api, spec, rid, graficos)
        n_informes = informes_o_aviso(api, spec, graficos, args.comprobar)
    else:  # --medir con todo ya importado: sin reimportar, pero ningún panel ajeno publicado
        borradores = paneles_ajenos_a_borrador(api, spec)
        if borradores:
            print(
                "Superset: los paneles que no son de paneles.yml quedan en borrador (solo los ve "
                "el admin; no se borra nada):\n  " + "\n  ".join(borradores)
            )
    if args.probar_informes:
        probar_informes(api, spec, _ids_de_graficos(api, spec))
    if args.comprobar:
        ids = _ids_de_datasets(api, spec)
        claves = {
            u["username"]: os.environ[construir.variable_clave(u["username"])]
            for u in construir.usuarios(spec)
        }
        avisos: list[str] = []
        problemas = (
            sobrantes_activos(api, spec)
            + comprobar_estado(api, spec, ids)
            + comprobar_sql_lab(api, spec)
            + comprobar_permisos(api, spec)
            + comprobar_rls(BASE, spec, claves, clave_admin, avisos=avisos)
        )
        if avisos:
            print("Superset: AVISO:\n  " + "\n  ".join(avisos))
        if problemas:
            print("Superset: la seguridad por filas NO se cumple:\n  " + "\n  ".join(problemas))
            return 1
        print("Superset: cada dirección de hotel solo ve su hotel y cada usuario solo sus paneles.")
    if args.medir:
        clave = os.environ.get(construir.variable_clave(args.como)) if args.como else None
        tiempos = medir(BASE, spec, clave_admin, args.limite, args.como, clave)
        lento = max(tiempos, key=tiempos.get)
        de = f" de {args.como}" if args.como else ""
        print(
            f"Superset: {len(tiempos)} gráficos{de} por debajo de {args.limite:g} s "
            f"(el más lento, {lento}: {tiempos[lento]} s)."
        )
        if args.salida:
            Path(args.salida).write_text(
                json.dumps(tiempos, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        return 0
    print(
        f"Superset al día: {len(spec['datasets'])} datasets, {len(spec['graficos'])} gráficos, "
        f"{len(spec['paneles'])} paneles, {len(construir.usuarios(spec))} usuarios "
        "(cada contraseña, en su variable SUPERSET_<USUARIO>_PASSWORD de tu .env) "
        f"y {n_informes} alertas e informes (se ejecutan con make informes)."
    )
    return 0


def ejecutar(argv=None) -> int:
    """main con los errores de Superset en una línea y salida 1 (sin traza)."""
    try:
        return main(argv)
    except ErrorApi as e:
        # Lo que quede a medias falla cerrado: los paneles de hotel sin roles y ningún permiso de
        # dataset sin su regla RLS; la siguiente ejecución lo completa.
        print(f"ERROR de la API de Superset {e}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"ERROR: Superset no responde en {BASE} ({e.reason}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(ejecutar())
