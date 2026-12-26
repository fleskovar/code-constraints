"""The review: what an agent shows the user, and what the user answers.

An agent pushes an ordered list of diagrams (`cdec show`, `cdec_show`). Each step
has a note and an address that the viewer knows already: a model reference
(`code`, `proposal:<name>`, ...) and a diagram of it, or a behaviour diagram and
its target. The open tab goes to the step, or the server opens a tab. The user
writes comments next to the diagram, and the agent reads them
(`cdec comments`, `cdec_comments`).

There is one review for each codebase, in `.cdec_cache/<project id>/review.json`:
it is a part of a chat, not a team artifact. A user who is happy with it saves it
(`web/saved.py`), and then it is a part of the documentation. A push keeps the
full models that its steps show (`Sources`), so a save names what the user saw and
not a later state of the code. The viewer is the only writer, so the CLI and the MCP server go through
these endpoints (`web/client.py`).

A step that shows nothing is worse than an error: the user then looks at the
wrong diagram and the agent never learns why. So a push checks each step, and
one fault refuses the push with the names that exist.

The page of a review is a reader of its own: the text with the code between its
paragraphs, and the diagram next to it. It borrows no other page, so a push also makes the drawing
of each step (`review-drawings.json`), in the shape of a saved walkthrough.

A walkthrough is a review whose steps tell one story. `note` is the text of a step,
with the extracts of the source (`web/extracts.py`) between its paragraphs. Each
step highlights the elements that it talks about. The check turns each name of
`highlight` into a CSS selector of the element, so the page needs one style sheet
and no code for each kind of diagram.

A name in backticks has one colour in the text, on the diagram and in the code
(`_paint`). The check also reads the text: it tells the agent about a class that has
another name in the text, and about a removed part that no text explains.

A review can show a plan that waits (`.cdec/proposals/`). The user decides on it with the
answers, on the last page (`Answers`): one place to read, comment and decide. Before
that, a user who agreed still had the plan in "To review". `reviews/` next to
`review.json` keeps the last reviews, so that the user can read them again.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import Annotated, Any, Literal, get_args
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from code_constraints import proposals
from code_constraints.core.sources import SourceTree
from code_constraints.web import desktop, lifetime, workspace
from code_constraints.web.extracts import Extract, Reader, ShownExtract, head_of

router = APIRouter()

ModelDiagram = Literal["class", "package", "activity", "sequence"]
BehaviourDiagram = Literal["spine", "components", "architecture"]
BEHAVIOUR = get_args(BehaviourDiagram)

# A tab asks for the review every two seconds. A browser slows the timers of a
# hidden tab down to one a minute, so a tab counts as open for longer than that.
TAB_TTL = 75.0
# The time that a tab has to load before a second push opens another one.
OPENING_TTL = 15.0

# Above these, a walkthrough is work to read. The agent gets a warning. The
# skill `cdec-walkthrough` of the hcm bundle names the same numbers.
MAX_WORDS = 90  # in one paragraph
MAX_STEPS = 20
# The colours of one step (`TINTS` in lib/walkthrough.ts).
MAX_TINTS = 5
# A reader cannot take in more classes at once. A class diagram with more of them
# and no `focus` gets one (`_give_focus`).
MAX_CLASSES = 20
# A class step with this many "uses" lines, and more of them than of the other lines,
# gets the advice to show the calls in a sequence or a spine (`_mostly_uses`).
MIN_USES = 2
# A walkthrough with this many steps and no map of the parts gets the advice to add one
# (`_no_map`).
MIN_MAP = 5
# The reviews that the project keeps, to read them again.
MAX_PAST = 20
# Above this width or height (pixels), the page cannot show a drawing in full with a
# text that a person can read.
MAX_DRAWING = 2000


class ReviewStep(BaseModel):
    """One part of the story, and the diagram that it is about."""

    model_config = ConfigDict(extra="forbid")

    diagram: ModelDiagram | BehaviourDiagram | Literal["code"] | None = Field(
        None,
        description="class | package | activity | sequence show a model. spine (what one "
        "function does, in order) | architecture (services, stores, topics) show the code as it is "
        "now. components: how the parts fit together, in the code or in a plan. It is the map of a "
        "design: `focus` puts whole packages next to the classes that change. code: no diagram, the `note` "
        "with its extracts fills the page. Not given: stay on the diagram of the step before, and "
        "give only title, note, highlight and see.",
    )
    title: str = Field("", max_length=200, description="A short name for the step.")
    note: Annotated[str, Field(max_length=10_000)] | Annotated[list[str | Extract], Field(max_length=30)] = Field(
        "",
        description="The text of the step, or a list of texts and extracts of the source, in the "
        "order that the reader meets them: a text, the code that it is about, the next text. Write "
        "each name of the code exactly, in backticks: `ChaseHandler`, never 'the chase handler'. A "
        "name in backticks that is also in `highlight` or in a `mark` has the same colour there. "
        f"Above {MAX_WORDS} words in one paragraph you get a warning.",
    )
    model: str = Field(
        "code",
        description="The model to show: code | reference | proposal:<plan> | snapshot:<id> | "
        "history:<id> | git:<ref>. <plan> is the `plan` that cdec_propose returns.",
    )
    against: str | None = Field(
        None,
        description="The older model to compare with, for the diff colours. Not given: a "
        "proposal uses its own baseline, another model has none. A behaviour diagram takes "
        "git:<ref>, snapshot:<id> or view:<file>.",
    )
    target: str = Field(
        "",
        description="sequence and activity: its name. spine: the function, for example "
        "pkg.Class.method. components: nothing (all, then name the boxes in `focus`), or a scope: "
        "component:pkg.Class (around a class), neighbourhood:pkg.Class.method (around a function, "
        "code only), subsystem:pkg. "
        "architecture: a source file whose container to select.",
    )
    focus: list[str] = Field(
        default_factory=list,
        description="class: show these classes and hide the others. Qualified names. "
        "pkg.Class.member shows only that member of the class. Add classes from step to step: the "
        "ones that are there already keep their place. "
        f"Not given on a model with more than {MAX_CLASSES} classes: the highlighted classes, the "
        "changed ones, and their neighbours. "
        "components: show these boxes and hide the others. A box is a class, a field of a class, a "
        "store, or a package: then its classes are in that one box, and its lines are theirs. Name "
        "the classes that the text is about, and the packages around them.",
    )
    lines: Literal["effects", "structure"] | None = Field(
        None,
        description="components only: what the lines are. effects (the default for `code`): who calls, "
        "creates, reads and writes whom. structure (the default and the only one for a plan and for "
        "each other model): who holds, uses and inherits from whom. Give structure on `code` too when "
        "the next step shows the plan, so that the reader compares the same lines.",
    )
    highlight: list[str] = Field(
        default_factory=list,
        description="The elements that the note is about: the page marks them and moves to them. "
        "Use the names on the diagram. class: pkg.Class, or pkg.Class.member for one attribute "
        "or method. package: its name. sequence: a lifeline, a message or the label of a frame. "
        "activity: the text of a node. spine: a step id (s3), its text, or a lane. components "
        "and architecture: an id or a label. Each diagram with lines: 'A -> B'.",
    )
    see: list[str] = Field(
        default_factory=list, max_length=10,
        description="Earlier decisions that the note builds on: the id of a saved walkthrough, "
        "<id>#3 for its step 3, or history:<id> for an entry of the decision log.",
    )

    @model_validator(mode="before")
    @classmethod
    def _old_code(cls, data: Any) -> Any:
        """`code` next to `note` is the older form: the extracts come after the text."""
        if cls is ReviewStep and isinstance(data, dict) and isinstance(data.get("code"), list):
            note = data.get("note") or []
            texts = note if isinstance(note, list) else [note]
            return {k: v for k, v in data.items() if k != "code"} | {"note": [*texts, *data["code"]]}
        return data


class Seen(BaseModel):
    """An earlier decision, as the page names it."""

    # The id of a walkthrough, or history:<id>.
    ref: str
    step: int = 1
    title: str
    created: str = ""
    note: str = ""


class ShownStep(ReviewStep):
    """A step after the check: the defaults are there, and each name is found."""

    # The highlighted elements, as CSS selectors. The page names the diagram on
    # the screen in `data-diagram`, so a mark never shows on another diagram.
    marks: list[str] = []
    # The colour of each mark, and of each name in backticks (`_paint`).
    tints: list[int] = []
    refs: dict[str, int] = {}
    # class and package: the ids of the highlighted nodes.
    nodes: list[str] = []
    # All the text of the step, and its extracts. `body` is the order of the two: a
    # text, or the index of an extract.
    note: str = ""
    code: list[ShownExtract] = []
    body: list[str | int] = []
    seen: list[Seen] = []
    # The full diagram, as an index of the drawings (`review_drawings`,
    # `Document.drawings`). In a saved walkthrough: or why it cannot show it.
    drawing: int | None = None
    fault: str = ""

    @model_validator(mode="after")
    def _order(self) -> ShownStep:
        self.body = self.body or [*filter(None, [self.note]), *range(len(self.code))]
        return self


class ReviewPush(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    steps: list[ReviewStep] = Field(min_length=1, max_length=40)
    # The step to show, from 1. 0: the step that the user is on, or the first
    # step of a review with a new title.
    step: int = Field(0, ge=0)
    # Open a browser tab when no tab shows this project.
    browser: bool = True
    # The saved walkthrough whose decision this one changes.
    replaces: str = ""


class Comment(BaseModel):
    id: int
    # 0: the comment is about the whole walkthrough.
    step: int
    step_title: str
    # The classes that were selected on the diagram, and the lines of the code (`file:12-14`).
    about: list[str] = []
    text: str
    created: str
    # The agent has it.
    read: bool = False


class Record(BaseModel):
    """Where a saved walkthrough comes from."""

    id: str
    created: str
    author: str
    commit: str
    # The files whose code is not the same in that commit.
    differs: list[str] = []
    # The models that the steps name, with a name for a person.
    models: dict[str, str] = {}
    replaced_by: Seen | None = None


class Review(BaseModel):
    title: str
    steps: list[ShownStep]
    # One more on each push: an open tab then goes to `step`.
    seq: int
    step: int = 0
    comments: list[Comment] = []
    # The user is done: an agent that waits continues.
    sent: bool = False
    # What the user decided on the plans of the steps: proposal:<name> -> accepted | dismissed.
    decisions: dict[str, str] = {}
    # Its name in `reviews/`, the time of the last push, and the time of the last answer.
    id: str = ""
    shown: str = ""
    answered: str = ""
    replaces: Seen | None = None
    # The id of the file that holds this review, and False after a change.
    saved: str = ""
    is_saved: bool = False
    # Only for a saved walkthrough that the user opened again (`web/saved.py`).
    record: Record | None = None


class NewComment(BaseModel):
    step: int = Field(ge=0)
    about: list[str] = []
    text: str = Field(min_length=1, max_length=10_000)


class Answers(BaseModel):
    """What the user sends. A plan with no decision still waits."""

    # proposal:<name>, as a step names it
    decisions: dict[str, Literal["accepted", "dismissed"]] = {}


class PastReview(BaseModel):
    """A review of `reviews/`, for the lists. `web/saved.py` opens it."""

    id: str
    title: str
    shown: str
    answered: str
    steps: int
    comments: int
    decisions: dict[str, str]


NO_REVIEW = "no review: nothing was shown yet"

# The endpoints run in threads, and each write reads the file first.
_lock = threading.Lock()
# project id -> tab -> the last time that it asked.
_tabs: dict[str, dict[str, float]] = {}


def _path(project_id: str) -> Path:
    from code_constraints.web.app import _project_cache, _registry

    _registry.project(project_id)
    return _project_cache(project_id) / "review.json"


def _load(project_id: str) -> Review | None:
    return _read_file(_path(project_id))


def _read_file(path: Path) -> Review | None:
    data = workspace._read_json(path, None)
    try:
        return Review.model_validate(data) if data else None
    except ValidationError:  # written by another version
        return None


def _save(project_id: str, review: Review) -> None:
    workspace._write_json(_path(project_id), review.model_dump())


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


# ---------- the last reviews ----------


def _keep_past(project_id: str, review: Review) -> None:
    """Keep the review with its diagrams, over an earlier version of the same one."""
    if not review.id:  # written by an older version
        return
    home = _path(project_id).with_name("reviews")
    folder = home / review.id
    folder.mkdir(parents=True, exist_ok=True)
    workspace._write_json(folder / "review.json", review.model_dump())
    drawings = _path(project_id).with_name("review-drawings.json")
    if drawings.is_file():
        shutil.copyfile(drawings, folder / "drawings.json")
    # An id starts with its time.
    for old in sorted((d for d in home.iterdir() if d.is_dir()), reverse=True)[MAX_PAST:]:
        shutil.rmtree(old, ignore_errors=True)


def past(project_id: str, name: str) -> tuple[Review, list[dict[str, Any]]]:
    """One of the last reviews, and its diagrams."""
    folder = _path(project_id).with_name("reviews") / name
    review = _read_file(folder / "review.json") if re.fullmatch(r"[0-9-]+", name) else None
    if review is None:
        raise HTTPException(status_code=404, detail=f"the review {name} is not there any more")
    return review, list(workspace._read_json(folder / "drawings.json", []))


@router.get("/api/projects/{project_id}/reviews", response_model=list[PastReview])
def past_reviews(project_id: str) -> list[PastReview]:
    """The last reviews, newest first: the ones that the user answered, and the ones that
    another review replaced."""
    found = [_read_file(p) for p in _path(project_id).with_name("reviews").glob("*/review.json")]
    return [
        PastReview(
            id=r.id, title=r.title, shown=r.shown, answered=r.answered, steps=len(r.steps),
            comments=len(r.comments), decisions=r.decisions,
        )
        for r in sorted((r for r in found if r), key=lambda r: (r.answered or r.shown, r.id), reverse=True)
    ]


@dataclass
class Sources:
    """What the diagrams of a review come from. A save gives each model its place
    in `.cdec/` (a snapshot, a plan), and the steps then name it."""

    # reference -> the fingerprint of the full model
    models: dict[str, str] = field(default_factory=dict)
    # reference -> the behaviour diagrams of that version. No model has the bodies
    # of the functions, so a snapshot records these diagrams next to its model.
    diagrams: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    # The state of the source files at the push.
    stamp: str = ""


def _sources(project_id: str) -> tuple[Sources, Any]:
    """The sources of the review, and the model of the code that the user saw.
    In files of their own: a tab asks for the review every two seconds."""
    from code_constraints.core.model_io import load_model

    path = _path(project_id).with_name("review-sources.json")
    code = path.with_name("review-code.xmi")
    return Sources(**workspace._read_json(path, {})), load_model(code) if code.is_file() else None


def _keep_sources(project_id: str, sources: Sources, code: Any) -> None:
    from code_constraints.core.model_io import save_model

    path = _path(project_id).with_name("review-sources.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    workspace._write_json(path, vars(sources))
    if code is not None:
        save_model(code, path.with_name("review-code.xmi"))


def _stamp(info: Any) -> str:
    """Equal while no source file changed on the disk."""
    import hashlib

    from code_constraints.abstraction import frontend
    from code_constraints.web.app import _scope_dir

    tree = SourceTree.of(_scope_dir(info, "diagrams"))
    files = [(f.path, f.path.stat()) for f in frontend.source_files(tree, frontend.profile(info.lang))]
    return hashlib.sha256(repr([(str(p), s.st_mtime_ns, s.st_size) for p, s in files]).encode()).hexdigest()


def _change(project_id: str, request: Request, edit: Callable[[Review], None]) -> Review:
    from code_constraints.web.app import _require_local

    _require_local(request)
    with _lock:
        review = _load(project_id)
        if review is None:
            raise HTTPException(status_code=404, detail=NO_REVIEW)
        edit(review)
        _save(project_id, review)
    return review


def _take_comments(review: Review) -> list[dict[str, Any]]:
    """Every comment, for the agent. `new`: it did not read it before."""
    out = [{**c.model_dump(exclude={"read"}), "new": not c.read} for c in review.comments]
    for comment in review.comments:
        comment.read = True
    review.sent = False
    return out


def read_offline(cache_root: Path, registration: dict[str, Any]) -> dict[str, Any]:
    """`read_comments` with no viewer: the one that showed the review ended after the
    user sent the answers. Its file in `cache_root` has them."""
    from code_constraints.web.app import ProjectRegistration, register_project

    try:
        project_id = register_project(ProjectRegistration(**registration)).id
    except HTTPException as exc:
        raise RuntimeError(str(exc.detail)) from exc
    path = cache_root / project_id / "review.json"
    review = _read_file(path)
    if review is None:
        raise RuntimeError(NO_REVIEW)
    out = {
        "title": review.title, "sent": review.sent, "decisions": review.decisions,
        "comments": _take_comments(review),
    }
    workspace._write_json(path, review.model_dump())
    return out


def _tab_open(project_id: str) -> bool:
    now = time.monotonic()
    return any(now - seen < TAB_TTL for seen in _tabs.get(project_id, {}).values())


@router.get("/api/projects/{project_id}/review", response_model=Review | None)
def get_review(project_id: str, request: Request, tab: str = "") -> Review | None:
    """The review, or null. A tab polls this and names itself with `tab`. It
    holds source code, so a page of another site must not read it."""
    from code_constraints.web.app import _require_local

    _require_local(request)
    review = _load(project_id)
    if tab:
        _tabs.setdefault(project_id, {})[tab[:40]] = time.monotonic()
        lifetime.used(project_id)
    return review


@router.get("/api/projects/{project_id}/review/drawings")
def review_drawings(project_id: str, request: Request) -> list[dict[str, Any]]:
    """The diagrams of the last push. The page asks once for each push: they are
    too large for the poll."""
    from code_constraints.web.app import _require_local

    _require_local(request)
    return list(workspace._read_json(_path(project_id).with_name("review-drawings.json"), []))


@router.post("/api/projects/{project_id}/review/leave", status_code=204)
def leave_review(project_id: str, tab: str) -> Response:
    """The tab closes, or goes to another project."""
    _tabs.get(project_id, {}).pop(tab[:40], None)
    return Response(status_code=204)


@router.put("/api/projects/{project_id}/review")
def push_review(project_id: str, body: ReviewPush, request: Request) -> dict[str, Any]:
    """Show the steps to the user. An open tab goes there. With no tab, the
    server opens one. Returns the comments too, so a push loses none."""
    from code_constraints.web.app import _registry, _require_local

    _require_local(request)
    info = _registry.project(project_id)
    if body.step > len(body.steps):
        raise HTTPException(
            status_code=400, detail=f"step {body.step}: the review has {len(body.steps)} steps"
        )
    lifetime.go_on(project_id)
    with closing(Reader(info)) as reader:
        steps, warnings, sources, code, drawings = _checked(project_id, body.steps, reader)
    replaces = _seen(project_id, body.replaces) if body.replaces else None
    with _lock:
        before = _load(project_id)
        same = before is not None and before.title == body.title
        comments = _take_comments(before) if before else []
        # A step that got a new place keeps its comments.
        titles = [s.title for s in steps]
        for c in before.comments if before and same else []:
            if c.step and titles.count(c.step_title) == 1:
                c.step = titles.index(c.step_title) + 1
        if before and not same:
            _keep_past(project_id, before)
        shown = _now()
        review = Review(
            id=before.id if before and same and before.id else datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f"),
            shown=shown,
            decisions=_still_decided(info, before.decisions) if before and same else {},
            title=body.title,
            steps=steps,
            seq=before.seq + 1 if before else 1,
            step=body.step or (0 if same else 1),
            comments=before.comments if before and same else [],
            replaces=replaces,
            saved=before.saved if before and same else "",
        )
        _keep_sources(project_id, sources, code)
        workspace._write_json(_path(project_id).with_name("review-drawings.json"), drawings)
        _save(project_id, review)
        lifetime.go_on(project_id)  # the user can send the version before during the check

    return {
        "title": review.title, "steps": len(steps), "seq": review.seq,
        **_open_tab(info, request, body.browser),
        "warnings": warnings, "comments": comments,
    }


def _still_decided(info: Any, decisions: dict[str, str]) -> dict[str, str]:
    """A new version of a plan waits again: the decision was on the version before."""
    from code_constraints.web.app import _cdec_dir, _proposal

    found = {ref: _proposal(_cdec_dir(info), ref.partition(":")[2]) for ref in decisions}
    return {ref: decisions[ref] for ref, item in found.items() if item is not None and item.reviewed}


def _page(info: Any, request: Request) -> str:
    """The address that opens a project in the viewer."""
    host, port = request.scope["server"]
    query = {"path": info.path, "lang": info.lang, "codebase": info.codebase}
    return f"http://{f'[{host}]' if ':' in host else host}:{port}/?{urlencode(query)}"


def _open_tab(info: Any, request: Request, browser: bool) -> dict[str, Any]:
    """The address of the review of a project. Opens a tab when none shows it."""
    url = f"{_page(info, request)}&review=1"
    tab_open = _tab_open(info.id)
    opened = False
    if browser and not tab_open:
        opened = desktop.open_url(url)
        if opened:
            _tabs.setdefault(info.id, {})["opening"] = time.monotonic() - TAB_TTL + OPENING_TTL
    return {"url": url, "tab_updated": tab_open, "tab_opened": opened}


@router.post("/api/projects/{project_id}/review/comments", response_model=Review)
def add_comment(project_id: str, body: NewComment, request: Request) -> Review:
    def edit(review: Review) -> None:
        if body.step > len(review.steps):
            raise HTTPException(status_code=409, detail="the review changed: that step is gone")
        review.is_saved = False
        review.comments.append(
            Comment(
                id=max((c.id for c in review.comments), default=0) + 1,
                step=body.step,
                step_title=review.steps[body.step - 1].title if body.step else "The whole walkthrough",
                about=body.about,
                text=body.text,
                created=_now(),
            )
        )

    return _change(project_id, request, edit)


@router.delete("/api/projects/{project_id}/review/comments/{comment_id}", response_model=Review)
def delete_comment(project_id: str, comment_id: int, request: Request) -> Review:
    def edit(review: Review) -> None:
        # What the agent read stays: it would never learn that a comment is gone.
        review.comments = [c for c in review.comments if c.id != comment_id or c.read]
        review.is_saved = False

    return _change(project_id, request, edit)


@router.post("/api/projects/{project_id}/review/send", response_model=Review)
def send_review(project_id: str, request: Request, body: Answers | None = None) -> Review:
    """The user is done with this round, and decided on the plans of `body`. A viewer that
    an agent started ends then."""
    from code_constraints.web.app import _require_local

    _require_local(request)
    decisions: dict[str, str] = {**body.decisions} if body else {}
    if decisions:
        _decide(project_id, decisions)

    def edit(review: Review) -> None:
        review.sent = True
        review.decisions |= decisions
        review.answered = _now()
        _keep_past(project_id, review)

    review = _change(project_id, request, edit)
    lifetime.finish(project_id, lifetime.AFTER_SEND)
    return review


def _decide(project_id: str, decisions: dict[str, str]) -> None:
    """Record the decisions of the user, as the Project page does: an accepted plan is the
    goal, and no plan with a decision waits any more. All of them, or none."""
    from code_constraints import timeline
    from code_constraints.snapshots import fingerprint
    from code_constraints.web.app import _cdec_dir, _model_of, _registry, _scope_dir, _timeline_call

    info = _registry.project(project_id)
    review = _load(project_id)
    if review is None:
        raise HTTPException(status_code=404, detail=NO_REVIEW)
    if list(decisions.values()).count("accepted") > 1:
        raise _fault("the goal is one model: approve one plan")
    seen = _sources(project_id)[0].models
    config = _cdec_dir(info)
    waiting = {f"proposal:{p.name}" for p in proposals.listing(config)}
    for ref in decisions:
        if ref not in {s.model for s in review.steps}:
            raise _fault(f"this review does not show {ref}")
        if ref not in waiting:
            raise HTTPException(status_code=409, detail=f"{ref} does not wait for a decision any more")
        # An approval is for the version on the page.
        if ref in seen and fingerprint(_model_of(info, ref, "proposals")) != seen[ref]:
            raise HTTPException(
                status_code=409,
                detail=f"{ref} changed after this page got it. Ask the agent to show the new version.",
            )
    for ref, decision in decisions.items():
        _timeline_call(
            partial(timeline.review, config, ref.partition(":")[2], decision, code=_scope_dir(info, "proposals"))
        )


@router.post("/api/projects/{project_id}/review/finish", status_code=204)
def finish_review(project_id: str, request: Request) -> Response:
    """The caller started this viewer for one request, and needs it no more."""
    from code_constraints.web.app import _registry, _require_local

    _require_local(request)
    _registry.project(project_id)
    lifetime.finish(project_id)
    return Response(status_code=204)


@router.post("/api/projects/{project_id}/review/read")
def read_comments(project_id: str, request: Request) -> dict[str, Any]:
    """The comments, for the agent. The tab then shows that the agent has them."""
    out: dict[str, Any] = {}

    def edit(review: Review) -> None:
        out.update(
            title=review.title, sent=review.sent, decisions=review.decisions, comments=_take_comments(review)
        )

    _change(project_id, request, edit)
    if out["sent"]:
        lifetime.finish(project_id, lifetime.AFTER_READ)
    return out


@router.post("/api/projects/{project_id}/review/open", status_code=204)
def open_extract(project_id: str, step: int, extract: int, line: int, request: Request) -> Response:
    """Open the file of an extract in the editor. The request names the extract,
    never a path: the file comes from the review and must be in the project."""
    from code_constraints.web.app import _registry, _require_local

    _require_local(request)
    review = _load(project_id)
    steps = review.steps if review else []
    if not (1 <= step <= len(steps) and 0 <= extract < len(steps[step - 1].code)):
        raise HTTPException(status_code=404, detail="the review changed: that code is gone")
    shown = steps[step - 1].code[extract]
    if shown.at != "code":
        raise _fault(f"this text is from {shown.at.removeprefix('git:')}: it has no file on the disk")
    try:
        desktop.open_in_editor(Reader(_registry.project(project_id)).path(shown.file), max(1, line))
    except desktop.DesktopError as exc:
        raise _fault(str(exc)) from exc
    return Response(status_code=204)


# ---------- the check of the steps ----------


def _checked(
    project_id: str, steps: list[ReviewStep], reader: Reader
) -> tuple[list[ShownStep], list[str], Sources, Any, list[dict[str, Any]]]:
    """The steps with their defaults filled in, the warnings, what the diagrams
    come from, the full model of the code, and the diagrams. Raises one error that names every
    fault, so the agent corrects them in one go."""
    from code_constraints.snapshots import fingerprint
    from code_constraints.web.app import _model_of, _registry

    info = _registry.project(project_id)
    sources = Sources(stamp=_stamp(info))  # before the first read of the code
    out: list[ShownStep] = []
    faults: list[str] = []
    warnings: list[str] = []
    # Steps of one review often share a model: the full ones, and the compared ones.
    full: dict[tuple[str, str], Any] = {}
    models: dict[tuple[str, str], Any] = {}
    # The diagrams that are checked already: most steps stay on the one before.
    views: dict[tuple[Any, ...], _Elements] = {}
    # The full diagrams, and the one of each view. `focus` is for the page.
    drawings: list[dict[str, Any]] = []
    made: dict[tuple[Any, ...], int] = {}
    before: ShownStep | None = None
    for number, given in enumerate(steps, 1):
        try:
            step, parts = _on_diagram(given, before)
            before = step
            step.seen = [_seen(project_id, name) for name in given.see]
            step.see = [s.ref if s.step == 1 else f"{s.ref}#{s.step}" for s in step.seen]
            # HEAD is another commit after the next one. The step keeps its meaning.
            step.model, step.against = _fixed(reader, step.model), _fixed(reader, step.against)
            found: list[str] = []
            turned = _later_first(step)
            if step.diagram == "code":
                views[_view(step)] = _Elements()
            if _view(step) not in views:
                if step.diagram != "components" and step.lines:
                    found.append("`lines` works on a components diagram only")
                if step.diagram == "components" and _structural(project_id, step):
                    more, drawing = _check_structure(info, step, full)
                    found += more
                elif step.diagram in BEHAVIOUR:
                    more, drawing = _check_behaviour(project_id, step, sources)
                    found += more
                else:
                    more, drawing = _check_model(info, step, models, full)
                    found += more
                elements = _elements(str(step.diagram), drawing)
                if not elements.named and not step.against:
                    why = ": no service entry point, compose, Kubernetes, Helm or Terraform file"
                    raise _fault(f"the {step.diagram} diagram is empty{why if step.diagram == 'architecture' else ''}")
                views[_view(step)] = elements
                if drawing_key(step) not in made:
                    made[drawing_key(step)] = len(drawings)
                    drawings.append({k: v for k, v in drawing.items() if k != "doc"})
            step.drawing = made.get(drawing_key(step))
            _mark(step, views[_view(step)])
            step.code, more = reader.show(
                [e.model_copy(update={"at": _fixed(reader, e.at)}) for e in parts]
            )
            found = found + more
        except HTTPException as exc:
            faults.append(f"step {number}: {exc.detail}")
            continue
        words = max(len(p.split()) for p in re.split(r"\n\s*\n", step.note))
        if words > MAX_WORDS:
            found.append(f"a paragraph has {words} words. Make two of it, or put the code between them.")
        warnings += [f"step {number}: {w}" for w in [*turned, *found]]
        subject = step.target or step.model
        if step.diagram == "code":
            subject = step.code[0].symbol or step.code[0].file
        step.title = step.title or f"{step.diagram}: {subject}"
        out.append(step)
    if faults:
        raise HTTPException(status_code=400, detail="\n".join(faults))
    warnings += _give_focus(out, drawings)
    names = {c.name for m in (*models.values(), *full.values()) for c in m.iter_classes()}
    for number, step in enumerate(out, 1):
        warnings += [f"step {number}: {w}" for w in _read(step, names)]
    warnings += _unexplained(out, drawings)
    warnings += _mostly_uses(out, drawings)
    if len(steps) > MAX_STEPS:
        warnings.append(f"{len(steps)} steps are too many to read in one go. Make two reviews.")
    warnings += _no_map(out)
    if "code" in sources.diagrams and ("code", "diagrams") not in full:
        full["code", "diagrams"] = _model_of(info, "code")
    # ponytail: with `scopes:`, a plan and a diagram can read other folders. The
    # first one is the code of the walkthrough.
    for (ref, _), model in full.items():
        sources.models.setdefault(ref, fingerprint(model))
    code = next((m for (ref, _), m in full.items() if ref == "code"), None)
    return out, warnings, sources, code, drawings


def _give_focus(steps: list[ShownStep], drawings: list[dict[str, Any]]) -> list[str]:
    """The `focus` of a class diagram that has none, when the model is too large to
    read: what the steps on it highlight, what the comparison changed, and the
    classes next to them while there is room."""
    warnings: list[str] = []
    for _, group in groupby(enumerate(steps, 1), key=lambda pair: _view(pair[1])):
        numbers, about = zip(*group, strict=True)
        if about[0].diagram != "class" or about[0].focus:
            continue
        graph = drawings[about[0].drawing]
        names = {n["id"]: n["qualifiedName"] for n in graph["nodes"]}
        if len(names) <= MAX_CLASSES:
            continue
        wanted = {i for step in about for i in step.nodes}
        if about[0].against:
            wanted |= {n["id"] for n in graph["nodes"] if n["status"] != "unchanged"}
        near = wanted | {
            end for e in graph["edges"] if {e["source"], e["target"]} & wanted
            for end in (e["source"], e["target"])
        }
        shown = near if len(near) <= MAX_CLASSES else wanted
        if shown:
            for step in about:
                step.focus = sorted(names[i] for i in shown)
        if len(shown or names) > MAX_CLASSES:
            warnings.append(
                f"step {numbers[0]}: the diagram shows {len(shown or names)} classes. Name the ones that "
                f"the reader needs in `focus`, {MAX_CLASSES} or fewer."
            )
    return warnings


def _fault(text: str) -> HTTPException:
    return HTTPException(status_code=400, detail=text)


def _fixed(reader: Reader, ref: Any) -> Any:
    """`git:main` as the commit that it is now."""
    if not ref or not ref.startswith(("git:", "rev:")):
        return ref
    return f"{ref[:4]}{reader.commit(ref[4:])}"


def _seen(project_id: str, wanted: str, strict: bool = True) -> Seen:
    """An earlier decision by its name. Raises a fault that gives the names.
    With no `strict`, a file that somebody deleted leaves its name."""
    from code_constraints import journal, walkthroughs
    from code_constraints.web.app import _cdec_dir, _registry

    config = _cdec_dir(_registry.project(project_id))
    name, _, step = wanted.partition("#")
    if name.startswith("history:"):
        entries = journal.entries(config)
        entry = next((e for e in entries if e.id == name[8:]), None)
        if entry is not None:
            return Seen(ref=name, title=entry.title, created=entry.created, note=entry.note)
        known = [f"history:{e.id}" for e in entries]
    else:
        item = walkthroughs.find(config, name)
        if item is not None:
            if step and not (step.isdigit() and 1 <= int(step) <= len(item.steps)):
                raise _fault(f"{wanted}: that walkthrough has {len(item.steps)} steps")
            return Seen(ref=item.id, step=int(step or 1), title=item.title, created=item.created)
        known = [w.id for w in walkthroughs.listing(config)]
    if not strict:
        return Seen(ref="", title=f"{name} (deleted)")
    near = difflib.get_close_matches(name, known, 3, 0.4) or known[-3:]
    raise _fault(f"no earlier decision {name!r}. Near: {', '.join(near) or '(nothing is saved yet)'}")


def _view(step: ReviewStep) -> tuple[Any, ...]:
    """What the page shows. Two steps with one view are two paragraphs about one diagram."""
    return step.diagram, step.model, step.against, step.target, step.lines, tuple(step.focus)


def drawing_key(step: ReviewStep) -> tuple[Any, ...]:
    """The drawing of a view. The page applies the `focus` of a class diagram, so its views
    share one. A map of components is a picture, and the server draws the boxes of `focus`."""
    return _view(step) if step.diagram == "components" else _view(step)[:-1]


def in_order(parts: list[Any]) -> tuple[dict[str, Any], list[Any]]:
    """The `note` and the `body` of a step from its texts and its extracts, and the
    extracts. The index of an extract is its place in that list."""
    extracts = [p for p in parts if not isinstance(p, str)]
    texts = [p.strip() for p in parts if isinstance(p, str) and p.strip()]
    places = iter(range(len(extracts)))
    body = [p.strip() if isinstance(p, str) else next(places) for p in parts]
    return {"note": "\n\n".join(texts), "body": [p for p in body if p != ""]}, extracts


def _on_diagram(given: ReviewStep, before: ReviewStep | None) -> tuple[ShownStep, list[Extract]]:
    """The step with its diagram: its own, or the one of the step before. And its extracts."""
    view = {"model", "against", "target", "focus", "lines"}
    text, parts = in_order(given.note if isinstance(given.note, list) else [given.note])
    own = given.model_dump(exclude={"note", "see"}) | text
    if given.diagram is None:
        if before is None and not parts:
            raise _fault("the first step needs a `diagram`, or an extract in its `note`")
        extra = view & given.model_fields_set
        if extra:
            raise _fault(f"{', '.join(sorted(extra))}: name the `diagram` too, or leave them out")
        own |= before.model_dump(include={"diagram", *view}) if before else {"diagram": "code"}
    if own["diagram"] == "code":
        extra = (view | {"highlight"}) & given.model_fields_set
        if extra:
            raise _fault(f"{', '.join(sorted(extra))}: a `code` step has no diagram. Use the `mark` of an extract.")
        if not parts:
            raise _fault("a `code` step needs an extract in its `note`. The code of the step before does not stay.")
    return ShownStep(**own), parts


# ---------- the text of a step ----------

_TICKED = re.compile(r"`([^`\n]+)`")


def _read(step: ShownStep, names: set[str]) -> list[str]:
    """Put each class name of the text in backticks, give the names their colours,
    and say what a reader cannot connect to the diagram or to the code."""
    parts = {p for e in step.code for p in e.symbol.split(".")[-2:] if p}
    own = {p for h in (*step.highlight, *step.focus) for end in h.split("->") for p in [_bare(end).rpartition(".")[2]]}
    exact = {n for n in names | parts if len(_humps(n)) > 1} | {n for n in own if n in names}

    def ticked(match: re.Match[str]) -> str:
        word = match[0].rstrip(".")
        known = match[0][0] != "`" and not exact.isdisjoint(word.split("."))
        return f"`{word}`{match[0][len(word):]}" if known else match[0]

    step.body = [re.sub(r"`[^`\n]*`|[A-Za-z_][\w.]*", ticked, b) if isinstance(b, str) else b for b in step.body]
    step.note = "\n\n".join(b for b in step.body if isinstance(b, str))

    out: list[str] = []
    plain = re.sub(r"[\s-]+", " ", _TICKED.sub("`", f"{step.title}\n{step.note}").lower())
    for name in sorted(names | parts):
        humps = _humps(name)
        for words in (humps, humps[1:]) if humps[:1] == ["i"] else (humps,):
            phrase = " ".join(words)
            if len(words) > 1 and phrase in plain and re.search(rf"\b{re.escape(phrase)}s?\b", plain):
                out.append(f"the text says {phrase!r}. For the class, write `{name}` with the backticks.")
                break
    unnamed = _paint(step)
    if step.note and unnamed:
        out.append(
            f"the text does not name {', '.join(map(repr, unnamed[:6]))}, which the step marks. Write the name "
            "in backticks, or do not mark it: the colour then links the text to that part."
        )
    if max([*step.tints, *(t for e in step.code for t in e.tints)], default=0) >= MAX_TINTS:
        out.append(f"more than {MAX_TINTS} colours. Mark less, or make two steps of it.")
    return out


def _humps(name: str) -> list[str]:
    """`ChaseHandler` is `chase handler`."""
    return [h.lower() for h in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


def _paint(step: ShownStep) -> list[str]:
    """One colour for a name in backticks and for what it names: an element of the
    diagram (`highlight`), a mark in the code, the title of an extract. Returns what
    the step marks and the text does not name."""
    refs = list(dict.fromkeys(
        " ".join(r.split()) for b in step.body if isinstance(b, str) for r in _TICKED.findall(b)
    ))

    def ends(name: str, ref: str) -> bool:
        return f".{_bare(name)}".endswith(f".{_bare(ref)}")

    def names_element(ref: str, wanted: str) -> bool:
        return ends(wanted, ref) or ("->" in wanted and (
            ref.replace(" ", "") == wanted.replace(" ", "") or any(ends(end, ref) for end in wanted.split("->"))))

    def names_text(ref: str, mark: str) -> bool:
        text = " ".join(mark.split())
        return bool(re.search(rf"(?<!\w){re.escape(ref)}(?!\w)", text)) or text in ref

    # Each marked thing, and the names that fit: (kind, extract, number).
    things: dict[tuple[str, int, int], tuple[str, list[str]]] = {}
    for n, wanted in enumerate(step.highlight):
        things["highlight", 0, n] = wanted, [r for r in refs if names_element(r, wanted)]
    for i, extract in enumerate(step.code):
        for n, mark in enumerate(extract.mark):
            things["mark", i, n] = mark, [r for r in refs if names_text(r, head_of(extract, n))]
        if extract.symbol:
            things["symbol", i, 0] = "", [r for r in refs if ends(extract.symbol, r)]
    # The longest name is the closest one: `Cart.total` and not `Cart`.
    best = {key: max(fits, key=len) for key, (_, fits) in things.items() if fits}
    step.refs = {r: n for n, r in enumerate(r for r in refs if r in best.values())}
    for _, fits in things.values():  # another name of the same thing
        for r in fits:
            step.refs.setdefault(r, step.refs[max(fits, key=len)])
    free = iter(range(len(set(step.refs.values())), 1000))
    tint = {
        key: step.refs[best[key]] if key in best else next(free) for key in things if key[0] != "symbol" or key in best
    }
    step.tints = [tint["highlight", 0, n] for n in step.tints]
    for i, extract in enumerate(step.code):
        extract.tints = [tint["mark", i, n] for n in range(len(extract.mark))]
        extract.tint = tint.get(("symbol", i, 0), -1)
    return [text for key, (text, fits) in things.items() if text and not fits]


def _unexplained(steps: list[ShownStep], drawings: list[dict[str, Any]]) -> list[str]:
    """What the diagrams show as removed or new, and no text of the walkthrough names.
    The reader sees a red line, and nothing says why or what does its job now."""
    text = "\n".join(f"{s.title}\n{s.note}" for s in steps)
    if not text.strip() or not any(s.note for s in steps):
        return []
    lost: dict[str, None] = {}
    new: dict[str, None] = {}
    for step in steps:
        if step.diagram != "class" or not step.against or step.drawing is None:
            continue
        for node in drawings[step.drawing]["nodes"]:
            shown = _shown_members(node, step.focus)
            if shown == set():
                continue
            if node["status"] in ("added", "removed"):
                (new if node["status"] == "added" else lost)[node["name"]] = None
                continue
            members = [*node["attributes"], *node["operations"]]
            stays = {m["name"] for m in members if m["status"] != "removed"}
            for m in members:
                if m["status"] == "removed" and m["name"] not in stays and (shown is None or m["name"] in shown):
                    lost[f"{node['name']}.{m['name']}"] = None
    out: list[str] = []
    for found, what in ((lost, "removed, and no text says why, or what does their work now"),
                        (new, "new, and no text says what they are for")):
        missing = [n for n in found if not re.search(rf"(?<!\w){re.escape(n.rpartition('.')[2])}(?!\w)", text)]
        if missing:
            more = f" and {len(missing) - 10} more" if len(missing) > 10 else ""
            out.append(
                f"the diagrams show these as {what}: {', '.join(missing[:10])}{more}. "
                "Explain them, or keep them out of `focus`."
            )
    return out


def _mostly_uses(steps: list[ShownStep], drawings: list[dict[str, Any]]) -> list[str]:
    """Advice, not a fault: a class diagram whose lines are mostly "uses" lines (only
    methods use the target) tells a story of calls. A sequence, a spine or a map of
    components shows who calls whom, and in what order, better."""
    out: list[str] = []
    for _, group in groupby(enumerate(steps, 1), key=lambda pair: _view(pair[1])):
        numbers, about = zip(*group, strict=True)
        step = about[0]
        if step.diagram != "class" or step.drawing is None:
            continue
        graph = drawings[step.drawing]
        shown = {n["id"] for n in graph["nodes"] if _shown_members(n, step.focus) != set()}
        lines = [e for e in graph["edges"] if e["source"] in shown and e["target"] in shown]
        uses = sum(1 for e in lines if e["kind"] == "association" and not e.get("holds", True))
        if uses >= MIN_USES and uses * 2 > len(lines):
            out.append(
                f"step {numbers[0]}: {uses} of the {len(lines)} lines of this class diagram are \"uses\" lines "
                "(only methods use the class). When the point is who calls whom, and in what order, a "
                "`sequence` (in a plan), a `spine` (of the code) or a `components` diagram shows it better. "
                "Keep the class diagram when the reader needs what the classes are, inherit and hold."
            )
    return out


def _no_map(steps: list[ShownStep]) -> list[str]:
    """Advice, not a fault: a long walkthrough that never shows where its classes are in the
    system. The reader sees the parts, and not how they fit together."""
    kinds = {s.diagram for s in steps}
    if len(steps) < MIN_MAP or kinds == {"code"} or kinds & {"components", "architecture", "package"}:
        return []
    advice = (
        "no step shows how the parts fit together. When the design touches more than one part, add a "
        "`components` step near the start (`model: code`, `lines: structure`) and one for the plan (`model: "
        "proposal:<plan>`). In `focus`, name the classes that change and the packages around them: a "
        "package is one box."
    )
    return [advice]


def _shown_members(node: dict[str, Any], focus: list[str]) -> set[str] | None:
    """The members of a class that `focus` names: None is all of them, and an empty
    set is a class that the page does not show. The twin is `focused` in lib/walkthrough.ts."""
    names = {node["qualifiedName"], node["name"]}
    if not focus or not names.isdisjoint(focus):
        return None
    return {member for f in focus for owner, _, member in [_bare(f).rpartition(".")] if owner in names}


# ---------- the elements of a diagram ----------


@dataclass
class _Elements:
    """What a step can highlight on one diagram, by the names that it shows."""

    named: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # name -> (id, selector)
    lines: list[tuple[str, str, str]] = field(default_factory=list)  # from id, to id, selector

    def add(self, element_id: str, selector: str, *names: str) -> None:
        for name in dict.fromkeys(n for raw in names if raw for n in (raw, _bare(raw))):
            self.named.setdefault(name, []).append((element_id, selector))

    def find(self, wanted: str) -> tuple[list[str], list[str]]:
        """The selectors and the ids of one name, or of the line `A -> B`."""
        hits = self._get(wanted)
        if hits:
            return [s for _, s in hits], [i for i, _ in hits]
        source, arrow, target = wanted.partition("->")
        if not arrow:
            return [], []
        ends = {i for i, _ in self._get(source)}, {i for i, _ in self._get(target)}
        lines = [line for line in self.lines if line[0] in ends[0] and line[1] in ends[1]]
        return [s for _, _, s in lines], [i for a, b, _ in lines for i in (a, b)]

    def _get(self, name: str) -> list[tuple[str, str]]:
        name = name.strip()
        return self.named.get(name) or self.named.get(_bare(name), [])

    def near(self, wanted: str) -> str:
        if "->" in wanted:
            name = {i: n for n, hits in reversed(self.named.items()) for i, _ in hits}
            ends = {i for part in wanted.split("->") for i, _ in self._get(part)}
            names = [
                f"{name.get(a, a)} -> {name.get(b, b)}"
                for a, b, _ in self.lines if a in ends or b in ends
            ]
        else:
            names = difflib.get_close_matches(wanted, self.named, 5, 0.5) or list(self.named)
        return ", ".join(dict.fromkeys(names[:15])) or "(nothing near it)"


def _bare(name: str) -> str:
    """`settle(amount)` is also `settle`."""
    return re.sub(r"^([\w.]+)\(.*\)$", r"\1", name.strip())


def _attr(name: str, value: str) -> str:
    return f"[{name}={json.dumps(value, ensure_ascii=False)}]"


def _mark(step: ShownStep, elements: _Elements) -> None:
    """Turn `highlight` into the selectors and the nodes of the page."""
    # The architecture has one drawing: its target only selects a container.
    target = "" if step.diagram == "architecture" else step.target
    screen = _attr("data-diagram", f"{step.diagram}:{target}")
    for number, wanted in enumerate(step.highlight):
        selectors, ids = elements.find(wanted)
        if not selectors:
            raise _fault(f"no {wanted!r} on this diagram to highlight. Near: {elements.near(wanted)}")
        for mark in (f"{screen} {s}" for s in selectors):
            if mark not in step.marks:
                step.marks.append(mark)
                step.tints.append(number)  # `_paint` makes a colour of it
        if step.diagram in ("class", "package"):
            step.nodes += ids
    step.nodes = list(dict.fromkeys(step.nodes))
    if step.focus and step.diagram == "class":
        shown = {hit for name in step.focus for hit in elements.named.get(_bare(name), [])}
        classes = {i for i, _ in shown}
        # A class with only some of its members has no selector of its own in `shown`.
        whole = {i for i, s in shown if "data-member" not in s}
        hidden = [
            w for w in step.highlight
            if not classes.issuperset(elements.find(w)[1])
            or any("data-member" in s and i not in whole and (i, s) not in shown for i, s in elements.named.get(_bare(w), []))
        ]
        if hidden:
            raise _fault(f"`focus` hides {', '.join(hidden)}. Add it to `focus` too.")


def _graph(model: Any, step: ReviewStep) -> dict[str, Any]:
    """What the canvas of a model diagram draws."""
    from code_constraints.core import graph_model

    if step.diagram == "sequence":
        return graph_model.build_sequence_graph(model, step.target)
    if step.diagram == "activity":
        return graph_model.build_activity_graph(model, step.target)
    if step.diagram == "package":
        return graph_model.build_package_graph(model)
    return graph_model.build_class_graph(model)


def _elements(diagram: str, drawing: dict[str, Any]) -> _Elements:
    """The elements of a drawing: the graph of a model, or `{"doc": …}`."""
    if diagram in BEHAVIOUR:
        return _behaviour_elements(diagram, drawing["doc"])
    graph = drawing
    out = _Elements()
    if diagram == "sequence":
        for life in graph["lifelines"]:
            # The header: the line under it is as long as the diagram.
            out.add(life["id"], f"{_attr('data-id', life['id'])} .header", life["name"], life["represents"])
        for m in graph["messages"]:
            line = f".svelte-flow__edge{_attr('data-id', m['id'])}"
            both = f":is({line}, {_attr('data-message', m['id'])})"
            out.add(m["id"], both, m["label"])
            out.lines.append((m["sender"], m["receiver"], both))
        for f in graph["fragments"]:
            out.add(f["id"], f".svelte-flow__node{_attr('data-id', f['id'])}", f["label"], f["kind"])
        return out
    for n in graph["nodes"]:
        names = (n["label"] or n["kind"],) if diagram == "activity" else (n["qualifiedName"], n["name"])
        out.add(n["id"], f".svelte-flow__node{_attr('data-id', n['id'])}", *names)
    for n in graph["nodes"] if diagram == "class" else ():
        for member in [*n["attributes"], *n["operations"]]:
            row = f".svelte-flow__node{_attr('data-id', n['id'])} {_attr('data-member', member['name'])}"
            out.add(n["id"], row, *(f"{c}.{member['name']}" for c in (n["qualifiedName"], n["name"])))
    for e in graph["edges"]:
        out.lines.append((e["source"], e["target"], f".svelte-flow__edge{_attr('data-id', e['id'])}"))
    return out


def _behaviour_elements(diagram: str, doc: dict[str, Any]) -> _Elements:
    out = _Elements()
    if diagram == "spine":
        for s in doc["steps"]:
            out.add(s["id"], _attr("data-step", s["id"]), s["id"], s["label"])
        for lane in doc["lanes"]:
            out.add(lane["id"], f"g{_attr('data-lane', lane['id'])}", lane["id"], lane["label"])
        return out
    kind, lines = ("component", "edges") if diagram == "components" else ("container", "relations")
    for item in doc[f"{kind}s"]:
        out.add(item["id"], _attr(f"data-{kind}", item["id"]), item["id"], item.get("label") or item.get("name", ""))
    for e in doc[lines]:
        out.lines.append((e["from"], e["to"], _attr("data-from", e["from"]) + _attr("data-to", e["to"])))
    return out


# ---------- the check of one step ----------


def _later_first(step: ReviewStep) -> list[str]:
    """A plan is always the new side. The other way round, the diagram shows what the plan
    adds as removed."""
    if not (step.against or "").startswith("proposal:") or step.model.startswith("proposal:"):
        return []
    step.model, step.against = str(step.against), step.model
    return [f"a plan is the new model: the step shows {step.model} against {step.against}"]


def _baseline(info: Any, step: ReviewStep) -> str:
    """Fill `against` in: a plan compares with its own baseline when the step names none."""
    from code_constraints.web.app import _AGAINST_REF, _cdec_dir, _proposal

    if step.against is None:
        kind, _, name = step.model.partition(":")
        item = _proposal(_cdec_dir(info), name) if kind == "proposal" else None
        step.against = _AGAINST_REF[item.against] if item else ""
    return step.against


def _structural(project_id: str, step: ReviewStep) -> bool:
    """True when the lines of a map of components come from the classes. Fills `lines` in."""
    from code_constraints.effects import EFFECT_LANGUAGES
    from code_constraints.web import behaviour

    if step.lines is None:
        effects = step.model == "code" and behaviour._project(project_id)[1] in EFFECT_LANGUAGES
        step.lines = "effects" if effects else "structure"
    if step.lines == "effects" and step.model != "code":
        raise _fault(f"{step.model} has no code, so it has no effects. Use `lines: structure`, or leave it out.")
    return step.lines == "structure"


def _check_structure(
    info: Any, step: ReviewStep, full: dict[tuple[str, str], Any]
) -> tuple[list[str], dict[str, Any]]:
    """The map of components of a model: a plan, or the code with the lines of a plan."""
    from code_constraints.web.app import _full_model

    against = _baseline(info, step)
    # The scope of `_shown_model`: a plan is compared with the code of the step that proposes.
    scope = "proposals" if step.model.startswith("proposal:") else "diagrams"
    now = _full_model(info, step.model, scope, full)
    old = _full_model(info, against, scope, full) if against else None
    return component_map(step, structure_of(step, now), structure_of(step, old, strict=False) if old else None)


def structure_of(step: ReviewStep, model: Any, strict: bool = True) -> dict[str, Any] | None:
    from code_constraints.effects.components import ScopeError, structure_graph

    step.target = step.target or "all"
    try:
        return structure_graph(model, step.target).to_json()
    except ScopeError as exc:
        if strict:
            raise _fault(str(exc)) from exc
        return None  # the older model does not have this part


def component_map(
    step: ReviewStep, now: dict[str, Any] | None, old: dict[str, Any] | None
) -> tuple[list[str], dict[str, Any]]:
    """The drawing of a map of components with the boxes of `focus` only, and what changed
    between the same boxes of the older one."""
    from code_constraints.effects.components import boxes_of, focused, render_svg
    from code_constraints.effects.spine import diff

    now = now or {"scope": step.target, "contexts": [], "components": [], "edges": []}
    warnings: list[str] = []
    if step.focus:
        boxes, missing = boxes_of(now, step.focus)
        before, gone = boxes_of(old, step.focus) if old else ([], step.focus)
        missing = [name for name in missing if name in gone]
        if missing:
            text = f"not on the components diagram of {step.model}: {_near_boxes(now, missing)}"
            if not boxes:
                raise _fault(text)
            warnings.append(text)
        every = [*boxes, *before]
        now, old = focused(now, every), focused(old, every) if old else None
    elif len(now["components"]) > MAX_CLASSES:
        homes = sorted({str(c["subsystem"]) for c in now["components"] if c.get("subsystem")})
        warnings.append(
            f"the diagram has {len(now['components'])} boxes, and a reader cannot take them in. Name in `focus` "
            f"the classes that the text is about, and the packages around them ({', '.join(homes[:12]) or 'none here'}). "
            f"A package is one box. {MAX_CLASSES} boxes or fewer."
        )
    svg = render_svg(now)
    compare = None
    if step.against:
        compare = {
            "against": step.against, "label": step.against, "diff": diff("components", old, now),
            "old": {"svg": render_svg(old)} if old else None,
        }
    return warnings + _too_large(step, svg), {"doc": now, "svg": svg, "compare": compare}


def _near_boxes(doc: dict[str, Any], missing: list[str]) -> str:
    ids = {str(c["id"]) for c in doc["components"]}
    ids |= {i.rpartition(".")[0] for i in ids} - {""}
    ends = {i.rpartition(".")[2]: i for i in sorted(ids, reverse=True)}

    def near(name: str) -> str:
        same = sorted(i for i in ids if i.endswith(f".{name}"))
        hits = same or [ends[e] for e in difflib.get_close_matches(name.rpartition(".")[2], list(ends), 3, 0.5)]
        return f"{name} ({'it can be' if same else 'near:'} {', '.join(hits[:5])})" if hits else name

    return ", ".join(near(name) for name in missing)


def _too_large(step: ReviewStep, svg: str) -> list[str]:
    size = [float(n) for n in re.findall(r'\b(?:width|height)="([\d.]+)"', svg.split(">", 1)[0])]
    if step.highlight or max(size, default=0) <= MAX_DRAWING:
        return []
    warning = (
        f"the drawing of {step.target or step.diagram} is too large to read in full. "
        "`highlight` the parts that the note is about: the page goes to them."
    )
    return [warning]


def _check_model(
    info: Any, step: ReviewStep, models: dict[tuple[str, str], Any], full: dict[tuple[str, str], Any]
) -> tuple[list[str], dict[str, Any]]:
    from code_constraints.web.app import _shown_model

    key = (step.model, _baseline(info, step))
    if key not in models:
        models[key] = _shown_model(info, *key, full)
    model = models[key]

    if step.diagram in ("sequence", "activity"):
        names = [d.name for d in (model.sequences if step.diagram == "sequence" else model.activities)]
        if step.target not in names:
            raise _fault(
                f"no {step.diagram} {step.target!r} in {step.model}. `target` is one of: "
                f"{', '.join(names) or '(the model has none)'}"
            )
    elif step.target:
        raise _fault(f"a {step.diagram} diagram has no `target`. Name classes in `focus`.")
    graph = _graph(model, step)
    if not step.focus:
        return [], graph
    if step.diagram != "class":
        return ["`focus` works on a class diagram and on a components diagram only"], graph
    # The canvas matches the two forms of a name (ClassDiagramFlow).
    known = {n for c in model.iter_classes() for n in (c.name, c.qualified_name)}
    known |= {
        f"{n}.{m.name}" for c in model.iter_classes() for n in (c.name, c.qualified_name)
        for m in (*c.attributes, *c.operations)
    }
    missing = [f for f in step.focus if f not in known and _bare(f) not in known]
    if len(missing) == len(step.focus):
        raise _fault(f"no class of `focus` is in {step.model}: {', '.join(missing)}")
    return [f"not in {step.model}: {', '.join(missing)}"] if missing else [], graph


def _check_behaviour(project_id: str, step: ReviewStep, sources: Sources) -> tuple[list[str], dict[str, Any]]:
    from code_constraints.web import behaviour

    if step.model != "code":
        raise _fault(
            f"{step.diagram} shows the code of today, not {step.model}. For a plan, use `diagram: components`, "
            "or put a sequence in the model and use `diagram: sequence`."
        )
    against = step.against or ""
    step.against = f"rev:{against[4:]}" if against.startswith("git:") else against
    warnings: list[str] = []
    if step.focus and step.diagram != "components":
        warnings.append("`focus` works on a class diagram and on a components diagram only")
    if step.diagram == "spine":
        model = behaviour._model(project_id)[0]
        if step.target not in model.summaries:
            # `Class.method` is enough when one function has that name.
            near = [q for q in model.functions() if q.endswith(f".{step.target}")]
            if len(near) == 1:
                step.target = near[0]
        shown = behaviour.behaviour_esd(project_id, step.target)
    elif step.diagram == "components":
        step.target = step.target or "all"
        shown = behaviour.behaviour_components(project_id, step.target)
    else:
        shown = behaviour.architecture_view(project_id, focus=step.target)
        if step.target and not shown["focus"]:
            warnings.append(f"no container holds {step.target}")
    # The architecture has one drawing: its target only selects a container.
    kind, target = str(step.diagram), "" if step.diagram == "architecture" else step.target
    sources.diagrams.setdefault("code", {}).setdefault(kind, {})[target] = shown["doc"]
    then = None
    if step.against:
        then = behaviour.behaviour_compare(project_id, kind, step.against, target)
        old = sources.diagrams.setdefault(step.against, {})
        if then["old"]:
            old.setdefault(kind, {})[target] = then["old"]["doc"]
    if step.diagram == "components":
        # The record above has every box. The page gets the ones of `focus`.
        return component_map(step, shown["doc"], then["old"]["doc"] if then and then["old"] else None)
    return warnings + _too_large(step, shown["svg"]), {"doc": shown["doc"], "svg": shown["svg"], "compare": then}
