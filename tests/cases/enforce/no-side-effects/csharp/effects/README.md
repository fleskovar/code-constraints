# `[NoSideEffects]` under effect inference — checked at last (C#)

## What this proves

This is the C# twin of [`../../python/effects/`](../../python/effects/README.md). `[NoSideEffects]` means "no R, W, E or N, and no M except on objects the method built". It is checked against each method's transitive summary. The case covers each of these:

- a database write behind an interface;
- a clock read through a static **property**;
- a parameter mutated in place;
- a local list that is mutated freely.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`no-side-effects`](../../../../../../docs/RULES_CATALOGUE.md#no-side-effects)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/Shop/QuoteStore.cs` | the `IQuoteStore` port and its EF Core adapter |
| `inputs/src/Shop/Pricing.cs` | the tagged domain service |

The `dotnet-bcl` and `efcore` starter packs supply:

- `DbContext.SaveChanges` is **W** on `db`;
- `DateTime.UtcNow` is **N**;
- `List<T>.Add` and `List<T>.Sort` mutate their receiver.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Quote` | fills `taxed`, a fresh local. Silent |
| `QuoteAndKeep` | `_store` is `IQuoteStore`. Dispatch reaches `SqlQuoteStore.Save`, which calls `SaveChanges`. **W on `db`** |
| `Stamped` | `DateTime.UtcNow` is a property read, not a call. **N** |
| `Normalise` | `prices.Sort()`. **M on `param:prices`** |

## Expected output

`outputs/findings.json`:

```json
[
  {"detail": "Normalise:M:param:prices", "element": "Shop.Pricing", "rule": "no-side-effects"},
  {"detail": "QuoteAndKeep:W:db",        "element": "Shop.Pricing", "rule": "no-side-effects"},
  {"detail": "Stamped:N:ambient",        "element": "Shop.Pricing", "rule": "no-side-effects"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

| Method | Summary | Rows |
| --- | --- | --- |
| `Quote` | M on `taxed`, which is fresh and dropped. `Sum` is pure (LINQ) | — |
| `QuoteAndKeep` | `Quote` gives nothing. `_store.Save` reaches the only implementation, `SqlQuoteStore.Save`, which is W on `db` | `QuoteAndKeep:W:db` |
| `Stamped` | N from `DateTime.UtcNow` | `Stamped:N:ambient` |
| `Normalise` | M on parameter `prices` | `Normalise:M:param:prices` |

## Why this proves the code is correct

- **It pins:** interface dispatch, static-property library rules, the fresh-local exemption, and parameter mutation.
- **It would catch:** losing CHA through interfaces, ignoring property reads (no `Stamped` row), or flagging the local list.
- **It does not cover:** `async` methods and `await`. These follow the same summary rules.

## How to run and debug

```bash
make test-case CASE=enforce/no-side-effects/csharp/effects
```

**Start here:** `code_constraints/effects/conformance.py::_side_effects`. For property reads, see `csharp/effects.py::_Walker.static_property`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
