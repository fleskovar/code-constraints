"""Where a model comes from: a snapshot of the code, or a design.

Every model file can say what it is (`Project.info`, a `ModelInfo`):

    snapshot   the code as it was. The git commit, the branch, and whether
               the parsed folder had uncommitted changes.
    design     a target: a plan, a proposal, a goal. `based_on` names the
               model that the design started from, so two files have a clear
               "from - to" relation. `rationale` says why the change is
               wanted, and `notes` gives the reason for one element.

A front end stamps a model when the model becomes a document: `cdec parse
--out`, the reference, a history entry, a diagram in the viewer. The parse
inside `cdec check` is not a document and is not stamped, because the git
lookup costs about a quarter of a second.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from code_constraints.core.model import ModelInfo, Project
from code_constraints.core.sources import Source, SourceTree

SNAPSHOT = "snapshot"
DESIGN = "design"
KINDS = (SNAPSHOT, DESIGN)


def snapshot_info(source: Path | str, *, commit: str = "", branch: str = "") -> ModelInfo:
    """The info of a snapshot of `source`.

    With no `commit`, it reads the git state of the folder (empty outside a
    repository). With a `commit`, the model is the tree of that commit (a
    `git:` model, the old side of `cdec diff`), so it is never dirty.
    """
    info = ModelInfo(kind=SNAPSHOT, id=_new_id(), created=_now(), author=actor())
    if commit:
        info.commit, info.branch = commit, branch
    else:
        _read_git(Path(source), info)
    return info


def stamp_snapshot(project: Project) -> Project:
    """Give a parsed model the info of a snapshot of its `root_path`. A model
    that has its info already keeps it."""
    if project.info is None and project.root_path:
        project.info = snapshot_info(project.root_path)
    return project


def start_design(
    base: ModelInfo | None, *, title: str = "", rationale: str = ""
) -> ModelInfo:
    """A new design that starts from the model `base` describes.

    The notes of a design base carry over: a revised plan keeps the reasons of
    the plan that it revises.
    """
    return ModelInfo(
        kind=DESIGN,
        id=_new_id(),
        title=title.strip(),
        created=_now(),
        author=actor(),
        rationale=rationale.strip(),
        based_on=shallow(base) if base is not None else None,
        notes=dict(base.notes) if base is not None and base.kind == DESIGN else {},
    )


def as_design(
    info: ModelInfo | None,
    *,
    base: ModelInfo | None = None,
    title: str = "",
    rationale: str = "",
) -> ModelInfo:
    """The info of a model that a person declares a target (`cdec propose`,
    `cdec reference set`, "Set as goal").

    A design stays the same design: it keeps its id, a given title or rationale
    replaces its own, and a design with no starting point gets `base`. A
    snapshot becomes a new design that starts from that snapshot. A model with
    no info becomes a new design that starts from `base`.
    """
    if info is not None and info.kind == DESIGN:
        return replace(
            info,
            title=title.strip() or info.title,
            rationale=rationale.strip() or info.rationale,
            based_on=info.based_on or (shallow(base) if base is not None else None),
        )
    return start_design(info if info is not None else base, title=title, rationale=rationale)


def declare_goal(
    info: ModelInfo | None,
    source: Source | None,
    title: str = "",
    rationale: str = "",
) -> ModelInfo:
    """The info of a model that becomes the goal (`.cdec/reference.xmi`).

    When the model names no starting point, the goal starts from the code of
    today: `source`, read from git without a parse.
    """
    needs_base = info is None or (info.kind == DESIGN and info.based_on is None)
    base = snapshot_info(SourceTree.of(source).root) if needs_base and source is not None else None
    return as_design(info, base=base, title=title, rationale=rationale)


def revision_info(repo: object, ref: str, source: str = "") -> ModelInfo:
    """The info of a snapshot of the tree at the git revision `ref`."""
    commit = repo.commit(ref).hexsha  # type: ignore[attr-defined]
    info = snapshot_info("", commit=commit, branch="" if commit.startswith(ref) else ref)
    info.source = source
    return info


def shallow(info: ModelInfo) -> ModelInfo:
    """`info` as the starting point of another model: no chain, no reasons."""
    return replace(info, based_on=None, notes={}, rationale="")


def summary(info: ModelInfo | None) -> str:
    """One line for a person: what the model is, and where it comes from."""
    if info is None:
        return "No provenance: the model is older than the metadata, or hand-written."
    if info.kind == DESIGN:
        name = f'Design "{info.title}"' if info.title else "Design"
        base = f", based on {_ref(info.based_on)}" if info.based_on else ", with no starting point"
        return f"{name}{base}{_on(info.created)}"
    return f"Snapshot {_at(info)}{_on(info.created)}"


def _ref(info: ModelInfo) -> str:
    if info.kind == DESIGN:
        return f'the design "{info.title}"' if info.title else f"the design {info.id}"
    return f"the snapshot {_at(info)}"


def _at(info: ModelInfo) -> str:
    """`of src at e933a76 (main, uncommitted changes)`."""
    where = f"of {info.source} " if info.source and info.source != "." else ""
    if not info.commit:
        return f"{where}(not in git)".strip() if where else "(not in git)"
    extra = [x for x in (info.branch, "uncommitted changes" if info.dirty else "") if x]
    return f"{where}at {info.commit[:7]}" + (f" ({', '.join(extra)})" if extra else "")


def _on(created: str) -> str:
    return f", {created[:10]}" if created else ""


def _read_git(source: Path, info: ModelInfo) -> None:
    try:
        from git import Repo

        repo = Repo(str(source), search_parent_directories=True)
        top = Path(repo.working_tree_dir or source).resolve()
        rel = source.resolve().relative_to(top).as_posix()
        info.commit = repo.head.commit.hexsha
        info.branch = "" if repo.head.is_detached else repo.active_branch.name
        # Untracked files count: a new file is in the parse and not in the commit.
        info.dirty = repo.is_dirty(untracked_files=True, path=None if rel == "." else rel)
        info.source = rel
    except Exception:  # noqa: BLE001 - no repository, no commit yet, no git binary
        info.commit, info.branch, info.dirty, info.source = "", "", False, ""


def repo_path(source: Source) -> str:
    """The root of `source` relative to its git repository, as `ModelInfo.source`
    writes it. "" outside git."""
    root = SourceTree.of(source).root.resolve()
    top = next((p for p in (root, *root.parents) if (p / ".git").exists()), None)
    return root.relative_to(top).as_posix() if top is not None else ""


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def actor() -> str:
    """Best-effort identity of the person at the keyboard. The exceptions,
    the history and the model info all record it."""
    for var in ("CDEC_ACTOR", "GIT_AUTHOR_NAME", "USERNAME", "USER"):
        value = os.environ.get(var, "").strip()
        if value:
            return value
    return ""
