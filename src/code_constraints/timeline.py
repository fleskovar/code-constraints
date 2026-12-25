"""The Timeline: the edits that change the snapshots, the plans and the plan lock.

`snapshots.py` owns `.cdec/snapshots/` and `proposals.py` owns `.cdec/proposals/`.
An edit of the Timeline can change both, and also `rules.yaml`, the reference
and the Stop hook. This module holds those edits, so the web app, the CLI and
the MCP server make the same change with the same code.

The main line of the Timeline is the snapshot collection. A plan is a
proposal: it starts from a snapshot (`base`) and ends in the snapshot where the
code reached it (`merged`). A locked plan is the goal, and the rule
`locked-plan` makes `cdec check` fail until the code matches it. The Stop hook
of the coding agent (`agent_hook.py`) runs that check.

Errors: `KeyError` for an unknown snapshot or plan, `Refused` when the project
cannot take the edit, `ValueError` for a bad request. The message is the first
argument of the exception, for each of the three.
"""

from __future__ import annotations

import contextlib
import logging
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from code_constraints import agent_hook, journal, proposals, snapshots, walkthroughs
from code_constraints.core import codebases
from code_constraints.core.codebases import project_root
from code_constraints.core.model import Project
from code_constraints.core.provenance import declare_goal
from code_constraints.core.rulesdoc import RULES_FILENAME
from code_constraints.core.sources import Source, SourceTree
from code_constraints.lint.config import REFERENCE_FILENAME

LOCK_RULE_ID = "locked-plan"
# What the plan holds the code to. The code can have more members than the
# plan (private helpers), so `attribute-added` and `operation-added` are not
# here. The plan decides every class, its kind, its bases and its members.
LOCK_CATEGORIES = [
    "class-added",
    "class-removed",
    "class-kind-changed",
    "class-bases-changed",
    "attribute-removed",
    "operation-removed",
]
LOCK_RULE: dict[str, Any] = {
    "id": LOCK_RULE_ID,
    "type": "reference-architecture",
    "severity": "error",
    "categories": LOCK_CATEGORIES,
    "message": (
        "The code does not match the locked plan yet: {message} "
        "('removed' means that the plan has it and the code does not. "
        "'added' means that the code has it and the plan does not.) "
        "Change the code until it matches the plan, or unlock the plan on the Timeline."
    ),
}


class Refused(Exception):
    """The project cannot take the edit: it has no `rules.yaml`, its rules are
    in `.cdec/rules/`, or the settings file of the hook is damaged."""


@dataclass
class Timeline:
    snapshots: list[snapshots.Snapshot]  # oldest first
    plans: list[proposals.Proposal]  # the waiting plans, then the reviewed plans
    # True when the project has a rules.yaml: a lock needs one.
    configured: bool
    # False when the rules are in `.cdec/rules/`: the tool cannot add the lock rule.
    rules_editable: bool
    # The Stop hook of the coding agent is in `.claude/settings.local.json`.
    hook: bool
    # The git commit of the project now. "" outside git.
    head: str = ""
    # The rules in force and the lock digests now, in the form of a snapshot.
    rules: list[dict[str, str]] | None = None
    locks: dict[str, str] | None = None

    @property
    def new_commit(self) -> bool:
        """True when git has a commit that the newest snapshot does not have.
        Until then the newest snapshot is the code of today."""
        newest = self.snapshots[-1] if self.snapshots else None
        return bool(newest and newest.commit and self.head and newest.commit != self.head)

    @property
    def new_rules(self) -> bool:
        """True when the rules or the locks changed after the newest snapshot.
        A snapshot that did not record them does not count."""
        newest = self.snapshots[-1] if self.snapshots else None
        return bool(newest and newest.rules is not None and (newest.rules, newest.locks) != (self.rules, self.locks))


def head_commit(folder: Path) -> str:
    """The HEAD commit of the repository of `folder`. "" outside git."""
    try:
        from git import Repo

        return Repo(str(folder), search_parent_directories=True).head.commit.hexsha
    except Exception:  # noqa: BLE001 - no repository, no commit yet, no git binary
        return ""


def state(cfg_dir: Path) -> Timeline:
    """The snapshots and the plans of the project. Reads files only."""
    configured = (cfg_dir / RULES_FILENAME).is_file()
    try:
        hook = agent_hook.installed(project_root(cfg_dir))
    except ValueError:
        hook = False  # A damaged settings file: the switch reports the reason.
    return Timeline(
        snapshots=list(reversed(snapshots.listing(cfg_dir))),
        plans=[*proposals.listing(cfg_dir), *proposals.listing(cfg_dir, reviewed=True)],
        configured=configured,
        rules_editable=configured and rules_editable(cfg_dir),
        hook=hook,
        head=head_commit(project_root(cfg_dir)),
        rules=(now := snapshots.governance(cfg_dir))[0],
        locks=now[1],
    )


def as_json(t: Timeline) -> dict[str, Any]:
    """The Timeline as plain data, for `cdec timeline --format json` and the MCP server."""
    from dataclasses import asdict

    return {
        "snapshots": [asdict(s) for s in t.snapshots],
        "plans": [
            {
                "name": p.name,
                "reviewed": p.reviewed,
                "decision": p.decision,
                "base": p.base,
                "merged": p.merged,
                "locked": p.locked,
                "parent": p.parent,
                "against": p.against,
                "focus": p.focus,
                "author": p.author,
                "proposed": p.proposed,
                "modified": p.modified,
            }
            for p in t.plans
        ],
        "configured": t.configured,
        "rules_editable": t.rules_editable,
        "hook": t.hook,
        "hook_file": agent_hook.SETTINGS.as_posix(),
        "head": t.head,
        "new_commit": t.new_commit,
        "new_rules": t.new_rules,
    }


def model_file(cfg_dir: Path, ref: str) -> Path | None:
    """The file of a `snapshot:<id>` or `proposal:<name>` model reference.
    None for another kind of reference."""
    kind, _, name = ref.partition(":")
    if kind == "snapshot":
        if snapshots.find(cfg_dir, name) is None:
            raise KeyError(f"unknown snapshot: {name}")
        return snapshots.model_path(cfg_dir, name)
    if kind == "proposal":
        return plan(cfg_dir, name).path
    return None


def find_model(cfg_dir: Path, ref: str, fingerprint: str) -> tuple[str, Path] | None:
    """The model that a document names, and the name that it has now. The
    fingerprint is the identity: a plan that moved to `reviewed/`, or a goal that
    another one replaced, is found again. None: no file has that model now."""
    if not fingerprint:
        return None

    def first() -> Iterator[tuple[str, Path]]:
        kind, _, name = ref.partition(":")
        if kind == "proposal":
            for n in (name, f"{proposals.REVIEWED_DIRNAME}/{name}"):
                yield f"proposal:{n}", proposals.proposals_dir(cfg_dir) / n
        elif kind == "history":
            yield ref, journal.model_path(cfg_dir, name)
        elif kind == "file":
            yield ref, cfg_dir / name
        for snap in snapshots.listing(cfg_dir):
            if snap.fingerprint == fingerprint:
                yield f"snapshot:{snap.id}", snapshots.model_path(cfg_dir, snap.id)
        for entry in reversed(journal.entries(cfg_dir)):
            yield f"history:{entry.id}", journal.model_path(cfg_dir, entry.id)
        for item in [*proposals.listing(cfg_dir), *proposals.listing(cfg_dir, reviewed=True)]:
            yield f"proposal:{item.name}", item.path
        # Last: the next goal replaces this file.
        yield "reference", reference_path(cfg_dir)

    root = cfg_dir.resolve()
    for name, path in first():
        # The name can come from a file of the repository.
        if path.is_file() and (name == "reference" or path.resolve().is_relative_to(root)):
            with contextlib.suppress(ValueError):  # a file that nobody can read
                if snapshots.fingerprint(_load(path)) == fingerprint:
                    return name, path
    return None


def _not_shown(cfg_dir: Path, what: str, users: list[str]) -> None:
    if users:
        titles = {w.id: w.title for w in walkthroughs.listing(cfg_dir)}
        names = ", ".join(f"“{titles.get(u) or u}”" for u in users)
        raise Refused(
            f"{what}: {'a saved walkthrough shows' if len(users) == 1 else 'saved walkthroughs show'} it ({names}). "
            f"To remove it, delete {'that walkthrough' if len(users) == 1 else 'those walkthroughs'} first, in the "
            f"Library of cdec ui or in {walkthroughs.folder(cfg_dir)}."
        )


def rules_editable(cfg_dir: Path) -> bool:
    """True when the rules are in `rules.yaml`. The tool never writes into
    `.cdec/rules/`."""
    from code_constraints.lint.config import ConfigError, available_rule_files

    try:
        return available_rule_files(cfg_dir) in ([], [cfg_dir / RULES_FILENAME])
    except ConfigError:
        return False


def reference_path(cfg_dir: Path) -> Path:
    """The reference of the project: `reference:` in rules.yaml, else `reference.xmi`."""
    from code_constraints.lint.config import ConfigError, load_project_config

    try:
        return load_project_config(cfg_dir).reference_path
    except ConfigError:
        return cfg_dir / REFERENCE_FILENAME


def write_reference(
    cfg_dir: Path, model: Project, kind: str, title: str, note: str, code: Source | None = None
) -> Path:
    """Make `model` the reference. A configured project records it in the
    history. `code` is the folder of the proposals: a goal starts from it."""
    from code_constraints.core.model_io import save_model

    if kind == "goal":
        model.info = declare_goal(model.info, code if code and SourceTree.of(code).root.is_dir() else None, title, note)
    path = reference_path(cfg_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    save_model(model, path)
    if (cfg_dir / RULES_FILENAME).is_file():
        default_title = "New goal" if kind == "goal" else "Reference re-snapshotted"
        if kind == "goal" and model.info is not None:
            title, note = title or model.info.title, note or model.info.rationale
        journal.record_reference(cfg_dir, kind, title or default_title, path, note=note)
    return path


def record_rule_change(cfg_dir: Path, title: str) -> None:
    """A rule change of the tool, as an entry of the history. The rule is
    written already: a fault here must not make the edit fail."""
    from code_constraints.lint.config import load_project_config
    from code_constraints.lint.pipeline import parse_source

    try:
        cfg = load_project_config(cfg_dir)
        journal.record(cfg_dir, "rules", title, parse_source(cfg.source_for("snapshots"), cfg.language))
    except Exception:  # the history is a record, not a gate
        logging.getLogger(__name__).exception("the history did not record: %s", title)


def set_lock_rule(cfg_dir: Path, on: bool) -> None:
    """Add the rule of the lock, or remove it. Writes only when it changes."""
    from code_constraints.core.rulesdoc import append_rule, load_document, remove_rule, replace_rule

    path = cfg_dir / RULES_FILENAME
    rules = load_document(path).get("rules") or []
    current = next((r for r in rules if isinstance(r, dict) and r.get("id") == LOCK_RULE_ID), None)
    if on and current != LOCK_RULE:
        if current:
            replace_rule(path, LOCK_RULE_ID, LOCK_RULE)
        else:
            append_rule(path, LOCK_RULE)
        record_rule_change(cfg_dir, f"Rule {LOCK_RULE_ID}: the code must match the locked plan")
    elif not on and current is not None:
        remove_rule(path, LOCK_RULE_ID)
        record_rule_change(cfg_dir, f"Rule {LOCK_RULE_ID} removed: no plan is locked")


def take_snapshot(cfg_dir: Path, model: Project, name: str = "") -> tuple[snapshots.Snapshot, bool, str]:
    """Add the code to the collection. Returns the snapshot, True when it is
    new, and the name of the locked plan that it reached ("" for none)."""
    snap, created = snapshots.take(cfg_dir, model, name)
    reached = converge(cfg_dir, model, snap.id) if created else ""
    if reached:  # The lock rule went with the plan: the snapshot records the rules after it.
        snap = snapshots.restamp(cfg_dir, snap)
    return snap, created, reached


def keep_snapshot(
    cfg_dir: Path, model: Project, shown: snapshots.Diagrams, *, at: datetime | None = None, current: bool = False
) -> snapshots.Snapshot:
    """The snapshot that a document about `model` names (`snapshots.keep`)."""
    snap, created = snapshots.keep(cfg_dir, model, shown, at=at, current=current)
    if created and current and converge(cfg_dir, model, snap.id):
        snap = snapshots.restamp(cfg_dir, snap)
    return snap


def converge(cfg_dir: Path, model: Project, snapshot_id: str) -> str:
    """A new snapshot that matches the locked plan is where the plan ends.
    The plan gets `merged`, and the lock goes. Returns the name of the plan."""
    from code_constraints.reference import compare_to_reference

    item = next((p for p in proposals.listing(cfg_dir, reviewed=True) if p.locked), None)
    if item is None:
        return ""
    try:
        deviations = compare_to_reference(_load(item.path), model)
    except ValueError:
        return ""  # An unreadable plan, or another language: it stays locked.
    if any(d.category in LOCK_CATEGORIES for d in deviations):
        return ""
    proposals.set_plan(cfg_dir, item.name, merged=snapshot_id, locked=None)
    if (cfg_dir / RULES_FILENAME).is_file() and rules_editable(cfg_dir):
        set_lock_rule(cfg_dir, False)
    return item.name


def set_epoch(cfg_dir: Path, snapshot_id: str) -> None:
    """Start the Timeline at one snapshot. "" starts it at the oldest."""
    try:
        snapshots.set_epoch(cfg_dir, snapshot_id)
    except KeyError as exc:
        raise KeyError(f"unknown snapshot: {snapshot_id}") from exc


def rename_snapshot(cfg_dir: Path, snapshot_id: str, name: str) -> snapshots.Snapshot:
    try:
        return snapshots.rename(cfg_dir, snapshot_id, name)
    except KeyError as exc:
        raise KeyError(f"unknown snapshot: {snapshot_id}") from exc


def delete_snapshot(cfg_dir: Path, snapshot_id: str) -> None:
    """Delete one snapshot. A plan that starts or ends in it falls back to the line."""
    if snapshots.find(cfg_dir, snapshot_id) is None:
        raise KeyError(f"unknown snapshot: {snapshot_id}")
    forget_snapshots(cfg_dir, {snapshot_id})


def forget_snapshots(cfg_dir: Path, gone: set[str]) -> None:
    """Delete snapshots, and the plan ends that name them. Refuses all of them
    when a saved walkthrough shows one, or a shared view names one."""
    from code_constraints.diagrams import view_users

    for snapshot_id in sorted(gone):
        snap = snapshots.find(cfg_dir, snapshot_id)
        name = f"“{snap.name}”" if snap else snapshot_id
        _not_shown(cfg_dir, f"the snapshot {name} stays", walkthroughs.users(cfg_dir, f"snapshot:{snapshot_id}"))
        views = view_users(cfg_dir, snapshot_id)
        if views:
            raise Refused(
                f"the snapshot {name} stays: the saved views {', '.join(views)} show its diagrams. "
                f"To remove it, record these views again or remove their diagrams first."
            )
    for snapshot_id in gone:
        snapshots.delete(cfg_dir, snapshot_id)
    for plan in [*proposals.listing(cfg_dir), *proposals.listing(cfg_dir, reviewed=True)]:
        stale = {k: "" for k in ("base", "merged") if getattr(plan, k) in gone}
        if stale:
            proposals.set_plan(cfg_dir, plan.name, **stale)


def rollback(cfg_dir: Path, snapshot_id: str, *, reference: bool = False) -> list[str]:
    """Go back to a snapshot: the snapshots after it go. With `reference`, the
    snapshot becomes the reference. Returns the ids of the deleted snapshots."""
    every = snapshots.listing(cfg_dir)  # newest first
    at = next((i for i, s in enumerate(every) if s.id == snapshot_id), None)
    if at is None:
        raise KeyError(f"unknown snapshot: {snapshot_id}")
    gone = [s.id for s in every[:at]]
    forget_snapshots(cfg_dir, set(gone))
    if reference:
        snap = every[at]
        model = _load(snapshots.model_path(cfg_dir, snap.id))
        write_reference(cfg_dir, model, "checkpoint", f"Rolled back to {snap.name}", "")
    return gone


def restart(cfg_dir: Path, model: Project, *, plans: bool = True, log: bool = False) -> snapshots.Snapshot:
    """Start the tracking again: delete every snapshot, and on request every
    plan and the decision log. `model`, the code of today, is then the first
    snapshot. The reference and the rules stay."""
    every = [*proposals.listing(cfg_dir), *proposals.listing(cfg_dir, reviewed=True)] if plans else []
    for item in every:
        _not_shown(cfg_dir, f"the plan {item.name} stays", _plan_users(cfg_dir, item))
    if log:
        for entry in journal.entries(cfg_dir):
            _not_shown(cfg_dir, f"the decision log stays, with {entry.id}", walkthroughs.users(cfg_dir, f"history:{entry.id}"))
    forget_snapshots(cfg_dir, {s.id for s in snapshots.listing(cfg_dir)})
    if plans:
        locked = False
        for item in every:
            locked |= proposals.delete(cfg_dir, item.name).locked
        if locked and (cfg_dir / RULES_FILENAME).is_file() and rules_editable(cfg_dir):
            set_lock_rule(cfg_dir, False)
    if log:
        shutil.rmtree(journal.history_dir(cfg_dir), ignore_errors=True)
    snap, _ = snapshots.take(cfg_dir, model)
    if (cfg_dir / RULES_FILENAME).is_file():
        journal.record(cfg_dir, "start", "The timeline starts again", model)
    return snap


def edit_plan(
    cfg_dir: Path,
    name: str,
    *,
    base: str | None = None,
    merged: str | None = None,
    title: str | None = None,
) -> proposals.Proposal:
    """Move the start (`base`) or the end (`merged`) of a plan to a snapshot,
    or rename the plan. "" removes a snapshot field; None keeps it."""
    item = plan(cfg_dir, name)
    known = {s.id for s in snapshots.listing(cfg_dir)}
    fields = {k: v for k, v in (("base", base), ("merged", merged)) if v is not None}
    for value in fields.values():
        if value and value not in known:
            raise KeyError(f"unknown snapshot: {value}")
    if title is not None:
        if not title.strip():
            raise ValueError("give the plan a name")
        proposals.write_plan(cfg_dir, _load(item.path), name=item.name, title=title)
    return proposals.set_plan(cfg_dir, item.name, **fields)


def save_plan(
    cfg_dir: Path,
    model: Project,
    *,
    name: str = "",
    title: str = "",
    base: str = "",
    code: Source | None = None,
) -> proposals.Proposal:
    """Save a plan. With `name`, the model is a revision of that plan: a new
    plan with the same start, and `parent` names the old one. A waiting plan
    that gets a revision is `revised`. The lock of a locked plan moves to its
    revision, because the lock holds the code to the newest plan."""
    if base and snapshots.find(cfg_dir, base) is None:
        raise KeyError(f"unknown snapshot: {base}")
    old = plan(cfg_dir, name) if name else None
    if old is not None and not old.reviewed:
        old = proposals.mark_reviewed(cfg_dir, old.name, proposals.REVISED)
    saved = proposals.write_plan(
        cfg_dir, model, title=title, base=base or (old.base if old else ""),
        parent=old.name if old else "",
    )
    if old is not None and old.locked:
        saved = lock_plan(cfg_dir, saved.name, title=title, hook=False, code=code)
    return saved


def delete_plan(cfg_dir: Path, name: str) -> proposals.Proposal:
    """Delete a plan. The lock of a locked plan goes with it; the goal stays.
    Refuses a plan that a saved walkthrough shows."""
    _not_shown(cfg_dir, f"the plan {name} stays", _plan_users(cfg_dir, plan(cfg_dir, name)))
    item = proposals.delete(cfg_dir, name)
    if item.locked and (cfg_dir / RULES_FILENAME).is_file() and rules_editable(cfg_dir):
        set_lock_rule(cfg_dir, False)
    return item


def _plan_users(cfg_dir: Path, item: proposals.Proposal) -> list[str]:
    """The saved walkthroughs that show this plan. By its model: the plan can have
    another name now."""
    if not walkthroughs.fingerprints(cfg_dir):
        return []
    try:
        return walkthroughs.users(cfg_dir, "proposal:", snapshots.fingerprint(_load(item.path)))
    except ValueError:
        return []  # A file that nobody can read shows nothing.


def review(
    cfg_dir: Path,
    name: str,
    decision: str,
    *,
    title: str = "",
    note: str = "",
    code: Source | None = None,
) -> proposals.Proposal:
    """Decide on a waiting plan. `accepted` makes it the goal. Both decisions
    move the file to `.cdec/proposals/reviewed/`."""
    if decision not in proposals.DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(proposals.DECISIONS)}")
    item = next((p for p in proposals.listing(cfg_dir) if p.name == name), None)
    if item is None:
        raise KeyError(f"no proposal waits with the name {name}")
    if decision == "accepted":
        write_reference(cfg_dir, _load(item.path), "goal", title.strip(), note.strip(), code)
    return proposals.mark_reviewed(cfg_dir, name, decision)


def lock_plan(
    cfg_dir: Path,
    name: str,
    *,
    title: str = "",
    note: str = "",
    hook: bool = True,
    code: Source | None = None,
) -> proposals.Proposal:
    """Lock a plan: it becomes the goal, the rule `locked-plan` holds the code
    to it, and with `hook` the Stop hook makes the coding agent run
    `cdec check`. One plan is locked at a time, because the goal is one model."""
    if not (cfg_dir / RULES_FILENAME).is_file():
        raise Refused("this project has no .cdec/rules.yaml. Run `cdec init` first.")
    if not rules_editable(cfg_dir):
        raise Refused(f"the rules are in .cdec/rules/; add the rule {LOCK_RULE_ID} by hand")
    item = plan(cfg_dir, name)
    model = _load(item.path)
    # Read the hook file first: a lock with a damaged settings file would
    # look like a lock that the agent obeys.
    if hook:
        try:
            agent_hook.installed(project_root(cfg_dir))
        except ValueError as exc:
            raise Refused(str(exc)) from exc
    label = title.strip() or (model.info.title if model.info and model.info.title else item.path.stem)
    write_reference(cfg_dir, model, "goal", f"Locked plan: {label}", note.strip(), code)
    locked_name = item.name
    if not item.reviewed:
        locked_name = proposals.mark_reviewed(cfg_dir, locked_name, "accepted").name
    for other in proposals.listing(cfg_dir, reviewed=True):
        if other.locked and other.name != locked_name:
            proposals.set_plan(cfg_dir, other.name, locked=None)
    locked = proposals.set_plan(cfg_dir, locked_name, locked=True, merged=None)
    set_lock_rule(cfg_dir, True)
    if hook:
        agent_hook.install(project_root(cfg_dir), codebases.home(cfg_dir))
    return locked


def unlock_plan(cfg_dir: Path, name: str) -> proposals.Proposal:
    """Unlock a plan. The rule `locked-plan` goes. The plan stays the goal,
    and the Stop hook stays: it runs every rule, not only the plan."""
    plan(cfg_dir, name)
    unlocked = proposals.set_plan(cfg_dir, name, locked=None)
    if (cfg_dir / RULES_FILENAME).is_file() and rules_editable(cfg_dir):
        set_lock_rule(cfg_dir, False)
    return unlocked


def set_hook(cfg_dir: Path, on: bool) -> None:
    """Put the Stop hook of the coding agent in place, or remove it."""
    try:
        if on:
            agent_hook.install(project_root(cfg_dir), codebases.home(cfg_dir))
        else:
            agent_hook.remove(project_root(cfg_dir))
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def plan(cfg_dir: Path, name: str) -> proposals.Proposal:
    item = proposals.find(cfg_dir, name)
    if item is None:
        raise KeyError(f"unknown plan: {name}")
    return item


def _load(path: Path) -> Project:
    from code_constraints.core.model_io import load_model

    try:
        return load_model(path)
    except Exception as exc:  # malformed XML or JSON of any kind
        raise ValueError(f"cannot read the model file {path.name}: {exc}") from exc
