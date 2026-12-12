"""`cdec apm` — deploy the bundled agent configuration with APM.

APM (the Agent Package Manager) installs a package from a folder. This module
builds that package from the hcm bundle that ships in this installation: the
skills, the subagents, the commands and the context section. Thus a project gets
the agent files of its own code-constraints version, and nothing comes from the
network. The hcm bundle stays the one source; the APM layout is derived from it.

Everything here drives the `apm` command as a subprocess, like `cli/hcm.py`.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import yaml

from code_constraints.cli.hcm import BUNDLE_DIR, BUNDLE_NAME
from code_constraints.web.workspace import ensure_cache

# Relative, with forward slashes: apm.yml records the path as given, and a team
# commits apm.yml. `.cdec_cache/` ignores itself in git.
CACHE = ".cdec_cache"
PACKAGE_PATH = f"./{CACHE}/apm/{BUNDLE_NAME}"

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


def _run(apm: str, *args: str, cwd: Path) -> None:
    """Run one apm command, streaming its output. Raise ApmError on failure."""
    result = subprocess.run([apm, *args], cwd=cwd, check=False)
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


def install_here(
    targets: Sequence[str] = (),
    *,
    root: Path | None = None,
    echo: Callable[[str], object] = print,
) -> None:
    """Build the package of this installation in the project, then `apm install` it.

    Run it again after an upgrade of code-constraints: it builds the package of
    the new version, and APM replaces the files that it deployed before.
    """
    root = root or Path.cwd()
    apm = find_apm()
    ensure_cache(root / CACHE)
    build_package(root / PACKAGE_PATH)
    # APM keeps only the last `--target` flag, so the harnesses go in one value.
    _run(apm, "install", PACKAGE_PATH, *(["--target", ",".join(targets)] if targets else []), cwd=root)
    echo('After each upgrade of code-constraints, run "cdec apm install" in this project.')


def uninstall_here(*, root: Path | None = None) -> None:
    """Remove the deployed files and the dependency, then the package folder."""
    root = root or Path.cwd()
    _run(find_apm(), "uninstall", PACKAGE_PATH, cwd=root)
    shutil.rmtree(root / PACKAGE_PATH, ignore_errors=True)
