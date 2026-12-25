"""`cdec apm` — deploy the bundled agent configuration with APM.

APM (the Agent Package Manager) installs a package from a folder, and `apm.yml`
records the path of that folder. The package is part of this installation, at
`cli/_assets/apm/code-constraints/`. Thus a project gets the agent files of its
own code-constraints version, nothing comes from the network, and the project
holds no copy of the package.

The hcm bundle stays the one source. `build_package` derives the APM layout from
it: `hatch_build.py` calls it for each wheel and sdist, and a source checkout
(an editable install) calls it on each `cdec apm install`.

Everything here drives the `apm` command as a subprocess, like `cli/hcm.py`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import yaml

from code_constraints.cli.hcm import BUNDLE_DIR, BUNDLE_NAME

# Not resolved: a link in a project `.venv` must stay a path in the project.
# Keep this folder in each release, because the projects record it in apm.yml.
PACKAGE_DIR = Path(__file__).absolute().parent / "_assets" / "apm" / BUNDLE_NAME
# Only a source checkout has this file, three folders above `cli/`.
_IS_CHECKOUT = (Path(__file__).resolve().parents[3] / "hatch_build.py").is_file()

# Up to 0.1.5, `cdec apm install` built the package in the project, here.
_OLD_CACHE = ".cdec_cache"

APM_HOMEPAGE = "https://github.com/microsoft/apm"

# hcm folder -> (APM folder under .apm/, file suffix). APM reads these names.
_RENAMED = {"subagents": ("agents", ".agent.md"), "commands": ("prompts", ".prompt.md")}


class ApmError(Exception):
    """Raised when apm is missing or one of its commands fails.

    `code` is the exit status to hand back: apm's own when it ran and failed.
    """

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def find_apm() -> str:
    apm = shutil.which("apm")
    if apm is None:
        raise ApmError(f"apm is not installed. See {APM_HOMEPAGE}")
    return apm


def _run(apm: str, *args: str, cwd: Path, quiet: bool = False) -> None:
    """Run one apm command, streaming its output. Raise ApmError on failure.
    `quiet` shows the output only when the command fails."""
    result = subprocess.run(
        [apm, *args], cwd=cwd, check=False, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE if quiet else None, stderr=subprocess.STDOUT if quiet else None,
    )
    if quiet and result.returncode != 0:
        print(result.stdout, file=sys.stderr)
    if result.returncode != 0:
        raise ApmError(f"`apm {' '.join(args)}` failed.", code=result.returncode)


def build_package(dest: Path, bundle: Path | None = None) -> Path:
    """Write `bundle` (default: the bundle of this installation) as an APM
    package in `dest`, in place of an older one."""
    bundle = bundle or BUNDLE_DIR
    manifest = yaml.safe_load((bundle / "hcm.yaml").read_text(encoding="utf-8"))
    if dest.exists():
        shutil.rmtree(dest)
    primitives = dest / ".apm"
    shutil.copytree(
        bundle / "skills", primitives / "skills", ignore=shutil.ignore_patterns("__pycache__")
    )
    for source, (folder, suffix) in _RENAMED.items():
        (primitives / folder).mkdir(parents=True)
        for path in sorted((bundle / source).glob("*.md")):
            shutil.copyfile(path, primitives / folder / f"{path.stem}{suffix}")
    # One always-on instruction file (no `applyTo`): for Claude Code it becomes
    # `.claude/rules/code-constraints.md`, which loads in each session.
    context = "\n\n".join(
        path.read_text(encoding="utf-8").strip() for path in sorted((bundle / "context").glob("*.md"))
    )
    (primitives / "instructions").mkdir()
    (primitives / "instructions" / f"{BUNDLE_NAME}.instructions.md").write_text(
        "---\ndescription: How to work in a project gated by code-constraints (cdec).\n---\n\n"
        f"{context}\n",
        encoding="utf-8",
    )
    (dest / "apm.yml").write_text(
        yaml.safe_dump(
            {
                "name": BUNDLE_NAME,
                "version": manifest["version"],
                "description": manifest["description"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return dest


def package_dir() -> Path:
    """The APM package of this installation. A checkout builds it again, so that
    it follows the edits of the bundle."""
    if _IS_CHECKOUT:
        build_package(PACKAGE_DIR)
    if not (PACKAGE_DIR / "apm.yml").is_file():
        raise ApmError(
            f"the APM package is missing from this installation ({PACKAGE_DIR}). "
            "Reinstall code-constraints."
        )
    return PACKAGE_DIR


def recorded_path(package: Path, root: Path) -> str:
    """The path of `package` for apm.yml, with forward slashes: relative in the
    project, `~/` below the home folder, or absolute."""
    for path, base in ((package, root), (package.resolve(), root.resolve())):
        if path.is_relative_to(base):
            return f"./{path.relative_to(base).as_posix()}"
    # `uvx` and `pipx run` use a cache. The next `apm install` fails when it is gone.
    if {part.lower() for part in package.parts} & {".cache", "cache", "caches"}:
        raise ApmError(
            f"this cdec runs from a temporary cache ({package}). Install code-constraints "
            "in the project environment, or with `pipx install` or `uv tool install`."
        )
    if package.is_relative_to(Path.home()):
        return f"~/{package.relative_to(Path.home()).as_posix()}"
    return package.as_posix()


def _manifest(root: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load((root / "apm.yml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except yaml.YAMLError as exc:
        raise ApmError(f"apm.yml is not valid YAML: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _installed(root: Path) -> list[str]:
    """The paths in apm.yml that name our package, from any installation."""
    entries = (_manifest(root).get("dependencies") or {}).get("apm") or []
    ours = re.compile(rf"(\./{re.escape(_OLD_CACHE)}|.*/code_constraints/cli/_assets)/apm/{BUNDLE_NAME}/?")
    return [e for e in entries if isinstance(e, str) and ours.fullmatch(e.replace("\\", "/"))]


def _split(targets: object) -> list[str]:
    """Targets as a list. APM accepts a list and a string with commas."""
    values: Iterable[object] = targets if isinstance(targets, (list, tuple)) else [targets or ""]
    return [name.strip() for value in values for name in str(value).split(",") if name.strip()]


def _declared_targets(root: Path) -> list[str]:
    manifest = _manifest(root)
    return _split(manifest.get("targets") or manifest.get("target"))


def _active_targets(apm: str, root: Path) -> list[str]:
    """The harnesses that APM detects from the folders of the project."""
    result = subprocess.run(
        [apm, "targets", "--json"], cwd=root, capture_output=True, text=True, check=False
    )
    try:
        return [row["target"] for row in json.loads(result.stdout) if row["status"] == "active"]
    except (ValueError, KeyError, TypeError):
        return []


def _declare_targets(root: Path, targets: list[str]) -> None:
    """Write `targets` in an existing apm.yml. APM writes the field only in a new
    file, and its next plain install removes the files of an undeclared target.
    This edits the text, because a YAML dump loses the comments of the user."""
    path = root / "apm.yml"
    text = path.read_text(encoding="utf-8")
    block = "targets:\n" + "".join(f"  - {name}\n" for name in targets)
    field = re.compile(r"^targets?:[^\n]*\n?(?:[ \t]*- [^\n]*\n?|[ \t]+\S[^\n]*\n?)*", re.MULTILINE)
    edited, count = field.subn(lambda _: block, text, count=1)
    if not count:
        edited = f"{text.rstrip()}\n{block}"
    expected = {k: v for k, v in _manifest(root).items() if k != "target"} | {"targets": targets}
    try:
        correct = yaml.safe_load(edited) == expected
    except yaml.YAMLError:
        correct = False
    if not correct:
        raise ApmError(f"cannot edit apm.yml. Set `targets: [{', '.join(targets)}]` in it, then try again.")
    path.write_text(edited, encoding="utf-8", newline="\n")


def _uninstall(apm: str, path: str, root: Path) -> None:
    # With no package folder to compare with, APM can leave files in the project.
    # This option lets it delete the files that match the hashes in the lockfile.
    gone = not (root / Path(path).expanduser()).is_dir()
    _run(apm, "uninstall", path, *(["--trust-lockfile"] if gone else []), cwd=root)


def _remove_old_package(root: Path) -> None:
    """Delete the package that older versions built in the project."""
    cache = root / _OLD_CACHE
    shutil.rmtree(cache / "apm" / BUNDLE_NAME, ignore_errors=True)
    if (cache / "apm").is_dir() and not any((cache / "apm").iterdir()):
        (cache / "apm").rmdir()
        # The viewer uses the same cache folder. Delete it only if nothing is in it.
        if [p.name for p in cache.iterdir()] == [".gitignore"]:
            shutil.rmtree(cache)


def install_here(
    targets: Sequence[str] = (),
    *,
    root: Path | None = None,
    echo: Callable[[str], object] = print,
) -> None:
    """`apm install` the package of this installation in the project.

    `targets` are added to the targets of apm.yml. An entry for the package at a
    different path (an older version, another environment) is replaced.
    """
    root = root or Path.cwd()
    apm = find_apm()
    package = package_dir()
    path = recorded_path(package, root)
    declared = _declared_targets(root)
    wanted = list(dict.fromkeys([*declared, *_split(targets)]))
    names = wanted or _active_targets(apm, root)
    if not names:
        raise ApmError("name the harnesses, for example: -t claude", code=2)
    # APM keeps only the last `--target` flag, so the harnesses go in one value.
    target = ("--target", ",".join(names))
    moved = [old for old in _installed(root) if old != path]
    # A failure here (an unknown target, for example) leaves the old install as it is.
    if moved:
        # APM refuses two packages with one name, so check outside of the project.
        with tempfile.TemporaryDirectory() as empty:
            _run(apm, "install", package.as_posix(), *target, "--dry-run", cwd=Path(empty), quiet=True)
    else:
        _run(apm, "install", path, *target, "--dry-run", cwd=root, quiet=True)
    for old in moved:
        _uninstall(apm, old, root)
    manifest = root / "apm.yml"
    before = manifest.read_bytes() if manifest.is_file() else None
    if before is not None and wanted != declared:
        _declare_targets(root, wanted)
    try:
        _run(apm, "install", path, *target, cwd=root)
    except ApmError:
        if before is not None:
            manifest.write_bytes(before)
        raise
    _remove_old_package(root)
    echo(f"apm.yml reads the package from {path}")
    echo('After each upgrade of code-constraints, run "cdec apm install" in this project.')


def uninstall_here(*, root: Path | None = None) -> None:
    """Remove the deployed files and the dependency. The package itself stays: it
    is part of the installation."""
    root = root or Path.cwd()
    apm = find_apm()
    installed = _installed(root)
    if not installed:
        raise ApmError(f"apm.yml in {root} has no {BUNDLE_NAME} package.")
    for path in installed:
        _uninstall(apm, path, root)
    _remove_old_package(root)
