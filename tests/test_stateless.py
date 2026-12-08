"""`@stateless` and the `stateless-classes` rule: a class that holds no state.

Spec: docs/superpowers/specs/2026-12-08-stateless-rule-design.md
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from code_constraints.core.model import RuleAnnotation
from code_constraints.core.rules import by_id
from code_constraints.enforce.engine import _parse
from code_constraints.enforce.stateless import (
    StatelessSpec,
    parse_spec,
    spec_from_options,
    tagged_targets,
)

# ---------------------------------------------------------------- helpers


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def cls(project, name: str):
    return next(c for c in project.iter_classes() if c.name == name)


# ---------------------------------------------------------------- Task 1


def test_stateless_is_in_the_catalog() -> None:
    spec = by_id("stateless")
    assert spec is not None
    assert spec.python_name == "stateless" and spec.csharp_name == "Stateless"
    assert spec.targets == frozenset({"class"})
    assert spec.params == ("mode", "deep", "allow")
    assert spec.enforcement == "implementation"


# One bare tag (class `Bare`) and one parameterized tag (class `Tuned`) per language.
TAG_SOURCES: dict[str, dict[str, str]] = {
    "python": {
        "svc.py": """\
            from cdec_rules import stateless

            @stateless
            class Bare:
                pass

            @stateless(mode="init", deep=True, allow=["Clock"])
            class Tuned:
                pass
            """,
    },
    "csharp": {
        "Svc.cs": """\
            using CodeConstraints.Rules;
            namespace App {
                [Stateless] public class Bare { }
                [Stateless(Mode = "init", Deep = true, Allow = new[] { "Clock" })]
                public class Tuned { }
            }
            """,
    },
    "typescript": {
        "svc.ts": """\
            import { stateless } from "./cdec-rules";
            @stateless
            export class Bare {}
            @stateless({ mode: "init", deep: true, allow: ["Clock"] })
            export class Tuned {}
            """,
    },
    "julia": {
        "svc.jl": """\
            module Svc
            using CdecRules
            @stateless struct Bare
            end
            @stateless mode="init" deep=true allow=["Clock"] struct Tuned
                x::Int
            end
            end
            """,
    },
    "lua": {
        "svc.lua": """\
            ---@cdec stateless
            local Bare = {}
            Bare.__index = Bare
            function Bare.new() return setmetatable({}, Bare) end

            ---@cdec stateless(mode = "init", deep = true, allow = {"Clock"})
            local Tuned = {}
            Tuned.__index = Tuned
            function Tuned.new() return setmetatable({}, Tuned) end

            return { Bare = Bare, Tuned = Tuned }
            """,
    },
    "odin": {
        "svc.odin": """\
            package svc
            //@cdec stateless
            Bare :: struct {}
            //@cdec stateless(mode = "init", deep = true, allow = ["Clock"])
            Tuned :: struct { x: int }
            """,
    },
}


@pytest.mark.parametrize("lang", sorted(TAG_SOURCES))
def test_tag_is_recognised_in_every_tagged_language(lang: str, tmp_path: Path) -> None:
    project = _parse(write(tmp_path, TAG_SOURCES[lang]), lang)
    bare = next(r for r in cls(project, "Bare").rules if r.name == "stateless")
    tuned = next(r for r in cls(project, "Tuned").rules if r.name == "stateless")
    assert parse_spec(bare) == (StatelessSpec("strict", False, frozenset()), [])
    assert parse_spec(tuned) == (StatelessSpec("init", True, frozenset({"Clock"})), [])


def test_bare_tag_defaults_to_strict_shallow() -> None:
    assert parse_spec(RuleAnnotation("stateless")) == (
        StatelessSpec("strict", False, frozenset()),
        [],
    )


def test_csharp_kwarg_names_are_case_insensitive() -> None:
    spec, bad = parse_spec(
        RuleAnnotation("stateless", kwargs={"Mode": '"init"', "Deep": "true"})
    )
    assert spec.mode == "init" and spec.deep is True and bad == []


def test_invalid_mode_is_an_option_finding(tmp_path: Path) -> None:  # Review Focus 2
    project = _parse(
        write(
            tmp_path,
            {
                "svc.py": """\
                    from cdec_rules import stateless

                    @stateless(mode="inti")
                    class A:
                        pass

                    @stateless(deep="yes")
                    class B:
                        pass
                    """
            },
        ),
        "python",
    )
    targets, findings = tagged_targets(project)
    assert sorted(f.detail for f in findings) == ["option:deep", "option:mode"]
    assert {f.rule for f in findings} == {"stateless"}
    # The class is still checked, with the default in place of the bad value.
    # (A file at the source root is in no package: the qualified name is `A`.)
    assert targets["A"] == StatelessSpec("strict", False, frozenset())


def test_spec_from_options_reads_yaml_values() -> None:
    assert spec_from_options({"mode": "init", "deep": True, "allow": ["Clock"]}) == (
        StatelessSpec("init", True, frozenset({"Clock"}))
    )
    assert spec_from_options({}) == StatelessSpec("strict", False, frozenset())


def test_spec_from_options_rejects_bad_values() -> None:
    with pytest.raises(ValueError):
        spec_from_options({"mode": "inti"})
    with pytest.raises(ValueError):
        spec_from_options({"deep": "yes"})
    with pytest.raises(ValueError):
        spec_from_options({"allow": "Clock"})
