"""Evalúa en Python la fórmula de un KPI de atlantida.yml sobre valores ya agregados (la misma
gramática que atlantida_dbt.formulas compila a SQL): + - * /, paréntesis, constantes y max(x).
Una división por 0 o un dato ausente dan None (sin medida), nunca un error."""

from __future__ import annotations

import ast
from collections.abc import Mapping


def evaluar(formula: str, valores: Mapping[str, float | None]) -> float | None:
    return _nodo(ast.parse(formula, mode="eval").body, valores)


def _nodo(n, v):
    match n:
        case ast.BinOp(left=a, op=op, right=b):
            x, y = _nodo(a, v), _nodo(b, v)
            if x is None or y is None:
                return None
            if isinstance(op, ast.Div):
                return None if y == 0 else x / y
            operaciones = {ast.Add: lambda: x + y, ast.Sub: lambda: x - y, ast.Mult: lambda: x * y}
            if type(op) not in operaciones:
                raise ValueError(f"operador no admitido en la fórmula: {type(op).__name__}")
            return operaciones[type(op)]()
        case ast.UnaryOp(op=ast.USub(), operand=a):
            x = _nodo(a, v)
            return None if x is None else -x
        case ast.Name(id=nombre):
            valor = v.get(nombre)
            return None if valor is None else float(valor)
        case ast.Constant(value=c) if isinstance(c, int | float) and not isinstance(c, bool):
            return float(c)
        case ast.Call(func=ast.Name(id="max"), args=[arg], keywords=[]):
            return _nodo(arg, v)
        case _:
            raise ValueError(f"elemento no admitido en la fórmula: {ast.dump(n)[:60]}")


def denominadores(formula: str) -> set[str]:
    """Métricas que aparecen en el denominador de alguna división de la fórmula."""
    out: set[str] = set()
    for n in ast.walk(ast.parse(formula, mode="eval").body):
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
            out.update(x.id for x in ast.walk(n.right) if isinstance(x, ast.Name))
    return out
