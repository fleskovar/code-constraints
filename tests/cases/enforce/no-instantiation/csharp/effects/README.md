# `[NoInstantiation]` under effect inference — target-typed `new()` counts (C#)

## What this proves

With `analysis: effects`, `[NoInstantiation(Allow = ...)]` sees a target-typed `new(...)` and takes its type from the context. Here the context is a declaration in one method and an expression-bodied method's return type in another. `Allow` matches the resolved type. The heuristic sibling, [`../heuristic/`](../heuristic/README.md), cannot name the type of `new(total)`.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`no-instantiation`](../../../../../../docs/RULES_CATALOGUE.md#no-instantiation)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/Orders/Models.cs` | `Receipt` and `AuditEntry` |
| `inputs/src/Orders/CheckoutService.cs` | the tagged orchestrator |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Checkout` | `AuditEntry entry = new("checkout")`: target-typed, and in `Allow`. Silent |
| `QuickReceipt` | `new Receipt(total)`. Both analyses report it |
| `Implicit` | `=> new(total)`, typed by the return type `Receipt`. **Only effects analysis** |

## Expected output

`outputs/findings.json`:

```json
[
  {"detail": "Implicit->Receipt",     "element": "Orders.CheckoutService", "rule": "no-instantiation"},
  {"detail": "QuickReceipt->Receipt", "element": "Orders.CheckoutService", "rule": "no-instantiation"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. A construction is `new T(...)`, or `new(...)` with `T` taken from the declaration, the assignment target, or the method's return type.
2. `[NoInstantiation]` fails for each construction in the class whose `T` is not in `Allow`.
3. The detail is `Method->T`.

| Expression | `T` | In `Allow`? | Row |
| --- | --- | --- | --- |
| `new("checkout")` | `AuditEntry`, from the declaration | yes | — |
| `new Receipt(total)` | `Receipt` | no | `QuickReceipt->Receipt` |
| `=> new(total)` | `Receipt`, from the return type | no | `Implicit->Receipt` |

## Why this proves the code is correct

- **It pins:** both target-type sources, and `Allow` applied to inferred types.
- **It would catch:** a regression that dropped implicit constructions, or one that reported an allowed implicit one.
- **It does not cover:** reflection-based construction, which is unresolved.

## How to run and debug

```bash
make test-case CASE=enforce/no-instantiation/csharp/effects
```

**Start here:** `code_constraints/csharp/effects.py::_Walker._target_type`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
