# `[Factory]` under effect inference — target-typed `new()` counts (C#)

## What this proves

With `analysis: effects`, `[Factory(Creates = ...)]` is checked against resolved constructions. That includes C# 9 target-typed `new(...)`: the type is taken from the context the expression sits in. The heuristic sibling, [`../heuristic/`](../heuristic/README.md), reads the type from the syntax, and `new(total)` has none, so the shortcut in `TargetTyped` goes unseen there.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`factory`](../../../../../../docs/RULES_CATALOGUE.md#factory)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/Orders/Receipt.cs` | the product type |
| `inputs/src/Orders/ReceiptFactory.cs` | `[Factory(Creates = new[] { "Receipt" })]` |
| `inputs/src/Orders/CheckoutService.cs` | one sanctioned path and three shortcuts |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `ReceiptFactory.ForTotal` | construction inside the factory. Silent |
| `CheckoutService(...)` constructor | stores the factory it is given. Silent |
| `Checkout` | delegates to the factory. Silent |
| `QuickReceipt` | `new Receipt(total)`. Both analyses report it |
| `TargetTyped` | `Receipt r = new(total);`, where the type comes from the declaration. **Only effects analysis** |
| `Qualified` | `new Orders.Receipt(total)`. Both analyses report it |

## Expected output

`outputs/findings.json`:

```json
[
  {"detail": "Qualified->Receipt",    "element": "Orders.CheckoutService", "rule": "factory"},
  {"detail": "QuickReceipt->Receipt", "element": "Orders.CheckoutService", "rule": "factory"},
  {"detail": "TargetTyped->Receipt",  "element": "Orders.CheckoutService", "rule": "factory"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. A construction is `new T(...)`, or a target-typed `new(...)` whose `T` is one of:
   - the declared type of the variable, field or property it initialises;
   - the type of the place it is assigned to;
   - the enclosing method's return type, with `Task<…>` unwrapped.
2. `[Factory(Creates = [T])]` fails for each construction of `T` outside the factory class.
3. The detail is `Method->T`, where `T` is the short name.

| Expression | `T` | In the factory? | Row |
| --- | --- | --- | --- |
| `new Receipt(total)` in `ForTotal` | `Orders.Receipt` | yes | — |
| `new Receipt(total)` in `QuickReceipt` | `Orders.Receipt` | no | `QuickReceipt->Receipt` |
| `new(total)` in `TargetTyped` | `Receipt`, from `Receipt r` | no | `TargetTyped->Receipt` |
| `new Orders.Receipt(total)` | `Orders.Receipt` | no | `Qualified->Receipt` |

## Why this proves the code is correct

- **It pins:** target-typed construction, qualified names, factory-internal exemption, and the unchanged detail format.
- **It would catch:** losing the target-type lookup, or a qualified name that stopped resolving.
- **It does not cover:** `Activator.CreateInstance` and other reflection. Those are unresolved, and unresolved is never a violation.

## How to run and debug

```bash
make test-case CASE=enforce/factory/csharp/effects
```

**Start here:** `code_constraints/csharp/effects.py::_Walker.construct` and `_target_type`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
