"""El panel de un actor de tu proyecto (make panel): lee panel.yml (la copia de
plantillas/panel.yml) y le aplica las reglas de diseño de un panel como código:

- un actor, su nivel (estrategico, tactico u operativo), su frecuencia, un título y una
  descripción;
- gráficos de cuatro tipos (TIPOS): sin tartas ni doble eje, porque no existen;
- cada gráfico con su título, con la unidad entre paréntesis («Kilos cosechados (kg)»), y su
  descripción;
- toda línea o barras con su vista de tabla: un gráfico tabla con «tabla_de: <su clave>» que
  enseña las mismas columnas (sin sql, usa la del gráfico);
- como mucho MAX_SERIES series en una línea o unas barras (la primera columna es el eje; si hay
  una columna «serie», cada valor suyo es una serie; si no, cada columna más);
- un número devuelve una fila y una columna;
- AVISO si la primera fila no son números (las cifras clave van arriba), si hay más de
  MAX_GRAFICOS gráficos o si un «kpi» no es una métrica de tu capa semántica (models/semantic/ del
  kit del L4, si la tiene).

Después ejecuta cada sql (una sola consulta select o with) en una sesión de solo lectura, con
TIEMPO_MAX_S segundos como mucho por consulta. Nunca muestra un valor de tus datos."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from comun import (
    Conexion,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _hueco,
    _ok,
    donde,
    error_de_base,
    kit_l4,
    lineas_yaml,
    main_parte,
    marcas,
    metricas_semanticas,
    no_es_yaml,
    num,
    validar_sql,
)

PARTE = "panel"
PLANTILLA = "plantillas/panel.yml"
TIPOS = ("numero", "linea", "barras", "tabla")
TARTAS = ("tarta", "pastel", "pie", "donut", "dona", "anillo", "sectores", "quesitos")
NIVELES = ("estrategico", "tactico", "operativo")
MAX_SERIES = 6  # los colores de la paleta (cap. 18: con más de cuatro, solo con leyenda)
MAX_GRAFICOS = 12
TIEMPO_MAX_S = 60  # por consulta
MAX_FILAS = 100_000  # las que se leen de cada consulta para contar series
CLAVES_PANEL = ("actor", "nivel", "frecuencia", "titulo", "descripcion", "filas", "graficos")
CLAVES_GRAFICO = ("tipo", "titulo", "descripcion", "sql", "kpi", "tabla_de")
UNIDAD = re.compile(r"\([^()]*\w[^()]*\)")
SERIES = ("linea", "barras")


@dataclass(frozen=True)
class Panel:
    nombre: str  # el del fichero, para los mensajes
    graficos: dict = field(compare=False)  # clave → su mapa de panel.yml
    filas: list = field(compare=False)
    lineas: dict = field(compare=False)

    def donde(self, *ruta) -> str:
        return donde(self.nombre, self.lineas, *ruta)

    def de_grafico(self, g: str, clave: str, mensaje: str, nivel=_fallo) -> Veredicto:
        """El FALLO (o AVISO) de un gráfico, en la línea de su clave."""
        return nivel(PARTE, f"{self.donde('graficos', g, clave)}: gráfico {g}: {mensaje}")

    def sql(self, g: str) -> str | None:
        """La consulta de un gráfico; la de su gráfico, si es una vista de tabla sin sql."""
        x = self.graficos[g]
        if x.get("sql"):
            return x["sql"]
        origen = self.graficos.get(x.get("tabla_de")) or {}
        return origen.get("sql")

    def clave_sql(self, g: str) -> str:
        return "sql" if "sql" in self.graficos[g] else "tipo"


def _texto(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def leer_panel(ruta: Path, metricas: set[str] | None = None) -> tuple[Panel | None, list]:
    """panel.yml con sus reglas de diseño: (Panel, avisos) si no hay ningún FALLO; si no, (None,
    hallazgos). «metricas»: las de tu capa semántica, o None si no la tienes."""
    nombre = ruta.name
    if not ruta.is_file():
        pista = f"no lo encuentro: cópialo de {PLANTILLA} y cambia cada COMPLETA"
        return None, [_hueco(PARTE, nombre, pista)]
    texto = ruta.read_bytes().decode("utf-8", errors="replace")
    huecos = [_hueco(PARTE, f"{nombre}, línea {n}", pista) for n, pista in marcas(texto)]
    if huecos:
        return None, huecos
    try:
        datos = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        return None, [_fallo(PARTE, no_es_yaml(nombre, texto, exc))]
    if not isinstance(datos, dict) or not isinstance(datos.get("graficos"), dict):
        mensaje = f"{nombre}: es un mapa con {', '.join(CLAVES_PANEL)} (mira {PLANTILLA})"
        return None, [_fallo(PARTE, mensaje)]
    lineas = lineas_yaml(texto)
    graficos = {str(k): v for k, v in datos["graficos"].items()}
    filas = datos.get("filas")
    panel = Panel(nombre, graficos, filas if isinstance(filas, list) else [], lineas)
    h = _reglas_del_panel(panel, datos) + _reglas_de_los_graficos(panel, metricas)
    h += _reglas_de_las_filas(panel, datos)
    if any(x.nivel == "FALLO" for x in h):
        return None, h
    return panel, h


def _reglas_del_panel(p: Panel, datos: dict) -> list[Veredicto]:
    h = []
    for k in datos:
        if k not in CLAVES_PANEL:
            mensaje = f"la clave «{k}» no se admite ({', '.join(CLAVES_PANEL)})"
            h.append(_fallo(PARTE, f"{p.donde(k)}: {mensaje}"))
    for k, que in (
        ("actor", "a quién sirve el panel"),
        ("frecuencia", "cada cuánto lo mira"),
        ("titulo", "su título"),
    ):
        if not _texto(datos.get(k)):
            h.append(_fallo(PARTE, f"{p.donde(k)}: falta «{k}»: {que}"))
    if datos.get("nivel") not in NIVELES:
        mensaje = f"«nivel» es {', '.join(NIVELES[:-1])} u {NIVELES[-1]}"
        h.append(_fallo(PARTE, f"{p.donde('nivel')}: {mensaje}"))
    if not _texto(datos.get("descripcion")):
        mensaje = "falta la descripción del panel: a quién sirve y qué decide con él"
        h.append(_fallo(PARTE, f"{p.donde('descripcion')}: {mensaje}"))
    return h


def _reglas_de_un_grafico(p: Panel, g: str, x, metricas: set[str] | None) -> list[Veredicto]:
    if not isinstance(x, dict):
        return [p.de_grafico(g, "", f"es un mapa con {', '.join(CLAVES_GRAFICO)}")]
    h = []
    for k in x:
        if k not in CLAVES_GRAFICO:
            mensaje = f"la clave «{k}» no se admite ({', '.join(CLAVES_GRAFICO)}; sin doble eje)"
            h.append(p.de_grafico(g, k, mensaje))
    tipo = x.get("tipo")
    if str(tipo).lower() in TARTAS:
        mensaje = (
            "las tartas no se admiten (sin tartas ni doble eje): compara partes con barras o con "
            "una tabla"
        )
        return [*h, p.de_grafico(g, "tipo", mensaje)]
    if tipo not in TIPOS:
        mensaje = f"el tipo «{tipo}» no existe: {', '.join(TIPOS[:-1])} o {TIPOS[-1]}"
        return [*h, p.de_grafico(g, "tipo", mensaje)]
    titulo = x.get("titulo")
    if not _texto(titulo):
        h.append(p.de_grafico(g, "titulo", "falta el título"))
    elif tipo != "tabla" and not UNIDAD.search(titulo):
        mensaje = "el título lleva su unidad entre paréntesis, como «Kilos cosechados (kg)»"
        h.append(p.de_grafico(g, "titulo", mensaje))
    if not _texto(x.get("descripcion")):
        h.append(p.de_grafico(g, "descripcion", "falta la descripción: qué enseña y cómo leerlo"))
    origen = x.get("tabla_de")
    if origen is not None:
        o = p.graficos.get(origen)
        if tipo != "tabla" or not isinstance(o, dict) or o.get("tipo") not in SERIES:
            mensaje = (
                "«tabla_de» va en un gráfico tabla y es la clave de una línea o unas barras de "
                "este panel"
            )
            h.append(p.de_grafico(g, "tabla_de", mensaje))
    if "sql" in x or origen is None:
        sql = x.get("sql")
        motivo = validar_sql(sql) if _texto(sql) else "falta «sql»: la consulta del gráfico"
        if motivo:
            h.append(p.de_grafico(g, "sql", motivo))
    kpi = x.get("kpi")
    if kpi is not None and metricas is not None and kpi not in metricas:
        mensaje = (
            f"el kpi «{kpi}» no es una métrica de tu capa semántica (models/semantic/ del kit "
            "del L4)"
        )
        h.append(p.de_grafico(g, "kpi", mensaje, nivel=_aviso))
    return h


def _reglas_de_los_graficos(p: Panel, metricas: set[str] | None) -> list[Veredicto]:
    h = []
    for g, x in p.graficos.items():
        h += _reglas_de_un_grafico(p, g, x, metricas)
    vistas = {
        y.get("tabla_de")
        for y in p.graficos.values()
        if isinstance(y, dict) and y.get("tipo") == "tabla"
    }
    for g, x in p.graficos.items():
        if isinstance(x, dict) and x.get("tipo") in SERIES and g not in vistas:
            mensaje = (
                "una línea o unas barras llevan su vista de tabla: un gráfico tabla con "
                f"«tabla_de: {g}»"
            )
            h.append(p.de_grafico(g, "tipo", mensaje))
    return h


def _filas_validas(filas) -> bool:
    return (
        isinstance(filas, list)
        and bool(filas)
        and all(isinstance(f, list) and f and all(isinstance(g, str) for g in f) for f in filas)
    )


def _reglas_de_las_filas(p: Panel, datos: dict) -> list[Veredicto]:
    filas = datos.get("filas")
    if not _filas_validas(filas):
        mensaje = (
            "«filas» es una lista de filas, cada una con las claves de sus gráficos: [[g1, g2], "
            "[g3]]"
        )
        return [_fallo(PARTE, f"{p.donde('filas')}: {mensaje}")]
    h = []
    puestos = [g for f in filas for g in f]
    for i, f in enumerate(filas):
        for g in f:
            if g not in p.graficos:
                mensaje = f"la fila {i + 1} nombra «{g}», que no está en graficos"
                h.append(_fallo(PARTE, f"{p.donde('filas', i)}: {mensaje}"))
    for g in p.graficos:
        if g not in puestos:
            h.append(p.de_grafico(g, "", "no está en ninguna fila de «filas»"))
    primera = [p.graficos[g] for g in filas[0] if isinstance(p.graficos.get(g), dict)]
    if any(x.get("tipo") != "numero" for x in primera):
        mensaje = "la primera fila no son números (tipo numero): las cifras clave van arriba"
        h.append(_aviso(PARTE, f"{p.donde('filas', 0)}: {mensaje}"))
    if len(p.graficos) > MAX_GRAFICOS:
        mensaje = (
            f"{len(p.graficos)} gráficos: más de {MAX_GRAFICOS} en un panel cuestan de leer; "
            "parte el panel o quita los que nadie mira"
        )
        h.append(_aviso(PARTE, f"{p.donde('graficos')}: {mensaje}"))
    return h


def _series(columnas: list[str], filas: list[tuple]) -> int:
    """Las series de una línea o unas barras: los valores de la columna «serie», si la hay; si
    no, las columnas después de la primera (el eje)."""
    if "serie" in columnas:
        i = columnas.index("serie")
        return len({f[i] for f in filas})
    return len(columnas) - 1


def revisar_resultados(panel: Panel, resultados: dict[str, tuple[list[str], list[tuple]]]):
    """Lo que piden las reglas del resultado de cada consulta ({gráfico: (columnas, filas)}):
    un número, una fila y una columna; una línea o unas barras, el eje y como mucho MAX_SERIES
    series; una vista de tabla, las mismas columnas que su gráfico. Solo nombres de columnas."""
    h = []
    for g, (columnas, filas) in resultados.items():
        x = panel.graficos[g]
        tipo = x.get("tipo")
        clave = panel.clave_sql(g)
        if tipo == "numero" and (len(columnas) != 1 or len(filas) != 1):
            h.append(panel.de_grafico(g, clave, "un número devuelve una fila y una columna"))
        elif tipo in SERIES and len(columnas) < 2:
            mensaje = (
                "una línea o unas barras devuelven el eje (la primera columna) y al menos una serie"
            )
            h.append(panel.de_grafico(g, clave, mensaje))
        elif tipo in SERIES and (n := _series(columnas, filas)) > MAX_SERIES:
            mensaje = (
                f"{n} series; como mucho {MAX_SERIES}, una por color de la paleta (desde la "
                "quinta, algún par ya no se distingue sin leyenda): filtra, agrupa o usa una tabla"
            )
            h.append(panel.de_grafico(g, clave, mensaje))
        elif tipo == "tabla" and x.get("tabla_de") in resultados:
            origen = x["tabla_de"]
            suyas = resultados[origen][0]
            if set(columnas) != set(suyas):
                mensaje = (
                    f"la vista de tabla de {origen} enseña otras columnas ({', '.join(columnas)}): "
                    f"las mismas que {origen} ({', '.join(suyas)})"
                )
                h.append(panel.de_grafico(g, clave, mensaje))
    return h


def ejecutar(con, panel: Panel) -> tuple[dict, list[Veredicto]]:
    """Cada consulta del panel, en una transacción de solo lectura que se revierte, con
    TIEMPO_MAX_S segundos como mucho: ({gráfico: (columnas, filas)}, problemas)."""
    import psycopg

    resultados, h = {}, []
    for g in panel.graficos:
        clave = panel.clave_sql(g)
        try:
            with con.transaction(force_rollback=True), con.cursor() as cur:
                cur.execute("set transaction read only")  # además de la sesión
                cur.execute(f"set local statement_timeout = {int(TIEMPO_MAX_S * 1000)}")
                # Protocolo extendido: el servidor rechaza varias sentencias en una.
                cur.execute(panel.sql(g), prepare=True)
                columnas = [d.name for d in cur.description or []]
                filas = cur.fetchmany(MAX_FILAS) if cur.description else []
        except psycopg.errors.QueryCanceled:
            mensaje = (
                f"la consulta tarda más de {num(TIEMPO_MAX_S)} s: un panel responde en segundos; "
                "agrega en tus marts o filtra"
            )
            h.append(panel.de_grafico(g, clave, mensaje))
            continue
        except psycopg.Error as exc:
            h.append(panel.de_grafico(g, clave, error_de_base(exc)))
            continue
        resultados[g] = (columnas, filas)
    return resultados, h


def claves_de_graficos(ruta: Path | None) -> set[str] | None:
    """Las claves de «graficos» de panel.yml (para la alerta), o None si no se puede leer."""
    if ruta is None or not ruta.is_file():
        return None
    try:
        datos = yaml.safe_load(ruta.read_bytes().decode("utf-8", errors="replace"))
    except yaml.YAMLError:
        return None
    g = datos.get("graficos") if isinstance(datos, dict) else None
    return {str(k) for k in g} if isinstance(g, dict) else None


def comprobar(l9, con_base: bool, abrir: Conexion | None = None) -> list[Veredicto]:
    """Las reglas de panel.yml y, con la base, sus consultas. «abrir»: la conexión de solo
    lectura que comparte comprobar_l9 (si no, una propia)."""
    panel, h = leer_panel(l9.panel, metricas_semanticas(kit_l4()))
    if panel is None:
        return h
    n = len(panel.graficos)
    if not con_base:
        mensaje = (
            f"{panel.nombre}: {n} gráficos con las reglas de diseño (sin ejecutar: --sin-base)"
        )
        return [*h, _ok(PARTE, mensaje)]
    propia = abrir is None
    abrir = abrir or Conexion()
    try:
        con = abrir()
    except Problema as exc:
        return [*h, _fallo("base", str(exc))]
    try:
        resultados, malos = ejecutar(con, panel)
    finally:
        if propia:
            abrir.cerrar()
    malos += revisar_resultados(panel, resultados)
    if not malos:
        mensaje = (
            f"{panel.nombre}: {n} gráficos ejecutados en solo lectura, cada uno en menos de "
            f"{num(TIEMPO_MAX_S)} s"
        )
        malos.append(_ok(PARTE, mensaje))
    return h + malos


def main(argv: list[str] | None = None) -> int:
    descripcion = "Comprueba tu panel.yml y ejecuta sus consultas (solo lee)"
    return main_parte(PARTE, argv, descripcion, comprobar)


if __name__ == "__main__":
    sys.exit(main())
