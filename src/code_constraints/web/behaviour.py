"""The behaviour views of `cdec ui`: spines, the component view, the solution
architecture (the Diagrams page).

The endpoints serve the same documents and drawings as `cdec esd`, `cdec
components` and `cdec architecture`: the IR as JSON, for the side panels, and
the deterministic SVG, which the page shows and makes interactive through its
`data-*` attributes. One renderer draws a diagram in the terminal, in a file
and in the browser.

A behaviour model is kept per project and rebuilt when a source file changes.
The effects cache (`.cdec/cache/`) makes a rebuild cheap when only a few
files changed.
"""

from __future__ import annotations

import contextlib
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from code_constraints.core.sources import Source, SourceTree

router = APIRouter()

_SUFFIXES = {"python": (".py",), "csharp": (".cs",), "typescript": (".ts", ".tsx")}
_SKIP = {"node_modules", ".git", ".venv", "venv", "bin", "obj", "dist", "build",
         "__pycache__", ".cdec"}
_lock = threading.Lock()
_models: dict[str, tuple[tuple[Any, ...], Any]] = {}


def _project(project_id: str) -> tuple[Source, str, Path | None]:
    """(source, language, config folder) of a project, as `cdec check` reads them."""
    from code_constraints.web.app import _registry, _rules_yaml, _scope_dir

    info = _registry.project(project_id)
    rules = _rules_yaml(info)
    cfg = rules.parent if rules is not None else None
    language = info.lang
    if cfg is not None:
        import contextlib

        from code_constraints.lint.config import load_project_config

        # A broken rules.yaml keeps the viewer's language: the Project page names it.
        with contextlib.suppress(Exception):
            language = load_project_config(cfg).language or language
    return _scope_dir(info, "check"), language, cfg


def _stamp(source: Source, language: str) -> tuple[Any, ...]:
    """A cheap fingerprint of the source tree: file count and newest mtime."""
    suffixes = _SUFFIXES.get(language, ())
    n, newest = 0, 0.0
    stack = list(SourceTree.of(source).folders)
    while stack:
        here = stack.pop()
        try:
            entries = list(here.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.is_dir():
                if p.name not in _SKIP:
                    stack.append(p)
            elif p.suffix in suffixes:
                n += 1
                try:
                    newest = max(newest, p.stat().st_mtime)
                except OSError:
                    pass
    return (str(source), language, n, newest)


def _config_stamp(cfg: Path | None) -> tuple[Any, ...]:
    """The modification times of the rules files: a `traits:` entry edited in
    rules.yaml changes what the model carries, so the page must build again."""
    if cfg is None:
        return ()
    files = [cfg / "rules.yaml", *sorted((cfg / "rules").glob("*.yaml"))]
    out: list[Any] = []
    for f in files:
        try:
            out.append((f.name, f.stat().st_mtime))
        except OSError:
            out.append((f.name, None))
    return tuple(out)


def _model(project_id: str) -> tuple[Any, Source, str, Path | None]:
    from code_constraints.effects import (
        EFFECT_LANGUAGES,
        UnsupportedEffectsLanguage,
        build_behaviour,
    )
    from code_constraints.effects.effects_file import EffectsFileError

    source, language, cfg = _project(project_id)
    if language not in EFFECT_LANGUAGES:
        raise HTTPException(
            status_code=409,
            detail=f"behaviour views support {', '.join(EFFECT_LANGUAGES)}; "
                   f"this project is {language}")
    stamp = _stamp(source, language) + (str(cfg),) + _config_stamp(cfg)
    with _lock:
        hit = _models.get(project_id)
        if hit is not None and hit[0] == stamp:
            return hit[1], source, language, cfg
    try:
        model = build_behaviour(source, language, None, cfg)
    except (UnsupportedEffectsLanguage, EffectsFileError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    with _lock:
        _models[project_id] = (stamp, model)
    return model, source, language, cfg


def _traces_dir(cfg: Path | None) -> Path | None:
    if cfg is None:
        return None
    d = cfg / "traces"
    return d if d.is_dir() and any(d.rglob("*.json*")) else None


def _past(project_id: str, at: str) -> Any:
    """The snapshot behind `at=snapshot:<id>`, as `diagrams.Past`."""
    from code_constraints.diagrams import DiagramError, Past
    from code_constraints.web.app import _cdec_dir, _registry

    kind, _, name = at.partition(":")
    if kind != "snapshot":
        raise HTTPException(status_code=400, detail=f"{at!r} has no behaviour diagrams: give snapshot:<id>")
    source, language, cfg = _project(project_id)
    try:
        return Past(_cdec_dir(_registry.project(project_id)), name, source=source, language=language, rules=cfg)
    except DiagramError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _past_doc(project_id: str, at: str, kind: str, target: str) -> dict[str, Any]:
    from code_constraints.diagrams import DiagramError
    from code_constraints.effects.components import ScopeError

    past = _past(project_id, at)
    try:
        return dict(past.document(kind, target))
    except (DiagramError, ScopeError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _recorded_index(past: Any) -> dict[str, Any]:
    """The function list of a snapshot that has no commit to read: the spines
    that it recorded, and nothing else."""
    functions = []
    for qn, doc in past.recorded.get("spine", {}).items():
        focal = doc.get("focal") or {}
        owner = str((focal.get("owner") or {}).get("symbol") or "")
        functions.append({"qn": qn, "name": qn.split(".")[-1], "owner": owner, "file": "", "line": 0,
                          "flavor": "", "effects": "", "writes": False, "unknown": False, "traits": []})
    return {"language": past.language, "source": past.snap.source, "functions": functions, "spines": [],
            "unresolved": 0, "traces": False, "architecture": False}


@router.get("/api/projects/{project_id}/behaviour")
def behaviour_index(project_id: str, at: str = "") -> dict[str, Any]:
    """Every function of the behaviour model, for the function list. `at` is a
    snapshot (`snapshot:<id>`), empty for the code of today."""
    if at:
        past = _past(project_id, at)
        model, cfg = past.model()
        if model is None:
            return _recorded_index(past)
        source, language = past.source, past.language
    else:
        model, source, language, cfg = _model(project_id)
    traits = _function_traits(model)
    functions = []
    for qn in model.functions():
        f = model.summaries[qn].facts
        sig = model.signature(qn)
        functions.append({
            "qn": qn, "name": f.name, "owner": f.owner, "file": f.file, "line": f.line,
            "flavor": f.flavor, "effects": model.signature_text(qn),
            "writes": any(k in ("W", "M", "E") for kinds in sig.values() for k in kinds),
            "unknown": any("?" in kinds for kinds in sig.values()),
            "traits": traits(qn),
        })
    return {
        "language": language,
        "source": str(source),
        "functions": functions,
        "spines": _spines(model, cfg),
        "unresolved": len(model.unresolved),
        "traces": not at and _traces_dir(cfg) is not None,
        "architecture": cfg is not None and (cfg / "architecture.yaml").is_file(),
    }


@router.get("/api/projects/{project_id}/behaviour/esd")
def behaviour_esd(project_id: str, fn: str, traces: bool = False, at: str = "") -> dict[str, Any]:
    """The spine of one function: the IR and its drawing. `traces` lays the
    traces of `.cdec/traces/` over it. `at`: the spine in a snapshot."""
    from code_constraints.effects.esd import EsdError, build_esd
    from code_constraints.effects.esd_render import render_svg, render_text

    if at:
        doc = _past_doc(project_id, at, "spine", fn)
        return {"doc": doc, "svg": render_svg(doc), "text": render_text(doc), "observed": False}
    model, _source, _language, cfg = _model(project_id)
    try:
        doc = build_esd(model, fn)
    except EsdError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    observed = False
    tdir = _traces_dir(cfg) if traces else None
    if tdir is not None:
        from code_constraints.effects.traces import TraceFileError, trace_index

        try:
            idx = trace_index(model, [str(tdir)], tdir)
        except (TraceFileError, OSError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        enriched, _found = idx.enrich(fn)
        if enriched is not None and fn in idx.by_fn:
            doc, observed = enriched, True
    known = set(model.summaries)
    for s in doc["steps"]:
        callee = (s.get("callee") or {}).get("symbol")
        if callee:
            s["callee"]["known"] = callee in known
    return {"doc": doc, "svg": render_svg(doc), "text": render_text(doc),
            "observed": observed}


@router.get("/api/projects/{project_id}/behaviour/components")
def behaviour_components(project_id: str, scope: str = "all", at: str = "") -> dict[str, Any]:
    """The component view under a scope: the graph and its drawing. `at`: the
    view of a snapshot."""
    from code_constraints.effects.components import ScopeError, component_graph, render_svg
    from code_constraints.effects.contexts import load_contexts

    if at:
        doc = _past_doc(project_id, at, "components", scope)
        return {"doc": doc, "svg": render_svg(doc)}
    model, _source, _language, cfg = _model(project_id)
    cmap = load_contexts(cfg, model.env.project)
    try:
        doc = component_graph(model, cmap, scope).to_json()
    except ScopeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    traits = _function_traits(model)
    # The graph is cached on the model: give the page copies.
    doc = {**doc, "components": [
        {**c, "traits": traits(str((c.get("type") or {}).get("symbol") or c["id"]))}
        for c in doc["components"]
    ]}
    return {"doc": doc, "svg": render_svg(doc)}


@router.get("/api/projects/{project_id}/architecture")
def architecture_view(
    project_id: str, traces: bool = False, focus: str = "", at: str = ""
) -> dict[str, Any]:
    """The solution architecture of the repository, its findings against
    `.cdec/architecture.yaml` and the baseline, and its drawing. `at`: the
    architecture in a snapshot, with no findings: they are about today."""
    from code_constraints.effects.architecture import (
        ArchitectureFileError,
        baseline_path,
        compare,
        derive_architecture,
        load_baseline,
    )
    from code_constraints.effects.architecture.render import render_svg
    from code_constraints.web.app import _registry, _rules_yaml

    if at:
        doc = _past_doc(project_id, at, "architecture", "")
        return {"doc": doc, "svg": render_svg(doc), "declared": False, "traces": False,
                "findings": [], "focus": ""}
    info = _registry.project(project_id)
    rules = _rules_yaml(info)
    cfg = rules.parent if rules is not None else None
    spans = None
    tdir = _traces_dir(cfg) if traces else None
    if tdir is not None:
        from code_constraints.effects.traces import TraceFileError, expand, load_spans

        try:
            spans = load_spans(expand([str(tdir)], tdir))
        except (TraceFileError, OSError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        model, declared = derive_architecture(cfg, Path(info.path), spans=spans)
    except ArchitectureFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    doc = _with_evidence_traits(model.to_json(), model.models)
    findings = compare(model, declared, load_baseline(baseline_path(cfg)) if cfg else None)
    return {
        "doc": doc,
        "svg": render_svg(doc),
        "declared": declared.exists,
        "traces": _traces_dir(cfg) is not None,
        "findings": [{"category": f.category, "element": f.element, "detail": f.detail,
                      "message": f.message} for f in findings],
        "focus": _container_of(doc, cfg, Path(info.path), focus) if focus else "",
    }


# ------------------------------------------------------------------ traits


def _function_traits(model: Any):  # -> Callable[[str], list[dict[str, Any]]]
    """The traits of a class or function of a behaviour model, as the views
    draw them: from the model's project (code and rules.yaml), plus the code
    tags of a free function, which the project does not carry."""
    from code_constraints.core.traits import trait_lookup

    project = getattr(model.env, "project", None)
    lookup = trait_lookup(project) if project is not None else (lambda _qn: [])

    def traits(qn: str) -> list[dict[str, Any]]:
        out = lookup(qn)
        summary = model.summaries.get(qn)
        if summary is None or summary.facts.owner:
            return out
        have = {t["name"] for t in out}
        f = summary.facts
        for name, kwargs in sorted(f.tags.items()):
            if name in have:
                continue
            out.append({
                "name": name, "args": [str(a) for a in f.tag_args.get(name, [])],
                "kwargs": {str(k): str(v) for k, v in (kwargs or {}).items()},
                "origins": ["code"], "source": "code", "conflict": False,
            })
        return out

    return traits


def _with_evidence_traits(doc: dict[str, Any], models: dict[str, Any]) -> dict[str, Any]:
    """The architecture with the traits of the function behind each piece of
    evidence, so a relation shows the constraints of the code it comes from."""
    lookups = {cid: _function_traits(m) for cid, m in models.items()}
    for rel in doc["relations"]:
        rel["evidence"] = [
            {**e, "traits": lookups[e["container"]](e["esd"]) if e.get("container") in lookups else []}
            for e in rel["evidence"]
        ]
    return doc


# ------------------------------------------------------------------ watched spines


def _spines(model: Any, cfg: Path | None) -> list[dict[str, Any]]:
    """The `@spine` functions, their options, and the state of their lock:
    `recorded`, `changed`, `unrecorded`, or `unchecked` (no `spine-lock` rule)."""
    from code_constraints.effects.components import esd_cached
    from code_constraints.effects.spine import tagged

    rule = False
    ledger: dict[str, dict[str, Any]] = {}
    if cfg is not None:
        from code_constraints.core.rulesdoc import RULES_FILENAME, load_document
        from code_constraints.lint.rules.spine_lock import load_spine_locks

        try:
            rules = load_document(cfg / RULES_FILENAME).get("rules") or [] \
                if (cfg / RULES_FILENAME).is_file() else []
            rule = any(isinstance(r, dict) and r.get("type") == "spine-lock" for r in rules)
            ledger = load_spine_locks(cfg)
        except ValueError:
            pass
    out = []
    for qn, tag in tagged(model).items():
        f = model.summaries[qn].facts
        lock = ""
        if tag.locked or qn in ledger:
            from code_constraints.lint.rules.spine_lock import ledger_entry

            entry = ledger.get(qn)
            if not rule:
                lock = "unchecked"
            elif entry is None:
                lock = "unrecorded"
            else:
                now = ledger_entry(qn, esd_cached(model, qn))
                lock = "recorded" if now["digest"] == entry.get("digest") else "changed"
        out.append({"qn": qn, "name": tag.name, "owner": f.owner, "file": f.file, "line": f.line,
                    "allow": tag.allow, "forbid": tag.forbid, "locked": tag.locked, "lock": lock})
    return out


def _container_of(doc: dict[str, Any], cfg: Path | None, project: Path, file: str) -> str:
    """The container whose folder holds `file` (relative to the project, or
    absolute): the deepest one wins."""
    from code_constraints.effects.architecture.declared import load_declared, resolve_root

    root = resolve_root(load_declared(cfg), cfg, project) or project
    target = Path(file)
    if not target.is_absolute():
        target = project / target
    target = target.resolve()
    best, depth = "", -1
    for c in doc.get("containers") or []:
        path = c.get("path")
        if not path:
            continue
        folder = (root / str(path)).resolve()
        if target == folder or folder in target.parents:
            n = len(folder.parts)
            if n > depth:
                best, depth = str(c["id"]), n
    return best


# ------------------------------------------------------------------ the views of one model


def behaviour_views(project_id: str, ref: str) -> dict[str, Any]:
    """Which behaviour diagrams a model has, for the tree of the Diagrams page:
    the code of today draws all of them, a snapshot the ones that it recorded or
    that its commit gives, a design none. `note` says why some are not there."""
    from code_constraints.effects import EFFECT_LANGUAGES

    out: dict[str, Any] = {"spines": [], "functions": False, "components": False,
                           "architecture": False, "note": ""}
    if ref == "code":
        out["architecture"] = True
        try:
            model, _source, _language, cfg = _model(project_id)
        except HTTPException as exc:
            out["note"] = str(exc.detail)
            return out
        spines = [(s["qn"], s["name"]) for s in _spines(model, cfg)]
        out.update(functions=bool(model.functions()), components=True)
    elif ref.startswith("snapshot:"):
        past = _past(project_id, ref)
        recorded = past.recorded
        live = past.from_commit
        behaviour = live and past.language in EFFECT_LANGUAGES
        out.update(functions=behaviour, components=behaviour or "all" in recorded.get("components", {}),
                   architecture=live or "" in recorded.get("architecture", {}))
        spines = [(qn, "") for qn in recorded.get("spine", {})]
        if not live:
            out["note"] = ("This snapshot shows only the diagrams that it recorded: it had uncommitted "
                           "changes, or the codebase has other settings now.")
    else:
        out["note"] = "A model that is not code has no behaviour diagrams."
        return out
    out["spines"] = [{"target": qn, "title": name or ".".join(qn.split(".")[-2:])} for qn, name in spines]
    return out


# ------------------------------------------------------------------ versions and views


def _context(project_id: str) -> tuple[Any, Source, str, Path | None, Path, Path]:
    """The behaviour model, the source, the language, the rules folder, the
    project folder and the folder of the shared views."""
    from code_constraints.web.app import _cdec_dir, _registry

    info = _registry.project(project_id)
    model, source, language, cfg = _model(project_id)
    project = Path(info.path)
    return model, source, language, cfg, project, _cdec_dir(info)


def _now_doc(kind: str, target: str, model: Any, cfg: Path | None, project: Path) -> dict[str, Any] | None:
    from code_constraints.diagrams import DiagramError, build
    from code_constraints.effects.components import ScopeError

    try:
        return build(kind, target, model=model, cfg=cfg, project_root=project)
    except (DiagramError, ScopeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/projects/{project_id}/behaviour/compare")
def behaviour_compare(project_id: str, kind: str, against: str, target: str = "") -> dict[str, Any]:
    """One diagram now against an older version of it: `rev:<git ref>`,
    `snapshot:<id>`, `view:<file>`. Returns the older document and drawing,
    and what changed (`added`, `removed`, `changed` marks for the drawing)."""
    from code_constraints.diagrams import DiagramError, compare, render

    model, source, language, cfg, project, views_cfg = _context(project_id)
    now = _now_doc(kind, target, model, cfg, project)
    # Views live in the `.cdec/` folder the viewer writes to.
    where = views_cfg if against.startswith(("view:", "snapshot:")) else cfg
    try:
        result = compare(against, kind, target, now=now, cfg=where, source=source,
                         language=language, project_root=project)
    except DiagramError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # a revision that does not parse
        raise HTTPException(status_code=409, detail=f"{against}: {exc}") from exc
    old = result["old"]
    return {"against": against, "label": result["label"], "diff": result["diff"],
            "old": {"doc": old, "svg": render(kind, old)} if old is not None else None}


@router.get("/api/projects/{project_id}/behaviour/versions")
def behaviour_versions(project_id: str) -> dict[str, Any]:
    """What a diagram can be compared with: the snapshots that recorded
    diagrams, the views that hold some, and recent commits."""
    from code_constraints import snapshots
    from code_constraints.diagrams import all_views, snapshot_path, summarize_view
    from code_constraints.web.app import _cdec_dir, _registry

    info = _registry.project(project_id)
    cfg = _cdec_dir(info)
    snaps = [{"id": s.id, "name": s.name, "created": s.created, "commit": s.commit,
              "diagrams": snapshot_path(cfg, s.id).is_file()}
             for s in snapshots.listing(cfg)]
    views = [summarize_view(f, v, cfg) for f, v in all_views(cfg)]
    commits: list[dict[str, str]] = []
    with contextlib.suppress(Exception):  # no repository, no commits
        from code_constraints.diagrams import _repo

        repo = _repo(Path(info.path))
        for c in repo.iter_commits(max_count=15):
            commits.append({"ref": c.hexsha[:12], "summary": str(c.summary)[:80],
                            "date": c.committed_datetime.isoformat()[:10]})
    return {"snapshots": snaps, "views": views, "commits": commits}


@router.get("/api/projects/{project_id}/views/{filename}/diagrams")
def view_diagrams(project_id: str, filename: str) -> dict[str, Any]:
    """A shared view's behaviour diagrams, without the recorded documents."""
    from code_constraints.diagrams import DiagramError, load_view, summarize_view
    from code_constraints.web.app import _cdec_dir, _registry

    cfg = _cdec_dir(_registry.project(project_id))
    try:
        return summarize_view(filename, load_view(cfg, filename), cfg)
    except DiagramError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class DiagramRef(BaseModel):
    kind: str
    target: str = ""
    title: str = ""
    # The name of the view, when it does not exist yet.
    name: str = ""


@router.post("/api/projects/{project_id}/views/{filename}/diagrams")
def view_add_diagram(project_id: str, filename: str, body: DiagramRef, request: Request) -> dict[str, Any]:
    """Add a diagram to a shared view (created when missing). The view names
    the snapshot of the code of now, which keeps the diagram. Adding it again
    records it again."""
    from code_constraints.diagrams import (
        DiagramError,
        add_to_view,
        safe_view_filename,
        summarize_view,
    )
    from code_constraints.web.app import _require_local

    _require_local(request)
    if not safe_view_filename(filename):
        raise HTTPException(status_code=400, detail=f"invalid view file name: {filename!r}")
    model, _source, _language, cfg, project, views_cfg = _context(project_id)
    doc = _now_doc(body.kind, body.target, model, cfg, project)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"no {body.kind} {body.target!r} in the code")
    visible = _classes_of(body.kind, doc, model)
    snapshot_id = _keep(project_id, views_cfg, {body.kind: {body.target: doc}})
    try:
        view = add_to_view(views_cfg, filename, body.kind, body.target, snapshot_id=snapshot_id,
                           title=body.title, name=body.name, visible=visible)
    except DiagramError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return summarize_view(filename, view, views_cfg)


@router.delete("/api/projects/{project_id}/views/{filename}/diagrams")
def view_remove_diagram(project_id: str, filename: str, kind: str, request: Request,
                        target: str = "") -> dict[str, Any]:
    from code_constraints.diagrams import DiagramError, remove_from_view, summarize_view
    from code_constraints.web.app import _cdec_dir, _registry, _require_local

    _require_local(request)
    cfg = _cdec_dir(_registry.project(project_id))
    try:
        return summarize_view(filename, remove_from_view(cfg, filename, kind, target), cfg)
    except DiagramError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/projects/{project_id}/views/{filename}/record")
def view_record(project_id: str, filename: str, request: Request) -> dict[str, Any]:
    """Record every diagram of a view again, as the code is now."""
    from code_constraints.diagrams import DiagramError, add_to_view, load_view, summarize_view
    from code_constraints.web.app import _require_local

    _require_local(request)
    model, _source, _language, cfg, project, views_cfg = _context(project_id)
    try:
        view = load_view(views_cfg, filename)
    except DiagramError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    pairs = [(str(d.get("kind")), str(d.get("target") or "")) for d in view.get("diagrams") or []]
    shown: dict[str, dict[str, Any]] = {}
    for kind, target in pairs:
        doc = _now_doc(kind, target, model, cfg, project)
        if doc is not None:  # a target that is gone: the snapshot has no diagram of it
            shown.setdefault(kind, {})[target] = doc
    snapshot_id = _keep(project_id, views_cfg, shown)
    for kind, target in pairs:
        view = add_to_view(views_cfg, filename, kind, target, snapshot_id=snapshot_id)
    return summarize_view(filename, view, views_cfg)


def _keep(project_id: str, cfg: Path, shown: dict[str, dict[str, Any]]) -> str:
    """The snapshot of the code of now that has the diagrams `shown`: one that
    is there, else a new one (`snapshots.keep`, as for a saved walkthrough)."""
    from code_constraints import timeline
    from code_constraints.web.app import _parse, _registry, _scope_dir, _timeline_call

    info = _registry.project(project_id)
    model = _parse(info.lang, _scope_dir(info, "snapshots"))
    snap = _timeline_call(lambda: timeline.keep_snapshot(cfg, model, shown, current=True))
    return str(snap.id)


def _classes_of(kind: str, doc: dict[str, Any], model: Any) -> list[str]:
    """The classes a diagram is about, for the class diagram of its view."""
    project = getattr(model.env, "project", None)
    classes = {c.qualified_name for c in project.iter_classes()} if project is not None else set()
    out: set[str] = set()
    if kind == "spine":
        owner = ((doc.get("focal") or {}).get("owner") or {}).get("symbol")
        if owner:
            out.add(owner)
        for lane in doc.get("lanes") or []:
            sym = (lane.get("type") or {}).get("symbol")
            if sym:
                out.add(sym)
    elif kind == "components":
        out |= {(c.get("type") or {}).get("symbol") or c["id"] for c in doc.get("components") or []
                if c.get("kind") in ("owner", "object", "service")}
    return sorted(c for c in out if not classes or c in classes)


__all__ = ["router"]
