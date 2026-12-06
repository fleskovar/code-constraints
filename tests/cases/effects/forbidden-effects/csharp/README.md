# `forbidden-effects` — a layer must not do I/O, however it is reached (C#)

## What this proves

This is the C# twin of [`../python/`](../python/README.md). The domain namespace must not read or write resources, emit messages, or read the clock, whether directly or through a collaborator. Namespaces play the part of packages: `Shop.Domain.**` selects every method of every class in `Shop.Domain`.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-effects`](../../../../../docs/RULES_CATALOGUE.md#forbidden-effects)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: csharp` |
| `inputs/rules.yaml` | one `forbidden-effects` rule over `Shop.Domain.**` |
| `inputs/src/Shop/Infra.cs` | `PriceArchive`, which uses `System.IO.File` |
| `inputs/src/Shop/Domain.cs` | the domain service |

The `dotnet-bcl` pack supplies:

- `File.Read*` is **R** on `files`;
- `File.Write*` is **W** on `files`;
- `DateTime.UtcNow` is **N**.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Pricing(...)` constructor | stores its collaborator. Silent |
| `Discount` | arithmetic only. Silent |
| `Current` | `_archive.Load(sku)` reaches `File.ReadAllText`. **R on `files`** |
| `IsSale` | `DateTime.UtcNow`, a static property, inside a longer member chain. **N** |
| `Reprice` | `_archive.Store(...)` reaches `File.WriteAllText`. **W on `files`** |
| `PriceArchive.*` | outside the selector. Evidence only |

## Expected output

`outputs/effects.json`:

```json
[
  {"detail": "R:files",   "element": "Shop.Domain.Pricing.Current", "rule": "domain-is-pure"},
  {"detail": "N:ambient", "element": "Shop.Domain.Pricing.IsSale",  "rule": "domain-is-pure"},
  {"detail": "W:files",   "element": "Shop.Domain.Pricing.Reprice", "rule": "domain-is-pure"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

| Method | Summary | Fails |
| --- | --- | --- |
| `Pricing(...)` | M on own fields, which constructors drop | — |
| `Discount` | none | — |
| `Current` | R `files` via `PriceArchive.Load`. `decimal.Parse` is pure | R `files` |
| `IsSale` | N from `DateTime.UtcNow` | N `ambient` |
| `Reprice` | W `files` via `PriceArchive.Store` | W `files` |

## Why this proves the code is correct

- **It pins:** field-typed collaborators, static property effects, and namespace globs.
- **It would catch:** a regression in implicit-`this` field typing (no `Current` or `Reprice` rows), or in property-read rules (no `IsSale` row).
- **It does not cover:** contexts and `unknown: true`. The Python twin covers both.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-effects/csharp
```

**Start here:** `code_constraints/lint/rules/forbidden_effects.py::ForbiddenEffects.check`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
