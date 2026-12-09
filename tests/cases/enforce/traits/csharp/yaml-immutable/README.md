# enforce / traits / csharp / yaml-immutable

## What this proves

An `immutable` trait from `rules.yaml` on a C# class with no attribute is checked as `[Immutable]` would be.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/Orders/Receipt.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | gives `Orders.Receipt` the trait |
| the constructor | sets `_total`. Silent |
| `WithDiscount` | returns a new object. Silent |
| `ApplyDiscount` | assigns `_total`. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "ApplyDiscount._total",
    "element": "Orders.Receipt",
    "rule": "immutable"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The overlay adds `immutable` to the model class; the C# check merges it over the attributes it reads.
2. `immutable` flags an assignment to a field outside a constructor; the detail is `<Method>.<field>`.

### Applying them

| Member | Assigns a field? | Constructor? | Verdict |
| --- | --- | --- | --- |
| `Receipt(decimal)` | `_total` | ✅ | silent |
| `WithDiscount` | — | — | silent |
| `ApplyDiscount` | `_total` | ❌ | **`ApplyDiscount._total`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| the constructor | construction |
| `WithDiscount` | builds a new object |

## Why this proves the code is correct

- **It pins:** that a trait from `rules.yaml` reaches the C# body check.
- **It would catch:** a C# check that reads tags only from attributes.
- **It does not cover:** the `using CodeConstraints.Rules;` import: a YAML trait needs none.

## How to run and debug

```bash
make test-case CASE=enforce/traits/csharp/yaml-immutable
make debug-case CASE=enforce/traits/csharp/yaml-immutable
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/csharp/yaml-immutable`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
