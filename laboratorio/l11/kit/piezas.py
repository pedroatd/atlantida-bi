"""Tus piezas del laboratorio L11, para tu proyecto: las mismas cinco funciones, con los mismos
nombres y el mismo orden de parámetros, que las de la parte guiada (fatiga.py, plan.py y
contraste.py de la plataforma), sobre los tipos del kit (Alerta, Fatiga, Disparo,
ContextoDestino, Plan y Tratamiento de comun.py, con los mismos campos y «unidades» donde
Atlántida dice «hoteles»). Puedes partir de tu solución de la parte guiada: cambia los import (las
utilidades del kit están en comun.py) y los nombres que el kit dice de otra forma (hoteles →
unidades, hotel_id → unidad_id, guest_id → individuo_id, rate_restriction → regla, guest_flag →
marca, regla_pms → regla_destino, CADENA → TOTAL; los candidatos de una marca traen
individuo_id, seleccionado, grupo y ya_marcado).

- alerta (capítulo 18, «Alertas y umbrales»): historial y fatiga;
- accion (capítulos 13 y 20): planificar;
- impacto (capítulo 20): estimar (con una rama más que en la guiada: grupo_control, porque el
  L12 admite ese método) y solapes.

Cada función lleva su marca «# COMPLETA» y lanza HuecoSinCompletar mientras no la completes:
make comprobar dice entonces «sin completar» en su parte, con el fichero y la línea. Cuando la
completes, borra su marca. Las pruebas de pruebas_piezas.py (test_alerta_*, test_accion_* y
test_impacto_*, las mismas reglas que las de la parte guiada, con datos de Huerta Común) dicen lo
que se espera; make comprobar las ejecuta, y make alerta, make accion y make impacto, las de su
parte."""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd
from comun import (  # noqa: F401 (para tus piezas)
    DID,
    GRUPO_CONTROL,
    TOTAL,
    Alerta,
    ContextoDestino,
    Disparo,
    Fatiga,
    FilaDestino,
    HuecoSinCompletar,
    Plan,
    Tratamiento,
    Ventana,
    _de_ambito,
    _extension,
    _valor,
    anio_anterior,
    controles_protegidos,
    desplazar,
    dispara,
    extensiones,
    muestra_suficiente,
    nombre_lote,
    set_by,
    umbral_efectivo,
)

# --- alerta ---------------------------------------------------------------------------------------

MAX_PROPORCION = 0.2
"""Una buena alerta calla casi siempre: si salta en más de una de cada cinco evaluaciones,
revísala."""

COLUMNAS = ["ambito", "periodo_id", "valor", "referencia", "umbral", "muestra_ok", "salta"]


def historial(
    regla: Alerta, kpis: pd.DataFrame, muestras: pd.DataFrame, ignorar_muestra: bool = False
) -> pd.DataFrame:
    """Una fila por ámbito y mes cerrado (completo) del KPI de la regla, en orden de ámbito y mes:
    su valor, la referencia (el mismo mes del año anterior, en deterioro), el umbral efectivo, si
    la muestra llega al mínimo y si la regla salta. Sin referencia, referencia y umbral nulos."""
    # COMPLETA: devuelve un DataFrame con las columnas de COLUMNAS y una fila por ámbito y mes
    # cerrado del KPI de la regla (cap. 18, «Alertas y umbrales»). El kit arma «kpis» desde tu
    # valores.sql: periodo_id, tipo_periodo (mes, lo pone el kit), completo (true si no lo
    # traes), ambito, kpi y valor; y «muestras» desde su columna muestra: periodo_id, ambito,
    # metrica (un nombre interno del kit: en l11.yml solo escribes minimo) y valor:
    # - solo las filas de kpis de regla.kpi y regla.periodo con completo verdadero, y solo los
    #   ámbitos de la regla (_de_ambito: la fila TOTAL o la de cada unidad);
    # - referencia: en deterioro, el valor del mismo ámbito en anio_anterior(mes); si no hay,
    #   None (y el umbral también); en umbral, None;
    # - umbral: umbral_efectivo(regla, referencia); muestra_ok: muestra_suficiente con los
    #   valores de regla.muestra_minima.metrica en «muestras» para el mes y su referencia (o True
    #   con ignorar_muestra);
    # - salta: lo que diga dispara(regla, valor, referencia, muestras, ignorar_muestra). No
    #   reimplementes la regla: es la misma que la de la plataforma.
    # Ejemplo de forma (Huerta Común: la merma de la cosecha de las parcelas P1 y P2, con margen
    # 0,03 por encima): con la merma de P1 en 2031-01 a 0,15 y en 2030-01 a 0,10, su fila es
    # («P1», «2031-01», 0,15, 0,10, 0,13, True, True); la de 2030-01, sin año anterior, lleva
    # referencia y umbral None y salta False. Las pruebas test_alerta_* dicen cada caso.
    raise HuecoSinCompletar("piezas.py, historial", "la regla en cada ámbito y mes cerrado, con "
                                                    "su referencia, su umbral y si salta (pieza "
                                                    "alerta)")  # fmt: skip


def fatiga(h: pd.DataFrame) -> Fatiga:
    """Cuántas evaluaciones hay (las filas con valor del KPI; las que no lo tienen se cuentan
    aparte, sin dato), cuántas saltan, cuántas no tienen con qué compararse (sin umbral) y cuántas
    no llegan a la muestra mínima. El aviso se decide sobre las evaluaciones con umbral y muestra
    suficiente: ninguna o ningún salto, «nunca salta»; más de MAX_PROPORCION, «salta
    demasiado»."""
    # COMPLETA: devuelve una Fatiga con los recuentos del historial «h» (cap. 18, «Alertas y
    # umbrales»):
    # - sin_dato: las filas sin valor del KPI; las demás son las evaluaciones;
    # - de las evaluaciones: saltos (salta), sin_referencia (sin umbral) y muestra_insuficiente
    #   (con umbral pero sin muestra_ok);
    # - aviso: sobre las evaluaciones con umbral y muestra suficiente, «nunca salta» si no hay
    #   ninguna o ninguna salta, «salta demasiado» si la proporción de saltos pasa de
    #   MAX_PROPORCION y None si no.
    # Ejemplo de forma (Huerta Común): un historial de 12 meses de la parcela P1, uno sin dato,
    # dos sin el año anterior, ninguno con poca muestra y tres saltos da Fatiga(11, 3, 2, 0, 1,
    # «salta demasiado»). Las pruebas test_alerta_fatiga_* dicen cada caso.
    raise HuecoSinCompletar("piezas.py, fatiga", "cuántas veces salta la regla en su historial y "
                                                 "su aviso (pieza alerta)")  # fmt: skip


# --- accion ---------------------------------------------------------------------------------------


def planificar(
    d, x: Disparo, alerta_ref: int | None, ctx: ContextoDestino, cand: pd.DataFrame
) -> Plan:
    """Filas que la acción de la alerta escribiría en el destino, sin las que ya están."""
    # COMPLETA: devuelve el Plan del lote del disparo «x» (caps. 13 y 20): su lote (nombre_lote),
    # la acción de x.accion_id (en d.acciones), alerta_ref, las filas, cuántas omites, la tabla de
    # su regla_destino (regla o marca) y las unidades excluidas y extendidas:
    # - regla: con x.ambito TOTAL, todas las unidades de ctx.unidades; si no, la de x.ambito; sin
    #   las de controles_protegidos (van a «excluidos» como «P5 (motivo)»); una FilaDestino por
    #   unidad libre (su id, ctx.unidades) y canal de ctx.canales_ota, ordenadas por
    #   (unidad_id, channel_id) aunque ctx.unidades venga en otro orden, salvo las que ya
    #   están en ctx.reglas_vigentes (omitidas); clave: unidad_id, channel_id, rate_plan_id (None),
    #   from_date (ctx.hoy en ISO) y rule (el valor de la regla); la fila, la clave y to_date
    #   (None), parametro y las marcas de tiempo; extendidos: las de extensiones(…) en las que
    #   escribes;
    # - marca: los candidatos seleccionados del grupo tratamiento, ordenados por individuo_id
    #   aunque cand venga en otro orden (el plan es determinista); omite los
    #   ya_marcado y los que ya están en ctx.marcados; clave: individuo_id y flag (el valor de la
    #   marca); la fila, la clave, reason (un texto que explica la marca) y las marcas de tiempo;
    # - las marcas de tiempo (set_at, created_at, updated_at) son ctx.instante en ISO y set_by,
    #   set_by(lote); las columnas exactas, las de comun.COLUMNAS_PLAN. Usa el reloj del destino
    #   (ctx.hoy, ctx.instante), nunca el del sistema.
    # Ejemplo de forma (Huerta Común: un turno mínimo de riego por parcela y canal de reparto):
    # para la parcela P2 con los canales 7 y 9 y el turno ya vigente en el 9, el plan lleva una
    # fila (P2, canal 7) y omitidas 1; si P3 es de control con su evaluación abierta, un disparo
    # de toda la huerta la deja en excluidos y no escribe en ella. Las pruebas test_accion_* dicen
    # cada caso, y la guarda del kit (destino.validar_plan) rechaza un plan que no siga las reglas.
    raise HuecoSinCompletar("piezas.py, planificar", "las filas del lote que la acción "
                                                     "escribiría, sin las que ya están ni las "
                                                     "unidades de control (pieza "
                                                     "accion)")  # fmt: skip


# --- impacto --------------------------------------------------------------------------------------


def estimar(metodo: str, tipo: str, ap, dp, ac=None, dc=None) -> float | None:
    # COMPLETA: devuelve la estimación del efecto con los valores del KPI antes y después en el
    # piloto (ap, dp) y en el control (ac, dc) (cap. 20, «Diferencias en diferencias»):
    # - tipo «umbral»: el nivel después, sin comparación;
    # - metodo antes_despues: la variación del piloto, una diferencia (variacion_absoluta) o un
    #   cociente menos uno (variacion_relativa);
    # - metodo DID (diferencias en diferencias): la variación del piloto descontada la del
    #   control: en variacion_absoluta, la resta de las dos diferencias, (dp − ap) − (dc − ac);
    #   en variacion_relativa, el cociente de los dos cocientes menos uno, (dp/ap)/(dc/ac) − 1;
    # - metodo GRUPO_CONTROL (grupo_control, la rama que no está en la guiada): el piloto frente
    #   al control después, dp − dc (variacion_absoluta) o dp / dc − 1 (variacion_relativa);
    # - None si falta un valor que hace falta (también el control en DID y en grupo_control) o si
    #   un denominador es 0.
    # Ejemplo de forma (Huerta Común: los kilos por parcela del piloto con el riego nuevo y del
    # control sin él): con ap = 100, dp = 120, ac = 50 y dc = 55, antes y después absoluto da 20;
    # diferencias en diferencias absoluto, 15, y relativo, 1,2 / 1,1 − 1 (un 9 % más que el
    # control); y grupo_control absoluto, 65. Las pruebas test_impacto_* dicen cada caso.
    raise HuecoSinCompletar("piezas.py, estimar", "el efecto por antes y después, por diferencias "
                                                  "en diferencias o por grupo de control (pieza "
                                                  "impacto)")  # fmt: skip


def solapes(
    d, a, kpi: str, unidades: Iterable[str], trat: list[Tratamiento]
) -> tuple[list[str], list[str]]:
    """Otras acciones activas en algún día de la ventana evaluada de «a» o de su ventana de
    comparación un año antes, separadas en (1) las que además tratan a alguna de las unidades
    comparadas y pueden mover el KPI evaluado: su efecto puede mezclarse con el de «a»; y (2) las
    que solo coinciden en el tiempo (otras unidades u otros KPI)."""
    # COMPLETA: devuelve dos listas de ids de acción, ordenadas (cap. 20, «Contaminación entre
    # acciones y solapes»):
    # - los tramos: la ventana evaluada de a.evaluacion (una Ventana, con sus días según
    #   _extension) y la misma un año antes (desplazar);
    # - cada Tratamiento de «trat» que no sea el de «a» y esté en marcha en algún tramo
    #   (en_el_tiempo) va a la primera lista si además toca a alguna de «unidades» con ese
    #   «kpi» en algún tramo (toca), y a la segunda si no;
    # - nunca «a» en ninguna de las dos.
    # Ejemplo de forma (Huerta Común: la evaluación del riego nuevo en las parcelas P1 y P2):
    # un taller de compostaje en P2 durante la ventana, que puede mover los kilos, va a la
    # primera lista; una feria en el mercadillo esos días, que no trata a ninguna parcela, a la
    # segunda: (["X2"], ["X5"]). Las pruebas test_impacto_solapes_* dicen cada caso.
    raise HuecoSinCompletar("piezas.py, solapes", "las otras acciones que coinciden con la "
                                                  "comparación: las que pueden mezclarse con su "
                                                  "efecto y las que solo coinciden en el tiempo "
                                                  "(pieza impacto)")  # fmt: skip
