"""Rule: a locked spine may not change shape.

`effect-signature-lock` freezes *which* lanes a function touches. This rule
freezes *how*: the steps of its execution spine in program order, with each
step's effects, its lanes and its hazards. A main loop or a request handler
whose order of operations was agreed on is the use case: moving the write
before the read, adding a call that suspends, or dropping a step fails, even
when the effect signature stays the same. Renaming locals, reformatting, and
moving the function in its file do not: the shape has no line numbers.

The functions are those tagged `@spine(locked=True)` (C#
`[Spine(Locked = true)]`), plus any that the rule's `targets` option names.

The approved shapes live in the `spine_locks:` section of `.cdec/rules.yaml`,
below the marker line, one entry per function, written out one step per line
so that a re-baseline is a diff a reviewer can read:

    spine_locks:
    - target: Game.Loop.Tick
      steps:
      - 'entry: Tick(dt)'
      - 'plain: Step()  M Game.World.entities'
      hazards: []
      digest: 3f2a…

Like the other locks, a change cannot be accepted as an exception
(`waivable=False`). Accepting a new shape is
`cdec check --automatic-exceptions spines --target <qn> --force`; without
`--force` that command only records functions that have no entry yet.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from code_constraints.core.rulesdoc import RULES_FILENAME, load_document, write_sections
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, RuleSkipped, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import EffectsRule, behaviour, str_list

LEDGER_KEY = "spine_locks"


def load_spine_locks(config_dir: Path) -> dict[str, dict[str, Any]]:
    path = config_dir / RULES_FILENAME
    if not path.is_file():
        return {}
    raw = load_document(path).get(LEDGER_KEY) or []
    out: dict[str, dict[str, Any]] = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("target"):
            out[str(item["target"])] = dict(item)
    return out


def write_spine_locks(config_dir: Path, entries: Iterable[dict[str, Any]]) -> Path:
    path = config_dir / RULES_FILENAME
    write_sections(path, {LEDGER_KEY: sorted(entries, key=lambda e: e["target"])})
    return path


def ledger_entry(qn: str, doc: dict[str, Any]) -> dict[str, Any]:
    from code_constraints.effects.spine import shape, shape_digest, shape_text

    sh = shape(doc)
    lines = shape_text(sh).splitlines()
    return {
        "target": qn,
        "steps": [x for x in lines if not x.startswith("hazards: ")],
        "hazards": sh["hazards"],
        "digest": shape_digest(sh),
    }


def entry_changes(entry: dict[str, Any], doc: dict[str, Any]) -> list[str]:
    """`+ call: record()`, `~ await: execute()  +W db`: the recorded shape
    against the spine of now, step by step."""
    from code_constraints.effects.spine import _steps, diff_steps, parse_shape_text, shape

    old = parse_shape_text("\n".join(str(x) for x in entry.get("steps") or []))
    out: list[str] = []
    for s in diff_steps(old, _steps(doc)):
        step: dict[str, Any] = s.get("new") or s["old"]
        if s["status"] == "added":
            out.append(f"+ {step['kind']}: {step['label']}")
        elif s["status"] == "removed":
            out.append(f"- {step['kind']}: {step['label']}")
        elif s["status"] == "changed":
            eff = " ".join([*(f"+{e}" for e in s["effectsAdded"]),
                            *(f"-{e}" for e in s["effectsRemoved"])])
            out.append(f"~ {step['kind']}: {step['label']} {eff}")
    had, has = set(entry.get("hazards") or []), set(shape(doc)["hazards"])
    out += [f"+ hazard {h}" for h in sorted(has - had)]
    out += [f"- hazard {h}" for h in sorted(had - has)]
    return out


@register("spine-lock")
class SpineLock(EffectsRule):
    """Options:
      targets:  optional list of function qualified-name globs whose spine is
                frozen, in addition to every function tagged
                `@spine(locked=True)`.
    """

    supports_auto_accept = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.targets = str_list(self.options.get("targets"), "targets")

    def _config_dir(self, ctx: RuleContext) -> Path:
        if ctx.config_dir is None:
            raise RuleSkipped("no .cdec/ folder resolved to read the spine-lock ledger from")
        return ctx.config_dir

    def _locked(self, model: Any) -> set[str]:
        from code_constraints.effects.spine import tagged

        out = {qn for qn, tag in tagged(model).items() if tag.locked}
        if self.targets:
            out |= {qn for qn in model.functions() if match_any_glob(qn, self.targets)}
        return {qn for qn in out if not self.is_ignored(qn)}

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        from code_constraints.effects.components import esd_cached

        config_dir = self._config_dir(ctx)
        model = behaviour(ctx)
        ledger = load_spine_locks(config_dir)
        locked = self._locked(model)
        for qn in sorted(locked):
            f = model.summaries[qn].facts
            doc = esd_cached(model, qn)
            now = ledger_entry(qn, doc)
            entry = ledger.get(qn)
            if entry is None:
                yield self.violation(
                    qn, "unrecorded",
                    f"'{qn}' has a locked spine but no shape is recorded yet "
                    f"({len(now['steps'])} steps). Record it with "
                    f"`cdec check --automatic-exceptions spines`.",
                    file=f.file, line=f.line, waivable=False, kind="unrecorded",
                )
                continue
            if entry.get("digest") == now["digest"]:
                continue
            changes = entry_changes(entry, doc)
            yield self.violation(
                qn, "changed",
                f"'{qn}' changed the shape of its locked spine: "
                f"{'; '.join(changes) or 'reordered'}. Accepting a new shape is a lead's "
                f"call: `cdec check --automatic-exceptions spines --target {qn} --force`. "
                f"Diagram: cdec esd {qn}",
                file=f.file, line=f.line, waivable=False, kind="changed",
                changes="; ".join(changes),
            )
        for qn in sorted(ledger):
            if qn in locked or qn in model.summaries:
                continue
            yield self.violation(
                qn, "missing",
                f"'{qn}' has a recorded spine but no such function exists any more. "
                f"Drop the entry with `cdec check --automatic-exceptions spines --target {qn} "
                f"--force`.",
                waivable=False, kind="missing",
            )

    def accept_current_state(
        self, ctx: RuleContext, *, force: bool = False, only: Sequence[str] = ()
    ) -> list[str]:
        """Record shapes — `--automatic-exceptions spines`. Without `force` it
        only adds functions that have no entry; `force` (with `--target` to
        keep it narrow) accepts changed shapes and drops entries of functions
        that are gone or no longer locked."""
        from code_constraints.effects.components import esd_cached

        config_dir = self._config_dir(ctx)
        model = behaviour(ctx)
        ledger = load_spine_locks(config_dir)
        updated = dict(ledger)
        lines: list[str] = []

        def wanted(qn: str) -> bool:
            return not only or match_any_glob(qn, list(only))

        locked = self._locked(model)
        for qn in sorted(locked):
            if not wanted(qn):
                continue
            doc = esd_cached(model, qn)
            new_entry = ledger_entry(qn, doc)
            entry = ledger.get(qn)
            if entry is None:
                updated[qn] = new_entry
                lines.append(f"  + locked   {qn}  ({len(new_entry['steps'])} steps)")
            elif entry.get("digest") != new_entry["digest"]:
                if force:
                    updated[qn] = new_entry
                    lines.append(f"  ~ rebased  {qn}  ({'; '.join(entry_changes(entry, doc))})")
                else:
                    lines.append(f"  ! CHANGED  {qn} — left untouched; re-run with --force "
                                 f"to accept it as the new shape (a lead's call).")
        for qn in sorted(ledger):
            if qn in locked or not wanted(qn):
                continue
            if force:
                updated.pop(qn, None)
                lines.append(f"  - released {qn}")
            elif qn not in model.summaries:
                lines.append(f"  ! MISSING  {qn} — the function is gone; drop it with --force.")
        if updated != ledger:
            path = write_spine_locks(config_dir, updated.values())
            lines.append(f"  wrote {len(updated)} spine lock(s) to {path}")
        elif only and not lines:
            lines.append(f"  no locked spine matches --target {', '.join(only)}; nothing to write.")
        elif not lines:
            lines.append("  every locked spine is already recorded; nothing to write.")
        return lines


__all__ = ["LEDGER_KEY", "SpineLock", "entry_changes", "ledger_entry", "load_spine_locks",
           "write_spine_locks"]
