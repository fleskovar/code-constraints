"""Diagrams to watch over time: build them from any version, keep them in views
and snapshots, and compare two versions.

A behaviour diagram is one of three kinds, named by a target:

    spine          a function's execution spine     target: the function
    components     the component view of a scope    target: the scope (`all`, ...)
    architecture   the solution architecture        target: "" (one per repository)

The code of today draws each of them on demand (`build`). To see how one
evolves, it must also exist for an older version (`older`). Four kinds of
older version exist, named by a spec:

    rev:<git ref>     the tree of a commit, parsed again (`rev:HEAD~3`, `rev:main`)
    snapshot:<id>     the diagrams recorded in the snapshot
    view:<file>       the snapshot that a shared view of `.cdec/views/` names
    <path>.json       a document written by `cdec esd --format json` & co.

**Views.** A shared view (`.cdec/views/<name>.json`, schema `view@2`) names the
classes of a class diagram. It may also list behaviour diagrams. Each one names
the snapshot of the moment when it was added or last recorded:

    "diagrams": [{"kind": "spine", "target": "Game.Loop.Tick", "title": "Game loop",
                  "snapshot": "20261119-101500-3f2a9c1b"}]

A view keeps no copy of a diagram. The snapshot has the model and the diagram
(`<id>.diagrams.json`), and it gives the time and the commit. So one moment has
one source of truth. A snapshot that a view names cannot be deleted
(`view_users`). Opening the view later shows each diagram against that snapshot,
another snapshot or a revision.

An entry of 0.1.3 and before has `recorded.doc`, a copy. It is a legacy read
path: the next "record" of the view replaces it with a snapshot.

**Snapshots.** A snapshot records the diagrams that the project watches: the
spine of every `@spine` function, and every diagram of every shared view. They
go next to the snapshot's model, as `<id>.diagrams.json`, so the Timeline can
show how a main loop changed from one step to the next. A snapshot whose model
did not change but whose watched diagrams did is a new step. A new snapshot also
keeps the component view and the solution architecture (`standard_diagrams`), so
the viewer can show each snapshot alone. `Past` reads the diagrams of one snapshot:
the recorded ones, and the others from its commit when it is a clean one.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from code_constraints.core.sources import Source, SourceTree
from code_constraints.effects.spine import KINDS, shape

VIEWS_DIRNAME = "views"
VIEW_SCHEMA = "code-constraints/view@2"
SNAPSHOT_SUFFIX = ".diagrams.json"
_SAFE_VIEW_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,57}\.json$")


class DiagramError(ValueError):
    """A request that cannot be served: a bad spec, an unknown view or snapshot."""


# ------------------------------------------------------------------ building


def build(kind: str, target: str, *, model: Any, cfg: Path | None,
          project_root: Path | None = None) -> dict[str, Any] | None:
    """The document of one diagram for the code `model` was built from. None
    when the target does not exist there (a function that is not there yet)."""
    if kind == "spine":
        from code_constraints.effects.esd import EsdError, build_esd

        if target not in model.summaries:
            return None
        try:
            return build_esd(model, target)
        except EsdError:
            return None
    if kind == "components":
        from code_constraints.effects.components import component_graph
        from code_constraints.effects.contexts import load_contexts

        return component_graph(model, load_contexts(cfg, model.env.project),
                               target or "all").to_json()
    if kind == "architecture":
        from code_constraints.effects.architecture import derive_architecture

        arch, _declared = derive_architecture(cfg, project_root)
        return arch.to_json()
    raise DiagramError(f"unknown diagram kind {kind!r}; expected one of {', '.join(KINDS)}")


def render(kind: str, doc: dict[str, Any]) -> str:
    """The SVG of a document, by the renderer of its CLI command."""
    if kind == "spine":
        from code_constraints.effects.esd_render import render_svg

        return render_svg(doc)
    if kind == "components":
        from code_constraints.effects.components import render_svg as components_svg

        return components_svg(doc)
    from code_constraints.effects.architecture.render import render_svg as arch_svg

    return arch_svg(doc)


def normalize(kind: str, doc: dict[str, Any]) -> Any:
    """What a diagram shows, without ids, positions or line numbers: two
    documents with the same normal form need no new snapshot step."""
    if kind == "spine":
        return shape(doc)
    if kind == "components":
        return sorted((e["from"], e["to"], sorted(e.get("kinds") or []), e.get("overlay") or "")
                      for e in doc.get("edges") or [])
    return sorted((r["from"], r["to"], r.get("via") or "", sorted(r.get("kinds") or []),
                   bool(r.get("declared")), bool(r.get("derived")))
                  for r in doc.get("relations") or [])


# ------------------------------------------------------------------ git revisions

_rev_lock = threading.Lock()
# (repo, commit, source, language) -> (temporary folder, model). The folder
# stays while the model is cached: building a spine reads the files again.
_rev_cache: dict[tuple[str, str, str, str], tuple[tempfile.TemporaryDirectory[str], Any]] = {}
_REV_CACHE_SIZE = 3


def _repo(path: Path) -> Any:
    from git import InvalidGitRepositoryError, NoSuchPathError, Repo

    try:
        return Repo(str(path), search_parent_directories=True)
    except (InvalidGitRepositoryError, NoSuchPathError) as exc:
        raise DiagramError(f"{path} is not in a git repository") from exc


def _at_revision(ref: str, source: Source, language: str, cfg: Path | None) -> tuple[Any, Path, Path | None]:
    """The behaviour model of `source` at `ref`, the tree's root and the
    config folder at that revision (None when it had none)."""
    from git import BadName

    from code_constraints.effects import build_behaviour
    from code_constraints.lint.pipeline import checkout_revision

    src = SourceTree.of(source)
    repo = _repo(src.root)
    try:
        commit = repo.commit(ref)
    except (BadName, ValueError) as exc:
        raise DiagramError(f"unknown git revision {ref!r}") from exc
    top = Path(repo.working_tree_dir or ".").resolve()
    key = (str(top), commit.hexsha, str(src), language)
    with _rev_lock:
        hit = _rev_cache.get(key)
    if hit is None:
        tmp = tempfile.TemporaryDirectory(prefix="cdec-rev-")
        tree = checkout_revision(repo, commit.hexsha, Path(tmp.name) / "tree")
        old_cfg = tree / cfg.resolve().relative_to(top) if cfg is not None else None
        old_cfg = old_cfg if old_cfg is not None and old_cfg.is_dir() else None
        # The folders may not exist at that revision: nothing to draw there.
        old_src = src.rebase(top, tree)
        model = (build_behaviour(old_src, language, None, old_cfg, use_cache=False)
                 if old_src.folders else None)
        hit = (tmp, model)
        with _rev_lock:
            _rev_cache[key] = hit
            while len(_rev_cache) > _REV_CACHE_SIZE:
                _old_key, (old_tmp, _m) = next(iter(_rev_cache.items()))
                del _rev_cache[_old_key]
                old_tmp.cleanup()
    tmp, model = hit
    tree = Path(tmp.name) / "tree"
    old_cfg = tree / cfg.resolve().relative_to(top) if cfg is not None else None
    return model, tree, (old_cfg if old_cfg is not None and old_cfg.is_dir() else None)


def _architecture_root(cfg: Path | None, project_root: Path | None) -> Path | None:
    from code_constraints.effects.architecture.declared import load_declared, resolve_root

    return resolve_root(load_declared(cfg), cfg, project_root)


# ------------------------------------------------------------------ older versions


def older(spec: str, kind: str, target: str, *, cfg: Path | None, source: Source,
          language: str, project_root: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """The document of a diagram at an older version, and a label for it.
    The document is None when the diagram did not exist there."""
    spec = spec.strip()
    if spec.startswith("rev:"):
        ref = spec[4:].strip() or "HEAD"
        model, tree, old_cfg = _at_revision(ref, source, language, cfg)
        if kind == "architecture":
            from code_constraints.effects.architecture import derive_architecture

            code = SourceTree.of(source).root
            repo = _repo(code)
            top = Path(repo.working_tree_dir or ".").resolve()
            now_root = _architecture_root(cfg, project_root) or code
            root = tree / now_root.resolve().relative_to(top)
            arch, _ = derive_architecture(cfg, root=root)
            return arch.to_json(), f"git {ref}"
        if model is None:
            return None, f"git {ref}"
        return build(kind, target, model=model, cfg=old_cfg or cfg), f"git {ref}"
    if spec.startswith("snapshot:"):
        sid = spec[9:].strip()
        if cfg is None:
            raise DiagramError("no .cdec/ folder: there are no snapshots")
        past = Past(cfg, sid, source=source, language=language, rules=cfg)
        label = f"snapshot {past.snap.name}" if past.snap.name else f"snapshot {sid}"
        if past.snap.created:
            label += f" ({str(past.snap.created)[:10]})"
        if target in past.recorded.get(kind, {}):
            return past.recorded[kind][target], label
        try:
            return past.document(kind, target), label
        except DiagramError:
            if not past.from_commit:
                raise  # Not "new": nobody knows what the diagram was.
            return None, label  # The commit does not have it: it is new.
    if spec.startswith("view:"):
        name = spec[5:].strip()
        if cfg is None:
            raise DiagramError("no .cdec/ folder: there are no views")
        filename = name if name.endswith(".json") else f"{name}.json"
        view = load_view(cfg, filename)
        entry = find_entry(view, kind, target)
        if entry is None:
            raise DiagramError(f"view {view.get('name', filename)!r} has no {kind} {target!r}")
        rec = recorded_of(cfg, entry)
        when = str(rec.get("at", ""))[:10]
        label = f"view {view.get('name', filename)}" + (f" ({when})" if when else "")
        if entry.get("snapshot"):
            doc = (snapshot_diagrams(cfg, str(entry["snapshot"])) or {}).get(kind, {}).get(target)
        else:
            doc = (entry.get("recorded") or {}).get("doc")  # legacy: a copy of 0.1.3
        return doc, label
    path = Path(spec)
    if path.suffix == ".json" and path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return (data.get("doc", data) if isinstance(data, dict) else None), path.name
    raise DiagramError(
        f"cannot read {spec!r}: give rev:<git ref>, snapshot:<id>, view:<name> or a .json file")


class Past:
    """The behaviour diagrams of one snapshot, to look at it alone.

    A diagram that the snapshot recorded comes from its file. The others come from
    its commit, when the snapshot is exactly that commit (no uncommitted change)
    and has the folders and the language of today."""

    def __init__(self, cfg: Path, snapshot_id: str, *, source: Source, language: str,
                 rules: Path | None) -> None:
        from code_constraints import snapshots

        snap = snapshots.find(cfg, snapshot_id)
        if snap is None:
            raise DiagramError(f"unknown snapshot: {snapshot_id}")
        self.snap, self.recorded = snap, snapshot_diagrams(cfg, snapshot_id) or {}
        self.source, self.language, self.rules = source, language, rules
        self.from_commit = bool(
            snap.commit and not snap.dirty and not snapshots.outdated(cfg, snap, source, language)
            and self._has_commit()
        )

    def _has_commit(self) -> bool:
        try:
            _repo(SourceTree.of(self.source).root).commit(self.snap.commit)
        except Exception:  # noqa: BLE001 - a rebase dropped it, or a shallow clone
            return False
        return True

    def model(self) -> tuple[Any, Path | None]:
        """The behaviour model of the commit and its config folder, or (None, None)."""
        if not self.from_commit:
            return None, None
        model, _tree, cfg = _at_revision(self.snap.commit, self.source, self.language, self.rules)
        return model, cfg or self.rules

    def document(self, kind: str, target: str) -> dict[str, Any]:
        found = self.recorded.get(kind, {}).get(target)
        if found is None and self.from_commit:
            if kind == "architecture":
                found, _ = older(f"rev:{self.snap.commit}", kind, target, cfg=self.rules,
                                 source=self.source, language=self.language)
            else:
                model, cfg = self.model()
                found = build(kind, target, model=model, cfg=cfg) if model is not None else None
        if found is None:
            why = ("its commit does not have it" if self.from_commit else
                   "it has uncommitted changes, or other settings, so only the diagrams that it "
                   "recorded can be shown")
            raise DiagramError(f"the snapshot {self.snap.name!r} has no {kind} {target!r}: {why}")
        return dict(found)


def compare(spec: str, kind: str, target: str, *, now: dict[str, Any] | None, cfg: Path | None,
            source: Source, language: str, project_root: Path | None = None) -> dict[str, Any]:
    """The older document, its label, and what changed from it to `now`."""
    from code_constraints.effects.spine import diff

    old, label = older(spec, kind, target, cfg=cfg, source=source, language=language,
                       project_root=project_root)
    return {"against": spec, "label": label, "old": old, "diff": diff(kind, old, now)}


# ------------------------------------------------------------------ views


def views_dir(cfg: Path) -> Path:
    return cfg / VIEWS_DIRNAME


def safe_view_filename(filename: str) -> bool:
    return bool(_SAFE_VIEW_RE.match(filename)) and "/" not in filename and "\\" not in filename


def view_filename(name: str) -> str:
    """The file of a view name, as the viewer derives it."""
    stem = re.sub(r"[^a-z0-9_-]+", "-", name.strip().lower()).strip("-")[:57] or "view"
    if not stem[0].isalnum():
        stem = "v" + stem
    return f"{stem}.json"


def load_view(cfg: Path, filename: str) -> dict[str, Any]:
    if not safe_view_filename(filename):
        raise DiagramError(f"invalid view file name: {filename!r}")
    path = views_dir(cfg) / filename
    if not path.is_file():
        raise DiagramError(f"no view {filename!r} in {views_dir(cfg)}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise DiagramError(f"{path} is not a view")
    return data


def save_view(cfg: Path, filename: str, view: dict[str, Any]) -> Path:
    if not safe_view_filename(filename):
        raise DiagramError(f"invalid view file name: {filename!r}")
    path = views_dir(cfg) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(view, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def all_views(cfg: Path | None) -> list[tuple[str, dict[str, Any]]]:
    if cfg is None or not views_dir(cfg).is_dir():
        return []
    out = []
    for path in sorted(views_dir(cfg).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append((path.name, data))
    return out


def find_entry(view: dict[str, Any], kind: str, target: str) -> dict[str, Any] | None:
    return next((d for d in view.get("diagrams") or []
                 if d.get("kind") == kind and (d.get("target") or "") == target), None)


def recorded_of(cfg: Path | None, entry: dict[str, Any]) -> dict[str, Any]:
    """When an entry of a view was recorded: the snapshot, its time and its
    commit. They are read from the snapshot, never stored in the view."""
    sid = str(entry.get("snapshot") or "")
    if not sid:  # legacy: a copy of 0.1.3
        return {k: v for k, v in (entry.get("recorded") or {}).items() if k != "doc"}
    from code_constraints import snapshots

    snap = snapshots.find(cfg, sid) if cfg is not None else None
    if snap is None:
        return {"snapshot": sid, "missing": True}
    return {"snapshot": sid, "at": snap.created, "commit": snap.commit[:12],
            "branch": snap.branch, "dirty": snap.dirty}


def view_users(cfg: Path, snapshot_id: str) -> list[str]:
    """The shared views that name the snapshot."""
    return [filename for filename, view in all_views(cfg)
            if any(d.get("snapshot") == snapshot_id for d in view.get("diagrams") or [])]


def add_to_view(cfg: Path, filename: str, kind: str, target: str, *, snapshot_id: str,
                title: str = "", name: str = "",
                visible: list[str] | None = None) -> dict[str, Any]:
    """Add a diagram to a view, or record it again when it is there already.
    The entry names `snapshot_id`, which has the diagram. A view that does
    not exist is created, named `name`."""
    if kind not in KINDS:
        raise DiagramError(f"unknown diagram kind {kind!r}")
    path = views_dir(cfg) / filename
    if path.is_file():
        view = load_view(cfg, filename)
    else:
        if not safe_view_filename(filename):
            raise DiagramError(f"invalid view file name: {filename!r}")
        view = {"schema": VIEW_SCHEMA, "name": name.strip() or filename[:-5],
                "visible": sorted(set(visible or []))}
    entries = list(view.get("diagrams") or [])
    entry = find_entry(view, kind, target)
    if entry is None:
        entry = {"kind": kind, "target": target}
        entries.append(entry)
    if title.strip():
        entry["title"] = title.strip()
    entry.pop("recorded", None)  # a legacy copy goes: the snapshot has the diagram
    entry["snapshot"] = snapshot_id
    view["diagrams"] = entries
    if visible:
        view["visible"] = sorted(set(view.get("visible") or []) | set(visible))
    save_view(cfg, filename, view)
    return view


def remove_from_view(cfg: Path, filename: str, kind: str, target: str) -> dict[str, Any]:
    view = load_view(cfg, filename)
    view["diagrams"] = [d for d in view.get("diagrams") or []
                        if not (d.get("kind") == kind and (d.get("target") or "") == target)]
    save_view(cfg, filename, view)
    return view


def summarize_view(filename: str, view: dict[str, Any], cfg: Path | None) -> dict[str, Any]:
    """A view for lists, with the snapshot of each diagram (`recorded_of`)."""
    return {
        "filename": filename,
        "name": view.get("name") or filename[:-5],
        "classes": len(view.get("visible") or []),
        "diagrams": [
            {"kind": d.get("kind"), "target": d.get("target") or "", "title": d.get("title", ""),
             "recorded": recorded_of(cfg, d)}
            for d in view.get("diagrams") or []
        ],
    }


# ------------------------------------------------------------------ watching and snapshots


def watched(cfg: Path | None, model: Any | None) -> list[tuple[str, str]]:
    """The diagrams the project watches: the spine of every `@spine`
    function of `model` (a behaviour model), and every diagram of every view."""
    out: list[tuple[str, str]] = []
    if model is not None:
        from code_constraints.effects.spine import tagged

        out += [("spine", qn) for qn in tagged(model)]
    for _filename, view in all_views(cfg):
        for d in view.get("diagrams") or []:
            if d.get("kind") in KINDS:
                out.append((str(d["kind"]), str(d.get("target") or "")))
    return sorted(set(out))


def _has_spine_tags(project: Any) -> bool:
    return any(r.name == "spine" for c in project.iter_classes()
               for op in c.operations for r in op.rules)


def record_for_snapshot(cfg: Path, project: Any) -> dict[str, dict[str, Any]] | None:
    """The watched diagrams of the code that `project` (a parsed UML model)
    was parsed from, for a snapshot. None when there is nothing to watch or
    the language has no behaviour model."""
    from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour

    language = str(project.source_language)
    root = Path(project.root_path) if project.root_path else None
    if language not in EFFECT_LANGUAGES or root is None or not root.is_dir():
        return None
    tree = _parsed_tree(cfg, root)
    in_views = watched(cfg, None)
    if not in_views and not _has_spine_tags(project) and not _ts_free_tags(tree, language):
        return None
    model = build_behaviour(tree, language, None, cfg)
    out: dict[str, dict[str, Any]] = {}
    for kind, target in watched(cfg, model):
        doc = None
        with contextlib.suppress(Exception):  # one diagram never stops a snapshot
            doc = build(kind, target, model=model, cfg=cfg, project_root=root)
        if doc is not None:
            out.setdefault(kind, {})[target] = doc
    return out or None


def standard_diagrams(cfg: Path, project: Any) -> dict[str, dict[str, Any]]:
    """The component view and the solution architecture of the code that `project`
    was parsed from: what every snapshot keeps. A part that cannot be built, or
    that is empty, is left out: it never stops a snapshot."""
    from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour

    language = str(project.source_language)
    root = Path(project.root_path) if project.root_path else None
    if root is None or not root.is_dir():
        return {}
    out: dict[str, dict[str, Any]] = {}
    # The effects cache is in the config folder: a project with no rules has none.
    configured = (cfg / "rules.yaml").is_file()
    with contextlib.suppress(Exception):
        if language in EFFECT_LANGUAGES:
            model = build_behaviour(_parsed_tree(cfg, root), language, None, cfg, use_cache=configured)
            doc = build("components", "all", model=model, cfg=cfg)
            if doc and doc.get("components"):
                out["components"] = {"all": doc}
    with contextlib.suppress(Exception):
        doc = build("architecture", "", model=None, cfg=cfg if configured else None, project_root=root)
        if doc and doc.get("containers"):
            out["architecture"] = {"": doc}
    return out


def _parsed_tree(cfg: Path, root: Path) -> SourceTree:
    """The folders behind a model that was parsed with the root `root`: the
    ones of rules.yaml when the roots agree, else that one folder."""
    from code_constraints.lint.config import ConfigError, load_project_config

    with contextlib.suppress(ConfigError):
        configured = load_project_config(cfg).source_for("snapshots")
        if configured.root == root.resolve():
            return configured
    return SourceTree.of(root)


def _ts_free_tags(root: SourceTree, language: str) -> bool:
    if language != "typescript":
        return False
    from code_constraints.enforce.engine import _free_function_tags

    return _free_function_tags(root, language)


def diagrams_digest(recorded: dict[str, dict[str, Any]] | None) -> str:
    if not recorded:
        return ""
    canon = {kind: {t: normalize(kind, d) for t, d in sorted(by.items())}
             for kind, by in sorted(recorded.items())}
    text = json.dumps(canon, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def snapshot_path(cfg: Path, snapshot_id: str) -> Path:
    from code_constraints.snapshots import folder

    return folder(cfg) / f"{snapshot_id}{SNAPSHOT_SUFFIX}"


def snapshot_diagrams(cfg: Path, snapshot_id: str) -> dict[str, dict[str, Any]] | None:
    """The diagrams a snapshot recorded, or None (an older snapshot, or one of
    a project that watched nothing)."""
    from code_constraints.snapshots import find

    if find(cfg, snapshot_id) is None:
        raise DiagramError(f"unknown snapshot: {snapshot_id}")
    path = snapshot_path(cfg, snapshot_id)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


__all__ = [
    "KINDS",
    "DiagramError",
    "Past",
    "add_to_view",
    "all_views",
    "build",
    "compare",
    "diagrams_digest",
    "find_entry",
    "load_view",
    "normalize",
    "older",
    "record_for_snapshot",
    "recorded_of",
    "remove_from_view",
    "render",
    "safe_view_filename",
    "save_view",
    "snapshot_diagrams",
    "snapshot_path",
    "standard_diagrams",
    "summarize_view",
    "view_filename",
    "view_users",
    "watched",
]
