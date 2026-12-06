"""Execution contexts (spec 19.1, 20.9).

A context names where code runs: a thread, an event loop, a request handler, a
process. Contexts come from two places, and tags win where both apply:

* `contexts:` in the settings part of `.cdec/rules.yaml`::

      contexts:
        simulation: ["Game.SceneManager.**", "Game.Systems.**"]
        network:    { match: ["Net.**"], multiplicity: "1" }

* `@context("simulation")` on a class or an operation.

Multiplicity (`×1`, `×N`, `?`) comes from the context, from a
`@multiplicity("N")` tag, or from `multiplicity:` in `.cdec/effects.yaml`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from code_constraints.core.model import Project
from code_constraints.lint.rules.base import match_any_glob


@dataclass
class Context:
    name: str
    match: list[str] = field(default_factory=list)
    multiplicity: str = "?"


@dataclass
class ContextMap:
    contexts: dict[str, Context] = field(default_factory=dict)
    #: qualified name (class or function) -> context, from tags
    tagged: dict[str, str] = field(default_factory=dict)
    multiplicity_tags: dict[str, str] = field(default_factory=dict)

    def of(self, function_qn: str, owner: str = "") -> str:
        for qn in (function_qn, owner):
            if qn and qn in self.tagged:
                return self.tagged[qn]
        for name, ctx in self.contexts.items():
            if match_any_glob(function_qn, ctx.match) or (owner and match_any_glob(owner, ctx.match)):
                return name
        return ""

    def multiplicity(self, function_qn: str, owner: str = "", fallback: str = "") -> str:
        for qn in (function_qn, owner):
            if qn and qn in self.multiplicity_tags:
                return self.multiplicity_tags[qn]
        if fallback:
            return fallback
        ctx = self.contexts.get(self.of(function_qn, owner))
        return ctx.multiplicity if ctx else "?"

    def names(self) -> list[str]:
        return sorted({*self.contexts, *self.tagged.values()})


def load_contexts(config_dir: Path | None, project: Project | None) -> ContextMap:
    cmap = ContextMap()
    if config_dir is not None:
        from code_constraints.core.rulesdoc import RULES_FILENAME, RulesFileError, load_document

        try:
            raw = load_document(config_dir / RULES_FILENAME).get("contexts") or {}
        except RulesFileError:
            raw = {}
        cmap.contexts = parse_contexts(raw)
    if project is not None:
        for cls in project.iter_classes():
            _tag(cmap, cls.qualified_name, cls.rules)
            for op in cls.operations:
                _tag(cmap, f"{cls.qualified_name}.{op.name}", op.rules)
    return cmap


def parse_contexts(raw: Any) -> dict[str, Context]:
    if not isinstance(raw, dict):
        raise ValueError("'contexts' must be a mapping of context name to globs")  # noqa: TRY004
    out: dict[str, Context] = {}
    for name, spec in raw.items():
        if isinstance(spec, list):
            out[str(name)] = Context(str(name), [str(g) for g in spec])
        elif isinstance(spec, dict):
            out[str(name)] = Context(
                str(name),
                [str(g) for g in spec.get("match") or []],
                str(spec.get("multiplicity", "?")),
            )
        elif isinstance(spec, str):
            out[str(name)] = Context(str(name), [spec])
        else:
            raise ValueError(f"context {name!r}: expected a list of globs or a mapping")  # noqa: TRY004
    return out


def _tag(cmap: ContextMap, qn: str, rules: list[Any]) -> None:
    for r in rules:
        value = _first_arg(r)
        if not value:
            continue
        if r.name == "context":
            cmap.tagged[qn] = value
        elif r.name == "multiplicity":
            cmap.multiplicity_tags[qn] = value


def _first_arg(rule: Any) -> str:
    text = rule.args[0] if rule.args else next(iter(rule.kwargs.values()), "")
    if not text:
        return ""
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        value = text.strip().strip('"').strip("'")
    return str(value)
