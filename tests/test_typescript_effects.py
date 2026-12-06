"""The TypeScript effects walker and its spine binding (spec 11).

The spec 11.2 example and its fix are pinned by the case folder
`tests/cases/effects/forbidden-hazards/typescript/wallet`. These tests cover
what that case does not: imports, arrow-field methods, class-hierarchy
dispatch, value types, closures, `Promise.all` joins, `.catch` handlers,
async generators and `for await`."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour
from code_constraints.effects.effects_file import sql_kind
from code_constraints.effects.esd import build_esd, validate
from code_constraints.effects.resolve import TypeEnv
from code_constraints.typescript.effects import index_sources

FILES = {
    "app/domain/cart.ts": """
        export class Item { constructor(public name: string, public price: number) {} }

        export class Cart {
          items: Item[] = [];
          total = 0;
          private index = new Map<string, Item>();

          add(item: Item): void {
            this.items.push(item);
            this.total += item.price;
            this.index.set(item.name, item);
          }

          count(): number { return this.items.length; }

          private tags = new Map<string, string[]>();
          tag(name: string, t: string): void {
            this.tags.get(name)!.push(t);
          }

          scratch(): string | undefined {
            const m = new Map<string, { list: string[] }>();
            m.get("a")!.list.push("b");
            const at = { kids: new Map<string, number>() };
            at.kids.set("x", 1);
            return "a.b".split(".").pop();
          }

          clear = (): void => {
            this.items = [];
            this.total = 0;
          };
        }
    """,
    "app/domain/util.ts": """
        let counter = 0;
        export function nextId(): number { counter++; return counter; }
        export const double = (x: number): number => x * 2;
        export default function stamp(): number { return Date.now(); }
    """,
    "app/svc/repo.ts": """
        import { Pool } from "pg";
        export abstract class Repo {
          abstract save(id: string): Promise<void>;
        }
        export class SqlRepo extends Repo {
          constructor(private db: Pool) { super(); }
          async save(id: string): Promise<void> {
            await this.db.query("INSERT INTO items (id) VALUES ($1)", [id]);
          }
        }
    """,
    "app/svc/service.ts": """
        import { Cart, Item } from "../domain/cart";
        import * as util from "../domain/util.js";
        import stamp, { double as dbl } from "../domain/util";
        import { Repo } from "./repo";

        export class Service {
          private log: string[] = [];
          lastCart?: Cart;
          constructor(private readonly cart: Cart, private repo: Repo) {}

          async checkout(ids: string[]): Promise<number> {
            const a = this.repo.save(ids[0]);
            const b = this.repo.save(ids[1]);
            await Promise.all([a, b, this.repo.save("x")]);
            this.cart.add(new Item("x", dbl(2)));
            util.nextId();
            console.log("done", stamp());
            this.repo.save("late").catch((e) => this.log.push(String(e)));
            setTimeout(() => this.cart.clear(), 10);
            return this.cart.total;
          }

          async fire(): Promise<void> {
            const pending = this.repo.save("y");
            this.repo.save("z").then(() => this.cart.clear());
          }

          async passThrough(): Promise<void> {
            return this.repo.save("w");
          }

          async *stream(ids: string[]): AsyncGenerator<string> {
            for await (const id of this.source(ids)) {
              yield id;
            }
          }

          async *source(ids: string[]): AsyncGenerator<string> { for (const i of ids) yield i; }

          keep(other: Cart): () => number {
            this.lastCart = other;
            return () => this.cart.count();
          }
        }
    """,
}


@pytest.fixture(scope="module")
def src(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("ts") / "src"
    for rel, text in FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    (root / "node_modules" / "pg").mkdir(parents=True)
    (root / "node_modules" / "pg" / "index.ts").write_text("export class Pool {}\n")
    return root


@pytest.fixture(scope="module")
def model(src: Path):
    return build_behaviour(src, "typescript", use_cache=False)


def _direct(model, qn: str) -> set[tuple[str, str, str]]:
    return {(d.kind, d.lane, d.target) for d in model.facts(qn).direct}


def _targets(model, qn: str) -> list[list[str]]:
    return [c.targets for c in model.facts(qn).calls]


def _steps(doc: dict) -> list[tuple[str, str]]:
    return [(s["kind"], s["label"]) for s in doc["steps"]]


def _hazards(doc: dict) -> set[str]:
    return {h["kind"] for h in doc["hazards"]}


# ---------------------------------------------------------------- the walker


def test_typescript_has_an_effects_walker() -> None:
    assert "typescript" in EFFECT_LANGUAGES


def test_functions_are_named_after_the_class_model(model) -> None:
    fns = set(model.functions())
    assert {
        "app.domain.Cart.add", "app.domain.Cart.clear", "app.domain.Item.constructor",
        "app.domain.util.nextId", "app.domain.util.double", "app.domain.util.stamp",
        "app.svc.SqlRepo.save", "app.svc.Service.checkout",
    } <= fns
    assert not any("node_modules" in f or f.startswith("pg") for f in fns)


def test_receiver_types_from_parameter_properties_reach_library_packs(model) -> None:
    assert _direct(model, "app.svc.SqlRepo.save") == {("W", "db", "items")}
    ctor = model.facts("app.svc.SqlRepo.constructor")
    assert ("M", "self", "db") in {(d.kind, d.lane, d.target) for d in ctor.direct}


def test_imports_resolve_named_aliased_default_and_namespace(model) -> None:
    targets = _targets(model, "app.svc.Service.checkout")
    assert ["app.domain.util.double"] in targets  # `{ double as dbl }`
    assert ["app.domain.util.stamp"] in targets  # default import
    assert ["app.domain.util.nextId"] in targets  # `* as util`, with a `.js` specifier


def test_module_globals_and_ambient_reads(model) -> None:
    assert ("M", "global:app.domain.util.counter", "") in _direct(model, "app.domain.util.nextId")
    assert ("N", "ambient", "") in _direct(model, "app.domain.util.stamp")


def test_arrow_field_is_a_method(model) -> None:
    assert {("M", "self", "items"), ("M", "self", "total")} <= _direct(model, "app.domain.Cart.clear")
    assert model.env.defines("app.domain.Cart", "clear")
    assert not model.env.defines("app.domain.Cart", "total")


def test_abstract_receiver_dispatches_to_implementations(model) -> None:
    assert ["app.svc.SqlRepo.save"] in _targets(model, "app.svc.Service.checkout")
    effects = {(k.kind, k.lane) for k, _lane, _ev in model.effects_of("app.svc.Service.checkout")}
    assert ("W", "db") in effects


def test_collection_mutation_and_retention(model) -> None:
    add = model.facts("app.domain.Cart.add")
    assert {("M", "self", "items"), ("M", "self", "index")} <= _direct(model, "app.domain.Cart.add")
    assert add.retains == {"item"}


def test_mutating_a_looked_up_element_mutates_the_collection(model) -> None:
    assert _direct(model, "app.domain.Cart.tag") == {("M", "self", "tags[]")}


def test_mutating_values_the_function_built_is_local(model) -> None:
    assert _direct(model, "app.domain.Cart.scratch") == set()


def test_value_types_are_copies_not_escapes(model) -> None:
    assert model.facts("app.domain.Item.constructor").retains == set()
    assert model.facts("app.domain.Cart.count").escapes == []


def test_closures_using_this_capture_the_owner(model) -> None:
    kinds = {(e.kind, e.what) for e in model.facts("app.svc.Service.keep").escapes}
    assert ("captured", "self") in kinds
    assert ("retained", "param:other") in kinds


def test_library_rules_for_console_and_timers(model) -> None:
    direct = _direct(model, "app.svc.Service.checkout")
    assert ("W", "stdout", "") in direct
    assert ("E", "scheduler", "") in direct


def test_index_resolves_relative_specifiers(src: Path, model) -> None:
    idx = index_sources(src, TypeEnv.build(model.env.project))
    service = idx.by_rel["app/svc/service.ts"]
    assert service.imports["util"].module == "app.domain.util"
    assert service.imports["Repo"].module == "app.svc.repo"
    assert "app.svc.Service.checkout" in idx.async_fns
    assert "app.svc.Service.stream" not in idx.async_fns  # an AsyncGenerator, not a promise


# ---------------------------------------------------------------- the spine


def test_promise_all_joins_every_pending_window(model) -> None:
    doc = build_esd(model, "app.svc.Service.checkout")
    steps = _steps(doc)
    assert steps[1:5] == [("async_call", "save()"), ("async_call", "save()"),
                          ("async_call", "save()"), ("await", "all()")]
    join = doc["steps"][4]
    pending = [w for w in doc["windows"] if w["kind"] == "pending"]
    joined = [w for w in pending if w.get("to") == join["id"]]
    assert len(joined) == 3
    assert sum(1 for m in join["messages"] if m["kind"] == "resolve") == 3
    assert join["resumeCondition"] == "settles (microtask)"


def test_a_catch_handler_observes_the_future(model) -> None:
    doc = build_esd(model, "app.svc.Service.checkout")
    late = [w for w in doc["windows"] if w["kind"] == "pending" and not w.get("to")]
    assert len(late) == 1 and late[0]["observedBy"] == "catch"
    assert "unobserved_future" not in _hazards(doc)


def test_unawaited_promises_are_unobserved_futures(model) -> None:
    doc = build_esd(model, "app.svc.Service.fire")
    assert _steps(doc)[1:] == [("async_call", "save()"), ("async_call", "save()")]
    unobserved = [h for h in doc["hazards"] if h["kind"] == "unobserved_future"]
    assert len(unobserved) == 2  # a bound but never-awaited future, and `.then` without a handler


def test_a_returned_promise_is_observed_by_the_caller(model) -> None:
    doc = build_esd(model, "app.svc.Service.passThrough")
    assert [k for k, _l in _steps(doc)] == ["entry", "call", "return"]
    assert not [w for w in doc["windows"] if w["kind"] == "pending"]


def test_for_await_and_yield_suspend(model) -> None:
    doc = build_esd(model, "app.svc.Service.stream")
    kinds = [k for k, _l in _steps(doc)]
    assert kinds == ["entry", "call", "await", "yield"]
    loop = next(r for r in doc["regions"] if r["kind"] == "loop")
    assert loop["suspendsEachIteration"] is True
    yield_step = doc["steps"][3]
    assert yield_step["resumeCondition"] == "next(v)"
    assert "for await consumer" in {lane["id"] for lane in doc["lanes"]}
    assert not doc["hazards"]


@pytest.mark.parametrize("qn", [
    "app.svc.Service.checkout", "app.svc.Service.fire", "app.svc.Service.stream",
    "app.svc.Service.keep", "app.domain.Cart.clear", "app.domain.util.nextId",
    "app.svc.SqlRepo.save",
])
def test_documents_satisfy_the_spec_invariants(model, qn: str) -> None:
    assert validate(build_esd(model, qn)) == []


# ---------------------------------------------------------------- SQL


@pytest.mark.parametrize(("sql", "expected"), [
    ("SELECT balance FROM wallets WHERE id = $1", ("R", "wallets")),
    ("WITH t AS (SELECT * FROM wallets) SELECT * FROM t", ("R", "wallets")),
    ("WITH d AS (UPDATE wallets SET balance = 0 RETURNING id) INSERT INTO outbox SELECT id FROM d",
     ("W", "wallets")),
    ("WITH d AS (DELETE FROM sessions RETURNING id) SELECT count(*) FROM d", ("W", "sessions")),
    ("WITH n AS (INSERT INTO audit (x) VALUES (1)) SELECT 1", ("W", "audit")),
])
def test_data_modifying_ctes_are_writes(sql: str, expected: tuple[str, str]) -> None:
    assert sql_kind(sql) == expected
