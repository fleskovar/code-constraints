"""The effects engine — cdec's behavioural model (proposal section 4).

A fifth engine behind the `Rule` interface, with `E-` keys. It reads the same
`Project` the other engines read, adds what each function *does* — what it
reads, writes, mutates and emits, and where it hands out references — and
answers the questions the new rule types, the delegated tags, the execution
spine diagram and the component view ask.

    build_behaviour(source, language, project, config_dir) -> BehaviourModel

Languages with a walker: Python, C# and TypeScript. Everywhere else the effect rules report
"skipped", never "passed" (the existing convention).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from code_constraints.core.sources import Source, SourceTree
from code_constraints.effects.effects_file import EffectsConfig, load_effects_config
from code_constraints.effects.index import EffectIndex, build_index, canonical_lane
from code_constraints.effects.model import (
    EFFECT_KINDS,
    EffectKey,
    EffectSummary,
    Evidence,
    FunctionFacts,
    Unresolved,
)
from code_constraints.effects.resolve import TypeEnv
from code_constraints.effects.summary import infer_summaries

if TYPE_CHECKING:
    from code_constraints.core.model import Project

#: Languages with an effects walker (tiers 0-1).
EFFECT_LANGUAGES: tuple[str, ...] = ("python", "csharp", "typescript")


class UnsupportedEffectsLanguage(ValueError):
    pass


@dataclass
class BehaviourModel:
    """Operation summaries, the effect index and the type environment."""

    language: str
    summaries: dict[str, EffectSummary]
    env: TypeEnv
    library: EffectsConfig
    unresolved: list[Unresolved] = field(default_factory=list)
    index: EffectIndex = field(default_factory=EffectIndex)
    #: the source root the model was built from (the ESD re-walks focal bodies)
    source: SourceTree | None = None
    config_dir: Path | None = None
    _canon: dict[EffectKey, str] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------ queries

    def canonical(self, key: EffectKey) -> str:
        lane = self._canon.get(key)
        if lane is None:
            lane = canonical_lane(self.env, key)
            self._canon[key] = lane
        return lane

    def functions(self) -> list[str]:
        return sorted(self.summaries)

    def facts(self, qn: str) -> FunctionFacts | None:
        s = self.summaries.get(qn)
        return s.facts if s else None

    def effects_of(
        self, qn: str, *, transitive: bool = True, min_resolution: int = 0
    ) -> list[tuple[EffectKey, str, Evidence]]:
        s = self.summaries.get(qn)
        if s is None:
            return []
        out: list[tuple[EffectKey, str, Evidence]] = []
        for key, ev in s.effects.items():
            if not transitive and ev.via:
                continue
            if key.kind != "?" and ev.resolution < min_resolution:
                continue
            out.append((key, self.canonical(key), ev))
        out.sort(key=lambda t: (_kind_order(t[0].kind), t[1], t[0].target))
        return out

    def signature(self, qn: str) -> dict[str, list[str]]:
        """canonical lane -> sorted effect kinds (spec 4.3). Unknowns are kept:
        a function that starts calling something unresolved changed too."""
        sig: dict[str, set[str]] = {}
        for key, lane, _ev in self.effects_of(qn):
            if key.lane == "obj" and lane.startswith("?"):
                lane = "?"
            if key.lane in ("fresh",):
                continue
            sig.setdefault(lane, set()).add(key.kind)
        return {lane: sorted(kinds, key=_kind_order) for lane, kinds in sorted(sig.items())}

    def signature_text(self, qn: str) -> str:
        sig = self.signature(qn)
        if not sig:
            return "(pure)"
        return " · ".join(f"{lane}: {''.join(kinds)}" for lane, kinds in sig.items())

    def who_writes(self, lane_glob: str) -> list[tuple[str, str, Evidence]]:
        from code_constraints.lint.rules.base import match_any_glob

        out: list[tuple[str, str, Evidence]] = []
        for lane, accesses in self.index.by_lane.items():
            if not match_any_glob(lane, [lane_glob]):
                continue
            for a in accesses:
                if a.kind in ("W", "M", "E") and not a.evidence.via:
                    out.append((a.function, f"{a.kind} {lane}", a.evidence))
        return sorted(out, key=lambda t: (t[0], t[1]))

    def who_holds(self, type_glob: str) -> list[tuple[str, str, str]]:
        """Functions that retain a handle of a type matching `type_glob`."""
        from code_constraints.lint.rules.base import match_any_glob

        out: list[tuple[str, str, str]] = []
        for qn, s in sorted(self.summaries.items()):
            f = s.facts
            types = {name: t for name, t in f.params}
            for name, esc in s.retained.items():
                if name == "self" or name.startswith("self."):
                    held_type = f.owner
                else:
                    info = self.env.type_info(types.get(name, ""))
                    held_type = info.qn or info.text
                if held_type and match_any_glob(held_type, [type_glob]):
                    out.append((qn, held_type, esc.holder or "?"))
        return out


def _kind_order(kind: str) -> int:
    order = (*EFFECT_KINDS, "?")
    return order.index(kind) if kind in order else len(order)


def build_behaviour(
    source: Source,
    language: str,
    project: Project | None = None,
    config_dir: Path | None = None,
    *,
    use_cache: bool = True,
) -> BehaviourModel:
    """Parse (if needed), walk every function, and run the fixed point."""
    if language not in EFFECT_LANGUAGES:
        raise UnsupportedEffectsLanguage(
            f"{language} has no effects walker yet; supported: {', '.join(EFFECT_LANGUAGES)}"
        )
    source = SourceTree.of(source)
    if project is None:
        from code_constraints.lint.pipeline import parse_source

        project = parse_source(source, language, config_dir)
    library = load_effects_config(config_dir, language)
    env = TypeEnv.build(project)

    from code_constraints.effects import cache

    facts: dict[str, FunctionFacts] | None = None
    unresolved: list[Unresolved] = []
    key = ""
    if use_cache:
        key = cache.cache_key(source, language, library, project)
        hit = cache.load(config_dir, key)
        if hit is not None:
            facts, unresolved, env_state = hit
            env.functions.update(env_state["functions"])
            env.field_hints.update(env_state["field_hints"])
    if facts is None:
        facts, unresolved = _collect(source, language, project, env, library)
        if use_cache and key:
            cache.store(config_dir, key, facts, unresolved, env.functions, env.field_hints)
    # Traits from rules.yaml, merged over the tags the walkers read from the
    # code. After the cache: a cached entry never holds them.
    from code_constraints.core.traits import overlay_function_tags

    facts = overlay_function_tags(facts, project)
    summaries = infer_summaries(facts)
    model = BehaviourModel(language, summaries, env, library, unresolved,
                           source=source, config_dir=config_dir)
    model.index = build_index(env, summaries)
    return model


def _collect(
    source: SourceTree, language: str, project: Project, env: TypeEnv, library: EffectsConfig
) -> tuple[dict[str, FunctionFacts], list[Unresolved]]:
    if language == "python":
        from code_constraints.python.effects import collect_facts

        return collect_facts(source, project, env, library)
    if language == "typescript":
        from code_constraints.typescript.effects import collect_facts as collect_ts

        return collect_ts(source, project, env, library)
    from code_constraints.csharp.effects import collect_facts as collect_cs

    return collect_cs(source, project, env, library)


__all__ = [
    "EFFECT_LANGUAGES",
    "BehaviourModel",
    "UnsupportedEffectsLanguage",
    "build_behaviour",
]
