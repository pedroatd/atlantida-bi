"""Tu alerta (make alerta): tu pieza «alerta» (historial y fatiga de piezas.py) con sus pruebas de
pruebas_piezas.py y, después, tu regla de l11.yml con tus datos (valores.sql), en cada mes
cerrado:

- una fila por ámbito y mes cerrado del KPI de tu regla, en orden, con la referencia del mismo mes
  del año anterior, el umbral efectivo, si la muestra llega al mínimo y si salta, coherentes con
  la regla de la plataforma (comun.dispara);
- su fatiga, coherente con ese historial.

Escribe salida/historial.csv y dice en tu terminal «salta en k de n» con el aviso de fatiga (una
buena alerta calla casi siempre). Los mensajes dicen la regla que falla, nunca un valor."""

from __future__ import annotations

import sys
from collections.abc import Callable

import pandas as pd
from comun import (
    CONSTANTES_PIEZAS,
    TOTAL,
    Fatiga,
    HuecoSinCompletar,
    Problema,
    Veredicto,
    _aviso,
    _de_ambito,
    _fallo,
    _numero,
    _ok,
    _valor,
    anio_anterior,
    como_mes,
    comprobar_pieza,
    consultar,
    de_problema,
    dispara,
    donde,
    ejecutar,
    faltan_columnas,
    guardar,
    leer_definicion,
    llamar_pieza,
    muestra_suficiente,
    parte_de,
    sin_traza,
    sobrantes,
    umbral_efectivo,
)

PARTE = "alerta"
CSV = "historial.csv"
COLUMNAS = CONSTANTES_PIEZAS[PARTE]["COLUMNAS"]
MAX_PROPORCION = CONSTANTES_PIEZAS[PARTE]["MAX_PROPORCION"]
CONOCIDAS = ("periodo_id", "ambito", "kpi", "valor", "muestra", "completo")
AVISOS = (None, "nunca salta", "salta demasiado")
TOLERANCIA = 1e-6


def _cerca(a, b) -> bool:
    a, b = _valor(a), _valor(b)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= TOLERANCIA * max(1.0, abs(a), abs(b))


def _verdad(x) -> bool:
    x = _valor(x) if not isinstance(x, (bool, str)) else x
    return bool(x) if x is not None else False


def leer_valores(columnas: list[str], filas: list[tuple], aqui: str, regla):
    """(kpis, muestras, avisos) del resultado de valores.sql, con las columnas de la pieza:
    kpis (periodo_id, tipo_periodo, completo, ambito, kpi, valor) y muestras (periodo_id, ambito,
    metrica, valor). Los mensajes nombran la columna y la fila (su número), nunca un valor."""
    necesarias = ["periodo_id", "ambito", "kpi", "valor"]
    if regla.muestra_minima:
        necesarias.append("muestra")
    faltan_columnas(columnas, necesarias, aqui, "periodo_id (el mes, AAAA-MM), ambito, kpi, valor "
                                               "y muestra")  # fmt: skip
    avisos = sobrantes(columnas, CONOCIDAS, aqui, "valores.sql")
    i = {c: columnas.index(c) for c in CONOCIDAS if c in columnas}
    kpis, muestras, vistas = [], [], set()
    for n, fila in enumerate(filas, 1):
        mes = como_mes(fila[i["periodo_id"]])
        if mes is None:
            raise Problema(f"{aqui}: en la fila {n}, periodo_id es un mes AAAA-MM (un texto) o una "
                           "fecha")  # fmt: skip
        ambito, kpi = fila[i["ambito"]], fila[i["kpi"]]
        if ambito is None or (isinstance(ambito, str) and not ambito.strip()):
            raise Problema(f"{aqui}: la fila {n} no trae el ambito (el código de la unidad o "
                           f"{TOTAL})")  # fmt: skip
        if not isinstance(kpi, str) or not kpi.strip():
            raise Problema(f"{aqui}: la fila {n} no trae el kpi (su id, un texto)")
        ambito = str(ambito).strip()
        if (mes, ambito, kpi) in vistas:
            raise Problema(f"{aqui}: la fila {n} repite mes, ámbito y kpi de otra: una por cada "
                           "uno")  # fmt: skip
        vistas.add((mes, ambito, kpi))
        try:
            valor = _numero(fila[i["valor"]])
            muestra = _numero(fila[i["muestra"]]) if "muestra" in i else None
        except (TypeError, ValueError):
            raise Problema(
                f"{aqui}: en la fila {n}, valor y muestra son números (o null)"
            ) from None
        completo = fila[i["completo"]] if "completo" in i else True
        if completo is not None and not isinstance(completo, bool):
            raise Problema(f"{aqui}: en la fila {n}, completo es true o false (o null)")
        kpis.append((mes, "mes", True if completo is None else completo, ambito, kpi, valor))
        if regla.muestra_minima:
            muestras.append((mes, ambito, regla.muestra_minima.metrica, muestra))
    kpis_df = pd.DataFrame(kpis, columns=["periodo_id", "tipo_periodo", "completo", "ambito",
                                          "kpi", "valor"])  # fmt: skip
    muestras_df = pd.DataFrame(muestras, columns=["periodo_id", "ambito", "metrica", "valor"])
    return kpis_df, muestras_df, avisos


def _cerrados(regla, kpis: pd.DataFrame) -> pd.DataFrame:
    del_kpi = kpis[(kpis.kpi == regla.kpi) & kpis.completo.astype(bool)]
    return _de_ambito(del_kpi, "ambito", regla.ambito)


def reglas_historial(regla, h, kpis: pd.DataFrame, muestras: pd.DataFrame) -> list[str]:
    """Lo que falla en el historial que da tu pieza con tus datos (vacío si nada): la regla,
    nunca un valor. Juzga con la regla de la plataforma (comun.dispara)."""
    if not isinstance(h, pd.DataFrame) or list(h.columns)[: len(COLUMNAS)] != COLUMNAS:
        return ["historial devuelve un DataFrame con las columnas de COLUMNAS, en ese orden"]
    cerrados = _cerrados(regla, kpis)
    valores = {(a, m): _valor(v) for a, m, v in zip(cerrados.ambito, cerrados.periodo_id,
                                                    cerrados.valor, strict=True)}  # fmt: skip
    esperadas = sorted(valores)
    claves = [(str(a), str(m)) for a, m in zip(h.ambito, h.periodo_id, strict=True)]
    if claves != esperadas:
        return ["historial da una fila por ámbito y mes cerrado del KPI de tu regla (los meses "
                "con completo verdadero y los ámbitos de la regla), en orden de ámbito y mes, ni "
                "más ni menos"]  # fmt: skip
    n_de = {}
    if regla.muestra_minima:
        m = muestras[muestras.metrica == regla.muestra_minima.metrica]
        n_de = {(a, p): _valor(v) for a, p, v in zip(m.ambito, m.periodo_id, m.valor, strict=True)}
    problemas: list[str] = []
    for r in h.itertuples(index=False):
        ambito, mes = str(r.ambito), str(r.periodo_id)
        periodos = [mes]
        referencia = None
        if regla.tipo == "deterioro":
            periodos.append(anio_anterior(mes))
            referencia = valores.get((ambito, periodos[1]))
        n = [n_de.get((ambito, p)) for p in periodos] if regla.muestra_minima else None
        valor = valores[(ambito, mes)]
        for ok, texto in (
            (_cerca(r.valor, valor), "valor es el del KPI en ese ámbito y mes"),
            (_cerca(r.referencia, referencia), "la referencia es el valor del mismo ámbito en el "
                                               "mismo mes del año anterior (en deterioro; None si "
                                               "no lo hay, y en umbral)"),
            (_cerca(r.umbral, umbral_efectivo(regla, referencia)), "el umbral es "
                                                                   "umbral_efectivo(regla, "
                                                                   "referencia)"),
            (_verdad(r.muestra_ok) == muestra_suficiente(regla, n), "muestra_ok es "
                                                                    "muestra_suficiente con las "
                                                                    "muestras del mes y de su "
                                                                    "referencia"),
            (_verdad(r.salta) == dispara(regla, valor, referencia, n), "salta es lo que dice "
                                                                        "dispara(regla, valor, "
                                                                        "referencia, muestras)"),
        ):  # fmt: skip
            if not ok and texto not in problemas:
                problemas.append(texto)
    return problemas


def reglas_fatiga(f, h: pd.DataFrame) -> list[str]:
    """Lo que falla en la fatiga que da tu pieza con tu historial: la regla, nunca un valor."""
    if not isinstance(f, Fatiga):
        return ["fatiga devuelve una comun.Fatiga"]
    problemas = []
    sin_dato = int(h.valor.isna().sum())
    if f.aviso not in AVISOS:
        problemas.append("el aviso es None, «nunca salta» o «salta demasiado»")
    if f.saltos != int(sum(_verdad(x) for x in h.salta)):
        problemas.append("saltos cuenta las filas del historial que saltan")
    if f.sin_dato != sin_dato or f.evaluaciones != len(h) - sin_dato:
        problemas.append("sin_dato cuenta las filas sin valor del KPI y evaluaciones, las demás")
    return problemas


def comprobar(l11, con_base: bool, abrir: Callable, escribir: bool = False) -> list[Veredicto]:
    """Tu pieza (sus pruebas) y, con tu base, tu regla con tus datos (y, con «escribir»,
    salida/historial.csv y la línea «salta en k de n» en tu terminal)."""
    hallazgos = comprobar_pieza(PARTE)
    faltan = None in (l11.regla, l11.valores_sql, l11.definicion)
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or faltan:
        return hallazgos
    regla = l11.regla
    en_regla = donde("l11.yml", l11.lineas, "regla", "kpi")
    try:
        defi = leer_definicion(l11.definicion, l11.definicion_relativa)
        if regla.kpi not in defi["kpis"]:
            return hallazgos + [_fallo(PARTE, f"{en_regla}: «regla.kpi» no es un KPI de tu "
                                              "definicion.yml: escribe el id de uno de tus "
                                              "KPI")]  # fmt: skip
        if regla.accion is not None and regla.accion not in defi["acciones"]:
            en = donde("l11.yml", l11.lineas, "regla", "accion")
            return hallazgos + [_fallo(PARTE, f"{en}: «regla.accion» no es una acción de tu "
                                              "definicion.yml (o null)")]  # fmt: skip
        columnas, filas = consultar(ejecutar, abrir(), l11.valores_sql, l11.donde_valores,
                                    "valores.sql")  # fmt: skip
        kpis, muestras, avisos = leer_valores(columnas, filas, l11.donde_valores, regla)
        hallazgos += [_aviso(PARTE, a) for a in avisos]
        aqui = l11.donde_valores
        if not (kpis.kpi == regla.kpi).any():
            return hallazgos + [_fallo(PARTE, f"{aqui}: valores.sql no trae el kpi de tu regla "
                                              "(regla.kpi): añade sus filas")]  # fmt: skip
        cerrados = _cerrados(regla, kpis)
        if cerrados.empty:
            que = f"la fila {TOTAL}" if regla.ambito == "total" else "filas de tus unidades"
            return hallazgos + [_fallo(PARTE, f"{aqui}: valores.sql no trae {que} del kpi de tu "
                                              "regla en ningún mes cerrado (completo "
                                              "verdadero)")]  # fmt: skip
        if regla.tipo == "deterioro":
            meses = set(zip(cerrados.ambito, cerrados.periodo_id, strict=True))
            if not any((a, anio_anterior(m)) in meses for a, m in meses):
                return hallazgos + [_fallo(PARTE, f"{aqui}: ningún mes cerrado de tu serie tiene "
                                                  "el mismo mes del año anterior: una regla de "
                                                  "deterioro se compara con él; amplía "
                                                  "valores.sql a más de un año o usa una regla de "
                                                  "umbral")]  # fmt: skip
        h = llamar_pieza(PARTE, "historial", regla, kpis.copy(), muestras.copy(), False)
        problemas = sin_traza(reglas_historial, regla, h, kpis, muestras)
        if problemas:
            return hallazgos + [_fallo(PARTE, f"con tus datos: {p}") for p in problemas]
        f = llamar_pieza(PARTE, "fatiga", h.copy())
        problemas = sin_traza(reglas_fatiga, f, h)
        if problemas:
            return hallazgos + [_fallo(PARTE, f"con tus datos: {p}") for p in problemas]
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)]
    hallazgos.append(_ok(PARTE, f"con tus datos: tu regla {regla.id} en cada mes cerrado, con su "
                                "historial y su fatiga coherentes con la regla de la "
                                "plataforma"))  # fmt: skip
    if escribir:
        ruta = guardar(CSV, h[COLUMNAS].to_csv(index=False))
        hallazgos.append(_ok(PARTE, f"escrito {ruta.parent.name}/{ruta.name} (tu regla en cada "
                                    "ámbito y mes cerrado)"))  # fmt: skip
        linea = (f"salta en {f.saltos} de {f.evaluaciones}; sin referencia: {f.sin_referencia}; "
                 f"muestra insuficiente: {f.muestra_insuficiente}")  # fmt: skip
        if f.aviso == "nunca salta":
            texto = (f"tu regla {regla.id} (solo en tu terminal): {linea}: nunca salta: ¿vigila "
                     "algo que puede pasar? Justifica en tu nota tu margen por el coste de cada "
                     "error")  # fmt: skip
            hallazgos.append(_aviso(PARTE, texto))
        elif f.aviso == "salta demasiado":
            hallazgos.append(_aviso(PARTE, f"tu regla {regla.id} (solo en tu terminal): {linea}: "
                                           "salta demasiado (más de una de cada cinco "
                                           "evaluaciones): una alerta que salta tanto deja de "
                                           "leerse"))  # fmt: skip
        else:
            hallazgos.append(_ok(PARTE, f"tu regla {regla.id} (solo en tu terminal): {linea}"))
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    return parte_de(argv, PARTE, comprobar, __doc__.splitlines()[0])


if __name__ == "__main__":
    sys.exit(main())
