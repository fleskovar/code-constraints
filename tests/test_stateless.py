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


# ---------------------------------------------------------------- Task 2


def stateless_findings(root: Path, lang: str, analysis: str = "heuristic"):
    from code_constraints.enforce.engine import enforce

    return [f for f in enforce(root, lang, analysis=analysis) if f.rule == "stateless"]


def details(findings) -> list[str]:
    return sorted(f.detail for f in findings)


def py(tmp_path: Path, body: str, name: str = "app/svc.py") -> Path:
    return write(tmp_path, {name: "from cdec_rules import stateless\n" + textwrap.dedent(body)})


def test_strict_flags_every_attribute_python(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless
        class A:
            X = 1

            def __init__(self) -> None:
                self.y = 0
        """,
    )
    findings = stateless_findings(root, "python")
    assert details(findings) == ["attr:X", "attr:y"]
    assert all(f.qualified_name == "app.A" for f in findings)
    assert 'mode="strict"' in findings[0].message


def test_constants_allows_upper_case_and_final_python(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from typing import Final

        @stateless(mode="constants")
        class A:
            MAX = 3
            LIMIT: Final = 2
            scale = 1.0

            def __init__(self) -> None:
                self.y = 0
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:scale", "attr:y"]


def test_init_allows_instance_fields_but_not_class_variables_python(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            MAX = 3
            registry = {}

            def __init__(self, rate: float) -> None:
                self.rate = rate
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:registry"]


def test_dunder_names_are_not_attributes(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless
        class A:
            __slots__ = ()
            __match_args__ = ()
        """,
    )
    assert stateless_findings(root, "python") == []


def test_untagged_class_is_not_checked(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        class A:
            X = 1
        """,
    )
    assert stateless_findings(root, "python") == []


def test_inherited_attribute_from_other_file_counts(tmp_path: Path) -> None:  # Review Focus 1
    root = write(
        tmp_path,
        {
            "app/base.py": """\
                class Base:
                    def __init__(self) -> None:
                        self.cache = {}
                """,
            "app/svc.py": """\
                from cdec_rules import stateless
                from app.base import Base

                @stateless
                class Svc(Base):
                    pass
                """,
        },
    )
    findings = stateless_findings(root, "python")
    assert details(findings) == ["attr:Base.cache"]
    assert findings[0].qualified_name == "app.Svc"


def test_inheritance_cycle_terminates(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless
        class A(B):
            pass

        class B(A):
            X = 1
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:B.X"]


def test_typescript_init_requires_readonly(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/c.ts": """\
                import { stateless } from "./cdec-rules";
                @stateless({ mode: "init" })
                export class C {
                  readonly a: number;
                  b: number;
                  constructor(a: number, b: number) { this.a = a; this.b = b; }
                }
                """
        },
    )
    assert details(stateless_findings(root, "typescript")) == ["attr:b"]


def test_csharp_constants_allows_const_and_static_readonly(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "Svc.cs": """\
                using CodeConstraints.Rules;
                namespace App {
                    [Stateless(Mode = "constants")]
                    public class Pricing {
                        public const int Max = 3;
                        private static readonly string Name = "p";
                        private static int _hits;
                        private int _count;
                    }
                }
                """
        },
    )
    assert details(stateless_findings(root, "csharp")) == ["attr:_count", "attr:_hits"]


def test_lua_metamethods_are_not_attributes(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/svc.lua": """\
                ---@cdec stateless(mode = "constants")
                local Svc = {}
                Svc.__index = Svc
                Svc.LIMIT = 3
                function Svc.new() return setmetatable({}, Svc) end
                return Svc
                """
        },
    )
    assert stateless_findings(root, "lua") == []


def test_julia_and_odin_constants_mode_allows_no_fields(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "svc.odin": """\
                package svc
                //@cdec stateless(mode = "constants")
                Svc :: struct { x: int }
                """
        },
    )
    assert details(stateless_findings(root, "odin")) == ["attr:x"]


def test_csharp_property_kinds(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "Svc.cs": """\
                using CodeConstraints.Rules;
                namespace App {
                    [Stateless(Mode = "constants")]
                    public class Pricing {
                        public static string Name { get; } = "p";
                        public int Doubled => Max * 2;
                        public int Tripled { get { return Max * 3; } }
                        public const int Max = 3;
                        public static int Hits { get; set; }
                        public int Count { get; set; }
                    }
                }
                """
        },
    )
    assert details(stateless_findings(root, "csharp")) == ["attr:Count", "attr:Hits"]


# ---------------------------------------------------------------- Task 3


@pytest.mark.parametrize("mode", ["strict", "constants", "init"])
def test_write_outside_init_is_flagged_in_every_mode(tmp_path: Path, mode: str) -> None:
    root = py(
        tmp_path,
        f"""
        @stateless(mode="{mode}")
        class A:
            def reset(self) -> None:
                self.total = 0
        """,
    )
    assert "reset.total" in details(stateless_findings(root, "python"))


def test_construction_writes_are_not_body_findings(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            def __init__(self, rate: float) -> None:
                self.rate = rate
                self.table = {}
                self.table["k"] = 1
        """,
    )
    assert stateless_findings(root, "python") == []


def test_in_place_mutation_is_flagged(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            def __init__(self) -> None:
                self.items = []

            def add(self, x: int) -> None:
                self.items.append(x)

            def first(self) -> int:
                return self.items.index(0)
        """,
    )
    assert details(stateless_findings(root, "python")) == ["add.items"]


def test_subscript_nested_and_delete_writes_are_flagged(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            def __init__(self) -> None:
                self.table = {}
                self.box = Box()

            def put(self, k: str) -> None:
                self.table[k] = 1

            def poke(self) -> None:
                self.box.value += 1

            def drop(self, k: str) -> None:
                del self.table[k]
        """,
    )
    assert details(stateless_findings(root, "python")) == ["drop.table", "poke.box", "put.table"]


def test_write_through_a_renamed_receiver_is_flagged(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            def reset(me) -> None:
                me.total = 0
        """,
    )
    assert details(stateless_findings(root, "python")) == ["reset.total"]


def test_class_level_write_is_flagged(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="constants")
        class A:
            COUNT = 0

            def __init__(self) -> None:
                A.COUNT += 1

            @classmethod
            def bump(cls) -> None:
                cls.COUNT += 1
        """,
    )
    assert details(stateless_findings(root, "python")) == ["__init__.COUNT", "bump.COUNT"]


@pytest.mark.parametrize(
    "decorator,imports",
    [
        ("@cached_property", "from functools import cached_property"),
        ("@functools.cached_property", "import functools"),
        ("@ft.cache", "import functools as ft"),
        ("@lru_cache(maxsize=4)", "from functools import lru_cache"),
    ],
)
def test_cache_decorators_are_state_in_every_mode(
    tmp_path: Path, decorator: str, imports: str
) -> None:
    root = py(
        tmp_path,
        f"""
        {imports}

        @stateless(mode="init")
        class A:
            {decorator}
            def total(self) -> int:
                return 1
        """,
    )
    assert details(stateless_findings(root, "python")) == ["cache:total"]


def test_a_local_decorator_named_cache_is_not_a_cache(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        def cache(f):
            return f

        @stateless
        class A:
            @cache
            def total(self) -> int:
                return 1
        """,
    )
    assert stateless_findings(root, "python") == []


def test_dataclass_fields_are_instance_fields_in_init_mode(tmp_path: Path) -> None:  # Review Focus 3
    root = py(
        tmp_path,
        """
        from dataclasses import dataclass, field
        from typing import ClassVar

        @stateless(mode="init")
        @dataclass(frozen=True)
        class Cfg:
            rate: float
            tags: tuple[str, ...] = ()
            registry: ClassVar[dict] = {}

            def __post_init__(self) -> None:
                object.__setattr__(self, "rate", round(self.rate, 2))
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:registry"]


def test_dataclass_fields_are_state_in_constants_mode(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        import dataclasses

        @stateless(mode="constants")
        @dataclasses.dataclass
        class Cfg:
            RATE = 1.0
            rate: float = 1.0
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:rate"]


def test_inherited_method_write_is_flagged(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/base.py": """\
                class Base:
                    def touch(self) -> None:
                        self.seen = True
                """,
            "app/svc.py": """\
                from cdec_rules import stateless
                from app.base import Base

                @stateless(mode="init")
                class Svc(Base):
                    pass
                """,
        },
    )
    findings = stateless_findings(root, "python")
    assert details(findings) == ["Base.touch.seen"]
    assert findings[0].qualified_name == "app.Svc"


def test_body_findings_carry_the_line_of_the_write(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class A:
            def reset(self) -> None:
                self.total = 0
        """,
    )
    (finding,) = stateless_findings(root, "python")
    assert finding.file == "app/svc.py" and finding.line == 6


# ---------------------------------------------------------------- Task 4


def cs(tmp_path: Path, body: str) -> Path:
    return write(
        tmp_path,
        {
            "Svc.cs": "using CodeConstraints.Rules;\nusing System;\nusing System.Collections.Generic;\n"
            "namespace App {\n" + textwrap.dedent(body) + "\n}\n"
        },
    )


def test_csharp_field_write_outside_ctor(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless(Mode = "init")]
        public class Pricer {
            private readonly decimal _rate;
            private int _calls;
            public Pricer(decimal rate) { _rate = rate; _calls = 0; }
            public decimal Quote(decimal x) => x * _rate;
            public void Retune() { this._calls = 1; }
            public void Count() { _calls++; }
            public void Reset() { --this._calls; }
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == [
        "Count._calls",
        "Reset._calls",
        "Retune._calls",
    ]


def test_csharp_collection_add_is_flagged(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless(Mode = "init")]
        public class Log {
            private readonly List<string> _lines = new List<string>();
            private readonly Dictionary<string, int> _index = new Dictionary<string, int>();
            public void Write(string s) { _lines.Add(s); }
            public void Tag(string k) { this._index[k] = 1; }
            public int Size() => _lines.Count;
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == ["Tag._index", "Write._lines"]


def test_csharp_static_write_and_setter_body_are_flagged(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless(Mode = "constants")]
        public class Registry {
            public const int Max = 3;
            public static int Hits;
            public int Value { get { return Max; } set { Registry.Hits = value; } }
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == ["Value.set.Hits", "attr:Hits"]


def test_csharp_local_and_parameter_writes_are_not_flagged(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless]
        public class Calc {
            public int Sum(int[] xs) { var total = 0; foreach (var x in xs) { total += x; } return total; }
            public void Fill(List<int> target) { target.Add(1); }
        }
        """,
    )
    assert stateless_findings(root, "csharp") == []


def test_csharp_lazy_field_is_cache_in_init_mode(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless(Mode = "init")]
        public class Report {
            private readonly Lazy<string> _text;
            public Report(string s) { _text = new Lazy<string>(() => s.ToUpper()); }
            public string Text() => _text.Value;
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == ["cache:_text"]


# ---------------------------------------------------------------- Task 5


def test_julia_field_write_and_push_bang_on_field(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "svc.jl": """\
                module Svc
                using CdecRules
                @stateless mode="init" mutable struct Pricer
                    rate::Float64
                    history::Vector{Float64}
                end
                Pricer(rate) = Pricer(rate, Float64[])
                price(p::Pricer, x) = x * p.rate
                function retune(p::Pricer, r)
                    p.rate = r
                end
                function remember(p::Pricer, x)
                    push!(p.history, x)
                end
                function bump(p::Pricer)
                    p.rate += 1
                    p.history[1] = 0.0
                end
                end
                """
        },
    )
    assert details(stateless_findings(root, "julia")) == [
        "bump.history",
        "bump.rate",
        "remember.history",
        "retune.rate",
    ]


def test_lua_table_insert_on_field(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/log.lua": """\
                ---@cdec stateless(mode = "init")
                local Log = {}
                Log.__index = Log

                function Log.new(prefix)
                  local self = setmetatable({}, Log)
                  self.prefix = prefix
                  self.lines = {}
                  return self
                end

                function Log:write(s)
                  table.insert(self.lines, self.prefix .. s)
                end

                function Log:tag(k)
                  self.lines[k] = true
                end

                function Log:render()
                  return table.concat(self.lines, "\n")
                end

                return Log
                """
        },
    )
    assert details(stateless_findings(root, "lua")) == ["tag.lines", "write.lines"]


def test_lua_upper_case_constant_write(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/svc.lua": """\
                ---@cdec stateless(mode = "constants")
                local Svc = {}
                Svc.__index = Svc
                Svc.LIMIT = 3

                function Svc.new()
                  return setmetatable({}, Svc)
                end

                function Svc:raise()
                  Svc.LIMIT = Svc.LIMIT + 1
                end

                return Svc
                """
        },
    )
    assert details(stateless_findings(root, "lua")) == ["raise.LIMIT"]


def test_odin_append_on_field(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "svc.odin": """\
                package svc
                //@cdec stateless(mode = "init")
                Log :: struct { lines: [dynamic]string, count: int }

                init_log :: proc(l: ^Log) {
                	l.count = 0
                }

                write :: proc(l: ^Log, s: string) {
                	append(&l.lines, s)
                }

                bump :: proc(l: ^Log) {
                	l.count += 1
                }

                size :: proc(l: ^Log) -> int {
                	return l.count
                }
                """
        },
    )
    assert details(stateless_findings(root, "odin")) == ["bump.count", "write.lines"]


# ---------------------------------------------------------------- Task 6


def test_deep_accepts_value_types_and_deep_stateless_collaborators(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from datetime import timedelta
        from decimal import Decimal
        from enum import Enum

        class Color(Enum):
            RED = 1

        @stateless
        class Clock:
            def now(self) -> int:
                return 0

        @stateless(mode="init", deep=True)
        class Rates:
            def __init__(self, base: Decimal) -> None:
                self.base = base

        @stateless(mode="init", deep=True)
        class Pricer:
            def __init__(self, rate: float, name: str, ttl: timedelta, color: Color,
                         clock: Clock, rates: Rates, tags: frozenset[str]) -> None:
                self.rate = rate
                self.name = name
                self.ttl = ttl
                self.color = color
                self.clock = clock
                self.rates = rates
                self.tags = tags
        """,
    )
    assert stateless_findings(root, "python") == []


def test_deep_rejects_untagged_project_class(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        class Repo:
            def __init__(self) -> None:
                self.cache = {}

        @stateless(mode="init", deep=True)
        class Svc:
            def __init__(self, repo: Repo) -> None:
                self.repo = repo
        """,
    )
    findings = stateless_findings(root, "python")
    assert details(findings) == ["deep:repo->Repo"]
    assert "deep=True" in findings[0].message


def test_deep_rejects_immutable_tagged_class(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from cdec_rules import immutable

        @immutable
        class Settings:
            def __init__(self) -> None:
                self.values = []

        @stateless(mode="init", deep=True)
        class Svc:
            def __init__(self, cfg: Settings) -> None:
                self.cfg = cfg
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:cfg->Settings"]


def test_deep_rejects_a_shallow_stateless_class(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class Shallow:
            def __init__(self, items: list) -> None:
                self.items = items

        @stateless(mode="init", deep=True)
        class Svc:
            def __init__(self, s: Shallow) -> None:
                self.s = s
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:s->Shallow"]


def test_deep_allow_trusts_a_type(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from app.clock import Clock

        @stateless(mode="init", deep=True, allow=["Clock"])
        class Svc:
            def __init__(self, clock: Clock) -> None:
                self.clock = clock
        """,
    )
    assert stateless_findings(root, "python") == []


def test_deep_untyped_field_cannot_be_proven(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="init", deep=True)
        class Svc:
            def __init__(self, x) -> None:
                self.x = x
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:x->?"]


def test_deep_recurses_into_type_arguments(tmp_path: Path) -> None:  # Review Focus 4
    root = py(
        tmp_path,
        """
        from typing import Optional

        class Clock:
            pass

        class Config:
            pass

        @stateless(mode="init", deep=True)
        class Svc:
            def __init__(self, clocks: tuple[Clock, ...], cfg: Optional[Config],
                         names: tuple[str, ...], alt: int | None) -> None:
                self.clocks = clocks
                self.cfg = cfg
                self.names = names
                self.alt = alt
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:cfg->Config", "deep:clocks->Clock"]


def test_deep_takes_python_type_from_init_parameter(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        class Repo:
            pass

        @stateless(mode="init", deep=True)
        class Svc:
            limit: int

            def __init__(self, repo: Repo, limit: int) -> None:
                self.repo = repo
                self.limit = limit
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:repo->Repo"]


def test_deep_constants_mode_rejects_mutable_constant(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from typing import Final

        @stateless(mode="constants", deep=True)
        class Svc:
            LIMIT = 10
            NAMES = ("a", "b")
            ITEMS: Final = []
            TABLE: Final[dict[str, int]] = {}
        """,
    )
    assert details(stateless_findings(root, "python")) == ["deep:ITEMS->list", "deep:TABLE->dict"]


def test_deep_has_no_effect_in_strict_mode(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="strict", deep=True)
        class Svc:
            def run(self) -> int:
                return 1
        """,
    )
    assert stateless_findings(root, "python") == []


def test_deep_csharp_value_types_immutable_collections_and_list(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        public class Repo { }
        [Stateless(Mode = "init", Deep = true)]
        public class Svc {
            private readonly int _n;
            private readonly string _s;
            private readonly decimal? _d;
            private readonly System.Collections.Immutable.ImmutableArray<string> _names;
            private readonly List<int> _xs;
            private readonly Repo _repo;
            private readonly int[] _arr;
            public Svc() { }
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == [
        "deep:_arr->int[]",
        "deep:_repo->Repo",
        "deep:_xs->List",
    ]


def test_bare_class_annotation_is_an_instance_field(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from typing import ClassVar

        @stateless(mode="init")
        class Svc:
            limit: int
            hits: ClassVar[int] = 0

            def __init__(self, limit: int) -> None:
                self.limit = limit
        """,
    )
    assert details(stateless_findings(root, "python")) == ["attr:hits"]


def test_deep_accepts_julia_immutable_struct_of_safe_fields(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "b.jl": """\
                module B
                using CdecRules
                struct Money
                    cents::Int
                end
                mutable struct Box
                    n::Int
                end
                @stateless mode="init" deep=true struct Svc
                    price::Money
                    box::Box
                end
                end
                """
        },
    )
    assert details(stateless_findings(root, "julia")) == ["deep:box->Box"]


def test_deep_accepts_csharp_readonly_struct_of_safe_fields(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        public readonly struct Money { public readonly long Cents; }
        public struct Loose { public long Cents; }
        [Stateless(Mode = "init", Deep = true)]
        public class Svc {
            private readonly Money _price;
            private readonly Loose _loose;
            public Svc() { }
        }
        """,
    )
    assert details(stateless_findings(root, "csharp")) == ["deep:_loose->Loose"]


def test_deep_lua_constant_literal_is_safe(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/svc.lua": """\
                ---@cdec stateless(mode = "constants", deep = true)
                local Svc = {}
                Svc.__index = Svc
                Svc.LIMIT = 3
                Svc.NAME = "svc"
                Svc.TABLE = {}
                function Svc.new() return setmetatable({}, Svc) end
                return Svc
                """
        },
    )
    assert details(stateless_findings(root, "lua")) == ["deep:TABLE->?"]


# ---------------------------------------------------------------- Task 7

PRICER = """
@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate
        self.history: list[float] = []

    def retune(self, rate: float) -> None:
        self.rate = rate

    def remember(self, x: float) -> None:
        self.history.append(x)
"""


def keys(findings) -> list[str]:
    return sorted(f.key() for f in findings)


def test_effects_catches_a_write_from_another_class(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "orders/pricer.py": "from cdec_rules import stateless\n" + PRICER,
            "orders/other.py": """\
                from orders.pricer import Pricer


                class Other:
                    def poke(self, p: Pricer) -> None:
                        p.rate = 0.0
                """,
        },
    )
    heuristic = details(stateless_findings(root, "python", analysis="heuristic"))
    effects = details(stateless_findings(root, "python", analysis="effects"))
    assert "orders.Other.poke.rate" not in heuristic
    assert effects == ["orders.Other.poke.rate", "remember.history", "retune.rate"]


def test_write_key_is_identical_across_analyses(tmp_path: Path) -> None:  # Review Focus 5
    root = write(tmp_path, {"orders/pricer.py": "from cdec_rules import stateless\n" + PRICER})
    heuristic = keys(stateless_findings(root, "python", analysis="heuristic"))
    effects = keys(stateless_findings(root, "python", analysis="effects"))
    assert heuristic == effects and len(heuristic) == 2


def test_effects_keeps_structural_cache_and_deep_findings(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        from functools import cached_property

        class Repo:
            pass

        @stateless(mode="init", deep=True)
        class Svc:
            REGISTRY = {}
            registry = {}

            def __init__(self, repo: Repo) -> None:
                self.repo = repo

            @cached_property
            def label(self) -> str:
                return "x"
        """,
    )
    assert details(stateless_findings(root, "python", analysis="effects")) == [
        "attr:registry",
        "cache:label",
        "deep:REGISTRY->dict",
        "deep:repo->Repo",
    ]


def test_effects_flags_class_level_write_in_constructor(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        @stateless(mode="constants")
        class A:
            COUNT = 0

            def __init__(self) -> None:
                A.COUNT += 1
        """,
    )
    assert details(stateless_findings(root, "python", analysis="effects")) == ["__init__.COUNT"]


def test_effects_csharp_write_from_another_class(tmp_path: Path) -> None:
    root = cs(
        tmp_path,
        """
        [Stateless(Mode = "init")]
        public class Pricer {
            public decimal Rate;
            public Pricer(decimal rate) { Rate = rate; }
        }
        public class Other {
            public void Poke(Pricer p) { p.Rate = 0; }
        }
        """,
    )
    assert details(stateless_findings(root, "csharp", analysis="effects")) == ["App.Other.Poke.Rate"]


def test_immutable_effects_findings_unchanged(tmp_path: Path) -> None:
    from code_constraints.enforce.engine import enforce

    root = write(
        tmp_path,
        {
            "orders/receipt.py": """\
                from cdec_rules import immutable


                @immutable
                class Receipt:
                    def __init__(self, total: float) -> None:
                        self.total = total
                        self.lines: list[str] = []

                    def add(self, line: str) -> None:
                        self.lines.append(line)
                """
        },
    )
    found = [(f.rule, f.detail) for f in enforce(root, "python", analysis="effects")]
    assert found == [("immutable", "add.lines")]


def test_effects_catches_a_nested_write_from_another_class(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "orders/pricer.py": """\
                from cdec_rules import stateless


                class Box:
                    def __init__(self) -> None:
                        self.value = 0


                @stateless(mode="init")
                class Pricer:
                    def __init__(self, box: Box) -> None:
                        self.box = box
                """,
            "orders/other.py": """\
                from orders.pricer import Pricer


                class Other:
                    def poke(self, p: Pricer) -> None:
                        p.box.value = 1
                """,
        },
    )
    assert details(stateless_findings(root, "python", analysis="effects")) == ["orders.Other.poke.box"]


def test_nested_own_write_key_is_identical_across_analyses(tmp_path: Path) -> None:
    root = py(
        tmp_path,
        """
        class Box:
            def __init__(self) -> None:
                self.value = 0

        @stateless(mode="init")
        class Pricer:
            def __init__(self, box: Box) -> None:
                self.box = box

            def poke(self) -> None:
                self.box.value += 1
        """,
    )
    heuristic = keys(stateless_findings(root, "python", analysis="heuristic"))
    assert heuristic == keys(stateless_findings(root, "python", analysis="effects"))
    assert len(heuristic) == 1


# ---------------------------------------------------------------- Task 8


def run_rule(root: Path, lang: str, entry: dict):
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.engine import SourceContext, run_checks

    rule = build_rule(entry)
    return run_checks(
        _parse(root, lang),
        [rule],
        has_diff=False,
        source_context=SourceContext(source=root, language=lang, config_dir=root),
    )


def test_rule_requires_classes() -> None:
    from code_constraints.lint.config import ConfigError, build_rule

    with pytest.raises(ConfigError):
        build_rule({"id": "s", "type": "stateless-classes"})
    with pytest.raises(ConfigError):
        build_rule({"id": "s", "type": "stateless-classes", "classes": []})


def test_rule_rejects_bad_mode() -> None:
    from code_constraints.lint.config import ConfigError, build_rule

    with pytest.raises(ConfigError):
        build_rule({"id": "s", "type": "stateless-classes", "classes": ["a.*"], "mode": "inti"})
    with pytest.raises(ConfigError):
        build_rule({"id": "s", "type": "stateless-classes", "classes": ["a.*"], "deep": "yes"})


def test_rule_rejects_unknown_option() -> None:
    from code_constraints.lint.config import ConfigError, build_rule

    with pytest.raises(ConfigError):
        build_rule({"id": "s", "type": "stateless-classes", "classes": ["a.*"], "depth": True})


def test_rule_checks_matching_classes_only(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "app/services/pricing.py": """\
                class Pricer:
                    RATE = 1.0

                class LegacyCache:
                    def __init__(self) -> None:
                        self.items = {}
                """,
            "app/models/order.py": """\
                class Order:
                    def __init__(self) -> None:
                        self.lines = []
                """,
        },
    )
    report = run_rule(
        root,
        "python",
        {
            "id": "services-stateless",
            "type": "stateless-classes",
            "classes": ["app.services.*"],
            "ignore": ["app.services.Legacy*"],
        },
    )
    assert [(v.rule_id, v.qualified_name, v.signature) for v in report.violations] == [
        ("services-stateless", "app.services.Pricer", "attr:RATE")
    ]
    assert not report.violations[0].key().startswith("F-")
    message = report.violations[0].message
    assert "rule 'services-stateless'" in message and 'mode="strict"' in message
    assert "@stateless" not in message


def test_rule_glob_matching_no_class_is_silent(tmp_path: Path) -> None:
    root = py(tmp_path, "class A:\n    X = 1\n")
    report = run_rule(root, "python", {"id": "s", "type": "stateless-classes", "classes": ["nothing.*"]})
    assert report.violations == [] and not report.skipped


def test_rule_and_looser_tag_both_report(tmp_path: Path) -> None:
    from code_constraints.enforce.engine import enforce

    root = py(
        tmp_path,
        """
        @stateless(mode="init")
        class Pricer:
            def __init__(self, rate: float) -> None:
                self.rate = rate
        """,
    )
    assert [f for f in enforce(root, "python") if f.rule == "stateless"] == []
    report = run_rule(
        root, "python",
        {"id": "services-stateless", "type": "stateless-classes", "classes": ["app.*"], "mode": "strict"},
    )
    assert [(v.rule_id, v.signature) for v in report.violations] == [("services-stateless", "attr:rate")]


def test_rule_diff_scope_checks_new_classes_only(tmp_path: Path) -> None:
    from code_constraints.core.diff import diff_projects
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.engine import SourceContext, run_checks

    old = write(tmp_path / "old", {"app/a.py": "class A:\n    X = 1\n"})
    new = write(tmp_path / "new", {"app/a.py": "class A:\n    X = 1\n", "app/b.py": "class B:\n    Y = 1\n"})
    rule = build_rule({"id": "s", "type": "stateless-classes", "classes": ["app.*"], "scope": "diff"})
    report = run_checks(
        diff_projects(_parse(old, "python"), _parse(new, "python")),
        [rule],
        has_diff=True,
        source_context=SourceContext(source=new, language="python", config_dir=new),
    )
    assert [v.qualified_name for v in report.violations] == ["app.B"]


def test_rule_skips_svelte(tmp_path: Path) -> None:
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.engine import SourceContext, run_checks

    rule = build_rule({"id": "s", "type": "stateless-classes", "classes": ["*"]})
    report = run_checks(
        _parse(write(tmp_path, {"a.svelte": "<script>let x = 1;</script>\n"}), "svelte"),
        [rule],
        has_diff=False,
        source_context=SourceContext(source=tmp_path, language="svelte", config_dir=tmp_path),
    )
    assert report.skipped


# ---------------------------------------------------------------- final review fixes


def test_rule_with_effects_analysis_matches_the_tag(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "orders/pricer.py": "from cdec_rules import stateless\n" + PRICER,
            "orders/other.py": """\
                from orders.pricer import Pricer


                class Other:
                    def poke(self, p: Pricer) -> None:
                        p.rate = 0.0
                """,
        },
    )
    entry = {"id": "s", "type": "stateless-classes", "classes": ["orders.Pricer"], "mode": "init"}
    heuristic = run_rule(root, "python", entry)
    effects = run_rule(root, "python", {**entry, "analysis": "effects"})
    assert sorted(v.signature for v in heuristic.violations) == ["remember.history", "retune.rate"]
    assert sorted(v.signature for v in effects.violations) == details(
        stateless_findings(root, "python", analysis="effects")
    )


def test_rule_rejects_bad_analysis() -> None:
    from code_constraints.lint.config import build_rule

    with pytest.raises(ValueError, match="analysis"):
        build_rule({"id": "s", "type": "stateless-classes", "classes": ["*"], "analysis": "deep"})


def test_rule_effects_analysis_falls_back_where_there_is_no_walker(tmp_path: Path) -> None:
    root = write(tmp_path, {"svc.lua": "local Svc = {}\nSvc.count = 0\nreturn Svc\n"})
    entry = {"id": "s", "type": "stateless-classes", "classes": ["*"], "analysis": "effects"}
    report = run_rule(root, "lua", entry)
    assert not report.skipped
    assert [v.signature for v in report.violations] == [
        v.signature for v in run_rule(root, "lua", {**entry, "analysis": "heuristic"}).violations
    ]


def test_python_deep_parses_the_tree_a_fixed_number_of_times(tmp_path: Path, monkeypatch) -> None:
    import code_constraints.python.conformance as pyconf

    def classes(n: int) -> str:
        return "".join(
            f'@stateless(mode="init", deep=True)\nclass C{i}:\n'
            f"    def __init__(self, x: int) -> None:\n        self.x = x\n\n"
            for i in range(n)
        )

    original = pyconf._class_nodes

    def calls_for(n: int) -> int:
        root = py(tmp_path / f"n{n}", classes(n))
        count = 0

        def counting(*args, **kwargs):
            nonlocal count
            count += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(pyconf, "_class_nodes", counting)
        assert stateless_findings(root, "python") == []
        return count

    assert calls_for(1) == calls_for(6)


def test_csharp_object_initializer_is_not_a_write(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "Svc.cs": """\
                using CodeConstraints.Rules;
                namespace App {
                    public class Event { public int Budget; }
                    [Stateless(Mode = "init")]
                    public class Svc {
                        private readonly int Budget;
                        private int _hits;
                        public Event Make() { return new Event { Budget = Budget }; }
                        public void Hit() { _hits = 1; }
                    }
                }
                """
        },
    )
    assert not any("Budget" in d for d in details(stateless_findings(root, "csharp")))
    assert any("_hits" in d for d in details(stateless_findings(root, "csharp")))
