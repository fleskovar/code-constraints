"""Tests for `cdec apm`: the hcm bundle, deployed as an APM package.

The install tests drive the real `apm` command in a temporary project, with a
temporary home folder. They are skipped where apm is not installed.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from code_constraints.cli import apm as bridge
from code_constraints.cli.hcm import BUNDLE_DIR


def test_package_has_every_resource_of_the_bundle(tmp_path):
    """The APM package carries each skill, subagent, command and the context."""
    pkg = bridge.build_package(tmp_path / "pkg")
    hcm = yaml.safe_load((BUNDLE_DIR / "hcm.yaml").read_text(encoding="utf-8"))
    apm = yaml.safe_load((pkg / "apm.yml").read_text(encoding="utf-8"))

    assert (apm["name"], apm["version"]) == (hcm["name"], hcm["version"])

    def names(folder, glob):
        return sorted(p.name.split(".")[0] for p in folder.glob(glob))

    assert names(pkg / ".apm/skills", "*/") == names(BUNDLE_DIR / "skills", "*/")
    assert names(pkg / ".apm/agents", "*.agent.md") == names(BUNDLE_DIR / "subagents", "*.md")
    assert names(pkg / ".apm/prompts", "*.prompt.md") == names(BUNDLE_DIR / "commands", "*.md")
    context = (BUNDLE_DIR / "context" / "10-code-constraints.md").read_text(encoding="utf-8")
    instructions = (pkg / ".apm/instructions/code-constraints.instructions.md").read_text(encoding="utf-8")
    assert context.strip() in instructions


needs_apm = pytest.mark.skipif(shutil.which("apm") is None, reason="apm is not installed")
IN_ENV = "lib/python3/site-packages/code_constraints/cli/_assets/apm/code-constraints"


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


@pytest.fixture
def project(tmp_path, home):
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    return project


def use_install(monkeypatch, env: Path) -> Path:
    """Act as the cdec that is installed (not from a checkout) in `env`."""
    package = bridge.build_package(env / IN_ENV)
    monkeypatch.setattr(bridge, "PACKAGE_DIR", package)
    monkeypatch.setattr(bridge, "_IS_CHECKOUT", False)
    return package


def install(project: Path, *targets: str) -> None:
    bridge.install_here(targets, root=project, echo=lambda _: None)


def manifest(project: Path) -> dict:
    return yaml.safe_load((project / "apm.yml").read_text(encoding="utf-8"))


def test_recorded_path(tmp_path, home):
    root = tmp_path / "project"
    assert bridge.recorded_path(root / ".venv/pkg", root) == "./.venv/pkg"
    assert bridge.recorded_path(home / "App Data/pkg", root) == "~/App Data/pkg"
    assert bridge.recorded_path(tmp_path / "opt/pkg", root) == (tmp_path / "opt/pkg").as_posix()
    with pytest.raises(bridge.ApmError, match="temporary cache"):
        bridge.recorded_path(home / ".cache/uv/archive-v0/x/pkg", root)


@pytest.mark.parametrize(
    "field",
    ["", "targets:\n  - claude\n", "targets:\n- claude\n", "targets: [claude]\n", "target: claude\n"],
)
def test_declare_targets_keeps_the_rest_of_the_file(tmp_path, field):
    before, after = "# mine\nname: x\n", "# also mine\nversion: 1.0.0\n"
    (tmp_path / "apm.yml").write_text(before + field + after, encoding="utf-8")
    bridge._declare_targets(tmp_path, ["claude", "copilot"])
    text = (tmp_path / "apm.yml").read_text(encoding="utf-8")
    assert "# mine\n" in text and "# also mine\n" in text
    assert manifest(tmp_path) == {"name": "x", "version": "1.0.0", "targets": ["claude", "copilot"]}


@needs_apm
def test_install_upgrade_and_uninstall(project, monkeypatch):
    """apm reads the package in the installation, and the project gets no copy."""
    package = use_install(monkeypatch, project / ".venv")
    skill = project / ".claude/skills/cdec-gate/SKILL.md"

    install(project, "claude")
    assert skill.is_file()
    assert (project / ".claude/agents/cdec-architect.md").is_file()
    assert (project / ".claude/commands/cdec-plan.md").is_file()
    assert (project / ".claude/rules/code-constraints.md").is_file()
    assert manifest(project)["dependencies"]["apm"] == [f"./.venv/{IN_ENV}"]
    # Only the files that apm itself needs.
    assert {p.name for p in project.iterdir()} == {
        ".git", ".venv", ".claude", "apm.yml", "apm.lock.yaml",
        ".gitattributes", ".gitignore", "apm_modules", ".apm-local",
    }

    # The upgrade changes the installed package. A plain `apm install` follows it.
    (package / ".apm/skills/cdec-gate/SKILL.md").write_text(
        "---\nname: cdec-gate\ndescription: x\n---\nNEW VERSION\n", encoding="utf-8"
    )
    shutil.rmtree(package / ".apm/skills/cdec-simplify")
    subprocess.run(["apm", "install"], cwd=project, check=True)
    assert "NEW VERSION" in skill.read_text(encoding="utf-8")
    assert not (project / ".claude/skills/cdec-simplify").exists()

    bridge.uninstall_here(root=project)
    assert not any(p.is_file() for p in (project / ".claude").rglob("*"))
    assert (package / "apm.yml").is_file()
    with pytest.raises(bridge.ApmError, match="has no code-constraints package"):
        bridge.uninstall_here(root=project)


@needs_apm
@pytest.mark.parametrize("folder_is_gone", [False, True])
def test_install_replaces_the_package_that_old_versions_built(project, monkeypatch, folder_is_gone):
    old = "./.cdec_cache/apm/code-constraints"
    bridge.build_package(project / old)
    (project / ".cdec_cache/.gitignore").write_text("*\n", encoding="utf-8")
    subprocess.run(["apm", "install", old, "--target", "claude"], cwd=project, check=True)
    if folder_is_gone:
        shutil.rmtree(project / ".cdec_cache")
    use_install(monkeypatch, project / ".venv")

    install(project)  # no target: apm.yml has it
    assert manifest(project)["dependencies"]["apm"] == [f"./.venv/{IN_ENV}"]
    assert (project / ".claude/skills/cdec-gate/SKILL.md").is_file()
    assert not (project / ".cdec_cache").exists()


@needs_apm
def test_a_target_is_added_and_a_failure_changes_nothing(project, monkeypatch):
    use_install(monkeypatch, project / ".venv")
    with pytest.raises(bridge.ApmError, match="name the harnesses"):
        install(project)
    install(project, "claude")
    before = (project / "apm.yml").read_bytes()
    with pytest.raises(bridge.ApmError):
        install(project, "no-such-target")
    assert (project / "apm.yml").read_bytes() == before

    install(project, "copilot")
    subprocess.run(["apm", "install", "--frozen"], cwd=project, check=True)
    assert manifest(project)["targets"] == ["claude", "copilot"]
    assert (project / ".claude/agents/cdec-architect.md").is_file()
    assert (project / ".github/agents/cdec-architect.agent.md").is_file()
