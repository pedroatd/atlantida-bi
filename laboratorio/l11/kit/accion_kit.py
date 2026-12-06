"""Tu acción (make accion, make accion-estado, make revertir y make destino-nuevo): tu pieza
«accion» (planificar de piezas.py) con sus pruebas de pruebas_piezas.py y, después, el lote de
ejercicio de la acción de l11.yml con tus datos:

- un disparo de ejercicio (rotulado EJERCICIO), en la unidad de accion.unidad y el mes del reloj
  del destino: el lote no depende de que tu regla salte;
- tus candidatos (accion.sql_candidatos) y lo que ya está vigente en tu sistema
  (accion.sql_vigentes) y en tu destino de prácticas;
- el plan de tu pieza, juzgado por la guarda del kit (destino.validar_plan) antes de escribir,
  también en simulado: si algo falla, el lote no se escribe;
- el mismo lote con el reloj dentro de la evaluación de la acción (su primer día): ninguna fila
  toca una unidad de control, aunque hoy el reloj ya haya pasado su corte.

Simulado por omisión: dice si el lote escribiría filas y deja el detalle en salida/accion.md. Con
ESCRIBIR=1 lo escribe en tu destino de prácticas (salida/destino.sqlite), auditado en dos fases e
idempotente; make revertir LOTE=… ESCRIBIR=1 lo deshace. Nada sale de salida/ y nada se escribe en
tu base: sus consultas son de solo lectura."""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import destino
import pandas as pd
from comun import (
    DID,
    GRUPO_CONTROL,
    KIT,
    TOTAL,
    Conexion,
    Disparo,
    HuecoSinCompletar,
    Problema,
    Veredicto,
    _aviso,
    _fallo,
    _numero,
    _ok,
    accion_de,
    asegurar_ruta,
    comprobar_pieza,
    consultar,
    controles_protegidos,
    de_problema,
    definicion_kit,
    ejecutar,
    estado,
    faltan_columnas,
    guardar,
    imprimir,
    leer_definicion,
    leer_l11,
    llamar_pieza,
    sobrantes,
)

PARTE = "accion"
MD = "accion.md"
ALERTA_EJERCICIO = "EJERCICIO"
COLUMNAS_MARCA = ["individuo_id", "seleccionado", "grupo", "ya_marcado"]
GRUPOS = ("tratamiento", "control")


def _entero(v) -> int:
    x = _numero(v)
    if x is None or x != int(x):
        raise ValueError
    return int(x)


def leer_candidatos(
    tipo: str, columnas: list[str], filas: list[tuple], aqui: str, con_unidad: bool = False
):
    """(unidades, canales, cand, avisos) de accion.sql_candidatos: en una regla, las unidades
    (código → id) y las subunidades; en una marca, los candidatos (individuo_id, seleccionado,
    grupo, ya_marcado y, si la trae, unidad: el código de la unidad de cada individuo,
    obligatoria con «con_unidad»). Los mensajes nombran la columna y la fila, nunca un valor."""
    if tipo == "regla":
        faltan_columnas(columnas, ("unidad", "unidad_id", "channel_id"), aqui,
                        "unidad (su código), unidad_id y channel_id")  # fmt: skip
        avisos = sobrantes(columnas, ("unidad", "unidad_id", "channel_id"), aqui, "sql_candidatos")
        i = [columnas.index(c) for c in ("unidad", "unidad_id", "channel_id")]
        unidades: dict[str, int] = {}
        canales: set[int] = set()
        for n, fila in enumerate(filas, 1):
            codigo, uid, canal = (fila[j] for j in i)
            if codigo is None or not str(codigo).strip():
                raise Problema(f"{aqui}: la fila {n} no trae la unidad (su código)")
            try:
                uid, canal = _entero(uid), _entero(canal)
            except (TypeError, ValueError):
                raise Problema(
                    f"{aqui}: en la fila {n}, unidad_id y channel_id son enteros"
                ) from None
            codigo = str(codigo).strip()
            if unidades.setdefault(codigo, uid) != uid:
                raise Problema(f"{aqui}: la fila {n} da otro unidad_id a una unidad: uno por "
                               "unidad")  # fmt: skip
            canales.add(canal)
        vacio = pd.DataFrame(columns=COLUMNAS_MARCA)
        return unidades, sorted(canales), vacio, avisos
    if con_unidad:  # la acción se mide con control: la guarda mira la unidad de cada individuo
        faltan_columnas(columnas, ("unidad",), aqui, "unidad (el código de la unidad de cada "
                        "individuo), porque tu acción se mide con control")  # fmt: skip
    que = "individuo_id, seleccionado, grupo (tratamiento o control) y ya_marcado"
    faltan_columnas(columnas, COLUMNAS_MARCA, aqui, que)
    avisos = sobrantes(columnas, (*COLUMNAS_MARCA, "unidad"), aqui, "sql_candidatos")
    nombres = COLUMNAS_MARCA + (["unidad"] if "unidad" in columnas else [])
    i = [columnas.index(c) for c in nombres]
    salida, vistos = [], set()
    for n, fila in enumerate(filas, 1):
        ident, sel, grupo, ya, *unidad = (fila[j] for j in i)
        try:
            ident = _entero(ident)
        except (TypeError, ValueError):
            raise Problema(f"{aqui}: en la fila {n}, individuo_id es un entero") from None
        if not isinstance(sel, bool) or not isinstance(ya, bool):
            raise Problema(f"{aqui}: en la fila {n}, seleccionado y ya_marcado son true o false")
        if grupo not in GRUPOS:
            raise Problema(f"{aqui}: en la fila {n}, grupo es tratamiento o control")
        if unidad and (unidad[0] is None or not str(unidad[0]).strip()):
            raise Problema(f"{aqui}: la fila {n} no trae la unidad (su código)")
        if ident in vistos:
            raise Problema(f"{aqui}: la fila {n} repite un individuo_id: uno por individuo")
        vistos.add(ident)
        salida.append((ident, sel, grupo, ya, *(str(u).strip() for u in unidad)))
    return {}, [], pd.DataFrame(salida, columns=nombres), avisos


def leer_vigentes(tipo: str, columnas: list[str], filas: list[tuple], aqui: str) -> set:
    """Lo que ya está vigente en tu sistema (accion.sql_vigentes): en una regla, (unidad_id,
    channel_id, rule); en una marca, (individuo_id, flag)."""
    nombres = ("unidad_id", "channel_id", "rule") if tipo == "regla" else ("individuo_id", "flag")
    faltan_columnas(columnas, nombres, aqui, ", ".join(nombres))
    i = [columnas.index(c) for c in nombres]
    salida = set()
    for n, fila in enumerate(filas, 1):
        try:
            if tipo == "regla":
                salida.add((_entero(fila[i[0]]), _entero(fila[i[1]]), str(fila[i[2]])))
            else:
                salida.add((_entero(fila[i[0]]), str(fila[i[1]])))
        except (TypeError, ValueError):
            raise Problema(f"{aqui}: en la fila {n}, los id son enteros") from None
    return salida


def contrastar_controles(
    a, accion, impacto, conocidas: set | None, con_control: bool, cuales: str = "sql_candidatos"
) -> None:
    """Las unidades de control de la acción (accion.controles), antes de planificar: no vacías si
    se mide con control, cada una entre tus unidades («conocidas», las de «cuales», si se saben)
    y con todas las de impacto.grupos.control si mides esta acción. Problema con la clave."""
    if con_control and not a.controles:
        raise Problema(f"{a.donde_controles}: «controles» está vacío y tu acción se mide con "
                       f"{accion.metodo_evaluacion}: pon tus unidades de control (las de "
                       "impacto.grupos.control), que el lote no debe tocar")  # fmt: skip
    if conocidas is not None:
        for j, c in enumerate(a.controles, 1):
            if c not in conocidas:
                raise Problema(f"{a.donde_controles}: accion.controles[{j}] no está entre las "
                               f"unidades de {cuales}: escribe el código de una de tus "
                               "unidades")  # fmt: skip
    if impacto is not None and impacto.accion == a.id and set(impacto.control) - set(a.controles):
        raise Problema(f"{a.donde_controles}: «controles» no trae todas las unidades de "
                       "impacto.grupos.control: añádelas, para que el lote no toque tu control "
                       "mientras lo mides")  # fmt: skip


def preparar(l11, abrir: Callable, kit: Path = KIT, leer_destino: bool = True):
    """(d, x, ctx, cand, avisos): la definición para las piezas, el disparo de ejercicio, el
    contexto del destino y los candidatos, leídos de tu base (solo lectura) y del destino (sin
    «leer_destino», make comprobar, no lo abre)."""
    a = l11.accion
    defi = leer_definicion(l11.definicion, l11.definicion_relativa)
    accion = accion_de(defi, a.id, completa=False)
    con_control = accion.metodo_evaluacion in (DID, GRUPO_CONTROL)
    con = abrir()
    columnas, filas = consultar(ejecutar, con, a.sql_candidatos, a.donde_candidatos,
                                "accion.sql_candidatos")  # fmt: skip
    unidades, canales, cand, avisos = leer_candidatos(a.tipo, columnas, filas, a.donde_candidatos,
                                                      con_unidad=con_control)  # fmt: skip
    if a.tipo == "regla" and (not unidades or not canales):
        raise Problema(f"{a.donde_candidatos}: sql_candidatos no devuelve ninguna unidad con su "
                       "subunidad: la regla no tendría dónde escribirse")  # fmt: skip
    if a.tipo == "regla" and a.unidad != TOTAL and a.unidad not in unidades:
        raise Problema(f"{a.donde_candidatos}: la unidad del ejercicio (accion.unidad) no está "
                       "entre las de sql_candidatos")  # fmt: skip
    if a.tipo == "regla":
        conocidas, cuales = set(unidades), "sql_candidatos"
    elif "unidad" in cand.columns and len(cand):  # una unidad de control puede no tener candidatos
        grupos = (*l11.impacto.piloto, *l11.impacto.control) if l11.impacto is not None else ()
        conocidas, cuales = set(cand.unidad) | set(grupos), "sql_candidatos ni de impacto.grupos"
    else:
        conocidas, cuales = None, ""
    contrastar_controles(a, accion, l11.impacto, conocidas, con_control, cuales)
    if a.tipo == "marca":
        if a.unidad != TOTAL:
            avisos.append(f"{a.donde_unidad}: en una marca, «unidad» es {TOTAL}: el lote es de "
                          f"todos tus candidatos (escribe unidad: {TOTAL})")  # fmt: skip
        if not (cand.seleccionado.astype(bool) & (cand.grupo == "tratamiento")).any():
            avisos.append(f"{a.donde_candidatos}: sql_candidatos no devuelve ningún candidato "
                          "seleccionado del grupo tratamiento: revisa la consulta (el lote no "
                          "escribiría nada)")  # fmt: skip
    vigentes = set()
    if a.sql_vigentes is not None:
        columnas, filas = consultar(ejecutar, con, a.sql_vigentes, a.donde_vigentes,
                                    "accion.sql_vigentes")  # fmt: skip
        vigentes = leer_vigentes(a.tipo, columnas, filas, a.donde_vigentes)
    ctx = destino.contexto(kit, unidades, canales, vigentes if a.tipo == "regla" else set(),
                           vigentes if a.tipo == "marca" else set(),
                           leer_destino=leer_destino)  # fmt: skip
    d = definicion_kit(defi, l11)
    ambito = a.unidad if a.tipo == "regla" else TOTAL
    destinatario = l11.regla.destinatario if l11.regla is not None else ""
    x = Disparo(ALERTA_EJERCICIO, accion.kpi_exito or "", ambito, f"{ctx.hoy:%Y-%m}", None, None,
                accion.id, destinatario)  # fmt: skip
    return d, x, ctx, cand, avisos


def completo(d, x, ctx, cand, plan) -> list[str]:
    """Si el plan trae (o cuenta como omitidas) todas las filas que pide la acción: una por unidad
    libre y subunidad en una regla, una por candidato seleccionado del grupo tratamiento en una
    marca. Sin recuentos en el mensaje."""
    accion = {a.id: a for a in d.acciones}[x.accion_id]
    if accion.regla_destino.tabla == "regla":
        codigos = sorted(ctx.unidades) if x.ambito == TOTAL else [x.ambito]
        de_control = controles_protegidos(d, accion, ctx.hoy)
        esperadas = len([c for c in codigos if c not in de_control]) * len(ctx.canales_ota)
        que = "una fila por unidad libre (sin las de control) y subunidad"
    else:
        elegidos = cand[cand.seleccionado.astype(bool) & (cand.grupo == "tratamiento")]
        if "unidad" in cand.columns:  # sin los de las unidades de control
            elegidos = elegidos[~elegidos.unidad.isin(controles_protegidos(d, accion, ctx.hoy))]
        esperadas = len(elegidos)
        que = "una fila por candidato seleccionado del grupo tratamiento"
    if len(plan.filas) + plan.omitidas != esperadas:
        return [f"el plan lleva {que}, o la cuenta en omitidas si ya está: le faltan o le sobran"]
    return []


def con_el_reloj_en_la_evaluacion(d, x, ctx, cand) -> list[str]:
    """La protección de los controles, ejercida aunque el reloj del destino ya haya pasado el
    corte (datos históricos): el mismo lote planificado por tu pieza con el reloj en el primer día
    de la evaluación de la acción pasa la guarda del kit y ninguna fila toca una unidad de control
    con su evaluación abierta ese día. Nada se escribe; sin unidades ni fechas en el mensaje."""
    accion = {a.id: a for a in d.acciones}[x.accion_id]
    dia = accion.evaluacion.desde
    if not controles_protegidos(d, accion, dia):
        return []
    otro = dataclasses.replace(
        ctx, hoy=dia, instante=ctx.instante + timedelta(days=(dia - ctx.hoy).days)
    )
    y = dataclasses.replace(x, periodo_id=f"{dia:%Y-%m}")
    plan = llamar_pieza(PARTE, "planificar", d, y, None, otro, cand.copy())
    problemas = [p for p in destino.validar_plan(d, y, None, plan, otro, cand, destino.TOPE_FILAS)
                 if p != destino.TOPE_SUPERADO]  # fmt: skip
    if not problemas and accion.regla_destino.tabla == "regla":
        de_control = controles_protegidos(d, accion, dia)
        prot = {otro.unidades[c] for c in de_control if c in otro.unidades}
        if any(f.clave.get("unidad_id") in prot for f in plan.filas):
            problemas.append("una fila escribe en una unidad de control con su evaluación abierta")
    return [f"con el reloj dentro de la evaluación de tu acción, la guarda del kit rechaza el "
            f"plan: {p}" for p in problemas]  # fmt: skip


def comprobar(l11, con_base: bool, abrir: Callable, escribir: bool = False, kit: Path = KIT):
    """Tu pieza (sus pruebas) y, con tu base, el plan del lote de ejercicio con tus datos, juzgado
    por la guarda del kit; con «escribir», lo escribe en tu destino de prácticas. Devuelve los
    veredictos y el plan (o None)."""
    hallazgos = comprobar_pieza(PARTE)
    faltan = None in (l11.accion, l11.definicion)
    if any(h.nivel == "FALLO" for h in hallazgos) or not con_base or faltan:
        return hallazgos, None
    try:  # make comprobar (escribir None) no abre el destino
        d, x, ctx, cand, avisos = preparar(l11, abrir, kit, leer_destino=escribir is not None)
        hallazgos += [_aviso(PARTE, a) for a in avisos]
        plan = llamar_pieza(PARTE, "planificar", d, x, None, ctx, cand.copy())
        problemas = destino.validar_plan(d, x, None, plan, ctx, cand, destino.TOPE_FILAS)
        if problemas:
            rechazos = [f"con tus datos: la guarda del kit rechaza el plan: {p}; nada escrito"
                        for p in problemas]  # fmt: skip
            return hallazgos + [_fallo(PARTE, r) for r in rechazos], None
        problemas = completo(d, x, ctx, cand, plan) or con_el_reloj_en_la_evaluacion(
            d, x, ctx, cand
        )
        if problemas:
            return hallazgos + [_fallo(PARTE, f"con tus datos: {p}") for p in problemas], None
    except HuecoSinCompletar as exc:
        return hallazgos + [de_problema(PARTE, exc)], None
    except Problema as exc:
        return hallazgos + [de_problema(PARTE, exc)], None
    hallazgos.append(_ok(PARTE, "con tus datos: el plan del lote de ejercicio pasa la guarda del "
                                "kit y trae todas las filas que pide tu acción"))  # fmt: skip
    if escribir is None:  # make comprobar: sin salida/
        return hallazgos, plan
    tabla = plan.tabla
    ya = (
        "sin repetir las marcas que ya estaban"
        if tabla == "marca"
        else "sin repetir las reglas vigentes"
    )
    if escribir:
        try:
            escritas = destino.aplicar(kit, plan, ctx)
        except Problema as exc:
            return hallazgos + [de_problema(PARTE, exc)], plan
        if escritas:
            hallazgos.append(_ok(PARTE, f"ESCRITO lote {plan.lote} en {tabla} de tu destino de "
                                        f"prácticas ({ya}). Para deshacerlo: make revertir "
                                        f"LOTE={plan.lote} ESCRIBIR=1"))  # fmt: skip
        else:
            hallazgos.append(_ok(PARTE, f"SIN CAMBIOS lote {plan.lote}: ninguna fila nueva "
                                        f"({ya})"))  # fmt: skip
    elif plan.filas:
        hallazgos.append(_ok(PARTE, f"SIMULADO lote {plan.lote}: escribiría filas en {tabla} "
                                    f"({ya}); nada escrito. Para escribir en tu destino de "
                                    "prácticas: make accion ESCRIBIR=1"))  # fmt: skip
    else:
        hallazgos.append(_ok(PARTE, f"SIMULADO lote {plan.lote}: nada que escribir ({ya})."))
    ruta = guardar(MD, informe(plan, escribir, escritas if escribir else None), kit)
    hallazgos.append(_ok(PARTE, f"el detalle del lote, en {ruta.parent.name}/{ruta.name}"))
    return hallazgos, plan


def informe(plan, escrito: bool, escritas: int | None) -> str:
    """salida/accion.md: el lote, su tabla y sus recuentos (son agregados de tus datos: solo en
    tu salida/)."""
    lineas = [
        f"# Lote {plan.lote}",
        "",
        f"- Acción: {plan.accion_id}; tabla del destino: {plan.tabla}.",
        f"- Filas del plan: {len(plan.filas)}; omitidas (ya estaban): {plan.omitidas}.",
    ]
    if plan.excluidos:
        lineas.append("- Sin tocar las unidades de control: " + ", ".join(plan.excluidos) + ".")
    if plan.extendidos:
        lineas.append("- Extendida a sus antiguas unidades de control (evaluación cerrada): "
                      + ", ".join(plan.extendidos) + ".")  # fmt: skip
    if escrito:
        lineas.append(f"- Escritas en tu destino de prácticas: {escritas}.")
    else:
        lineas.append("- Simulado: nada escrito (make accion ESCRIBIR=1 lo escribe).")
    return "\n".join(lineas) + "\n"


def _cerrar(hallazgos: list[Veredicto], titulo: str = PARTE) -> int:
    imprimir(list(dict.fromkeys(hallazgos)))
    print(f"{titulo}: {estado(PARTE, hallazgos)}")
    return 1 if any(h.nivel == "FALLO" for h in hallazgos) else 0


def main(argv: list[str] | None = None, kit: Path = KIT) -> int:
    import argparse

    argv = list(sys.argv[1:] if argv is None else argv)
    orden = argv.pop(0) if argv and argv[0] in ("plan", "estado", "revertir", "nuevo") else "plan"
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--l11", type=Path, default=kit / "l11.yml")
    ap.add_argument("--sin-base", action="store_true", help="no conecta: solo tu pieza")
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--olvidar", action="store_true")
    ap.add_argument("--lote", default="")
    args = ap.parse_args(argv)
    asegurar_ruta()
    if orden == "estado":
        try:
            lotes = destino.estado(kit)
        except Problema as exc:
            return _cerrar([de_problema(PARTE, exc)])
        if not lotes:
            return _cerrar([_ok(PARTE, "tu destino de prácticas no tiene ningún lote escrito (make "
                                       "accion ESCRIBIR=1 escribe el de ejercicio)")])  # fmt: skip
        return _cerrar([_ok(PARTE, f"lote {lote}: {e}") for lote, e in lotes])
    if orden == "revertir":
        try:
            que, _ = destino.revertir(kit, args.lote, args.escribir, args.olvidar)
        except Problema as exc:
            return _cerrar([de_problema(PARTE, exc)])
        frases = {
            "revertido": f"REVERTIDO lote {args.lote}: cerradas sus reglas y borradas sus marcas "
                         "(la auditoría lo guarda)",
            "revertiría": f"SIMULADO lote {args.lote}: cerraría sus reglas y borraría sus marcas; "
                          f"nada cambiado. Para hacerlo: make revertir LOTE={args.lote} ESCRIBIR=1",
            "nada": f"SIN CAMBIOS lote {args.lote}: no le queda nada vivo que deshacer",
            "olvidaría": f"SIMULADO lote {args.lote}: lo marcaría como obsoleto (es de otra "
                         f"época). Para hacerlo: make revertir LOTE={args.lote} ESCRIBIR=1 "
                         "OLVIDAR=1",
            "olvidado": f"OLVIDADO lote {args.lote}: marcado como obsoleto (era de otra época)",
        }  # fmt: skip
        return _cerrar([_ok(PARTE, frases[que])])
    if orden == "nuevo":
        if not destino.ruta_destino(kit).is_file():
            texto = ("aún no tienes destino de prácticas: lo crea la primera vez make accion "
                     "ESCRIBIR=1; no hay nada que vaciar")  # fmt: skip
            return _cerrar([_ok(PARTE, texto)])
        if not args.escribir:
            texto = (
                "SIMULADO: vaciaría regla y marca de tu destino de prácticas y empezaría otra "
                "época (la auditoría se queda). Para hacerlo: make destino-nuevo ESCRIBIR=1"
            )
            return _cerrar([_ok(PARTE, texto)])
        try:
            apartado = destino.nuevo(kit)
        except Problema as exc:
            return _cerrar([de_problema(PARTE, exc)])
        if apartado:
            texto = (f"tu destino de prácticas no se podía leer: guardado como salida/"
                     f"{destino.DANADO} y creado otro, que empieza otra época, vacío (su auditoría "
                     "empieza de cero)")  # fmt: skip
        else:
            texto = ("tu destino de prácticas empieza otra época: regla y marca, vacías; la "
                     "auditoría de los lotes anteriores se queda")  # fmt: skip
        return _cerrar([_ok(PARTE, texto)])
    l11, problemas = leer_l11(args.l11)
    hallazgos = [p for p in problemas if p.que in (PARTE, args.l11.name)]
    abrir = Conexion()
    try:
        if l11 is not None and not any(p.sin_completar or p.nivel == "FALLO" for p in hallazgos):
            suyos, _ = comprobar(l11, not args.sin_base, abrir, args.escribir, kit)
            hallazgos += suyos
        elif l11 is not None:
            hallazgos += comprobar_pieza(PARTE)
    except Problema as exc:
        hallazgos.append(de_problema(PARTE, exc))
    finally:
        abrir.cerrar()
    return _cerrar(hallazgos)


if __name__ == "__main__":
    sys.exit(main())
