"""Modelo de reglas (línea base sin aprendizaje): léxico de aspectos y de polaridad con negación,
frase a frase. Sirve para comparar: si un modelo aprendido no lo supera, no aporta. Ante un
empate entre frases del mismo aspecto, pesa la queja (sesgo de negatividad)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pandas as pd
import yaml

from . import ASPECTOS

VENTANA_NEGACION = 4  # palabras antes de la de polaridad en las que un «no» la invierte
RUTA_LEXICO = Path(__file__).with_name("lexico.yml")


@dataclass(frozen=True)
class Lexico:
    aspectos: dict[str, tuple[str, ...]]
    positivas: tuple[str, ...]
    negativas: tuple[str, ...]
    negadores: frozenset[str]


@cache
def cargar_lexico(ruta: Path | None = None) -> Lexico:
    datos = yaml.safe_load((ruta or RUTA_LEXICO).read_text(encoding="utf-8"))
    if set(datos["aspectos"]) != set(ASPECTOS) or not all(
        isinstance(n, str) for n in datos["negadores"]
    ):
        raise ValueError(
            "lexico.yml: deben estar los aspectos del contrato y los negadores entre comillas."
        )
    return Lexico(
        {a: tuple(datos["aspectos"][a]) for a in ASPECTOS},
        tuple(datos["positivas"]),
        tuple(datos["negativas"]),
        frozenset(datos["negadores"]),
    )


def normalizar(texto: str) -> str:
    sin = "".join(
        c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", sin)


def frases(texto: str) -> list[str]:
    plano = normalizar(texto)
    for patron, sustituto in MODISMOS:
        plano = patron.sub(sustituto, plano)
    partes = re.split(r"[.!?;]+|\s+(?:pero|aunque|sin embargo)\s+", plano)
    return [f.strip() for f in partes if f.strip()]


MODISMOS = (  # expresiones que no se leen palabra a palabra
    (re.compile(r"\bno (?:podia|puede|podria|pudo) ser (?:mejor|mas perfect\w+)"), "excelente"),
    (re.compile(r"\bsin (?:ninguna )?duda\b"), ""),  # «sin duda excelente»: no es una negación
    (re.compile(r"\bun poco\b"), ""),  # atenuador: «un poco ruidosa» sigue siendo queja
)
COMAS_CORTAN_NEGACION = (
    True  # la negación no cruza comas ni dos puntos (mejor en entrenamiento y validación)
)


def _palabras(frase: str) -> tuple[list[str], list[str]]:
    """Palabras de la frase y el separador que sigue a cada una (comas, dos puntos...)."""
    ms = list(re.finditer(r"\w+", frase))
    seps = [frase[m.end() : ms[i + 1].start()] if i + 1 < len(ms) else "" for i, m in enumerate(ms)]
    return [m.group() for m in ms], seps


def _aparece(raiz: str, frase: str, palabras: list[str]) -> list[int]:
    """Posiciones (índice de palabra) donde aparece la raíz o la expresión de varias palabras."""
    if " " in raiz:
        return [
            len(re.findall(r"\w+", frase[: m.start()]))
            for m in re.finditer(rf"\b{re.escape(raiz)}", frase)
        ]
    return [i for i, p in enumerate(palabras) if p.startswith(raiz)]


def _negada(i: int, palabras: list[str], seps: list[str], lexico: Lexico) -> bool:
    for k in range(i - 1, max(0, i - VENTANA_NEGACION) - 1, -1):
        sep = seps[k]
        if ":" in sep or (COMAS_CORTAN_NEGACION and "," in sep):
            return False
        if palabras[k] in lexico.negadores:
            return True
    return False


def _puntuar(frase: str, palabras: list[str], lexico: Lexico) -> int:
    """Suma de polaridades de la frase. Cada palabra aporta como mucho una vez por signo (la raíz
    «ruid» y «ruidos» no suman −2 en «ruidosa»), y los sustantivos de aspecto no son indicios."""
    _, seps = _palabras(frase)
    golpes: set[tuple[int, int]] = set()
    for raices, signo in ((lexico.positivas, 1), (lexico.negativas, -1)):
        for raiz in raices:
            golpes.update((i, signo) for i in _aparece(raiz, frase, palabras))
    return sum(-s if _negada(i, palabras, seps, lexico) else s for i, s in golpes)


def _etiqueta(puntos: int) -> str:
    return "pos" if puntos > 0 else "neg" if puntos < 0 else "neu"


def predecir_reglas(textos: Iterable[str], lexico: Lexico | None = None) -> pd.DataFrame:
    lexico = lexico or cargar_lexico()
    filas = []
    for texto in textos:
        fila = dict.fromkeys(ASPECTOS, "ausente")
        mejor = dict.fromkeys(ASPECTOS, -1)
        total = 0
        for f in frases(texto or ""):
            palabras, _ = _palabras(f)
            p = _puntuar(f, palabras, lexico)
            total += p
            for a, raices in lexico.aspectos.items():
                if any(_aparece(r, f, palabras) for r in raices) and (
                    abs(p) > mejor[a] or (abs(p) == mejor[a] and p < 0)
                ):
                    fila[a], mejor[a] = _etiqueta(p), abs(p)
        filas.append({"tono": _etiqueta(total), **fila})
    return pd.DataFrame(filas, columns=["tono", *ASPECTOS])
