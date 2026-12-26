"""The review: `cdec show` / `cdec_show` put diagrams in front of the user, and
`cdec comments` / `cdec_comments` read what the user wrote next to them."""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from code_constraints import journal, proposals, snapshots, timeline
from code_constraints.cli.__main__ import app as cli_app
from code_constraints.cli.hcm import BUNDLE_DIR
from code_constraints.core.editor_io import project_from_json, project_to_json
from code_constraints.diagrams import snapshot_diagrams
from code_constraints.python import parse_project
from code_constraints.web import app as web_app
from code_constraints.web import client as viewer
from code_constraints.web import desktop, extracts, review

CODE = """\
class Invoice:
    def __init__(self):
        self.total = 0

    def settle(self, amount):
        self.total = self.total + amount
        return self.total


class Old:
    pass
"""


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The URLs that the server opened. No test opens a real browser."""
    urls: list[str] = []
    monkeypatch.setattr(desktop, "open_url", lambda url: not urls.append(url))
    return urls


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[str]) -> Path:
    monkeypatch.setattr(web_app, "_registry", web_app._Registry())
    monkeypatch.setattr(web_app, "CACHE_ROOT", tmp_path / "cache")
    monkeypatch.setattr(review, "_tabs", {})
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "billing.py").write_text(CODE, encoding="utf-8")
    (root / ".cdec").mkdir()
    (root / ".cdec" / "rules.yaml").write_text(
        "language: python\nsource: src\nrules: []\n", encoding="utf-8"
    )
    # The proposal: a new class, one class less, and a planned sequence.
    model = project_to_json(parse_project(root / "src"))
    classes = model["packages"][0]["classes"]
    classes[:] = [c for c in classes if c["name"] != "Old"]
    classes.append({"name": "TaxPolicy", "qualified_name": "billing.TaxPolicy", "kind": "class"})
    model["sequences"] = [{"name": "Checkout", "lifelines": [], "messages": [], "fragments": []}]
    proposals.save(root / ".cdec", root / "target.json", project_from_json(model))
    return root


@pytest.fixture
def client() -> TestClient:
    return TestClient(web_app.app, client=("127.0.0.1", 5000))


def _url(client: TestClient, root: Path) -> str:
    info = client.post("/api/projects", json={"path": str(root / "src"), "lang": "python"}).json()
    return f"/api/projects/{info['id']}/review"


PROPOSAL = {"diagram": "class", "model": "proposal:target.json", "focus": ["TaxPolicy"]}


def test_a_push_opens_one_tab_and_then_refreshes_it(project, client, opened) -> None:
    url = _url(client, project)
    assert client.get(url).json() is None

    out = client.put(url, json={"title": "Tax", "steps": [PROPOSAL]}).json()
    assert out["tab_opened"] and not out["tab_updated"]
    assert opened == [out["url"]] and "review=1" in out["url"]

    # The tab is loading: a second push opens no second one.
    assert not client.put(url, json={"title": "Tax", "steps": [PROPOSAL]}).json()["tab_opened"]
    first = client.get(f"{url}?tab=a").json()
    assert first["seq"] == 2
    # A proposal compares with its own baseline.
    assert first["steps"][0]["against"] == "code"
    assert client.put(url, json={"title": "Tax", "steps": [PROPOSAL]}).json()["tab_updated"]
    assert len(opened) == 1

    review._tabs[url.split("/")[3]].pop("opening")
    client.post(f"{url}/leave?tab=a")
    assert client.put(url, json={"title": "Tax", "steps": [PROPOSAL]}).json()["tab_opened"]


def test_the_step_that_a_push_shows(project, client) -> None:
    url = _url(client, project)
    steps = [PROPOSAL, {"diagram": "class"}]

    def push(**more: Any) -> int:
        client.put(url, json={"title": "Tax", "steps": steps, "browser": False, **more})
        return client.get(url).json()["step"]

    assert push() == 1  # a new review starts at the first step
    assert push() == 0  # the same review: the user stays
    assert push(step=2) == 2
    assert push(title="Other") == 1
    out = client.put(url, json={"title": "Tax", "steps": steps, "step": 3})
    assert out.status_code == 400


def test_every_diagram_kind_and_the_short_name_of_a_function(project, client) -> None:
    url = _url(client, project)
    (project / "docker-compose.yml").write_text("services:\n  api:\n    build: .\n", encoding="utf-8")
    out = client.put(url, json={"title": "All", "browser": False, "steps": [
        PROPOSAL,
        {"diagram": "package"},
        {"diagram": "sequence", "model": "proposal:target.json", "target": "Checkout"},
        {"diagram": "spine", "target": "settle"},
        {"diagram": "components"},
        {"diagram": "components", "target": "component:Invoice"},
        {"diagram": "architecture"},
    ]})
    assert out.status_code == 200, out.text
    assert out.json()["warnings"] == []
    steps = client.get(url).json()["steps"]
    assert steps[3]["target"] == "Invoice.settle"
    assert steps[4]["target"] == "all"
    assert all(s["title"] for s in steps)


def test_a_step_that_shows_nothing_refuses_the_push(project, client, opened) -> None:
    """The user must never look at a wrong diagram, and the agent learns why."""
    url = _url(client, project)
    out = client.put(url, json={"title": "Tax", "steps": [
        {"diagram": "class", "model": "proposal:nope.json"},
        {"diagram": "sequence", "model": "proposal:target.json", "target": "Chekout"},
        {"diagram": "class", "focus": ["Missing"]},
        {"diagram": "spine", "target": "billing.Invoice.setle"},
        {"diagram": "spine", "target": "Invoice.settle", "model": "proposal:target.json"},
        {"diagram": "class", "target": "Invoice"},
        {"diagram": "architecture"},
        PROPOSAL,
    ]})
    assert out.status_code == 400
    faults = out.json()["detail"].splitlines()
    assert [f.partition(":")[0] for f in faults] == [f"step {n}" for n in range(1, 8)]
    assert "unknown proposal: nope.json" in faults[0]
    assert "Checkout" in faults[1]
    assert "Missing" in faults[2]
    assert "sequence" in faults[4]
    assert "the architecture diagram is empty" in faults[6]
    assert client.get(url).json() is None and opened == []

    # One unknown class of two is a warning. A class that the plan removes is known.
    out = client.put(url, json={"title": "Tax", "steps": [{**PROPOSAL, "focus": ["Old", "Missing"]}]})
    assert out.json()["warnings"] == ["step 1: not in proposal:target.json: Missing"]


def test_a_plan_is_always_the_new_side(project, client, opened) -> None:
    """The other way round, what the plan adds shows as removed."""
    url = _url(client, project)
    out = client.put(url, json={"title": "Tax", "steps": [
        {"diagram": "class", "model": "code", "against": "proposal:target.json", "focus": ["TaxPolicy"]},
        PROPOSAL | {"against": "code"},
    ]})
    assert out.status_code == 200, out.text
    steps = client.get(url).json()["steps"]
    assert [(s["model"], s["against"]) for s in steps] == [("proposal:target.json", "code")] * 2
    assert out.json()["warnings"] == [
        "step 1: a plan is the new model: the step shows proposal:target.json against code"
    ]


SEQUENCE = {
    "name": "Checkout",
    "lifelines": [{"name": "cart", "represents": "Invoice"}, {"name": "tax", "represents": "TaxPolicy"}],
    "messages": [
        {"sender": "cart", "receiver": "tax", "label": "rate(region)"},
        {"sender": "tax", "receiver": "cart", "label": "rate", "is_return": True},
        {"sender": "cart", "receiver": "cart", "label": "settle()"},
    ],
    "fragments": [],
}


def test_a_walkthrough_highlights_the_elements_of_each_kind(project, client) -> None:
    """A name on the diagram becomes the selector of its element."""
    model = json.loads((project / ".cdec" / "proposals" / "target.json").read_text(encoding="utf-8"))
    model["sequences"] = [SEQUENCE]
    tax = next(c for c in model["packages"][0]["classes"] if c["name"] == "TaxPolicy")
    tax["bases"] = ["Invoice"]
    proposals.save(project / ".cdec", project / "walk.json", project_from_json(model))
    plan = {"model": "proposal:walk.json"}
    url = _url(client, project)
    out = client.put(url, json={"title": "Why", "browser": False, "steps": [
        {"diagram": "class", **plan, "focus": ["Invoice", "TaxPolicy"], "highlight": ["TaxPolicy"],
         "note": "`TaxPolicy` is new, and `Old` goes: nothing uses it."},
        # No `diagram`: the next steps stay on the same diagram.
        {"note": "`total` stays here, and `settle` changes it.",
         "highlight": ["Invoice.total", "Invoice.settle(amount)"]},
        {"highlight": ["TaxPolicy -> Invoice"]},
        {"diagram": "sequence", **plan, "target": "Checkout", "highlight": ["tax", "settle"]},
        {"highlight": ["tax -> cart"]},
        {"diagram": "package", "highlight": ["__root__"]},
        {"diagram": "spine", "target": "settle", "highlight": ["s1", "self"]},
        {"diagram": "components", "highlight": ["Invoice -> Invoice.total"]},
    ]})
    assert out.status_code == 200, out.text
    assert out.json()["warnings"] == []
    steps = client.get(url).json()["steps"]
    marks = [s["marks"] for s in steps]
    tax_id, invoice_id = steps[0]["nodes"][0], steps[1]["nodes"][0]

    class_page = '[data-diagram="class:"] .svelte-flow__'
    assert marks[0] == [f'{class_page}node[data-id="{tax_id}"]']
    assert [m.rpartition(" ")[2] for m in marks[1]] == ['[data-member="total"]', '[data-member="settle"]']
    assert marks[2] == [f'{class_page}edge[data-id="{tax_id}--{invoice_id}--inheritance"]']
    assert set(steps[2]["nodes"]) == {tax_id, invoice_id}
    assert steps[2]["model"] == "proposal:walk.json" and steps[2]["focus"] == ["Invoice", "TaxPolicy"]

    page = '[data-diagram="sequence:Checkout"] '
    assert marks[3][0] == page + '[data-id="ll-tax"] .header' and '[data-message="msg-2"]' in marks[3][1]
    assert len(marks[4]) == 1 and '[data-message="msg-1"]' in marks[4][0]
    assert marks[6] == ['[data-diagram="spine:Invoice.settle"] ' + s for s in ('[data-step="s1"]', 'g[data-lane="self"]')]
    assert marks[7] == ['[data-diagram="components:all"] [data-from="Invoice"][data-to="Invoice.total"]']


def test_a_wrong_walkthrough_tells_the_agent_what_to_correct(project, client) -> None:
    url = _url(client, project)
    out = client.put(url, json={"title": "Why", "steps": [
        {"note": "Which diagram?"},
        {**PROPOSAL, "highlight": ["TaxPolcy"]},
        {"highlight": ["Invoice"]},
        {"highlight": ["TaxPolicy"], "focus": ["Invoice"]},
        {"diagram": "class", "highlight": ["Invoice -> Old"]},
    ]})
    assert out.status_code == 400
    faults = out.json()["detail"].splitlines()
    assert [f.partition(":")[0] for f in faults] == [f"step {n}" for n in range(1, 6)]
    assert "needs a `diagram`" in faults[0]
    assert "Near: " in faults[1] and "TaxPolicy" in faults[1]
    assert "`focus` hides Invoice" in faults[2]
    assert "name the `diagram`" in faults[3]

    # A long paragraph or a long list is shown, with a warning.
    words = f"{'word ' * review.MAX_WORDS}\n\n{'word ' * (review.MAX_WORDS + 1)}"
    long = [{"diagram": "class", "note": words}, *[{"note": "x"}] * review.MAX_STEPS]
    warnings = client.put(url, json={"title": "Why", "steps": long, "browser": False}).json()["warnings"]
    assert "91 words" in warnings[0] and "21 steps" in warnings[1]


def test_the_page_gets_its_diagrams_with_the_push(project, client, monkeypatch) -> None:
    url = _url(client, project)
    steps = [
        PROPOSAL | {"highlight": ["TaxPolicy"]},
        {"note": "The same diagram, with `TaxPolicy`."},
        {"diagram": "code", "note": [{"symbol": "Invoice.settle"}]},
        {"diagram": "spine", "target": "Invoice.settle"},
    ]
    out = client.put(url, json={"title": "Tax", "steps": steps, "browser": False})
    assert out.status_code == 200, out.text
    shown = client.get(url).json()
    assert [s["drawing"] for s in shown["steps"]] == [0, 0, None, 1]
    assert "drawings" not in shown  # the page polls this one
    classes, spine = client.get(f"{url}/drawings").json()
    # The full graph, with the classes that the proposal removes. `focus` is the filter of the page.
    assert {n["name"] for n in classes["nodes"]} == {"Invoice", "Old", "TaxPolicy"}
    assert spine["svg"].startswith("<svg")

    # A drawing that is larger than the page needs a mark to start from.
    assert out.json()["warnings"] == []
    monkeypatch.setattr(review, "MAX_DRAWING", 10)
    again = [steps[3], steps[3] | {"highlight": ["s1"]}]
    warnings = client.put(url, json={"title": "Tax", "steps": again, "browser": False}).json()["warnings"]
    assert len(warnings) == 1 and warnings[0].startswith("step 1:") and "too large" in warnings[0]


def test_a_large_model_shows_only_what_the_steps_are_about(project, client) -> None:
    url = _url(client, project)
    plain = {"diagram": "class", "model": "code"}

    def push(*steps: dict[str, Any]) -> tuple[list[list[str]], list[str]]:
        out = client.put(url, json={"title": "Large", "steps": list(steps), "browser": False})
        assert out.status_code == 200, out.text
        return [s["focus"] for s in client.get(url).json()["steps"]], out.json()["warnings"]

    assert push(plain) == ([[]], [])  # a small model shows in full

    many = "".join(f"\n\nclass C{i}:\n    pass\n" for i in range(review.MAX_CLASSES))
    tax = "\n\nclass Tax:\n    def __init__(self, owner: Invoice):\n        self.owner: Invoice = owner\n"
    (project / "src" / "billing.py").write_text(CODE + many + tax, encoding="utf-8")
    # The steps on one diagram share one filter, so the canvas does not change between them.
    # `Tax` is next to `Invoice`.
    two = [plain | {"highlight": ["Invoice"]}, {"highlight": ["C3"], "note": "Do we need `C3`?"}]
    focus, warnings = push(*two)
    assert focus == [["C3", "Invoice", "Tax"]] * 2 and not warnings

    # Nothing says what the step is about.
    focus, warnings = push(plain)
    assert focus == [[]] and "`focus`" in warnings[0]


def test_the_walkthrough_skill_obeys_its_own_limits() -> None:
    """The example of the bundle is what each agent copies."""
    skill = (BUNDLE_DIR / "skills" / "cdec-walkthrough" / "SKILL.md").read_text(encoding="utf-8")
    assert f"above {review.MAX_WORDS} words in a paragraph and above {review.MAX_STEPS} steps" in skill
    assert f"{extracts.MAX_EXTRACTS} extracts" in skill and f"{extracts.MAX_UNMARKED} lines" in skill
    assert f"at {review.MAX_CLASSES} classes or fewer" in skill and f"Use {review.MAX_TINTS} colours" in skill
    example = review.ReviewPush(**yaml.safe_load(skill.partition("```yaml\n")[2].partition("```")[0]))
    assert example.steps[0].model == "code"  # the context comes before the change
    focus: set[str] = set()
    for step in example.steps:
        parts = step.note if isinstance(step.note, list) else [step.note]
        texts, code = [p for p in parts if isinstance(p, str)], [p for p in parts if not isinstance(p, str)]
        assert step.title and isinstance(parts[0], str), step.title
        assert len(code) <= extracts.MAX_EXTRACTS
        for text in texts:
            sentences = re.split(r"(?<=[.?!:]) ", re.sub(r"`[^`]*`", "name", text.strip()))
            assert len(text.split()) <= review.MAX_WORDS, step.title
            assert all(len(x.split()) <= 20 for x in sentences), step.title
        # Each marked thing has its name in the text, so it has a colour there.
        shown = review.ShownStep(**step.model_dump(exclude={"note"}), **review.in_order(parts)[0],
                                 code=[extracts.ShownExtract(**e.model_dump(exclude={"text"})) for e in code])
        shown.tints = list(range(len(step.highlight)))
        assert review._paint(shown) == [], step.title
        assert max(shown.refs.values()) < review.MAX_TINTS, step.title
        focus |= set(step.focus)
    # The diagram does not start with all the classes.
    assert set(example.steps[0].focus) < focus


SHOP = """\
from billing import Invoice


def rounded(value: float) -> float:
    # One place for the rounding.
    return round(value, 2)


class Shop:
    def pay(self, invoice: Invoice, amount: float) -> float:
        paid = invoice.settle(amount)
        return rounded(
            paid
        )

    def settle(self) -> None: ...
"""


def _texts(extract: dict[str, Any], marked: bool = False) -> list[str]:
    rows = [[t for _, t, m in row if not marked or m >= 0] for row in extract["rows"]]
    return ["".join(row) for row in rows if row or not marked]


def test_a_step_shows_the_code_and_how_its_parts_link(project, client, monkeypatch) -> None:
    (project / "src" / "shop.py").write_text(SHOP, encoding="utf-8")
    (project / "shop.toml").write_text("".join(f"key{n} = {n}\n" for n in range(40)), encoding="utf-8")
    url = _url(client, project)
    out = client.put(url, json={"title": "Code", "browser": False, "steps": [
        # No diagram: the code fills the page.
        {"code": [
            {"symbol": "Shop.pay", "mark": ["invoice.settle(amount) -> Invoice.settle",
                                            "rounded( paid ) -> shop.rounded", "-> float"]},
            {"symbol": "billing.Invoice.settle", "mark": ["self.total = ... return"]},
            {"symbol": "rounded"},
        ]},
        {"diagram": "class", "highlight": ["Invoice"], "code": [{"file": "shop.toml", "mark": ["key20 ="]}]},
        {"note": "The code does not stay."},
        {"diagram": "code", "code": [{"file": "shop.toml", "lines": 3}]},
    ]})
    assert out.status_code == 200, out.text
    assert out.json()["warnings"] == []
    one, two, three, four = client.get(url).json()["steps"]
    assert [s["diagram"] for s in (one, two, three, four)] == ["code", "class", "class", "code"]
    assert (one["title"], three["code"]) == ("code: Shop.pay", [])

    pay, settle, rounded = one["code"]
    assert (pay["file"], pay["start"]) == ("src/shop.py", 10)
    assert pay["links"] == [[0, 1], [1, 2]]
    # The indentation of the method goes, and a mark can go over some lines.
    assert _texts(pay)[0] == "def pay(self, invoice: Invoice, amount: float) -> float:"
    assert _texts(pay, marked=True) == ["-> float", "invoice.settle(amount)", "rounded(", "paid", ")"]
    assert _texts(settle, marked=True) == ["self.total = self.total + amount", "return"]
    assert rounded["start"] == 4 and ["c", "# One place for the rounding.", -1] in rounded["rows"][1]
    # A file with no lines shows what is around the mark.
    assert (two["code"][0]["start"], len(two["code"][0]["rows"])) == (16, 11)
    assert (four["code"][0]["start"], _texts(four["code"][0])) == (3, ["key2 = 2"])

    # The editor opens the file of the review: the request names no path.
    asked: list[tuple[Path, int]] = []
    monkeypatch.setattr(desktop, "open_in_editor", lambda path, line: asked.append((path, line)))
    assert client.post(f"{url}/open?step=1&extract=0&line=11").status_code == 204
    assert asked == [((project / "src" / "shop.py").resolve(), 11)]
    assert client.post(f"{url}/open?step=3&extract=0&line=1").status_code == 404


def test_wrong_code_tells_the_agent_what_to_correct(project, client, monkeypatch) -> None:
    (project / "src" / "shop.py").write_text(SHOP, encoding="utf-8")
    (project.parent / "secret.txt").write_text("x", encoding="utf-8")
    url = _url(client, project)
    wrong: list[tuple[dict[str, Any], str]] = [
        ({"symbol": "Invoice.setle"}, "billing.Invoice.settle"),
        ({"symbol": "settle"}, "2 symbols"),
        ({"symbol": "Shop.pay", "mark": ["invoice.setle(amount)"]}, "paid = invoice.settle(amount)"),
        ({"symbol": "Shop.pay", "mark": ["invoice.settle -> Invoice"]}, "no extract of this step"),
        ({"symbol": "Shop.pay", "mark": [" "]}, "no ' '"),
        ({"file": "../secret.txt"}, "outside the project"),
        ({"file": str(project.parent / "secret.txt")}, "outside the project"),
        ({"file": "nope.py"}, "no file"),
        ({"file": "src/shop.py", "lines": "90-95"}, "the file has 16 lines"),
        ({"symbol": "Shop", "lines": "1-2"}, "`lines` goes with a `file`"),
        ({"symbol": "Shop", "at": "proposal:target.json"}, "no source text"),
        ({}, "needs a `symbol` or a `file`"),
        ({"symbol": "Shop.new", "text": "def new(self): ..."}, "needs the `file`"),
        ({"file": "src/shop.py", "lines": "1-2", "text": "x"}, "`lines` goes with"),
    ]
    steps: list[dict[str, Any]] = [{"code": [extract]} for extract, _ in wrong]
    steps += [{"diagram": "code"}, {"diagram": "code", "highlight": ["Shop"], "code": [{"symbol": "Shop"}]}]
    faults = client.put(url, json={"title": "Code", "steps": steps}).json()["detail"].splitlines()
    assert len(faults) == len(steps)
    for (_, text), fault in zip(wrong, faults, strict=False):
        assert text in fault
    assert "needs an extract in its `note`" in faults[-2] and "highlight" in faults[-1]

    # A file that cannot open (another program holds it) does not stop the others.
    read = Path.read_bytes

    def held(self: Path) -> bytes:
        if self.name == "billing.py":
            raise PermissionError(13, "Permission denied")
        return read(self)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", held)
        ok = {"title": "Code", "browser": False, "steps": [{"code": [{"symbol": "Shop.settle"}]}]}
        assert client.put(url, json=ok).status_code == 200
        bad = {**ok, "steps": [{"code": [{"file": "src/billing.py"}]}]}
        assert "cannot read billing.py" in client.put(url, json=bad).json()["detail"]

    long = "".join(f"x{n} = {n}\n" for n in range(400))
    (project / "src" / "long.py").write_text(long, encoding="utf-8")
    push = {"title": "Code", "browser": False}
    for extract, text in (({"lines": "1-60"}, "no mark"), ({"mark": ["x"], "lines": "1-9"}, "9 times")):
        steps = [{"code": [{"file": "src/long.py", **extract}]}]
        assert text in client.put(url, json={**push, "steps": steps}).json()["warnings"][0]
    out = client.put(url, json={**push, "steps": [{"code": [{"file": "src/long.py"}]}]})
    assert "400 lines are too many" in out.json()["detail"]


def test_the_code_of_a_git_revision_stands_next_to_the_code_of_today(project, client) -> None:
    from git import Repo

    repo = Repo.init(project)
    repo.git.add(A=True)
    repo.git.execute(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "one"])
    new = CODE.replace("self.total + amount", "self.total - amount")
    (project / "src" / "billing.py").write_text("# New.\n" + new, encoding="utf-8")
    url = _url(client, project)
    code = [
        {"symbol": "Invoice.settle", "at": "git:HEAD", "mark": ["self.total + amount"]},
        {"symbol": "Invoice.settle", "mark": ["self.total - amount"]},
    ]
    push = {"title": "Code", "steps": [{"note": "The sign.", "code": code}], "browser": False}
    assert client.put(url, json=push).status_code == 200
    old, now = client.get(url).json()["steps"][0]["code"]
    assert (old["file"], old["start"], now["start"]) == ("src/billing.py", 5, 6)
    assert client.post(f"{url}/open?step=1&extract=0&line=5").status_code == 400


def test_the_texts_and_the_code_of_a_step_keep_their_order(project, client) -> None:
    (project / "src" / "shop.py").write_text(SHOP, encoding="utf-8")
    url = _url(client, project)
    planned = "def settle(self, amount):\n    return self.policy.add(amount)"
    out = client.put(url, json={"title": "Order", "browser": False, "steps": [
        {"diagram": "class", "highlight": ["Invoice.settle"], "note": [
            "`Invoice` adds in `settle`. `Shop.pay` calls it.",
            {"symbol": "Shop.pay", "mark": ["invoice.settle(amount) -> Invoice.settle"]},
            {"symbol": "Invoice.settle", "mark": ["self.total + amount"]},
            "The sum `self.total + amount` moves to a policy:\n\nThis is the plan.",
            {"symbol": "Invoice.settle", "file": "src/billing.py", "text": planned, "mark": ["self.policy.add(amount)"]},
            "Then `self.policy.add(amount)` does the work.",
        ]},
        # The older form: the code is after the text.
        {"note": "Old.", "code": [{"symbol": "rounded"}]},
    ]})
    assert out.status_code == 200, out.text
    assert out.json()["warnings"] == []
    one, two = client.get(url).json()["steps"]
    assert [b if isinstance(b, int) else "" for b in one["body"]] == ["", 0, 1, "", 2, ""]
    assert two["body"] == ["Old.", 0]
    plan = one["code"][2]
    assert (plan["at"], plan["start"], "\n".join(_texts(plan))) == ("plan", 1, planned)
    assert client.post(f"{url}/open?step=1&extract=2&line=1").status_code == 400

    # One colour for a name in the text, on the diagram and in the code.
    refs = one["refs"]
    assert one["tints"] == [refs["settle"]] == [one["code"][1]["tint"]]
    assert one["code"][1]["tints"] == [refs["self.total + amount"]]
    assert plan["tints"] == [refs["self.policy.add(amount)"]]
    assert "Invoice" not in refs and len(set(refs.values())) == 4


def test_a_text_that_a_reader_cannot_follow_gets_a_warning(project, client) -> None:
    url = _url(client, project)

    def warnings(**step: Any) -> list[str]:
        out = client.put(url, json={"title": "Tax", "steps": [PROPOSAL | step], "browser": False})
        assert out.status_code == 200, out.text
        return list(out.json()["warnings"])

    [words] = warnings(note="The tax policy knows the rate. `TaxPolicy` is new.")
    assert "'tax policy'" in words and "`TaxPolicy`" in words
    # The exact name of a class gets its backticks.
    assert warnings(note="TaxPolicy is new.") == []
    assert client.get(url).json()["steps"][0]["body"] == ["`TaxPolicy` is new."]
    [unnamed] = warnings(focus=["Invoice"], highlight=["Invoice"], note="This one holds the total.")
    assert "does not name 'Invoice'" in unnamed
    # `Old` is red on the diagram, and no text says what happened to it.
    [gone] = warnings(focus=["Old", "TaxPolicy"], note="`TaxPolicy` holds the rate.")
    assert "removed" in gone and "Old" in gone and "TaxPolicy" not in gone
    assert warnings(focus=["Old", "TaxPolicy"], note="`TaxPolicy` takes the place of `Old`.") == []


def test_a_diagram_shows_only_the_members_that_the_text_is_about(project, client) -> None:
    url = _url(client, project)
    step = {"diagram": "class", "focus": ["Invoice.total"], "highlight": ["Invoice.total"]}
    push = {"title": "Tax", "browser": False}
    assert client.put(url, json={**push, "steps": [step]}).status_code == 200
    assert client.put(url, json={**push, "steps": [step | {"highlight": ["Invoice"]}]}).status_code == 200
    out = client.put(url, json={**push, "steps": [step | {"highlight": ["Invoice.settle"]}]})
    assert "`focus` hides Invoice.settle" in out.json()["detail"]


def test_a_comment_follows_its_step_or_is_about_the_whole(project, client) -> None:
    url = _url(client, project)
    one, two = {**PROPOSAL, "title": "One"}, {**PROPOSAL, "title": "Two"}

    def push(*steps: dict[str, Any]) -> list[tuple[int, str]]:
        client.put(url, json={"title": "Tax", "steps": steps, "browser": False})
        return [(c["step"], c["text"]) for c in client.get(url).json()["comments"]]

    push(one, two)
    client.post(f"{url}/comments", json={"step": 2, "text": "And the region?"})
    whole = client.post(f"{url}/comments", json={"step": 0, "text": "Good"}).json()["comments"][1]
    assert whole["step_title"] == "The whole walkthrough"
    assert push(one, {**one, "title": "New"}, two) == [(3, "And the region?"), (0, "Good")]


def test_a_step_stays_after_the_decision_on_its_proposal(project, client) -> None:
    """The user can select "Set as goal" in the middle of a review."""
    url = _url(client, project)
    push = {"title": "Tax", "steps": [PROPOSAL], "browser": False}
    client.put(url, json=push)
    proposals.mark_reviewed(project / ".cdec", "target.json", "accepted")
    show = {"show": "proposal:target.json", "against": "code"}
    assert client.post(url.replace("/review", "/models/show"), json=show).status_code == 200
    assert client.put(url, json=push).status_code == 200


def test_the_comments_reach_the_agent_once_as_new(project, client) -> None:
    url = _url(client, project)
    assert client.post(f"{url}/read").status_code == 404
    push = {"title": "Tax", "steps": [PROPOSAL], "browser": False}
    client.put(url, json=push)
    client.post(f"{url}/comments", json={"step": 1, "about": ["TaxPolicy"], "text": "Rename it"})
    two = client.post(f"{url}/comments", json={"step": 1, "text": "typo"}).json()["comments"][1]
    client.delete(f"{url}/comments/{two['id']}")
    assert client.post(f"{url}/comments", json={"step": 2, "text": "x"}).status_code == 409
    assert client.post(f"{url}/send").json()["sent"] is True

    got = client.post(f"{url}/read").json()
    assert got["sent"] is True
    # The agent has it, so it cannot go away without a word.
    assert len(client.delete(f"{url}/comments/1").json()["comments"]) == 1
    (comment,) = got["comments"]
    assert (comment["text"], comment["about"], comment["new"]) == ("Rename it", ["TaxPolicy"], True)
    again = client.post(f"{url}/read").json()
    assert again["sent"] is False and again["comments"][0]["new"] is False

    # A push returns what the agent did not read. A new title starts a new list.
    client.post(f"{url}/comments", json={"step": 1, "text": "Late"})
    out = client.put(url, json={**push, "title": "Next"}).json()
    assert [c["text"] for c in out["comments"] if c["new"]] == ["Late"]
    assert client.get(url).json()["comments"] == []


def test_only_this_machine_can_push_or_comment(project, client, opened) -> None:
    url = _url(client, project)
    push = {"title": "Tax", "steps": [PROPOSAL]}
    evil = {"origin": "https://example.com"}
    assert client.put(url, json=push, headers=evil).status_code == 403
    assert client.get(url, headers=evil).status_code == 403  # the review holds source code
    assert client.get(f"{url}/drawings", headers=evil).status_code == 403
    client.put(url, json={**push, "browser": False})
    for call in ("comments", "send", "read"):
        body = {"step": 1, "text": "x"}
        assert client.post(f"{url}/{call}", json=body, headers=evil).status_code == 403
    assert opened == []


# ---------------- a walkthrough in the documentation ----------------


def _commit(repo: Any, text: str) -> str:
    repo.git.add(A=True)
    repo.git.execute(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", text])
    return str(repo.head.commit.hexsha)


SETTLE = {"symbol": "Invoice.settle", "mark": ["self.total + amount"]}
STEPS: list[dict[str, Any]] = [
    {**PROPOSAL, "highlight": ["TaxPolicy"], "note": "One owner.\nFor the rate."},
    {"note": "The total stays.", "highlight": ["TaxPolicy"], "code": [SETTLE]},
    {"diagram": "spine", "target": "settle", "highlight": ["s1"]},
    {"diagram": "components", "against": "git:HEAD"},
    {"diagram": "code", "code": [{**SETTLE, "at": "git:HEAD"}, {"file": "src/billing.py", "lines": "1-3"}]},
]


def _saved(base: str, client: TestClient, name: str) -> tuple[dict[str, Any], list[Any]]:
    """A saved walkthrough, and the diagram of each step."""
    there = client.get(f"{base}/walkthroughs/{name}").json()
    return there, [None if s["drawing"] is None else there["drawings"][s["drawing"]] for s in there["steps"]]


def test_a_saved_walkthrough_keeps_what_the_user_saw(project, client) -> None:
    """The code changes, the plan gets a new version and the commit goes away after
    the save. The document still shows the same text, code and diagrams, and it
    has no copy of a model: each step names a full one."""
    from git import Repo

    config = project / ".cdec"
    repo = Repo.init(project, initial_branch="main")
    url = _url(client, project)
    base = url.removesuffix("/review")
    push = {"title": "One owner for the rate", "steps": STEPS, "browser": False}
    assert client.post(f"{url}/save").status_code == 404
    client.put(url, json={**push, "steps": STEPS[:1]})
    assert "no commit yet" in client.post(f"{url}/save").json()["detail"]

    sha = _commit(repo, "one")
    assert client.put(url, json=push).status_code == 200
    client.post(f"{url}/comments", json={"step": 2, "about": ["Invoice"], "text": "Why here?"})
    client.post(f"{url}/comments", json={"step": 0, "text": "Good"})
    seen = client.get(url).json()["steps"]
    # What the page of today draws, for the same steps.
    xmi = client.post(f"{base}/models/show", json={"show": "proposal:target.json", "against": "code"}).json()["id"]
    graph = client.get(f"/api/xmi/{xmi}/model?diagram=class").json()
    svg = client.get(f"{base}/behaviour/esd?fn=Invoice.settle").json()["svg"]
    compared = client.get(f"{base}/behaviour/compare?kind=components&target=all&against=rev:{sha}").json()

    # The agent goes on after the user read it: the save does not read the code again.
    (project / "src" / "billing.py").write_text("class Bill: ...\n", encoding="utf-8")
    saved = client.post(f"{url}/save").json()
    assert (saved["commit"], saved["differs"]) == (sha, [])
    assert saved["review"]["is_saved"] is True
    # The code of the push is one full snapshot, with the diagrams that no model has.
    # `code` and `git:HEAD` were the same code, so they share it.
    [snap] = snapshots.listing(config)
    assert (snap.commit, snap.classes) == (sha, 2)
    assert set(snapshot_diagrams(config, snap.id) or {}) == {"spine", "components"}
    text = config / "walkthroughs" / f"{saved['id']}.yaml"
    names = {Path(f).name for f in saved["files"]}  # the plan is in git already
    assert names == {text.name, *(f"{snap.id}{x}" for x in (".yaml", ".xmi", ".diagrams.json"))}
    # A person can read the YAML file without the viewer.
    read = yaml.safe_load(text.read_text(encoding="utf-8"))
    assert "One owner.\n" in text.read_text(encoding="utf-8")
    assert "self.total = self.total + amount" in read["steps"][1]["note"][1]["text"]
    assert read["comments"][0]["text"] == "Why here?" and "code" not in read["steps"][1]
    code = f"snapshot:{snap.id}"
    assert [(s.get("model"), s.get("against")) for s in read["steps"]] == [
        ("proposal:target.json", code), ("proposal:target.json", code), (code, None), (code, code), (None, None)]
    assert set(read["models"]) == {"proposal:target.json", code}

    # The same discussion goes on: the same file. A comment makes it different again.
    client.post(f"{url}/comments", json={"step": 1, "text": "One more"})
    assert client.get(url).json()["is_saved"] is False
    assert client.post(f"{url}/save").json()["id"] == saved["id"]
    assert len(list(text.parent.iterdir())) == 1 and len(snapshots.listing(config)) == 1

    # The plan gets a new version, the agent shows another thing, and git is gone.
    other = project_from_json({**project_to_json(parse_project(project / "src")), "packages": []})
    proposals.save(config, project / "target.json", other)
    client.put(url, json={"title": "Next", "steps": [{"diagram": "spine", "target": "x"}], "browser": False})
    client.put(url, json={"title": "Next", "steps": [{"diagram": "class"}], "browser": False})
    (project / ".git").rename(project.parent / "gone")

    there, drawn = _saved(base, client, "one-owner-for-the-rate")
    for key in ("diagram", "marks", "tints", "refs", "nodes", "code", "note", "body", "title", "target", "focus"):
        assert [s[key] or "" for s in there["steps"]] == [s[key] or "" for s in seen], key
    assert {s["fault"] for s in there["steps"]} == {""}
    assert there["record"]["commit"] == sha
    assert there["record"]["models"] == {"proposal:target.json": "proposal target", code: f"the code of {snap.name}"}
    assert [(c["step"], c["text"]) for c in there["comments"]] == [(2, "Why here?"), (0, "Good"), (1, "One more")]
    assert drawn[0] == drawn[1] and len(there["drawings"]) == 3 and drawn[4] is None
    # The full diagram. `focus` is a filter of the page.
    assert len(graph["nodes"]) == 3 and drawn[0] == graph
    assert drawn[2] == {"svg": svg, "compare": None}
    assert (drawn[3]["svg"], drawn[3]["compare"]["diff"]) == (compared["old"]["svg"], compared["diff"])
    # The review of today is the same as before.
    assert client.get(url).json()["title"] == "Next" and client.get(url).json()["record"] is None
    evil = {"origin": "https://example.com"}
    assert client.get(f"{base}/walkthroughs/one-owner-for-the-rate", headers=evil).status_code == 403

    # A file of an older version: the code is next to the text, and there are agreements.
    texts = [s for s in read["steps"][1]["note"] if isinstance(s, str)]
    code_parts = [s for s in read["steps"][1]["note"] if not isinstance(s, str)]
    old = {**read, "id": "20200101-000000-old", "agreed": [1], "steps": [read["steps"][0], {**read["steps"][1], "note": texts[0], "code": code_parts}]}
    (text.parent / "20200101-000000-old.yaml").write_text(yaml.safe_dump(old), encoding="utf-8")
    again, _ = _saved(base, client, "20200101-000000-old")
    assert [again["steps"][1][k] for k in ("body", "code", "fault")] == [seen[1]["body"], seen[1]["code"], ""]

    # Somebody deletes the snapshot by hand: the text and the code stay, with the reason.
    for file in (config / "snapshots").iterdir():
        file.unlink()
    there, drawn = _saved(base, client, "one-owner-for-the-rate")
    assert drawn == [None] * 5 and "is gone" in there["steps"][0]["fault"] and there["steps"][4]["fault"] == ""
    assert there["steps"][1]["code"] == seen[1]["code"]


def test_a_model_that_a_walkthrough_shows_stays(project, client) -> None:
    from git import Repo

    config = project / ".cdec"
    _commit(Repo.init(project), "one")
    url = _url(client, project)
    base = url.removesuffix("/review")
    client.put(url, json={"title": "Tax", "steps": [PROPOSAL], "browser": False})
    name = client.post(f"{url}/save").json()["id"]
    [snap] = snapshots.listing(config)

    journal.record(config, "goal", "Split billing", parse_project(project / "src"))
    entry = journal.entries(config)[0]
    client.put(url, json={"title": "Log", "steps": [{"diagram": "class", "model": f"history:{entry.id}"}], "browser": False})
    log = client.post(f"{url}/save").json()["id"]
    with pytest.raises(timeline.Refused, match="“Log”"):
        timeline.restart(config, parse_project(project / "src"), plans=False, log=True)
    (config / "walkthroughs" / f"{log}.yaml").unlink()

    # Each way to delete a model on the Timeline names the walkthrough, and deletes nothing.
    for out in (
        client.delete(f"{base}/snapshots/{snap.id}"),
        client.post(f"{base}/timeline/restart", json={"plans": False}),
        client.post(f"{base}/timeline/restart", json={"plans": True}),
    ):
        assert out.status_code == 409 and "“Tax”" in out.json()["detail"], out.text
    with pytest.raises(timeline.Refused, match="“Tax”"):
        timeline.delete_plan(config, "target.json")
    assert snapshots.listing(config) == [snap] and proposals.find(config, "target.json")

    # A new version of the plan: the old one is a revision in `reviewed/`. Then the
    # new one gets a decision, also with the name of a file that is there.
    plan = (config / "proposals" / "target.json").read_bytes()
    for n in range(2):
        model = project_to_json(parse_project(project / "src"))
        model["packages"][0]["classes"].append({"name": f"V{n}", "qualified_name": f"billing.V{n}", "kind": "class"})
        new = proposals.save(config, project / "target.json", project_from_json(model))
        assert new.parent == ("reviewed/target-2.json" if n == 0 else "")
        timeline.review(config, new.name, "dismissed")
    assert (config / "proposals" / "reviewed" / "target-2.json").read_bytes() == plan
    old = proposals.find(config, "reviewed/target-2.json")
    assert old and (old.decision, old.reviewed) == ("revised", True)
    there, drawn = _saved(base, client, name)
    assert "TaxPolicy" in [n["name"] for n in drawn[0]["nodes"]] and there["steps"][0]["fault"] == ""
    timeline.delete_plan(config, "reviewed/target.json")  # no walkthrough shows this one

    # Without the walkthrough, the models are free again.
    assert client.delete(f"{base}/walkthroughs/nothing").status_code == 404
    assert client.delete(f"{base}/walkthroughs/{name}").status_code == 204
    assert client.delete(f"{base}/walkthroughs/{name}").status_code == 404
    assert client.get(url).status_code == 200  # the review that is open stays
    assert client.delete(f"{base}/snapshots/{snap.id}").status_code == 204


def test_a_save_finds_one_home_for_each_version(project, client) -> None:
    """The snapshot of a commit goes to its place on the Timeline, a snapshot that
    is there serves again, and a goal is the entry of the decision log."""
    from git import Repo

    config = project / ".cdec"
    repo = Repo.init(project)
    repo.git.execute(["git", "config", "user.name", "t"])
    repo.git.execute(["git", "config", "user.email", "t@t"])
    repo.git.add(A=True)
    repo.git.commit("-m", "one", "--date", "2020-01-02T03:04:05", env={"GIT_COMMITTER_DATE": "2020-01-02T03:04:05"})
    first = repo.head.commit.hexsha
    code = project / "src" / "billing.py"
    code.write_text(CODE + "\n\nclass New:\n    pass\n", encoding="utf-8")
    sha = _commit(repo, "two")
    timeline.write_reference(config, proposals_model(config), "goal", "The goal", "")
    today, _, _ = timeline.take_snapshot(config, parse_project(project / "src"))
    url = _url(client, project)
    base = url.removesuffix("/review")

    def save(*steps: dict[str, Any]) -> list[tuple[Any, Any]]:
        out = client.put(url, json={"title": "x", "steps": list(steps), "browser": False})
        assert out.status_code == 200, out.text
        saved = client.post(f"{url}/save")
        assert saved.status_code == 200, saved.text
        read = yaml.safe_load((config / "walkthroughs" / f"{saved.json()['id']}.yaml").read_text(encoding="utf-8"))
        assert {s["fault"] for s in _saved(base, client, saved.json()["id"])[0]["steps"]} == {""}
        return [(s["model"], s.get("against")) for s in read["steps"]]

    compare = {"diagram": "class", "against": f"git:{first}"}
    spine = {"diagram": "spine", "target": "settle", "against": f"git:{first}"}
    [(now, then), (_, also)] = save(compare, spine)
    assert (now, also) == (f"snapshot:{today.id}", then)
    [newest, oldest] = snapshots.listing(config)
    assert (then, oldest.commit, oldest.created[:4], oldest.rules) == (f"snapshot:{oldest.id}", first, "2020", None)
    # The spine joins what every snapshot keeps (`standard_diagrams`).
    assert newest.id == today.id and "spine" in (snapshot_diagrams(config, today.id) or {})
    assert save(compare) == [(now, then)] and len(snapshots.listing(config)) == 2

    # An equal model with another body is another version of the code.
    code.write_text(code.read_text(encoding="utf-8").replace("+ amount", "+ amount * self.rate()"), encoding="utf-8")
    [(changed, _)] = save({"diagram": "spine", "target": "settle", "against": f"git:{sha}"})
    assert changed != now and len(snapshots.listing(config)) == 3

    # The next goal replaces the reference file, and not the entry of the log.
    [(goal, _)] = save({"diagram": "class", "model": "reference"})
    assert goal.startswith(("history:", "proposal:"))
    # A plan that changed after the push is not what the user saw.
    client.put(url, json={"title": "y", "steps": [PROPOSAL], "browser": False})
    (config / "proposals" / "target.json").write_text(
        json.dumps(project_to_json(parse_project(project / "src"))), encoding="utf-8")
    for entry in (config / "history").iterdir():
        entry.unlink()
    (config / "reference.xmi").unlink()
    out = client.post(f"{url}/save")
    assert out.status_code == 409 and "changed after you saw it" in out.json()["detail"]
    assert len(snapshots.listing(config)) == 3


def test_a_snapshot_never_wins_over_the_diagram_that_the_user_saw(project, client) -> None:
    """One commit, and no change of the source: the infrastructure changed."""
    from git import Repo

    repo, infra = Repo.init(project), project / "docker-compose.yml"
    url = _url(client, project)
    drawn = []
    _commit(repo, "one")
    for title in ("one", "two"):
        infra.write_text(f"services:\n  {title}:\n    build: .\n", encoding="utf-8")
        client.put(url, json={"title": title, "steps": [{"diagram": "architecture"}], "browser": False})
        saved = client.post(f"{url}/save").json()
        drawn.append(_saved(url.removesuffix("/review"), client, saved["id"])[1][0]["svg"])
    assert ">one<" in drawn[0] and ">two<" in drawn[1] and ">one<" not in drawn[1]
    assert len(snapshots.listing(project / ".cdec")) == 2


def proposals_model(config: Path) -> Any:
    from code_constraints.core.model_io import load_model

    return load_model(config / "proposals" / "target.json")


def test_a_save_names_the_code_that_is_not_in_the_commit(project, client) -> None:
    from git import Repo

    code = project / "src" / "billing.py"
    code.write_text(CODE.replace("+ amount", "- amount"), encoding="utf-8")
    repo = Repo.init(project)
    _commit(repo, "one")
    code.write_text(CODE, encoding="utf-8")
    (project / "src" / "new.py").write_text("x = 1\n", encoding="utf-8")
    url = _url(client, project)
    steps = [{"code": [SETTLE, {"file": "src/new.py", "lines": "1"}]}]
    client.put(url, json={"title": "Sum", "steps": steps, "browser": False})
    saved = client.post(f"{url}/save").json()
    assert saved["differs"] == ["src/billing.py", "src/new.py"]
    document = client.get(f"{url.replace('/review', '/walkthroughs')}/{saved['id']}").json()
    assert document["record"]["differs"] == saved["differs"]
    sha = _commit(repo, "two")
    again = client.post(f"{url}/save").json()
    assert (again["id"], again["commit"], again["differs"]) == (saved["id"], sha, [])


def test_a_drawing_cannot_bring_a_script(project, client) -> None:
    """A saved walkthrough and a shared view come from a repository, and the page
    puts their SVG in its own document."""
    import copy

    from code_constraints.diagrams import render

    url = _url(client, project)
    steps = [{"diagram": "spine", "target": "settle"}, {"diagram": "components"}, {"diagram": "architecture"}]
    (project / "src" / "billing.py").write_text(
        CODE + "\n\nclass Shop:\n    def pay(self, i: Invoice) -> float:\n        return i.settle(1)\n",
        encoding="utf-8",
    )
    (project / "docker-compose.yml").write_text(
        "services:\n  api:\n    build: .\n    depends_on: [db]\n  db:\n    image: postgres\n", encoding="utf-8"
    )
    assert client.put(url, json={"title": "x", "steps": steps, "browser": False}).status_code == 200
    evil = '"><img src=x onerror=alert(1)>'

    def places(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
        items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
        if items is None:
            yield path
        else:
            for key, inner in items:
                yield from places(inner, (*path, key))

    drawn = 0
    found = review._sources(url.split("/")[-2])[0].diagrams["code"]
    assert set(found) == {"spine", "components", "architecture"}
    for kind, given in ((kind, doc) for kind, docs in found.items() for doc in docs.values()):
        assert len(list(places(given))) > 5, kind
        for *path, last in places(given):
            doc = copy.deepcopy(given)
            at = doc
            for key in path:
                at = at[key]
            at[last] = evil
            try:
                svg = render(kind, doc)
            except (TypeError, ValueError, KeyError, AttributeError, IndexError):
                continue  # no drawing at all
            assert "<img" not in svg, (kind, *path, last)
            drawn += 1
    assert drawn > 20


def test_decisions_name_each_other(project, client) -> None:
    from git import Repo

    _commit(Repo.init(project), "one")
    url = _url(client, project)
    listing = url.replace("/review", "/walkthroughs")
    entry = journal.record(project / ".cdec", "goal", "Split billing", parse_project(project / "src"), note="Why")
    assert entry is not None

    def save(title: str, **more: Any) -> str:
        step = {"diagram": "class", "note": "x", "see": more.pop("see", [])}
        out = client.put(url, json={"title": title, "steps": [step, {"note": "y"}], "browser": False, **more})
        assert out.status_code == 200, out.text
        return str(client.post(f"{url}/save").json()["id"])

    first = save("The first", see=[f"history:{entry.id}"])
    assert client.get(url).json()["steps"][0]["seen"][0]["note"] == "Why"
    # The name after the time is sufficient, and the file gets the full id.
    second = save("The second", see=["the-first#2"], replaces="the-first")
    seen = client.get(url).json()
    assert (seen["steps"][0]["see"], seen["replaces"]["ref"]) == ([f"{first}#2"], first)
    assert [(w["id"], (w["replaced_by"] or {}).get("ref")) for w in client.get(listing).json()] == [
        (second, None), (first, second)]
    assert [w["id"] for w in client.get(f"{listing}?text=SECOND the").json()] == [second]
    assert client.get(f"{listing}/{first}").json()["record"]["replaced_by"]["title"] == "The second"

    bad = client.put(url, json={"title": "x", "steps": [
        {"diagram": "class", "see": ["the-frist"]}, {"see": ["the-first#3"]}, {"see": ["history:nope"]}]})
    faults = bad.json()["detail"].splitlines()
    assert first in faults[0] and "has 2 steps" in faults[1] and entry.id in faults[2]
    assert client.get(f"{listing}/nope").status_code == 400

    # Somebody deletes the first file: the second one still opens.
    (project / ".cdec" / "walkthroughs" / f"{first}.yaml").unlink()
    there = client.get(f"{listing}/{second}").json()
    assert "deleted" in there["steps"][0]["seen"][0]["title"] and "deleted" in there["replaces"]["title"]


# ---------------- through a real server: the CLI and the MCP tools ----------------


@pytest.fixture
def port(project: Path) -> Iterator[int]:
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(web_app.app, port=free, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert viewer.wait_for_server(f"http://127.0.0.1:{free}", 20)
    yield free
    server.should_exit = True
    thread.join(10)


def _user_comments(port: int, root: Path, text: str) -> None:
    base = f"http://127.0.0.1:{port}"
    url = viewer._review_url(base, {"path": str(root / "src"), "lang": "python"})
    viewer.http_json("POST", f"{url}/comments", {"step": 1, "text": text})
    viewer.http_json("POST", f"{url}/send")


def test_the_cli_shows_a_review_and_reads_the_comments(project, port, opened, monkeypatch) -> None:
    monkeypatch.chdir(project)
    (project / "review.yaml").write_text(
        yaml.safe_dump({"title": "Tax", "steps": [PROPOSAL]}), encoding="utf-8"
    )
    run = CliRunner().invoke(cli_app, ["show", "review.yaml", "--port", str(port)])
    assert run.exit_code == 0, run.output
    assert "opened a browser tab" in run.output and len(opened) == 1

    _user_comments(port, project, "Rename it")
    run = CliRunner().invoke(cli_app, ["comments", "--port", str(port), "--wait", "5"])
    assert "Rename it" in run.output and "sent the answers" in run.output

    bad = yaml.safe_dump({"title": "Tax", "steps": [{"diagram": "class", "focus": ["Nope"]}]})
    run = CliRunner().invoke(cli_app, ["show", "-", "--port", str(port)], input=bad)
    assert run.exit_code == 1 and "step 1: no class of `focus`" in run.output


def test_the_mcp_tools_show_and_wait(project, port, opened) -> None:
    pytest.importorskip("mcp", reason="the MCP server needs the optional `mcp` extra")
    import anyio
    from mcp.server.mcpserver.exceptions import ToolError

    from code_constraints.mcp.server import build_server

    server = build_server(project)

    def call(name: str, **arguments: Any) -> dict[str, Any]:
        async def go() -> Any:
            return await server.call_tool(name, {**arguments, "port": port})

        return anyio.run(go).structured_content

    # The second step stays on the diagram of the first one.
    out = call("cdec_show", title="Tax", steps=[PROPOSAL, {"note": "x", "highlight": ["TaxPolicy"]}])
    assert out["tab_opened"] and opened == [out["url"]]
    with pytest.raises(ToolError, match="step 1: no class"):
        call("cdec_show", title="Tax", steps=[{"diagram": "class", "focus": ["Nope"]}])

    assert call("cdec_comments", wait_seconds=1)["timed_out"] is True
    later = threading.Timer(1.0, _user_comments, (port, project, "Looks good"))
    later.start()
    started = time.monotonic()
    got = call("cdec_comments", wait_seconds=30)
    assert got["sent"] and got["comments"][0]["text"] == "Looks good"
    assert time.monotonic() - started < 20  # Done ends the wait, not the time-out


def test_the_cli_and_the_mcp_tools_keep_a_walkthrough(project, port, opened, monkeypatch) -> None:
    pytest.importorskip("mcp", reason="the MCP server needs the optional `mcp` extra")
    import anyio
    from git import Repo

    from code_constraints.mcp.server import build_server

    monkeypatch.chdir(project)
    sha = _commit(Repo.init(project), "one")
    server = build_server(project)

    def call(name: str, **arguments: Any) -> dict[str, Any]:
        async def go() -> Any:
            return await server.call_tool(name, arguments)

        return anyio.run(go).structured_content

    call("cdec_show", title="Tax", steps=[PROPOSAL], open_browser=False, port=port)
    saved = call("cdec_walkthrough_save", port=port)
    assert saved["commit"] == sha and all(Path(f).is_file() for f in saved["files"])
    found = call("cdec_walkthroughs", text="taxpolicy")["walkthroughs"]
    assert [w["id"] for w in found] == [saved["id"]]
    assert call("cdec_walkthroughs", id="tax")["steps"][0]["focus"] == ["TaxPolicy"]
    call("cdec_show", title="Tax 2", steps=[PROPOSAL], replaces="tax", open_browser=False, port=port)

    def cdec(*args: str) -> str:
        run = CliRunner().invoke(cli_app, ["walkthrough", *args])
        assert run.exit_code == 0, run.output
        return run.output

    assert "saved" in cdec("save", "--port", str(port))
    assert "replaced by" in cdec("list") and "no saved walkthrough has" in cdec("list", "nope")
    assert f"on commit {sha[:10]}" in cdec("open", "tax", "--step", "9", "--port", str(port))
    assert len(opened) == 1 and opened[0].endswith(f"&walkthrough={saved['id']}&step=1")


def test_a_class_step_about_calls_gets_the_advice_of_another_diagram() -> None:
    """Advice, not a fault: most lines "uses" lines -> a sequence, a spine or components."""
    from code_constraints.core.graph_model import build_class_graph
    from code_constraints.core.model import Attribute, Class, Operation, Package, Parameter, Project

    def classes(*, fields: bool) -> list[Class]:
        others = [Class(name=n, qualified_name=f"g.{n}") for n in ("A", "B", "C")]
        if fields:
            hub = Class(name="Hub", qualified_name="g.Hub",
                        attributes=[Attribute(name=n.lower(), type=n) for n in ("A", "B", "C")])
        else:
            hub = Class(name="Hub", qualified_name="g.Hub", operations=[
                Operation(name="run", parameters=[Parameter(name=n.lower(), type=n) for n in ("A", "B", "C")])])
        return [*others, hub]

    def advice(*, fields: bool, focus: list[str]) -> list[str]:
        graph = build_class_graph(Project(source_language="python", packages=[
            Package(name="g", qualified_name="g", classes=classes(fields=fields))]))
        step = review.ShownStep(diagram="class", focus=focus, drawing=0)
        return review._mostly_uses([step], [graph])

    [hint] = advice(fields=False, focus=[])
    assert hint.startswith("step 1: 3 of the 3 lines") and "`sequence`" in hint and "`spine`" in hint
    assert advice(fields=True, focus=[]) == []  # fields: the class diagram is the right one
    assert advice(fields=False, focus=["g.Hub", "g.A"]) == []  # one line on the screen


# ---------------- the decision, and the last reviews ----------------


def test_an_approval_ends_the_wait_and_the_agent_reads_it(project, client) -> None:
    """The user approves the plan with the answers. It must not wait any more: neither now,
    nor after the agent proposes the same model again."""
    config = project / ".cdec"
    url = _url(client, project)
    base = url.removesuffix("/review")
    plan = "proposal:target.json"

    def waiting() -> list[str]:
        return [p["ref"] for p in client.get(f"{base}/proposals").json()]

    push = {"title": "Tax", "steps": [PROPOSAL], "browser": False}
    client.put(url, json=push)
    # The answers alone decide nothing.
    assert client.post(f"{url}/send").json()["decisions"] == {} and waiting() == [plan]
    assert client.post(f"{url}/send", json={"decisions": {"proposal:other.json": "accepted"}}).status_code == 400
    assert not (config / "reference.xmi").exists() and waiting() == [plan]

    sent = client.post(f"{url}/send", json={"decisions": {plan: "accepted"}}).json()
    assert sent["sent"] and sent["decisions"] == {plan: "accepted"}
    assert waiting() == [] and (config / "reference.xmi").is_file()
    assert client.post(f"{url}/read").json()["decisions"] == {plan: "accepted"}
    assert client.post(f"{url}/send", json={"decisions": {plan: "accepted"}}).status_code == 409

    # The agent looks at what is left to build: the same model asks for no second review.
    model = project_from_json(json.loads((config / "proposals" / "reviewed" / "target.json").read_text(encoding="utf-8")))
    assert proposals.save(config, project / "target.json", model).reviewed and waiting() == []
    assert client.put(url, json=push).status_code == 200
    assert client.get(url).json()["decisions"] == {plan: "accepted"}

    # Another model is another version, and it waits.
    model.packages[0].classes.pop(0)
    assert not proposals.save(config, project / "target.json", model).reviewed and waiting() == [plan]
    assert client.put(url, json=push).status_code == 200
    assert client.get(url).json()["decisions"] == {}


def test_an_approval_is_for_the_version_on_the_page(project, client) -> None:
    config = project / ".cdec"
    url = _url(client, project)
    client.put(url, json={"title": "Tax", "steps": [PROPOSAL], "browser": False})
    model = project_from_json(json.loads((config / "proposals" / "target.json").read_text(encoding="utf-8")))
    model.packages[0].classes.pop()
    proposals.save(config, project / "target.json", model)
    out = client.post(f"{url}/send", json={"decisions": {"proposal:target.json": "accepted"}})
    assert out.status_code == 409 and "changed after" in out.json()["detail"]
    assert client.get(url).json()["sent"] is False and proposals.listing(config)
    assert not (config / "reference.xmi").exists()

    evil = {"origin": "https://example.com"}
    body = {"decisions": {"proposal:target.json": "dismissed"}}
    assert client.post(f"{url}/send", json=body, headers=evil).status_code == 403 and proposals.listing(config)


def test_the_last_reviews_open_again(project, client, monkeypatch) -> None:
    url = _url(client, project)
    base = url.removesuffix("/review")
    client.put(url, json={"title": "Tax", "steps": [PROPOSAL | {"note": "`TaxPolicy` is new."}], "browser": False})
    client.post(f"{url}/comments", json={"step": 0, "text": "Good"})
    assert client.get(f"{base}/reviews").json() == []  # it is still open
    client.post(f"{url}/send", json={"decisions": {"proposal:target.json": "dismissed"}})
    seen, drawings = client.get(url).json(), client.get(f"{url}/drawings").json()
    [entry] = client.get(f"{base}/reviews").json()
    assert (entry["title"], entry["comments"], entry["decisions"]) == ("Tax", 1, {"proposal:target.json": "dismissed"})
    assert entry["answered"]

    # The next review takes its place, and nobody answers that one.
    monkeypatch.setattr(review, "MAX_PAST", 2)
    for title in ("Second", "Third"):
        client.put(url, json={"title": title, "steps": [{"diagram": "class"}], "browser": False})
    assert {(r["title"], bool(r["answered"])) for r in client.get(f"{base}/reviews").json()} == {
        ("Tax", True), ("Second", False)}
    there = client.get(f"{base}/walkthroughs/review:{entry['id']}").json()
    assert there["steps"] == seen["steps"] and there["drawings"] == drawings
    assert there["comments"][0]["text"] == "Good" and there["record"]["commit"] == ""
    client.put(url, json={"title": "Fourth", "steps": [{"diagram": "class"}], "browser": False})
    assert [r["title"] for r in client.get(f"{base}/reviews").json()] == ["Third", "Second"]
    for gone in (f"review:{entry['id']}", "review:..", "review:"):
        assert client.get(f"{base}/walkthroughs/{gone}").status_code == 404


# ---------------- the map of components ----------------


MAP_CODE = {
    "orders/cart.py": (
        "from orders.price import Price\n\n\nclass Cart:\n    def __init__(self, price: Price):\n"
        "        self.price: Price = price\n        self.items = []\n\n"
        "    def add(self, item):\n        self.items.append(item)\n\n"
        "    def total(self):\n        return self.price.of(self.items)\n"
    ),
    "orders/price.py": "class Price:\n    def of(self, items):\n        return len(items)\n",
    "ui/page.py": (
        "from orders.cart import Cart\n\n\nclass Page:\n    def __init__(self, cart: Cart):\n"
        "        self.cart: Cart = cart\n\n    def click(self):\n        self.cart.add(1)\n"
        "        return self.cart.total()\n\n\nclass Banner:\n    pass\n"
    ),
}


@pytest.fixture
def mapped(project: Path) -> Path:
    """Two packages, and a plan that adds one class between them."""
    for name, text in MAP_CODE.items():
        path = project / "src" / name
        path.parent.mkdir(exist_ok=True)
        (path.parent / "__init__.py").touch()
        path.write_text(text, encoding="utf-8")
    model = project_to_json(parse_project(project / "src"))
    ui = next(p for p in model["packages"] if p["qualified_name"] == "ui")
    page = next(c for c in ui["classes"] if c["name"] == "Page")
    page["attributes"] = [{"name": "checkout", "type": "Checkout"}]
    page["operations"], page["dependencies"] = [], []
    ui["classes"].append({
        "name": "Checkout", "qualified_name": "ui.Checkout", "kind": "class",
        "attributes": [{"name": "cart", "type": "Cart"}],
    })
    proposals.save(project / ".cdec", project / "shop.json", project_from_json(model))
    return project


def _maps(client: TestClient, url: str, *steps: dict[str, Any]) -> tuple[list[dict[str, Any]], list[Any], list[str]]:
    out = client.put(url, json={"title": "Map", "steps": [{"diagram": "components", **s} for s in steps], "browser": False})
    assert out.status_code == 200, out.text
    shown = client.get(url).json()["steps"]
    drawings = client.get(f"{url}/drawings").json()
    return shown, [drawings[s["drawing"]] for s in shown], out.json()["warnings"]


def _boxes(svg: str) -> set[str]:
    return set(re.findall(r'data-component="([^"]+)"', svg))


def _lines(svg: str) -> set[tuple[str, str]]:
    return set(re.findall(r'class="hit" data-from="([^"]+)" data-to="([^"]+)"', svg))


def test_a_map_of_components_shows_only_the_boxes_of_the_step(mapped, client) -> None:
    url = _url(client, mapped)
    steps, drawn, warnings = _maps(
        client, url,
        {},
        # A class next to a whole package. The lines of `Page` are the ones of `ui`.
        {"focus": ["Cart", "ui"], "highlight": ["ui -> Cart"], "note": "`ui` calls `Cart`."},
        # The fields of `Cart` are in its box, or next to it.
        {"focus": ["orders.Cart", "Cart.items"]},
        {"focus": ["Cart", "Nope", "ui"]},
    )
    assert {"orders.Cart", "orders.Cart.items", "ui.Page"} < _boxes(drawn[0]["svg"])
    assert _boxes(drawn[1]["svg"]) == {"orders.Cart", "ui"} and "«package»" in drawn[1]["svg"]
    assert _lines(drawn[1]["svg"]) == {("ui", "orders.Cart")}
    assert steps[1]["marks"] == ['[data-diagram="components:all"] [data-from="ui"][data-to="orders.Cart"]']
    assert _lines(drawn[2]["svg"]) == {("orders.Cart", "orders.Cart.items")}
    assert steps[0]["lines"] == "effects" and len(warnings) == 1 and "Nope" in warnings[0]

    def fault(**step: Any) -> str:
        out = client.put(url, json={"title": "Map", "steps": [{"diagram": "components", **step}]})
        assert out.status_code == 400
        return str(out.json()["detail"])

    assert "near: orders.Cart" in fault(focus=["Crat"])
    assert "no 'orders.Price' on this diagram" in fault(focus=["Cart", "ui"], highlight=["orders.Price"])
    assert "has no effects" in fault(model="proposal:shop.json", lines="effects")
    assert "no function to start from" in fault(model="proposal:shop.json", target="neighbourhood:Page.click")


def test_a_plan_has_a_map_of_components_too(mapped, client) -> None:
    """The design against the code: what is new, what goes, and where it is in the system."""
    url = _url(client, mapped)
    plan = {"model": "proposal:shop.json"}
    steps, drawn, warnings = _maps(
        client, url,
        {"lines": "structure", "focus": ["orders", "ui.Page"], "note": "`Page` holds the cart."},
        {**plan, "focus": ["orders", "ui.Page", "ui.Checkout"], "highlight": ["Checkout"], "note": "`Checkout` is new."},
        {**plan, "focus": ["orders", "ui"]},
    )
    assert warnings == []
    assert [s["lines"] for s in steps] == ["structure"] * 3 and steps[1]["against"] == "code"
    assert _lines(drawn[0]["svg"]) == {("ui.Page", "orders")} and drawn[0]["compare"] is None
    assert _lines(drawn[1]["svg"]) == {("ui.Page", "ui.Checkout"), ("ui.Checkout", "orders")}
    diff = drawn[1]["compare"]["diff"]
    assert diff["components"] == {"added": ["ui.Checkout"], "removed": []}
    assert {(e["from"], e["to"]): e["status"] for e in diff["edges"]} == {
        ("ui.Page", "ui.Checkout"): "added", ("ui.Checkout", "orders"): "added", ("ui.Page", "orders"): "removed"}
    assert _lines(drawn[1]["compare"]["old"]["svg"]) == {("ui.Page", "orders")}
    # From far away nothing changed: the dependency of the packages is the same.
    assert drawn[2]["compare"]["diff"]["same"]


def test_a_saved_map_of_components_is_the_same(mapped, client) -> None:
    from git import Repo

    url = _url(client, mapped)
    _commit(Repo.init(mapped, initial_branch="main"), "one")
    seen, drawn, _ = _maps(
        client, url,
        {"focus": ["Cart", "ui"]},
        {"focus": ["orders", "ui"]},
        {"lines": "structure", "focus": ["Cart", "ui"]},
        {"model": "proposal:shop.json", "focus": ["Cart", "ui.Checkout"], "highlight": ["Checkout"]},
    )
    saved = client.post(f"{url}/save").json()
    for path in (mapped / "src").rglob("*.py"):
        path.write_text("", encoding="utf-8")
    there, again = _saved(url.removesuffix("/review"), client, saved["id"])
    assert [s["fault"] for s in there["steps"]] == [""] * 4
    assert [d["svg"] for d in again] == [d["svg"] for d in drawn]
    assert [s["marks"] for s in there["steps"]] == [s["marks"] for s in seen]
    assert again[3]["compare"]["diff"] == drawn[3]["compare"]["diff"]


def test_a_map_that_nobody_can_read_gets_a_warning(mapped, client, monkeypatch) -> None:
    url = _url(client, mapped)
    monkeypatch.setattr(review, "MAX_CLASSES", 2)
    _, _, warnings = _maps(client, url, {})
    assert "`focus`" in warnings[0] and "orders" in warnings[0] and "ui" in warnings[0]
    assert _maps(client, url, {"focus": ["orders", "ui"]})[2] == []

    # A long walkthrough with no map gets the advice, and one step is enough.
    def advice(*more: dict[str, Any]) -> list[str]:
        steps = [{"diagram": "class", "focus": ["Cart"]}, *[{"note": "x"}] * review.MIN_MAP, *more]
        out = client.put(url, json={"title": "Map", "steps": steps, "browser": False}).json()
        return [w for w in out["warnings"] if "fit together" in w]

    assert len(advice()) == 1 and advice({"diagram": "components", "focus": ["orders", "ui"]}) == []


def test_a_language_with_no_effects_has_a_map_too(tmp_path, project, client) -> None:
    code = tmp_path / "lua"
    code.mkdir()
    (code / "shop.lua").write_text(
        "local Price = {}\nPrice.__index = Price\n\nlocal Cart = setmetatable({}, { __index = Price })\n"
        "Cart.__index = Cart\n", encoding="utf-8")
    info = client.post("/api/projects", json={"path": str(code), "lang": "lua"}).json()
    [step], [drawing], _ = _maps(client, f"/api/projects/{info['id']}/review", {"focus": ["Cart", "Price"]})
    assert step["lines"] == "structure" and len(_boxes(drawing["svg"])) == 2


def test_the_cli_tells_the_decision_and_folds_the_components(mapped, port, opened, monkeypatch) -> None:
    monkeypatch.chdir(mapped)
    (mapped / "review.yaml").write_text(yaml.safe_dump({"title": "Tax", "steps": [PROPOSAL]}), encoding="utf-8")
    assert CliRunner().invoke(cli_app, ["show", "review.yaml", "--port", str(port)]).exit_code == 0
    base = f"http://127.0.0.1:{port}"
    url = viewer._review_url(base, {"path": str(mapped / "src"), "lang": "python"})
    viewer.http_json("POST", f"{url}/send", {"decisions": {"proposal:target.json": "accepted"}})
    run = CliRunner().invoke(cli_app, ["comments", "--port", str(port)])
    assert "no comments" in run.output and "APPROVED target.json" in run.output
    # The agent proposes the approved model again. Nothing asks for a second approval.
    (mapped / "target.json").write_bytes((mapped / ".cdec" / "proposals" / "reviewed" / "target.json").read_bytes())
    again = CliRunner().invoke(cli_app, ["propose", "target.json", "--no-browser", "--port", str(port)])
    assert "accepted already" in again.output and "when agreed" not in again.output, again.output

    run = CliRunner().invoke(cli_app, ["components", "--focus", "Cart,ui"])
    assert run.exit_code == 0 and "ui → orders.Cart" in run.output and "Page" not in run.output
    assert CliRunner().invoke(cli_app, ["components", "--focus", "Nope"]).exit_code == 2
