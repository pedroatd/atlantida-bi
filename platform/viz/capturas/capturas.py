"""Capturas automatizadas de los paneles (especificación §6: «comprobar los dashboards con
capturas automatizadas»). Entra en Superset como cada actor, abre cada panel que puede ver, espera
a que se dibujen los gráficos, busca errores visibles y guarda una captura de página completa;
comprueba que un director de hotel no abre un panel ajeno. Las capturas NUNCA se añaden a git
(muestran resultados): van al directorio de salida o a los artefactos privados de CI.

Error es lo que cada aplicación muestra como tal (un aviso de error, un texto de error conocido,
una petición de datos que falla, un número grande que sale «N/A»), un gráfico que sigue el
periodo y sale vacío («No results were returned for this query»: tras el ciclo completo todos
tienen filas) o una petición de datos sin el periodo del panel. Otros vacíos (reloj real,
previsión, una tabla aún sin filas) son legítimos y se informan como aviso."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

RAIZ = Path(__file__).resolve().parents[3]
# Textos de error que Superset 6.1 muestra, en inglés y en español (paquete de idioma de la imagen,
# comprobado en su messages.po). Solo se buscan en las páginas de Superset.
ERRORES_SUPERSET = (
    "Unexpected error",
    "Error inesperado",
    "Traceback",
    "Internal Server Error",
    "No hay datos todavía",
    "Error de la consulta",
    "Data error",
    "Network error",
    "Timeout error",
    "There is no chart definition associated with this component",
    "Sorry, something went wrong",
    # número grande sin valor con el periodo por omisión (rango inmaduro o sin cierre contable)
    "No data after filtering or data is NULL",
    # las mismas con el paquete de idioma español de la imagen (idioma.py; «Data error» y
    # «Page not found» no están traducidas en Superset 6.1)
    "Error en la red",
    "Error de tiempo de espera",
    "No hay ninguna definición de gráfico asociada",
    "Lo sentimos, se ha producido un error",
    "No se han encontrado datos después del filtro",
)
ERRORES_VISIBLES = ERRORES_SUPERSET
# Lo que no se ha dibujado aún tiene alguno de estos selectores en el DOM.
CARGANDO = '[data-test="loading-indicator"], .loading'
# Con Dash, captura además sus tres pestañas (capturar_dash). Sus avisos (role="alert" de app.py,
# y la nota de clase aviso-datos con lo de datos.py y paleta.py): algunos son genéricos («no son
# válidos») y podrían salir en los datos de un panel de Superset, así que solo se buscan en Dash.
AVISO_DASH = ".aviso-datos"
ERRORES_DASH = (
    "Traceback",
    "Internal Server Error",
    "El almacén no responde",
    "El almacén aún no tiene los marts",
    "El almacén rechaza la clave",
    "El almacén aún no tiene periodos calculados",
    "El almacén tarda más de 60 s",
    "El almacén respondió con un error",
    "No se encuentra la paleta",
    "Sin datos del año evaluado",
    "no es un número",
    "no son válidos",
)
ERRORES_VISIBLES = tuple(dict.fromkeys(ERRORES_SUPERSET + ERRORES_DASH))
CARGANDO += ', [data-dash-is-loading="true"]'
VACIO = ("No results were returned for this query", "No se obtuvieron resultados")
ESPERA_MS = 120_000
ESPERA_LOGIN_MS = 30_000  # cabe un reintento dentro del límite del paso de CI
# Avisos del formulario de login (FAB los muestra como alertas) y los de credenciales.
AVISO_LOGIN = ".alert, [role=alert]"
CREDENCIALES = re.compile(r"invalid login|incorrect|no válid|credencial|contraseña", re.IGNORECASE)
PANEL_S = 300  # límite total para dibujar un panel (todas sus esperas juntas)
ALTO_MAX = 16_000  # alto máximo de la ventana; un panel más alto sale cortado (se avisa)
# Lo que deja en su recuadro un gráfico dibujado: ECharts (canvas), tabla o número grande.
DIBUJO = "canvas, table, .header-line, .superset-legacy-chart-big-number"
# Sin los selectores de CARGANDO en el DOM, el gráfico ya se ha dibujado (o ha fallado).


class SinAcceso(RuntimeError):
    """No se pudo entrar en Superset (nunca lleva la contraseña en el mensaje)."""


def _mensaje(e: BaseException) -> str:
    """Tipo y primera línea del mensaje (también con un mensaje vacío)."""
    return f"{type(e).__name__}: {(str(e).splitlines() or [''])[0]}"


def errores_en_texto(texto: str, errores: tuple[str, ...] = ERRORES_VISIBLES) -> list[str]:
    return [e for e in errores if e in texto]


def _construir():
    s = importlib.util.spec_from_file_location(
        "construir", RAIZ / "platform" / "viz" / "superset" / "construir.py"
    )
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def cargar_paneles(directorio: Path = RAIZ / "platform" / "viz" / "superset") -> dict:
    """paneles.yml con el paneles_propios.yml de su carpeta, si lo hay (F8): las capturas entran
    también como los usuarios de tus paneles."""
    c = _construir()
    spec = directorio / "paneles.yml"
    return c.cargar_spec(spec, c.propios_de(spec))


class _Peticiones:
    """Peticiones de datos en curso y las que fallan (las de las URL con alguna de sus «marcas»,
    como chart/data de Superset)."""

    def __init__(self, pagina, marcas: tuple[str, ...]):
        self.pagina, self.marcas, self.en_curso, self.fallos = pagina, marcas, set(), []
        self.consultas: dict = {}  # slice_id → (granularity, time_range) de chart/data
        self._oyentes = {
            "request": self._inicio,
            "response": self._respuesta,
            "requestfinished": self._fin,
            "requestfailed": self._fallo,
        }
        for evento, f in self._oyentes.items():
            pagina.on(evento, f)

    def cerrar(self) -> None:
        for evento, f in self._oyentes.items():
            self.pagina.remove_listener(evento, f)

    def _es(self, url: str) -> bool:
        return any(m in url for m in self.marcas)

    def _inicio(self, r):
        if self._es(r.url):
            self.en_curso.add(r)
            if "/api/v1/chart/data" in r.url and r.method == "POST":
                try:
                    cuerpo = json.loads(r.post_data or "{}")
                    q = (cuerpo.get("queries") or [{}])[0]
                    gid = (cuerpo.get("form_data") or {}).get("slice_id")
                    self.consultas[gid] = (q.get("granularity"), q.get("time_range"))
                except (ValueError, AttributeError):
                    pass

    def _respuesta(self, r):
        if self._es(r.url) and r.status >= 400:
            self.fallos.append(f"{r.request.method} {r.url.split('?')[0]} → {r.status}")

    def _fin(self, r):
        self.en_curso.discard(r)

    def _fallo(self, r):
        if self._es(r.url):
            self.en_curso.discard(r)
            self.fallos.append(f"{r.method} {r.url.split('?')[0]} → {r.failure}")

    def tomar_fallos(self) -> list[str]:
        f, self.fallos = self.fallos, []
        return f

    def tomar_consultas(self) -> dict:
        c, self.consultas = self.consultas, {}
        return c


def _esperar_quietud(pagina, peticiones: _Peticiones, hasta: float | None = None) -> None:
    """Espera (acotada) a que no quede ninguna petición de datos en curso ni indicador de carga
    durante medio segundo seguido. Sondea; nunca es una pausa fija sin condición. `hasta`: límite
    absoluto (time.monotonic) del panel entero; sin él, ESPERA_MS desde ahora."""
    limite = min(hasta or float("inf"), time.monotonic() + ESPERA_MS / 1000)
    quieto_desde = None
    while time.monotonic() < limite:
        ocupado = bool(peticiones.en_curso) or pagina.locator(CARGANDO).count() > 0
        if ocupado:
            quieto_desde = None
        elif quieto_desde is None:
            quieto_desde = time.monotonic()
        elif time.monotonic() - quieto_desde >= 0.5:
            return
        pagina.wait_for_timeout(100)
    raise TimeoutError("la página no terminó de cargar a tiempo")


def _motivo_login(pagina) -> tuple[str, bool]:
    """Por qué no se entró, sin datos sensibles: la ruta final y el aviso del formulario, si lo
    hay. El segundo valor dice si el aviso es de credenciales (reintentar no serviría)."""
    try:
        ruta = urlsplit(pagina.url).path or pagina.url
        avisos = [t.strip() for t in pagina.locator(AVISO_LOGIN).all_inner_texts() if t.strip()]
    except Exception:  # noqa: BLE001 (la página puede haberse cerrado)
        return "sin estado de la página", False
    if avisos:
        aviso = " ".join(avisos)[:120]
        return f"en {ruta}, aviso del formulario: «{aviso}»", bool(CREDENCIALES.search(aviso))
    return f"en {ruta}, sin respuesta en {ESPERA_LOGIN_MS // 1000} s", False


def _entrar(pagina, base: str, usuario: str, clave: str, salida=None, avisar=None) -> None:
    """Entra con el formulario. Antes de enviarlo espera a que la página de login deje de pedir
    nada: una petición suya pendiente (el paquete de idioma, el registro de eventos) que vuelve
    después del login trae una sesión anónima que pisa la recién abierta. Después comprueba que
    la sesión sigue viva (/api/v1/me/). Si aun así no entra,
    lo anota (con una captura del formulario, con la contraseña enmascarada) y reintenta una
    vez tras 30 s, salvo que el formulario diga que las credenciales no valen."""
    avisar = avisar or (lambda m: print(m, file=sys.stderr))
    for intento in (1, 2):
        try:
            pagina.goto(f"{base}/login/", wait_until="networkidle", timeout=ESPERA_LOGIN_MS)
            pagina.fill("input[name=username], #username", usuario)
            pagina.fill("input[type=password]", clave)
            pagina.click("button[type=submit]")
            pagina.wait_for_url(lambda u: "/login" not in u, timeout=ESPERA_LOGIN_MS)
            pagina.wait_for_load_state("networkidle", timeout=ESPERA_LOGIN_MS)
            if pagina.request.get(f"{base}/api/v1/me/").status == 200:
                return
            motivo, credenciales = "sesión perdida justo después de entrar", False
        except Exception:  # noqa: BLE001 (el mensaje de Playwright podría llevar lo tecleado)
            motivo, credenciales = _motivo_login(pagina)
        if salida is not None:
            try:
                pagina.screenshot(path=str(Path(salida) / f"login-{usuario}-{intento}.png"))
            except Exception:  # noqa: BLE001
                pass
        if credenciales or intento == 2:
            raise SinAcceso(f"{usuario} no pudo entrar en Superset ({motivo})")
        avisar(f"aviso: {usuario} no entró en Superset al primer intento ({motivo}); se reintenta")
        pagina.context.clear_cookies()
        pagina.wait_for_timeout(30_000)


def _ver_todo(pagina, peticiones: _Peticiones, hasta: float) -> None:
    """Superset solo dibuja los gráficos que han estado a la vista: los recorre uno a uno y espera
    a cada uno (todo dentro del límite del panel)."""
    for h in pagina.locator(".dashboard-component-chart-holder").all():
        h.scroll_into_view_if_needed(timeout=max(1, int((hasta - time.monotonic()) * 1000)))
        _esperar_quietud(pagina, peticiones, hasta)
    pagina.evaluate("window.scrollTo(0, 0)")
    _esperar_quietud(pagina, peticiones, hasta)


def _abrir_entero(pagina, url: str, peticiones: _Peticiones) -> bool:
    """Abre el panel con la ventana tan alta como el panel entero (medido en una primera carga),
    para que la captura no cambie el tamaño de la ventana: si cambia con el panel ya dibujado,
    Superset vuelve a montar la rejilla y la captura de un panel largo sale en blanco (visto con
    el de revenue, de unos 4900 px, en Superset 6.1). Devuelve False si el panel no cabe en la
    ventana (la captura sale cortada). Todo en PANEL_S como máximo."""
    hasta = time.monotonic() + PANEL_S
    pagina.goto(url)
    pagina.wait_for_selector(".dashboard-component-chart-holder", timeout=ESPERA_MS)
    _ver_todo(pagina, peticiones, hasta)
    alto = int(pagina.evaluate("document.documentElement.scrollHeight"))
    if alto > pagina.viewport_size["height"]:
        ancho = pagina.viewport_size["width"]
        # margen: con la ventana alta, la barra lateral de filtros alarga algo la página
        pagina.set_viewport_size({"width": ancho, "height": min(alto + 200, ALTO_MAX)})
        pagina.goto(url)
        pagina.wait_for_selector(".dashboard-component-chart-holder", timeout=ESPERA_MS)
        _ver_todo(pagina, peticiones, hasta)
    return _fondo_de_los_graficos(pagina) <= pagina.viewport_size["height"]


def _fondo_de_los_graficos(pagina) -> float:
    """Dónde acaba el último gráfico (px desde arriba de la página): la página en sí crece con la
    ventana (barra lateral de filtros), así que se mide lo que importa, que entren los gráficos."""
    return pagina.evaluate(
        """Math.max(0, ...[...document.querySelectorAll('.dashboard-component-chart-holder')]
             .map(h => h.getBoundingClientRect().bottom + window.scrollY))"""
    )


def _titulo(holder) -> str:
    t = holder.locator('.header-title, [data-test="editable-title"]')
    texto = t.first.inner_text() if t.count() else holder.inner_text()
    return (texto.strip().splitlines() or ["?"])[0]


# La página de Superset para un panel sin permiso, en inglés o con el paquete de idioma de la
# imagen (idioma.py traduce static/assets/404.html).
NO_ENCONTRADA = re.compile(r"Page not found|Página no encontrada")


def rango_del_filtro(meta: dict) -> str | None:
    """Periodo por omisión del filtro de periodo de un panel (json_metadata de Superset)."""
    for f in meta.get("native_filter_configuration") or []:
        if f.get("filterType") == "filter_time":
            return ((f.get("defaultDataMask") or {}).get("filterState") or {}).get("value")
    return None


class _Panel:
    """Lo que paneles.yml dice de un panel: cuántos gráficos, cuáles siguen el periodo y cuáles
    pueden salir vacíos sin error (datasets con «filas_por_hotel: opcional»). El periodo es el
    que Superset tiene en el filtro del panel (rango, calculado por aplicar.py en los paneles con
    «periodo») o, sin él, el de paneles.yml."""

    def __init__(self, spec: dict, slug: str, rango: str | None = None):
        c = _construir()
        clave = next(k for k, p in spec["paneles"].items() if p["slug"] == slug)
        graficos = [g for fila in spec["paneles"][clave]["filas"] for g in fila]
        self.n = len(graficos)
        self.con_periodo = {
            spec["graficos"][g]["titulo"] for g in graficos if c.sigue_periodo(spec, g)
        }
        self.vacio_posible = {
            spec["graficos"][g]["titulo"]
            for g in graficos
            if spec["datasets"][spec["graficos"][g]["dataset"]].get("filas_por_hotel")
        }
        self.rango = rango or c.rango_de_panel(spec, spec["paneles"][clave])


def _comprobar_periodo(donde: str, panel: _Panel, consultas: dict, titulos: dict) -> list[str]:
    """Las peticiones de datos que hizo el panel, gráfico a gráfico (slice_id → título): cada
    gráfico que sigue el periodo lo pide con su columna temporal y el periodo por omisión, y
    ninguno de los demás lo pide (un gráfico que lo pierde y otro que lo gana no se compensan)."""
    errores = []
    for gid, (granularidad, periodo) in consultas.items():
        titulo = titulos.get(gid, f"gráfico {gid}")
        if titulo in panel.con_periodo:
            if not granularidad or periodo != panel.rango:
                errores.append(
                    f"{donde}: «{titulo}» debe pedir el periodo {panel.rango} con su columna "
                    f"temporal y pide {periodo!r} sobre {granularidad!r}"
                )
        elif periodo not in (None, "No filter"):
            errores.append(f"{donde}: «{titulo}» no sigue el periodo y pide {periodo!r}")
    pedidos = {titulos.get(g) for g in consultas}
    for titulo in sorted(panel.con_periodo - pedidos):
        errores.append(f"{donde}: «{titulo}» no pidió sus datos")
    return errores


def _rango_en_superset(pagina, base: str, slug: str) -> str | None:
    """Periodo por omisión del panel tal como lo aplicó aplicar.py (None si no se puede leer)."""
    try:
        r = pagina.request.get(f"{base}/api/v1/dashboard/{slug}")
        if not r.ok:
            return None
        return rango_del_filtro(json.loads(r.json()["result"]["json_metadata"] or "{}"))
    except Exception:  # noqa: BLE001 (sin rango, el de paneles.yml: la comprobación lo dirá)
        return None


def _titulos(pagina, base: str, slug: str) -> dict:
    """slice_id → título de los gráficos del panel (API de Superset, con la sesión del actor)."""
    r = pagina.request.get(f"{base}/api/v1/dashboard/{slug}/charts")
    if not r.ok:
        raise RuntimeError(f"la lista de gráficos del panel dio {r.status}")
    return {c["id"]: c["slice_name"] for c in r.json()["result"]}


def capturar_superset(
    pagina,
    base: str,
    usuario: str,
    clave: str,
    slugs: list[str],
    salida: Path,
    spec: dict | None = None,
    avisos: list[str] | None = None,
) -> list[str]:
    """Errores visibles en los paneles `slugs` de `usuario` (y una captura por panel). Con `spec`
    (paneles.yml) comprueba además el número de gráficos, el periodo de cada petición y que
    ningún gráfico que sigue el periodo salga vacío; `avisos` recibe los demás vacíos y las
    capturas cortadas."""
    errores = []
    ventana = dict(pagina.viewport_size)
    peticiones = _Peticiones(pagina, ("/api/v1/chart/data",))
    try:
        _entrar(pagina, base, usuario, clave, salida)
        for slug in slugs:
            errores += _un_panel(pagina, base, usuario, slug, salida, spec, avisos, peticiones)
            pagina.set_viewport_size(ventana)
    finally:
        peticiones.cerrar()
        pagina.set_viewport_size(ventana)
        pagina.context.clear_cookies()
    return errores


def _un_panel(pagina, base, usuario, slug, salida, spec, avisos, peticiones) -> list[str]:
    donde, errores = f"{usuario}/{slug}", []
    panel = _Panel(spec, slug, _rango_en_superset(pagina, base, slug)) if spec else None
    peticiones.tomar_consultas()
    peticiones.tomar_fallos()
    try:
        cabe = _abrir_entero(pagina, f"{base}/superset/dashboard/{slug}/?standalone=0", peticiones)
        if not cabe and avisos is not None:
            avisos.append(f"{donde}: no cabe en {ALTO_MAX} px de alto; la captura sale cortada")
    except Exception as e:  # noqa: BLE001
        errores.append(f"{donde}: no se dibujó ({_mensaje(e)})")
    holders = pagina.locator(".dashboard-component-chart-holder").all()
    if panel and len(holders) != panel.n:
        errores.append(f"{donde}: {len(holders)} gráficos en pantalla, se esperaban {panel.n}")
    texto = pagina.inner_text("body")
    errores += [f"{donde}: {e}" for e in errores_en_texto(texto, ERRORES_SUPERSET)]
    errores += [f"{donde}: datos {f}" for f in peticiones.tomar_fallos()]
    if panel:
        consultas = peticiones.tomar_consultas()
        try:
            errores += _comprobar_periodo(donde, panel, consultas, _titulos(pagina, base, slug))
        except Exception as e:  # noqa: BLE001
            errores.append(f"{donde}: no se pudo comprobar el periodo ({_mensaje(e)})")
    for h in holders:
        vacio = any(v in h.inner_text() for v in VACIO)
        titulo = _titulo(h)
        if h.locator(".ant-alert-error").count():
            errores.append(f"{donde}: aviso de error en «{titulo}»")
        elif not vacio and not h.locator(DIBUJO).count():
            errores.append(f"{donde}: «{titulo}» no se ha dibujado")
        elif vacio and panel and titulo in panel.con_periodo - panel.vacio_posible:
            # tras el ciclo completo todo gráfico del periodo simulado tiene filas: vacío es
            # que el periodo no llega bien (o el almacén no tiene ese año)
            errores.append(f"{donde}: «{titulo}» sigue el periodo y sale vacío")
        elif vacio and avisos is not None:
            avisos.append(f"{donde}: «{titulo}» sin filas")
    # números grandes (big_number_total) con el periodo por omisión: nunca «N/A»
    errores += [
        f"{donde}: número grande «{x.strip()}»"
        for x in pagina.locator(".header-line").all_inner_texts()
        if x.strip() in ("N/A", "NaN", "")
    ]
    # sin full_page: la ventana ya mide lo que el panel (full_page la redimensionaría y
    # Superset, al volver a montar la rejilla, deja en blanco los paneles largos)
    pagina.screenshot(path=str(salida / f"superset-{usuario}-{slug}.png"))
    return errores


def abre_panel(pagina, base: str, slug: str) -> str:
    """«abre» si llega a dibujarse algún gráfico del panel `slug` con la sesión actual; «no» solo
    con la señal explícita de Superset 6.1 para un panel sin permiso (DASHBOARD_RBAC): la página
    «Page not found» y el 403/404 de la API del panel; cualquier otra cosa (tarda, redirige al
    inicio de sesión…) es «indeterminado», que cuenta como error."""
    pagina.goto(f"{base}/superset/dashboard/{slug}/")
    grafico = pagina.locator(".dashboard-component-chart-holder")
    no_existe = pagina.get_by_text(NO_ENCONTRADA)
    try:
        grafico.or_(no_existe).first.wait_for(timeout=30_000)
    except Exception:  # noqa: BLE001
        return "indeterminado"
    if grafico.count():
        return "abre"
    api = pagina.request.get(f"{base}/api/v1/dashboard/{slug}")
    return "no" if no_existe.count() and api.status in (403, 404) else "indeterminado"


PESTANAS = (
    ("scorecard", "Scorecard", "#grafico-indices .main-svg"),
    # la tabla del escenario (o su aviso) llega con la respuesta del callback
    ("whatif", "What-if", "#tabla-whatif table, #tabla-whatif [role=alert]"),
    ("informe", "Informe", "[role=article]"),
)


def capturar_dash(pagina, base: str, salida: Path) -> list[str]:
    errores = []
    peticiones = _Peticiones(pagina, ("/_dash-update-component", "/_dash-layout"))
    try:
        pagina.goto(base)
        pagina.wait_for_selector(f"#grafico-indices, {AVISO_DASH}", timeout=ESPERA_MS)
        if not pagina.locator("#grafico-indices").count():  # sin almacén o sin paleta: el aviso
            avisos = pagina.locator(f"{AVISO_DASH}:visible").all_inner_texts()
            errores += [f"dash: aviso «{t.strip()}»" for t in avisos]
            pagina.screenshot(path=str(salida / "dash-aviso.png"), full_page=True)
            return errores
        for nombre, pestana, listo in PESTANAS:
            pagina.get_by_text(pestana, exact=True).first.click()  # Dash 4.4: sin role="tab"
            try:
                pagina.locator(listo).first.wait_for(state="visible", timeout=ESPERA_MS)
                _esperar_quietud(pagina, peticiones)
            except Exception as e:  # noqa: BLE001
                errores.append(f"dash/{nombre}: no se dibujó ({type(e).__name__})")
            texto = pagina.inner_text("body")
            errores += [f"dash/{nombre}: {e}" for e in errores_en_texto(texto, ERRORES_DASH)]
            errores += [f"dash/{nombre}: petición {f}" for f in peticiones.tomar_fallos()]
            alertas = [
                t for t in pagina.locator("[role=alert]:visible").all_inner_texts() if t.strip()
            ]
            errores += [f"dash/{nombre}: aviso «{t.strip()}»" for t in alertas]
            pagina.screenshot(path=str(salida / f"dash-{nombre}.png"), full_page=True)
    finally:
        peticiones.cerrar()
    return errores


def _acceso_del_director(pagina, base, clave, paneles, spec, salida) -> list[str]:
    """director_tfn abre su panel (control: la misma espera sí ve un panel permitido) y recibe la
    señal explícita de «sin permiso» en cada panel ajeno."""
    errores = []
    _entrar(pagina, base, "director_tfn", clave["director_tfn"], salida)
    try:
        propios = set(paneles["bi_hotel_tfn"])
        for slug in sorted(propios):
            if abre_panel(pagina, base, slug) != "abre":
                errores.append(f"director_tfn no abre su propio panel {slug}")
        for slug in sorted({p["slug"] for p in spec["paneles"].values()} - propios):
            estado = abre_panel(pagina, base, slug)
            if estado != "no":
                errores.append(f"director_tfn en el panel ajeno {slug}: {estado}")
            if slug == "direccion":
                pagina.screenshot(path=str(salida / "superset-director_tfn-sin-acceso.png"))
    finally:
        pagina.context.clear_cookies()
    return errores


def main(argv=None) -> int:
    from playwright.sync_api import sync_playwright

    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument(
        "--superset", default=f"http://127.0.0.1:{os.environ.get('SUPERSET_PORT', '8088')}"
    )
    a.add_argument("--dash", default=f"http://127.0.0.1:{os.environ.get('DASH_PORT', '8050')}")
    a.add_argument("--salida", required=True)
    args = a.parse_args(argv)
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)
    c = _construir()
    try:
        spec = cargar_paneles()
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    paneles = c.paneles_de_rol(spec)
    faltan = [c.variable_clave(u["username"]) for u in c.usuarios(spec)
              if not os.environ.get(c.variable_clave(u["username"]))]  # fmt: skip
    if faltan:
        print(f"ERROR: faltan en el entorno {', '.join(faltan)} (están en .env).", file=sys.stderr)
        return 1
    clave = {u["username"]: os.environ[c.variable_clave(u["username"])] for u in c.usuarios(spec)}
    errores, avisos = [], []
    with sync_playwright() as p:
        nav = p.chromium.launch()

        def con_pagina(hacer):
            # Una página (y un contexto: sus cookies) nueva por usuario: una petición que aún
            # vuelve de la página anterior no puede pisar la sesión del siguiente.
            pagina = nav.new_page(viewport={"width": 1600, "height": 1000}, locale="es-ES")
            # El registro de eventos de Superset (también el que la página de login envía al
            # salir, aún anónimo) podría volver después del login con una sesión anónima que
            # pisa la nueva: las capturas no lo necesitan.
            pagina.route("**/superset/log/**", lambda ruta: ruta.abort())
            try:
                return hacer(pagina)
            finally:
                pagina.close()

        try:
            for u in c.usuarios(spec):
                nombre = u["username"]
                if nombre.startswith("director_") and nombre != "director_tfn":
                    # un director basta para la captura; la RLS de todos: aplicar.py --comprobar
                    continue
                slugs = sorted({s for r in u["roles"] for s in paneles.get(r, [])})
                try:
                    errores += con_pagina(
                        lambda pg, n=nombre, sl=slugs: capturar_superset(
                            pg, args.superset, n, clave[n], sl, salida, spec, avisos
                        )
                    )
                except Exception as e:  # noqa: BLE001 (se apunta y se sigue con los demás)
                    errores.append(f"{nombre}: {_mensaje(e)}")
            try:
                errores += con_pagina(
                    lambda pg: _acceso_del_director(pg, args.superset, clave, paneles, spec, salida)
                )
            except Exception as e:  # noqa: BLE001
                errores.append(f"director_tfn: {_mensaje(e)}")
            try:
                errores += con_pagina(lambda pg: capturar_dash(pg, args.dash, salida))
            except Exception as e:  # noqa: BLE001
                errores.append(f"dash: {_mensaje(e)}")
        finally:
            nav.close()
    for x in avisos:
        print(f"aviso: {x}")
    for e in errores:
        print(f"ERROR: {e}", file=sys.stderr)
    print(resumen(len(list(salida.glob("*.png"))), salida, errores),
          file=sys.stderr if errores else sys.stdout)  # fmt: skip
    return 1 if errores else 0


def resumen(n: int, salida: Path, errores: list[str]) -> str:
    """La última línea: cuántas capturas y, si hay errores, cuántos (sale con 1)."""
    cuantas = f"{n} {'captura' if n == 1 else 'capturas'} en {salida}"
    if not errores:
        return f"{cuantas}."
    return (f"{cuantas}, con {len(errores)} "
            f"{'error' if len(errores) == 1 else 'errores'} (las líneas ERROR de arriba): "
            "termina con error")  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
