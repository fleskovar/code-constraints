"""Traces over the behaviour model (spec 14), beyond the acceptance case
(`tests/cases/effects/trace-agreement/python/wallet-traced`): the OTLP/JSON
loader, the semantic conventions, unmatched spans, dual writes torn by a
failure, `system:` on a lane, the architecture view, and the CLI and MCP
surfaces."""

from __future__ import annotations

import json
import shutil
import textwrap
from pathlib import Path
from typing import Any

import anyio
import pytest
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app
from code_constraints.effects import build_behaviour
from code_constraints.effects.traces import (
    TraceFileError,
    TraceIndex,
    expand,
    load_spans,
    observe,
)
from code_constraints.effects.traces.otlp import Span

CASE = Path(__file__).parent / "cases/effects/trace-agreement/python/wallet-traced/inputs"
ORDERS = Path(__file__).parent / "cases/architecture/architecture/polyglot/order-platform"
SRC = "/srv/wallet/shop/handlers/wallet.py"
MS = 1_000_000


def _span(trace: str, sid: str, parent: str, start: int, end: int, attrs: dict[str, Any],
          *, kind: int = 1, error: bool = False, name: str = "span") -> dict[str, Any]:
    out = {"traceId": trace, "spanId": sid, "name": name, "kind": kind,
           "startTimeUnixNano": str(start * MS), "endTimeUnixNano": str(end * MS),
           "attributes": [{"key": k, "value": {"intValue": str(v)} if isinstance(v, int)
                           else {"stringValue": v}} for k, v in attrs.items()],
           "status": {"code": 2 if error else 1}}
    if parent:
        out["parentSpanId"] = parent
    return out


def _export(spans: list[dict[str, Any]], service: str = "wallet") -> dict[str, Any]:
    return {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name",
                                     "value": {"stringValue": service}}]},
        "scopeSpans": [{"spans": spans}]}]}


def _debit(trace: str, *, extra: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:  # type: ignore[assignment]
    fn = {"code.namespace": "shop.handlers.WalletService", "code.function": "debit"}
    db = {"db.system": "postgresql", "code.filepath": SRC}
    return [
        _span(trace, "f1", "", 0, 100, fn),
        _span(trace, "d1", "f1", 1, 5, {**db, "db.operation": "SELECT",
                                       "db.sql.table": "wallets", "code.lineno": 17}, kind=3),
        _span(trace, "d2", "f1", 10, 15, {**db, "db.operation": "UPDATE",
                                         "db.sql.table": "wallets", "code.lineno": 21}, kind=3),
        *extra,
    ]


@pytest.fixture(scope="module")
def wallet_model():
    return build_behaviour(CASE / "src", "python", None, CASE, use_cache=False)


def _index(model, *exports: dict[str, Any], tmp: Path) -> TraceIndex:
    path = tmp / "t.json"
    path.write_text(json.dumps(list(exports)), encoding="utf-8")
    return TraceIndex(model, load_spans([path]))


# ---------------------------------------------------------------- loading


def test_otlp_json_values_kinds_status_and_json_lines(tmp_path: Path) -> None:
    export = _export([_span("t", "s", "", 1, 2, {"db.system": "redis", "code.lineno": 7},
                            kind=3, error=True)])
    (tmp_path / "a.json").write_text(json.dumps(export), encoding="utf-8")
    (tmp_path / "b.jsonl").write_text(json.dumps(export) + "\n" + json.dumps(export) + "\n",
                                      encoding="utf-8")
    spans = load_spans(expand([str(tmp_path)], tmp_path))
    assert len(spans) == 3
    s = spans[0]
    assert (s.kind, s.error, s.service, s.line, s.start) == ("client", True, "wallet", 7, MS)
    (tmp_path / "bad.json").write_text('{"spans": []}', encoding="utf-8")
    with pytest.raises(TraceFileError, match="resourceSpans"):
        load_spans([tmp_path / "bad.json"])
    assert expand(["*.jsonl"], tmp_path) == [tmp_path / "b.jsonl"]


@pytest.mark.parametrize(("attrs", "kind", "expected"), [
    ({"db.system": "postgresql", "db.statement": "SELECT * FROM public.orders o"}, 3,
     ("R", "sql", "public.orders")),
    ({"db.system.name": "postgresql", "db.query.text": "INSERT INTO audit (x) VALUES (1)"}, 3,
     ("W", "sql", "audit")),
    ({"db.system": "redis", "db.operation": "SET"}, 3, ("W", "cache", "")),
    ({"db.system": "mongodb", "db.operation": "find", "db.collection.name": "carts"}, 3,
     ("R", "document", "carts")),
    ({"messaging.system": "kafka", "messaging.destination.name": "orders"}, 4,
     ("E", "kafka", "orders")),
    ({"messaging.system": "rabbitmq", "messaging.operation.type": "process",
      "messaging.destination.name": "jobs"}, 5, ("R", "amqp", "jobs")),
    ({"http.request.method": "POST", "url.full": "http://worker:8080/jobs?x=1"}, 3,
     ("W", "http", "worker/jobs")),
    ({"http.request.method": "GET", "server.address": "api.stripe.com"}, 3,
     ("R", "http", "api.stripe.com")),
])
def test_semantic_conventions_become_effects(attrs, kind, expected) -> None:
    span = Span("t", "s", "", "x", {3: "client", 4: "producer", 5: "consumer"}[kind], 0, 1,
                "svc", attrs)
    o = observe(span)
    assert o is not None and (o.kind, o.category, o.target) == expected


def test_control_flow_spans_are_not_effects() -> None:
    assert observe(Span("t", "s", "", "GET /x", "server", 0, 1, "svc",
                        {"http.request.method": "GET"})) is None
    assert observe(Span("t", "s", "", "f", "internal", 0, 1, "svc",
                        {"code.function": "f"})) is None


# ---------------------------------------------------------------- the ESD


def test_the_acceptance_case_fills_the_unknown_and_promotes_the_exposure(wallet_model) -> None:
    idx = TraceIndex(wallet_model, load_spans(expand(["traces"], CASE)))
    doc, _found = idx.enrich("shop.handlers.WalletService.debit")
    assert doc is not None
    s5 = next(s for s in doc["steps"] if s["id"] == "s5")
    assert not [e for e in s5["effects"] if e["kind"] == "?"]
    assert {"kind": "W", "lane": "db", "target": "audit_log",
            "provenance": "observed"} in s5["effects"]
    assert s5["callee"] == {"symbol": "plugins.audit.SqlAudit.record", "provenance": "observed"}
    assert s5["observed"] == {"count": 2}
    s1 = next(s for s in doc["steps"] if s["id"] == "s1")
    assert s1["effects"][0]["provenance"] == "observed"
    hz = {h["kind"]: h for h in doc["hazards"]}
    assert hz["exposure"]["evidence"] == "observed"
    assert hz["exposure"]["observed"]["by"]["trace"] == "b2" * 16
    assert hz["dual_write"]["evidence"] == "static"
    assert len(doc["steps"]) == len(idx.doc("shop.handlers.WalletService.debit")["steps"])
    # the shared ESD stays static: enrichment works on a copy
    assert idx.doc("shop.handlers.WalletService.debit")["hazards"][0]["evidence"] == "static"


def test_no_interference_no_promotion(wallet_model, tmp_path: Path) -> None:
    idx = _index(wallet_model, _export(_debit("a" * 32)), tmp=tmp_path)
    doc, _ = idx.enrich("shop.handlers.WalletService.debit")
    assert all(h["evidence"] == "static" for h in doc["hazards"])


def test_spans_no_step_accounts_for_are_unmatched(wallet_model, tmp_path: Path) -> None:
    stray = [_span("a" * 32, "x1", "f1", 20, 21, {"db.system": "postgresql",
                                                 "db.operation": "SELECT",
                                                 "db.sql.table": "limits",
                                                 "code.filepath": SRC, "code.lineno": 22},
                   kind=3),
             _span("a" * 32, "x2", "", 30, 31, {"db.system": "postgresql",
                                               "db.operation": "SELECT",
                                               "code.filepath": SRC, "code.lineno": 2},
                   kind=3)]
    idx = _index(wallet_model, _export(_debit("a" * 32, extra=stray)), tmp=tmp_path)
    _docs, found = idx.report()
    unmatched = {(d.element, d.detail) for d in found if d.category == "unmatched"}
    assert unmatched == {("shop.handlers.WalletService.debit", "unmatched:R:postgresql:limits"),
                         ("shop/handlers/wallet.py", "unmatched:R:postgresql")}


def test_a_dual_write_torn_by_a_failure_is_observed(tmp_path: Path) -> None:
    shutil.copytree(CASE, tmp_path / "in")
    eff = tmp_path / "in/effects.yaml"
    eff.write_text(eff.read_text(encoding="utf-8").replace(
        "resources:\n", "resources:\n  bus: {system: kafka}\n"), encoding="utf-8")
    model = build_behaviour(tmp_path / "in/src", "python", None, tmp_path / "in",
                            use_cache=False)
    publish = _span("a" * 32, "p1", "f1", 20, 22, {
        "messaging.system": "kafka", "messaging.destination.name": "wallet-events",
        "code.filepath": SRC, "code.lineno": 24}, kind=4, error=True)
    idx = _index(model, _export(_debit("a" * 32, extra=[publish])), tmp=tmp_path)
    doc, found = idx.enrich("shop.handlers.WalletService.debit")
    dual = next(h for h in doc["hazards"] if h["kind"] == "dual_write")
    assert dual["evidence"] == "observed" and dual["severity"] == "error"
    assert "s4 landed and s6 failed" in dual["message"]
    # `system: kafka` on lane `bus`: the publish is predicted, not a disagreement
    assert not [d for d in found if d.category == "unpredicted"]


# ---------------------------------------------------------------- the rules


def test_rule_options_are_validated() -> None:
    from code_constraints.lint.rules.hazard_rules import ForbiddenHazards
    from code_constraints.lint.rules.trace_rules import TraceAgreement

    with pytest.raises(ValueError, match="needs 'traces'"):
        ForbiddenHazards("h", "error", "snapshot", "", [],  # type: ignore[arg-type]
                         {"hazards": ["exposure"], "evidence": "observed"})
    with pytest.raises(ValueError, match="unknown check"):
        TraceAgreement("t", "error", "snapshot", "", [],  # type: ignore[arg-type]
                       {"checks": ["nope"]})


# ---------------------------------------------------------------- architecture


def test_traces_over_the_architecture_view(tmp_path: Path) -> None:
    from code_constraints.effects.architecture import compare, derive_architecture

    shutil.copytree(ORDERS, tmp_path / "case")
    cfg = tmp_path / "case/inputs"
    spans = [
        _export([_span("n" * 32, "c1", "", 0, 5, {
            "messaging.system": "kafka", "messaging.operation.type": "receive",
            "messaging.destination.name": "payments"}, kind=5)], service="notifications"),
        _export([_span("o" * 32, "w1", "", 0, 5, {
            "db.system": "postgresql", "db.operation": "INSERT",
            "db.sql.table": "orders"}, kind=3)], service="orders"),
    ]
    path = tmp_path / "t.json"
    path.write_text(json.dumps(spans), encoding="utf-8")
    model, declared = derive_architecture(cfg, spans=load_spans([path]))
    rels = {(r["from"], r["to"], r.get("via", "")): r for r in model.to_json()["relations"]}
    assert rels[("orders", "postgres", "orders")]["observed"] is True
    assert rels[("orders", "kafka", "orders")]["observed"] is False  # traced, not seen
    assert "observed" not in rels[("payments", "stripe", "")]  # payments was not traced
    consumed = rels[("notifications", "kafka", "payments")]
    assert consumed["observed"] is True and not consumed["derived"]
    found = {f.detail for f in compare(model, declared)}
    assert "stale:notifications->kafka:payments" not in found
    assert "unpredicted:notifications->kafka:payments" in found


def test_a_url_built_at_run_time_is_filled_by_a_trace(tmp_path: Path) -> None:
    from code_constraints.effects.architecture import compare, derive_architecture

    files = {
        "api/pyproject.toml": '[project]\nname = "api"\n',
        "api/app/__init__.py": "",
        "api/app/main.py": """
            import httpx
            from fastapi import FastAPI

            app = FastAPI()


            def fetch(url: str) -> None:
                httpx.get(url)
        """,
        "worker/package.json": '{"name": "worker", "dependencies": {"express": "^4"}}',
        "worker/src/main.ts": "export const x = 1;\n",
    }
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    model, _ = derive_architecture(tmp_path / ".cdec")
    assert [u["esd"] for u in model.to_json()["unresolved"]] == ["app.main.fetch"]
    line = model.to_json()["unresolved"][0]["line"]
    trace = _export([_span("h" * 32, "c1", "", 0, 5, {
        "http.request.method": "GET", "url.full": "http://worker/status",
        "code.filepath": "/srv/app/main.py", "code.lineno": line}, kind=3)], service="api")
    (tmp_path / "t.json").write_text(json.dumps(trace), encoding="utf-8")
    model, declared = derive_architecture(tmp_path / ".cdec",
                                          spans=load_spans([tmp_path / "t.json"]))
    doc = model.to_json()
    assert doc["unresolved"] == []
    rel = next(r for r in doc["relations"] if r["from"] == "api" and r["to"] == "worker")
    assert rel["via"] == "/status" and rel["observed"] and not rel["derived"]
    assert rel["evidence"][0]["fills"] == "unresolved"
    assert "unpredicted:api->worker:/status" in {f.detail for f in compare(model, declared)}


# ---------------------------------------------------------------- CLI and MCP


def test_cli_esd_traces_and_traces_report(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(CASE.parent)
    runner = CliRunner()
    r = runner.invoke(app, ["esd", "shop.handlers.WalletService.debit", "inputs/src",
                            "--lang", "python", "--config", "inputs", "--traces",
                            "inputs/traces", "--format", "json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(r.stdout)
    assert doc["observed"] == {"invocations": 2, "spans": 10}
    r = runner.invoke(app, ["traces", "inputs/traces", "--source", "inputs/src", "--lang",
                            "python", "--config", "inputs", "--format", "json"])
    assert r.exit_code == 1  # an unpredicted write
    report = json.loads(r.stdout)
    assert {d["category"] for d in report["disagreements"]} == {"unpredicted", "filled"}
    assert [h["kind"] for h in report["observed_hazards"]] == ["exposure"]
    r = runner.invoke(app, ["traces", "nothing-here", "--source", "inputs/src", "--lang",
                            "python", "--config", "inputs"])
    assert r.exit_code == 2


def test_mcp_traces_tools(tmp_path: Path) -> None:
    from code_constraints.mcp.server import build_server

    shutil.copytree(CASE / "src", tmp_path / "src")
    shutil.copytree(CASE / "traces", tmp_path / ".cdec/traces")
    shutil.copy(CASE / "effects.yaml", tmp_path / ".cdec/effects.yaml")
    server = build_server(tmp_path)

    def call(name: str, **arguments: Any) -> Any:
        async def go() -> Any:
            return await server.call_tool(name, arguments)
        return anyio.run(go).structured_content

    report = call("cdec_traces", source="src", lang="python", coverage=True)
    assert report["ok"] is False
    assert {d["category"] for d in report["disagreements"]} == {"unpredicted", "filled",
                                                               "unobserved"}
    esd = call("cdec_esd", function="shop.handlers.WalletService.debit", source="src",
               lang="python", format="json", traces=[".cdec/traces"])
    assert esd["observed"]["invocations"] == 2
    assert any(h["evidence"] == "observed" for h in esd["diagram"]["hazards"])
