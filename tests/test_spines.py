"""Watched spines (`@spine`, C# `[Spine]`) and the diagrams kept across versions.

The tag marks the functions a team wants to follow: a game loop, a request
handler. It is recognised in Python, C# and TypeScript; it makes a UML
sequence of the function (Python, C#), lists it first on the Behaviour page,
checks `allow`/`forbid`, and with `locked` the `spine-lock` rule fails when its
shape changes. The diagrams of the Behaviour page can be kept in a shared view
and compared with the copy it recorded, a snapshot or a git revision.
"""

from __future__ import annotations

import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app as cli
from code_constraints.effects import build_behaviour
from code_constraints.effects.components import esd_cached
from code_constraints.effects.spine import diff, shape, shape_text, tagged

GAME_PY = textwrap.dedent('''\
    from cdec_rules import spine


    class World:
        def __init__(self):
            self.entities = []

        def step(self, dt):
            self.entities.append(dt)


    class Renderer:
        def __init__(self):
            self.frames = []

        def draw(self, world):
            self.frames.append(world)


    class Game:
        def __init__(self, world: World, renderer: Renderer):
            self.world = world
            self.renderer = renderer
            self.ticks = 0

        @spine(name="Game loop", allow=["self"], forbid=["exposure"], locked=True)
        def tick(self, dt):
            """One frame."""
            self.world.step(dt)
            self.ticks += 1
    ''')

RULES = textwrap.dedent("""\
    language: python
    source: src
    rules:
      - id: locked-spines
        type: spine-lock
        severity: error
    """)


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")


@pytest.fixture
def game(tmp_path: Path) -> Path:
    root = tmp_path / "game"
    (root / "src" / "game").mkdir(parents=True)
    (root / "src" / "game" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "game" / "loop.py").write_text(GAME_PY, encoding="utf-8")
    (root / ".cdec").mkdir()
    (root / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    return root


def _model(root: Path, lang: str = "python", src: str = "src"):
    return build_behaviour(root / src, lang, None, root / ".cdec", use_cache=False)


def _tick(model) -> str:
    return next(qn for qn in tagged(model) if qn.endswith("Game.tick"))


def _run(args: list[str], cwd: Path):
    here = os.getcwd()
    try:
        os.chdir(cwd)
        return CliRunner().invoke(cli, args)
    finally:
        os.chdir(here)


def _edit(root: Path, old: str, new: str) -> None:
    path = root / "src" / "game" / "loop.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


# ------------------------------------------------------------------ the tag


def test_python_spine_tag_has_its_options_and_a_sequence(game: Path) -> None:
    model = _model(game)
    tags = tagged(model)
    tag = tags[_tick(model)]
    assert tag.name == "Game loop"
    assert tag.allow == ["self"] and tag.forbid == ["exposure"] and tag.locked

    from code_constraints.python.parser import parse_project

    project = parse_project(game / "src")
    op = next(o for c in project.iter_classes() if c.name == "Game" for o in c.operations if o.name == "tick")
    assert [r.name for r in op.rules] == ["spine"]
    seq = next(s for s in project.sequences if s.name == "Game loop")
    # The docstring is not a message of the sequence.
    assert any("step" in m.label for m in seq.messages)
    assert not any("One frame" in m.label for m in seq.messages)


def test_csharp_spine_attribute_makes_a_sequence(tmp_path: Path) -> None:
    src = tmp_path / "cs"
    src.mkdir()
    (src / "Game.cs").write_text(textwrap.dedent("""\
        using CodeConstraints.Rules;
        namespace Demo {
          public class World { public void Step(float dt) { } }
          public class Game {
            private readonly World _world = new World();
            private int _frames;
            [Spine(Name = "Game loop", Allow = new[] { "Demo.World.*" }, Locked = true)]
            public void Tick(float dt) { _world.Step(dt); _frames++; }
          }
        }
        """), encoding="utf-8")
    from code_constraints.csharp.parser import parse_project

    project = parse_project(src)
    op = next(o for c in project.iter_classes() if c.name == "Game" for o in c.operations if o.name == "Tick")
    assert [r.name for r in op.rules] == ["spine"]
    assert any(s.name == "Game loop" for s in project.sequences)

    model = build_behaviour(src, "csharp", None, None, use_cache=False)
    tag = tagged(model)["Demo.Game.Tick"]
    assert tag.name == "Game loop" and tag.allow == ["Demo.World.*"] and tag.locked


def test_typescript_spine_decorator_and_comment(tmp_path: Path) -> None:
    src = tmp_path / "ts"
    src.mkdir()
    (src / "game.ts").write_text(textwrap.dedent("""\
        import { spine } from "./cdec-rules";
        import * as cdec from "./cdec-rules";
        export class World { step(dt: number) {} }
        export class Game {
          private world = new World();
          private frames = 0;
          @spine({ name: "Game loop", allow: ["World.*"], locked: true })
          tick(dt: number): void { this.world.step(dt); this.frames++; }
          @cdec.spine
          render(): void {}
        }
        //@cdec spine(forbid = ["exposure"])
        export function main(): void { new Game().tick(1); }

        //@cdec spine(name = "boot")
        export const boot = (): void => { main(); };
        """), encoding="utf-8")
    from code_constraints.typescript.parser import parse_project

    project = parse_project(src)
    game_cls = next(c for c in project.iter_classes() if c.name == "Game")
    rules = {o.name: [r.name for r in o.rules] for o in game_cls.operations}
    assert rules["tick"] == ["spine"] and rules["render"] == ["spine"]

    model = build_behaviour(src, "typescript", None, None, use_cache=False)
    tags = {qn.split(".")[-1]: t for qn, t in tagged(model).items()}
    assert tags["tick"].name == "Game loop" and tags["tick"].locked
    assert tags["tick"].allow == ["World.*"]
    assert "render" in tags
    assert tags["main"].forbid == ["exposure"]
    assert tags["boot"].name == "boot"


def test_allow_and_forbid_are_checked(game: Path) -> None:
    from code_constraints.effects.conformance import tag_findings
    from code_constraints.python.parser import parse_project

    model = _model(game)
    found = [f for f in tag_findings(model, parse_project(game / "src")) if f.rule == "spine"]
    # `allow: [self]`: the step of the world (a field's object) is outside it.
    assert any(f.detail.startswith("tick:outside:") and "Game loop" in f.message for f in found), found
    # No line numbers in the details: the keys stay stable.
    assert all(not any(part.isdigit() for part in f.detail.split(":")) for f in found)


# ------------------------------------------------------------------ the shape and its diff


def test_shape_has_no_ids_or_lines_and_diff_finds_the_new_step(game: Path) -> None:
    model = _model(game)
    qn = _tick(model)
    before = esd_cached(model, qn)
    text = shape_text(shape(before))
    assert "step()" in text and "One frame" not in text
    assert not any(ch.isdigit() for line in text.splitlines() for ch in line.split(":")[0])

    _edit(game, "self.ticks += 1", "self.ticks += 1\n        self.renderer.draw(self.world)")
    after = esd_cached(_model(game), qn)
    d = diff("spine", before, after)
    assert not d["same"]
    added = [s for s in d["steps"] if s["status"] == "added"]
    assert [s["new"]["label"] for s in added] == ["draw()"]
    assert all(s["status"] == "same" for s in d["steps"] if s["status"] != "added")
    assert d["summary"].startswith("steps: 1 added")
    assert diff("spine", before, before)["same"]


def test_component_scope_draws_the_classes_and_their_neighbours(game: Path) -> None:
    from code_constraints.diagrams import build
    from code_constraints.effects.components import ScopeError

    model = _model(game)
    owners = {model.summaries[q].facts.owner for q in model.functions()}
    game_qn = next(o for o in owners if o.endswith(".Game"))
    doc = build("components", f"component:{game_qn}", model=model, cfg=game / ".cdec")
    assert doc is not None
    ids = {c["id"] for c in doc["components"]}
    assert any(i.endswith("Game") for i in ids)
    assert not any(i.endswith("Renderer") for i in ids)  # not a neighbour: never called
    assert doc["edges"]
    with pytest.raises(ScopeError):
        build("components", "component:", model=model, cfg=game / ".cdec")


# ------------------------------------------------------------------ spine-lock


def test_spine_lock_records_fails_on_change_and_rebases(game: Path) -> None:
    first = _run(["check"], game)
    assert first.exit_code == 1, first.output
    assert "locked-spines" in first.output or "spine-lock" in first.output

    accepted = _run(["check", "-A", "spines"], game)
    assert accepted.exit_code == 0, accepted.output
    rules = (game / ".cdec" / "rules.yaml").read_text(encoding="utf-8")
    assert "spine_locks:" in rules and "call: step()" in rules and "digest:" in rules

    assert _run(["check"], game).exit_code == 0

    _edit(game, "self.ticks += 1", "self.ticks += 1\n        self.renderer.draw(self.world)")
    changed = _run(["check"], game)
    assert changed.exit_code == 1, changed.output
    assert "draw()" in changed.output

    # A locked spine is not waivable: only a deliberate rebase takes the change.
    again = _run(["check", "-A", "spines"], game)
    assert "--force" in again.output
    assert _run(["check"], game).exit_code == 1
    forced = _run(["check", "-A", "spines", "--force"], game)
    assert forced.exit_code == 0, forced.output
    assert _run(["check"], game).exit_code == 0


# ------------------------------------------------------------------ versions


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _commit(root: Path, message: str) -> None:
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", message)


@pytest.fixture
def repo(game: Path) -> Path:
    _git(game, "init", "-q")
    _git(game, "config", "user.email", "test@example.com")
    _git(game, "config", "user.name", "Test")
    _git(game, "config", "commit.gpgsign", "false")
    _commit(game, "first")
    return game


def test_spines_cli_compares_with_a_revision(repo: Path) -> None:
    listed = _run(["spines", "--format", "json"], repo)
    assert listed.exit_code == 0, listed.output
    rows = json.loads(listed.stdout)
    assert [r["name"] for r in rows] == ["Game loop"]

    assert _run(["spines", "--against", "rev:HEAD", "--fail-on-change"], repo).exit_code == 0
    _edit(repo, "self.ticks += 1", "self.ticks += 1\n        self.renderer.draw(self.world)")
    out = _run(["spines", "--against", "rev:HEAD", "--fail-on-change"], repo)
    assert out.exit_code == 1, out.output
    assert "draw()" in out.output


def test_snapshot_records_the_watched_diagrams(game: Path) -> None:
    from code_constraints import snapshots
    from code_constraints.diagrams import snapshot_diagrams
    from code_constraints.python.parser import parse_project

    project = parse_project(game / "src")
    snap, written = snapshots.take(game / ".cdec", project, "first")
    assert written and snap.diagrams
    recorded = snapshot_diagrams(game / ".cdec", snap.id)
    assert recorded and any(qn.endswith("Game.tick") for qn in recorded["spine"])

    # The same code: no new snapshot. A changed spine: a new one.
    assert snapshots.take(game / ".cdec", parse_project(game / "src"))[1] is False
    _edit(game, "self.ticks += 1", "self.ticks += 1\n        self.renderer.draw(self.world)")
    second, written = snapshots.take(game / ".cdec", parse_project(game / "src"))
    assert written and second.diagrams != snap.diagrams

    from code_constraints.diagrams import older

    model = _model(game)
    old, label = older(f"snapshot:{snap.id}", "spine", _tick(model), cfg=game / ".cdec",
                       source=game / "src", language="python", project_root=game)
    assert old is not None and "first" in label
    assert "draw()" not in json.dumps(old)

    from code_constraints.diagrams import snapshot_path

    snapshots.delete(game / ".cdec", snap.id)
    assert not snapshot_path(game / ".cdec", snap.id).exists()


# ------------------------------------------------------------------ the web views


def _client() -> TestClient:
    from code_constraints.web.app import app

    return TestClient(app, client=("127.0.0.1", 50000))


def _register(client: TestClient, path: Path) -> str:
    r = client.post("/api/projects", json={"path": str(path), "lang": "python"})
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def test_web_index_lists_watched_spines_with_their_lock(game: Path) -> None:
    client = _client()
    pid = _register(client, game)
    body = client.get(f"/api/projects/{pid}/behaviour").json()
    (s,) = body["spines"]
    assert s["name"] == "Game loop" and s["qn"].endswith("Game.tick")
    assert s["lock"] == "unrecorded"


def test_web_view_keeps_a_diagram_and_compares_with_its_copy(repo: Path) -> None:
    client = _client()
    pid = _register(client, repo)
    qn = next(s["qn"] for s in client.get(f"/api/projects/{pid}/behaviour").json()["spines"])
    base = f"/api/projects/{pid}/views/loop.json"

    added = client.post(f"{base}/diagrams", json={"kind": "spine", "target": qn, "name": "Loop"})
    assert added.status_code == 200, added.text
    summary = added.json()
    assert summary["name"] == "Loop" and len(summary["diagrams"]) == 1
    assert summary["diagrams"][0]["recorded"]["commit"]

    view = json.loads((repo / ".cdec" / "views" / "loop.json").read_text(encoding="utf-8"))
    assert view["schema"] == "code-constraints/view@2"
    assert any(v.endswith("Game") for v in view["visible"])
    # One source of truth: the view names a snapshot and keeps no copy of the diagram.
    (entry,) = view["diagrams"]
    assert set(entry) == {"kind", "target", "snapshot"}
    from code_constraints import snapshots, timeline
    from code_constraints.diagrams import snapshot_diagrams

    first = entry["snapshot"]
    assert summary["diagrams"][0]["recorded"]["snapshot"] == first
    assert qn in (snapshot_diagrams(repo / ".cdec", first) or {})["spine"]
    with pytest.raises(timeline.Refused, match="loop.json"):
        timeline.delete_snapshot(repo / ".cdec", first)
    assert snapshots.find(repo / ".cdec", first) is not None

    # The class diagram saves the view again: its diagrams stay.
    put = client.put(base, json={"schema": "code-constraints/view@2", "name": "Loop", "visible": []})
    assert put.status_code == 204
    listing = {v["filename"]: v for v in client.get(f"/api/projects/{pid}/views").json()}
    assert listing["loop.json"]["diagrams"] == 1

    same = client.get(f"/api/projects/{pid}/behaviour/compare",
                      params={"kind": "spine", "target": qn, "against": "view:loop.json"})
    assert same.status_code == 200, same.text
    assert same.json()["diff"]["same"] is True

    _edit(repo, "self.ticks += 1", "self.ticks += 1\n        self.renderer.draw(self.world)")
    for against in ("view:loop.json", "rev:HEAD"):
        cmp = client.get(f"/api/projects/{pid}/behaviour/compare",
                         params={"kind": "spine", "target": qn, "against": against})
        assert cmp.status_code == 200, cmp.text
        body = cmp.json()
        assert body["diff"]["same"] is False, against
        assert body["old"]["svg"].startswith("<svg")
        assert any(s["status"] == "added" for s in body["diff"]["steps"])

    versions = client.get(f"/api/projects/{pid}/behaviour/versions").json()
    assert [v["filename"] for v in versions["views"]] == ["loop.json"]
    assert versions["commits"] and versions["commits"][0]["summary"] == "first"

    # Record again: a new snapshot of the code of now, so no change is left.
    assert client.post(f"{base}/record").status_code == 200
    cmp = client.get(f"/api/projects/{pid}/behaviour/compare",
                     params={"kind": "spine", "target": qn, "against": "view:loop.json"}).json()
    assert cmp["diff"]["same"] is True
    again = json.loads((repo / ".cdec" / "views" / "loop.json").read_text(encoding="utf-8"))
    assert again["diagrams"][0]["snapshot"] != first
    timeline.delete_snapshot(repo / ".cdec", first)  # no view names it now

    removed = client.delete(f"{base}/diagrams", params={"kind": "spine", "target": qn})
    assert removed.status_code == 200 and removed.json()["diagrams"] == []


def test_a_view_of_0_1_3_keeps_its_copy_until_it_is_recorded_again(repo: Path) -> None:
    client = _client()
    pid = _register(client, repo)
    qn = next(s["qn"] for s in client.get(f"/api/projects/{pid}/behaviour").json()["spines"])
    old_doc = client.get(f"/api/projects/{pid}/behaviour/compare",
                         params={"kind": "spine", "target": qn, "against": "rev:HEAD"}).json()["old"]["doc"]
    legacy = {"schema": "code-constraints/view@2", "name": "Old", "visible": [], "diagrams": [
        {"kind": "spine", "target": qn, "recorded": {"at": "2026-01-02T03:04:05+00:00", "commit": "abc", "doc": old_doc}}]}
    path = repo / ".cdec" / "views" / "old.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(legacy), encoding="utf-8")

    cmp = client.get(f"/api/projects/{pid}/behaviour/compare",
                     params={"kind": "spine", "target": qn, "against": "view:old.json"}).json()
    assert cmp["diff"]["same"] is True and "2026-01-02" in cmp["label"]
    assert client.post(f"/api/projects/{pid}/views/old.json/record").status_code == 200
    (entry,) = json.loads(path.read_text(encoding="utf-8"))["diagrams"]
    assert "recorded" not in entry and entry["snapshot"]


def test_web_compare_errors(game: Path) -> None:
    client = _client()
    pid = _register(client, game)
    qn = next(s["qn"] for s in client.get(f"/api/projects/{pid}/behaviour").json()["spines"])
    missing = client.get(f"/api/projects/{pid}/behaviour/compare",
                         params={"kind": "spine", "target": qn, "against": "view:nope.json"})
    assert missing.status_code == 404
    bad = client.get(f"/api/projects/{pid}/behaviour/compare",
                     params={"kind": "nonsense", "target": qn, "against": "view:nope.json"})
    assert bad.status_code == 400
    remote = TestClient(_client().app, client=("192.168.1.20", 50000))
    refused = remote.post(f"/api/projects/{pid}/views/x.json/diagrams", json={"kind": "spine", "target": qn})
    assert refused.status_code == 403
