"""Unit tests for the effects engine: library rules, the fixed point, lanes,
keys, and the two walkers' resolution corners. The case folders under
`tests/cases/enforce/*/effects` and `tests/cases/effects/` pin the canonical
behaviour against real source; these cover the edges."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from code_constraints.core.keys import KEY_RE, make_key
from code_constraints.effects import build_behaviour
from code_constraints.effects.effects_file import (
    EffectsFileError,
    build_effects_config,
    render_target,
    sql_kind,
)


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def _model(tmp_path: Path, files: dict[str, str], language: str = "python", effects_yaml: str = ""):
    src = _write(tmp_path / "src", files)
    cfg = tmp_path / ".cdec"
    cfg.mkdir(exist_ok=True)
    if effects_yaml:
        (cfg / "effects.yaml").write_text(textwrap.dedent(effects_yaml), encoding="utf-8")
    return build_behaviour(src, language, None, cfg, use_cache=False)


def _sig(model, qn: str) -> set[tuple[str, str]]:
    return {(k.kind, lane) for k, lane, _ in model.effects_of(qn)}


# ------------------------------------------------------------------ keys


def test_effects_keys_use_the_e_prefix() -> None:
    key = make_key("effects", "forbidden-effects", "a.B.c", "W:db")
    assert key.startswith("E-")
    assert KEY_RE.fullmatch(key)
    assert key == make_key("effects", "forbidden-effects", "a.B.c", "W:db")
    assert key != make_key("effects", "forbidden-effects", "a.B.c", "R:db")


# ------------------------------------------------------------------ effects.yaml


def test_project_rule_beats_pack_and_specific_beats_wildcard() -> None:
    cfg = build_effects_config(
        {"python": {"requests.get": {"effects": ["R"], "lane": "partner-api"}}}, "python"
    )
    assert cfg.match("requests.get").lane == "partner-api"  # project file first
    assert cfg.match("requests.post").lane == "http"  # pack still applies
    cfg2 = build_effects_config(
        {"python": {"acme.*": {"effects": ["W"], "lane": "a"},
                    "acme.read": {"effects": ["R"], "lane": "b"}}},
        "python",
    )
    assert cfg2.match("acme.read").lane == "b"
    assert cfg2.match("acme.write").lane == "a"


def test_effects_yaml_rejects_unknown_fields_packs_and_kinds() -> None:
    with pytest.raises(EffectsFileError, match="unknown field"):
        build_effects_config({"python": {"x.y": {"effect": ["W"]}}}, "python")
    with pytest.raises(EffectsFileError, match="unknown pack"):
        build_effects_config({"packs": ["no-such-pack"]}, "python")
    with pytest.raises(EffectsFileError):
        build_effects_config({"python": {"x.y": {"effects": ["Q"]}}}, "python")


def test_defaults_false_drops_the_packs() -> None:
    cfg = build_effects_config({"defaults": False}, "python")
    assert cfg.match("requests.get") is None


def test_packs_only_apply_to_their_language() -> None:
    cfg = build_effects_config({}, "csharp")
    assert cfg.match("requests.get") is None
    assert cfg.match("File.ReadAllText") is not None


def test_render_target_and_sql_kind() -> None:
    assert render_target("topic:{arg0}", ["orders.placed"]) == "topic:orders.placed"
    assert render_target("topic:{arg0}", [""]) == "topic:*"
    assert render_target("topic:{arg1}", ["a"]) == "topic:*"
    assert sql_kind("SELECT * FROM orders WHERE id = 1") == ("R", "orders")
    assert sql_kind("insert into audit(id) values (1)") == ("W", "audit")
    assert sql_kind("UPDATE wallets SET balance = 0") == ("W", "wallets")
    assert sql_kind("VACUUM")[0] == "?"


# ------------------------------------------------------------------ fixed point


def test_callee_params_and_self_are_remapped_to_the_caller(tmp_path: Path) -> None:
    m = _model(tmp_path, {"shop/cart.py": """
        class Cart:
            def __init__(self) -> None:
                self.items: list[str] = []

            def add(self, item: str) -> None:
                self.items.append(item)


        class Checkout:
            def __init__(self, cart: Cart) -> None:
                self.cart: Cart = cart

            def buy(self, item: str) -> None:
                self.cart.add(item)

            def fill(self, other: Cart) -> None:
                other.add("x")

            def fresh(self) -> Cart:
                c = Cart()
                c.add("y")
                return c
    """})
    assert _sig(m, "shop.Cart.add") == {("M", "shop.Cart.items")}
    # `self` of the callee is the caller's `self.cart`; the lane is by type.
    assert _sig(m, "shop.Checkout.buy") == {("M", "shop.Cart.items")}
    assert _sig(m, "shop.Checkout.fill") == {("M", "shop.Cart.items")}
    # Effects on an object the caller just built are construction.
    assert _sig(m, "shop.Checkout.fresh") == set()


def test_mutual_recursion_reaches_a_fixed_point(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/rec.py": """
        import time


        def ping(n: int) -> float:
            if n <= 0:
                return time.time()
            return pong(n - 1)


        def pong(n: int) -> float:
            print(n)
            return ping(n - 1)
    """})
    both = {("N", "ambient"), ("W", "stdout")}
    assert _sig(m, "app.rec.ping") == both
    assert _sig(m, "app.rec.pong") == both


def test_abstract_dispatch_takes_every_override(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/ports.py": """
        from abc import ABC, abstractmethod
        import requests


        class Sink(ABC):
            @abstractmethod
            def put(self, v: str) -> None: ...


        class HttpSink(Sink):
            def put(self, v: str) -> None:
                requests.post("https://x", data=v)


        class StdoutSink(Sink):
            def put(self, v: str) -> None:
                print(v)


        class Service:
            def __init__(self, sink: Sink) -> None:
                self.sink: Sink = sink

            def run(self) -> None:
                self.sink.put("v")
    """})
    assert _sig(m, "app.Service.run") == {("W", "http"), ("W", "stdout")}


def test_evidence_chain_names_the_path(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/a.py": """
        def inner() -> None:
            print("x")


        def outer() -> None:
            inner()
    """})
    [(_k, _lane, ev)] = m.effects_of("app.a.outer")
    chain = ev.chain()
    assert "inner" in chain and "print" in chain


# ------------------------------------------------------------------ unknowns


def test_unknown_calls_are_never_pure_and_not_violations_by_default(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/u.py": """
        def run(fn) -> None:
            fn()
    """})
    kinds = {k.kind for k, _l, _e in m.effects_of("app.u.run")}
    assert kinds == {"?"}
    assert m.signature_text("app.u.run") != "(pure)"
    assert any(u.function == "app.u.run" for u in m.unresolved)


# ------------------------------------------------------------------ python walker corners


def test_module_logger_is_typed_through_returns(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/svc.py": """
        import logging

        log = logging.getLogger(__name__)


        def go() -> None:
            log.info("x")
    """})
    assert _sig(m, "app.svc.go") == {("W", "log")}


def test_project_rule_replaces_a_project_stub(tmp_path: Path) -> None:
    m = _model(
        tmp_path,
        {"app/bus.py": """
            class Bus:
                def publish(self, topic: str, body: dict) -> None: ...


            def place(bus: Bus) -> None:
                bus.publish("orders.placed", {})
        """},
        effects_yaml="""
            python:
              app.Bus.publish:
                effects: [E]
                lane: "topic:{arg0}"
        """,
    )
    assert _sig(m, "app.bus.place") == {("E", "topic:orders.placed")}


def test_who_writes_lists_writers_of_a_lane(tmp_path: Path) -> None:
    m = _model(tmp_path, {"app/r.py": """
        class Receipt:
            def __init__(self) -> None:
                self.total: float = 0.0


        class Till:
            def close(self, r: Receipt) -> None:
                r.total = 0.0
    """})
    writers = {fn for fn, _lane, _ev in m.who_writes("app.Receipt.total")}
    assert "app.Till.close" in writers


# ------------------------------------------------------------------ c# walker corners


def test_csharp_static_property_and_target_typed_new(tmp_path: Path) -> None:
    m = _model(
        tmp_path,
        {"Shop/A.cs": """
            using System;
            namespace Shop;
            public class Receipt { public Receipt(decimal t) { } }
            public class A
            {
                public DateTime When() { return DateTime.UtcNow; }
                public Receipt Make() { Receipt r = new(1m); return r; }
            }
        """},
        language="csharp",
    )
    assert _sig(m, "Shop.A.When") == {("N", "ambient")}
    built = m.summaries["Shop.A.Make"].facts.constructions
    assert [c.type_qn for c in built] == ["Shop.Receipt"]


def test_csharp_object_initializer_does_not_write_own_members(tmp_path: Path) -> None:
    m = _model(
        tmp_path,
        {"Sim/BuffIndex.cs": """
            using System.Collections.Generic;
            namespace Sim;
            public class Inner { public int SoftBudget; }
            public class Event { public int SoftBudget; public int Other; public Inner Inner; }
            public class BuffIndex
            {
                public const int SoftBudget = 8;
                private int _n;
                private string _key;
                public Event Make() { return new Event { SoftBudget = SoftBudget }; }
                public Event Short() { Event e = new() { SoftBudget = 1 }; return e; }
                public Event Nested() { return new Event { Inner = { SoftBudget = 2 } }; }
                public object Keyed() { return new Dictionary<string, int> { [_key] = _n }; }
                public Event Value() { return new Event { SoftBudget = _n++ }; }
                public int[] Array() { return new int[] { _n = 3 }; }
            }
        """},
        language="csharp",
    )
    assert m.who_writes("*SoftBudget*") == []
    reads = {r.target for r in m.summaries["Sim.BuffIndex.Keyed"].facts.reads}
    assert reads == {"_key", "_n"}
    # A write in a value, or in an array initializer, is a write of this object.
    writers = {qn for qn, _lane, _ev in m.who_writes("*_n")}
    assert writers == {"Sim.BuffIndex.Value", "Sim.BuffIndex.Array"}


def test_csharp_interface_dispatch(tmp_path: Path) -> None:
    m = _model(
        tmp_path,
        {"Shop/S.cs": """
            using System.IO;
            namespace Shop;
            public interface IStore { void Save(string s); }
            public class FileStore : IStore
            {
                public void Save(string s) { File.WriteAllText("x", s); }
            }
            public class Svc
            {
                private readonly IStore _store;
                public Svc(IStore store) { _store = store; }
                public void Run() { _store.Save("v"); }
            }
        """},
        language="csharp",
    )
    assert _sig(m, "Shop.Svc.Run") == {("W", "files")}


# ------------------------------------------------------------------ cache


def test_cache_round_trip_gives_the_same_summaries(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "1")
    src = _write(tmp_path / "src", {"app/a.py": """
        import time


        def f() -> float:
            return time.time()
    """})
    cfg = tmp_path / ".cdec"
    cfg.mkdir()
    first = build_behaviour(src, "python", None, cfg)
    assert (tmp_path / ".cdec" / "cache" / "behaviour").is_dir()
    second = build_behaviour(src, "python", None, cfg)
    assert second.signature("app.a.f") == first.signature("app.a.f") == {"ambient": ["N"]}


# ------------------------------------------------------------------ tag-conformance option


def test_tag_conformance_rejects_an_unknown_analysis() -> None:
    from code_constraints.lint.config import build_rule

    assert build_rule({"id": "t", "type": "tag-conformance", "analysis": "effects"}) is not None
    with pytest.raises(Exception, match="analysis"):
        build_rule({"id": "t", "type": "tag-conformance", "analysis": "magic"})
