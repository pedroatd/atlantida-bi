"""Validador de los resultados de tu proyecto (resultados/evaluacion.yml).

El fichero tiene dos listas:

- propuestas: las acciones nuevas que propones, con la misma ficha que las acciones de
  definicion.yml (cap. 20), salvo la fecha: una propuesta es futura, así que su inicio es
  posterior al periodo evaluado;
- evaluaciones: cada una mide el efecto de una acción (de definicion.yml o de propuestas), con
  estado plan (solo el diseño) o evaluada (por omisión).

Una evaluación evaluada compara lo que estimas con el efecto que sembraste en tus datos
sintéticos (verdad.json): verdad.campo es la ruta con puntos del valor en verdad.json (por
ejemplo, efecto.factor_espera) y verdad.valor debe ser ese mismo valor. Ningún mensaje imprime un
valor de verdad.json: solo dice si coincide o no. en_unidad es tu conversión del efecto a la
unidad de la estimación; el kit no la comprueba, pero la compara con el intervalo para ver si
recuperado es coherente (sin ella, compara valor y da un AVISO). recuperado: true con un intervalo
que contiene también el 0, o demasiado ancho, da un AVISO: no se rechaza no es recuperar.

La evaluación se ata al diseño de su acción (cap. 20, «ventanas elegidas tras ver los datos»):
un inicio, una ventana o un método distintos de los de la acción dan un AVISO. «Concluyente» sigue
la regla del cap. 20 (la de la plataforma): true o false, o null con motivo_concluyente cuando no
se puede determinar; con tendencia_previa, error_placebo y n_placebos, el kit aplica la regla y
avisa si no coincide.
"""

from __future__ import annotations

import math
import re
from datetime import date
from pathlib import Path

from comun import Problema, dentro, leer_json
from definicion import (
    METODOS,
    _elementos,
    _Informe,
    _numero,
    _sin_completar,
    _unir,
    como_fecha,
    diseno,
    pendiente,
    validar_accion,
)

ESTADOS = frozenset({"plan", "evaluada"})
COMPROBACIONES = frozenset({"tendencias_paralelas", "placebo", "sensibilidad", "sin_contaminacion"})
NO_DISPONIBLE = "no_disponible"
SOLO_EVALUADA = (
    "estimacion", "intervalo", "unidad", "recuperado", "concluyente", "verdad",
    "tendencia_previa", "error_placebo", "n_placebos",
)  # fmt: skip
"""Lo que una evaluación en plan todavía no puede tener: son resultados."""

FACTOR = 2.0
"""Regla de «concluyente» del cap. 20: el efecto supera FACTOR veces la mayor de la tendencia
previa y el error placebo. Es el FACTOR de impacto.py, en platform/accion de la plataforma; una
prueba del kit lo mantiene igual."""
MIN_PLACEBOS = 20
"""Con menos placebos, la regla no decide: concluyente queda vacío (null)."""
ANCHO_MAXIMO = 4
"""recuperado: true con un intervalo más ancho que ANCHO_MAXIMO veces el efecto conocido (en
valor absoluto) da un AVISO: un intervalo así contiene casi cualquier efecto, también el cero."""

_INDICE = re.compile(r"[0-9]+")


class _Todos:
    """Un conjunto que lo contiene todo: sin la definición, las referencias no se comprueban."""

    def __contains__(self, x: object) -> bool:
        return True


def valor_en(datos: object, campo: str) -> object:
    """El valor de ``campo`` (una ruta con puntos e índices: efecto.factor_espera,
    efectos.0.valor) en ``datos``. Lanza KeyError con el tramo que falta."""
    actual = datos
    for tramo in campo.split("."):
        if isinstance(actual, dict) and tramo in actual:
            actual = actual[tramo]
        elif isinstance(actual, list) and _INDICE.fullmatch(tramo) and int(tramo) < len(actual):
            actual = actual[int(tramo)]
        else:
            raise KeyError(tramo)
    return actual


def _booleano(inf: _Informe, e: dict, c: str, clave: str, obligatorio: bool = True):
    v = e.get(clave)
    if v is None:
        if obligatorio:
            inf.fallo(_unir(c, clave), "falta")
        return None
    if pendiente(v):
        return None
    if not isinstance(v, bool):
        inf.fallo(_unir(c, clave), "debe ser true o false")
        return None
    return v


def _intervalo(inf: _Informe, e: dict, c: str) -> tuple[float, float] | None:
    v = e.get("intervalo")
    if v is None or pendiente(v) or (isinstance(v, list) and any(map(pendiente, v))):
        return None
    if not (isinstance(v, list) and len(v) == 2 and all(map(_numero, v)) and v[0] <= v[1]):
        inf.fallo(_unir(c, "intervalo"), "debe ser [mínimo, máximo], dos números")
        return None
    return v[0], v[1]


def _verdad(inf: _Informe, v: dict, c: str, raiz: Path) -> tuple[str, float] | None:
    """Comprueba verdad.valor frente a verdad.json; devuelve el valor con el que se compara el
    intervalo (en_unidad o, si no está, valor) y su nombre."""
    fichero = inf.campo(v, c, "fichero", "texto")
    campo = inf.campo(v, c, "campo", "texto")
    valor = inf.campo(v, c, "valor", "numero")
    en_unidad = inf.campo(v, c, "en_unidad", "numero", obligatorio=False)
    if fichero is not None and campo is not None:  # sin campo, no hay nada que comparar
        ruta = dentro(raiz, fichero)
        if ruta is None:
            inf.fallo(
                _unir(c, "fichero"),
                f"«{fichero}» debe ser una ruta relativa a la raíz de tu entrega, sin .. ni ~",
            )
        else:
            datos, error = leer_json(ruta, raiz)
            if error:
                if error.startswith("no existe"):
                    error = "no existe en tu entrega"
                inf.fallo(_unir(c, "fichero"), f"{fichero}: {error}")
            else:
                try:
                    real = valor_en(datos, campo)
                except KeyError as exc:
                    inf.fallo(
                        _unir(c, "campo"),
                        f"«{campo}» no está en {fichero}: no encuentro el tramo «{exc.args[0]}»",
                    )
                else:
                    if not _numero(real):
                        inf.fallo(_unir(c, "campo"), f"«{campo}» de {fichero} no es un número")
                    elif valor is not None and not math.isclose(valor, real, rel_tol=1e-9):
                        inf.fallo(
                            _unir(c, "valor"),
                            f"no coincide con «{campo}» de {fichero}: corrige verdad.valor aquí, "
                            f"copiándolo de ese campo; {fichero} no se edita a mano (lo escribe "
                            "tu generador: si está mal, vuelve a generarlo)",
                        )
    if en_unidad is not None:
        return "verdad.en_unidad", en_unidad
    if valor is not None:
        return "verdad.valor", valor
    return None


_DEL_DISENO = (
    ("inicio", "inicio", "el inicio"),
    ("ventana_dias", "ventana_dias", "la ventana"),
    ("metodo", "metodo_evaluacion", "el método (metodo_evaluacion)"),
)
"""Campo de la evaluación, campo de la acción y cómo se nombra en el mensaje."""


def _contra_el_diseno(
    inf: _Informe, c: str, accion: str, valores: dict, diseno_: dict, donde: str
) -> None:
    """Un AVISO por cada campo de la evaluación que no es el del diseño de su acción (cap. 20,
    «ventanas elegidas tras ver los datos»)."""
    for clave, de_la_accion, nombre in _DEL_DISENO:
        v, esperado = valores.get(clave), diseno_.get(de_la_accion)
        if v is None or esperado is None or pendiente(esperado) or v == esperado:
            continue
        if clave == "metodo":
            que_hacer = (
                "otro método vale como análisis de sensibilidad: explícalo en el documento, o "
                f"corrige metodo aquí o metodo_evaluacion en {donde}"
            )
        else:
            que_hacer = (
                "la ventana y el inicio se fijan al diseñar la acción: corrige "
                f"{clave} aquí o, si cambió el diseño, cámbialo también en {donde} y explícalo "
                "en el documento"
            )
        inf.aviso(
            _unir(c, clave),
            f"{v} no es {nombre} de {accion} en {donde} ({esperado}) (cap. 20): {que_hacer}",
        )


def _texto_bool(v: bool) -> str:
    return "true" if v else "false"


def _exige(metodo) -> list[str]:
    """Las comprobaciones que exige concluyente: true (cap. 20)."""
    if metodo == "diferencias_en_diferencias":
        return ["placebo", "tendencias_paralelas"]
    return ["placebo"]


def _regla(
    inf: _Informe, e: dict, c: str, estimacion, concluyente, indeterminado: bool, metodo, hechas
) -> None:
    """La regla de «concluyente» del cap. 20, si la evaluación trae con qué aplicarla
    (tendencia_previa, error_placebo, n_placebos): un AVISO si no coincide con concluyente.
    Si la regla daría true pero faltan las comprobaciones que exige true (o, con diferencias en
    diferencias, la tendencia previa), no decide, como el kit del L11: el AVISO nunca invita a
    un true que daría FALLO."""
    tendencia = inf.campo(e, c, "tendencia_previa", "numero", obligatorio=False)
    error = inf.campo(e, c, "error_placebo", "numero", obligatorio=False)
    if error is not None and error < 0:
        inf.fallo(
            _unir(c, "error_placebo"),
            "no puede ser negativo: es la raíz de la media de los cuadrados de los placebos",
        )
        error = None
    n = inf.campo(e, c, "n_placebos", "entero", obligatorio=False)
    if n is not None and n < 0:
        inf.fallo(_unir(c, "n_placebos"), "no puede ser negativo")
        n = None
    if estimacion is None or (concluyente is None and not indeterminado):
        return
    sin_comprobar = [x for x in _exige(metodo) if hechas is not None and x not in hechas]
    if concluyente is True and sin_comprobar:
        return  # ya hay un FALLO: concluyente: true sin las comprobaciones que exige
    faltan = [f"la comprobación {x}" for x in sin_comprobar]
    if metodo == "diferencias_en_diferencias" and tendencia is None:
        faltan.insert(0, "tendencia_previa")
    if n is not None and n < MIN_PLACEBOS:
        decide, porque = None, f"con {n} placebos (menos de {MIN_PLACEBOS})"
    elif error is None:
        return  # sin el error placebo, no hay con qué aplicar la regla
    elif error == 0:
        decide, porque = None, "con error_placebo 0"
    else:
        referencia = max(abs(tendencia) if tendencia is not None else 0.0, error)
        decide, porque = abs(estimacion) > FACTOR * referencia, None
        if decide and faltan:
            decide, porque = None, f"sin {' ni '.join(faltan)}"
    cc = _unir(c, "concluyente")
    regla = f"|estimacion| frente a {FACTOR:g} veces la mayor de |tendencia_previa| y error_placebo"
    if decide is None and not indeterminado:
        antes = (
            f"; antes de declararlo concluyente, añade {' y '.join(faltan)}"
            if faltan and porque.startswith("sin ")
            else ""
        )
        inf.aviso(
            cc,
            f"{porque}, la regla del cap. 20 no decide: escribe concluyente: null y, en "
            f"motivo_concluyente, por qué{antes}",
        )
    elif decide is not None and indeterminado:
        inf.aviso(
            cc,
            f"concluyente: null, pero con estas cifras la regla del cap. 20 ({regla}) decide "
            f"{_texto_bool(decide)}: corrige concluyente aquí, o las cifras",
        )
    elif decide is not None and decide != concluyente:
        inf.aviso(
            cc,
            f"concluyente: {_texto_bool(concluyente)}, pero la regla del cap. 20 ({regla}) da "
            f"{_texto_bool(decide)}: corrige concluyente aquí, o las cifras",
        )


def _evaluacion(
    inf: _Informe,
    e: dict,
    c: str,
    raiz: Path,
    conocidas: set[str],
    disenos: dict[str, tuple[dict, str]] | None = None,
    propias: set[str] | frozenset[str] = frozenset(),
) -> bool:
    """Una evaluación; True si es evaluada y compara con verdad.json (verdad es un mapa).
    ``disenos`` da, por acción, su diseño (definicion.diseno) y dónde está declarado;
    ``propias`` son las propuestas de este fichero."""
    estado = e.get("estado") or "evaluada"
    if pendiente(estado):
        estado = None
    elif not isinstance(estado, str) or estado not in ESTADOS:
        inf.fallo(_unir(c, "estado"), f"«{estado}» no es un valor admitido (evaluada, plan)")
        estado = None
    accion = inf.campo(e, c, "accion", "texto")
    if accion is not None and accion not in conocidas:
        inf.fallo(
            _unir(c, "accion"),
            f"acción desconocida «{accion}»: no está en definicion.yml ni en propuestas",
        )
    if accion in propias and estado == "evaluada" and e.get("ilustrativa") is not True:
        inf.fallo(
            _unir(c, "estado"),
            f"{accion} es una propuesta: empieza después del periodo evaluado y no hay datos con "
            "los que evaluarla; aquí, su evaluación es un plan (estado: plan) o, como en "
            "la entrega de ejemplo, ilustrativa (ilustrativa: true)",
        )
    inf.campo(e, c, "medida", "texto")
    inf.campo(e, c, "tratado", "texto")
    metodo = inf.valor(e, c, "metodo", METODOS)
    inf.campo(e, c, "control", "texto", obligatorio=metodo != "antes_despues")
    inicio = inf.campo(e, c, "inicio", "fecha")
    ventana = inf.campo(e, c, "ventana_dias", "entero")
    if ventana is not None and ventana <= 0:
        inf.fallo(_unir(c, "ventana_dias"), "debe ser mayor que 0")
    if accion is not None and accion in (disenos or {}):
        valores = {"inicio": inicio, "ventana_dias": ventana, "metodo": metodo}
        _contra_el_diseno(inf, c, accion, valores, *disenos[accion])

    cc = _unir(c, "comprobaciones")
    lista = inf.campo(e, c, "comprobaciones", "lista")
    hechas: set[str] | None = set() if lista is not None else None
    for j, x in enumerate(lista or [], 1):
        if pendiente(x):
            hechas = None
        elif not isinstance(x, str) or x not in COMPROBACIONES:
            inf.fallo(
                f"{cc}[{j}]",
                f"«{x}» no es un valor admitido ({', '.join(sorted(COMPROBACIONES))})",
            )
            hechas = None  # con un valor no admitido, las reglas del cap. 20 esperan
        elif hechas is not None:
            hechas.add(x)
    if metodo == "diferencias_en_diferencias" and hechas is not None:
        if not hechas & {"tendencias_paralelas", "placebo"}:
            inf.fallo(
                cc,
                "diferencias_en_diferencias exige comprobar tendencias_paralelas o placebo "
                "(cap. 20)",
            )

    if estado == "plan":
        inf.campo(e, c, "notas_diseno", "texto")
        for clave in SOLO_EVALUADA:
            if e.get(clave) is not None:
                inf.fallo(
                    _unir(c, clave),
                    f"una evaluación en plan no lleva {clave}: cuando la hagas, "
                    "pasa a estado: evaluada",
                )
        inf.aviso(c, "evaluación solo planificada (estado: plan)")
        return False
    if estado != "evaluada":
        return False

    estimacion = inf.campo(e, c, "estimacion", "numero")
    inf.campo(e, c, "unidad", "texto")
    intervalo = _intervalo(inf, e, c)
    indeterminado = "concluyente" in e and e["concluyente"] is None
    if indeterminado:
        concluyente = None
        if e.get("motivo_concluyente") is None:
            inf.fallo(
                _unir(c, "motivo_concluyente"),
                "falta: con concluyente: null, di por qué no se puede determinar (cap. 20)",
            )
        else:
            inf.campo(e, c, "motivo_concluyente", "texto")
    else:
        concluyente = _booleano(inf, e, c, "concluyente")
    if concluyente is True and hechas is not None:
        if faltan := [x for x in _exige(metodo) if x not in hechas]:
            texto = (
                "concluyente: true exige la comprobación placebo (cap. 20)"
                if faltan == ["placebo"]
                else f"concluyente: true con diferencias_en_diferencias exige comprobar "
                f"{' y '.join(faltan)}: la regla del cap. 20 compara con la mayor de la "
                "tendencia previa y el error placebo; añádelas a comprobaciones o escribe "
                "concluyente: false o null"
            )
            inf.fallo(_unir(c, "concluyente"), texto)
    _regla(inf, e, c, estimacion, concluyente, indeterminado, metodo, hechas)
    if _booleano(inf, e, c, "ilustrativa", obligatorio=False) is True:
        inf.aviso(
            _unir(c, "ilustrativa"),
            "cifras ilustrativas: en tu proyecto, la evaluación tiene que ser real",
        )

    cv = _unir(c, "verdad")
    verdad = e.get("verdad")
    if verdad is None:
        inf.fallo(
            cv,
            f"falta: {{fichero, campo, valor, en_unidad}} de tu verdad.json, o {NO_DISPONIBLE} "
            "con su motivo",
        )
        return False
    if pendiente(verdad):
        return False
    if verdad == NO_DISPONIBLE:
        inf.campo(e, c, "motivo", "texto")
        inf.aviso(
            cv,
            "no_disponible: sin verdad.json con el que comparar; en tu proyecto propio, "
            "compara con el efecto de tus datos sintéticos",
        )
        return False
    if not isinstance(verdad, dict):
        inf.fallo(cv, f"debe ser {{fichero, campo, valor, en_unidad}} o {NO_DISPONIBLE}")
        return False

    comparado = _verdad(inf, verdad, cv, raiz)
    recuperado = _booleano(inf, e, c, "recuperado")
    cr = _unir(c, "recuperado")
    dentro_del_intervalo = sin_potencia = None
    if comparado is not None and intervalo is not None:
        dentro_del_intervalo = intervalo[0] <= comparado[1] <= intervalo[1]
        con_el_cero = intervalo[0] <= 0 <= intervalo[1]
        muy_ancho = intervalo[1] - intervalo[0] > ANCHO_MAXIMO * abs(comparado[1])
        # sin efecto conocido (0), basta con que el intervalo tenga el 0
        sin_potencia = dentro_del_intervalo and comparado[1] != 0 and (con_el_cero or muy_ancho)
        if comparado[0] == "verdad.valor" and recuperado is not None:
            inf.aviso(
                _unir(cv, "en_unidad"),
                "falta: sin en_unidad, el kit compara verdad.valor con el intervalo, como si "
                "ya estuviera en la unidad de tu estimación; si tu efecto sembrado es un factor "
                "(multiplica), añade en_unidad con tu conversión a esa unidad; si es aditivo, "
                "en_unidad es el mismo valor",
            )
    if recuperado is True:
        if e.get("intervalo") is None:
            inf.aviso(
                cr,
                "sin intervalo no se puede comprobar la recuperación: añade intervalo: "
                "[mínimo, máximo]",
            )
        elif dentro_del_intervalo is False:
            inf.fallo(
                cr,
                f"recuperado: true, pero {comparado[0]} está fuera del intervalo: o no lo "
                "has recuperado o la conversión no es correcta",
            )
        elif sin_potencia and con_el_cero:
            inf.aviso(
                cr,
                f"recuperado: true, pero el intervalo contiene el 0 además de {comparado[0]}: no "
                "distingue el efecto sembrado de ningún efecto; en el documento, di que el "
                "efecto no se rechaza, no que se recupera (escribe recuperado: false con su "
                "explicacion, o estrecha el intervalo)",
            )
        elif sin_potencia:
            inf.aviso(
                cr,
                f"recuperado: true, pero el intervalo es más de {ANCHO_MAXIMO} veces más ancho "
                f"que {comparado[0]} (en valor absoluto): tan ancho contiene casi cualquier "
                "efecto, también el cero; en el documento, di que el efecto no se rechaza, no "
                "que se recupera (o estrecha el intervalo)",
            )
    elif recuperado is False:
        if inf.campo(e, c, "explicacion", "texto") is not None:
            if dentro_del_intervalo and not sin_potencia:
                inf.aviso(
                    cr,
                    f"recuperado: false, pero {comparado[0]} está dentro del intervalo: "
                    "revisa si lo has recuperado",
                )
            else:
                inf.aviso(cr, "efecto no recuperado: en el documento, explica por qué")
    return True


def validar(
    ev: object,
    raiz: Path,
    acciones: set[str],
    periodo: tuple[date, date] | None,
    ruta: str = "resultados/evaluacion.yml",
    *,
    ids_def: dict[str, set[str]] | None = None,
    con_sinteticos: bool = False,
    disenos: dict[str, dict] | None = None,
    sentidos: dict[str, object] | None = None,
) -> list[Problema]:
    """Los problemas de un evaluacion.yml ya leído.

    ``acciones`` son los ids de las acciones de definicion.yml; se les suman los de propuestas.
    ``periodo`` es el periodo evaluado de la definición (o None). ``ids_def`` son los ids de la
    definición (definicion.ids): con ellos se comprueban las referencias de las propuestas.
    ``con_sinteticos`` dice si la entrega tiene la pieza sinteticos: entonces al menos una
    evaluación evaluada debe comparar con verdad.json. ``disenos`` es el diseño de cada acción
    de la definición (definicion.disenos) y ``sentidos``, el de cada KPI (definicion.sentidos):
    con ellos, cada evaluación se compara con el diseño de su acción y el criterio de éxito de
    cada propuesta, con el sentido de su KPI. Las propuestas se comparan siempre."""
    if not isinstance(ev, dict):
        return [Problema("FALLO", f"{ruta}: debe ser un diccionario con propuestas y evaluaciones")]
    inf = _Informe(ruta)
    _sin_completar(ev, "", inf)
    i = ids_def if ids_def is not None else {k: _Todos() for k in ("actores", "kpis", "objetivos")}
    de_la_definicion = set(acciones)
    propias: set[str] = set()
    de_cada: dict[str, tuple[dict, str]] = {
        a: (d, "definicion.yml") for a, d in (disenos or {}).items()
    }

    propuestas = inf.campo(ev, "", "propuestas", "lista_o_vacia", obligatorio=False)
    for c, p in _elementos(propuestas, "propuestas"):
        if pendiente(p):
            continue
        inf.problemas += validar_accion(p, c, i, ruta, sentidos)
        if not isinstance(p, dict):
            continue
        ident = inf.campo(p, c, "id", "texto")
        if ident is not None:
            if ident in de_la_definicion:
                inf.fallo(
                    _unir(c, "id"),
                    f"«{ident}» repetido: ya es una acción de definicion.yml; dale otro id",
                )
            else:
                if ident in propias:
                    inf.fallo(_unir(c, "id"), f"«{ident}» repetido en propuestas; dale otro id")
                propias.add(ident)
                de_cada.setdefault(ident, (diseno(p), f"propuestas de {ruta}"))
        inicio = como_fecha(p.get("inicio"))
        if periodo is not None and inicio is not None and inicio <= periodo[1]:
            inf.fallo(
                _unir(c, "inicio"),
                f"{inicio} no es posterior al periodo evaluado ({periodo[1].year}): una propuesta "
                "es futura; si ya ha empezado, es una acción de definicion.yml",
            )

    conocidas = de_la_definicion | propias
    evaluaciones = inf.campo(ev, "", "evaluaciones", "lista")
    con_verdad = False
    for c, e in _elementos(evaluaciones, "evaluaciones"):
        if pendiente(e):
            continue
        if not isinstance(e, dict):
            inf.fallo(c, "debe ser un diccionario con accion, estado, medida, metodo…")
            continue
        con_verdad |= _evaluacion(inf, e, c, Path(raiz), conocidas, de_cada, propias)
    if con_sinteticos and evaluaciones is not None and not con_verdad:
        inf.fallo(
            "evaluaciones",
            "tu entrega tiene sintéticos (piezas.sinteticos): al menos una evaluación "
            "evaluada debe comparar con tu verdad.json (verdad: {fichero, campo, valor, "
            "en_unidad})",
        )
    return inf.problemas
