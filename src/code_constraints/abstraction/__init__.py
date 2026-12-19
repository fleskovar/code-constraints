"""Abstraction candidates: functions, methods and classes that look like one shared
abstraction. The engine parses the code and does not run it.

`find_candidates(root, lang)` is the one entry point. It returns plain rows (the JSON
shape of `cdec abstractions --format json`), so that the `abstraction-candidates` rule,
the command and the Odin port all speak the same data. With `backend: odin`, the
compiled port computes the rows (`cdec-odin abstractions`).

The method is in docs/ABSTRACTION_CANDIDATES.md.
"""

from __future__ import annotations

import sys
from typing import Any

from code_constraints.abstraction.compare import KINDS, VERDICTS, Match, find_matches
from code_constraints.abstraction.frontend import Frontend, Unit, languages, profile, source_files
from code_constraints.core.sources import Source, SourceTree

DEFAULT_THRESHOLD = 0.8
DEFAULT_MIN_TOKENS = 40

__all__ = ["DEFAULT_MIN_TOKENS", "DEFAULT_THRESHOLD", "KINDS", "VERDICTS", "find_candidates", "format_text",
           "hint", "index_tree", "languages"]


def hint(verdict: str) -> str:
    hints: dict[str, str] = profile("python")["hints"]
    return hints[verdict]


def index_tree(root: Source, lang: str) -> list[Unit]:
    """Index each function, method and class of a source tree. A file that cannot be
    read is skipped with a message on stderr."""
    fe = Frontend(lang)
    units: list[Unit] = []
    for path, rel, module in source_files(SourceTree.of(root), fe.p):
        try:
            data = path.read_bytes()
        except OSError as exc:
            print(f"cdec abstractions: skip {rel.as_posix()}: {exc}", file=sys.stderr)
            continue
        units += fe.index(data, rel.as_posix(), module.as_posix())
    return units


def _row(match: Match) -> dict[str, Any]:
    def side(u: Unit) -> dict[str, Any]:
        return {"qualname": u.qualname, "path": u.path, "line": u.lineno, "kind": u.kind}

    return {
        "score": match.score,
        "token_score": match.token_score,
        "verdict": match.verdict.kind,
        "reason": match.reason,
        "notes": list(match.verdict.notes),
        "hint": hint(match.verdict.kind),
        "a": side(match.a),
        "b": side(match.b),
    }


def find_candidates(
    root: str | Source,
    lang: str,
    threshold: float = DEFAULT_THRESHOLD,
    min_tokens: int = DEFAULT_MIN_TOKENS,
) -> list[dict[str, Any]]:
    """The candidate pairs of a source tree with a score of `threshold` or more, best
    first. Units with fewer than `min_tokens` tokens are left out."""
    from code_constraints import backend

    if backend.uses_odin(root):
        try:
            rows: list[dict[str, Any]] = backend.odin_abstractions(root, lang, threshold, min_tokens)
        except backend.EngineError as exc:
            raise ValueError(str(exc)) from exc
        return rows
    units = index_tree(SourceTree.of(root), lang)
    return [_row(m) for m in find_matches(units, threshold, min_tokens)]


def format_text(rows: list[dict[str, Any]]) -> str:
    """The text report: one block for each pair."""
    def where(side: dict[str, Any]) -> str:
        return f"{side['path']}:{side['line']} {side['kind']} {side['qualname']}"

    lines = []
    indent = " " * 42
    for r in rows:
        lines.append(f"{r['score']:.3f}  {r['verdict']:<17}{r['reason']:<18}{where(r['a'])}")
        lines.append(f"{indent}{where(r['b'])}")
        lines += [f"       - {note}" for note in r["notes"]]
        lines.append(f"       hint: {r['hint']}")
        lines.append("")
    return "\n".join(lines)
