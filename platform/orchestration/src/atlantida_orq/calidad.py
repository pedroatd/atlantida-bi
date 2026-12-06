"""Reglas de calidad de las cargas (capítulo 15: actualidad, completitud, observabilidad) como
funciones puras, y las consultas que las alimentan: las últimas cargas de cada tabla en
meta.carga y la cobertura del compset por hotel y mes. checks.py las convierte en asset checks."""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import psycopg

from .cadencias import Cadencia
from .contratos import Calidad

NOMBRES = ("ultima_carga_correcta", "frescura", "volumen")
CORRECTOS = ("ok", "instantanea")


@dataclass(frozen=True)
class Carga:
    tabla: str
    estado: str
    fin: datetime | None
    filas_tabla: int | None
    reiniciar: bool
    error: str | None = None


@dataclass(frozen=True)
class Resultado:
    nombre: str
    correcto: bool
    descripcion: str
    metadatos: dict = field(default_factory=dict)


def _horas(t: timedelta) -> str:
    h = t.total_seconds() / 3600
    return f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} días"


def _ultima(tabla: str, cargas: Sequence[Carga]) -> Resultado:
    if not cargas:
        return Resultado(
            NOMBRES[0], False, f"{tabla}: no hay ninguna carga registrada en meta.carga."
        )
    u = cargas[0]
    meta = {"estado": u.estado, "fin": u.fin.isoformat() if u.fin else None}
    if u.estado == "error":
        return Resultado(
            NOMBRES[0],
            False,
            f"{tabla}: la última carga terminó en error ({u.error or 'detalle en meta.carga'}); "
            "la tabla conserva los datos anteriores y se reintentará en la próxima carga.",
            meta,
        )
    return Resultado(NOMBRES[0], True, f"{tabla}: última carga «{u.estado}».", meta)


def _frescura(
    tabla: str, cargas: Sequence[Carga], cadencia: Cadencia, calidad: Calidad, ahora: datetime
) -> Resultado:
    limite = cadencia.periodo + calidad.margen_frescura
    meta: dict = {
        "cadencia": cadencia.nombre,
        "limite_horas": round(limite.total_seconds() / 3600, 2),
    }
    buenas = [c for c in cargas if c.estado in CORRECTOS and c.fin]
    if not buenas:
        return Resultado(NOMBRES[1], False, f"{tabla}: nunca se ha cargado correctamente.", meta)
    edad = ahora - buenas[0].fin
    meta |= {
        "edad_horas": round(edad.total_seconds() / 3600, 2),
        "ultima_correcta": buenas[0].fin.isoformat(),
    }
    return Resultado(
        NOMBRES[1],
        edad <= limite,
        f"{tabla}: última carga correcta hace {_horas(edad)} "
        f"(límite {_horas(limite)}, {cadencia.nombre}).",
        meta,
    )


def _volumen(tabla: str, cargas: Sequence[Carga], calidad: Calidad) -> Resultado:
    conteos = [c for c in cargas if c.estado in CORRECTOS and c.filas_tabla is not None]
    if not conteos:
        return Resultado(
            NOMBRES[2],
            False,
            f"{tabla}: sin recuento en meta.carga; se comprobará tras la próxima carga.",
        )
    actual = conteos[0]
    meta: dict = {"filas": actual.filas_tabla}
    if actual.filas_tabla == 0 and tabla not in calidad.pueden_estar_vacias:
        return Resultado(NOMBRES[2], False, f"{tabla}: la tabla está vacía.", meta)
    if (
        len(conteos) > 1
        and actual.filas_tabla < conteos[1].filas_tabla
        and not actual.reiniciar
        and tabla not in calidad.se_reemplazan  # se sustituye entera: puede encoger
    ):
        meta["filas_antes"] = conteos[1].filas_tabla
        return Resultado(
            NOMBRES[2],
            False,
            f"{tabla}: ha perdido filas ({conteos[1].filas_tabla} → {actual.filas_tabla}) "
            "sin reiniciar la carga.",
            meta,
        )
    return Resultado(NOMBRES[2], True, f"{tabla}: {actual.filas_tabla} filas.", meta)


def comprobar_tabla(
    tabla: str, cargas: Sequence[Carga], cadencia: Cadencia, calidad: Calidad, ahora: datetime
) -> list[Resultado]:
    """cargas: terminadas, de la más reciente a la más antigua."""
    return [
        _ultima(tabla, cargas),
        _frescura(tabla, cargas, cadencia, calidad, ahora),
        _volumen(tabla, cargas, calidad),
    ]


def leer_cargas(
    url_dwh: str, fuentes: Sequence[str], tablas: Sequence[str], por_tabla: int = 5
) -> dict[str, list[Carga]]:
    with psycopg.connect(url_dwh) as c:
        filas = c.execute(
            "select tabla, estado, fin, (detalle->>'filas_tabla')::bigint, "
            "coalesce((detalle->>'reiniciar')::boolean, false), "
            "coalesce(detalle->>'error', detalle->'fallos'->>0) "
            "from (select *, row_number() over (partition by tabla order by id desc) as n "
            "      from meta.carga where fuente = any(%s) and tabla = any(%s) "
            "      and estado <> 'en_curso') x "
            "where n <= %s order by tabla, n",
            (list(fuentes), list(tablas), por_tabla),
        ).fetchall()
    resultado: dict[str, list[Carga]] = {t: [] for t in tablas}
    for f in filas:
        resultado[f[0]].append(Carga(*f))
    return resultado


@dataclass(frozen=True)
class Cobertura:
    mes: str
    hotel_id: int
    dias: int
    con_dato: int

    @property
    def fraccion(self) -> float:
        return self.con_dato / self.dias


def leer_cobertura_compset(url_dwh: str, desde: date) -> list[Cobertura]:
    """Días con informe del compset (sin repetidos) frente a días del mes, por hotel, desde
    «desde» hasta el último día con informe."""
    with psycopg.connect(url_dwh) as c:
        filas = c.execute(
            """
            with dias as (
                select distinct hotel_id, fecha from raw_ext.compset_diario where fecha >= %(desde)s
            ),
            hoteles as (select distinct hotel_id from dias),
            calendario as (
                select d::date as fecha
                from generate_series(
                    %(desde)s::date, (select max(fecha) from dias), interval '1 day'
                ) d
            )
            select to_char(cal.fecha, 'YYYY-MM'), h.hotel_id, count(*), count(d.fecha)
            from calendario cal cross join hoteles h
            left join dias d on d.hotel_id = h.hotel_id and d.fecha = cal.fecha
            group by 1, 2 order by 1, 2
            """,
            {"desde": desde},
        ).fetchall()
    return [Cobertura(*f) for f in filas]


def _dias_del_mes(mes: str) -> int:
    anio, numero = map(int, mes.split("-"))
    return calendar.monthrange(anio, numero)[1]


def evaluar_cobertura(coberturas: Sequence[Cobertura], minima: float) -> Resultado:
    """Solo puntúan los meses completos (todos sus días dentro del periodo con informes): el mes
    en curso, con pocos días, daría avisos falsos."""
    if not coberturas:
        return Resultado("cobertura_compset", False, "No hay informes del compset cargados.")
    completas = [c for c in coberturas if c.dias == _dias_del_mes(c.mes)]
    sin_puntuar = len({c.mes for c in coberturas}) - len({c.mes for c in completas})
    if not completas:
        return Resultado(
            "cobertura_compset",
            True,
            "Aún no hay ningún mes completo con informes del compset: nada que puntuar.",
            {"meses_sin_puntuar": sin_puntuar},
        )
    bajas = [c for c in completas if c.fraccion < minima]
    peor = min(completas, key=lambda c: c.fraccion)
    meta = {
        "meses_hotel": len(completas),
        "por_debajo": len(bajas),
        "meses_sin_puntuar": sin_puntuar,
        "peor": f"{peor.mes} hotel {peor.hotel_id}: {peor.fraccion:.1%}",
    }
    if bajas:
        lista = ", ".join(f"{c.mes} (hotel {c.hotel_id}: {c.fraccion:.0%})" for c in bajas[:10])
        return Resultado(
            "cobertura_compset",
            False,
            f"{len(bajas)} meses-hotel con menos del {minima:.0%} de días con informe del compset: "
            f"{lista}{'…' if len(bajas) > 10 else ''}. "
            "MPI, ARI y RGI de esos meses comparan con menos días.",
            meta,
        )
    return Resultado(
        "cobertura_compset",
        True,
        f"Todos los meses completos tienen al menos el {minima:.0%} de días con informe.",
        meta,
    )
