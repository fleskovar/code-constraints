"""The snapshot collection: `.cdec/snapshots/`, the models of the code that a person kept.

A snapshot is a parse of the code at one moment, with the git state of that
moment. One snapshot is two files:

    .cdec/snapshots/20261119-101500-3f2a9c1b.yaml   name, fingerprint, time, branch, commit
    .cdec/snapshots/20261119-101500-3f2a9c1b.xmi    the model

and, when the project watches behaviour diagrams (`@spine` functions, the
diagrams of the shared views), a third:

    .cdec/snapshots/20261119-101500-3f2a9c1b.diagrams.json   those diagrams then

so a main loop can be compared from one step of the Timeline to the next
(`code_constraints.diagrams`).

The fingerprint is a hash of the model structure. Source locations, the canvas
layout and the provenance are not part of it, so a blank line in a file does
not make a new snapshot. A snapshot with the fingerprint of the newest one is
not written. An older fingerprint is: the code went back to an older state.

The Timeline puts the snapshots on its main line, oldest first. The snapshot
with `epoch: true` is the start of the line: the older ones stay in the
collection and do not show. With no epoch, the line starts at the oldest.

The history (`journal.py`) is append-only, because it is the record of the
decisions. The collection is not: a person renames or deletes a snapshot.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from code_constraints.core.editor_io import project_to_json
from code_constraints.core.model import Project, _walk_packages
from code_constraints.core.provenance import stamp_snapshot
from code_constraints.core.xmi_writer import write_project

SNAPSHOTS_DIRNAME = "snapshots"
# Fields that do not change what the diagram shows.
_NOT_IDENTITY = frozenset({"info", "root_path", "location", "layout", "edge_layout", "column_x"})


@dataclass
class Snapshot:
    id: str
    name: str
    fingerprint: str
    created: str
    author: str = ""
    branch: str = ""
    commit: str = ""
    # True when the parsed folder had uncommitted changes.
    dirty: bool = False
    source: str = ""
    classes: int = 0
    packages: int = 0
    # The start of the Timeline. One snapshot at most has it.
    epoch: bool = False
    # The rules in force (`{id, type, severity}`) and the approved lock digests
    # (`{target: digest}`) at the time of the snapshot. None: an older snapshot
    # that did not record them.
    rules: list[dict[str, str]] | None = None
    locks: dict[str, str] | None = None
    # A hash of the watched behaviour diagrams ("" when none were recorded).
    diagrams: str = ""


def governance(config_dir: Path) -> tuple[list[dict[str, str]], dict[str, str]]:
    """The rules in force and the approved lock digests of the project now.
    A file that cannot be read gives an empty part: a snapshot needs no rules."""
    from code_constraints.core.rulesdoc import RULES_FILENAME, load_document
    from code_constraints.journal import rules_in_force
    from code_constraints.lock.store import load_locks

    try:
        path = config_dir / RULES_FILENAME
        rules = rules_in_force(config_dir, load_document(path) if path.is_file() else {})
    except ValueError:
        rules = []
    try:
        locks = {t: e.digest for t, e in sorted(load_locks(config_dir).items())}
    except ValueError:
        locks = {}
    return rules, locks


def fingerprint(model: Project) -> str:
    """The identity of a model: equal for two parses of the same structure."""
    text = json.dumps(_strip(project_to_json(model)), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def folder(config_dir: Path) -> Path:
    return config_dir / SNAPSHOTS_DIRNAME


def model_path(config_dir: Path, snapshot_id: str) -> Path:
    return folder(config_dir) / f"{snapshot_id}.xmi"


def listing(config_dir: Path) -> list[Snapshot]:
    """Every snapshot, newest first. An id starts with its UTC time."""
    where = folder(config_dir)
    if not where.is_dir():
        return []
    known = set(Snapshot.__dataclass_fields__)
    out: list[Snapshot] = []
    for path in sorted(where.glob("*.yaml"), reverse=True):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue  # A broken file is not a snapshot. The others still list.
        if isinstance(raw, dict) and raw.get("id") == path.stem and raw.get("fingerprint"):
            out.append(Snapshot(**{k: v for k, v in raw.items() if k in known}))
    return out


def find(config_dir: Path, snapshot_id: str) -> Snapshot | None:
    """The snapshot with this id. The id comes from the listing, so a request
    cannot name a path."""
    return next((s for s in listing(config_dir) if s.id == snapshot_id), None)


def take(config_dir: Path, model: Project, name: str = "") -> tuple[Snapshot, bool]:
    """Add the model to the collection. Returns the snapshot and True, or the
    newest snapshot and False when it has the same fingerprint, the same rules
    and the same locks: nothing is written then."""
    stamp_snapshot(model)
    fp = fingerprint(model)
    rules, locks = governance(config_dir)
    recorded = _watched_diagrams(config_dir, model)
    from code_constraints.diagrams import diagrams_digest

    digest = diagrams_digest(recorded)
    # Only the newest snapshot counts: after a roll-back of the code, the old
    # model is a new step on the line.
    same = next(iter(listing(config_dir)), None)
    if same is not None and (same.fingerprint, same.rules, same.locks, same.diagrams) == (
            fp, rules, locks, digest):
        return same, False
    now = datetime.now(UTC).replace(microsecond=0)
    # The time is the sort key, so two snapshots never share one second.
    while any(folder(config_dir).glob(f"{now:%Y%m%d-%H%M%S}-*.yaml")):
        now += timedelta(seconds=1)
    info = model.info
    snap = Snapshot(
        id=f"{now:%Y%m%d-%H%M%S}-{fp[:8]}",
        name="",
        fingerprint=fp,
        created=now.isoformat(),
        author=info.author if info else "",
        branch=info.branch if info else "",
        commit=info.commit if info else "",
        dirty=info.dirty if info else False,
        source=info.source if info else "",
        classes=sum(1 for _ in model.iter_classes()),
        packages=sum(1 for _ in _walk_packages(model.packages)),
        rules=rules,
        locks=locks,
        diagrams=digest,
    )
    snap.name = name.strip() or _default_name(snap)
    folder(config_dir).mkdir(parents=True, exist_ok=True)
    write_project(model, model_path(config_dir, snap.id))
    if recorded:
        from code_constraints.diagrams import snapshot_path

        snapshot_path(config_dir, snap.id).write_text(
            json.dumps(recorded, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _save(config_dir, snap)
    return snap, True


def _watched_diagrams(config_dir: Path, model: Project) -> dict[str, dict[str, Any]] | None:
    """The watched behaviour diagrams of the code of the model. A failure
    there never stops a snapshot: the model is what a snapshot is for."""
    from code_constraints.diagrams import record_for_snapshot

    try:
        return record_for_snapshot(config_dir, model)
    except Exception:  # noqa: BLE001 - see above
        return None


def rename(config_dir: Path, snapshot_id: str, name: str) -> Snapshot:
    if not name.strip():
        raise ValueError("give the snapshot a name")
    snap = find(config_dir, snapshot_id)
    if snap is None:
        raise KeyError(snapshot_id)
    snap.name = name.strip()
    _save(config_dir, snap)
    return snap


def restamp(config_dir: Path, snap: Snapshot) -> Snapshot:
    """Record the rules and the locks of now on a snapshot that was just taken:
    the edits that the snapshot itself caused are part of the same step."""
    snap.rules, snap.locks = governance(config_dir)
    _save(config_dir, snap)
    return snap


def set_epoch(config_dir: Path, snapshot_id: str) -> None:
    """Start the Timeline at this snapshot. An empty id starts it at the oldest."""
    every = listing(config_dir)
    if snapshot_id and not any(s.id == snapshot_id for s in every):
        raise KeyError(snapshot_id)
    for snap in every:
        if snap.epoch != (snap.id == snapshot_id):
            snap.epoch = snap.id == snapshot_id
            _save(config_dir, snap)


def delete(config_dir: Path, snapshot_id: str) -> None:
    if find(config_dir, snapshot_id) is None:
        raise KeyError(snapshot_id)
    model_path(config_dir, snapshot_id).unlink(missing_ok=True)
    (folder(config_dir) / f"{snapshot_id}.diagrams.json").unlink(missing_ok=True)
    (folder(config_dir) / f"{snapshot_id}.yaml").unlink(missing_ok=True)


# ---------- internals ----------

def _strip(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _strip(v) for k, v in data.items() if k not in _NOT_IDENTITY}
    if isinstance(data, list):
        return [_strip(v) for v in data]
    return data


def _default_name(snap: Snapshot) -> str:
    """`main @ e933a76+`, or the time outside git."""
    if snap.commit:
        where = f"{snap.branch} @ " if snap.branch else ""
        return f"{where}{snap.commit[:7]}{'+' if snap.dirty else ''}"
    return f"Snapshot {snap.created[:16].replace('T', ' ')}"


def _save(config_dir: Path, snap: Snapshot) -> None:
    (folder(config_dir) / f"{snap.id}.yaml").write_text(
        yaml.safe_dump(asdict(snap), sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
