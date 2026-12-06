# `@no_instantiation` under effect inference — the real type, not the spelling (Python)

## What this proves

With `analysis: effects`, `@no_instantiation(allow=[...])` is checked against **resolved** constructions:

- A call under an import alias is reported under the class's own name. `Slip(total)` becomes `aliased->Receipt`. The heuristic sibling, [`../heuristic/`](../heuristic/README.md), reports it as `aliased->Slip`.
- An entry in `allow` matches the real type.
- A call to a plain function is never mistaken for a construction.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`no-instantiation`](../../../../../../docs/RULES_CATALOGUE.md#no-instantiation)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/orders/models.py` | `Receipt` and `AuditEntry` |
| `inputs/src/orders/checkout.py` | the tagged orchestrator and a module function |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `CheckoutService.checkout` | `AuditEntry(...)` is in `allow`, and `make_label(...)` is a function. Silent |
| `CheckoutService.quick_receipt` | `Receipt(total)`. Reported |
| `CheckoutService.aliased` | `Slip(total)`, which resolves to `Receipt`. Reported under `Receipt` |

## Expected output

`outputs/findings.json`:

```json
[
  {"detail": "aliased->Receipt",       "element": "orders.CheckoutService", "rule": "no-instantiation"},
  {"detail": "quick_receipt->Receipt", "element": "orders.CheckoutService", "rule": "no-instantiation"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. A construction is a call that resolves to a class. Calls to functions and methods are not constructions.
2. `@no_instantiation` on a class fails for each construction in its methods whose type is not in `allow`. Both the short name and the qualified name are tried against `allow`.
3. The detail is `method->Type`, where `Type` is the resolved class's short name.

| Call | Resolves to | In `allow`? | Row |
| --- | --- | --- | --- |
| `AuditEntry("checkout")` | `orders.AuditEntry` | yes | — |
| `make_label(...)` | the function `orders.checkout.make_label` | — | — |
| `print(label)` | a builtin function | — | — |
| `Receipt(total)` | `orders.Receipt` | no | `quick_receipt->Receipt` |
| `Slip(total)` | `orders.Receipt` | no | `aliased->Receipt` |

## Why this proves the code is correct

- **It pins:** alias resolution, `allow` matching on the resolved type, and functions not counting as constructions.
- **It would catch:** a regression that let `allow` match an alias instead of the type, or one that treated module functions as classes.
- **It does not cover:** construction through a class held in a variable. That is unresolved.

## How to run and debug

```bash
make test-case CASE=enforce/no-instantiation/python/effects
```

**Start here:** `code_constraints/effects/conformance.py::_constructions`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
