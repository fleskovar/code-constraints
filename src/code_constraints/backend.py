"""The analysis backend: the Python engines, or the compiled Odin port.

`backend: odin` in `.cdec/rules.yaml` (set with `cdec set --backend odin`)
sends the analysis of a project to the Odin binary that ships in the package
(`code_constraints/_bin/<platform>/cdec-odin[.exe]`). `CDEC_BACKEND=python|odin`
overrides the file, for one shell or one CI job.

Two levels use the setting:

* `cdec` hands a whole command to the binary when the binary does all of it
  (`forwarded_argv`): parse, convert, the diffs, check, exceptions.
* Everything else stays in Python, but its engine entry points ask the
  binary: the parse (`lint.pipeline.parse_source`), the conformance analysis
  (`enforce.engine.enforce`), the lock fingerprints
  (`lock.engine.collect_targets`) and the abstraction candidates
  (`abstraction.find_candidates`). The web app, `init`, `reference set`, the
  history and the timeline therefore read the code with the same engine as the
  forwarded commands.

The two backends give the same models, keys and reports, with one exception:
the Odin port digests Python locks as `py-ts/1`, the Python engine as
`py-ast/1`. A lock recorded with one reports `algo-mismatch` with the other.

This module imports no engine, so the engines stay decoupled: each one asks it
one question and gets plain data back.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from code_constraints.core.sources import Source, SourceTree

BACKENDS = ("python", "odin")
DEFAULT = "python"
SETTING = "backend"
ENV = "CDEC_BACKEND"
BIN_ENV = "CDEC_ODIN_BIN"
BIN_DIR = Path(__file__).resolve().parent / "_bin"

# The commands that the Odin binary implements end to end. `check` with
# `-A reference` stays in Python, because the Python side records the
# checkpoint in the project history. `locks` also stays in Python: the binary has
# no SOURCE, no `--json` and no state for each digest.
_FORWARDED = frozenset(
    {"parse", "convert", "diff", "diff-vs-xmi", "diff-xmi", "check", "exceptions", "baseline"}
)
# The ones that read a `.cdec/` folder.
_WITH_CONFIG = frozenset({"check", "exceptions", "baseline"})


class BackendError(RuntimeError):
    """The Odin backend is chosen but cannot run."""


# ---------- the setting ----------

def find_rules_file(start: Path) -> Path | None:
    """The rules.yaml of the codebase that `start` is in: in the `.cdec/` of
    `start`, or of a folder above it up to the git root. Mirrors
    `lint.config.find_config_dir`."""
    from code_constraints.core.codebases import governing

    current = start.resolve()
    for folder in (current, *current.parents):
        candidate = governing(folder / ".cdec", current) / "rules.yaml"
        if candidate.is_file():
            return candidate
        if (folder / ".git").exists():
            break
    return None


def file_backend(rules_file: Path | None) -> str:
    """The `backend:` setting of a rules.yaml, or the default."""
    if rules_file is None or not rules_file.is_file():
        return DEFAULT
    from code_constraints.core.rulesdoc import RulesFileError, load_document

    try:
        value = load_document(rules_file).get(SETTING)
    except RulesFileError:
        return DEFAULT
    return value if value in BACKENDS else DEFAULT


def configured(start: Source | None = None, rules_file: Path | None = None) -> str:
    """The backend for a project: `$CDEC_BACKEND`, else the `backend:` of its
    rules.yaml (found from `start`), else python."""
    env = os.environ.get(ENV, "").strip().lower()
    if env in BACKENDS:
        return env
    if rules_file is None:
        tree = SourceTree.of(start or Path.cwd())
        rules_file = tree.config_dir / "rules.yaml" if tree.config_dir else find_rules_file(tree.root)
    return file_backend(rules_file)


def set_backend(rules_file: Path, backend: str) -> None:
    """Write `backend:` into rules.yaml, keeping every other byte."""
    if backend not in BACKENDS:
        raise ValueError(f"backend must be one of {', '.join(BACKENDS)}, not {backend!r}")
    if backend == "odin":
        binary()  # refuse a setting that cannot run on this machine
    from code_constraints.core.rulesdoc import set_setting

    set_setting(rules_file, SETTING, backend)


# ---------- the binary ----------

def platform_tag() -> str:
    """`windows-amd64`, `linux-x86_64`, `darwin-arm64`: the folder of `_bin/`."""
    system = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, sys.platform)
    if system.startswith("linux"):
        system = "linux"
    return f"{system}-{platform.machine().lower()}"


def _exe(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def binary() -> Path:
    """The Odin binary: `$CDEC_ODIN_BIN`, the one in the package, or the
    one built in a source checkout (`cdec-odin/bin/`)."""
    candidates: list[Path] = []
    if os.environ.get(BIN_ENV):
        candidates.append(Path(os.environ[BIN_ENV]))
    candidates.append(BIN_DIR / platform_tag() / _exe("cdec-odin"))
    candidates.append(Path(__file__).resolve().parents[2] / "cdec-odin" / "bin" / _exe("cdec"))
    for path in candidates:
        if path.is_file():
            return path
    raise BackendError(
        f"the Odin backend is not available for {platform_tag()}: no "
        f"{BIN_DIR / platform_tag() / _exe('cdec-odin')}. Set {BIN_ENV} to a "
        f"built cdec-odin binary, or use `cdec set --backend python`."
    )


def available() -> list[str]:
    """The backends that can run on this machine."""
    try:
        binary()
    except BackendError:
        return ["python"]
    return list(BACKENDS)


def _run(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    # No console window for a child of the web app or the MCP server.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.run([str(binary()), *args], capture_output=True, creationflags=flags, check=False)


def _engine(command: str, root: Source | str, lang: str, *extra: str) -> Any:
    """Run one engine command of the binary and return its JSON. Raises
    `EngineError` with the binary's message, and its exit code."""
    tree = SourceTree.of(root).require()
    folders = map(str, tree.folders) if tree.folders != (tree.root,) else ()
    done = _run([command, str(tree.root), *folders, "--lang", lang, *extra])
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip() or f"cdec-odin {command} failed"
        raise EngineError(message, done.returncode)
    return json.loads(done.stdout.decode("utf-8"))


class EngineError(RuntimeError):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


# ---------- the engine entry points ----------

def uses_odin(root: Source | str) -> bool:
    """True when the project that holds `root` uses the Odin backend."""
    return configured(SourceTree.of(root)) == "odin"


def odin_parse(root: Source | str, lang: str) -> Any:
    """The model of a source tree, parsed by the Odin binary (a `Project`)."""
    from code_constraints.core.editor_io import project_from_json

    return project_from_json(_engine("model", root, lang))


def odin_findings(root: Source | str, lang: str) -> list[Any]:
    """The tag-conformance findings of a source tree (`Finding`s)."""
    from code_constraints.enforce.model import Finding

    return [Finding(**row) for row in _engine("findings", root, lang)]


def odin_lockables(root: Source | str, lang: str, include_docstrings: bool) -> list[Any]:
    """Every lockable element with its digest (`LockTarget`s). Exit 3 is a
    language with no fingerprinter."""
    from code_constraints.lock.model import LockTarget

    extra = ("--include-docstrings",) if include_docstrings else ()
    rows = _engine("lockables", root, lang, *extra)
    return [LockTarget(**row) for row in rows]


def odin_abstractions(root: Source | str, lang: str, threshold: float, min_tokens: int) -> list[Any]:
    """The abstraction candidates of a source tree (the rows of
    `code_constraints.abstraction.find_candidates`)."""
    rows: list[Any] = _engine("abstractions", root, lang, "--threshold", repr(threshold), "--min-tokens", str(min_tokens))
    return rows


# ---------- the CLI ----------

def _take(argv: list[str], name: str) -> tuple[str | None, list[str]]:
    """The value of an option, and `argv` without it."""
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1], argv[:i] + argv[i + 2:]
        if arg.startswith(name + "="):
            return arg[len(name) + 1:], argv[:i] + argv[i + 1:]
    return None, argv


def forwarded_command(argv: list[str]) -> bool:
    """Does `cdec <argv>` go to the Odin binary?"""
    return forwarded_argv(argv) is not None


def forwarded_argv(argv: list[str]) -> list[str] | None:
    """The arguments of the Odin binary for `cdec <argv>`, or None for a command
    that runs in Python. Only a command that the binary implements end to end,
    in a project whose backend is odin, goes to the binary.

    The CLI of the binary knows one folder of code and one codebase. So a
    codebase is given to it as `--config`, and a list of folders stays in Python,
    which calls the binary for the engines.
    """
    from code_constraints.core import codebases

    name, argv = _take(argv, "--codebase")
    if not argv or argv[0] not in _FORWARDED:
        return None
    if argv[0] == "check":
        accepted = ",".join(
            argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("-A", "--automatic-exceptions")
        )
        accepted += "," + ",".join(a.split("=", 1)[1] for a in argv if a.startswith("--automatic-exceptions="))
        if any(w.strip().lower() in ("reference", "all") for w in accepted.split(",")):
            return None
        # Python reads the old revision through the source folders of the project.
        if _take(argv, "--base-ref")[0]:
            return None
    config, rest = _take(argv, "--config")
    if argv[0] in _WITH_CONFIG and (name or codebases.master_file(Path(config or ".cdec")).is_file()):
        if len(rest) < 2 and argv[0] in ("exceptions", "baseline") or "--help" in rest:
            return None
        try:
            config_dir = codebases.resolve(Path(config or ".cdec"), name)
        except codebases.CodebaseError:
            return None  # every codebase, or a fault that the Python CLI reports
        rules_file: Path | None = config_dir / "rules.yaml"
        argv = [*rest, "--config", str(config_dir)]
    else:
        rules_file = Path(config) / "rules.yaml" if config else find_rules_file(Path.cwd())
        if name or (rules_file and codebases.home(rules_file.parent) != rules_file.parent):
            return None
    if configured(rules_file=rules_file) != "odin" or _several_folders(rules_file):
        return None
    return argv


def _several_folders(rules_file: Path | None) -> bool:
    if rules_file is None or not rules_file.is_file():
        return False
    from code_constraints.core.rulesdoc import RulesFileError, load_document

    try:
        doc = load_document(rules_file)
    except RulesFileError:
        return False
    scopes = doc.get("scopes")
    steps = scopes.values() if isinstance(scopes, dict) else ()
    return any(isinstance(value, list) for value in (doc.get("source"), *steps))


def run_forwarded(argv: list[str]) -> int:
    """Run `cdec <argv>` with the Odin binary, on this console."""
    return subprocess.call([str(binary()), *argv])
