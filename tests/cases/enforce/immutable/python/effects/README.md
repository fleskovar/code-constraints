# `@immutable` under effect inference — no mutation after construction, by anyone (Python)

## What this proves

With `tag-conformance` set to `analysis: effects`, `@immutable` is checked against the **inferred effects** of every function in the program, not against assignment statements in the tagged class. Two holes in the heuristic close: mutating the *contents* of a field (`self.lines.append(...)`), and a *different class* writing the fields. The heuristic sibling, [`../heuristic/`](../heuristic/README.md), stays as it was. On this source the heuristic reports only the two rebinding rows; this case reports five.

**Engine:** B — conformance — the `tag-conformance` rule with `analysis: effects`  
**Constraint:** [`immutable`](../../../../../../docs/RULES_CATALOGUE.md#immutable)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce` (reads `analysis:` from `case.yaml`)

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/orders/receipt.py` | the tagged class |
| `inputs/src/orders/till.py` | an untagged class that holds and changes receipts |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Receipt.__init__` | initialisation. The constructor's effects on `self` are dropped: silent |
| `Receipt.with_line` | the sanctioned "modification": a new instance over a new list. Silent |
| `Receipt.formatted` | reads only. Silent |
| `Receipt.apply_discount` | rebinds `total`. Both analyses report it, under the same detail |
| `Receipt.add_line` | mutates the list held by `lines`. **Only effects analysis sees this.** |
| `Receipt._reset` / `Receipt.void` | a mutation reached through a helper. Reported once, at the direct site |
| `Till.close` | writes `total` and clears `lines` on a receipt it was handed. **Only effects analysis sees this.** |
| `Till.open` | writes to a receipt it has just built. Effects on a fresh object are construction: silent |
| `Till.last` | `Till` assigns its own field. `Till` is not tagged: silent |

## Expected output

`outputs/findings.json`. Rows are sorted by `(rule, element, detail)`. The detail is `method.field` for the class's own methods, as in the heuristic, so a waiver granted under the heuristic still matches. For a writer in another class it is `writer_qualified_name.field`.

```json
[
  {"detail": "_reset.total",            "element": "orders.Receipt", "rule": "immutable"},
  {"detail": "add_line.lines",          "element": "orders.Receipt", "rule": "immutable"},
  {"detail": "apply_discount.total",    "element": "orders.Receipt", "rule": "immutable"},
  {"detail": "orders.Till.close.lines", "element": "orders.Receipt", "rule": "immutable"},
  {"detail": "orders.Till.close.total", "element": "orders.Receipt", "rule": "immutable"}
]
```

## Baseline provenance

**Computed by hand** from the rules below, then checked against the engine.

## Walkthrough

### The rules, stated once

1. Every function gets direct effects. An assignment `x.f = …` and a mutating call `x.f.append(…)` are both **M** (mutate) on the place they change.
2. A place is named by its **canonical lane** `Type.field`. `Type` is the declared type of the root: `self` in `Receipt` methods, and the `receipt: Receipt` parameter in `Till.close`.
3. `@immutable` on `C` fails for each **direct** M effect whose lane is `C.field`, in any function, except:
   - constructors of `C`;
   - writes to an object the function just built (a *fresh* root).
4. The detail is `method.field` when the writer is a method of `C`, and `writer_qn.field` otherwise. Only direct sites count: `void` reaches `_reset`'s mutation transitively, and the finding sits at `_reset` alone, so one mutation is one finding.

### Applying them

| Function | Direct M effects (lane) | Exempt? | Row |
| --- | --- | --- | --- |
| `Receipt.__init__` | `Receipt.total`, `Receipt.lines` | constructor (3) | — |
| `Receipt.with_line` | none — `[*self.lines, line]` builds a new list | — | — |
| `Receipt.formatted` | none | — | — |
| `Receipt.apply_discount` | `Receipt.total` | no | `apply_discount.total` |
| `Receipt.add_line` | `Receipt.lines` (`append` mutates) | no | `add_line.lines` |
| `Receipt._reset` | `Receipt.total` | no | `_reset.total` |
| `Receipt.void` | none direct; `_reset`'s arrives transitively | rule 4 | — |
| `Till.close` | `Receipt.total`, `Receipt.lines` (`clear` mutates) | no | `orders.Till.close.total`, `orders.Till.close.lines` |
| `Till.open` | M on `r`, a fresh `Receipt` | fresh root (3) | — |

`Till.close` also writes `Till.last`, which is lane `Till.last`. That is not a field of a tagged class.

## Why this proves the code is correct

- **It pins:** container mutation counts as mutation; foreign writers are found and named; constructors and fresh objects are exempt; and helper chains produce one finding at the site.
- **It would catch:** a regression that stopped resolving `receipt: Receipt` (losing the `Till` rows), one that let effects on fresh objects through (flagging `open`), or one that reported transitive effects (doubling `void`).
- **It does not cover:** aliasing through untyped locals the walker cannot type, or reflection (`setattr`). Those are unresolved, and an unknown is never reported as a violation by default.

## How to run and debug

```bash
make test-case CASE=enforce/immutable/python/effects
make debug-case CASE=enforce/immutable/python/effects
```

**Start here:** `code_constraints/effects/conformance.py::_immutable`. To see the raw facts, use `python/effects.py::_FunctionWalker.mutate_target`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
