# `[Stateless(Mode = "init")]`: set in the constructor, then never changed (C#)

## What this proves

In `init` mode the constructor sets the fields, and no method changes them after: not an assignment, not `++`, not an in-place call such as `List.Add`. A `Lazy<T>` field is a cache. Reads, locals and parameters are free.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/Pricer.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| the constructor | sets `_rate`, `_history` and `_label`. Construction. Silent |
| `Quote` | reads `_rate`. Silent |
| `Total` | writes a local (`sum += x`). Not a field. Silent |
| `Retune` | assigns `_rate` after construction. **A violation.** |
| `Remember` | calls `_history.Add`. **A violation.** |
| `_label` | a `Lazy<string>`: filled on first use, after construction. **A violation** (a cache). |
| `Label` | reads the lazy value. The finding is on the field, not here |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "Remember._history",
    "element": "Pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "Retune._rate",
    "element": "Pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "cache:_label",
    "element": "Pricing.Pricer",
    "rule": "stateless"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. In `init` mode an instance field is allowed. The constructors set it.
2. In every other member (methods, operators, property and indexer accessors), these change state: an assignment, `++` or `--` on an expression that starts at one of the class's fields (`_xs`, `this._xs[k]`, `_b.V`), a write to a static field through the class name, and a call to a method that changes a collection in place (`Add`, `AddRange`, `Insert`, `Remove`, `RemoveAt`, `Clear`, `Push`, `Pop`, `Enqueue`, `Dequeue`, `TryAdd`, `Sort`, `Reverse`, …) on such an expression.
3. A `Lazy<T>` instance field is a cache: its value appears after construction.
4. The discriminator is `<member>.<field>` for a change and `cache:<field>` for a cache.

### Applying them

| Member | Touches a field? | Constructor? | Verdict |
| --- | --- | --- | --- |
| constructor | writes all three | ✅ | silent |
| `Quote` | reads `_rate` | — | silent |
| `Total` | writes the local `sum` | — | silent |
| `Retune` | writes `_rate` | ❌ | **`Retune._rate`** |
| `Remember` | `_history.Add(...)` | ❌ | **`Remember._history`** |
| field `_label` | `Lazy<string>` | — | **`cache:_label`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| the constructor | construction (clause 1) |
| `Quote`, `Total`, `Label` | reads and locals |

## Why this proves the code is correct

- **It pins:** that constructors are exempt, that assignment and in-place calls are both caught, that locals are not fields, and that `Lazy<T>` is a cache.
- **It would catch:** a regression that flagged constructor writes, one that read a local as a field, or one that missed `List.Add` on a field.
- **It does not cover:** writes from other classes (`p.Rate = 0`), which only `analysis: effects` sees (`enforce/stateless/csharp/effects`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/csharp/init
make debug-case CASE=enforce/stateless/csharp/init
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/csharp/init`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
