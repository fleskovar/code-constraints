"""Save a walkthrough into the documentation, and show it again later.

A saved walkthrough has the text and the code that the user saw. It has no
diagram: each step names a full model and what to show of it, and the diagram is
made from them at each load. So there is one model for each point in time, and
the walkthrough, the Timeline and the Diagrams page use the same one.

`_give_home` finds the model of each reference a place that stays. The code that
the user saw, and a commit, are a snapshot of the Timeline: one that is there, or
a new one. A plan and a goal are files already, and their fingerprint finds them
after they move. The push kept the full models (`review.Sources`), so an edit
between the push and the save changes nothing.

The commit is a label: it says which version of the project the document is
about. `differs` names the files that this commit has in another form.
"""

from __future__ import annotations

import glob
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ValidationError

from code_constraints import snapshots, timeline, walkthroughs
from code_constraints.diagrams import snapshot_diagrams
from code_constraints.web import desktop, extracts
from code_constraints.web import review as live

router = APIRouter()


class WalkthroughInfo(BaseModel):
    id: str
    title: str
    created: str
    author: str
    commit: str
    steps: int
    # Relative to the project folder.
    file: str
    replaces: str = ""
    replaced_by: live.Seen | None = None


class Document(live.Review):
    """A saved walkthrough, in the shape of a review. `steps[n].drawing` is an
    index of `drawings`: the full diagrams. The page applies the `focus` of a class
    diagram. One of the last reviews (`review:<id>`) is a document too, with no commit."""

    record: live.Record
    drawings: list[dict[str, Any]]


# ---------- save ----------


def _refused(text: str) -> HTTPException:
    return HTTPException(status_code=409, detail=text)


@router.post("/api/projects/{project_id}/review/save")
def save_review(project_id: str, request: Request) -> dict[str, Any]:
    """Keep the review as a file of the documentation, as the user saw it."""
    from git import InvalidGitRepositoryError, Repo

    from code_constraints.core.codebases import project_root
    from code_constraints.web.app import _cdec_dir, _registry, _require_local

    _require_local(request)
    info = _registry.project(project_id)
    with live._lock:  # a push writes the review and its sources
        review = live._load(project_id)
        sources, code = live._sources(project_id)
    if review is None:
        raise HTTPException(status_code=404, detail="no review: nothing was shown yet")
    config = _cdec_dir(info)
    try:
        with Repo(info.path, search_parent_directories=True) as repo:
            sha = repo.head.commit.hexsha
            branch = "" if repo.head.is_detached else str(repo.active_branch)
            differs = _differs(review, repo, project_root(config).resolve())
    except InvalidGitRepositoryError as exc:
        raise _refused("the project is not in a git repository, and a saved walkthrough names a commit") from exc
    except ValueError as exc:
        raise _refused("the repository has no commit yet, and a saved walkthrough names one") from exc
    home, models = _give_home(info, config, review, sources, code)

    item = walkthroughs.save(
        config,
        walkthroughs.Walkthrough(
            id=review.saved, title=review.title, created="", commit=sha, branch=branch, differs=differs,
            replaces=review.replaces.ref if review.replaces else "",
            comments=[
                {k: v for k, v in c.model_dump(include={"step", "step_title", "about", "text"}).items() if v}
                for c in review.comments
            ],
            models=models,
            steps=[_readable(s, home) for s in review.steps],
        ),
    )

    def mark(now: live.Review) -> None:
        now.saved = item.id
        # A push or a comment can come while the save runs.
        now.is_saved = (now.seq, now.comments) == (review.seq, review.comments)

    now = live._change(project_id, request, mark)
    return {
        "id": item.id, "commit": sha, "differs": differs, "review": now.model_dump(),
        "files": _to_commit(config, item),
    }


def _give_home(
    info: Any, config: Path, review: live.Review, sources: live.Sources, code: Any
) -> tuple[dict[str, str], dict[str, str]]:
    """The name that stays for each model of the steps, and the fingerprints."""
    from git import Repo

    from code_constraints.web.app import _model_of, _timeline_call

    home: dict[str, str] = {}
    prints: dict[str, str] = {}
    refs = [r for s in review.steps if s.diagram != "code" for r in (s.model, s.against) if r]
    # What can refuse comes first: a save that fails adds no snapshot.
    versions = [r for r in dict.fromkeys(refs) if r == "code" or r.startswith(("git:", "rev:"))]
    for ref in dict.fromkeys(refs):
        if ref in versions:
            if ref == "code" and code is None:
                raise _refused("the model of the code is not in the cache. Show the walkthrough again, then save it.")
            continue
        kind, _, name = ref.partition(":")
        if kind == "snapshot":
            snap = snapshots.find(config, name)
            fingerprint, stays = (snap.fingerprint, ref) if snap else ("", "")
        else:
            fingerprint = sources.models.get(ref, "")
            found = timeline.find_model(config, ref, fingerprint) if fingerprint else None
            stays = found[0] if found else ""
        if not stays:
            raise _refused(
                f"{ref} is not a model that stays: it changed after you saw it, or it has no file in "
                f"{config}. Put a plan there with `cdec propose`, compare with git:<ref> in place of a view, "
                "show the walkthrough again, and then save it."
            )
        home[ref], prints[stays] = stays, fingerprint
    for ref in versions:
        at, current = None, False
        if ref == "code":
            model, current = code, sources.stamp == live._stamp(info)
            if current:  # A commit can be new since the push: read git again.
                model.info = None
        else:
            model = _model_of(info, f"git:{ref[4:]}")
            with Repo(info.path, search_parent_directories=True) as repo:
                at = repo.commit(ref[4:]).committed_datetime
        shown = sources.diagrams.get(ref, {})
        snap = _timeline_call(partial(timeline.keep_snapshot, config, model, shown, at=at, current=current))
        home[ref] = f"snapshot:{snap.id}"
        prints[home[ref]] = snap.fingerprint
    return home, prints


def _to_commit(config: Path, item: walkthroughs.Walkthrough) -> list[str]:
    """The walkthrough and the models that it names, when git does not have them.
    Also a file that git ignores: without it, the next reader sees no diagram."""
    from git import Repo

    files = [walkthroughs.path_of(config, item.id)]
    for ref, fingerprint in item.models.items():
        found = _model_path(config, ref, fingerprint)
        # With the notes of the model: <id>.yaml, <id>.diagrams.json, <file>.review.yaml
        files += sorted(found.parent.glob(f"{glob.escape(found.stem)}.*")) if found else []
    with Repo(config, search_parent_directories=True) as repo:
        top = Path(repo.working_tree_dir or config)
        out = repo.git.status("--porcelain", "-z", "-uall", "--ignored", "--no-renames", "--", *map(str, dict.fromkeys(files)))
    return [str(top / line[3:]) for line in out.split("\0") if line]


def _readable(step: live.ShownStep, home: dict[str, str]) -> dict[str, Any]:
    """A step for a person, or an agent, that reads the YAML file. The text of
    the code is in it: the file must make sense without the viewer."""
    data = step.model_dump(include=set(live.ReviewStep.model_fields), exclude_defaults=True)
    if step.diagram != "code":
        data |= {k: home[r] for k, r in (("model", step.model), ("against", step.against)) if r}
    extracts = [
        {
            **e.model_dump(include={"symbol", "file", "lines", "at", "start", "mark"}, exclude_defaults=True),
            "text": "\n".join("".join(part[1] for part in row) for row in e.rows),
        }
        for e in step.code
    ]
    body = [b if isinstance(b, str) else extracts[b] for b in step.body]
    data["note"] = body[0] if len(body) == 1 and isinstance(body[0], str) else body
    if step.lines != "structure":  # effects: what a file with no `lines` means
        data.pop("lines", None)
    order = ("title", "diagram", "model", "against", "target", "lines", "focus", "highlight", "see", "note")
    return {k: data[k] for k in order if data.get(k)}


def _differs(review: live.Review, repo: Any, root: Path) -> list[str]:
    """The files whose code the user saw, and that HEAD has in another form."""
    top = Path(repo.working_tree_dir or root).resolve()
    out: list[str] = []
    for shown in (e for s in review.steps for e in s.code if e.at == "code"):
        path = (root / shown.file).resolve()
        try:
            blob = repo.head.commit.tree / path.relative_to(top).as_posix()
            text = blob.data_stream.read().decode("utf-8-sig", errors="replace")
        except (KeyError, ValueError):  # a new file, or a file of another repository
            text = ""
        # The white space does not count: an extract has no indentation.
        lines = [" ".join(line.split()) for line in text.splitlines()]
        wanted = [" ".join("".join(part[1] for part in row).split()) for row in shown.rows]
        if not any(lines[i : i + len(wanted)] == wanted for i in range(len(lines) - len(wanted) + 1)):
            out.append(shown.file)
    return sorted(set(out))


# ---------- list and open ----------


@router.get("/api/projects/{project_id}/walkthroughs", response_model=list[WalkthroughInfo])
def list_walkthroughs(project_id: str, text: str = "") -> list[WalkthroughInfo]:
    """The saved walkthroughs, newest first. Reads the files only."""
    from code_constraints.core.codebases import project_root
    from code_constraints.web.app import _cdec_dir, _registry

    config = _cdec_dir(_registry.project(project_id))
    every = walkthroughs.listing(config)
    found = {w.id for w in walkthroughs.listing(config, text)} if text.strip() else {w.id for w in every}
    later = {w.replaces: w for w in reversed(every) if w.replaces}
    root = project_root(config)
    return [
        WalkthroughInfo(
            id=w.id, title=w.title, created=w.created, author=w.author, commit=w.commit,
            steps=len(w.steps), replaces=w.replaces, replaced_by=_seen(later.get(w.id)),
            file=walkthroughs.path_of(config, w.id).relative_to(root).as_posix(),
        )
        for w in every if w.id in found
    ]


def _seen(item: walkthroughs.Walkthrough | None) -> live.Seen | None:
    return live.Seen(ref=item.id, title=item.title, created=item.created) if item else None


@router.get("/api/projects/{project_id}/walkthroughs/{name}", response_model=Document)
def get_walkthrough(project_id: str, name: str, request: Request) -> Document:
    """A saved walkthrough, as it was. It holds source code, so a page of
    another site must not read it."""
    from code_constraints.web.app import _cdec_dir, _registry, _require_local

    _require_local(request)
    info = _registry.project(project_id)
    if name.startswith("review:"):
        review, drawings = live.past(project_id, name.partition(":")[2])
        record = live.Record(id=name, created=review.answered or review.shown, author="", commit="")
        return Document(**{**dict(review), "record": record}, drawings=drawings)
    config = _cdec_dir(info)
    # A fault here gives the near names.
    item = walkthroughs.find(config, live._seen(project_id, name).ref)
    if item is None:
        raise HTTPException(status_code=404, detail=f"{name} is not a walkthrough")
    maker = _Maker(config, item.models)
    try:
        return Document(
            title=item.title, seq=1, step=1,
            steps=[_shown(project_id, step, maker) for step in item.steps],
            comments=[
                live.Comment(id=n, created=item.created, read=True, **{"step": 0, "step_title": "", **c})
                for n, c in enumerate(item.comments, 1)
            ],
            replaces=live._seen(project_id, item.replaces, strict=False) if item.replaces else None,
            record=live.Record(
                id=item.id, created=item.created, author=item.author, commit=item.commit, differs=item.differs,
                models={ref: maker.label(ref) for ref in item.models},
                replaced_by=_seen(walkthroughs.replaced_by(config, item.id)),
            ),
            drawings=maker.drawings,
        )
    except (ValidationError, TypeError, KeyError, AttributeError, ValueError, IndexError) as exc:
        raise _refused(f"{item.id}: the file is not correct: {exc}") from exc


def _model_path(config: Path, ref: str, fingerprint: str) -> Path | None:
    kind, _, name = ref.partition(":")
    if kind == "snapshot":  # it never changes, and the Timeline keeps it
        return snapshots.model_path(config, name) if snapshots.find(config, name) else None
    found = timeline.find_model(config, ref, fingerprint)
    return found[1] if found else None


class _Maker:
    """Makes the diagrams of one walkthrough from the models that it names."""

    def __init__(self, config: Path, models: dict[str, str]) -> None:
        self.config = config
        self.drawings: list[dict[str, Any]] = []
        self._prints = models
        self._full: dict[str, Any] = {}
        self._made: dict[tuple[Any, ...], tuple[int, live._Elements]] = {}

    def make(self, step: live.ShownStep) -> None:
        """Put the diagram on the step. Two steps about other parts of one class diagram
        have the same one (`review.drawing_key`)."""
        key = live.drawing_key(step)
        if key not in self._made:
            if step.lines == "structure":
                drawing, shape = self._structure(step)
            else:
                behaviour = step.diagram in live.BEHAVIOUR
                drawing, shape = self._behaviour(step) if behaviour else self._graph(step)
            self.drawings.append(drawing)
            self._made[key] = len(self.drawings) - 1, live._elements(str(step.diagram), shape)
        step.drawing, elements = self._made[key]
        live._mark(step, elements)

    def label(self, ref: str) -> str:
        """The name of a model for a person: the one that the Timeline shows."""
        kind, _, name = ref.partition(":")
        snap = snapshots.find(self.config, name) if kind == "snapshot" else None
        return f"the code of {snap.name}" if snap else f"{kind} {Path(name).stem}".strip()

    def _load(self, ref: str) -> Any:
        from code_constraints.web.app import _load_model_file

        if ref not in self._full:
            path = _model_path(self.config, ref, self._prints.get(ref, ""))
            if path is None:
                raise live._fault(f"{ref} is gone, or it is another model now.")
            self._full[ref] = _load_model_file(path)
        return self._full[ref]

    def _graph(self, step: live.ShownStep) -> tuple[dict[str, Any], dict[str, Any]]:
        from code_constraints.core.diff import diff_projects

        model = self._load(step.model)
        if step.against:
            model = diff_projects(self._load(step.against), model)
        graph = live._graph(model, step)
        return graph, graph

    def _structure(self, step: live.ShownStep) -> tuple[dict[str, Any], dict[str, Any]]:
        now = live.structure_of(step, self._load(step.model))
        old = live.structure_of(step, self._load(step.against), strict=False) if step.against else None
        return self._map(step, now, old)

    def _map(self, step: live.ShownStep, now: Any, old: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        _, drawing = live.component_map(step, now, old)
        if drawing["compare"]:
            drawing["compare"]["label"] = self.label(str(step.against))
        return {k: v for k, v in drawing.items() if k != "doc"}, drawing

    def _behaviour(self, step: live.ShownStep) -> tuple[dict[str, Any], dict[str, Any]]:
        from code_constraints.diagrams import render
        from code_constraints.effects.spine import diff

        kind, target = str(step.diagram), "" if step.diagram == "architecture" else step.target

        def recorded(ref: str) -> Any:
            found = _model_path(self.config, ref, "") if ref.startswith("snapshot:") else None
            if found is None:
                raise live._fault(f"{ref} is gone.")
            return (snapshot_diagrams(self.config, ref[9:]) or {}).get(kind, {}).get(target)

        now = recorded(step.model)
        if now is None:
            raise live._fault(f"{step.model} has no {kind} diagram of {target or 'the project'}.")
        if kind == "components":
            return self._map(step, now, recorded(step.against) if step.against else None)
        compare = None
        if step.against:
            old = recorded(step.against)
            compare = {
                "against": step.against, "label": self.label(step.against), "diff": diff(kind, old, now),
                "old": {"svg": render(kind, old)} if old else None,
            }
        return {"svg": render(kind, now), "compare": compare}, {"doc": now}


def _shown(project_id: str, step: dict[str, Any], maker: _Maker) -> live.ShownStep:
    note = step.get("note") or []
    # A file of an older version has the extracts in `code`, after the text.
    text, code = live.in_order([*(note if isinstance(note, list) else [note]), *step.get("code", [])])
    shown = live.ShownStep(**{
        **step, **text, "code": extracts.restored(code),
        "seen": [live._seen(project_id, name, strict=False) for name in step.get("see", [])],
    })
    if shown.diagram != "code":
        try:
            maker.make(shown)
        except (HTTPException, ValueError, KeyError) as exc:
            # The text and the code are enough to read the step.
            shown.fault = str(exc.detail if isinstance(exc, HTTPException) else exc)
            shown.drawing, shown.marks, shown.tints, shown.nodes = None, [], [], []
    live._paint(shown)
    return shown


@router.delete("/api/projects/{project_id}/walkthroughs/{name}", status_code=204)
def delete_walkthrough(project_id: str, name: str, request: Request) -> None:
    """Delete the file of a saved walkthrough, by its id. A snapshot or a plan that only
    this walkthrough showed can go after that."""
    from code_constraints.web.app import _cdec_dir, _registry, _require_local

    _require_local(request)
    try:
        walkthroughs.delete(_cdec_dir(_registry.project(project_id)), name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"{name} is not a walkthrough") from exc


@router.post("/api/projects/{project_id}/walkthroughs/{name}/open")
def open_walkthrough(
    project_id: str, name: str, request: Request, step: int = 1, browser: bool = True
) -> dict[str, Any]:
    """Open a browser tab on a saved walkthrough. The server opens it, as in
    `push_review`. The review of today stays where it is."""
    from code_constraints.web.app import _registry

    document = get_walkthrough(project_id, name, request)
    where = live._page(_registry.project(project_id), request)
    url = f"{where}&walkthrough={quote(document.record.id)}&step={max(1, min(step, len(document.steps)))}"
    return {
        "id": document.record.id, "title": document.title, "commit": document.record.commit,
        "url": url, "tab_opened": browser and desktop.open_url(url),
    }
