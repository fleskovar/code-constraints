"""The codebases of a project: which `.cdec/` folder holds which rules.

A project holds one or more codebases (a backend and a frontend, two services).
Each one has its own language, source folders, rules, reference, exceptions,
locks, history, snapshots and proposals, in a folder of its own:

    .cdec/project.yaml        codebases: [backend, frontend]
    .cdec/backend/rules.yaml
    .cdec/frontend/rules.yaml

A project with `.cdec/rules.yaml` and no `project.yaml` has one codebase with no
name. Every engine gets the folder of one codebase as its `config_dir`, so only
this module knows the two layouts. The paths in a rules.yaml are relative to the
folder that holds `.cdec/` in both of them (`project_root`).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from code_constraints.core.rulesdoc import (
    RULES_FILENAME,
    RulesFileError,
    load_document,
    set_setting,
)
from code_constraints.core.sources import SourceTree

MASTER_FILENAME = "project.yaml"
#: The name of the codebase when the user gives none.
DEFAULT_NAME = "main"
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
#: Folders that `.cdec/` holds in the layout with one codebase.
RESERVED_NAMES = frozenset(
    {"rules", "history", "snapshots", "proposals", "views", "cache", "traces", "walkthroughs"}
)
_HEADER = """\
# The codebases of this project. Each name is a folder next to this file, with
# its own rules.yaml: the language, the source folders and the rules.
# `cdec codebase add NAME --lang L --source FOLDER` adds one.
"""


class CodebaseError(ValueError):
    """The codebases of the project, or the name of one, are not usable."""


@dataclass(frozen=True)
class Codebase:
    #: "" for the codebase of a project with no `project.yaml`
    name: str
    config_dir: Path


def master_file(cdec_dir: Path) -> Path:
    return cdec_dir / MASTER_FILENAME


def home(config_dir: Path) -> Path:
    """The `.cdec/` folder that a `config_dir` is in, or is."""
    where = config_dir if config_dir.name else config_dir.resolve()
    master = master_file(where.parent)
    if not master.is_file():
        return config_dir
    # Another tool can have a `project.yaml` next to `.cdec/`.
    try:
        names = load_document(master).get("codebases")
    except RulesFileError:
        return config_dir
    return where.parent if isinstance(names, list) and where.name in names else config_dir


def project_root(config_dir: Path) -> Path:
    """The folder that holds `.cdec/`. The paths in rules.yaml are relative to it."""
    return home(config_dir).parent


def listing(cdec_dir: Path) -> list[Codebase]:
    """The codebases of the project, in the order of `project.yaml`. Empty: the
    project is not set up."""
    master = master_file(cdec_dir)
    if not master.is_file():
        found = any((cdec_dir / f).is_file() for f in (RULES_FILENAME, "config.yaml"))
        return [Codebase("", cdec_dir)] if found else []
    try:
        names = load_document(master).get("codebases")
    except RulesFileError as exc:
        raise CodebaseError(str(exc)) from exc
    if not isinstance(names, list) or not names:
        raise CodebaseError(f"{master}: 'codebases' must be a list of names")
    out: list[Codebase] = []
    for name in names:
        check_name(name, where=f"{master}: ")
        if any(c.name.lower() == name.lower() for c in out):
            raise CodebaseError(f"{master}: {name!r} is in the list two times")
        if not (cdec_dir / name / RULES_FILENAME).is_file():
            raise CodebaseError(
                f"{master}: the codebase {name!r} has no {cdec_dir / name / RULES_FILENAME}"
            )
        out.append(Codebase(name, cdec_dir / name))
    return out


def check_name(name: object, where: str = "") -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise CodebaseError(
            f"{where}{name!r} is not a name for a codebase. Use letters, digits, '-' and '_'."
        )
    if name.lower() in RESERVED_NAMES:
        raise CodebaseError(f"{where}{name!r} is the name of a folder of cdec. Use another name.")


def resolve(cdec_dir: Path, name: str | None = None) -> Path:
    """The `config_dir` of one codebase. `cdec_dir` is `.cdec/`, or the folder
    of one codebase. With no name, the project must have exactly one."""
    if not master_file(cdec_dir).is_file():
        if name and home(cdec_dir) != cdec_dir and cdec_dir.name == name:
            return cdec_dir
        if name:
            raise CodebaseError(
                f"{cdec_dir} has no {MASTER_FILENAME}, so the project has one codebase "
                f"with no name. Run the command without --codebase."
            )
        return cdec_dir
    found = listing(cdec_dir)
    if name:
        for codebase in found:
            if codebase.name == name:
                return codebase.config_dir
        raise CodebaseError(f"no codebase {name!r}. The codebases are: {names(found)}")
    if len(found) > 1:
        raise CodebaseError(
            f"the project has {len(found)} codebases: {names(found)}. Name one with --codebase."
        )
    return found[0].config_dir


def opened_path(config_dir: Path, source: SourceTree) -> str:
    """The path that the web app opens for a codebase: the project folder, or
    the source folder of a project with one folder and no `project.yaml`."""
    one = home(config_dir) == config_dir and len(source.folders) == 1
    return str(source.folders[0] if one else project_root(config_dir).resolve())


def names(found: list[Codebase]) -> str:
    return ", ".join(c.name for c in found)


def governing(cdec_dir: Path, path: Path) -> Path:
    """The `config_dir` for the code at `path`: the codebase that lists a folder
    above it. With one codebase, that one. With no match, `cdec_dir` itself,
    which then holds no rules.yaml. A fault in `project.yaml` is no match too:
    the command that loads the configuration reports it."""
    if not master_file(cdec_dir).is_file():
        return cdec_dir
    try:
        found = listing(cdec_dir)
    except CodebaseError:
        return cdec_dir
    if len(found) == 1:
        return found[0].config_dir
    root, target = cdec_dir.parent.resolve(), path.resolve()
    best = (-1, cdec_dir)
    for codebase in found:
        for folder in _folders_or_none(codebase.config_dir):
            where = (root / folder).resolve()
            if target.is_relative_to(where):
                best = max(best, (len(where.parts), codebase.config_dir), key=lambda b: b[0])
    return best[1]


def _folders_or_none(config_dir: Path) -> list[str]:
    try:
        return source_folders(config_dir)
    except CodebaseError:
        return []


def source_folders(config_dir: Path) -> list[str]:
    """`source:` of a rules.yaml as it is written, always as a list."""
    try:
        value = load_document(config_dir / RULES_FILENAME).get("source")
    except RulesFileError as exc:
        raise CodebaseError(str(exc)) from exc
    return [str(v) for v in (value if isinstance(value, list) else [value] if value else [])]


# ---------- edits ----------

def register(cdec_dir: Path, name: str) -> None:
    """Add a name to `project.yaml`. Makes the file when the project has none."""
    check_name(name)
    master = master_file(cdec_dir)
    if not master.is_file():
        cdec_dir.mkdir(parents=True, exist_ok=True)
        master.write_text(f"{_HEADER}codebases:\n- {name}\n", encoding="utf-8")
        return
    have = [str(n) for n in load_document(master).get("codebases") or []]
    if name.lower() in (n.lower() for n in have):
        raise CodebaseError(f"the project has a codebase {name!r} already")
    set_setting(master, "codebases", [*have, name])


def unregister(cdec_dir: Path, name: str) -> None:
    """Take a name out of `project.yaml`. The folder of the codebase stays."""
    master = master_file(cdec_dir)
    left = [n for n in load_document(master).get("codebases") or [] if n != name]
    if left:
        set_setting(master, "codebases", left)
    else:
        master.unlink()


def name_the_first(cdec_dir: Path, name: str) -> Path:
    """Give a name to the codebase of a project with no `project.yaml`: move the
    content of `.cdec/` into `.cdec/<name>/`. Returns the new folder.

    The rules, the exceptions, the locks and the history keep their content. A
    path in rules.yaml or rules/*.yaml that starts with `.cdec/` follows the move.
    """
    check_name(name)
    if master_file(cdec_dir).is_file():
        raise CodebaseError(f"{cdec_dir} has a {MASTER_FILENAME} already")
    if not listing(cdec_dir):
        raise CodebaseError(f"{cdec_dir} has no {RULES_FILENAME}")
    target = cdec_dir / name
    parked = cdec_dir.with_name(f"{cdec_dir.name}.moving")
    if parked.exists():
        raise CodebaseError(f"{parked} exists. An earlier move did not end: look at it first.")
    # Three renames, so a fault leaves the whole content in one place.
    os.rename(cdec_dir, parked)
    try:
        cdec_dir.mkdir()
        os.rename(parked, target)
    except OSError:
        if not parked.exists():
            os.rename(target, parked)
        if cdec_dir.exists():
            cdec_dir.rmdir()
        os.rename(parked, cdec_dir)
        raise
    old = re.compile(rf"(?<![\w/.-])((?:\./)?){re.escape(cdec_dir.name)}/")
    for path in (target / RULES_FILENAME, target / "config.yaml", *target.glob("rules/*.yaml")):
        if path.is_file():
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            moved = [
                old.sub(rf"\g<1>{cdec_dir.name}/{name}/", line.partition("#")[0])
                + line[len(line.partition("#")[0]) :]
                for line in lines
            ]
            path.write_text("".join(moved), encoding="utf-8")
    register(cdec_dir, name)
    return target
