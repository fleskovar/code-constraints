"""The statements that a tagged region covers, for activities and sequences."""

from __future__ import annotations

import ast
from collections.abc import Iterator

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def statements_in_range(tree: ast.Module, start: int, end: int) -> list[ast.stmt]:
    """The statements whose first line is strictly between the tag lines.

    They come from one block: the body of the innermost function that holds the
    region, or a block inside that body (a region in a `while` body). With no
    such function, the module statements in the range.
    """
    holders = [
        fn for fn in ast.walk(tree)
        if isinstance(fn, _FUNCTIONS) and fn.lineno < start <= _last_line(fn.body[-1])
    ]
    # The latest start is the innermost function. On a tie, the one found last.
    for fn in sorted(holders, key=lambda f: f.lineno)[::-1]:
        found = _in_block(fn.body, start, end)
        if found:
            return found
    return [s for s in tree.body if start < s.lineno < end]


def _in_block(block: list[ast.stmt], start: int, end: int) -> list[ast.stmt]:
    direct = [s for s in block if start < s.lineno < end]
    if direct:
        return direct
    for stmt in block:
        if stmt.lineno < start <= _last_line(stmt) and not isinstance(
            stmt, (*_FUNCTIONS, ast.ClassDef)
        ):
            for inner in _blocks(stmt):
                found = _in_block(inner, start, end)
                if found:
                    return found
    return []


def _blocks(stmt: ast.stmt) -> Iterator[list[ast.stmt]]:
    """The blocks of a compound statement, in source order."""
    for node in (stmt, *getattr(stmt, "handlers", []), *getattr(stmt, "cases", [])):
        yield getattr(node, "body", [])
    yield getattr(stmt, "orelse", [])
    yield getattr(stmt, "finalbody", [])


def _last_line(stmt: ast.stmt) -> int:
    return stmt.end_lineno or stmt.lineno
