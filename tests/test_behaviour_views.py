"""Phases 3-5 of the behavioural model, beyond the case folders: owner state
(`@owns`, `@invariant`, field tracks), the component view (spec 19.6 edge
table, scopes, rendering), the hazard pass on its own, and the `components` and
`explain` commands. The rule types themselves are pinned by the case folders
under `tests/cases/effects/`."""

from __future__ import annotations

import re
import shutil
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app
from code_constraints.effects import build_behaviour
from code_constraints.effects.components import ScopeError, component_graph, render_svg, select
from code_constraints.effects.contexts import load_contexts
from code_constraints.effects.esd import build_esd, validate

ROOT = Path(__file__).parent
ROLLBACK = ROOT / "fixtures" / "rollback" / "csharp"
COLLECTOR = ROOT / "cases" / "effects" / "forbidden-hazards" / "python" / "collector" / "inputs"
WALLET = ROOT / "cases" / "effects" / "forbidden-hazards" / "python" / "wallet" / "inputs"


@pytest.fixture(scope="module")
def rollback():
    model = build_behaviour(ROLLBACK / "src", "csharp", None, ROLLBACK / ".cdec", use_cache=False)
    return model, load_contexts(ROLLBACK / ".cdec", model.env.project)


@pytest.fixture(scope="module")
def collector():
    return build_behaviour(COLLECTOR / "src", "python", None, COLLECTOR, use_cache=False)


def _edges(doc: dict) -> dict[tuple[str, str], dict]:
    return {(e["from"], e["to"]): e for e in doc["edges"]}


# ---------------------------------------------------------------- component view


def test_rollback_edge_table_matches_spec_19_6(rollback) -> None:
    model, cmap = rollback
    doc = component_graph(model, cmap, "subsystem:Game").to_json()
    edges = _edges(doc)
    expected = {
        ("Net.Receiver", "Game.SceneManager._inputs"): (["W"], True, "unguarded_write"),
        ("Game.SceneManager", "Game.SceneManager._inputs"): (["R", "W"], False, None),
        ("Game.SceneManager", "Game.SceneManager._entities"): (["M"], False, None),
        ("Game.View.EntityViewer", "Game.SceneManager._entities"): (["R"], True, "held_read"),
        ("Game.View.ViewerRegistry", "Game.SceneManager._entities"): (["R"], True, None),
    }
    for pair, (kinds, cross, overlay) in expected.items():
        assert pair in edges, pair
        e = edges[pair]
        assert e["kinds"] == kinds, pair
        assert e["crossContext"] is cross, pair
        assert e.get("overlay") == overlay, pair
        assert e["evidence"], pair  # every edge traces back to a function and a line


def test_contexts_come_from_rules_yaml(rollback) -> None:
    model, cmap = rollback
    g = component_graph(model, cmap, "all")
    assert g.components["Net.Receiver"]["context"] == "network"
    assert g.components["Game.View.EntityViewer"]["context"] == "view"
    assert select(g, ["context:simulation"], "Game.SceneManager")
    assert select(g, ["subsystem:Game.View"], "Game.View.ViewerRegistry")
    assert not select(g, ["context:view"], "Net.Receiver")


def test_scopes_filter_and_reject_nonsense(rollback) -> None:
    model, cmap = rollback
    view = component_graph(model, cmap, "context:view").to_json()
    assert all("Net.Receiver" not in (e["from"], e["to"]) for e in view["edges"])
    assert any(e["from"] == "Game.View.EntityViewer" for e in view["edges"])
    lane = component_graph(model, cmap, "lane:Game.SceneManager._inputs").to_json()
    assert {e["to"] for e in lane["edges"]} == {"Game.SceneManager._inputs"}
    with pytest.raises(ScopeError):
        component_graph(model, cmap, "galaxy:far-away")


def test_component_svg_is_deterministic(rollback) -> None:
    model, cmap = rollback
    doc = component_graph(model, cmap, "subsystem:Game").to_json()
    a, b = render_svg(doc), render_svg(doc)
    assert a == b and a.startswith("<svg")
    assert 'class="edge write unguarded_write"' in a and 'class="edge read held_read"' in a


def _lines(svg: str) -> dict[tuple[str, str], list[list[float]]]:
    """The first and the last point of each line, by its two components."""
    out: dict[tuple[str, str], list[list[float]]] = {}
    for a, b, d in re.findall(r'<path class="edge [^"]*" data-from="([^"]*)" data-to="([^"]*)" d="([^"]*)"', svg):
        numbers = [float(n) for n in re.findall(r"-?[0-9.]+", d)]
        out.setdefault((a, b), []).append([*numbers[:2], *numbers[-2:]])
    return out


def _boxes(svg: str) -> dict[str, tuple[int, int, int, int]]:
    found = re.findall(r'data-component="([^"]*)"><title>[^<]*</title>'
                       r'<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)"', svg)
    return {cid: (int(x), int(y), int(w), int(h)) for cid, x, y, w, h in found}


def test_a_line_leaves_on_the_right_and_enters_on_the_left(rollback, collector) -> None:
    model, cmap = rollback
    for doc in (component_graph(model, cmap, "all").to_json(),
                component_graph(collector, load_contexts(None, collector.env.project), "all").to_json()):
        svg = render_svg(doc)
        boxes, lines = _boxes(svg), _lines(svg)
        assert set(boxes) == {c["id"] for c in doc["components"]}
        assert set(lines) == {(e["from"], e["to"]) for e in doc["edges"] if e["from"] != e["to"]}
        for (a, b), ends in lines.items():
            (ax, ay, aw, ah), (bx, by, _, bh) = boxes[a], boxes[b]
            for x1, y1, x2, y2 in ends:
                assert ax + aw < x1 <= ax + aw + 20 and ay < y1 < ay + ah, (a, b)
                assert bx - 20 <= x2 < bx and by < y2 < by + bh, (a, b)


def test_a_component_is_right_of_the_ones_that_use_it() -> None:
    def comp(cid: str) -> dict:
        return {"id": cid, "label": cid, "kind": "owner"}

    def edge(a: str, b: str, kind: str = "calls") -> dict:
        return {"from": a, "to": b, "kinds": [kind], "crossContext": False,
                "evidence": [{"function": f"{a}.run", "file": "x.py", "line": 1, "kind": kind, "text": f"self.{b}.load<T>()"}]}

    ids = ["Api", "Db", "Log", "Main", "Service"]
    links = [("Main", "Api"), ("Api", "Service"), ("Service", "Db"), ("Api", "Log"), ("Service", "Log"), ("Main", "Log")]
    svg = render_svg({"scope": "all", "components": [comp(i) for i in ids], "edges": [edge(a, b) for a, b in links]})
    x = {cid: box[0] for cid, box in _boxes(svg).items()}
    assert all(x[a] < x[b] for a, b in links)
    assert "load&lt;T&gt;()" in svg and "load<T>" not in svg  # the operation is on the port, escaped

    # A cycle: the link back also leaves right and enters left, around the boxes.
    svg = render_svg({"scope": "all", "components": [comp("A"), comp("B"), comp("C")],
                      "edges": [edge("A", "B"), edge("B", "C"), edge("C", "A", "holds")]})
    boxes, lines = _boxes(svg), _lines(svg)
    [[x1, _, x2, _]] = lines[("C", "A")]
    assert x1 > boxes["C"][0] + boxes["C"][2] and x2 < boxes["A"][0]
    # No box is on top of another one, and an empty view draws.
    assert "<svg" in render_svg({"scope": "all", "components": [], "edges": []})


def test_no_component_covers_another(rollback) -> None:
    boxes = list(_boxes(render_svg(component_graph(*rollback, "all").to_json())).values())
    for i, (x, y, w, h) in enumerate(boxes):
        assert all(x + w < u or u + p < x or y + h < v or v + q < y for u, v, p, q in boxes[i + 1:])


def test_collector_neighbourhood_matches_spec_19_7(collector) -> None:
    doc = component_graph(collector, load_contexts(None, collector.env.project),
                          "neighbourhood:game.Planner.plan").to_json()
    edges = _edges(doc)
    holds = edges[("game.AuditSystem", "game.Planner")]
    assert "holds" in holds["kinds"] and holds.get("overlay") == "retained_access"
    assert edges[("game.SpawnSystem", "game.Planner.commands")]["kinds"] == ["M"]
    assert edges[("game.AuditSystem", "game.Planner.count")]["kinds"] == ["M"]
    # constructor initialisation is not interaction
    assert ("game.Planner", "game.Planner.systems") not in edges


# ---------------------------------------------------------------- owner state


def test_field_tracks_roles_and_footers(collector) -> None:
    doc = build_esd(collector, "game.Planner.plan")
    assert validate(doc) == []
    fields = {f["path"]: f for lane in doc["lanes"] for f in lane.get("fields") or []}
    assert fields["commands"]["role"] == "inout"
    assert fields["count"]["role"] == "output"
    assert "via AuditSystem" in fields["count"]["footer"]
    retained = [w for w in doc["windows"] if w["kind"] == "retention"]
    assert [(w["lane"], w["holder"], w["root"]) for w in retained] == [
        ("AuditSystem", "self.last_planner", "self")]


def test_owns_and_invariant_tags(tmp_path: Path) -> None:
    from code_constraints.enforce.engine import enforce

    src = tmp_path / "src" / "game"
    src.mkdir(parents=True)
    (src / "planner.py").write_text(textwrap.dedent('''\
        from cdec_rules import invariant, owns


        class Command: ...


        @owns("count")
        @invariant("count == len(commands)")
        class Planner:
            def __init__(self) -> None:
                self.commands: list[Command] = []
                self.count = 0

            def add(self, c: Command) -> None:
                self.commands.append(c)
                self.count = len(self.commands)

            def reset(self) -> None:
                self.commands.clear()


        class AuditSystem:
            def collect(self, planner: Planner) -> None:
                planner.count += 1
        '''), encoding="utf-8")
    rows = sorted((f.rule, f.qualified_name, f.detail)
                  for f in enforce(tmp_path / "src", "python", analysis="effects"))
    assert rows == [
        ("invariant", "game.Planner", "reset:count == len(commands)"),
        ("owns", "game.Planner", "game.AuditSystem.collect->game.Planner.count"),
    ]


# ---------------------------------------------------------------- hazards


def test_await_result_is_not_a_held_value() -> None:
    model = build_behaviour(WALLET / "src", "python", None, WALLET, use_cache=False)
    doc = build_esd(model, "shop.handlers.WalletService.debit")
    kinds = sorted(h["kind"] for h in doc["hazards"])
    assert kinds == ["dual_write", "exposure", "unobserved_future"]
    exposure = next(w for w in doc["windows"] if w["kind"] == "exposure")
    assert (exposure["from"], exposure["to"], exposure["anomaly"]) == ("s1", "s4", "lost_update")
    assert validate(doc) == []


# ---------------------------------------------------------------- CLI


@pytest.fixture()
def rollback_project(tmp_path: Path, monkeypatch) -> Path:
    shutil.copytree(ROLLBACK / "src", tmp_path / "src")
    shutil.copytree(ROLLBACK / ".cdec", tmp_path / ".cdec")
    rules = (tmp_path / ".cdec" / "rules.yaml").read_text(encoding="utf-8")
    rules = rules.replace("source: ../src", "source: src").replace("rules: []", textwrap.dedent("""\
        rules:
          - id: viewers-revalidate
            type: forbidden-hazards
            in: ["context:view"]
            hazards: [held_value]
          - id: inputs-single-writer
            type: writers-only
            lane: Game.SceneManager._inputs
            allow: ["Game.SceneManager"]
        """))
    (tmp_path / ".cdec" / "rules.yaml").write_text(rules, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")
    return tmp_path


def test_components_command(rollback_project: Path) -> None:
    runner = CliRunner()
    res = runner.invoke(app, ["components", "--scope", "subsystem:Game", "src",
                              "--lang", "csharp"])
    assert res.exit_code == 0, res.output
    assert "Net.Receiver → Game.SceneManager._inputs  W" in res.output
    assert "!unguarded_write" in res.output
    res = runner.invoke(app, ["components", "src", "--lang", "csharp", "-o", "c.svg"])
    assert res.exit_code == 0, res.output
    assert (rollback_project / "c.svg").read_text(encoding="utf-8").startswith("<svg")
    res = runner.invoke(app, ["components", "--scope", "bogus:x", "src", "--lang", "csharp"])
    assert res.exit_code == 2


def test_explain_command(rollback_project: Path) -> None:
    from code_constraints.waivers import CollectOptions, collect_issues

    collected = collect_issues(rollback_project / ".cdec", CollectOptions())
    by_rule = {i.rule_id: i for i in collected.issues}
    held, writer = by_rule["viewers-revalidate"], by_rule["inputs-single-writer"]
    assert held.key.startswith("E-") and writer.key.startswith("E-")

    runner = CliRunner()
    res = runner.invoke(app, ["explain", held.key.lower(), "--diagram"])
    assert res.exit_code == 0, res.output
    assert "held_value (error)" in res.output
    assert "from s1 `TryGetEntity()`" in res.output
    assert "writers: Game.SceneManager.AdvanceFrame" in res.output
    assert "WaitForSeconds" in res.output  # the diagram
    assert f"cdec exceptions allow {held.key}" in res.output

    res = runner.invoke(app, ["explain", writer.key])
    assert res.exit_code == 0, res.output
    assert "W Game.SceneManager._inputs: _inputs.Write()" in res.output

    res = runner.invoke(app, ["explain", "E-00000000"])
    assert res.exit_code == 2
