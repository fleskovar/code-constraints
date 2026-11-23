"""Tests for the hcm bundle that ships in the package, and for `cdec hcm`.

The integration tests drive the real `hcm` command against a temporary
`HCM_HOME`, so they never touch the developer's own registry, and they install
at project scope only — `HCM_HOME` does not move the harness home folders. They
are skipped where hcm is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from code_constraints.cli import hcm as bridge
from code_constraints.cli.__main__ import app

REPO_ROOT = Path(__file__).resolve().parents[1]
HCM = shutil.which("hcm")
needs_hcm = pytest.mark.skipif(HCM is None, reason="hcm is not installed")

runner = CliRunner()


def _package_version() -> str:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def _registry_entry() -> dict:
    out = subprocess.run(
        [HCM, "registry", "list", "--json"], capture_output=True, text=True, check=True
    )
    return next(e for e in json.loads(out.stdout) if e["name"] == bridge.BUNDLE_NAME)


def test_bundle_version_matches_the_package():
    """The bundle ships inside the package, so one version describes both."""
    manifest = yaml.safe_load((bridge.BUNDLE_DIR / "hcm.yaml").read_text(encoding="utf-8"))

    assert manifest["name"] == bridge.BUNDLE_NAME
    assert manifest["version"] == _package_version()


def test_init_without_hcm_names_the_install_command(monkeypatch):
    """A missing hcm is a dead end unless the error says how to get it."""
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    result = runner.invoke(app, ["hcm", "init"])

    assert result.exit_code == 1
    assert "npm install -g harness-config-manager" in result.output


@needs_hcm
def test_bundle_passes_hcm_validation():
    # An absolute path: hcm reads a bare relative one as a GitHub reference.
    bundle = str(bridge.BUNDLE_DIR)

    assert subprocess.run([HCM, "validate", bundle], check=False).returncode == 0
    assert subprocess.run([HCM, "refs", "check", "--path", bundle], check=False).returncode == 0


@needs_hcm
def test_init_and_update_carry_the_bundle_into_a_project(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HCM_HOME", str(tmp_path / "hcm-home"))
    monkeypatch.chdir(project)

    assert runner.invoke(app, ["hcm", "init"]).exit_code == 0
    entry = _registry_entry()
    assert entry["version"] == _package_version()
    assert not entry.get("dev")

    install = [HCM, "install", bridge.BUNDLE_NAME, "-t", "claude-code", "--no-prompt"]
    assert subprocess.run(install, check=False).returncode == 0
    assert (project / ".claude/skills/cdec-architecture-first/SKILL.md").is_file()
    assert (project / ".claude/agents/cdec-architect.md").is_file()

    # Registering again is the upgrade path, so it must not mint a new entry.
    assert runner.invoke(app, ["hcm", "init"]).exit_code == 0
    assert _registry_entry()["id"] == entry["id"]

    assert runner.invoke(app, ["hcm", "update", "--no-prompt"]).exit_code == 0
    assert subprocess.run([HCM, "status"], check=False).returncode == 0

    # `update` must leave a development registration alone: re-registering it
    # without --dev would swap the working copy for a stored snapshot.
    assert runner.invoke(app, ["hcm", "init", "--dev"]).exit_code == 0
    assert runner.invoke(app, ["hcm", "update", "--no-prompt"]).exit_code == 0
    dev_entry = _registry_entry()
    assert dev_entry["dev"] is True
    assert dev_entry["id"] == entry["id"]


@needs_hcm
def test_install_follows_the_environment_not_the_registry(tmp_path, monkeypatch):
    """Each project gets the bundle of its own `.venv`, whatever is registered."""
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HCM_HOME", str(tmp_path / "hcm-home"))
    monkeypatch.chdir(project)

    def records() -> list[dict]:
        out = subprocess.run(
            [HCM, "list", "--installed", "--scope", "project", "--json"],
            capture_output=True, text=True, check=True,
        )
        return [r for r in json.loads(out.stdout) if r["bundle"] == bridge.BUNDLE_NAME]

    result = runner.invoke(app, ["hcm", "install", "-t", "claude-code"])
    assert result.exit_code == 0, result.output
    [record] = records()
    assert record["track"] == "source"
    assert record["version"] == _package_version()
    assert (project / ".claude/skills/cdec-gate/SKILL.md").is_file()
    registry = subprocess.run(
        [HCM, "registry", "list", "--json"], capture_output=True, text=True, check=True
    )
    assert bridge.BUNDLE_NAME not in {e["name"] for e in json.loads(registry.stdout)}

    # Again with no -t: the repair path after the environment moved.
    assert runner.invoke(app, ["hcm", "install"]).exit_code == 0
    assert records()[0]["track"] == "source"

    # A different registered version must not replace the version of the project.
    other = tmp_path / "other-bundle"
    shutil.copytree(bridge.BUNDLE_DIR, other)
    manifest = other / "hcm.yaml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(_package_version(), "99.0.0"),
        encoding="utf-8",
    )
    subprocess.run([HCM, "registry", "add", str(other)], check=True)
    subprocess.run([HCM, "update", "--no-prompt"], check=True)
    assert records()[0]["version"] == _package_version()

    assert runner.invoke(app, ["hcm", "uninstall"]).exit_code == 0
    assert records() == []


def _review_script():
    """The review script of the brownfield skill, loaded from the bundle.

    `run_path` compiles it from its text. An import writes `__pycache__/` into
    the bundle, and hcm then installs it and calls it a modified file.
    """
    import runpy

    return runpy.run_path(str(bridge.BUNDLE_DIR / "skills/cdec-brownfield/review_model.py"))


def test_review_script_finds_the_refactor_candidates():
    def cls(qn, kind="class", bases=(), attrs=(), ops=(), params=0):
        return {
            "name": qn.rsplit(".", 1)[-1], "qualified_name": qn, "kind": kind,
            "bases": list(bases),
            "attributes": [{"name": n, "type": t} for n, t in attrs],
            "operations": [
                {"name": o, "parameters": [{"name": f"p{i}", "type": "int"} for i in range(params)]}
                for o in ops
            ],
            "rules": [],
        }

    shared_ops = ("rename", "verify")
    model = {"packages": [
        {"qualified_name": "a", "classes": [
            cls("a.Customer", attrs=[("name", "str"), ("email", "str"), ("client", "b.Client")],
                ops=(*shared_ops, "close")),
            cls("a.Port", kind="interface", ops=("send",)),
            cls("a.Report", attrs=[("x", "int"), ("y", "int"), ("z", "int")]),
        ], "sub_packages": []},
        {"qualified_name": "b", "classes": [
            cls("b.Client", attrs=[("name", "str"), ("email", "str"), ("owner", "a.Customer")],
                ops=(*shared_ops, "archive")),
            cls("b.Adapter", bases=["Port"], ops=("send", "connect"), params=5),
            cls("b.Customer"),
        ], "sub_packages": []},
    ]}

    report = _review_script()["review"](model)
    section = lambda title: report.split(f"## {title}")[1].split("\n## ")[0]

    assert "`a.Customer`" in section("Same name in more than one place")
    assert "`a.Customer` and `b.Client`" in section("Overlapping classes")
    assert "`a.Customer` <-> `b.Client`" in section("Mutual references")
    assert "`a.Port` (interface): only `b.Adapter`" in section("Abstractions with one implementation")
    assert "`a.Report`" in section("Data classes")
    assert "`b.Adapter.send`: 5 parameters" in section("Long parameter lists")
    # An override of a base member is not an overlap with the base.
    assert "b.Adapter" not in section("Overlapping classes")


def test_review_script_reads_a_real_parse(tmp_path):
    out = tmp_path / "model.json"
    parse = ["parse", str(REPO_ROOT / "tests/fixtures/python_demo"), "--lang", "python", "--out", str(out)]
    assert runner.invoke(app, parse).exit_code == 0

    report = _review_script()["review"](json.loads(out.read_text(encoding="utf-8")))

    assert report.startswith("# Structural review:")
