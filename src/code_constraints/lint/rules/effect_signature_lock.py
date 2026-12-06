"""Rule: a target's effect signature may not change (spec 20.6, 20.9).

`implementation-locks` freezes a body: any semantic edit fails. This rule
freezes a *behaviour*: the body may be refactored freely, as long as the
function still touches the same lanes with the same kinds of effect. Adding a
write, a new emit, a clock read, or an unresolved call fails it; reordering,
extracting helpers and renaming locals do not.

The approved signatures live in the `effect_locks:` section of
`.cdec/rules.yaml`, below the marker line, one entry per function, with the
signature written out in full so that a re-baseline is a diff a reviewer can
read (`db: W` -> `db: W · kafka.orders: E`).

Like `implementation-locks`, its violations cannot be accepted as exceptions
(`waivable=False`). Accepting a new behaviour is
`cdec check --automatic-exceptions effects --target <qn> --force`, which
rewrites the ledger. Without `--force` that command only records functions
that have no entry yet, so it is safe for anyone to run.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from code_constraints.core.rulesdoc import RULES_FILENAME, load_document, write_sections
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, RuleSkipped, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import EffectsRule, behaviour, str_list

LEDGER_KEY = "effect_locks"


def signature_digest(sig: dict[str, list[str]]) -> str:
    canon = json.dumps(sig, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def signature_text(sig: dict[str, list[str]]) -> str:
    if not sig:
        return "(pure)"
    return " · ".join(f"{lane}: {''.join(kinds)}" for lane, kinds in sorted(sig.items()))


def parse_signature(text: str) -> dict[str, list[str]]:
    """The inverse of `signature_text`: the ledger keeps the readable form."""
    text = (text or "").strip()
    if not text or text == "(pure)":
        return {}
    out: dict[str, list[str]] = {}
    for part in text.split(" · "):
        lane, _, kinds = part.rpartition(": ")
        out[lane] = sorted(kinds, key="RWMEN?".index)
    return out


def load_effect_locks(config_dir: Path) -> dict[str, dict[str, Any]]:
    path = config_dir / RULES_FILENAME
    if not path.is_file():
        return {}
    raw = load_document(path).get(LEDGER_KEY) or []
    out: dict[str, dict[str, Any]] = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("target"):
            out[str(item["target"])] = dict(item)
    return out


def write_effect_locks(config_dir: Path, entries: Iterable[dict[str, Any]]) -> Path:
    path = config_dir / RULES_FILENAME
    write_sections(path, {LEDGER_KEY: sorted(entries, key=lambda e: e["target"])})
    return path


def diff_signatures(old: dict[str, list[str]], new: dict[str, list[str]]) -> list[str]:
    """`+ W db`, `- E bus`: what changed, lane by lane, kind by kind."""
    out: list[str] = []
    for lane in sorted({*old, *new}):
        a, b = set(old.get(lane, [])), set(new.get(lane, []))
        out.extend(f"+ {k} {lane}" for k in sorted(b - a, key="RWMEN?".index))
        out.extend(f"- {k} {lane}" for k in sorted(a - b, key="RWMEN?".index))
    return out


@register("effect-signature-lock")
class EffectSignatureLock(EffectsRule):
    """Options:
      targets:  list of function qualified-name globs whose effect signature
                is frozen (required), e.g. ["Game.SceneManager.Tick"].
    """

    supports_auto_accept = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.targets = str_list(self.options.get("targets"), "targets")
        if not self.targets:
            raise ValueError("'targets' must list at least one function glob")

    def _config_dir(self, ctx: RuleContext) -> Path:
        if ctx.config_dir is None:
            raise RuleSkipped("no .cdec/ folder resolved to read the effect-lock ledger from")
        return ctx.config_dir

    def _selected(self, qn: str) -> bool:
        return match_any_glob(qn, self.targets) and not self.is_ignored(qn)

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        config_dir = self._config_dir(ctx)
        model = behaviour(ctx)
        ledger = load_effect_locks(config_dir)
        current = {qn for qn in model.functions() if self._selected(qn)}
        for qn in sorted(current):
            f = model.summaries[qn].facts
            sig = model.signature(qn)
            entry = ledger.get(qn)
            if entry is None:
                yield self.violation(
                    qn, "unrecorded",
                    f"'{qn}' has a locked effect signature but none is recorded yet "
                    f"({signature_text(sig)}). Record it with "
                    f"`cdec check --automatic-exceptions effects`.",
                    file=f.file, line=f.line, waivable=False, kind="unrecorded",
                    signature=signature_text(sig),
                )
                continue
            if signature_digest(sig) == entry.get("digest"):
                continue
            old = parse_signature(str(entry.get("signature", "")))
            changes = diff_signatures(old, sig)
            yield self.violation(
                qn, "changed",
                f"'{qn}' changed its effect signature: {', '.join(changes) or 'reordered'} "
                f"(was {signature_text(old)}; now {signature_text(sig)}). Accepting a "
                f"behaviour change is a lead's call: `cdec check --automatic-exceptions "
                f"effects --target {qn} --force`. Diagram: cdec esd {qn}",
                file=f.file, line=f.line, waivable=False, kind="changed",
                changes=", ".join(changes), signature=signature_text(sig),
            )
        for qn, entry in sorted(ledger.items()):
            if qn in current or not match_any_glob(qn, self.targets):
                continue
            yield self.violation(
                qn, "missing",
                f"'{qn}' has a recorded effect signature ({entry.get('signature', '')}) "
                f"but no such function exists any more. Drop the entry with "
                f"`cdec check --automatic-exceptions effects --target {qn} --force`.",
                waivable=False, kind="missing", signature=str(entry.get("signature", "")),
            )

    def accept_current_state(
        self, ctx: RuleContext, *, force: bool = False, only: Sequence[str] = ()
    ) -> list[str]:
        """Record signatures — `--automatic-exceptions effects`. Without `force`
        it only adds functions that have no entry; `force` (with `--target` to
        keep it narrow) accepts changed signatures and drops missing ones."""
        config_dir = self._config_dir(ctx)
        model = behaviour(ctx)
        ledger = load_effect_locks(config_dir)
        updated = dict(ledger)
        lines: list[str] = []

        def wanted(qn: str) -> bool:
            return not only or match_any_glob(qn, list(only))

        current = {qn for qn in model.functions() if self._selected(qn)}
        for qn in sorted(current):
            if not wanted(qn):
                continue
            sig = model.signature(qn)
            digest = signature_digest(sig)
            entry = ledger.get(qn)
            new_entry = {"target": qn, "signature": signature_text(sig), "digest": digest}
            if entry is None:
                updated[qn] = new_entry
                lines.append(f"  + locked   {qn}  ({signature_text(sig)})")
            elif entry.get("digest") != digest:
                if force:
                    updated[qn] = new_entry
                    lines.append(f"  ~ rebased  {qn}  ({entry.get('signature')} -> "
                                 f"{signature_text(sig)})")
                else:
                    lines.append(f"  ! CHANGED  {qn} — left untouched; re-run with --force "
                                 f"to accept it as the new signature (a lead's call).")
        for qn in sorted(ledger):
            if qn in current or not match_any_glob(qn, self.targets) or not wanted(qn):
                continue
            if force:
                updated.pop(qn, None)
                lines.append(f"  - released {qn}")
            else:
                lines.append(f"  ! MISSING  {qn} — the function is gone; drop it with --force.")
        if updated != ledger:
            path = write_effect_locks(config_dir, updated.values())
            lines.append(f"  wrote {len(updated)} effect lock(s) to {path}")
        elif only and not lines:
            lines.append(f"  no locked function matches --target {', '.join(only)}; "
                         f"nothing to write.")
        elif not lines:
            lines.append("  every effect signature is already recorded; nothing to write.")
        return lines
