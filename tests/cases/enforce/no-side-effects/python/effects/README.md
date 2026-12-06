# `@no_side_effects` under effect inference — checked at last (Python)

## What this proves

Under the heuristic, `@no_side_effects` is recorded and frozen against removal, but nothing examines the body. With `analysis: effects` the tag is checked against each function's **transitive** effect summary, and means:

> no R, W, E or N, and no M except on objects the function built itself.

This case covers each kind of failure, including a database write that arrives through an abstract port. It also covers the two ways to stay silent: mutate only local objects, or name the lane in `allow`.

There is no heuristic sibling: the heuristic has nothing to report for this tag.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`no-side-effects`](../../../../../../docs/RULES_CATALOGUE.md#no-side-effects)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/shop/store.py` | the abstract `QuoteStore` port and its SQLAlchemy adapter |
| `inputs/src/shop/pricing.py` | the tagged domain service |

No `effects.yaml` is needed. The `python-stdlib` and `sqlalchemy` starter packs supply the library facts:

- `Session.add` and `Session.commit` are **W** on `db`;
- `time.time` is **N**;
- `list.sort` mutates its receiver;
- `Logger.info` is **W** on `log`.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Pricing.quote` | fills a list it just built. M on a fresh object is dropped: silent |
| `Pricing.quote_and_keep` | `self.store` is typed `QuoteStore`, which is abstract. Dispatch (CHA) reaches `SqlQuoteStore.save`, which commits. **W on `db`** |
| `Pricing.stamped` | `time.time()`. **N** |
| `Pricing.normalise` | `prices.sort()` changes the caller's list. **M on `param:prices`** |
| `Pricing.explained` | logs, and `allow=["log"]` permits it. Silent |
| `SqlQuoteStore.save` | untagged, so no finding of its own. It is the evidence for `quote_and_keep` |

## Expected output

`outputs/findings.json`. The detail is `function:kind:lane`.

```json
[
  {"detail": "normalise:M:param:prices", "element": "shop.Pricing", "rule": "no-side-effects"},
  {"detail": "quote_and_keep:W:db",      "element": "shop.Pricing", "rule": "no-side-effects"},
  {"detail": "stamped:N:ambient",        "element": "shop.Pricing", "rule": "no-side-effects"}
]
```

The message carries the evidence chain. For `quote_and_keep` it reads `SqlQuoteStore.save (line 28) -> self.session.commit() (shop/store.py:21)`, which is how a reviewer sees why a function with no database import is reported for writing the database.

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. Direct effects come from library rules and from assignments and mutating calls.
2. A call takes on the callee's summary. The callee's `self` becomes the caller's receiver, and its parameters become the caller's arguments. A call on an abstract type takes every override (CHA).
3. Effects on a **fresh** root are dropped, because they are construction. Constructor self-effects are dropped too.
4. `@no_side_effects` fails once per `(kind, lane)` in the summary that `allow` does not match. Unknown calls (`?`) are not failures for this tag. For `@pure` they are.

| Function | Summary (after rules 1–3) | After `allow` | Rows |
| --- | --- | --- | --- |
| `quote` | M on `taxed`, which is fresh and dropped. Nothing remains | — | — |
| `quote_and_keep` | `quote`: nothing. `store.save` reaches `SqlQuoteStore.save`, where `session.add` and `session.commit` are both W on `db` (pack) | — | `quote_and_keep:W:db` |
| `stamped` | N from `time.time` | — | `stamped:N:ambient` |
| `normalise` | M on parameter `prices` | — | `normalise:M:param:prices` |
| `explained` | W on `log` | `log` is allowed | — |

**Why `quote_and_keep` has one row, not two.** Rows are per `(kind, lane)`, not per call site. Both calls are W on `db`, so there is one finding, and the message cites one piece of evidence.

## Why this proves the code is correct

- **It pins:** transitive effects through abstract dispatch; fresh-object exemption; parameter mutation; N; and `allow`.
- **It would catch:** losing CHA (no `db` row), treating local lists as side effects (a `quote` row), or ignoring `allow` (an `explained` row).
- **It does not cover:** effects behind calls the walker cannot resolve. Those are `?` and silent here, by design. `forbidden-effects` with `unknown: true` or `@pure` turns them into failures.

## How to run and debug

```bash
make test-case CASE=enforce/no-side-effects/python/effects
cdec esd shop.Pricing.quote_and_keep   # the diagram the message points to
```

**Start here:** `code_constraints/effects/conformance.py::_side_effects`. For the fixed point, see `effects/summary.py::_propagate`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
