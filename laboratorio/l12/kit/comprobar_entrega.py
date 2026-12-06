"""Comprobador de la entrega de tu proyecto final (laboratorio L12).

Tu entrega es el repositorio git de tu proyecto (el del L0). En su raíz, entrega.yml dice dónde
está cada pieza. El comprobador mira, por grupos y en este orden:

- repositorio: ejecuta el comprobador del kit del L0 (L0_KIT) sobre tu repositorio y conserva sus
  líneas FALLO y AVISO tal cual. Es el único grupo que busca contraseñas y el .env;
- preguntas: entre 3 y 5, cada una trazable a un actor, un objetivo y unos KPI de tu definición;
- definicion: tu definicion.yml (objetivos, actores, métricas base, KPI y acciones);
- resultados: la respuesta y la evidencia de cada pregunta;
- evaluacion: resultados/evaluacion.yml, frente a tu verdad.json si tienes sintéticos;
- codigo: el README.md, las piezas de código y de datos en seguimiento, sin carpetas generadas
  (target/, logs/, .venv/, node_modules/), con versiones fijadas;
- documentos: el PDF del documento y el de las transparencias, con su fuente al lado.

Uso (lo hace make comprobar ENTREGA=… SOLO=… L0_KIT=…):

    python comprobar_entrega.py ENTREGA [--solo GRUPO] [--l0-kit RUTA]

Una línea FALLO o AVISO por problema y, al final, «OK entrega: … lista (N avisos)» con salida 0,
o, con salida 1, el número de fallos y el primer grupo por el que empezar (SOLO=…), todo en la
salida estándar. Ningún mensaje imprime una contraseña, un token ni un valor de tu verdad.json.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import definicion
import evaluacion
import piezas
from comun import Problema, entorno_git, git, leer_yaml

GRUPOS = (
    "repositorio",
    "preguntas",
    "definicion",
    "resultados",
    "evaluacion",
    "codigo",
    "documentos",
)
"""Los grupos de comprobaciones, en el orden en que se ejecutan."""
ORDEN_DEL_CAPITULO = (
    "preguntas",
    "definicion",
    "resultados",
    "evaluacion",
    "codigo",
    "repositorio",
    "documentos",
)
"""El orden de los pasos del capítulo, con el que el resumen dice por qué grupo empezar (el
mismo de la línea de COMPLETA): repositorio se ejecuta el primero, pero se corrige con codigo."""
L0_POR_OMISION = Path(__file__).resolve().parent.parent / "l00-kit"
_NIVELES = ("FALLO", "AVISO")


def repositorio(raiz: Path, l0_kit: Path) -> list[Problema]:
    """Las líneas FALLO y AVISO del comprobador del kit del L0 sobre ``raiz``, tal cual. Se
    ejecuta como un proceso aparte, con este mismo Python y rutas absolutas; su línea «OK
    proyecto…» y su resumen se descartan, y su código de salida no cuenta: cuenta este kit."""
    script = Path(l0_kit) / "comprobar_proyecto.py"
    if not script.is_file():
        mensaje = f"repositorio: no existe L0_KIT={l0_kit}: fija L0_KIT=ruta/al/l00-kit"
        return [Problema("FALLO", mensaje)]
    r = subprocess.run(
        [sys.executable, str(script.resolve()), str(Path(raiz).resolve())],
        capture_output=True,
        text=True,
        env=entorno_git(),  # el L0 ejecuta git: sin la configuración que traiga la entrega
    )
    problemas = []
    for linea in r.stdout.splitlines():
        nivel, _, mensaje = linea.partition(" ")
        if nivel in _NIVELES and mensaje:
            problemas.append(Problema(nivel, mensaje))
    if r.returncode not in (0, 1) or (r.returncode == 1 and not problemas):
        problemas.append(
            Problema(
                "FALLO",
                f"repositorio: el comprobador del L0 ({script}) no ha terminado bien "
                f"(salida {r.returncode}): para ver su error, ejecútalo a mano: "
                f'cd "{Path(l0_kit).resolve()}" && make comprobar '
                f'PROYECTO="{Path(raiz).resolve()}"',
            )
        )
    return problemas


def _git_raiz(raiz: Path) -> Problema | None:
    """Un FALLO si ``raiz`` no es la raíz de un repositorio git; None si lo es."""
    r = git(raiz, "rev-parse", "--show-toplevel")
    if r.returncode != 0:
        motivo = next((x.strip() for x in r.stderr.splitlines() if x.strip()), "")
        if motivo and "not a git repository" not in motivo:
            if "dubious ownership" in motivo:
                arreglo = (
                    "la carpeta es de otro usuario (pasa en /mnt/c de WSL); si es tu proyecto, "
                    f'git config --global --add safe.directory "{raiz}"'
                )
            else:
                arreglo = f'para ver el error completo, git -C "{raiz}" status'
            return Problema(
                "FALLO", f"entrega: git no puede leer el repositorio {raiz}: {motivo}: {arreglo}"
            )
        return Problema(
            "FALLO",
            f"entrega: {raiz} no es un repositorio git (falta la carpeta .git/): tu entrega es el "
            "repositorio de tu proyecto, con su historia; si es un zip, que lleve .git/, o fija "
            "ENTREGA=ruta/a/tu-proyecto",
        )
    if Path(r.stdout.strip()).resolve() != raiz.resolve():
        return Problema(
            "FALLO",
            f"entrega: {raiz} no es la raíz de su repositorio git (está dentro de "
            f"{r.stdout.strip()}): fija ENTREGA=ruta/a/la/raíz/de/tu-proyecto",
        )
    return None


def _seguimiento(raiz: Path) -> list[str]:
    """Lo que está en el índice de git (git ls-files): lo que entrará en el commit."""
    salida = git(raiz, "ls-files", "-z").stdout
    return [r for r in salida.split("\0") if r]


def _leer_pieza(raiz: Path, entrega: dict, clave: str) -> tuple[object | None, str, list]:
    """El documento YAML de una pieza que lee el kit (definicion o evaluacion), su ruta relativa
    y los problemas al leerlo. Si entrega.yml no da una ruta válida, no hay documento ni
    problemas: ya los ha dado cargar_entrega."""
    ruta = piezas.ruta_de(raiz, entrega, clave)
    if not isinstance(ruta, Path):
        return None, "", []
    rel = ruta.relative_to(raiz).as_posix()
    if not ruta.is_file():
        que = "es una carpeta: da la ruta del fichero" if ruta.is_dir() else "no existe"
        return (
            None,
            rel,
            [
                Problema(
                    "FALLO",
                    f"{piezas.RUTA}: piezas.{clave}: {que} {rel} (la ruta se lee desde la raíz "
                    "de tu entrega)",
                )
            ],
        )
    # Una clave repetida en definicion.yml es un FALLO (F11, U22); en evaluacion.yml, un AVISO.
    avisos: list[str] = []
    repetidas = "fallo" if clave == "definicion" else "aviso"
    d, error = leer_yaml(ruta, raiz, repetidas=repetidas, avisos=avisos)
    if error:
        return None, rel, [Problema("FALLO", f"{rel}: {error}")]
    if d is None:  # vacío o solo con comentarios: no hay nada que validar, y eso es un FALLO
        mensaje = (
            f"{rel}: está vacío o solo tiene comentarios: complétalo a partir del de plantilla/ "
            "del kit"
        )
        return None, rel, [Problema("FALLO", mensaje)]
    return d, rel, [Problema("AVISO", f"{rel}: {a}") for a in avisos]


def _acciones_de(ev: object) -> set[str]:
    """Las acciones que nombran las evaluaciones: sin la definición, no se comprueban."""
    lista = ev.get("evaluaciones") if isinstance(ev, dict) else None
    return {
        e["accion"]
        for e in (lista if isinstance(lista, list) else [])
        if isinstance(e, dict) and isinstance(e.get("accion"), str)
    }


def problemas(raiz: Path, solo: str | None = None, l0_kit: Path | None = None) -> list[Problema]:
    """Los problemas de la entrega ``raiz``: de todos los grupos o solo del grupo ``solo``."""
    return [x for _, x in por_grupo(raiz, solo, l0_kit)]


def por_grupo(
    raiz: Path, solo: str | None = None, l0_kit: Path | None = None
) -> list[tuple[str, Problema]]:
    """Como ``problemas``, cada uno con su grupo («entrega» si es de la entrega entera: la
    carpeta, el repositorio o entrega.yml)."""
    raiz = Path(raiz)
    if solo is not None and solo not in GRUPOS:
        raise ValueError(f"grupo desconocido: {solo}")
    grupos = GRUPOS if solo is None else (solo,)
    if not raiz.is_dir():
        mensaje = (
            f"entrega: no existe la carpeta {raiz}: fija ENTREGA=ruta/a/tu-proyecto (por "
            "omisión, ../.., con el kit en laboratorios/l12-kit de tu proyecto)"
        )
        return [("entrega", Problema("FALLO", mensaje))]
    sin_git = _git_raiz(raiz)
    if sin_git is not None:
        return [("entrega", sin_git)]

    ps: list[tuple[str, Problema]] = []

    def anota(grupo: str, lista: list[Problema]) -> None:
        ps.extend((grupo, x) for x in lista)

    if "repositorio" in grupos:
        anota("repositorio", repositorio(raiz, L0_POR_OMISION if l0_kit is None else Path(l0_kit)))
    if grupos == ("repositorio",):
        return ps

    entrega, carga = piezas.cargar_entrega(raiz)
    anota("entrega", carga)
    if entrega is None:
        return ps
    seguimiento = _seguimiento(raiz)

    d, rel_definicion, al_leer_definicion = _leer_pieza(raiz, entrega, "definicion")
    legible = isinstance(d, dict)
    ids = definicion.ids(d) if legible else {}

    if "preguntas" in grupos:
        anota("preguntas", piezas.preguntas(entrega, ids))
    if "definicion" in grupos:
        anota("definicion", al_leer_definicion)
        if d is not None:
            anota("definicion", definicion.validar(d, ruta=rel_definicion))
    if "resultados" in grupos:
        anota("resultados", piezas.respuestas(entrega, raiz))
    if "evaluacion" in grupos:
        ev, rel, al_leer = _leer_pieza(raiz, entrega, "evaluacion")
        anota("evaluacion", al_leer)
        if ev is not None:
            anota(
                "evaluacion",
                evaluacion.validar(
                    ev,
                    raiz,
                    ids.get("acciones", set()) if legible else _acciones_de(ev),
                    definicion.periodo_evaluado(d) if legible else None,
                    ruta=rel,
                    ids_def=ids if legible else None,
                    con_sinteticos=piezas.ruta_de(raiz, entrega, "sinteticos") is not None,
                    disenos=definicion.disenos(d) if legible else None,
                    sentidos=definicion.sentidos(d) if legible else None,
                ),
            )
    if "codigo" in grupos:
        anota("codigo", piezas.readme(raiz))
        anota("codigo", piezas.codigo(raiz, entrega, seguimiento))
        anota("codigo", piezas.versiones(raiz, seguimiento))
    if "documentos" in grupos:
        anota("documentos", piezas.documentos(raiz, entrega, seguimiento=seguimiento))
    return ps


def _fallos(n: int) -> str:
    return "1 fallo" if n == 1 else f"{n} fallos"


def primer_grupo(por_corregir: list[str]) -> str | None:
    """El primer grupo con fallos en el orden del capítulo (``ORDEN_DEL_CAPITULO``)."""
    return next((g for g in ORDEN_DEL_CAPITULO if g in por_corregir), None)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("entrega", type=Path, help="la raíz del repositorio de tu proyecto")
    p.add_argument("--solo", choices=GRUPOS, help="comprueba solo este grupo")
    p.add_argument("--l0-kit", type=Path, default=L0_POR_OMISION, help="la carpeta del kit del L0")
    a = p.parse_args(argv)
    raiz = a.entrega.expanduser()  # ~ sin expandir (zsh no lo hace tras «=»)
    con_grupo = por_grupo(raiz, a.solo, a.l0_kit.expanduser())
    ps = [x for _, x in con_grupo]
    for x in ps:
        print(f"{x.nivel} {x.mensaje}")
    fallos = sum(x.nivel == "FALLO" for x in ps)
    avisos = len(ps) - fallos
    if fallos:
        # El resumen, al final de la salida estándar: tras decenas de líneas, es lo que se lee
        # (también con | less o | tee).
        print(f"\n{_fallos(fallos)}: {'corrígelo' if fallos == 1 else 'corrígelos'} y vuelve "
              "a ejecutar make comprobar")  # fmt: skip
        sin_completar = sum(x.nivel == "FALLO" and "sin completar" in x.mensaje for x in ps)
        if sin_completar:
            print(
                f"{sin_completar} de ellos son COMPLETA sin sustituir: ve grupo a grupo, en el "
                "orden del capítulo (SOLO=preguntas, después definicion, resultados, evaluacion…)"
            )
        por_corregir = [g for g, x in con_grupo if x.nivel == "FALLO"]
        primero = primer_grupo(por_corregir)
        if primero is not None and a.solo is None:
            print(
                f"Empieza por el grupo {primero} ({_fallos(por_corregir.count(primero))}): make "
                f"comprobar SOLO={primero} (con tu ENTREGA=…, si la fijaste)"
            )
        return 1
    cuantos = "1 aviso" if avisos == 1 else f"{avisos} avisos"
    if a.solo:
        print(
            f"OK entrega: {raiz} lista ({cuantos}) solo en el grupo {a.solo}: la entrega "
            "completa se comprueba sin SOLO"
        )
    else:
        print(f"OK entrega: {raiz} lista ({cuantos})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
