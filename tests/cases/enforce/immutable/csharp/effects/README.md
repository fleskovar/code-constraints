# `[Immutable]` under effect inference — no mutation after construction, by anyone (C#)

## What this proves

This is the C# twin of [`../../python/effects/`](../../python/effects/README.md). With `analysis: effects`, `[Immutable]` is checked against the inferred effects of the whole program. Two cases are now caught:

- mutating a field's contents, as in `Lines.Add(...)`;
- another class writing the fields, as in `Till.Close`.

The heuristic sibling, [`../heuristic/`](../heuristic/README.md), is unchanged. On this source the heuristic reports only `ApplyDiscount.Total` and `Reset.Total`.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`  
**Constraint:** [`immutable`](../../../../../../docs/RULES_CATALOGUE.md#immutable)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/Orders/Receipt.cs` | the tagged class |
| `inputs/src/Orders/Till.cs` | an untagged class that holds and changes receipts |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Receipt(...)` constructor | initialisation: the constructor's self-effects are dropped. Silent |
| `WithLine` | copies the list into a fresh local, mutates the copy, and returns a new instance. Silent |
| `Formatted` | reads only. Silent |
| `ApplyDiscount` | rebinds `Total`. Both analyses report it |
| `AddLine` | `Lines.Add`, which mutates the held list. **Only effects analysis.** |
| `Reset` / `Void` | a helper chain. Reported once, at `Reset` |
| `Till.Close` | writes `receipt.Total` and calls `receipt.Lines.Clear()`. **Only effects analysis.** |
| `Till.Open` | mutates a receipt it has just built. A fresh root, so silent |

## Expected output

`outputs/findings.json`:

```json
[
  {"detail": "AddLine.Lines",           "element": "Orders.Receipt", "rule": "immutable"},
  {"detail": "ApplyDiscount.Total",     "element": "Orders.Receipt", "rule": "immutable"},
  {"detail": "Orders.Till.Close.Lines", "element": "Orders.Receipt", "rule": "immutable"},
  {"detail": "Orders.Till.Close.Total", "element": "Orders.Receipt", "rule": "immutable"},
  {"detail": "Reset.Total",             "element": "Orders.Receipt", "rule": "immutable"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

The rules are those of the Python twin:

1. Assignments and mutating calls are **M** on the place they change.
2. A place is named `Type.field` from the declared type of its root. In C# that includes implicit `this` (`Total = …` inside `Receipt`).
3. `[Immutable]` on `C` fails for each **direct** M on `C.field`, except in constructors of `C` and on fresh objects.
4. The detail is `Method.Field` inside `C`, and `Writer.Qualified.Name.Field` elsewhere.

| Function | Direct M (lane) | Exempt? | Row |
| --- | --- | --- | --- |
| `Receipt(...)` | `Receipt.Total`, `Receipt.Lines` | constructor | — |
| `WithLine` | `lines` (a fresh `List`) | fresh | — |
| `ApplyDiscount` | `Receipt.Total` | no | `ApplyDiscount.Total` |
| `AddLine` | `Receipt.Lines` | no | `AddLine.Lines` |
| `Reset` | `Receipt.Total` | no | `Reset.Total` |
| `Void` | none direct | — | — |
| `Till.Close` | `Receipt.Total`, `Receipt.Lines` | no | `Orders.Till.Close.Total`, `Orders.Till.Close.Lines` |
| `Till.Open` | `r.Lines`, where `r` is fresh | fresh | — |

`Till.Close` also assigns `Till._last`, which belongs to an untagged class.

## Why this proves the code is correct

- **It pins:** implicit-`this` fields, typed parameters, `List<T>` mutators from the .NET starter pack, fresh-object exemption, and direct-site attribution.
- **It would catch:** losing parameter types (no `Till` rows), treating `new List<string>(Lines)` as an alias of `Lines` (a false `WithLine` row), and reporting transitive effects (a `Void` row).
- **It does not cover:** `ref` parameters, `unsafe` code, or reflection. These are unresolved, and never a violation by default.

## How to run and debug

```bash
make test-case CASE=enforce/immutable/csharp/effects
make debug-case CASE=enforce/immutable/csharp/effects
```

**Start here:** `code_constraints/effects/conformance.py::_immutable`. For the raw facts, see `csharp/effects.py::_Walker.mutate`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
