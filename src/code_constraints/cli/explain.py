"""`cdec explain <key>`: the evidence behind one finding (spec 20.9).

Every engine's issue gets its location, its rule and how to accept or fix it.
Behavioural findings (`E-` keys) also get what only the behaviour model knows:
the call chain that produces each effect, the hazard with the steps it spans,
and, with `--diagram`, the function's execution spine.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: How each engine's findings are accepted when they cannot be waived.
_REBASELINE = {
    "lock": "cdec check --automatic-exceptions locks --target {qn} --force",
    "effect-signature-lock": "cdec check --automatic-exceptions effects --target {qn} --force",
    "spine-lock": "cdec check --automatic-exceptions spines --target {qn} --force",
}


def explain_issue(issue: Any, collected: Any, config_dir: Path, *, diagram: bool = False,
                  source: Path | None = None) -> str:
    lines = [(f"{issue.key}  [{issue.rule_id}] ({issue.severity}) — engine {issue.engine}, "
              f"rule type {issue.rule}")]
    if issue.location:
        lines.append(f"  at   {issue.location}")
    lines.append(f"  on   {issue.qualified_name}")
    lines.append("")
    lines.append(_wrap(issue.message))
    if issue.engine == "effects":
        lines += _behaviour_evidence(issue, collected, config_dir, diagram=diagram,
                                     source=source)
    lines.append("")
    if issue.waived:
        lines.append(f"Accepted as an exception: {issue.waiver_reason or '(no reason recorded)'}")
    elif issue.waivable:
        lines.append(f"Accept it:  cdec exceptions allow {issue.key} --reason \"...\"")
    else:
        cmd = _REBASELINE.get(issue.rule) or _REBASELINE.get(issue.engine, "")
        lines.append("Not acceptable as an exception."
                     + (f" Accepting the change is a lead's call: {cmd.format(qn=issue.qualified_name)}"
                        if cmd else ""))
    return "\n".join(lines) + "\n"


def _wrap(text: str, width: int = 96) -> str:
    import textwrap

    return "\n".join(textwrap.wrap(text, width, initial_indent="  ", subsequent_indent="  "))


def _behaviour_evidence(issue: Any, collected: Any, config_dir: Path, *,
                        diagram: bool, source: Path | None = None) -> list[str]:
    from code_constraints.effects import UnsupportedEffectsLanguage, build_behaviour
    from code_constraints.effects.effects_file import EffectsFileError

    cfg = collected.config
    if cfg is None:
        return []
    try:
        model = build_behaviour(source or cfg.source_for("check"), cfg.language, None,
                                config_dir if config_dir.is_dir() else None)
    except (UnsupportedEffectsLanguage, EffectsFileError, OSError):
        return []
    qn = issue.qualified_name
    out: list[str] = []
    if qn in model.summaries:
        lane = _lane_of(issue.detail)
        rows = [(k, ln, ev) for k, ln, ev in model.effects_of(qn)
                if not lane or ln == lane or k.lane == lane]
        if rows:
            out += ["", "Evidence (effect: call chain to the direct site):"]
            for key, ln, ev in rows[:12]:
                out.append(f"  {key.kind} {ln}: {ev.chain()}")
            if len(rows) > 12:
                out.append(f"  … {len(rows) - 12} more: cdec effects of {qn}")
        out += _hazard_evidence(model, qn, issue.detail, diagram=diagram)
    else:
        users = model.who_writes(qn)
        if users:
            out += ["", f"Writers of {qn}:"]
            out += [f"  {fn}: {what} ({ev.chain()})" for fn, what, ev in users[:12]]
    return out


def _lane_of(detail: str) -> str:
    """`W:db` -> `db`; hazard and other details carry no single lane."""
    kind, sep, rest = detail.partition(":")
    if sep and kind in ("R", "W", "M", "E", "N", "?"):
        return rest
    return ""


def _hazard_evidence(model: Any, qn: str, detail: str, *, diagram: bool) -> list[str]:
    from code_constraints.effects.components import esd_cached
    from code_constraints.effects.esd import EsdError
    from code_constraints.effects.esd_render import render_text
    from code_constraints.effects.hazards import HAZARD_KINDS

    kind = detail.split(":", 1)[0]
    if kind not in HAZARD_KINDS and not diagram:
        return []
    try:
        doc = esd_cached(model, qn)
    except (EsdError, OSError, SyntaxError):
        return []
    out: list[str] = []
    steps = {s["id"]: s for s in doc["steps"]}
    for h in doc.get("hazards") or []:
        if h["kind"] != kind:
            continue
        out += ["", f"Hazard {h['id']} {h['kind']} ({h['severity']}):", _wrap(h["message"])]
        for end in ("from", "to"):
            sid = h.get(end)
            if sid in steps:
                s = steps[sid]
                out.append(f"  {end:<4} {sid} `{s['label']}` line {s['loc'].get('line')}")
        if h.get("writers"):
            out.append(f"  writers: {', '.join(h['writers'])}")
        if h.get("fix"):
            out.append(f"  fix: {h['fix']}")
    out += ["", f"Diagram: cdec esd {qn}"]
    if diagram:
        out += ["", render_text(doc).rstrip("\n")]
    return out


__all__ = ["explain_issue"]
