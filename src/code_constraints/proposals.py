"""Proposals that wait for a review: `.cdec/proposals/`.

`cdec propose` and the `cdec_propose` tool put the model here, so a proposal
stays when no viewer runs. The viewer lists the files and tells the user that
something waits. An agent can also write a `.json` or `.xmi` model into the
folder by hand.

    .cdec/proposals/billing.json               waits for a review
    .cdec/proposals/billing.json.review.yaml   the baseline, the focus, who proposed
    .cdec/proposals/reviewed/billing.json      a decision was made

A proposal is also a plan on the Timeline. The sidecar keeps the snapshot that
the plan starts from (`base`), the snapshot where the code reached it
(`merged`), `locked` while `cdec check` holds the code to the plan, and the
plan that this plan revises (`parent`).

A saved walkthrough names a plan that it shows, with the fingerprint of the
model. So another model never replaces such a plan: the old one gets a name of
its own in `reviewed/` first.

The location is the state, so the files are the whole record: git shows who
proposed a design and when a person decided, and no second store can disagree.
"""

from __future__ import annotations

import itertools
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml

from code_constraints.core.model import Project
from code_constraints.core.model_io import load_model, save_model
from code_constraints.core.provenance import actor, as_design
from code_constraints.lint.config import find_config_dir

PROPOSALS_DIRNAME = "proposals"
REVIEWED_DIRNAME = "reviewed"
_MODEL_SUFFIXES = (".json", ".xmi")
_SIDECAR_SUFFIX = ".review.yaml"
DECISIONS = ("accepted", "dismissed")
# A plan that a newer revision replaced. Only `timeline.save_plan` decides it.
REVISED = "revised"


@dataclass
class Proposal:
    # The file name, or `reviewed/<file name>`. The viewer names a proposal
    # with it, and only a name from the listing is accepted.
    name: str
    path: Path
    reviewed: bool
    modified: str
    mtime_ns: int = 0
    against: str = "source"  # source | reference | none
    focus: list[str] = field(default_factory=list)
    author: str = ""
    decision: str = ""
    # ISO time of the push. Empty for a model that an agent wrote by hand.
    proposed: str = ""
    # The plan on the Timeline: snapshot ids, and the lock.
    base: str = ""
    merged: str = ""
    locked: bool = False
    # The name of the plan that this plan revises. "" for a first plan.
    parent: str = ""


# The sidecar keys of the plan. A second push of a proposal keeps them.
PLAN_KEYS = ("base", "merged", "locked", "parent")


def proposals_dir(config_dir: Path) -> Path:
    return config_dir / PROPOSALS_DIRNAME


def home(config_dir: Path, source: Path) -> Path:
    """The `.cdec/` folder for a proposal about `source`. A command can run in
    another folder than the project, so `--config` wins only when it exists."""
    return config_dir if config_dir.is_dir() else find_config_dir(source)


def listing(config_dir: Path, *, reviewed: bool = False) -> list[Proposal]:
    """The proposals in one state, newest first. Reads no model, so the viewer
    can call it often."""
    folder = proposals_dir(config_dir)
    if reviewed:
        folder /= REVIEWED_DIRNAME
    if not folder.is_dir():
        return []
    found = [
        _read(path, reviewed)
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in _MODEL_SUFFIXES
    ]
    return sorted(found, key=lambda p: (-p.mtime_ns, p.name))


def find(config_dir: Path, name: str) -> Proposal | None:
    every = [*listing(config_dir), *listing(config_dir, reviewed=True)]
    return next((p for p in every if p.name == name), None)


def save(
    config_dir: Path,
    model_path: Path,
    project: Project,
    *,
    against: str = "source",
    focus: list[str] | None = None,
) -> Proposal:
    """Put a proposal up for review. A second push of one file replaces the
    first, so a design that is under discussion stays one entry. A push of a model
    that a person accepted already asks for no second review: it returns that plan."""
    folder = proposals_dir(config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = model_path.resolve()
    if target.parent != folder.resolve():
        project.info = as_design(project.info)
        target = folder / f"{_safe_stem(model_path.stem)}.json"
        decided = None if target.is_file() else _accepted(config_dir, target.stem, project)
        if decided is not None:
            return decided
        aside = _set_aside(config_dir, target, project)
        save_model(project, target)
        if aside:
            _write_sidecar(target, {"base": aside.base, "parent": aside.name})
    kept = {k: v for k, v in _read_sidecar(target).items() if k in PLAN_KEYS}
    _write_sidecar(
        target,
        {
            "against": against,
            "focus": list(focus or []),
            "author": actor(),
            "proposed": _iso(datetime.now(UTC)),
            **kept,
        },
    )
    return _read(target, reviewed=False)


def _accepted(config_dir: Path, stem: str, model: Project) -> Proposal | None:
    """The accepted plan with this file name and this same model."""
    from code_constraints.snapshots import fingerprint

    item = next(
        (p for p in listing(config_dir, reviewed=True) if p.path.stem == stem and p.decision == "accepted"), None
    )
    try:
        same = item is not None and fingerprint(load_model(item.path)) == fingerprint(model)
    except Exception:  # noqa: BLE001 - a file that nobody can read decides nothing
        return None
    return item if same else None


def set_plan(config_dir: Path, name: str, **fields: object) -> Proposal:
    """Change the plan fields of a proposal (`base`, `merged`, `locked`). A
    value of None or "" removes the field."""
    unknown = set(fields) - set(PLAN_KEYS)
    if unknown:
        raise ValueError(f"not a plan field: {', '.join(sorted(unknown))}")
    item = find(config_dir, name)
    if item is None:
        raise KeyError(name)
    meta = _read_sidecar(item.path)
    for key, value in fields.items():
        if value in (None, "", False):
            meta.pop(key, None)
        else:
            meta[key] = value
    _write_sidecar(item.path, meta)
    return _read(item.path, item.reviewed)


def write_plan(
    config_dir: Path,
    project: Project,
    *,
    name: str = "",
    title: str = "",
    base: str = "",
    parent: str = "",
) -> Proposal:
    """Save a plan that a person drew or renamed in the web app. With `name`,
    the model of that plan changes and its sidecar stays. With no name, a new
    plan waits for a review under a free file name: it replaces no plan."""
    project.info = as_design(project.info, title=title)
    if name:
        item = find(config_dir, name)
        if item is None:
            raise KeyError(name)
        save_model(project, item.path)
        return _read(item.path, item.reviewed)
    folder = proposals_dir(config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{_free_stem(config_dir, _safe_stem(project.info.title or 'plan'))}.json"
    save_model(project, target)
    meta: dict[str, object] = {"against": "source", "focus": [], "author": actor(), "proposed": _iso(datetime.now(UTC))}
    meta.update({k: v for k, v in (("base", base), ("parent", parent)) if v})
    _write_sidecar(target, meta)
    return _read(target, reviewed=False)


def _free_stem(config_dir: Path, stem: str) -> str:
    taken = {p.path.stem for p in [*listing(config_dir), *listing(config_dir, reviewed=True)]}
    candidates = itertools.chain([stem], (f"{stem}-{n}" for n in itertools.count(2)))
    return next(s for s in candidates if s not in taken)


def _set_aside(config_dir: Path, path: Path, model: Project | None = None) -> Proposal | None:
    """Another model (`model`) takes the file `path`. When a saved walkthrough shows the other
    model that is there, that one gets a free name in `reviewed/`."""
    from code_constraints import walkthroughs
    from code_constraints.snapshots import fingerprint

    used = walkthroughs.fingerprints(config_dir) if path.is_file() else set()
    if not used:
        return None
    try:
        old = fingerprint(load_model(path))
    except Exception:  # noqa: BLE001 - a file that nobody can read is not in use
        return None
    if old not in used or (model is not None and old == fingerprint(model)):
        return None
    item = _read(path, path.parent.name == REVIEWED_DIRNAME)
    folder = proposals_dir(config_dir) / REVIEWED_DIRNAME
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{_free_stem(config_dir, path.stem)}{path.suffix}"
    meta = _read_sidecar(path)
    if not item.reviewed:
        meta |= {"decision": REVISED, "reviewed": _iso(datetime.now(UTC)), "reviewer": actor()}
    return _move(config_dir, item, target, meta)


def _move(config_dir: Path, item: Proposal, target: Path, meta: dict[str, object]) -> Proposal:
    os.replace(item.path, target)
    _sidecar(item.path).unlink(missing_ok=True)
    _write_sidecar(target, meta)
    moved = _read(target, reviewed=True)
    # The revisions of the plan follow it to its new name.
    for child in [*listing(config_dir), *listing(config_dir, reviewed=True)]:
        if child.parent == item.name:
            set_plan(config_dir, child.name, parent=moved.name)
    return moved


def delete(config_dir: Path, name: str) -> Proposal:
    """Remove a plan: the model and its sidecar. Returns what it was."""
    item = find(config_dir, name)
    if item is None:
        raise KeyError(name)
    item.path.unlink(missing_ok=True)
    _sidecar(item.path).unlink(missing_ok=True)
    return item


def mark_reviewed(config_dir: Path, name: str, decision: str) -> Proposal:
    """Move a waiting proposal to `reviewed/`, with the decision."""
    if decision not in (*DECISIONS, REVISED):
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    item = next((p for p in listing(config_dir) if p.name == name), None)
    if item is None:
        raise KeyError(name)
    folder = proposals_dir(config_dir) / REVIEWED_DIRNAME
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / item.path.name
    if target.is_file():
        _set_aside(config_dir, target)
    meta = _read_sidecar(item.path)
    return _move(
        config_dir, item, target,
        {**meta, "decision": decision, "reviewed": _iso(datetime.now(UTC)), "reviewer": actor()},
    )


def settle(config_dir: Path, model_path: Path) -> Proposal | None:
    """A model became the goal outside the viewer (`cdec reference set`). The
    waiting proposal of that file has its decision."""
    stem = model_path.stem if model_path.resolve().parent == proposals_dir(config_dir).resolve() \
        else _safe_stem(model_path.stem)
    item = next((p for p in listing(config_dir) if p.path.stem == stem), None)
    return mark_reviewed(config_dir, item.name, "accepted") if item else None


def _read(path: Path, reviewed: bool) -> Proposal:
    stat = path.stat()
    meta = _read_sidecar(path)
    focus = meta.get("focus")
    against = meta.get("against")
    return Proposal(
        name=f"{REVIEWED_DIRNAME}/{path.name}" if reviewed else path.name,
        path=path,
        reviewed=reviewed,
        modified=_iso(datetime.fromtimestamp(stat.st_mtime, UTC)),
        mtime_ns=stat.st_mtime_ns,
        against=against if against in ("source", "reference", "none") else "source",
        focus=[str(f) for f in focus] if isinstance(focus, list) else [],
        author=str(meta.get("author") or ""),
        decision=str(meta.get("decision") or ""),
        proposed=str(meta.get("proposed") or ""),
        base=str(meta.get("base") or ""),
        merged=str(meta.get("merged") or ""),
        locked=meta.get("locked") is True,
        parent=str(meta.get("parent") or ""),
    )


def _sidecar(path: Path) -> Path:
    return path.with_name(path.name + _SIDECAR_SUFFIX)


def _read_sidecar(path: Path) -> dict[str, object]:
    """The notes of a proposal. A model that an agent wrote by hand has none,
    and a damaged file must not hide the proposal."""
    try:
        raw = yaml.safe_load(_sidecar(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_sidecar(path: Path, meta: dict[str, object]) -> None:
    _sidecar(path).write_text(
        yaml.safe_dump(meta, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )


def _safe_stem(stem: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.") or "proposal"


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()
