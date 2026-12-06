"""Evalúa todas las acciones de atlantida.yml y publica el resultado en meta.accion_evaluacion
(loader, bajo el cerrojo del almacén): reemplaza en una transacción las filas de cada acción
evaluada. Cada fila lleva además su presentación (presentacion): las cifras con la unidad de la
comparación (atlantida_def.formato), las ventanas comparadas y los grupos en texto, para que un
panel la lea sin el código (vista meta.accion_evaluacion_panel)."""

from __future__ import annotations

from collections.abc import Callable

from atlantida_def.formato import cifra_comparacion, decimales_kpi, unidad_comparacion
from psycopg.types.json import Jsonb

from . import impacto, impacto_huespedes
from .conexiones import cerrojo_almacen, conectar
from .errores import PiezaNoDisponible
from .impacto import FilaEvaluacion, Ventana, desplazar

PRESENTACION = (
    "unidad",
    "efecto_texto",
    "tendencia_previa_texto",
    "error_placebo_texto",
    "meta_texto",
    "ventana",
    "ventana_antes",
    "grupos_texto",
)
_COLUMNAS = [*FilaEvaluacion.__dataclass_fields__, *PRESENTACION]
_JSON = {"grupos", "diagnostico"}


def _tramo(v: Ventana) -> str:
    texto = f"{v.desde} a {v.hasta}"
    return texto + (f" (reservas desde {v.reservas_desde})" if v.reservas_desde else "")


def _grupos_texto(grupos: dict) -> str | None:
    partes = []
    for nombre, x in grupos.items():
        if isinstance(x, list):
            partes.append(f"{nombre}: {', '.join(x)}")
        else:
            partes.append(f"{nombre}: {x} huéspedes")
    return "; ".join(partes) or None


def presentacion(d, f: FilaEvaluacion) -> dict:
    """Texto de una fila para leerla sin el código: el efecto, la tendencia previa (el placebo
    de los años anteriores), el error placebo y la meta con la unidad de la comparación del
    criterio; las dos ventanas comparadas (la evaluada y la del año anterior; ninguna anterior en
    un umbral, que mide un nivel) y los grupos."""
    a = next(x for x in d.acciones if x.id == f.accion_id)
    if f.papel == "exito":
        c = a.criterio_exito
    else:
        c = next(g.comparacion for g in a.guardarrailes if g.kpi == f.kpi)
    k = next(x for x in d.kpis if x.id == f.kpi)
    dec = decimales_kpi(k.unidad, k.formula)
    variacion = c.tipo != "umbral"

    def cifra(x, signo=variacion):
        return cifra_comparacion(x, c.tipo, k.unidad, signo, dec)

    meta = cifra(c.meta)
    simbolo = "≥" if c.sentido == "al_menos" else "≤"
    v = None
    if f.desde is not None and f.hasta is not None:
        reservas = a.evaluacion.reservas_desde if f.metodo != impacto_huespedes.METODO else None
        v = Ventana(f.desde, f.hasta, f.hasta, reservas)
    return {
        "unidad": unidad_comparacion(c.tipo, k.unidad),
        "efecto_texto": cifra(f.efecto),
        "tendencia_previa_texto": cifra(f.placebo) if variacion else None,
        "error_placebo_texto": cifra(f.error_placebo, False) if variacion else None,
        "meta_texto": f"{simbolo} {meta}" if meta else None,
        "ventana": _tramo(v) if v else None,
        "ventana_antes": _tramo(desplazar(v, 1)) if v and variacion else None,
        "grupos_texto": _grupos_texto(f.grupos),
    }


def evaluar_todo(d, url_lector: str) -> list[FilaEvaluacion]:
    """Todas las acciones; si la pieza impacto del laboratorio L11 falla en una, sus filas salen
    no_evaluable con la nota y las demás se evalúan igual."""
    lector = impacto.LectorDwh(url_lector)
    lh = impacto_huespedes.LectorHuespedesDwh(url_lector)
    filas: list[FilaEvaluacion] = []
    for a in d.acciones:
        huespedes = a.metodo_evaluacion == "grupo_control"
        try:
            if huespedes:
                filas += impacto_huespedes.evaluar_accion(d, a, lh, lector)
            else:
                filas += impacto.evaluar_accion(d, a, lector)
        except PiezaNoDisponible as e:
            base = impacto_huespedes.filas_base(a) if huespedes else impacto.filas_base(a)
            filas += impacto.no_evaluables(base, str(e))
    return filas


def publicar(
    url_escritor: str,
    filas: list[FilaEvaluacion],
    aplicacion: str,
    espera: float = 1800.0,
    avisar: Callable[[str], None] = print,
    d=None,
) -> int:
    """Con la definición «d», cada fila lleva su presentación; sin ella, esas columnas quedan
    vacías."""
    sql = (
        f"insert into meta.accion_evaluacion ({', '.join(_COLUMNAS)}) "
        f"values ({', '.join('%(' + k + ')s' for k in _COLUMNAS)})"
    )
    with cerrojo_almacen(url_escritor, aplicacion, espera, avisar=avisar):
        with conectar(url_escritor, "el DWH", "LOADER_PASSWORD") as c, c.transaction():
            c.execute(
                "delete from meta.accion_evaluacion where accion_id = any(%s)",
                (sorted({f.accion_id for f in filas}),),
            )
            for f in filas:
                v = f.como_dict() | (
                    presentacion(d, f) if d is not None else dict.fromkeys(PRESENTACION)
                )
                for k in _JSON:
                    v[k] = Jsonb(v[k])
                c.execute(sql, v)
    return len(filas)
