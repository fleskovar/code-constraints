"""Extracts of the source code, for a step of a review (`web/review.py`).

An agent names a symbol, or a file with its lines, and the text to mark. The
server finds them and stores the text in the review: the user reads what the
agent explained, also when the code changes in the meantime.

A name is better than a line number: it stays correct when the code above it
changes. `abstraction/frontend.py` finds the functions and the classes, because
it reads each supported language and gives the first and the last line.

A plan has no source text, so an extract can also bring its own `text`: the code that
the agent plans to write. The page says that it is planned.

A mark can point to another extract of the step (`price_of(item) -> Pricing`).
The page puts one number on the two, so the user sees how the parts call each other.
"""

from __future__ import annotations

import difflib
import os
import re
import tempfile
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from code_constraints.core.sources import SourceTree

if TYPE_CHECKING:
    from code_constraints.abstraction.frontend import Unit

# Above these, the agent gets a warning. The skill `cdec-walkthrough` of the hcm
# bundle names the same numbers.
MAX_EXTRACTS = 5
MAX_UNMARKED = 30
# More lines are not an extract. The marks then cut it, or the push is refused.
MAX_LINES = 300
MAX_BYTES = 2_000_000
PLANNED = "plan"  # the `at` of a text that the agent wrote
CONTEXT = 5  # the lines around the marks of a cut extract

# The nodes around a definition that belong to it: decorators, `export`, macros.
_WRAPPERS = {"decorated_definition", "export_statement", "macrocall_expression", "macro_argument_list"}


class Extract(BaseModel):
    """A part of the source code."""

    model_config = ConfigDict(extra="forbid", coerce_numbers_to_str=True)

    symbol: str = Field(
        "", max_length=300,
        description="A function, a method or a class: pkg.Class.method. Class.method is enough "
        "when it is the only one. Add `file` for a symbol of another codebase or language.",
    )
    file: str = Field(
        "", max_length=500,
        description="A file of the project, relative to the project folder. Use it for a part "
        "that is not a symbol: a configuration, a query, a test.",
    )
    lines: str = Field(
        "", pattern=r"^(\d+(-\d+)?)?$",
        description="The lines of `file`, for example 12-40. Not given: the lines around the "
        "marks. A line number is wrong after the next edit, so prefer `symbol`.",
    )
    mark: list[str] = Field(
        default_factory=list, max_length=20,
        description="The text that the note is about, copied from the code. ' ... ' stands for "
        "what is between two texts. 'text -> X' also links it to the extract X of the same "
        "step: X is its symbol or its file.",
    )
    at: str = Field(
        "code",
        description="code (the files as they are now), or git:<ref> for an older text.",
    )
    text: str = Field(
        "", max_length=20_000,
        description="Code that does not exist yet: what the plan puts in place of the old code. "
        "The page shows it as planned. `file` is then the file that will hold it, and `symbol` its name.",
    )


class ShownExtract(Extract):
    """An extract after the check. `file` is there, relative to the project folder."""

    start: int = 1
    # Each line, as parts of (kind, text, mark). The kind is a letter for the
    # colour (`_KINDS`). The mark is an index of `mark`, or -1.
    rows: list[list[tuple[str, str, int]]] = []
    # (index of the mark, index of the extract that it points to)
    links: list[tuple[int, int]] = []
    # The colour of each mark, and of the title (-1: none). `_paint` in web/review.py.
    tints: list[int] = []
    tint: int = -1


def fault(text: str) -> HTTPException:
    return HTTPException(status_code=400, detail=text)


# (index of a mark, the extract that it names)
Pointers = list[tuple[int, str]]


def restored(saved: list[dict[str, Any]]) -> list[ShownExtract]:
    """The extracts of a saved step, from their text. The colours, the marks and
    the lines between them come from the text and from `mark`, as in a push."""
    out: list[ShownExtract] = []
    pointers: list[Pointers] = []
    for one in saved:
        text = str(one.get("text", ""))
        shown = ShownExtract(**{k: v for k, v in one.items() if k != "text"})
        marks: dict[int, int] = {}
        points: Pointers = []
        for n, wanted in enumerate(shown.mark):
            spans, target = _spans(text, wanted, 0, len(text))
            _mark(marks, n, text, spans)
            if spans and target:
                points.append((n, target))
        bounds = [m.span() for m in re.finditer(r"(?m)^.*$", text)]
        shown.rows = _rows(text, _kinds(Path(shown.file).name, text), marks, bounds)
        out.append(shown)
        pointers.append(points)
    _link(out, pointers)
    return out


def head_of(extract: ShownExtract, mark: int) -> str:
    """The text of a mark, without the extract that it points to."""
    wanted = extract.mark[mark]
    return wanted.rpartition(" -> ")[0] if any(m == mark for m, _ in extract.links) else wanted


def _link(out: list[ShownExtract], pointers: list[Pointers]) -> None:
    """Draw each mark to the extract that it names."""
    for i, points in enumerate(pointers):
        for mark, target in points:
            ends = [j for j, e in enumerate(out) if _is_named(e, target)]
            if not ends:
                names = ", ".join(e.symbol or e.file for e in out)
                raise fault(f"{out[i].mark[mark]!r} points to no extract of this step. Extracts: {names}")
            # The other extract, when a symbol is there twice (before and after).
            out[i].links.append((mark, next((j for j in ends if j != i), i)))


def _mark(marks: dict[int, int], n: int, text: str, spans: list[tuple[int, int]]) -> None:
    """Give the characters of a mark its number, without the indentation of its lines."""
    for a, b in spans:
        for line in re.finditer(r"\S.*", text[a:b]):
            for i in range(a + line.start(), a + line.end()):
                marks.setdefault(i, n)


def _rows(
    text: str, kinds: str, marks: dict[int, int], bounds: list[tuple[int, int]]
) -> list[list[tuple[str, str, int]]]:
    return [
        [
            (kind, "".join(text[i] for i in part), mark)
            for (kind, mark), part in groupby(range(a, b), key=lambda i: (kinds[i].strip(), marks.get(i, -1)))
        ]
        for a, b in bounds
    ]


class Reader:
    """Reads the extracts of one push. `close` deletes the checkouts."""

    def __init__(self, info: Any) -> None:
        from code_constraints.core.codebases import project_root
        from code_constraints.web.app import _cdec_dir, _scope_dir

        self._lang: str = info.lang
        config = _cdec_dir(info)
        here = project_root(config).resolve()
        if not config.is_dir():  # Not set up: the repository is the project.
            here = next((p for p in (here, *here.parents) if (p / ".git").exists()), here)
        self._places = {"code": (here, SourceTree.of(_scope_dir(info, "diagrams")))}
        self._tmp: list[tempfile.TemporaryDirectory[str]] = []
        self._files: dict[Path, tuple[str, str]] = {}  # the text, and a kind for each character
        self._symbols: dict[Path, list[Unit]] = {}

    def close(self) -> None:
        for folder in self._tmp:
            folder.cleanup()

    def commit(self, ref: str) -> str:
        """The hash of a git revision, or `ref` when git does not know it: the
        one that reads the revision then gives the error."""
        from git import InvalidGitRepositoryError, Repo
        from git.exc import ODBError

        try:
            with Repo(self._places["code"][0], search_parent_directories=True) as repo:
                return str(repo.commit(ref).hexsha)
        except (InvalidGitRepositoryError, ODBError, ValueError):
            return ref

    def path(self, file: str, at: str = "code") -> Path:
        """The file that a name means. Refuses a file outside the project."""
        root, tree = self._place(at)
        for base in (root, tree.root):
            path = (base / file).resolve()
            if not path.is_relative_to(root) and tree.module_of(path) is None:
                raise fault(f"{file}: the file is outside the project")
            if path.is_file():
                return path
        raise fault(f"no file {file!r} in the project{'' if at == 'code' else f' at {at[4:]}'}")

    def show(self, given: list[Extract]) -> tuple[list[ShownExtract], list[str]]:
        """The extracts of one step, and the warnings."""
        out: list[ShownExtract] = []
        warnings: list[str] = []
        pointers: list[Pointers] = []
        for extract in given:
            shown, found, points = self._one(extract)
            out.append(shown)
            warnings += found
            pointers.append(points)
        _link(out, pointers)
        if len(out) > MAX_EXTRACTS:
            warnings.append(f"{len(out)} extracts are too many to read in one step")
        return out, warnings

    # ---------- one extract ----------

    def _one(self, given: Extract) -> tuple[ShownExtract, list[str], Pointers]:
        name = given.symbol or given.file
        if not name:
            raise fault("an extract needs a `symbol` or a `file`")
        if given.lines and (given.symbol or not given.file or given.text):
            raise fault(f"{name}: `lines` goes with a `file`, and without a `symbol` or a `text`")
        if given.text and (not given.file or given.at not in ("code", PLANNED)):
            raise fault(f"{name}: `text` is planned code. It needs the `file` that will hold it, and no `at`.")
        warnings: list[str] = []
        path, first, last = None, 1, 10**9
        if given.text:
            text = given.text.replace("\r\n", "\n").strip("\n")
            kinds = _kinds(Path(given.file).name, text)
        elif given.symbol:
            path, first, last, more = self._find(given)
            if more:
                warnings.append(
                    f"{more + 1} definitions of {given.symbol} in one file: this shows the first. "
                    "Use `file` and `lines` for another one."
                )
        else:
            path = self.path(given.file, given.at)
            begin, _, end = given.lines.partition("-")
            first, last = int(begin or 1), int(end or begin or 10**9)
        if path:
            text, kinds = self._read(path)
        starts = [0, *(m.end() for m in re.finditer("\n", text))]
        if starts[-1] == len(text) and len(starts) > 1:
            starts.pop()  # the line break at the end of the file
        last = min(last, len(starts))
        if not 1 <= first <= last:
            raise fault(f"{name}: the file has {len(starts)} lines")
        starts.append(len(text) + 1)

        # The characters of each mark, without the indentation of its lines.
        marks: dict[int, int] = {}
        pointers: Pointers = []
        for n, wanted in enumerate(given.mark):
            spans, target = _spans(text, wanted, starts[first - 1], starts[last] - 1)
            if not spans:
                raise fault(f"{name}: no {wanted!r} in the code. Near: {_near(wanted, text, starts, first, last)}")
            if target:
                pointers.append((n, target))
            if len(spans) > 3:
                warnings.append(f"{name}: {wanted!r} is there {len(spans)} times. Mark a longer text.")
            _mark(marks, n, text, spans)

        # A file with no lines, or a very long symbol: the lines around the marks.
        if marks and ((path and not given.symbol and not given.lines) or last - first >= MAX_LINES):
            lines = [text.count("\n", 0, i) + 1 for i in (min(marks), max(marks))]
            first, last = max(first, lines[0] - CONTEXT), min(last, lines[1] + CONTEXT)
        size = last - first + 1
        if size > MAX_LINES:
            raise fault(f"{name}: {size} lines are too many. Mark the text that the note is about, or name a smaller part.")
        if size > MAX_UNMARKED and not marks:
            warnings.append(f"{name}: {size} lines and no mark. Mark the text that the note is about.")

        bounds = [(starts[n], starts[n + 1] - 1) for n in range(first - 1, last)]
        indent = os.path.commonprefix([
            re.match(r"[ \t]*", text[a:b]).group() for a, b in bounds if text[a:b].strip()  # type: ignore[union-attr]
        ])
        where = {"file": self._shown(path, given.at)} if path else {"at": PLANNED}
        shown = ShownExtract(**(given.model_dump(exclude={"text"}) | where), start=first)
        shown.rows = _rows(text, kinds, marks, [(min(a + len(indent), b), b) for a, b in bounds])
        return shown, warnings, pointers

    def _shown(self, path: Path, at: str) -> str:
        return Path(os.path.relpath(path, self._place(at)[0])).as_posix()

    # ---------- the files ----------

    def _place(self, at: str) -> tuple[Path, SourceTree]:
        """The project folder and the source tree, now or at a git revision."""
        if at in self._places:
            return self._places[at]
        if not at.startswith("git:"):
            raise fault(f"`at: {at}`: use code or git:<ref>. A model has no source text.")
        from git import InvalidGitRepositoryError, Repo

        from code_constraints.web.app import _checkout

        root, tree = self._places["code"]
        try:
            repo = Repo(root, search_parent_directories=True)
        except InvalidGitRepositoryError as exc:
            raise fault(f"not a git repo: {root}") from exc
        top = Path(repo.working_tree_dir or root).resolve()
        self._tmp.append(tempfile.TemporaryDirectory(prefix="cdec-code-", ignore_cleanup_errors=True))
        # `resolve`: a short name of Windows in the path would make each file look foreign.
        copy = _checkout(repo, at[4:], Path(self._tmp[-1].name).resolve() / "tree")
        self._places[at] = (copy / root.relative_to(top), tree.rebase(top, copy))
        return self._places[at]

    def _read(self, path: Path) -> tuple[str, str]:
        if path not in self._files:
            try:
                data = path.read_bytes()
            except OSError as exc:
                raise fault(f"cannot read {path.name}: {exc.strerror}") from exc
            if len(data) > MAX_BYTES or b"\0" in data:
                raise fault(f"{path.name} is not a text file to read")
            text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            self._files[path] = text, _kinds(path.name, text)
        return self._files[path]

    # ---------- the symbols ----------

    def _units(self, at: str, path: Path | None, word: str = "") -> Iterator[tuple[Path, Unit]]:
        """The functions and the classes of one file, or of the source tree."""
        from code_constraints.abstraction import frontend

        _, tree = self._place(at)
        lang = self._lang
        if path is not None:
            suffix = path.suffix.lower()
            speaks = [lang, *frontend.languages()]
            known = [x for x in speaks if suffix in frontend.profile(x)["grammar"]]
            if not known:
                raise fault(f"cdec reads no symbols in {path.name}. Use `lines` in place of `symbol`.")
            lang = known[0]
            files = [(path, tree.module_of(path) or Path(path.name))]
        else:
            files = [(f.path, f.module) for f in frontend.source_files(tree, frontend.profile(lang))]
        reader = frontend.Frontend(lang)
        for file, module in files:
            if file not in self._symbols:
                try:
                    data = file.read_bytes()
                except OSError:  # open in another program, or a broken link
                    continue
                if word.encode() not in data:
                    continue
                self._symbols[file] = reader.index(data, file.name, module.as_posix())
            for unit in self._symbols[file]:
                yield file, unit

    def _find(self, given: Extract) -> tuple[Path, int, int, int]:
        """The file, the first and the last line of a symbol, and how many more
        definitions of that name are in the file."""
        wanted = given.symbol
        path = self.path(given.file, given.at) if given.file else None
        last = wanted.rpartition(".")[2]
        hits = [(f, u) for f, u in self._units(given.at, path, last) if _matches(wanted, u.qualname)]
        names = {u.qualname for _, u in hits}
        # The full name wins. `Invoice` is the class and not its constructor.
        hits = [h for h in hits if h[1].qualname == wanted] or [
            h for h in hits if h[1].qualname.rpartition(".")[0] not in names
        ]
        places = list(dict.fromkeys((f, u.qualname) for f, u in hits))
        if len(places) > 1:
            found = ", ".join(f"{name} ({self._shown(f, given.at)})" for f, name in places[:10])
            raise fault(f"{wanted} is the name of {len(places)} symbols: {found}. Give the full name, or the `file`.")
        if not places:
            # The same last name first, then the names that look the same.
            size = wanted.count(".") + 1
            known = {".".join(u.qualname.split(".")[-size:]): u.qualname for _, u in self._units(given.at, path)}
            near = [q for q in known.values() if q.endswith(f".{last}")]
            near += [known[n] for n in difflib.get_close_matches(wanted, known, 5, 0.5)]
            raise fault(
                f"no symbol {wanted!r} in {given.file or 'the source folders'}. "
                f"Near: {', '.join(dict.fromkeys(near[:8])) or '(nothing near it)'}"
            )
        file, unit = hits[0]
        return file, _first_line(unit.node), unit.node.end_point[0] + 1, len(hits) - 1


def _matches(wanted: str, qualname: str) -> bool:
    """`billing.Invoice.settle` and `Invoice.settle` both name
    `billing.invoice.Invoice.settle`: the model has no module name."""
    want = wanted.split(".")
    have = [p for p in qualname.split(".") if p != "<locals>"]
    rest = iter(have)
    return want[-1] == have[-1] and all(part in rest for part in want)


def _first_line(node: Any) -> int:
    """The line where a definition starts, with its tags and its comments."""
    while node.parent is not None and node.parent.type in _WRAPPERS:
        node = node.parent
    top: int = node.start_point[0]
    above = node.prev_sibling
    while above is not None and "comment" in above.type and above.end_point[0] in (top - 1, top):
        before = above.prev_sibling
        if before is not None and before.end_point[0] == above.start_point[0] and before.end_point[1] > 0:
            break  # the comment is about the code on its own line
        top, above = above.start_point[0], before
    return top + 1


def _is_named(extract: Extract, name: str) -> bool:
    if extract.symbol:
        return _matches(name, extract.symbol) or _matches(extract.symbol, name)
    return name in (extract.file, Path(extract.file).name)


# ---------- the text ----------


def _spans(text: str, wanted: str, start: int, end: int) -> tuple[list[tuple[int, int]], str]:
    """Where a mark is, and the extract that it points to. The white space does
    not count, so a mark can go over some lines."""

    def find(words: str) -> list[tuple[int, int]]:
        parts = [r"\s+".join(map(re.escape, part.split())) for part in words.split(" ... ")]
        if not all(parts):
            return []
        return [m.span() for m in re.compile(r"[\s\S]*?".join(parts)).finditer(text, start, end)]

    # `-> float` is also code: the text as it is comes first.
    spans = find(wanted)
    head, arrow, target = wanted.rpartition(" -> ")
    return (spans, "") if spans or not arrow else (find(head), target.strip())


def _near(wanted: str, text: str, starts: list[int], first: int, last: int) -> str:
    lines = [text[starts[n] : starts[n + 1]].strip() for n in range(first - 1, last)]
    head = wanted.rpartition(" -> ")[0] or wanted
    near = difflib.get_close_matches(head, [x for x in lines if x], 3, 0.3)
    return " | ".join(near) or "(nothing near it)"


_KINDS = (("c", "Comment"), ("s", "Literal.String"), ("n", "Literal.Number"), ("k", "Keyword"),
          ("k", "Operator.Word"), ("f", "Name.Function"), ("f", "Name.Class"), ("d", "Name.Decorator"))


def _kinds(name: str, text: str) -> str:
    """A letter for each character: the kind of its token, or a space."""
    from pygments.lexers import (  # type: ignore[import-untyped]
        get_lexer_by_name,
        get_lexer_for_filename,
    )
    from pygments.token import string_to_tokentype  # type: ignore[import-untyped]
    from pygments.util import ClassNotFound  # type: ignore[import-untyped]

    # The line breaks at the start and the end stay, or each line has the wrong number.
    options: dict[str, Any] = {"stripnl": False, "ensurenl": False}
    try:
        if name.endswith(".svelte"):
            lexer = get_lexer_by_name("html", **options)
        else:
            lexer = get_lexer_for_filename(name, text, **options)
    except ClassNotFound:
        return " " * len(text)
    types = [(letter, string_to_tokentype(kind)) for letter, kind in _KINDS]
    out = "".join(
        next((letter for letter, kind in types if token in kind), " ") * len(value)
        for token, value in lexer.get_tokens(text)
    )
    return out if len(out) == len(text) else " " * len(text)
