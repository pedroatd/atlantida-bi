"""Comprobación de Dash contra el almacén de verdad (la usa la prueba de humo, dentro del
contenedor dash: python -m atlantida_dash.comprobar). Lee con bi_reader, como la aplicación, y
comprueba que:
- el almacén trae el logro, los criterios y los KPI anuales de la cadena;
- la página responde con sus tres pestañas (scorecard, what-if e informe) y sin avisos;
- el what-if responde por HTTP con un gráfico y sus tablas;
- sin cambios en los deslizadores, el what-if da el mismo índice, semáforo y guardarraíles que el
  scorecard del almacén para cada objetivo (también si algún guardarraíl no se cumple): en
  proceso y en la respuesta HTTP del callback (el gráfico y la tabla que recibe el navegador).
Salida 0 si todo está bien; 1 con una línea por problema. Nunca imprime la clave de bi_reader."""

from __future__ import annotations

import json
import math
import sys
import urllib.error
import urllib.request

from atlantida_def import cargar_definicion

from . import app as aplicacion
from . import datos as datos_mod
from . import scorecard, whatif

URL = "http://127.0.0.1:8050"


def paridad(d, x, ambito: str = "CADENA") -> tuple[list[str], list[str]]:
    """(problemas, objetivos con algún guardarraíl incumplido) del what-if sin cambios frente al
    scorecard del almacén."""
    res = {
        r.objetivo: r
        for r in whatif.evaluar(
            d, whatif.actuales(x, ambito), whatif.Escenario(), whatif.bases(x, ambito)
        )
    }
    problemas, incumplidos = [], []
    for t in scorecard.tarjetas(x.logro, ambito=ambito):
        r = res.get(t.objetivo_id)
        if r is None:
            problemas.append(f"el what-if no evalúa {t.objetivo_id}")
            continue
        if t.guardarrailes_ok is False:
            incumplidos.append(t.objetivo_id)
        mismos_indices = (r.indice is None) == (t.indice is None) and (
            r.indice is None or math.isclose(r.indice, t.indice, abs_tol=1e-9)
        )
        if (
            not mismos_indices
            or r.semaforo != t.semaforo
            or r.guardarrailes_ok != t.guardarrailes_ok
        ):
            problemas.append(
                f"{t.objetivo_id}: what-if sin cambios ({r.indice}, {r.semaforo}, guardarraíles "
                f"{r.guardarrailes_ok}) distinto del scorecard ({t.indice}, {t.semaforo}, "
                f"guardarraíles {t.guardarrailes_ok})"
            )
    if not res:
        problemas.append("el what-if no evalúa ningún objetivo")
    return problemas, incumplidos


def _buscar(nodo, id_: str):
    """Componente con ese id en el árbol JSON del layout de Dash."""
    if isinstance(nodo, dict):
        if nodo.get("props", {}).get("id") == id_:
            return nodo
        nodos = nodo.values()
    elif isinstance(nodo, list):
        nodos = nodo
    else:
        return None
    for n in nodos:
        r = _buscar(n, id_)
        if r is not None:
            return r
    return None


def _filas(nodo) -> list[list[str]]:
    """Filas (textos de sus celdas) del cuerpo de una tabla html.Table en JSON de Dash."""
    if isinstance(nodo, list):
        return [f for n in nodo for f in _filas(n)]
    if not isinstance(nodo, dict):
        return []
    if nodo.get("type") == "Tbody":
        filas = nodo.get("props", {}).get("children") or []
        return [
            [str(c.get("props", {}).get("children")) for c in f["props"]["children"]] for f in filas
        ]
    return _filas(nodo.get("props", {}).get("children"))


def paridad_http(respuesta: dict, esperadas: list[scorecard.Tarjeta]) -> list[str]:
    """La respuesta HTTP del what-if sin cambios frente al scorecard del almacén: índice de cada
    barra del gráfico (1e-9) y, en la tabla de objetivos, índice, guardarraíles y semáforo con el
    mismo texto que el scorecard."""
    problemas = []
    trazas = respuesta.get("grafico-whatif", {}).get("figure", {}).get("data") or [{}]
    barras = dict(zip(trazas[0].get("x") or [], trazas[0].get("y") or [], strict=False))
    filas = {f[0]: f for f in _filas(respuesta.get("tabla-whatif", {}).get("children")) if f}
    for t in esperadas:
        fila = filas.get(t.objetivo_id)
        if fila is None or len(fila) < 6:
            problemas.append(f"{t.objetivo_id}: el what-if por HTTP no lo muestra")
            continue
        y = barras.get(t.objetivo_id)
        mismo_indice = (y is None) == (t.indice is None) and (
            t.indice is None or math.isclose(float(y), t.indice, abs_tol=1e-9)
        )
        esperado = (
            scorecard._indice_es(t.indice),
            scorecard._guardarrailes(t).removeprefix("Guardarraíles: "),
            t.texto,
        )
        visto = (fila[1], fila[2], fila[5])
        if not mismo_indice or visto != esperado:
            problemas.append(
                f"{t.objetivo_id}: el what-if por HTTP sin cambios (índice {y}, "
                f"{', '.join(visto)}) distinto del scorecard (índice {t.indice}, "
                f"{', '.join(esperado)})"
            )
    return problemas


def _pedir(ruta: str, cuerpo: dict | None = None, base: str = URL):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    peticion = urllib.request.Request(
        base + ruta, data=datos, headers={"Content-Type": "application/json"} if datos else {}
    )
    with urllib.request.urlopen(peticion, timeout=60) as r:
        return r.status, r.read().decode()


def pagina(base: str = URL, esperadas: list[scorecard.Tarjeta] | None = None) -> list[str]:
    """La página y el callback del what-if por HTTP, como el navegador. Con ``esperadas`` (el
    scorecard del almacén), también la paridad en la respuesta HTTP (paridad_http)."""
    problemas = []
    estado, texto = _pedir("/_dash-layout", base=base)
    if estado != 200:  # urlopen ya lanza HTTPError con 4xx/5xx; esto cubre otros 2xx/3xx
        return [f"/_dash-layout respondió {estado}"]
    arbol = json.loads(texto)
    # El aviso de app._aviso (sin almacén, sin marts o sin paleta) es una nota con su clase.
    if '"role": "alert"' in texto or '"role":"alert"' in texto or '"aviso-datos"' in texto:
        return ["la página muestra un aviso en vez de los datos (¿make pipeline?)"]
    for i in ("pestana-scorecard", "pestana-whatif", "pestana-informe"):
        if _buscar(arbol, i) is None:
            problemas.append(f"falta la pestaña {i}")
    almacen = _buscar(arbol, "wi-actuales")
    if almacen is None or not almacen["props"].get("data", {}).get("actual"):
        return problemas + ["el what-if no recibe los datos del año evaluado"]
    valores = {i: valor for i, _, _, _, _, valor, _ in aplicacion.DESLIZADORES}
    peticion = {
        "output": "..grafico-whatif.figure...tabla-whatif.children...tabla-whatif-kpis.children..",
        "outputs": [
            {"id": "grafico-whatif", "property": "figure"},
            {"id": "tabla-whatif", "property": "children"},
            {"id": "tabla-whatif-kpis", "property": "children"},
        ],
        "inputs": [{"id": "wi-actuales", "property": "data", "value": almacen["props"]["data"]}]
        + [{"id": i, "property": "value", "value": v} for i, v in valores.items()],
        "changedPropIds": ["wi-adr.value"],
    }
    estado, texto = _pedir("/_dash-update-component", peticion, base=base)
    if estado != 200:
        return problemas + [f"el what-if respondió {estado}"]
    respuesta = json.loads(texto).get("response", {})
    figura = respuesta.get("grafico-whatif", {}).get("figure", {})
    if not figura.get("data"):
        problemas.append("el what-if no devuelve el gráfico")
    if "alert" in json.dumps(respuesta.get("tabla-whatif", {})):
        problemas.append("el what-if responde con un aviso en vez de la tabla de objetivos")
    elif esperadas is not None:
        problemas += paridad_http(respuesta, esperadas)
    return problemas


def main(argv=None) -> int:
    try:
        x = datos_mod.cargar(datos_mod.url_lector())  # sin la caché de la aplicación
    except datos_mod.DatosNoDisponibles as e:
        print(f"Dash: {e}")
        return 1
    problemas = []
    cadena = x.logro[(x.logro.ambito == "CADENA") & (x.logro.evaluacion == "anual")]
    if cadena.empty or x.criterios.empty or x.kpis_anuales.empty:
        problemas.append("el almacén no trae el logro, los criterios o los KPI anuales")
    p, incumplidos = paridad(cargar_definicion(), x)
    problemas += p
    try:
        problemas += pagina(esperadas=scorecard.tarjetas(x.logro, ambito="CADENA"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        problemas.append(f"la página no responde ({e})")
    if problemas:
        print("Dash: " + "\n  ".join(["problemas:", *problemas]))
        return 1
    print(
        f"Dash: tres pestañas con datos de {x.anio_evaluado}; el what-if sin cambios coincide "
        f"con el scorecard en {len(cadena)} objetivos, en proceso y por HTTP (objetivos con "
        f"algún guardarraíl incumplido: {len(incumplidos)})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
