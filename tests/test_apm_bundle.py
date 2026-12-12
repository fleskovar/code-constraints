"""Tests for `cdec apm`: the hcm bundle, deployed as an APM package.

The install test drives the real `apm` command in a temporary project. It is
skipped where apm is not installed.
"""

from __future__ import annotations

import shutil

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


@pytest.mark.skipif(shutil.which("apm") is None, reason="apm is not installed")
def test_install_upgrade_and_uninstall(tmp_path, monkeypatch):
    """A second install deploys the files of the new version; uninstall removes them."""
    project = tmp_path / "project"
    (project / ".claude").mkdir(parents=True)
    bundle = shutil.copytree(BUNDLE_DIR, tmp_path / "bundle")
    monkeypatch.setattr(bridge, "BUNDLE_DIR", bundle)
    skill = project / ".claude/skills/cdec-gate/SKILL.md"

    bridge.install_here(["claude"], root=project, echo=lambda _: None)
    assert skill.is_file()
    assert (project / ".claude/agents/cdec-architect.md").is_file()
    assert (project / ".claude/commands/cdec-plan.md").is_file()
    assert (project / ".claude/rules/code-constraints.md").is_file()

    # The upgrade: the installed bundle changes, the deployed file follows it.
    source = bundle / "skills/cdec-gate/SKILL.md"
    source.write_text(source.read_text(encoding="utf-8") + "\nNEW VERSION\n", encoding="utf-8")
    bridge.install_here(root=project, echo=lambda _: None)
    assert "NEW VERSION" in skill.read_text(encoding="utf-8")

    bridge.uninstall_here(root=project)
    assert not any(p.is_file() for p in (project / ".claude").rglob("*"))
    assert not (project / bridge.PACKAGE_PATH).exists()
