"""Several source folders in one codebase (`source:` and `scopes:` as lists)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from git import Repo
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app
from code_constraints.core.sources import SourceTree
from code_constraints.lint.config import ConfigError, load_project_config
from code_constraints.lint.pipeline import parse_source

RULES = """\
rules:
  - id: tags
    type: tag-conformance
  - id: locks
    type: implementation-locks
  - id: no-new
    type: no-new-classes
"""


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """The example of the requirement: two folders in, two `misc` folders out."""
    root = tmp_path / "project"
    write(root, {
        "src/code/orders/model.py": "class Order:\n    total: int = 0\n",
        "src/code/cdec_rules.py": "def immutable(c): return c\ndef locked(c): return c\n",
        "Editor/src/panels/view.py": (
            "from cdec_rules import immutable, locked\n"
            "from orders.model import Order\n\n\n"
            "@immutable\nclass Panel(Order):\n"
            "    def rename(self, name):\n        self.name = name\n\n"
            "    @locked\n    def title(self):\n        return 'x'\n"
        ),
        "Editor/misc/tool.py": "class EditorMisc: ...\n",
        "misc/script.py": "class Misc: ...\n",
        ".cdec/rules.yaml": f"language: python\nsource: [src/code, Editor/src]\n{RULES}",
    })
    return root


def classes(source: SourceTree, lang: str = "python") -> dict[str, str]:
    model = parse_source(source, lang)
    return {c.qualified_name: c.location.file for c in model.iter_classes()}


def check(root: Path, *args: str) -> dict:
    out = CliRunner().invoke(app, ["check", "--config", str(root / ".cdec"), "--format", "json", *args])
    assert out.exit_code in (0, 1), out.output
    return json.loads(out.output)


def test_only_the_listed_folders_are_read(project: Path):
    cfg = load_project_config(project / ".cdec")
    # A package name is relative to the listed folder, a location to the project.
    assert classes(cfg.source) == {
        "orders.Order": "src/code/orders/model.py",
        "panels.Panel": "Editor/src/panels/view.py",
    }


def test_a_base_class_resolves_across_the_folders(project: Path):
    model = parse_source(load_project_config(project / ".cdec").source, "python")
    panel = next(c for c in model.iter_classes() if c.name == "Panel")
    from code_constraints.core.associations import resolve_association

    assert resolve_association(panel.bases[0], model)[0] == "orders.Order"


def test_the_source_rules_read_every_folder(project: Path):
    found = {(v["rule_id"], v["qualified_name"]) for v in check(project)["violations"]}
    assert ("tags", "panels.Panel") in found
    assert ("locks", "panels.Panel.title") in found


def test_with_nested_folders_the_innermost_one_names_the_package(tmp_path: Path):
    write(tmp_path, {"src/a/x.py": "class X: ...\n", "src/vendor/lib/b/y.py": "class Y: ...\n"})
    tree = SourceTree.at([tmp_path / "src", tmp_path / "src/vendor/lib"], tmp_path)
    assert classes(tree) == {"a.X": "src/a/x.py", "b.Y": "src/vendor/lib/b/y.py"}
    assert len(tree.files(".py")) == 2


def test_a_folder_outside_the_project_moves_the_root_up(tmp_path: Path):
    write(tmp_path, {"app/src/a/x.py": "class X: ...\n", "shared/b/y.py": "class Y: ...\n"})
    tree = SourceTree.at([tmp_path / "app/src", tmp_path / "shared"], tmp_path / "app")
    assert classes(tree) == {"a.X": "app/src/a/x.py", "b.Y": "shared/b/y.py"}


def test_one_folder_in_a_list_is_the_same_as_a_string(tmp_path: Path):
    write(tmp_path, {"src/a/x.py": "class X: ...\n"})
    assert classes(SourceTree.at([tmp_path / "src"], tmp_path)) == {"a.X": "a/x.py"}


@pytest.mark.parametrize("value", ["[]", "{a: b}", "[src, 3]", "['']"])
def test_a_bad_source_is_a_config_error(tmp_path: Path, value: str):
    write(tmp_path, {".cdec/rules.yaml": f"language: python\nsource: {value}\nrules: []\n"})
    with pytest.raises(ConfigError, match="source"):
        load_project_config(tmp_path / ".cdec")


def test_a_missing_folder_is_named(project: Path):
    tree = SourceTree.at([project / "src/code", project / "gone"], project)
    with pytest.raises(ValueError, match="gone"):
        parse_source(tree, "python")


def test_a_git_baseline_reads_the_same_folders(project: Path):
    """`--base-ref` read the whole repository before, so a class of `misc/` or a
    name with the prefix of the folder made the comparison wrong."""
    repo = Repo.init(project)
    with repo.config_writer() as config:
        config.set_value("user", "name", "t")
        config.set_value("user", "email", "t@example.com")
    repo.git.add(A=True)
    repo.index.commit("base")
    write(project, {"Editor/src/panels/added.py": "class Added: ...\n", "misc/more.py": "class More: ...\n"})
    report = check(project, "--base-ref", "HEAD", "--repo", str(project))
    new = [v["qualified_name"] for v in report["violations"] if v["rule_id"] == "no-new"]
    assert new == ["panels.Added"]


def test_typescript_and_svelte_imports_resolve_across_the_folders(tmp_path: Path):
    write(tmp_path, {
        "web/src/ui/Button.svelte": "<script lang='ts'>let a = 1;</script><b/>\n",
        "admin/src/pages/Home.svelte": (
            "<script lang='ts'>import Button from '../../../web/src/ui/Button.svelte';</script>\n"
            "<Button/>\n"
        ),
    })
    tree = SourceTree.at([tmp_path / "web/src", tmp_path / "admin/src"], tmp_path)
    home = next(c for c in parse_source(tree, "svelte").iter_classes() if c.name == "Home")
    assert "ui.Button" in {a.type for a in home.attributes}


def test_the_behaviour_model_reads_every_folder(project: Path):
    from code_constraints.effects import build_behaviour

    cfg = load_project_config(project / ".cdec")
    model = build_behaviour(cfg.source, "python", None, cfg.config_dir)
    facts = model.facts("panels.Panel.rename")
    assert facts is not None and facts.file == "Editor/src/panels/view.py"


def test_the_abstraction_engine_names_units_by_package(project: Path):
    from code_constraints.abstraction import index_tree

    names = {u.qualname: u.path for u in index_tree(load_project_config(project / ".cdec").source, "python")}
    assert names["panels.view.Panel.rename"] == "Editor/src/panels/view.py"
    assert not any("misc" in path.lower() for path in names.values())


def test_the_desktop_action_stays_in_the_listed_folders(project: Path):
    from code_constraints.web.desktop import DesktopError, resolve_source_file

    tree = load_project_config(project / ".cdec").source
    assert resolve_source_file(tree, "Editor/src/panels/view.py").is_file()
    with pytest.raises(DesktopError, match="outside"):
        resolve_source_file(tree, "misc/script.py")
