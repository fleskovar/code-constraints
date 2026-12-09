# enforce / traits / csharp / conflict

## What this proves

In C# too, a conflict is checked both ways: the attribute's `init` passes the class, the `rules.yaml` `strict` does not, and its finding is reported.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/Pricing/Pricer.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `[Stateless(Mode = "init")]` | the code's declaration |
| `traits[0]` | `stateless: {mode: strict}` |
| `_rate` | a field set in the constructor: fine for `init`, forbidden by `strict` |
| `Price` | reads `_rate`. Silent |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "attr:_rate",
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

1. Two `stateless` annotations with different options: a conflict, checked in two views.
2. `strict` forbids every attribute (`attr:<name>`); `init` allows a field set in construction.

### Applying them

| Finding | Code view (`init`) | YAML view (`strict`) | In the output |
| --- | --- | --- | --- |
| `attr:_rate` | — | ✅ | **yes** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `Price` | a read |

## Why this proves the code is correct

- **It pins:** that the stricter side of a C# conflict is checked.
- **It would catch:** an engine that checks only the attribute.
- **It does not cover:** the `T-` finding (`cdec check`).

## How to run and debug

```bash
make test-case CASE=enforce/traits/csharp/conflict
make debug-case CASE=enforce/traits/csharp/conflict
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/csharp/conflict`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
