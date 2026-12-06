# `@factory` under effect inference — constructions are resolved, not spelled (Python)

## What this proves

With `analysis: effects`, `@factory(creates=[...])` is checked against **resolved** constructions. A call counts when it resolves to the class, whatever name it is written under. The heuristic sibling, [`../heuristic/`](../heuristic/README.md), matches the spelling at the call site, so a construction under an import alias (`Slip(total)`) slips past it.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`factory`](../../../../../../docs/RULES_CATALOGUE.md#factory)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/orders/receipt.py` | the product type |
| `inputs/src/orders/factory.py` | `ReceiptFactory`, tagged `@factory(creates=["Receipt"])` |
| `inputs/src/orders/checkout.py` | a consumer with one sanctioned path and three shortcuts |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `ReceiptFactory.for_total` | construction inside the factory. Silent |
| `CheckoutService.checkout` | delegates to the factory. Silent |
| `CheckoutService.quick_receipt` | `Receipt(total)`. Both analyses report it |
| `CheckoutService.aliased` | `Slip(total)`, where `Slip` is `Receipt` imported under an alias. **Only effects analysis** |
| `CheckoutService.qualified` | `receipt.Receipt(total)` through the module. Both analyses report it |

## Expected output

`outputs/findings.json`. The detail is `method->Type`, as in the heuristic, so existing waivers keep matching.

```json
[
  {"detail": "aliased->Receipt",       "element": "orders.CheckoutService", "rule": "factory"},
  {"detail": "qualified->Receipt",     "element": "orders.CheckoutService", "rule": "factory"},
  {"detail": "quick_receipt->Receipt", "element": "orders.CheckoutService", "rule": "factory"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. The walker records a **construction** wherever a call resolves to a class. It resolves bare names through imports (including aliases), and `module.Name` through the module's own names.
2. `@factory(creates=[T])` fails for each construction of `T` outside the factory's own class.
3. The finding is attributed to the constructing class, with detail `method->T`, where `T` is the class's short name.

| Call | Resolves to | Inside the factory? | Row |
| --- | --- | --- | --- |
| `Receipt(total)` in `for_total` | `orders.Receipt` | yes | — |
| `self.receipts.for_total(total)` | a method, not a class | — | — |
| `Receipt(total)` in `quick_receipt` | `orders.Receipt` | no | `quick_receipt->Receipt` |
| `Slip(total)` | `orders.Receipt`, through the alias | no | `aliased->Receipt` |
| `receipt.Receipt(total)` | `orders.Receipt`, through the module | no | `qualified->Receipt` |

## Why this proves the code is correct

- **It pins:** alias and module-qualified resolution, factory-internal exemption, and a detail format unchanged from the heuristic.
- **It would catch:** a regression in import-alias resolution (losing `aliased`), and a detail-format change that would orphan waivers.
- **It does not cover:** construction through `type(x)(...)` or a class held in a variable. Those are unresolved, and unresolved is never a violation.

## How to run and debug

```bash
make test-case CASE=enforce/factory/python/effects
make debug-case CASE=enforce/factory/python/effects
```

**Start here:** `code_constraints/effects/conformance.py::_constructions`, then `python/effects.py::_FunctionWalker.call`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
