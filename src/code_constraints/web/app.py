"""FastAPI backend for the code-constraints web viewer.

Endpoints are intentionally thin orchestrators over `code_constraints.core` + parsers. All
expensive artifacts (parsed XMIs) live on disk under `.cdec_cache/<project_id>/` so the
UI can reload freely. Every diagram is a JSON graph the client lays out; the server
renders no images. No auth — local use only.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from git import Commit, GitCommandError, InvalidGitRepositoryError, Repo
from git.exc import ODBError
from lxml import etree
from pydantic import BaseModel

from code_constraints import proposals, snapshots
from code_constraints import timeline as timeline_ops
from code_constraints.core import codebases
from code_constraints.core.codebases import project_root
from code_constraints.core.diff import diff_projects
from code_constraints.core.editor_io import project_from_json, project_to_json
from code_constraints.core.graph_model import (
    build_activity_change_list,
    build_activity_graph,
    build_change_list,
    build_class_graph,
    build_package_graph,
    build_sequence_change_list,
    build_sequence_graph,
)
from code_constraints.core.model import SUPPORTED_LANGUAGES

if TYPE_CHECKING:
    from starlette.datastructures import Headers
    from starlette.types import Scope

    from code_constraints.core.model import Project
from code_constraints.core.provenance import (
    as_design,
    revision_info,
    stamp_snapshot,
    start_design,
    summary,
)
from code_constraints.core.sources import Source, SourceTree
from code_constraints.core.xmi_reader import read_project
from code_constraints.core.xmi_writer import build_tree as build_xmi_tree
from code_constraints.core.xmi_writer import write_project
from code_constraints.lint.config import (
    REFERENCE_FILENAME,
    RULES_FILENAME,
    SCOPE_STEPS,
    ConfigError,
    find_config_dir,
    load_project_config,
)
from code_constraints.timeline import LOCK_RULE_ID  # noqa: F401 - the tests import it here
from code_constraints.web import build, desktop, lifetime, workspace

CACHE_ROOT = Path(".cdec_cache").resolve()

app = FastAPI(title="code-constraints", docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- models ----------

class ProjectRegistration(BaseModel):
    path: str
    lang: str  # one of SUPPORTED_LANGUAGES
    #: The codebase of the project at `path` (`core.codebases`). Empty: the
    #: only one, or the only one in `lang`.
    codebase: str = ""


class DiffRequest(BaseModel):
    old_ref: str
    new_ref: str
    subpath: str = ""


class ProjectInfo(BaseModel):
    id: str
    path: str
    lang: str
    # With a name, `path` is the folder that holds `.cdec/`.
    codebase: str = ""


class XmiInfo(BaseModel):
    id: str
    project_id: str


class ProposalInfo(BaseModel):
    """Latest architecture proposal pushed for a project.

    `seq` increments on every push so an open browser tab can poll
    `GET /api/projects/{id}/proposal` and hot-swap the diagram when it grows.
    """
    id: str  # xmi id of the annotated (proposal vs. baseline) diff
    project_id: str
    seq: int
    focus: list[str] = []


class DiagramListing(BaseModel):
    # What the model is (`ModelInfo` as a dict), and the line for a person.
    info: dict[str, Any] | None = None
    summary: str = ""
    # The line of the model that a design starts from. Empty for a snapshot.
    based_on: str = ""
    classes: bool
    packages: bool
    activities: list[str]
    sequences: list[str]


class GitInfo(BaseModel):
    """Git-tracking metadata about a project's path.

    `is_git=False` (with everything else None) means the path is not inside a
    git repo — the homepage hides the quick-diff card in that case.

    `repo_root` is the absolute path of the git working tree root and
    `subpath` is the project path expressed relative to it. If the project
    path IS the repo root, `subpath` is the empty string. Used by the
    quick-diff flow so the diff is scoped to just the registered project
    rather than the whole repo.
    """
    is_git: bool
    branch: str | None = None
    head_sha: str | None = None
    head_short: str | None = None
    head_subject: str | None = None
    parent_sha: str | None = None
    parent_short: str | None = None
    parent_subject: str | None = None
    is_dirty: bool | None = None
    repo_root: str | None = None
    subpath: str | None = None


# ---------- registry (in-memory; backed by per-project cache dirs on disk) ----------

class _Registry:
    def __init__(self) -> None:
        self._projects: dict[str, ProjectInfo] = {}
        self._xmis: dict[str, XmiInfo] = {}
        self._proposals: dict[str, ProposalInfo] = {}

    def register(self, info: ProjectInfo) -> None:
        self._projects[info.id] = info

    def project(self, project_id: str) -> ProjectInfo:
        if project_id not in self._projects:
            raise HTTPException(status_code=404, detail=f"unknown project {project_id}")
        return self._projects[project_id]

    def register_xmi(self, info: XmiInfo) -> None:
        self._xmis[info.id] = info

    def xmi(self, xmi_id: str) -> XmiInfo:
        if xmi_id not in self._xmis:
            raise HTTPException(status_code=404, detail=f"unknown xmi {xmi_id}")
        return self._xmis[xmi_id]

    def record_proposal(
        self, project_id: str, xmi_id: str, focus: list[str]
    ) -> ProposalInfo:
        prev = self._proposals.get(project_id)
        info = ProposalInfo(
            id=xmi_id,
            project_id=project_id,
            seq=(prev.seq + 1) if prev else 1,
            focus=focus,
        )
        self._proposals[project_id] = info
        return info

    def proposal(self, project_id: str) -> ProposalInfo | None:
        return self._proposals.get(project_id)


_registry = _Registry()


def _project_cache(project_id: str) -> Path:
    p = CACHE_ROOT / project_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def _xmi_path(xmi_id: str) -> Path:
    info = _registry.xmi(xmi_id)
    return _project_cache(info.project_id) / f"{xmi_id}.xmi"


_SUPPORTED_LANGS = SUPPORTED_LANGUAGES


def _parse(lang: str, path: Source) -> Project:
    """The model of a source tree. Not stamped: a check run is not a document.
    `_snapshot` is the parse that a page shows or keeps."""
    from code_constraints.lint.pipeline import PipelineError, parse_source

    try:
        return parse_source(path, lang)
    except PipelineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _snapshot(lang: str, path: Source) -> Project:
    return stamp_snapshot(_parse(lang, path))


def _scope_dir(info: ProjectInfo, step: str) -> Source:
    """The folders that one step reads for this project.

    The project root and every folder above the source tree follow `source:`
    and `scopes:` in rules.yaml. A folder inside the tree, or another folder,
    is the choice of the person who opened it, and it stays.
    """
    opened = Path(info.path)
    rules_file = _rules_yaml(info)
    if rules_file is None:
        return opened.resolve()
    try:
        cfg = load_project_config(rules_file.parent)
    except ConfigError:
        return opened  # The project page names the fault.
    here = opened.resolve()
    if (
        info.codebase
        or here == project_root(rules_file.parent).resolve()
        or here in cfg.source.folders
        or all(f.is_relative_to(here) for f in cfg.source.folders)
    ):
        return cfg.source_for(step)
    return opened


# ---------- endpoints ----------

@app.post("/api/projects", response_model=ProjectInfo)
def register_project(body: ProjectRegistration) -> ProjectInfo:
    p = Path(body.path).expanduser().resolve()
    if not p.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {p}")
    if body.lang not in _SUPPORTED_LANGS:
        raise HTTPException(status_code=400, detail=f"unsupported language: {body.lang}")
    name, lang = _codebase_of(p, body)
    # The name is a part of the id only when there is one, so the saved views of
    # a project with no `project.yaml` stay.
    seed = f"{p}|{lang}|{name}" if name else f"{p}|{lang}"
    project_id = hashlib.sha1(seed.encode()).hexdigest()[:12]
    info = ProjectInfo(id=project_id, path=str(p), lang=lang, codebase=name)
    _registry.register(info)
    return info


def _codebase_of(path: Path, body: ProjectRegistration) -> tuple[str, str]:
    """(name, language) of the codebase that a registration is about."""
    cdec_dir = path / ".cdec"
    if not codebases.master_file(cdec_dir).is_file():
        return "", body.lang
    found = _journey_call(lambda: codebases.listing(cdec_dir))
    langs: dict[str, str] = {}
    for codebase in found:
        try:
            langs[codebase.name] = load_project_config(codebase.config_dir).language
        except ConfigError:
            langs[codebase.name] = body.lang  # The project page names the fault.
    if body.codebase and body.codebase not in langs:
        raise HTTPException(status_code=404, detail=f"no codebase {body.codebase!r} in {path}")
    same = [n for n, lang in langs.items() if lang == body.lang]
    name = body.codebase or (same[0] if len(same) == 1 else next(iter(langs)) if len(langs) == 1 else "")
    return (name, langs[name]) if name else ("", body.lang)


class ViewerInfo(BaseModel):
    pid: int
    # True: the code on the disk is newer than the code that this process runs.
    outdated: bool
    # True: an agent started it, and it ends when the user sends the answers of a review.
    closes_after_send: bool


@app.get("/api/viewer", response_model=ViewerInfo)
def viewer_info() -> ViewerInfo:
    return ViewerInfo(
        pid=os.getpid(), outdated=build.outdated(), closes_after_send=lifetime.closes_after_send()
    )


@app.get("/api/projects", response_model=list[ProjectInfo])
def list_projects() -> list[ProjectInfo]:
    return list(_registry._projects.values())


# ---------- workspace: recent paths and auto-saved views (.cdec_cache) ----------

# The home page detects while the user types, so the walk has a file budget.
_DETECT_MAX_FILES = 20_000


class DetectedLanguage(BaseModel):
    lang: str | None = None
    is_dir: bool


class WorkspaceViewMeta(BaseModel):
    id: str
    name: str
    created: float
    last_used: float


class WorkspaceView(WorkspaceViewMeta):
    """`state` is the canvas state. Only the frontend reads it."""

    state: dict[str, Any] | None = None


class WorkspaceViewUpdate(BaseModel):
    name: str | None = None
    state: dict[str, Any] | None = None


class RecentPath(BaseModel):
    id: str
    path: str
    lang: str
    codebase: str = ""
    last_used: float
    exists: bool
    views: list[WorkspaceViewMeta]


def _workspace_call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run a store call. A request the store refuses is a client error."""
    try:
        return fn(CACHE_ROOT, *args, **kwargs)
    except workspace.WorkspaceError as exc:
        status = 404 if str(exc).startswith("unknown view") else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


def _touch_recent(info: ProjectInfo) -> None:
    workspace.touch_recent(CACHE_ROOT, info.id, info.path, info.lang, info.codebase)


@app.get("/api/detect-language", response_model=DetectedLanguage)
def detect_project_language(path: str) -> DetectedLanguage:
    """Suggest the language of the source tree at `path` for the home page.
    A path that is not a directory is not an error: the user is still typing."""
    from code_constraints.cli.detect import detect_language

    p = Path(path).expanduser()
    if not path.strip() or not p.is_dir():
        return DetectedLanguage(lang=None, is_dir=False)
    # A project root says its language. The files there can be another language.
    try:
        first = codebases.listing(p / ".cdec")[:1]
        for codebase in first:
            return DetectedLanguage(
                lang=load_project_config(codebase.config_dir).language, is_dir=True
            )
    except (ConfigError, codebases.CodebaseError):
        pass
    return DetectedLanguage(lang=detect_language(p, max_files=_DETECT_MAX_FILES), is_dir=True)


@app.get("/api/workspace", response_model=list[RecentPath])
def workspace_recent() -> list[RecentPath]:
    """Recently opened paths with their views, both most recently used first."""
    return [
        RecentPath(
            id=e["id"],
            path=e["path"],
            lang=e["lang"],
            codebase=str(e.get("codebase") or ""),
            last_used=e.get("last_used", 0),
            exists=Path(e["path"]).is_dir(),
            views=[WorkspaceViewMeta(**v) for v in workspace.list_views(CACHE_ROOT, e["id"])],
        )
        for e in workspace.list_recent(CACHE_ROOT)
    ]


@app.post("/api/workspace/recent/{project_id}", status_code=204)
def workspace_touch_recent(project_id: str) -> Response:
    """Mark a registered path as used now (a diff does not open a view)."""
    _touch_recent(_registry.project(project_id))
    return Response(status_code=204)


@app.delete("/api/workspace/recent/{project_id}", status_code=204)
def workspace_forget_recent(project_id: str) -> Response:
    workspace.forget_recent(CACHE_ROOT, project_id)
    return Response(status_code=204)


@app.get("/api/projects/{project_id}/workspace/views", response_model=list[WorkspaceViewMeta])
def workspace_list_views(project_id: str) -> list[WorkspaceViewMeta]:
    info = _registry.project(project_id)
    return [WorkspaceViewMeta(**v) for v in workspace.list_views(CACHE_ROOT, info.id)]


@app.post("/api/projects/{project_id}/workspace/views", response_model=WorkspaceView)
def workspace_create_view(project_id: str, body: WorkspaceViewUpdate | None = None) -> WorkspaceView:
    """Create a view. Without a name it is the next `Untitled N`."""
    info = _registry.project(project_id)
    view = _workspace_call(workspace.create_view, info.id, body.name if body else None)
    _touch_recent(info)
    return WorkspaceView(**view)


@app.post("/api/projects/{project_id}/workspace/views/{view_id}/open", response_model=WorkspaceView)
def workspace_open_view(project_id: str, view_id: str) -> WorkspaceView:
    """Return a view with its state and mark it, and its path, as used now."""
    info = _registry.project(project_id)
    view = _workspace_call(workspace.update_view, info.id, view_id)
    _touch_recent(info)
    return WorkspaceView(**view)


@app.put("/api/projects/{project_id}/workspace/views/{view_id}", response_model=WorkspaceViewMeta)
def workspace_update_view(project_id: str, view_id: str, body: WorkspaceViewUpdate) -> WorkspaceViewMeta:
    """Rename a view and/or replace its state. The viewer calls this by itself
    while the user works."""
    info = _registry.project(project_id)
    view = _workspace_call(workspace.update_view, info.id, view_id, name=body.name, state=body.state)
    return WorkspaceViewMeta(**view)


@app.delete("/api/projects/{project_id}/workspace/views/{view_id}", status_code=204)
def workspace_delete_view(project_id: str, view_id: str) -> Response:
    info = _registry.project(project_id)
    _workspace_call(workspace.delete_view, info.id, view_id)
    return Response(status_code=204)


class LayerDependencies(BaseModel):
    """The `layer-dependencies` allow-matrix declared in the project's
    `.cdec/rules.yaml` (layer -> layers it may reference). Empty + source=None
    when no such rule (or no `.cdec/`) is found."""

    allow: dict[str, list[str]]
    source: str | None = None


class ViewListing(BaseModel):
    name: str
    filename: str
    # How many behaviour diagrams the view keeps (spines, components, architecture).
    diagrams: int = 0


_SAFE_VIEW_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,57}\.json$")


def _safe_view_filename(filename: str) -> bool:
    """Return True only for safe, single-component filenames (no path traversal)."""
    return (
        bool(_SAFE_VIEW_RE.match(filename))
        and "/" not in filename
        and "\\" not in filename
    )


def _cdec_dir(info: ProjectInfo) -> Path:
    """The folder that holds the rules.yaml of an open project: the folder of its
    codebase, or the `.cdec/` found from its path up to the first .git boundary.
    If none is found, the default is `<path>/.cdec` (created on first write).
    Raises 400 when the project is not a real directory (a synthetic diff project).
    """
    root = Path(info.path)
    if not root.is_dir():
        raise HTTPException(status_code=400, detail="project has no filesystem path")
    if info.codebase:
        return cast(Path, _journey_call(lambda: codebases.resolve(root / ".cdec", info.codebase)))
    return find_config_dir(root)


def _rules_yaml(info: ProjectInfo) -> Path | None:
    """The rules.yaml of an open project, or None."""
    from code_constraints.backend import find_rules_file

    if not Path(info.path).is_dir():
        return None
    if not info.codebase:
        return find_rules_file(Path(info.path))
    path = _cdec_dir(info) / RULES_FILENAME
    return path if path.is_file() else None


@app.get("/api/projects/{project_id}/layers", response_model=LayerDependencies)
def layer_dependencies(project_id: str) -> LayerDependencies:
    """Expose the layer-dependency allow-matrix from the project's rules.yaml so
    the class diagram can show it when a `@layer` badge is clicked."""
    info = _registry.project(project_id)
    rules_path = _rules_yaml(info)
    if rules_path is None:
        return LayerDependencies(allow={}, source=None)
    data = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
    allow: dict[str, list[str]] = {}
    for entry in data.get("rules") or []:
        if isinstance(entry, dict) and entry.get("type") == "layer-dependencies":
            for key, vals in (entry.get("allow") or {}).items():
                allow[str(key)] = [str(v) for v in (vals or [])]
    return LayerDependencies(allow=allow, source=str(rules_path))


@app.get("/api/projects/{project_id}/views", response_model=list[ViewListing])
def list_views(project_id: str) -> list[ViewListing]:
    """List view files saved to the project's .cdec/views/ directory."""
    info = _registry.project(project_id)
    cdec_dir = _cdec_dir(info)
    views_dir = cdec_dir / "views"
    if not views_dir.is_dir():
        return []
    results: list[ViewListing] = []
    for f in sorted(views_dir.glob("*.json")):
        diagrams = 0
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            name = data.get("name") or f.stem
            if isinstance(data.get("diagrams"), list):
                diagrams = len(data["diagrams"])
        except (OSError, ValueError, AttributeError):  # unreadable, not JSON, not an object
            name = f.stem
        results.append(ViewListing(name=name, filename=f.name, diagrams=diagrams))
    return results


@app.get("/api/projects/{project_id}/views/{filename}")
def get_view(project_id: str, filename: str) -> dict[str, Any]:
    """Return the raw JSON of a named view file."""
    if not _safe_view_filename(filename):
        raise HTTPException(status_code=400, detail=f"invalid filename: {filename!r}")
    info = _registry.project(project_id)
    cdec_dir = _cdec_dir(info)
    path = cdec_dir / "views" / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"view not found: {filename!r}")
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


@app.put("/api/projects/{project_id}/views/{filename}", status_code=204)
async def save_view(project_id: str, filename: str, request: Request) -> Response:
    """Write a view JSON to the project's .cdec/views/ directory."""
    if not _safe_view_filename(filename):
        raise HTTPException(status_code=400, detail=f"invalid filename: {filename!r}")
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    if body.get("schema") != "code-constraints/view@2":
        raise HTTPException(
            status_code=400,
            detail=(
                f"unrecognised schema {body.get('schema')!r}; "
                "expected 'code-constraints/view@2'"
            ),
        )
    if not isinstance(body.get("visible"), list):
        raise HTTPException(status_code=400, detail="'visible' must be a list")
    info = _registry.project(project_id)
    cdec_dir = _cdec_dir(info)
    views_dir = cdec_dir / "views"
    views_dir.mkdir(parents=True, exist_ok=True)
    # The class diagram saves its classes only: the behaviour diagrams a view
    # keeps (and the copies they recorded) stay unless the body names its own.
    if "diagrams" not in body and (views_dir / filename).is_file():
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = json.loads((views_dir / filename).read_text(encoding="utf-8")).get("diagrams")
            if isinstance(kept, list) and kept:
                body["diagrams"] = kept
    (views_dir / filename).write_text(
        json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return Response(status_code=204)


@app.delete("/api/projects/{project_id}/views/{filename}", status_code=204)
def delete_view(project_id: str, filename: str) -> Response:
    """Delete a view file from the project's .cdec/views/ directory."""
    if not _safe_view_filename(filename):
        raise HTTPException(status_code=400, detail=f"invalid filename: {filename!r}")
    info = _registry.project(project_id)
    cdec_dir = _cdec_dir(info)
    path = cdec_dir / "views" / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"view not found: {filename!r}")
    path.unlink()
    return Response(status_code=204)


class ReferenceResult(BaseModel):
    path: str


@app.put("/api/projects/{project_id}/reference", response_model=ReferenceResult)
async def set_reference(
    project_id: str,
    request: Request,
    kind: str = "goal",
    title: str = "",
    note: str = "",
) -> ReferenceResult:
    """Write raw XMI bytes (the current/edited diagram) to the project's
    `.cdec/reference.xmi`, after validating they parse as a Project. Used by the
    'Set as reference' button to seed or update the architecture baseline.

    A configured project also records the model in its history: as a `goal`
    (a target the code must reach) or as a `checkpoint` (the code as it is).
    """
    if kind not in ("goal", "checkpoint"):
        raise HTTPException(status_code=400, detail="kind must be goal or checkpoint")
    info = _registry.project(project_id)
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="empty request body")
    # Validate the bytes parse as a real Project before overwriting the baseline.
    with tempfile.NamedTemporaryFile(suffix=".xmi", delete=False) as tmp:
        tmp.write(body)
        tmp_path = Path(tmp.name)
    try:
        model = read_project(tmp_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"not a valid XMI: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    # A comparison holds the classes of two models, the removed ones included.
    if any(c.status.value != "unchanged" for c in model.iter_classes()):
        raise HTTPException(
            status_code=400,
            detail="this diagram is a comparison of two models. Show one model with "
            "nothing to compare, then set it as the reference.",
        )
    return ReferenceResult(path=str(_write_reference(info, model, kind, title, note)))


def _write_reference(info: ProjectInfo, model: Any, kind: str, title: str, note: str) -> Path:
    """Make `model` the reference. A configured project records it in the history."""
    return timeline_ops.write_reference(
        _cdec_dir(info), model, kind, title, note, _scope_dir(info, "proposals")
    )


def _timeline_call(fn: Callable[[], Any]) -> Any:
    """Run an edit of `timeline.py`, with its errors as HTTP errors."""
    try:
        return fn()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
    except timeline_ops.Refused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/proposal", response_model=ProposalInfo)
async def push_proposal(
    project_id: str,
    request: Request,
    against: str = "source",
    focus: str = "",
) -> ProposalInfo:
    """Push a proposed target architecture (editor-JSON model) for review.

    Diffs the proposal (NEW side) against a baseline (OLD side) and registers
    the annotated result, so the viewer shows green = "the code still needs to
    grow this", red = "the proposal drops this" — the same orientation as
    `cdec reference show`. `against` picks the baseline:

    - `source` (default): the project's current parsed source tree
    - `reference`: the project's `.cdec/reference.xmi`
    - `none`: no diff; the proposal renders standalone

    Every push bumps a sequence number; an open viewer polls
    `GET /api/projects/{id}/proposal` and refreshes in place, which is what
    makes the agent → human review loop fluent (no new tabs per iteration).
    `focus` is an optional comma-separated list of qualified class names the
    viewer should pre-filter to.
    """
    info = _registry.project(project_id)
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="payload must be a JSON object")
    try:
        proposal_proj = project_from_json(data)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"could not build Project: {exc}"
        ) from exc

    if against == "source":
        source_dir = _scope_dir(info, "proposals")
        if not SourceTree.of(source_dir).root.is_dir():
            raise HTTPException(
                status_code=400,
                detail=f"project path is not a directory: {info.path} "
                "(use against=none for synthetic projects)",
            )
        baseline = _snapshot(info.lang, source_dir)
    elif against == "reference":
        ref_path = _cdec_dir(info) / REFERENCE_FILENAME
        if not ref_path.is_file():
            raise HTTPException(status_code=400, detail=f"no reference XMI at {ref_path}")
        baseline = read_project(ref_path)
    elif against == "none":
        baseline = None
    else:
        raise HTTPException(
            status_code=400, detail=f"against must be source|reference|none, got {against!r}"
        )

    # A proposal is a design. `cdec propose` without a server does the same.
    proposal_proj.info = as_design(
        proposal_proj.info, base=baseline.info if baseline is not None else None
    )
    if baseline is not None:
        try:
            annotated = diff_projects(baseline, proposal_proj)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        annotated = proposal_proj

    xmi_id = uuid.uuid4().hex[:12]
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    _registry.register_xmi(XmiInfo(id=xmi_id, project_id=project_id))
    focus_list = [f.strip() for f in focus.split(",") if f.strip()]
    return _registry.record_proposal(project_id, xmi_id, focus_list)


@app.get("/api/projects/{project_id}/proposal", response_model=ProposalInfo)
def latest_proposal(project_id: str) -> ProposalInfo:
    """Latest proposal pushed for this project (404 if none yet). Viewers poll
    this and hot-swap the diagram when `seq` changes."""
    _registry.project(project_id)
    lifetime.used(project_id)
    info = _registry.proposal(project_id)
    if info is None:
        raise HTTPException(status_code=404, detail="no proposal pushed yet")
    return info


@app.get("/api/projects/{project_id}/reference-model")
def reference_model(project_id: str) -> dict[str, Any]:
    """The project's `.cdec/reference.xmi` as editor-JSON. Used by the editor's
    "Compare vs reference" mode to load a baseline without a file upload."""
    info = _registry.project(project_id)
    ref_path = _cdec_dir(info) / REFERENCE_FILENAME
    if not ref_path.is_file():
        raise HTTPException(status_code=404, detail=f"no reference XMI at {ref_path}")
    try:
        proj = read_project(ref_path)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"could not parse reference XMI: {exc}"
        ) from exc
    return project_to_json(proj)


@app.post("/api/projects/{project_id}/parse", response_model=XmiInfo)
def parse_project_endpoint(project_id: str) -> XmiInfo:
    info = _registry.project(project_id)
    proj = _snapshot(info.lang, _scope_dir(info, "diagrams"))
    xmi_id = uuid.uuid4().hex[:12]
    write_project(proj, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


def _commit_subject(commit: Commit | None) -> str | None:
    """First line of a commit message, or None when the object is unavailable.

    A shallow clone knows HEAD's parent *hash* but does not have its object —
    `git clone --depth 1`, and every default `actions/checkout`, produce one.
    Reading `.message` triggers a lazy load that raises there, so the whole
    endpoint used to 500. The hash is still worth reporting, so only the
    subject degrades to None.
    """
    if commit is None:
        return None
    try:
        message = commit.message
    except (ValueError, ODBError):
        return None
    if isinstance(message, bytes):  # GitPython keeps a message it cannot decode as bytes
        message = message.decode("utf-8", "replace")
    return message.splitlines()[0] if message else None


@app.get("/api/projects/{project_id}/git-info", response_model=GitInfo)
def git_info(project_id: str) -> GitInfo:
    """Summary of the project path's git state.

    Returns `is_git=False` if the path isn't inside a git repo — the homepage
    quick-diff card uses this to decide whether to offer "diff vs previous
    commit". Otherwise returns HEAD + parent metadata for the quick-diff and
    a `is_dirty` flag so the UI can warn the user that uncommitted changes
    won't appear in the diff.
    """
    info = _registry.project(project_id)
    try:
        repo = Repo(info.path, search_parent_directories=True)
    except InvalidGitRepositoryError:
        return GitInfo(is_git=False)

    branch: str | None = None
    try:
        branch = repo.active_branch.name
    except TypeError:
        # Detached HEAD — not on a branch.
        branch = None

    try:
        head = repo.head.commit
    except ValueError:  # `git init` with no commit yet: HEAD names no object.
        return GitInfo(is_git=True, branch=branch)
    parent = head.parents[0] if head.parents else None
    repo_root = Path(repo.working_tree_dir).resolve() if repo.working_tree_dir else None
    project_path = Path(info.path).resolve()
    subpath = ""
    if repo_root is not None:
        try:
            rel = project_path.relative_to(repo_root)
            subpath = "" if str(rel) == "." else rel.as_posix()
        except ValueError:
            subpath = ""
    return GitInfo(
        is_git=True,
        branch=branch,
        head_sha=head.hexsha,
        head_short=head.hexsha[:10],
        head_subject=_commit_subject(head) or "",
        parent_sha=parent.hexsha if parent else None,
        parent_short=parent.hexsha[:10] if parent else None,
        parent_subject=_commit_subject(parent),
        is_dirty=repo.is_dirty(untracked_files=False),
        repo_root=str(repo_root) if repo_root else None,
        subpath=subpath,
    )


@app.get("/api/projects/{project_id}/refs", response_model=list[str])
def list_refs(project_id: str) -> list[str]:
    info = _registry.project(project_id)
    try:
        repo = Repo(info.path, search_parent_directories=True)
    except InvalidGitRepositoryError as exc:
        raise HTTPException(status_code=400, detail=f"not a git repo: {info.path}") from exc
    refs: list[str] = []
    refs.extend(b.name for b in repo.branches)
    refs.extend(t.name for t in repo.tags)
    # also the last 10 commit hashes for convenience
    try:
        refs.extend(c.hexsha[:10] for c in list(repo.iter_commits(max_count=10)))
    except (GitCommandError, ValueError):  # ValueError: no commit yet.
        pass
    # dedupe preserving order
    seen: set[str] = set()
    out: list[str] = []
    for r in refs:
        if r not in seen:
            out.append(r)
            seen.add(r)
    return out


@app.post("/api/projects/{project_id}/diff", response_model=XmiInfo)
def diff_endpoint(project_id: str, body: DiffRequest) -> XmiInfo:
    """Diff two git refs and write an annotated XMI.

    Handles the common quick-diff case where the project sits in a subpath
    that didn't exist on one side of the diff (e.g. a newly-added directory):
    the missing side is treated as an empty Project of the same language,
    so the result shows everything as ADDED rather than 500-ing.
    """
    info = _registry.project(project_id)
    repo = Repo(info.path, search_parent_directories=True)
    with tempfile.TemporaryDirectory(prefix="cdec-diff-") as tmp:
        old_dir = _checkout(repo, body.old_ref, Path(tmp) / "old")
        new_dir = _checkout(repo, body.new_ref, Path(tmp) / "new")
        old_t = old_dir / body.subpath if body.subpath else old_dir
        new_t = new_dir / body.subpath if body.subpath else new_dir
        old_proj = _parse_or_empty(info.lang, old_t)
        new_proj = _parse_or_empty(info.lang, new_t)
        new_proj.info = revision_info(repo, body.new_ref, body.subpath)
        annotated = diff_projects(old_proj, new_proj)
        xmi_id = uuid.uuid4().hex[:12]
        write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


@app.post("/api/projects/diff-vs-xmi", response_model=XmiInfo)
async def diff_source_vs_xmi(
    reference_xmi: UploadFile = File(...),
    path: str = Form(...),
    lang: str = Form(...),
) -> XmiInfo:
    """Parse a source tree and diff it against an uploaded reference XMI.

    Treats the uploaded XMI as the OLD side and the live source as the NEW
    side. The reference XMI's `source_language` must match `lang`. Useful
    when you've checkpointed an earlier model snapshot and want to see how
    the current code has evolved against it.
    """
    if lang not in _SUPPORTED_LANGS:
        raise HTTPException(status_code=400, detail=f"unsupported language: {lang}")
    source_dir = Path(path).expanduser().resolve()
    if not source_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {source_dir}")

    cache_root = CACHE_ROOT / "_uploaded"
    cache_root.mkdir(parents=True, exist_ok=True)
    ref_bytes = await reference_xmi.read()
    if not ref_bytes:
        raise HTTPException(status_code=400, detail="reference XMI must be non-empty")
    with tempfile.NamedTemporaryFile(
        suffix=".xmi", delete=False, dir=str(cache_root)
    ) as fh:
        fh.write(ref_bytes)
        ref_tmp = Path(fh.name)
    try:
        try:
            old_proj = read_project(ref_tmp)
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail=f"could not parse reference XMI: {exc}"
            ) from exc
        new_proj = _snapshot(lang, source_dir)
        try:
            annotated = diff_projects(old_proj, new_proj)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        ref_tmp.unlink(missing_ok=True)

    project_id = "u" + uuid.uuid4().hex[:11]
    ref_label = reference_xmi.filename or "reference.xmi"
    _registry.register(
        ProjectInfo(
            id=project_id,
            path=f"uploaded: {ref_label} → {source_dir}",
            lang=annotated.source_language,
        )
    )
    xmi_id = uuid.uuid4().hex[:12]
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


@app.post("/api/xmi/diff", response_model=XmiInfo)
async def diff_xmi_files(
    old_xmi: UploadFile = File(...),
    new_xmi: UploadFile = File(...),
) -> XmiInfo:
    """Diff two uploaded XMI files and write an annotated result.

    Useful when you have two XMIs produced separately (e.g. by `cdec parse`
    runs in CI) and don't have a single git repo to diff against. Both XMIs
    must declare the same `source_language`.

    The result is registered under a synthetic project so the existing
    diagram viewer endpoints (`/api/xmi/{id}/model`, `/changes`, …) work
    transparently. The synthetic project has a placeholder path and is NOT
    re-parseable (no source tree behind it).
    """
    # The extension chooses the codec, so a `.json` model file works too.
    old_tmp = await _save_upload(old_xmi, CACHE_ROOT / "_uploaded")
    new_tmp = await _save_upload(new_xmi, CACHE_ROOT / "_uploaded")
    try:
        old_proj = _load_model_file(old_tmp)
        new_proj = _load_model_file(new_tmp)
        try:
            annotated = diff_projects(old_proj, new_proj)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        old_tmp.unlink(missing_ok=True)
        new_tmp.unlink(missing_ok=True)

    # Register a synthetic project so the registry can later resolve the
    # XMI's project_id. We use a fresh id per upload so concurrent diffs
    # don't trample each other's state.
    project_id = "u" + uuid.uuid4().hex[:11]
    label_old = old_xmi.filename or "old.xmi"
    label_new = new_xmi.filename or "new.xmi"
    _registry.register(
        ProjectInfo(
            id=project_id,
            path=f"uploaded: {label_old} → {label_new}",
            lang=annotated.source_language,
        )
    )
    xmi_id = uuid.uuid4().hex[:12]
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


def _parse_or_empty(lang: str, path: Source) -> Project:
    """Parse `path` if it exists; otherwise return an empty Project.

    Used for git diffs where one side may not contain the requested subpath
    (e.g. the directory was just added at HEAD and didn't exist at HEAD~1).
    """
    if not any(f.is_dir() for f in SourceTree.of(path).folders):
        from code_constraints.core.model import Project

        return Project(source_language=lang)  # type: ignore[arg-type]
    return _parse(lang, path)


def _require_local(request: Request) -> None:
    """Refuse a desktop action that does not come from this machine.

    The server has no login and answers any origin, so a web page the user has
    open in another tab can call it. Opening a window on the desktop is not
    something a remote page, or a remote client of `--host 0.0.0.0`, may ask
    for. A browser always sends `Origin` on a cross-site POST.
    """
    from urllib.parse import urlparse

    client = request.client.host if request.client else None
    origin = request.headers.get("origin")
    if not desktop.is_loopback(client) or (
        origin is not None and not desktop.is_loopback(urlparse(origin).hostname)
    ):
        raise HTTPException(
            status_code=403,
            detail="this action is available only from the machine that runs the viewer",
        )


@app.post("/api/xmi/{xmi_id}/nodes/{node_id}/{action}", status_code=204)
def node_desktop_action(
    xmi_id: str, node_id: str, action: str, request: Request, line: int = 0
) -> Response:
    """Show the source file of a class in the file manager (`reveal`) or open
    it in an editor (`open`). The client names a node of a parsed model, never
    a path: the file comes from the model and must be inside the project.
    `line` opens the file at that line in place of the line of the class: an
    issue of the check names a line in the body."""
    if action not in ("reveal", "open"):
        raise HTTPException(status_code=404, detail=f"unknown action: {action}")
    _require_local(request)
    info = _registry.project(_registry.xmi(xmi_id).project_id)
    proj = read_project(_xmi_path(xmi_id))
    cls = next((c for c in proj.iter_classes() if c.stable_id() == node_id), None)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"unknown class: {node_id}")
    if cls.location is None:
        raise HTTPException(status_code=400, detail=f"no source file is recorded for {cls.name}")
    try:
        # The model records a file relative to the folder that was parsed.
        path = desktop.resolve_source_file(_scope_dir(info, "diagrams"), cls.location.file)
        if action == "reveal":
            desktop.reveal(path)
        else:
            desktop.open_in_editor(path, line if line > 0 else cls.location.start_line)
    except desktop.DesktopError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(status_code=204)


@app.get("/api/xmi/{xmi_id}/diagrams", response_model=DiagramListing)
def list_diagrams(xmi_id: str) -> DiagramListing:
    proj = read_project(_xmi_path(xmi_id))
    return DiagramListing(
        info=asdict(proj.info) if proj.info else None,
        summary=summary(proj.info),
        based_on=summary(proj.info.based_on) if proj.info and proj.info.based_on else "",
        classes=bool(list(proj.iter_classes())),
        packages=bool(proj.packages),
        activities=[a.name for a in proj.activities],
        sequences=[s.name for s in proj.sequences],
    )


def _trait_entries(project_id: str) -> list[Any]:
    """The `traits:` entries of a project's rules.yaml as it is now. A saved
    model keeps where each trait comes from (`traits[i]`) but not the line, so
    the views take the line from here. None when rules.yaml is missing or
    broken: the views then name the entry without a line."""
    from code_constraints.core.traits import TraitsError, load_traits

    try:
        rules = _rules_yaml(_registry.project(project_id))
        return load_traits(rules.parent) if rules is not None else []
    except (TraitsError, KeyError, OSError, ValueError, HTTPException):
        return []


@app.get("/api/xmi/{xmi_id}/model")
def xmi_model(xmi_id: str, diagram: str = "class", name: str | None = None) -> dict[str, Any]:
    """JSON graph payload (nodes + edges) for an interactive canvas.

    Supported diagrams: class, package, activity, sequence.
    """
    proj = read_project(_xmi_path(xmi_id))
    proj.trait_entries = _trait_entries(_registry.xmi(xmi_id).project_id)
    if diagram == "class":
        return build_class_graph(proj)
    if diagram == "package":
        return build_package_graph(proj)
    if diagram == "activity":
        if not name:
            raise HTTPException(status_code=400, detail="activity diagram requires ?name=")
        try:
            return build_activity_graph(proj, name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    if diagram == "sequence":
        if not name:
            raise HTTPException(status_code=400, detail="sequence diagram requires ?name=")
        try:
            return build_sequence_graph(proj, name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(
        status_code=400,
        detail=f"unknown diagram type: {diagram}",
    )


@app.get("/api/xmi/{xmi_id}/changes")
def xmi_changes(xmi_id: str, kind: str = "class") -> list[dict[str, Any]]:
    """Ordered change list for the diff walkthrough.

    `kind=class` (default) → one entry per affected class.
    `kind=activity` → one entry per affected activity (added/removed/changed),
    with member bullets for added/removed nodes and edges.
    `kind=sequence` → one entry per affected sequence, with bullets for
    added/removed lifelines and messages.
    Returns an empty list for parse-only XMIs.
    """
    proj = read_project(_xmi_path(xmi_id))
    if kind == "class":
        return build_change_list(proj)
    if kind == "activity":
        return build_activity_change_list(proj)
    if kind == "sequence":
        return build_sequence_change_list(proj)
    raise HTTPException(status_code=400, detail=f"unknown changes kind: {kind}")


@app.get("/api/xmi/{xmi_id}/source")
def xmi_source(xmi_id: str) -> FileResponse:
    return FileResponse(
        _xmi_path(xmi_id), media_type="application/xml", filename=f"{xmi_id}.xmi"
    )


# ---------- editor bridge: pure XMI <-> JSON converters, no on-disk state ----------

@app.post("/api/edit/from-xmi")
async def edit_from_xmi(file: UploadFile = File(...), design: bool = False) -> dict[str, Any]:
    """Parse an uploaded XMI file and return its Project as JSON.

    Stateless: the file isn't stored, no registry entry. The editor uses this
    both to open a downloaded .xmi and to bootstrap "Edit this parsed diagram"
    by re-uploading the XMI it just fetched from /api/xmi/{id}/source.

    With `design`, the draft is a new design that starts from the uploaded
    model: an edited diagram is a plan, not a snapshot of the code.
    """
    body = await file.read()
    if not body:
        raise HTTPException(status_code=400, detail="XMI file must be non-empty")
    cache_root = CACHE_ROOT / "_uploaded"
    cache_root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        suffix=".xmi", delete=False, dir=str(cache_root)
    ) as fh:
        fh.write(body)
        tmp = Path(fh.name)
    try:
        try:
            proj = read_project(tmp)
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail=f"could not parse XMI: {exc}"
            ) from exc
        if design:
            proj.info = start_design(proj.info)
        return project_to_json(proj)
    finally:
        tmp.unlink(missing_ok=True)


@app.post("/api/edit/model")
async def edit_model(request: Request, diagram: str = "class") -> dict[str, Any]:
    """Build the SvelteFlow graph for an in-progress editor draft.

    Takes the same JSON Project payload as `/api/edit/to-xmi`, runs it through
    `project_from_json`, then returns the result of `build_class_graph` (or
    package/activity/sequence depending on `diagram`). This is the same code
    path used by `/api/xmi/{id}/model` so view mode and edit mode produce
    identical graphs for equivalent models — no parallel TS implementation
    can drift from the canonical Python one.
    """
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="payload must be a JSON object")
    try:
        proj = project_from_json(data)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"could not build Project: {exc}"
        ) from exc
    if diagram == "class":
        return build_class_graph(proj)
    if diagram == "package":
        return build_package_graph(proj)
    raise HTTPException(
        status_code=400,
        detail=f"unsupported editor diagram type: {diagram}",
    )


@app.post("/api/edit/diff-model")
async def edit_diff_model(request: Request, diagram: str = "class") -> dict[str, Any]:
    """Build the SvelteFlow graph for an editor draft diffed against a baseline.

    Body: `{"old": <ProjectJSON>, "new": <ProjectJSON>}`. The result is the
    same graph shape as `/api/edit/model` but with diff statuses annotated, so
    the editor can show live added/removed/changed styling while the user (or
    an agent) reshapes the draft — simultaneous edit + diff preview.
    """
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict) or "old" not in data or "new" not in data:
        raise HTTPException(
            status_code=400, detail='payload must be {"old": {...}, "new": {...}}'
        )
    try:
        old_proj = project_from_json(data["old"])
        new_proj = project_from_json(data["new"])
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"could not build Project: {exc}"
        ) from exc
    try:
        annotated = diff_projects(old_proj, new_proj)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if diagram == "class":
        return build_class_graph(annotated)
    if diagram == "package":
        return build_package_graph(annotated)
    raise HTTPException(
        status_code=400,
        detail=f"unsupported editor diagram type: {diagram}",
    )


@app.post("/api/edit/to-xmi")
async def edit_to_xmi(request: Request) -> Response:
    """Serialise an editor-model JSON payload back to XMI 2.1 text.

    Returns the XMI as an attachment so the browser triggers a download.
    """
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="payload must be a JSON object")
    try:
        proj = project_from_json(data)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"could not build Project: {exc}"
        ) from exc
    tree = build_xmi_tree(proj)
    xml_bytes = etree.tostring(
        tree, pretty_print=True, xml_declaration=True, encoding="UTF-8"
    )
    filename = data.get("download_name") or "diagram.xmi"
    if not isinstance(filename, str) or not filename.endswith(".xmi"):
        filename = "diagram.xmi"
    return Response(
        content=xml_bytes,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- helpers ----------

def _checkout(repo: Repo, ref: str, dest: Path) -> Path:
    """Extract the tree at `ref` into `dest`, without touching the working tree.

    A shallow clone resolves refs whose objects it does not actually have, so
    both the lookup and the archive can fail on history that was never
    fetched. That is the caller asking for something absent, not a server
    fault, so it answers 400 with the command that fixes it.
    """
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest.with_suffix(".tar")
    try:
        commit = repo.commit(ref)
        with archive.open("wb") as fh:
            repo.archive(fh, treeish=commit.hexsha, format="tar")
    except (GitCommandError, ODBError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail=(
                f"cannot read git ref {ref!r}: {exc}. If this is a shallow clone, "
                f"the older commits were never fetched — run `git fetch --unshallow`."
            ),
        ) from exc
    shutil.unpack_archive(str(archive), str(dest), format="tar")
    archive.unlink()
    return dest


# ---------- the journey: set up, rules, history ----------
#
# The guide, the rules page and the history page of the web app. Every endpoint
# here calls the same library code as `cdec check` and `cdec exceptions`, so a
# key or a count that the page shows is the one the CLI prints. The endpoints
# that write into `.cdec/` are local-only, like the desktop actions: a page in
# another browser tab must not be able to turn a rule off.

_GRANDFATHER_REASON = "Accepted when the rule was turned on."
_PREVIEW_LIMIT = 200


class HistoryEntry(BaseModel):
    id: str
    kind: str
    title: str
    note: str = ""
    created: str = ""
    author: str = ""
    commit: str = ""
    journey: str = ""
    reference: bool = False
    stats: dict[str, int] = {}
    rules: list[dict[str, str]] = []
    goal: str = ""
    distance: dict[str, int] = {}


class ScopeRow(BaseModel):
    """The folders of one step. `step` is `source` for the default of every step."""

    step: str
    folders: list[str]
    # False: the step has no folders of its own and reads `source`.
    own: bool


class JourneyStatus(BaseModel):
    """What the guide needs to decide which step is next. Read from the files
    only: no parse and no check, so the page opens at once."""

    configured: bool
    config_dir: str
    # The folder that holds `.cdec/`, or the folder that gets it.
    root: str = ""
    language: str | None = None
    source: str | None = None
    scopes: list[ScopeRow] = []
    # The folders that the Diagrams page reads now.
    diagrams_folders: list[str] = []
    journey: str = ""
    reference: bool = False
    rules: int = 0
    rules_editable: bool = True
    exceptions: int = 0
    locks: int = 0
    history: int = 0
    goals: int = 0
    checkpoints: int = 0
    goal: HistoryEntry | None = None
    # The types of the rules that are on, e.g. `tag-conformance`.
    rule_types: list[str] = []
    # The shim file of the language, and True when the project has it.
    shim: str = ""
    shim_present: bool = False
    # Old per-concern files that `cdec init --migrate` folds into rules.yaml.
    legacy: list[str] = []
    # The analysis backend (`backend:` in rules.yaml), the backends that can run
    # here, and True when $CDEC_BACKEND overrides the file.
    backend: str = "python"
    backends: list[str] = ["python"]
    backend_from_env: bool = False
    error: str = ""


class NewCodebase(BaseModel):
    # The folder that holds `.cdec/`, or gets it. Empty: where the viewer runs.
    root: str = ""
    name: str = codebases.DEFAULT_NAME
    lang: str
    # The folders with the code, absolute or relative to `root`.
    sources: list[str]
    journey: str = ""  # greenfield | brownfield. Empty: from the code.
    # A project with no `project.yaml`: the name that its codebase gets. Its
    # files then move to `.cdec/<first>/`.
    first: str = ""


class BackendChange(BaseModel):
    backend: str  # python | odin


class LanguageChange(BaseModel):
    lang: str  # one of SUPPORTED_LANGUAGES


class LanguageInfo(BaseModel):
    lang: str
    # The language that the files of the code folders show. None: no source file.
    detected: str | None = None


class ScopeChange(BaseModel):
    step: str  # `source`, or one of SCOPE_STEPS
    # Empty: the step reads `source` again.
    folders: list[str] = []


class ProposalDecision(BaseModel):
    decision: str  # accepted | dismissed
    title: str = ""
    note: str = ""


class RuleDraft(BaseModel):
    """A rule entry as YAML text (`yaml`) or as a mapping (`entry`)."""

    yaml: str | None = None
    entry: dict[str, Any] | None = None
    accept_existing: bool = False
    # A preview of a changed rule: the id of the rule that the draft replaces,
    # so its own id is not "taken".
    replaces: str = ""


class SeverityChange(BaseModel):
    severity: str


class AcceptRequest(BaseModel):
    keys: list[str]
    reason: str = ""


class CheckpointRequest(BaseModel):
    title: str
    note: str = ""


def _configured_dir(info: ProjectInfo) -> Path:
    """The `.cdec/` folder of a project that has a `rules.yaml`, or 409."""
    rules_file = _rules_yaml(info)
    if rules_file is None:
        raise HTTPException(
            status_code=409,
            detail="this project has no .cdec/rules.yaml. Create the project config first.",
        )
    return rules_file.parent


def _rules_editable(cfg_dir: Path) -> bool:
    return timeline_ops.rules_editable(cfg_dir)


def _draft_entry(draft: Any) -> dict[str, Any]:
    """The rule entry of a draft. In YAML text it is one mapping, or a list with
    one mapping."""
    if not isinstance(draft, str):
        if draft.entry is not None:
            return cast(dict[str, Any], draft.entry)
        draft = draft.yaml or ""
    text = draft
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=400, detail=f"not valid YAML: {exc}") from exc
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="write one rule entry: `id:`, `type:`, …")
    return raw


def _raw_rule_entries(cfg_dir: Path) -> list[dict[str, Any]]:
    from code_constraints.core.rulesdoc import load_document
    from code_constraints.lint.config import rule_files

    out: list[dict[str, Any]] = []
    for path in rule_files(cfg_dir):
        out.extend(e for e in load_document(path).get("rules") or [] if isinstance(e, dict))
    return out


def _issue_json(issue: Any) -> dict[str, Any]:
    from dataclasses import asdict

    return {**asdict(issue), "key": issue.key}


def _journey_call(fn: Callable[[], Any]) -> Any:
    """Run library code. A problem in the project files is a client error."""
    from code_constraints.core.rulesdoc import RulesFileError
    from code_constraints.lint.config import ConfigError
    from code_constraints.lint.pipeline import PipelineError
    from code_constraints.waivers.store import WaiverFileError

    try:
        return fn()
    except (
        ConfigError, PipelineError, WaiverFileError, RulesFileError, codebases.CodebaseError
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/journey", response_model=JourneyStatus)
def journey_status(project_id: str) -> JourneyStatus:
    from code_constraints import journal
    from code_constraints.core.rulesdoc import RulesFileError, load_document

    info = _registry.project(project_id)
    opened = Path(info.path)
    rules_file = _rules_yaml(info)
    if rules_file is None:
        return JourneyStatus(
            configured=False,
            config_dir="",
            root=str(_init_root(opened)) if opened.is_dir() else "",
            diagrams_folders=[str(opened)],
        )
    cfg_dir = rules_file.parent
    root = project_root(cfg_dir).resolve()
    out = JourneyStatus(configured=True, config_dir=str(cfg_dir), root=str(root))
    try:
        document = load_document(rules_file)
        cfg = load_project_config(cfg_dir)
    except (RulesFileError, ConfigError) as exc:
        out.error = str(exc)
        return out
    out.diagrams_folders = _relative_folders(root, _scope_dir(info, "diagrams"))
    out.scopes = [
        ScopeRow(step="source", folders=_relative_folders(root, cfg.source), own=True),
        *(
            ScopeRow(
                step=step,
                folders=_relative_folders(root, cfg.source_for(step)),
                own=step in cfg.scopes,
            )
            for step in SCOPE_STEPS
        ),
    ]
    history = journal.entries(cfg_dir)
    goal = journal.open_goal(history)
    out.language = document.get("language")
    out.source = ", ".join(codebases.source_folders(cfg_dir))
    out.journey = next((e.journey for e in history if e.journey), "")
    out.reference = (cfg_dir / REFERENCE_FILENAME).is_file()
    active = [r for r in journal.rules_in_force(cfg_dir, document) if r["severity"] != "off"]
    out.rules = len(active)
    out.rule_types = sorted({r["type"] for r in active})
    from code_constraints.cli.scaffold import _SHIM_TARGETS
    from code_constraints.lint.config import legacy_files

    out.shim = _SHIM_TARGETS.get(str(out.language), ("", ""))[1]
    out.shim_present = bool(out.shim) and any(
        (folder / out.shim).is_file() for folder in (project_root(cfg_dir), Path(info.path))
    )
    out.legacy = [p.name for p in legacy_files(cfg_dir)]
    out.rules_editable = _rules_editable(cfg_dir)
    out.exceptions = len(document.get("exceptions") or [])
    out.locks = len(document.get("locks") or [])
    out.history = len(history)
    out.goals = sum(1 for e in history if e.kind == "goal")
    out.checkpoints = sum(1 for e in history if e.kind == "checkpoint")
    out.goal = HistoryEntry(**vars(goal)) if goal else None
    from code_constraints import backend

    out.backend = backend.configured(rules_file=rules_file)
    out.backends = backend.available()
    out.backend_from_env = os.environ.get(backend.ENV, "").strip().lower() in backend.BACKENDS
    return out


def _init_root(source: Path) -> Path:
    """The folder that gets `.cdec/`: the folder that the viewer runs in when
    `source` is in it, else the root of the git repository when there is one,
    where `cdec check` looks for it."""
    source, here = source.resolve(), Path.cwd().resolve()
    if source.is_relative_to(here):
        return here
    return next((p for p in (source, *source.parents) if (p / ".git").exists()), source)


def _relative_folders(root: Path, source: Source) -> list[str]:
    """The folders as rules.yaml writes them: relative to the project root."""
    from code_constraints.cli.scaffold import from_root

    return [from_root(folder, root) for folder in SourceTree.of(source).folders]


def _named_folders(root: Path, values: list[str]) -> list[Path]:
    """The folders that a request names, each one once. A folder can be outside
    the project (`../shared`)."""
    out: list[Path] = []
    for value in values:
        if not value.strip():
            continue
        folder = (root / Path(value).expanduser()).resolve()
        if not folder.is_dir():
            raise HTTPException(status_code=400, detail=f"not a directory: {folder}")
        if folder not in out:
            out.append(folder)
    try:
        SourceTree.at(out or [root], root)
    except ValueError as exc:  # two drives
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return out


@app.put("/api/projects/{project_id}/scope", response_model=JourneyStatus)
def scope_set(project_id: str, body: ScopeChange, request: Request) -> JourneyStatus:
    """Set the folders of one step in rules.yaml: `source:`, or one entry of
    `scopes:`. No folder gives the step back to `source:`."""
    from code_constraints.cli.scaffold import from_root
    from code_constraints.core.rulesdoc import load_document, set_setting

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    root = project_root(cfg_dir).resolve()
    rules_file = cfg_dir / RULES_FILENAME
    if body.step not in ("source", *SCOPE_STEPS):
        raise HTTPException(status_code=400, detail=f"unknown step: {body.step}")
    folders = [from_root(f, root) for f in _named_folders(root, body.folders)]
    if body.step == "source" and not folders:
        raise HTTPException(status_code=400, detail="choose the source folder")
    # One folder stays a plain value, as most projects write it.
    value = folders[0] if len(folders) == 1 else folders
    if body.step == "source":
        _journey_call(lambda: set_setting(rules_file, "source", value))
    else:
        scopes = dict(_journey_call(lambda: load_document(rules_file)).get("scopes") or {})
        scopes[body.step] = value
        kept = {s: scopes[s] for s in SCOPE_STEPS if scopes.get(s)}
        _journey_call(lambda: set_setting(rules_file, "scopes", kept or None))
    return journey_status(project_id)


@app.put("/api/projects/{project_id}/backend", response_model=JourneyStatus)
def backend_set(project_id: str, body: BackendChange, request: Request) -> JourneyStatus:
    """`cdec set --backend`: the engine that parses and analyzes the code of
    the project. The diagrams, the checks and the locks of the app follow it."""
    from code_constraints import backend

    _require_local(request)
    rules_file = _configured_dir(_registry.project(project_id)) / RULES_FILENAME
    try:
        backend.set_backend(rules_file, body.backend)
    except (ValueError, backend.BackendError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return journey_status(project_id)


def _language(info: ProjectInfo) -> str:
    """The language of the codebase: rules.yaml, else the one it was opened with."""
    rules_file = _rules_yaml(info)
    try:
        return load_project_config(rules_file.parent).language if rules_file else info.lang
    except ConfigError:
        return info.lang


@app.get("/api/projects/{project_id}/language", response_model=LanguageInfo)
def language_info(project_id: str) -> LanguageInfo:
    """The language of the codebase, and the one that its files show."""
    from code_constraints.cli.detect import detect_language

    info = _registry.project(project_id)
    found = (
        detect_language(f, max_files=_DETECT_MAX_FILES)
        for f in SourceTree.of(_scope_dir(info, "diagrams")).folders
        if f.is_dir()
    )
    return LanguageInfo(lang=_language(info), detected=next((x for x in found if x), None))


@app.put("/api/projects/{project_id}/language", response_model=ProjectInfo)
def language_set(project_id: str, body: LanguageChange, request: Request) -> ProjectInfo:
    """Write `language:` into rules.yaml. The id of a project has its language in
    it, so the answer is the project to open now. With no rules.yaml, nothing is
    written: the project opens in the other language."""
    from code_constraints.core.rulesdoc import set_setting

    _require_local(request)
    info = _registry.project(project_id)
    if body.lang not in _SUPPORTED_LANGS:
        raise HTTPException(status_code=400, detail=f"unsupported language: {body.lang}")
    rules_file = _rules_yaml(info)
    if rules_file is not None:
        _journey_call(lambda: set_setting(rules_file, "language", body.lang))
    return register_project(
        ProjectRegistration(path=info.path, lang=body.lang, codebase=info.codebase)
    )


@app.post("/api/codebases", response_model=ProjectInfo)
def codebase_add(body: NewCodebase, request: Request) -> ProjectInfo:
    """`cdec init` and `cdec codebase add`: the folder of one more codebase in
    `.cdec/`, with rules.yaml, the reference snapshot and the first history
    entry. The first codebase makes the project."""
    from code_constraints.cli.scaffold import ScaffoldError, create_codebase

    _require_local(request)
    if body.journey not in ("", "greenfield", "brownfield"):
        raise HTTPException(status_code=400, detail="journey must be greenfield or brownfield")
    root = Path(body.root).expanduser().resolve() if body.root.strip() else Path.cwd().resolve()
    if not root.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {root}")
    sources = _named_folders(root, body.sources)
    if not sources:
        raise HTTPException(status_code=400, detail="choose the folder with the code")
    cdec_dir = root / ".cdec"
    first = body.first.strip()
    try:
        codebases.check_name(body.name)
        if first and [c.name for c in codebases.listing(cdec_dir)] == [""]:
            if first.lower() == body.name.lower():
                raise codebases.CodebaseError("the two codebases need two names")
            codebases.name_the_first(cdec_dir, first)
        create_codebase(cdec_dir, body.name, body.lang, sources, journey=body.journey or None)
    except (codebases.CodebaseError, ScaffoldError, OSError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return register_project(
        ProjectRegistration(path=str(root), lang=body.lang, codebase=body.name)
    )


@app.get("/api/rule-starters")
def rule_starters() -> dict[str, Any]:
    """The rule gallery: a starter entry for every rule type, as YAML text."""
    from code_constraints.core.rulesdoc import render_rule
    from code_constraints.lint.starters import GROUPS, starters

    return {
        "groups": [{"id": g, "title": t, "summary": s} for g, t, s in GROUPS],
        "starters": [
            {**s, "yaml": render_rule(s["entry"], "")}
            for s in starters()
        ],
    }


@app.get("/api/projects/{project_id}/rules")
def rules_overview(
    project_id: str, base_ref: str = "", subject: str = "code", baseline: str = "reference"
) -> dict[str, Any]:
    """Every rule entry with its open and accepted issues: one run of the
    check, with the same keys that `cdec check` prints.

    `subject` is the model that the rules read: the code, or a model reference
    (a target model, a history entry, a file). `baseline` is the model that the
    diff rules compare with: the reference, a history entry, a file
    (`cdec check --reference`) or `git:<ref>` (`cdec check --base-ref`).
    `base_ref` is the older spelling of `baseline=git:<ref>`."""
    from code_constraints.core.rulesdoc import render_rule
    from code_constraints.waivers import CollectOptions, collect_issues

    info = _registry.project(project_id)
    cfg_dir = _configured_dir(info)
    if baseline.startswith("git:"):
        base_ref = baseline[4:]
    options = CollectOptions(base_ref=base_ref or None, repo=project_root(cfg_dir))
    if not base_ref and baseline != "reference":
        options.reference = _model_file(info, baseline)
    if subject != "code":
        options.model = _model_of(info, subject)
    # The exceptions are accepted for the code against the reference.
    default_inputs = subject == "code" and baseline == "reference" and not base_ref
    try:
        collected = _journey_call(lambda: collect_issues(cfg_dir, options))
    except (InvalidGitRepositoryError, GitCommandError, ODBError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"cannot read git ref {base_ref!r}: {exc}") from exc
    # An exception is stale when its rule ran and did not report the issue.
    # Against another baseline the issues differ, so nothing is called stale.
    live = {i.key for i in collected.issues}
    exceptions = [
        {
            "key": w.key,
            "rule": w.rule,
            "qualified_name": w.qualified_name,
            "detail": w.detail,
            "reason": w.reason,
            "added": w.added,
            "added_by": w.added_by,
            "stale": default_inputs and w.engine in collected.engines_ran and w.key not in live,
        }
        for w in collected.store.waivers
    ]
    skipped = dict(collected.skipped)
    rules = []
    for entry in _journey_call(lambda: _raw_rule_entries(cfg_dir)):
        rule_id = str(entry.get("id", ""))
        severity = entry.get("severity", "error")
        mine = [i for i in collected.issues if i.rule_id == rule_id]
        rules.append(
            {
                "id": rule_id,
                "type": str(entry.get("type", "")),
                # YAML reads a bare `off` as False.
                "severity": "off" if severity is False else str(severity),
                "open": sum(1 for i in mine if not i.waived),
                "accepted": sum(1 for i in mine if i.waived),
                "skipped": skipped.get(rule_id, ""),
                "yaml": render_rule(entry, ""),
                "entry": entry,
            }
        )
    return {
        "rules_file": str(cfg_dir / RULES_FILENAME),
        "editable": _rules_editable(cfg_dir),
        "default_inputs": default_inputs,
        "rules": rules,
        "issues": [_issue_json(i) for i in collected.issues],
        "exceptions": exceptions,
    }


def _build_draft(cfg_dir: Path, draft: Any) -> tuple[dict[str, Any], Any]:
    from code_constraints.lint.config import build_rule

    entry = _draft_entry(draft)
    taken = {str(e.get("id")) for e in _raw_rule_entries(cfg_dir)}
    taken.discard(getattr(draft, "replaces", ""))
    return entry, build_rule(entry, taken)


@app.post("/api/projects/{project_id}/rules/preview")
def rule_preview(project_id: str, body: RuleDraft) -> dict[str, Any]:
    """Run one draft rule against the code of today and write nothing. The
    page shows the result before the rule is turned on."""
    from code_constraints.waivers import CollectOptions, collect_issues

    cfg_dir = _configured_dir(_registry.project(project_id))
    _entry, rule = _journey_call(lambda: _build_draft(cfg_dir, body))
    if rule is None:
        raise HTTPException(status_code=400, detail="the entry has `severity: off`; it reports nothing")
    collected = _journey_call(lambda: collect_issues(cfg_dir, CollectOptions(rules=[rule])))
    open_issues = collected.open_issues()
    return {
        "open": len(open_issues),
        "accepted": len(collected.issues) - len(open_issues),
        "skipped": next((reason for _, reason in collected.skipped), ""),
        "issues": [_issue_json(i) for i in open_issues[:_PREVIEW_LIMIT]],
    }


@app.post("/api/projects/{project_id}/rules")
def rule_add(project_id: str, body: RuleDraft, request: Request) -> dict[str, Any]:
    """Add a rule to `rules.yaml`. With `accept_existing`, the issues that the
    rule reports today become exceptions, so only new ones fail."""
    from code_constraints.core.rulesdoc import append_rule
    from code_constraints.waivers import collect_issues
    from code_constraints.waivers.ops import allow_keys
    from code_constraints.waivers.store import save_waivers

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    if not _rules_editable(cfg_dir):
        raise HTTPException(
            status_code=409,
            detail="the rules of this project are in .cdec/rules/, and cdec does not "
            "write there. Copy the entry into one of those files.",
        )
    entry, _rule = _journey_call(lambda: _build_draft(cfg_dir, body))
    _journey_call(lambda: append_rule(cfg_dir / RULES_FILENAME, entry))
    accepted = 0
    if body.accept_existing:
        collected = _journey_call(lambda: collect_issues(cfg_dir))
        keys = [
            i.key
            for i in collected.issues
            if i.rule_id == entry["id"] and i.waivable and not i.waived
        ]
        result = allow_keys(collected.store, collected, keys, reason=_GRANDFATHER_REASON)
        if result.changed:
            save_waivers(cfg_dir, collected.store)
        accepted = len(result.allowed)
    _record_rule_change(cfg_dir, f"Rule {entry['id']} turned on")
    return {"id": entry["id"], "accepted": accepted}


@app.put("/api/projects/{project_id}/rules/{rule_id}", status_code=204)
def rule_set_severity(
    project_id: str, rule_id: str, body: SeverityChange, request: Request
) -> Response:
    from code_constraints.core.rulesdoc import set_rule_severity

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    if not _rules_editable(cfg_dir):
        raise HTTPException(
            status_code=409, detail="the rules are in .cdec/rules/; change the file by hand"
        )
    _journey_call(lambda: set_rule_severity(cfg_dir / RULES_FILENAME, rule_id, body.severity))
    _record_rule_change(cfg_dir, f"Rule {rule_id}: severity {body.severity}")
    return Response(status_code=204)


@app.post("/api/projects/{project_id}/exceptions")
def exceptions_allow(project_id: str, body: AcceptRequest, request: Request) -> dict[str, Any]:
    """`cdec exceptions allow` for the keys the page names."""
    from code_constraints.waivers import collect_issues
    from code_constraints.waivers.ops import allow_keys
    from code_constraints.waivers.store import save_waivers

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    collected = _journey_call(lambda: collect_issues(cfg_dir))
    result = allow_keys(collected.store, collected, body.keys, reason=body.reason.strip())
    if result.changed:
        save_waivers(cfg_dir, collected.store)
    return {
        "allowed": len(result.allowed),
        "refused": [{"key": k, "reason": why} for k, why in result.refused],
        "unknown": list(result.unknown),
    }


@app.get("/api/projects/{project_id}/history", response_model=list[HistoryEntry])
def history_list(project_id: str) -> list[HistoryEntry]:
    from code_constraints import journal

    info = _registry.project(project_id)
    rules_file = _rules_yaml(info)
    if rules_file is None:
        return []
    return [HistoryEntry(**vars(e)) for e in journal.entries(rules_file.parent)]


@app.post("/api/projects/{project_id}/history", response_model=HistoryEntry)
def history_checkpoint(project_id: str, body: CheckpointRequest, request: Request) -> HistoryEntry:
    """Record a checkpoint: the model of the code as it is now."""
    from code_constraints import journal
    from code_constraints.lint.config import load_project_config

    _require_local(request)
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="give the checkpoint a title")
    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _journey_call(lambda: load_project_config(cfg_dir))
    entry = journal.record(
        cfg_dir, "checkpoint", body.title, _parse(cfg.language, cfg.source_for("snapshots")), note=body.note
    )
    if entry is None:
        raise HTTPException(
            status_code=409, detail="the history is off (`history: false` in rules.yaml)"
        )
    return HistoryEntry(**vars(entry))


# ---------- the snapshot collection ----------


class SnapshotInfo(BaseModel):
    id: str
    name: str
    fingerprint: str
    created: str
    author: str = ""
    branch: str = ""
    commit: str = ""
    dirty: bool = False
    source: str = ""
    classes: int = 0
    packages: int = 0
    epoch: bool = False
    # The rules in force and the lock digests then. None: not recorded.
    rules: list[dict[str, str]] | None = None
    locks: dict[str, str] | None = None
    # A hash of the behaviour diagrams it recorded ("" when none).
    diagrams: str = ""
    language: str = ""
    # Why the snapshot is not about the code that the codebase reads now: another
    # language, or other folders (`snapshots.outdated`). "" when it is.
    outdated: str = ""


class SnapshotTaken(BaseModel):
    snapshot: SnapshotInfo
    # False: a snapshot with the same fingerprint is in the collection already.
    created: bool
    # The locked plan that this snapshot reached, if any. The lock is off now.
    converged: str = ""


class SnapshotName(BaseModel):
    name: str = ""


def _snapshots_dir(project_id: str) -> Path:
    # A snapshot can come before `cdec init`, like a proposal.
    return _cdec_dir(_registry.project(project_id))


def _snapshot_rows(info: ProjectInfo, found: list[snapshots.Snapshot]) -> list[SnapshotInfo]:
    cfg_dir, source, lang = _cdec_dir(info), _scope_dir(info, "snapshots"), _language(info)
    return [
        SnapshotInfo(
            **{**vars(s), "language": snapshots.language_of(cfg_dir, s)},
            outdated=snapshots.outdated(cfg_dir, s, source, lang),
        )
        for s in found
    ]


@app.get("/api/projects/{project_id}/snapshots", response_model=list[SnapshotInfo])
def snapshot_list(project_id: str) -> list[SnapshotInfo]:
    """The snapshot collection, newest first."""
    return _snapshot_rows(_registry.project(project_id), snapshots.listing(_snapshots_dir(project_id)))


@app.post("/api/projects/{project_id}/snapshots", response_model=SnapshotTaken)
def snapshot_take(project_id: str, body: SnapshotName, request: Request) -> SnapshotTaken:
    """Parse the code and add the model to the collection, when no snapshot has
    the same fingerprint."""
    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _snapshots_dir(project_id)
    model = _parse(info.lang, _scope_dir(info, "snapshots"))
    snap, created, converged = _timeline_call(lambda: timeline_ops.take_snapshot(cfg_dir, model, body.name))
    return SnapshotTaken(snapshot=SnapshotInfo(**vars(snap)), created=created, converged=converged)


@app.patch("/api/projects/{project_id}/snapshots/{snapshot_id}", response_model=SnapshotInfo)
def snapshot_rename(
    project_id: str, snapshot_id: str, body: SnapshotName, request: Request
) -> SnapshotInfo:
    _require_local(request)
    cfg_dir = _snapshots_dir(project_id)
    snap = _timeline_call(lambda: timeline_ops.rename_snapshot(cfg_dir, snapshot_id, body.name))
    return SnapshotInfo(**vars(snap))


@app.delete("/api/projects/{project_id}/snapshots/{snapshot_id}", status_code=204)
def snapshot_delete(project_id: str, snapshot_id: str, request: Request) -> Response:
    _require_local(request)
    cfg_dir = _snapshots_dir(project_id)
    _timeline_call(lambda: timeline_ops.delete_snapshot(cfg_dir, snapshot_id))
    return Response(status_code=204)


# ---------- the journey: every other task of the CLI ----------
#
# The web app is the one place for a `cdec` task. Each endpoint below is one
# CLI action with the same library call behind it: edit and remove a rule,
# withdraw and prune exceptions, compare the code with the reference, close a
# goal, record and re-baseline locks, write a tag, copy the shim, write the CI
# scripts, fold the legacy files in.


class RuleEntryText(BaseModel):
    """A rule entry as YAML text or as a mapping. The form of the page works
    on the mapping; its YAML view works on the text."""

    yaml: str | None = None
    entry: dict[str, Any] | None = None


class KeysRequest(BaseModel):
    keys: list[str]


class SnapshotRequest(BaseModel):
    title: str = ""
    note: str = ""


class LockUpdate(BaseModel):
    force: bool = False
    targets: list[str] = []


class TagSnippetRequest(BaseModel):
    lang: str
    tag: str
    values: dict[str, str] = {}


def _editable_dir(project_id: str, request: Request) -> Path:
    """The `.cdec/` folder for an edit of the `rules:` list, or 403/409."""
    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    if not _rules_editable(cfg_dir):
        raise HTTPException(
            status_code=409,
            detail="the rules of this project are in .cdec/rules/, and cdec does not "
            "write there. Change the file by hand.",
        )
    return cfg_dir


def _project_config(cfg_dir: Path) -> Any:
    from code_constraints.lint.config import load_project_config

    return _journey_call(lambda: load_project_config(cfg_dir))


@app.post("/api/rule-entry")
def rule_entry_convert(body: RuleEntryText) -> dict[str, Any]:
    """Give a rule entry back in both forms: the mapping and the YAML text."""
    from code_constraints.core.rulesdoc import render_rule

    entry = body.entry if body.entry is not None else _draft_entry(body.yaml or "")
    return {"entry": entry, "yaml": render_rule(entry, "")}


@app.put("/api/projects/{project_id}/rules/{rule_id}/entry", status_code=204)
def rule_replace(project_id: str, rule_id: str, body: RuleDraft, request: Request) -> Response:
    """Write a changed entry in place of the rule `rule_id`."""
    from code_constraints.core.rulesdoc import replace_rule
    from code_constraints.lint.config import build_rule

    cfg_dir = _editable_dir(project_id, request)
    entry = _draft_entry(body)
    taken = {str(e.get("id")) for e in _raw_rule_entries(cfg_dir)} - {rule_id}
    _journey_call(lambda: build_rule(entry, taken))
    _journey_call(lambda: replace_rule(cfg_dir / RULES_FILENAME, rule_id, entry))
    _record_rule_change(cfg_dir, f"Rule {rule_id} changed")
    return Response(status_code=204)


@app.delete("/api/projects/{project_id}/rules/{rule_id}", status_code=204)
def rule_remove(project_id: str, rule_id: str, request: Request) -> Response:
    from code_constraints.core.rulesdoc import remove_rule

    cfg_dir = _editable_dir(project_id, request)
    _journey_call(lambda: remove_rule(cfg_dir / RULES_FILENAME, rule_id))
    _record_rule_change(cfg_dir, f"Rule {rule_id} removed")
    return Response(status_code=204)


@app.delete("/api/projects/{project_id}/exceptions")
def exceptions_remove(project_id: str, body: KeysRequest, request: Request) -> dict[str, Any]:
    """`cdec exceptions remove`: the issues fail the check again."""
    from code_constraints.waivers import load_waivers
    from code_constraints.waivers.ops import remove_keys
    from code_constraints.waivers.store import save_waivers

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    store = _journey_call(lambda: load_waivers(cfg_dir))
    result = remove_keys(store, body.keys)
    if result.changed:
        save_waivers(cfg_dir, store)
    return {"removed": len(result.removed)}


@app.post("/api/projects/{project_id}/exceptions/prune")
def exceptions_prune(project_id: str, request: Request) -> dict[str, Any]:
    """`cdec exceptions prune`: drop the exceptions whose issue is gone."""
    from code_constraints.waivers import collect_issues
    from code_constraints.waivers.ops import prune
    from code_constraints.waivers.store import save_waivers

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    collected = _journey_call(lambda: collect_issues(cfg_dir))
    stale = prune(collected.store, collected)
    if stale:
        save_waivers(cfg_dir, collected.store)
    return {"removed": len(stale)}


@app.post("/api/projects/{project_id}/reference/compare", response_model=XmiInfo)
def reference_compare(project_id: str) -> XmiInfo:
    """`cdec reference show`: the code against the reference, as a diagram.
    The code is the old side, so green is what the code must still build."""
    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _project_config(cfg_dir)
    if not cfg.reference_path.is_file():
        raise HTTPException(status_code=409, detail=f"no reference model at {cfg.reference_path}")
    from code_constraints.core.model_io import load_model

    try:
        annotated = diff_projects(
            _parse(cfg.language, cfg.source_for("check")), load_model(cfg.reference_path)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    xmi_id = uuid.uuid4().hex[:12]
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


@app.post("/api/projects/{project_id}/reference/snapshot")
def reference_snapshot(project_id: str, body: SnapshotRequest, request: Request) -> dict[str, Any]:
    """`cdec check --automatic-exceptions reference`: the code as it is becomes
    the reference, and the history records a checkpoint. An open goal closes."""
    from code_constraints import journal
    from code_constraints.lint.pipeline import snapshot_reference

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _project_config(cfg_dir)
    project = snapshot_reference(cfg.source_for("snapshots"), cfg.language, cfg.reference_path)
    entry = journal.record_reference(
        cfg_dir,
        "checkpoint",
        body.title.strip() or "Reference re-snapshotted",
        cfg.reference_path,
        note=body.note,
    )
    return {
        "path": str(cfg.reference_path),
        "classes": sum(1 for _ in project.iter_classes()),
        "history": entry.id if entry else "",
    }


def _lock_rule(cfg_dir: Path) -> Any:
    """The `implementation-locks` rule that is on, or None."""
    from code_constraints.lint.config import load_rules

    rules = _journey_call(lambda: load_rules(cfg_dir)).of_type("implementation-locks")
    return rules[0] if rules else None


@app.get("/api/projects/{project_id}/locks")
def locks_overview(project_id: str) -> dict[str, Any]:
    """`cdec locks`: every element under lock, with the state of its digest."""
    from code_constraints.lock import (
        LockOptions,
        UnsupportedLockLanguage,
        check_locks,
        collect_targets,
        load_locks,
    )
    from code_constraints.lock.engine import is_locked_target

    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _project_config(cfg_dir)
    from code_constraints.lint.rules.implementation_locks import yaml_locked

    rule = _lock_rule(cfg_dir)
    out: dict[str, Any] = {"rule": rule.rule_id if rule else "", "supported": True, "targets": []}
    try:
        source = cfg.source_for("check")
        options = (
            rule.lock_options(yaml_locked(source, cfg.language, cfg_dir)) if rule else LockOptions()
        )
        found = collect_targets(source, cfg.language, options)
        entries = load_locks(cfg_dir)
        report = check_locks(source, cfg.language, entries, options)
    except UnsupportedLockLanguage as exc:
        return {**out, "supported": False, "reason": str(exc)}
    problems = {v.target: v for v in report.violations}
    seen: set[str] = set()
    for target in found:
        if not is_locked_target(target, options.patterns):
            continue
        seen.add(target.target)
        entry = entries.get(target.target)
        problem = problems.get(target.target)
        out["targets"].append(
            {
                "target": target.target,
                "kind": target.kind,
                "file": target.file,
                "line": target.line,
                "reason": target.reason or (entry.reason if entry else ""),
                # `new`: a tag with no recorded digest yet.
                "state": problem.kind if problem else ("ok" if entry else "new"),
                "message": problem.message if problem else "",
                "locked_at": entry.locked_at if entry else "",
                "locked_by": entry.locked_by if entry else "",
            }
        )
    # A recorded lock whose element is gone, or lost its tag.
    for name, problem in problems.items():
        if name not in seen:
            entry = entries.get(name)
            out["targets"].append(
                {
                    "target": name, "kind": entry.kind if entry else "", "file": problem.file,
                    "line": problem.line, "reason": entry.reason if entry else "",
                    "state": problem.kind, "message": problem.message,
                    "locked_at": entry.locked_at if entry else "",
                    "locked_by": entry.locked_by if entry else "",
                }
            )
    return out


@app.post("/api/projects/{project_id}/locks")
def locks_update(project_id: str, body: LockUpdate, request: Request) -> dict[str, Any]:
    """`cdec check --automatic-exceptions locks [--force] [--target …]`.

    Without `force` it only records digests for new locks. With `force` it
    accepts a change to frozen code, so the page names the targets."""
    from typing import cast

    from code_constraints.core.model import Project, SourceLanguage
    from code_constraints.lint.rules.base import RuleContext, RuleSkipped

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _project_config(cfg_dir)
    rule = _lock_rule(cfg_dir)
    if rule is None:
        raise HTTPException(
            status_code=409,
            detail="no `implementation-locks` rule is on. Turn the rule on first.",
        )
    if body.force and not body.targets:
        raise HTTPException(
            status_code=400, detail="name the elements whose change you accept"
        )
    ctx = RuleContext(
        project=Project(source_language=cast(SourceLanguage, cfg.language)),
        has_diff=False,
        source=cfg.source_for("check"),
        language=cfg.language,
        config_dir=cfg_dir,
        reference_path=cfg.reference_path,
    )
    try:
        lines = rule.accept_current_state(ctx, force=body.force, only=body.targets)
    except RuleSkipped as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"lines": [line.strip() for line in lines]}


@app.get("/api/tags")
def tag_catalog(lang: str) -> dict[str, Any]:
    """The constraint tags of one language, for the tag wizard."""
    from code_constraints.core.rules import RULE_CATALOG
    from code_constraints.core.tag_syntax import ENFORCED_BY, TAG_LANGUAGES

    if lang not in TAG_LANGUAGES:
        return {"supported": False, "tags": []}
    return {
        "supported": True,
        "tags": [
            {
                "id": spec.id,
                "summary": spec.summary,
                "targets": sorted(spec.targets),
                "params": list(spec.params),
                "enforced_by": ENFORCED_BY[spec.enforcement],
            }
            for spec in RULE_CATALOG.values()
        ],
    }


@app.post("/api/tags/snippet")
def tag_snippet_endpoint(body: TagSnippetRequest) -> dict[str, str]:
    from code_constraints.core.tag_syntax import tag_snippet

    try:
        return tag_snippet(body.tag, body.lang, body.values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/shims")
def shims_copy(project_id: str, request: Request) -> dict[str, Any]:
    """`cdec update-assets --no-agents`: copy the shim file into the project."""
    from code_constraints.cli.scaffold import ScaffoldError, copy_shims

    _require_local(request)
    cfg_dir = _configured_dir(_registry.project(project_id))
    cfg = _project_config(cfg_dir)
    try:
        written = copy_shims(project_root(cfg_dir), cfg.language, force=True)
    except ScaffoldError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"written": [str(p) for p in written]}


@app.post("/api/projects/{project_id}/ci-scripts")
def ci_scripts(project_id: str, request: Request) -> dict[str, Any]:
    """Write `cdec-ci.sh` and `cdec-ci.bat` into the project root."""
    from code_constraints.cli.scaffold import write_ci_scripts

    _require_local(request)
    written = write_ci_scripts(project_root(_configured_dir(_registry.project(project_id))))
    return {"written": [str(p) for p in written]}


@app.post("/api/projects/{project_id}/journey/migrate", response_model=JourneyStatus)
def journey_migrate(project_id: str, request: Request) -> JourneyStatus:
    """`cdec init --migrate`: fold config.yaml / baseline.yaml / locks.yaml
    into rules.yaml."""
    from code_constraints.cli.scaffold import ScaffoldError, migrate_cdec_config

    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _cdec_dir(info)
    try:
        migrate_cdec_config(cfg_dir)
    except ScaffoldError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return journey_status(project_id)


# ---------- one entry point: the start folder, the folders, the models ----------
#
# `cdec ui` starts with no argument. The home page offers the folder that the
# command ran in, the recent paths, a folder browser and a model file. After
# that, every page names a model the same way, with a model reference:
#
#     code             the source tree, parsed now
#     reference        .cdec/reference.xmi (the goal, when one is open)
#     history:<id>     the model of one history entry
#     proposal:<name>  a model of .cdec/proposals/
#     file:<path>      another model file in .cdec/
#     git:<ref>        the source tree at a git revision
#     upload:<token>   a model file that the user opened in this session


class CodebaseInfo(BaseModel):
    """One codebase of a project, and how to open it (`register_project`)."""

    name: str  # "" for a project with no `project.yaml`
    path: str
    lang: str = ""
    folders: list[str] = []
    error: str = ""


class StartInfo(BaseModel):
    cwd: str
    # The folder that holds `.cdec/`, or the folder that was asked for.
    root: str
    # The language that the files show, for a folder with no project.
    lang: str | None = None
    configured: bool
    codebases: list[CodebaseInfo] = []
    # A fault in `project.yaml`.
    error: str = ""


class FolderEntry(BaseModel):
    name: str
    path: str
    project: bool


class FolderListing(BaseModel):
    path: str
    parent: str | None = None
    roots: list[str]
    folders: list[FolderEntry]


class ModelChoice(BaseModel):
    ref: str
    label: str
    kind: str
    # `target`: where the code goes (a goal, a design). `snapshot`: where it came
    # from. A comparison puts a target on the new side, a snapshot on the old one.
    role: str = ""
    # What the lists of assets show. The dropdowns read `label` only.
    detail: str = ""
    created: str = ""
    classes: int | None = None
    path: str = ""
    # A proposal: True while it waits, the model to compare it with, the classes
    # to show first, and the decision after the review.
    pending: bool = False
    against: str = ""
    focus: list[str] = []
    decision: str = ""
    error: str = ""


class ViewRef(BaseModel):
    target: str
    title: str


class ModelViews(BaseModel):
    """The diagrams that one model has: the branches of the tree in the viewer."""

    ref: str
    classes: int
    packages: bool
    activities: list[str]
    sequences: list[str]
    # The spines to list (tagged `@spine`, or recorded), and True when the spine of
    # every other function can be drawn too.
    spines: list[ViewRef] = []
    functions: bool = False
    components: bool = False
    architecture: bool = False
    # Why a diagram is not there.
    note: str = ""


class PendingProposal(BaseModel):
    ref: str
    modified: str


class ShowRequest(BaseModel):
    show: str = "code"
    against: str = ""


_MAX_FOLDERS = 500
_MAX_MODEL_FILES = 300
# Folders of `.cdec/` whose files are not "other model files": another listing
# covers them, or they are no models.
_NOT_MODEL_FILES = ("history", "proposals", "snapshots", "views", "rules", "cache")
_AGAINST_REF = {"source": "code", "reference": "reference", "none": ""}
# (project id, token) -> (file, name, role). The files are in the cache folder.
_uploads: dict[tuple[str, str], tuple[Path, str, str]] = {}


@app.get("/api/start", response_model=StartInfo)
def start_info(request: Request, path: str = "") -> StartInfo:
    """The project that holds `path`, with its codebases. With no path: the
    project that `cdec ui` ran in, which is the first page."""
    from code_constraints.cli.detect import detect_language

    _require_local(request)
    cwd = Path.cwd()
    asked = Path(path).expanduser().resolve() if path.strip() else cwd.resolve()
    if not asked.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {asked}")
    for folder in (asked, *asked.parents):
        if _is_project(folder):
            break
        if (folder / ".git").exists() or folder == folder.parent:
            return StartInfo(
                cwd=str(cwd),
                root=str(asked),
                lang=detect_language(asked, max_files=_DETECT_MAX_FILES),
                configured=False,
            )
    out = StartInfo(cwd=str(cwd), root=str(folder), configured=True)
    try:
        found = codebases.listing(folder / ".cdec")
    except codebases.CodebaseError as exc:
        out.error = str(exc)
        return out
    for codebase in found:
        row = CodebaseInfo(name=codebase.name, path=str(folder))
        try:
            cfg = load_project_config(codebase.config_dir)
            row.path = codebases.opened_path(codebase.config_dir, cfg.source)
            row.lang = cfg.language
            row.folders = _relative_folders(folder, cfg.source)
        except ConfigError as exc:
            row.error = str(exc)  # The project page names the fault.
        out.codebases.append(row)
    return out


def _is_project(folder: Path) -> bool:
    return any(
        (folder / ".cdec" / name).is_file() for name in (codebases.MASTER_FILENAME, RULES_FILENAME)
    )


@app.get("/api/fs", response_model=FolderListing)
def list_folders(request: Request, path: str = "") -> FolderListing:
    """The folders in `path`, for the folder browser of the home page. With no
    path: the folder that the viewer runs in. It lists names only, and only
    for this machine: the tree of a disk is not for a page in another tab."""
    import os

    _require_local(request)
    folder = Path(path).expanduser() if path.strip() else Path.cwd()
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {folder}")
    folder = folder.resolve()
    try:
        children = sorted(
            (p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: p.name.lower(),
        )
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"cannot read {folder}: {exc}") from exc
    listdrives = getattr(os, "listdrives", None)  # Windows, Python 3.12+
    roots = [*(listdrives() if listdrives else [folder.anchor]), str(Path.home())]
    return FolderListing(
        path=str(folder),
        parent=None if folder.parent == folder else str(folder.parent),
        roots=roots,
        folders=[
            FolderEntry(name=p.name, path=str(p), project=_is_project(p))
            for p in children[:_MAX_FOLDERS]
        ],
    )


async def _save_upload(upload: UploadFile, folder: Path) -> Path:
    """Write an uploaded model file into the cache. The extension chooses the
    codec, so only the two known ones pass."""
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in (".xmi", ".json"):
        raise HTTPException(status_code=400, detail="a model file is a .xmi or a .json file")
    data = await upload.read()
    if not data:
        raise HTTPException(status_code=400, detail="the model file is empty")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex[:12]}{suffix}"
    path.write_bytes(data)
    return path


def _load_model_file(path: Path) -> Any:
    from code_constraints.core.model_io import load_model

    try:
        return load_model(path)
    except Exception as exc:  # malformed XML or JSON of any kind
        raise HTTPException(status_code=400, detail=f"cannot read the model file: {exc}") from exc


@app.post("/api/models/open", response_model=XmiInfo)
async def open_model_file(model: UploadFile = File(...)) -> XmiInfo:
    """Open one model file (`cdec parse --out`, a history entry, a reference)
    as a diagram. It has no source tree, so it gets a synthetic project."""
    path = await _save_upload(model, CACHE_ROOT / "_uploaded")
    try:
        project = _load_model_file(path)
    finally:
        path.unlink(missing_ok=True)
    project_id = "u" + uuid.uuid4().hex[:11]
    _registry.register(
        ProjectInfo(
            id=project_id,
            path=f"uploaded: {model.filename or 'model'}",
            lang=project.source_language,
        )
    )
    return _register_model(project_id, project)


def _register_model(project_id: str, model: Any) -> XmiInfo:
    xmi_id = uuid.uuid4().hex[:12]
    write_project(model, _project_cache(project_id) / f"{xmi_id}.xmi")
    xmi_info = XmiInfo(id=xmi_id, project_id=project_id)
    _registry.register_xmi(xmi_info)
    return xmi_info


def _model_file(info: ProjectInfo, ref: str) -> Path:
    """The file behind a model reference that is a file. A request names an
    entry or a token, never a path."""
    from code_constraints import journal

    kind, _, name = ref.partition(":")
    if kind == "reference":
        path = _cdec_dir(info) / REFERENCE_FILENAME
        if not path.is_file():
            raise HTTPException(status_code=409, detail=f"no reference model at {path}")
        return path
    if kind == "history":
        cfg_dir = _configured_dir(info)
        if name not in {e.id for e in journal.entries(cfg_dir)}:
            raise HTTPException(status_code=404, detail=f"unknown history entry: {name}")
        return journal.model_path(cfg_dir, name)
    if kind == "snapshot":
        cfg_dir = _cdec_dir(info)
        if snapshots.find(cfg_dir, name) is None:
            raise HTTPException(status_code=404, detail=f"unknown snapshot: {name}")
        return snapshots.model_path(cfg_dir, name)
    if kind == "proposal":
        item = _proposal(_cdec_dir(info), name)
        if item is None:
            raise HTTPException(status_code=404, detail=f"unknown proposal: {name}")
        return item.path
    if kind == "file":
        cfg_dir = _cdec_dir(info)
        found = next((p for p in _model_files(cfg_dir) if _in_config(cfg_dir, p) == name), None)
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown model file: {name}")
        return found
    if kind == "upload" and (info.id, name) in _uploads:
        return _uploads[(info.id, name)][0]
    raise HTTPException(status_code=404, detail=f"unknown model: {ref}")


def _proposal(cfg_dir: Path, name: str) -> proposals.Proposal | None:
    """The proposal to look at. A decision moves the file to `reviewed/`, and the
    step of a review, or an open tab, still has the name from before."""
    return proposals.find(cfg_dir, name) or proposals.find(
        cfg_dir, f"{proposals.REVIEWED_DIRNAME}/{name}"
    )


def _in_config(cfg_dir: Path, path: Path) -> str:
    return path.relative_to(cfg_dir).as_posix()


def _model_files(cfg_dir: Path) -> list[Path]:
    """The other model files in `.cdec/`: a snapshot or a target that a person
    or an agent put there. A `.json` file counts when it has `packages`."""
    if not cfg_dir.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(cfg_dir.rglob("*")):
        relative = path.relative_to(cfg_dir)
        if (
            path.suffix.lower() not in (".xmi", ".json")
            or not path.is_file()
            or relative.parts[0] in _NOT_MODEL_FILES
            or relative.as_posix() == REFERENCE_FILENAME
        ):
            continue
        if path.suffix.lower() == ".json" and not _is_model_json(path):
            continue
        found.append(path)
        if len(found) == _MAX_MODEL_FILES:
            break  # ponytail: a cap, not paging. A folder with more is not a list to read.
    return found


def _is_model_json(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "packages" in data


def _modified(path: Path) -> str:
    from datetime import datetime

    moment = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    return moment.replace(microsecond=0).isoformat()


def _proposal_choice(cfg_dir: Path, item: proposals.Proposal) -> ModelChoice:
    """One proposal for the lists. A file that cannot be read stays in the list
    with the reason, so the user can see it and set it aside."""
    choice = ModelChoice(
        ref=f"proposal:{item.name}",
        label=item.path.stem,
        kind="proposal",
        role="target",
        created=item.modified,
        path=item.path.relative_to(project_root(cfg_dir)).as_posix(),
        pending=not item.reviewed,
        against=_AGAINST_REF[item.against],
        focus=item.focus,
        decision=item.decision,
    )
    try:
        model = _load_model_file(item.path)
    except HTTPException as exc:
        choice.error = str(exc.detail)
        return choice
    choice.classes = sum(1 for _ in model.iter_classes())
    if model.info is not None:
        choice.label = model.info.title or choice.label
        choice.detail = model.info.rationale
    return choice


def _snapshot_choice(cfg_dir: Path, snap: snapshots.Snapshot) -> ModelChoice:
    where = " · ".join(x for x in (snap.branch, snap.commit[:7]) if x)
    return ModelChoice(
        ref=f"snapshot:{snap.id}",
        label=snap.name,
        kind="snapshot",
        role="snapshot",
        detail=f"{where} · fingerprint {snap.fingerprint}" if where else f"fingerprint {snap.fingerprint}",
        created=snap.created,
        classes=snap.classes,
        path=snapshots.model_path(cfg_dir, snap.id).relative_to(project_root(cfg_dir)).as_posix(),
    )


def _file_role(model: Any) -> str:
    """A design is where the code must go, so a comparison shows it as the new side."""
    from code_constraints.core.provenance import DESIGN

    return "target" if model.info is not None and model.info.kind == DESIGN else "snapshot"


def _file_choice(cfg_dir: Path, path: Path) -> ModelChoice:
    name = _in_config(cfg_dir, path)
    choice = ModelChoice(
        ref=f"file:{name}",
        label=name,
        kind="file",
        role="snapshot",
        created=_modified(path),
        path=path.relative_to(project_root(cfg_dir)).as_posix(),
    )
    try:
        model = _load_model_file(path)
    except HTTPException as exc:
        choice.error = str(exc.detail)
        return choice
    choice.classes = sum(1 for _ in model.iter_classes())
    choice.role = _file_role(model)
    if choice.role == "target":
        choice.detail = model.info.rationale
    return choice


def _model_of(info: ProjectInfo, ref: str, step: str = "diagrams") -> Any:
    """The model behind a model reference. `step` is the step that asks for the
    code: its folder is the one to parse."""
    if ref == "code":
        return _snapshot(info.lang, _scope_dir(info, step))
    if ref.startswith("git:"):
        source = SourceTree.of(_scope_dir(info, step))
        try:
            repo = Repo(source.root, search_parent_directories=True)
        except InvalidGitRepositoryError as exc:
            raise HTTPException(status_code=400, detail=f"not a git repo: {source}") from exc
        # The project can be a folder inside the repository.
        top = Path(repo.working_tree_dir or source.root).resolve()
        subpath = source.root.relative_to(top)
        with tempfile.TemporaryDirectory(prefix="cdec-model-") as tmp:
            tree = _checkout(repo, ref[4:], Path(tmp) / "tree")
            model = _parse_or_empty(info.lang, source.rebase(top, tree))
            model.info = revision_info(repo, ref[4:], subpath.as_posix())
            return model
    return _load_model_file(_model_file(info, ref))


@app.get("/api/projects/{project_id}/models", response_model=list[ModelChoice])
def model_choices(project_id: str) -> list[ModelChoice]:
    """Every model of the project that a page can show, check or compare."""
    from code_constraints import journal

    info = _registry.project(project_id)
    opened = Path(info.path)
    out = [
        ModelChoice(
            ref="code",
            label="The code of today",
            kind="code",
            path=str(_scope_dir(info, "diagrams")) if opened.is_dir() else "",
        )
    ]
    rules_file = _rules_yaml(info)
    if rules_file is not None:
        cfg_dir = rules_file.parent
        history = journal.entries(cfg_dir)
        reference = cfg_dir / REFERENCE_FILENAME
        if reference.is_file():
            goal = journal.open_goal(history)
            recorded = next((e for e in reversed(history) if e.reference), None)
            out.append(
                ModelChoice(
                    ref="reference",
                    label=f"The goal: {goal.title}" if goal else "The reference model",
                    kind="reference",
                    role="target" if journal.reference_is_target(cfg_dir, reference) else "snapshot",
                    detail=goal.note if goal else "",
                    created=_modified(reference),
                    classes=recorded.stats.get("classes") if recorded else None,
                    path=reference.relative_to(project_root(cfg_dir)).as_posix(),
                )
            )
        out.extend(
            ModelChoice(
                ref=f"history:{e.id}",
                label=f"{e.created[:10]} {e.kind}: {e.title}",
                kind="history",
                role="target" if e.kind == "goal" else "snapshot",
                detail=e.note,
                created=e.created,
                classes=e.stats.get("classes"),
                path=journal.model_path(cfg_dir, e.id).relative_to(project_root(cfg_dir)).as_posix(),
            )
            for e in reversed(history)
        )
    if opened.is_dir():
        # A proposal and a snapshot can come before `cdec init`, so this needs
        # no rules.yaml.
        cfg_dir = _cdec_dir(info)
        out.extend(_snapshot_choice(cfg_dir, s) for s in snapshots.listing(cfg_dir))
        for reviewed in (False, True):
            out.extend(
                _proposal_choice(cfg_dir, item)
                for item in proposals.listing(cfg_dir, reviewed=reviewed)
            )
        out.extend(_file_choice(cfg_dir, path) for path in _model_files(cfg_dir))
    out.extend(
        ModelChoice(ref=f"upload:{token}", label=f"File: {name}", kind="file", role=role)
        for (pid, token), (_path, name, role) in _uploads.items()
        if pid == project_id
    )
    try:
        out.extend(
            ModelChoice(ref=f"git:{r}", label=f"git: {r}", kind="git", role="snapshot")
            for r in list_refs(project_id)
        )
    except HTTPException:
        pass  # Not in a git repository: no revision to offer.
    return out


@app.get("/api/projects/{project_id}/models/views", response_model=ModelViews)
def model_views(project_id: str, ref: str = "code") -> ModelViews:
    """The diagrams that one model has, each one to show alone."""
    from code_constraints.web.behaviour import behaviour_views

    model = _model_of(_registry.project(project_id), ref)
    return ModelViews(
        ref=ref,
        classes=sum(1 for _ in model.iter_classes()),
        packages=bool(model.packages),
        activities=[a.name for a in model.activities],
        sequences=[s.name for s in model.sequences],
        **behaviour_views(project_id, ref),
    )


@app.post("/api/projects/{project_id}/models/upload", response_model=ModelChoice)
async def model_upload(
    project_id: str, request: Request, model: UploadFile = File(...)
) -> ModelChoice:
    """Add a model file to the models of the project, for this session."""
    _require_local(request)
    _registry.project(project_id)
    path = await _save_upload(model, _project_cache(project_id) / "uploads")
    try:
        role = _file_role(_load_model_file(path))
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    name = Path(model.filename or path.name).name
    _uploads[(project_id, path.stem)] = (path, name, role)
    return ModelChoice(ref=f"upload:{path.stem}", label=f"File: {name}", kind="file", role=role)


@app.post("/api/projects/{project_id}/models/show", response_model=XmiInfo)
def model_show(project_id: str, body: ShowRequest) -> XmiInfo:
    """One model as a diagram. With `against`, the diagram has the diff
    colours of the change from that model: green is in `show` only, red is in
    `against` only."""
    return _register_model(
        project_id, _shown_model(_registry.project(project_id), body.show, body.against)
    )


def _shown_model(
    info: ProjectInfo, show: str, against: str, full: dict[tuple[str, str], Any] | None = None
) -> Any:
    """The model that `model_show` draws. A review checks its steps on it, and
    keeps the models in `full`, by their reference and their scope."""
    # A proposal is compared with the code of the step that proposes.
    step = "proposals" if "proposal:" in (show[:9], against[:9]) else "diagrams"
    full = {} if full is None else full

    model = _full_model(info, show, step, full)
    if against:
        try:
            model = diff_projects(_full_model(info, against, step, full), model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return model


def _full_model(info: ProjectInfo, ref: str, step: str, full: dict[tuple[str, str], Any]) -> Any:
    if (ref, step) not in full:
        full[ref, step] = _model_of(info, ref, step)
    return full[ref, step]


@app.get("/api/projects/{project_id}/proposals", response_model=list[PendingProposal])
def pending_proposals(project_id: str) -> list[PendingProposal]:
    """The proposals that wait for a review. The viewer polls this while a
    project is open, so it reads the folder and no model."""
    info = _registry.project(project_id)
    if not Path(info.path).is_dir():
        return []
    return [
        PendingProposal(ref=f"proposal:{p.name}", modified=f"{p.mtime_ns}")
        for p in proposals.listing(_cdec_dir(info))
    ]


@app.post("/api/projects/{project_id}/proposals/{name}/review", status_code=204)
def review_proposal(
    project_id: str, name: str, body: ProposalDecision, request: Request
) -> Response:
    """Decide on a waiting proposal. `accepted` makes it the goal, as "Set as
    goal" does. Both decisions move the file to `.cdec/proposals/reviewed/`."""
    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _cdec_dir(info)
    _timeline_call(
        lambda: timeline_ops.review(
            cfg_dir, name, body.decision, title=body.title, note=body.note,
            code=_scope_dir(info, "proposals"),
        )
    )
    return Response(status_code=204)


# ---------- the Timeline: snapshots, plans, and the plan lock ----------
#
# The main line of the Timeline is the snapshot collection. A plan is a
# proposal: it starts from a snapshot (`base`) and ends in the snapshot where
# the code reached it (`merged`). A locked plan is the goal, and the rule
# `locked-plan` makes `cdec check` fail until the code matches it. The Stop
# hook of the coding agent (`agent_hook.py`) runs that check.

# The lock rule and every edit below are in `timeline.py`, shared with the CLI
# and the MCP server.


class TimelinePlan(ModelChoice):
    # The name of the proposal file, as `proposals.find` accepts it.
    name: str = ""
    base: str = ""
    merged: str = ""
    locked: bool = False
    # The plan that this plan revises. "" for a first plan.
    parent: str = ""


class TimelineInfo(BaseModel):
    # Oldest first.
    snapshots: list[SnapshotInfo]
    plans: list[TimelinePlan]
    # True when the project has a rules.yaml: a lock needs one.
    configured: bool
    # False when the rules are in `.cdec/rules/`: the tool cannot add the lock rule.
    rules_editable: bool
    # The Stop hook of the coding agent is in `.claude/settings.local.json`.
    hook: bool
    hook_file: str
    # The git commit of the project now, and True when the newest snapshot
    # does not have it. Until then the newest snapshot is the code of today.
    head: str = ""
    new_commit: bool = False
    # True when the rules or the locks changed after the newest snapshot.
    new_rules: bool = False


class EpochRequest(BaseModel):
    # A snapshot id, or "" to start at the oldest snapshot.
    snapshot: str = ""


class PlanChange(BaseModel):
    name: str
    # A snapshot id. "" removes the field; None keeps it.
    base: str | None = None
    merged: str | None = None
    # A new name of the plan. None keeps it.
    title: str | None = None


class PlanSave(BaseModel):
    # The plan that the draft revises. "" adds a new plan.
    name: str = ""
    title: str = ""
    # The snapshot that a new plan starts from.
    base: str = ""
    # The editor JSON of the model.
    model: dict[str, Any]


class PlanSaved(BaseModel):
    name: str


class Rollback(BaseModel):
    snapshot: str
    # Also make the snapshot the reference.
    reference: bool = False


class Restart(BaseModel):
    # Also delete every plan.
    plans: bool = True
    # Also clear the decision log (`.cdec/history/`).
    log: bool = False


class PlanLock(BaseModel):
    name: str
    title: str = ""
    note: str = ""
    # Also put the Stop hook in place.
    hook: bool = True


class HookSwitch(BaseModel):
    on: bool


def _timeline_dir(info: ProjectInfo) -> Path:
    return _cdec_dir(info)


def _timeline(info: ProjectInfo) -> TimelineInfo:
    from code_constraints import agent_hook

    cfg_dir = _timeline_dir(info)
    state = timeline_ops.state(cfg_dir)
    plans = []
    for item in state.plans:
        choice = _proposal_choice(cfg_dir, item)
        if item.proposed:
            choice.created = item.proposed
        plans.append(
            TimelinePlan(
                **choice.model_dump(),
                name=item.name,
                base=item.base,
                merged=item.merged,
                locked=item.locked,
                parent=item.parent,
            )
        )
    return TimelineInfo(
        snapshots=_snapshot_rows(info, state.snapshots),
        plans=plans,
        configured=state.configured,
        rules_editable=state.rules_editable,
        hook=state.hook,
        hook_file=agent_hook.SETTINGS.as_posix(),
        head=state.head,
        new_commit=state.new_commit,
        new_rules=state.new_rules,
    )


@app.get("/api/projects/{project_id}/timeline", response_model=TimelineInfo)
def timeline(project_id: str) -> TimelineInfo:
    """The snapshots and the plans of the project. Reads files only."""
    return _timeline(_registry.project(project_id))


@app.put("/api/projects/{project_id}/timeline/epoch", response_model=TimelineInfo)
def timeline_epoch(project_id: str, body: EpochRequest, request: Request) -> TimelineInfo:
    """Start the Timeline at one snapshot. The older snapshots stay."""
    _require_local(request)
    info = _registry.project(project_id)
    _timeline_call(lambda: timeline_ops.set_epoch(_timeline_dir(info), body.snapshot))
    return _timeline(info)


@app.patch("/api/projects/{project_id}/plan", response_model=TimelineInfo)
def plan_change(project_id: str, body: PlanChange, request: Request) -> TimelineInfo:
    """Move the start (`base`) or the end (`merged`) of a plan to a snapshot."""
    _require_local(request)
    info = _registry.project(project_id)
    _timeline_call(
        lambda: timeline_ops.edit_plan(
            _timeline_dir(info), body.name, base=body.base, merged=body.merged, title=body.title
        )
    )
    return _timeline(info)


@app.post("/api/projects/{project_id}/plans", response_model=PlanSaved)
def plan_save(project_id: str, body: PlanSave, request: Request) -> PlanSaved:
    """Save a plan that the editor drew: a new plan, or a revision of a plan.
    The lock of a locked plan moves to its revision."""
    _require_local(request)
    info = _registry.project(project_id)
    try:
        model = project_from_json(body.model)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid model JSON: {exc}") from exc
    saved = _timeline_call(
        lambda: timeline_ops.save_plan(
            _timeline_dir(info), model, name=body.name, title=body.title, base=body.base,
            code=_scope_dir(info, "proposals"),
        )
    )
    return PlanSaved(name=saved.name)


@app.delete("/api/projects/{project_id}/plan", response_model=TimelineInfo)
def plan_delete(project_id: str, name: str, request: Request) -> TimelineInfo:
    """Delete a plan. The lock of a locked plan goes with it; the goal stays."""
    _require_local(request)
    info = _registry.project(project_id)
    _timeline_call(lambda: timeline_ops.delete_plan(_timeline_dir(info), name))
    return _timeline(info)


@app.post("/api/projects/{project_id}/timeline/rollback", response_model=TimelineInfo)
def timeline_rollback(project_id: str, body: Rollback, request: Request) -> TimelineInfo:
    """Go back to a snapshot: the snapshots after it go. A plan that started or
    ended in one of them falls back to the line as it is now."""
    _require_local(request)
    info = _registry.project(project_id)
    _timeline_call(
        lambda: timeline_ops.rollback(_timeline_dir(info), body.snapshot, reference=body.reference)
    )
    return _timeline(info)


@app.post("/api/projects/{project_id}/timeline/restart", response_model=TimelineInfo)
def timeline_restart(project_id: str, body: Restart, request: Request) -> TimelineInfo:
    """Start the tracking again: delete every snapshot, and on request every
    plan and the decision log. The code of today is then the first snapshot.
    The reference and the rules stay."""
    _require_local(request)
    info = _registry.project(project_id)
    model = _parse(info.lang, _scope_dir(info, "snapshots"))
    _timeline_call(
        lambda: timeline_ops.restart(_timeline_dir(info), model, plans=body.plans, log=body.log)
    )
    return _timeline(info)


@app.post("/api/projects/{project_id}/plan/lock", response_model=TimelineInfo)
def plan_lock(project_id: str, body: PlanLock, request: Request) -> TimelineInfo:
    """Lock a plan: it becomes the goal, the rule `locked-plan` holds the code
    to it, and the Stop hook makes the coding agent run `cdec check`. One plan
    is locked at a time, because the goal is one model."""
    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _configured_dir(info)
    _timeline_call(
        lambda: timeline_ops.lock_plan(
            cfg_dir, body.name, title=body.title, note=body.note, hook=body.hook,
            code=_scope_dir(info, "proposals"),
        )
    )
    return _timeline(info)


@app.post("/api/projects/{project_id}/plan/unlock", response_model=TimelineInfo)
def plan_unlock(project_id: str, body: PlanChange, request: Request) -> TimelineInfo:
    """Unlock a plan. The rule `locked-plan` goes. The plan stays the goal,
    and the Stop hook stays: it runs every rule, not only the plan."""
    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _configured_dir(info)
    _timeline_call(lambda: timeline_ops.unlock_plan(cfg_dir, body.name))
    return _timeline(info)


@app.put("/api/projects/{project_id}/agent-hook", response_model=TimelineInfo)
def agent_hook_switch(project_id: str, body: HookSwitch, request: Request) -> TimelineInfo:
    """Put the Stop hook of the coding agent in place, or remove it."""
    _require_local(request)
    info = _registry.project(project_id)
    cfg_dir = _configured_dir(info)
    _timeline_call(lambda: timeline_ops.set_hook(cfg_dir, body.on))
    return _timeline(info)


class CheckRun(BaseModel):
    """The options of `cdec check`, with model references for the two models."""

    subject: str = "code"
    baseline: str = "reference"
    fail_on: str = "error"
    rules_files: list[str] = []
    bypass_locks: bool = False
    bypass_reason: str = ""


def _check_command(cfg_dir: Path, info: ProjectInfo, body: CheckRun) -> str:
    """The `cdec check` command line of a run, or "" when the CLI has none:
    the CLI checks the source tree, not a model."""
    import shlex

    if body.subject != "code":
        return ""
    args = ["cdec", "check"]
    cdec_dir = codebases.home(cfg_dir)
    if cdec_dir.resolve() != (Path.cwd() / ".cdec").resolve():
        args += ["--config", str(cdec_dir)]
    if info.codebase and len(codebases.listing(cdec_dir)) > 1:
        args += ["--codebase", info.codebase]
    if body.fail_on != "error":
        args += ["--fail-on", body.fail_on]
    for name in body.rules_files:
        args += ["-R", name]
    if body.baseline.startswith("git:"):
        args += ["--base-ref", body.baseline[4:]]
    elif body.baseline != "reference":
        args += ["--reference", str(_model_file(info, body.baseline))]
    if body.bypass_locks:
        args += ["--bypass-locks"]
        if body.bypass_reason:
            args += ["--bypass-reason", body.bypass_reason]
    return shlex.join(args) if os.name != "nt" else subprocess.list2cmdline(args)


@app.post("/api/projects/{project_id}/check")
def check_run(project_id: str, body: CheckRun) -> dict[str, Any]:
    """`cdec check`: the same library call, the same report, the same exit
    code. It writes nothing. `subject` and `baseline` are model references:
    the code against the reference is the run of the CLI."""
    import time
    from datetime import datetime

    from code_constraints.lint.config import available_rule_files, load_rules
    from code_constraints.lint.pipeline import run_check
    from code_constraints.lint.rules.base import Severity

    info = _registry.project(project_id)
    cfg_dir = _configured_dir(info)
    if body.fail_on not in ("error", "warning", "none"):
        raise HTTPException(status_code=400, detail="fail_on must be error, warning or none")
    if body.bypass_locks and not body.bypass_reason.strip():
        raise HTTPException(status_code=400, detail="give the reason for the bypass of the locks")
    cfg = _project_config(cfg_dir)
    loaded = _journey_call(lambda: load_rules(cfg_dir, body.rules_files or None))
    base_ref = body.baseline[4:] if body.baseline.startswith("git:") else None
    reference = None if base_ref or body.baseline == "reference" else _model_file(info, body.baseline)
    started = time.perf_counter()
    if body.subject == "code":
        source = cfg.source_for("check")
        head = _parse(cfg.language, source)
    else:
        head, source = _model_of(info, body.subject), None
    try:
        report = _journey_call(
            lambda: run_check(
                head,
                loaded.rules,
                cfg,
                source=source,
                language=cfg.language,
                reference=reference,
                base_ref=base_ref,
                repo=project_root(cfg_dir),
                bypass_locks=body.bypass_locks,
                bypass_reason=body.bypass_reason,
            )
        )
    except (InvalidGitRepositoryError, GitCommandError, ODBError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"cannot read git ref {base_ref!r}: {exc}") from exc
    failed = report.has_failures(Severity(body.fail_on))
    return {
        "passed": not failed,
        "exit_code": 1 if failed else 0,
        "fail_on": body.fail_on,
        "report": report.to_json(),
        "human": report.to_human(),
        "command": _check_command(cfg_dir, info, body),
        "cwd": str(Path.cwd()),
        # Only the code against the reference has the keys of `cdec check`, so
        # only that run accepts an issue.
        "acceptable": body.subject == "code" and body.baseline == "reference",
        "rules": [
            {"id": r.rule_id, "type": r.type_name, "severity": r.severity.value}
            for r in loaded.rules
        ],
        "rule_files": [p.stem for p in available_rule_files(cfg_dir)],
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _record_rule_change(cfg_dir: Path, title: str) -> None:
    timeline_ops.record_rule_change(cfg_dir, title)


# ---------- behaviour views (the Diagrams page) ----------

from code_constraints.web.behaviour import router as _behaviour_router

app.include_router(_behaviour_router)

# ---------- the review that an agent shows ----------

from code_constraints.web.review import router as _review_router

app.include_router(_review_router)

from code_constraints.web.saved import router as _saved_router

app.include_router(_saved_router)


# ---------- static SPA mount ----------


class _NoCacheStaticFiles(StaticFiles):
    """Serve the SPA bundle with caching disabled.

    The default ``StaticFiles`` lets the browser cache ``index.html`` (via
    ETag/Last-Modified) and reuse it without revalidating. After a rebuild the
    hashed asset filenames change, but a stale cached ``index.html`` keeps
    pointing at the *old* hashes — the classic "my latest change isn't there"
    symptom. This is a local dev/inspection tool, so the cost of never caching
    is negligible; we force a fresh fetch every time.
    """

    def is_not_modified(self, response_headers: Headers, request_headers: Headers) -> bool:
        # Never answer with a 304 — always send the current bytes.
        return False

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response


# A source checkout (editable install, `make serve`) has the built SPA at
# ``frontend/dist``; an installed wheel carries it as package data at
# ``web/_static``. The checkout wins, so a stale embedded copy never shadows a
# fresh `npm run build`.
_here = Path(__file__).resolve()
_frontend_dist = next(
    (d for d in (_here.parents[3] / "frontend" / "dist", _here.parent / "_static") if d.exists()),
    None,
)
# What to do when this install has no web UI. The build hook (hatch_build.py)
# puts the UI in every package, so only a package built with
# CDEC_SKIP_UI_BUILD=1, or a checkout with no `npm run build`, gets here.
NO_UI_HELP = (
    "This cdec install has no web UI: the API works, the pages do not. "
    "To fix it, install the released package: "
    "pip install --upgrade --force-reinstall code-constraints. "
    "In a clone of the repository, run: cd frontend && npm install && npm run build."
)

if _frontend_dist is not None:
    app.mount("/", _NoCacheStaticFiles(directory=str(_frontend_dist), html=True), name="spa")
else:
    from fastapi.responses import HTMLResponse

    @app.get("/", response_class=HTMLResponse)
    def _placeholder() -> str:
        return (
            "<!doctype html><meta charset=utf-8><title>cdec: no web UI</title>"
            "<body style='font:16px system-ui;max-width:42rem;margin:3rem auto;line-height:1.5'>"
            "<h1>The web UI is not installed</h1>"
            "<p>This cdec install has no web UI. The API works: see "
            "<a href='/api/docs'>/api/docs</a>.</p>"
            "<p>Install the released package:</p>"
            "<pre>pip install --upgrade --force-reinstall code-constraints</pre>"
            "<p>In a clone of the repository, build the UI:</p>"
            "<pre>cd frontend\nnpm install\nnpm run build</pre>"
        )
