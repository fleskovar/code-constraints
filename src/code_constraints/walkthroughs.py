"""The saved walkthroughs: `.cdec/walkthroughs/`, the explanations that stay.

An agent shows a walkthrough in the viewer (`web/review.py`). When the user is
happy with it, it becomes a part of the documentation: one committed file
(`web/saved.py`).

    .cdec/walkthroughs/20261220-101500-one-owner-for-the-price.yaml

The file has the text, the answers, the commit, and the code that the user saw.
It has no diagram. A step is a view: it names a full model (`snapshot:<id>`,
`proposal:<name>`, `history:<id>`) and what to show of it (`diagram`, `target`,
`focus`, `highlight`). So there is one model of the project for each point in
time, and each document, plan and comparison about that time uses the same one.

`models` gives the fingerprint of each model. A plan can move or get a new
version: the fingerprint finds the right one again (`timeline.find_model`), and
the Timeline refuses to delete a model that a walkthrough shows.

`replaces` and the `see` of a step name earlier walkthroughs: the chain of them
is the history of the decisions.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from code_constraints.core.provenance import actor
from code_constraints.core.rulesdoc import _BlockDumper

WALKTHROUGHS_DIRNAME = "walkthroughs"
_ID_RE = re.compile(r"^\d{8}-\d{6}-(.+)$")


@dataclass
class Walkthrough:
    id: str
    title: str
    created: str
    # The version of the project that the document is about. The full hash: a
    # short one can become ambiguous. It is a label: nothing reads the commit.
    commit: str
    author: str = ""
    branch: str = ""
    # The files whose code is not the same in `commit`: an edit was not in git.
    differs: list[str] = field(default_factory=list)
    # The id of the walkthrough whose decision this one changes.
    replaces: str = ""
    # What the user wrote.
    comments: list[dict[str, Any]] = field(default_factory=list)
    # The models that the steps show, and the fingerprint of each one.
    models: dict[str, str] = field(default_factory=dict)
    steps: list[dict[str, Any]] = field(default_factory=list)


def folder(config_dir: Path) -> Path:
    return config_dir / WALKTHROUGHS_DIRNAME


def path_of(config_dir: Path, walkthrough_id: str) -> Path:
    return folder(config_dir) / f"{walkthrough_id}.yaml"


def users(config_dir: Path, ref: str, fingerprint: str = "") -> list[str]:
    """The walkthroughs that show the model `ref`. With a fingerprint, the ones
    that show that model under a name that starts with `ref`."""
    return [
        w.id for w in listing(config_dir)
        if (any(k.startswith(ref) and v == fingerprint for k, v in w.models.items()) if fingerprint else ref in w.models)
    ]


def fingerprints(config_dir: Path) -> set[str]:
    """Every model that a walkthrough shows."""
    return {v for w in listing(config_dir) for v in w.models.values()}


def listing(config_dir: Path, text: str = "") -> list[Walkthrough]:
    """The walkthroughs, newest first. With `text`, the ones that have each of
    its words: a class, a file, a word of a title or of a note."""
    words = text.lower().split()
    known = set(Walkthrough.__dataclass_fields__)
    out: list[Walkthrough] = []
    for path in sorted(folder(config_dir).glob("*.yaml"), reverse=True):
        try:
            content = path.read_text(encoding="utf-8")
            raw = yaml.safe_load(content)
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue  # A broken file is not a walkthrough. The others still list.
        if not isinstance(raw, dict) or raw.get("id") != path.stem or not raw.get("commit"):
            continue
        if all(word in content.lower() for word in words):
            out.append(Walkthrough(**{
                "title": path.stem, **{k: v for k, v in raw.items() if k in known},
                "created": str(raw.get("created") or ""),  # YAML can read a date
            }))
    return out


def find(config_dir: Path, name: str) -> Walkthrough | None:
    """A walkthrough by its id, or the newest one with that name after the time
    (`one-owner-for-the-price`). A name comes from the listing, never a path."""
    every = listing(config_dir)
    exact = next((w for w in every if w.id == name), None)
    return exact or next((w for w in every if _slug_of(w.id) == name), None)


def delete(config_dir: Path, walkthrough_id: str) -> None:
    """Delete one walkthrough by its id. The models that it shows stay, and nothing keeps them now."""
    if not any(w.id == walkthrough_id for w in listing(config_dir)):
        raise KeyError(walkthrough_id)
    path_of(config_dir, walkthrough_id).unlink()


def replaced_by(config_dir: Path, walkthrough_id: str) -> Walkthrough | None:
    """The walkthrough that changed the decision of this one, if there is one."""
    return next((w for w in listing(config_dir) if w.replaces == walkthrough_id), None)


def save(config_dir: Path, item: Walkthrough) -> Walkthrough:
    """Write a walkthrough. One with an id replaces its file: the same
    discussion went on. One with no id gets a new file."""
    now = datetime.now(UTC).replace(microsecond=0)
    if not item.id:
        # The time is the sort key, so two walkthroughs never share one second.
        while any(folder(config_dir).glob(f"{now:%Y%m%d-%H%M%S}-*.yaml")):
            now += timedelta(seconds=1)
        item.id = f"{now:%Y%m%d-%H%M%S}-{_slug(item.title)}"
    item.created = now.isoformat()
    item.author = actor()
    folder(config_dir).mkdir(parents=True, exist_ok=True)
    text = {k: v for k, v in asdict(item).items() if v not in ("", [], {})}
    path_of(config_dir, item.id).write_text(
        yaml.dump(text, Dumper=_BlockDumper, sort_keys=False, allow_unicode=True, width=100),
        encoding="utf-8",
    )
    return item


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50].strip("-") or "walkthrough"


def _slug_of(walkthrough_id: str) -> str:
    match = _ID_RE.match(walkthrough_id)
    return match[1] if match else walkthrough_id
