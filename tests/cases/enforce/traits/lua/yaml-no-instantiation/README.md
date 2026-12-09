# enforce / traits / lua / yaml-no-instantiation

## What this proves

A function-level trait from `rules.yaml` reaches the Lua check, which reads function tags from the source: the check merges the YAML traits of the function over them.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Lua
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/orders/models.lua` | source under test |
| `inputs/src/orders/service.lua` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | `no-instantiation` on `*CheckoutService.quick_receipt` |
| `quick_receipt` | builds a `Receipt`. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "quick_receipt->Receipt",
    "element": "orders.CheckoutService",
    "rule": "no-instantiation"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. A `methods` entry names `<owner>.<function>`. A function of a model type takes the trait from the model; one the model does not carry, from the project's trait index.
2. `no-instantiation` flags every construction of a project type not in `allow`; the detail is `<function>-><Type>`.

### Applying them

| Function | Builds | Allowed? | Verdict |
| --- | --- | --- | --- |
| `quick_receipt` | `Receipt` | ❌ | **`quick_receipt->Receipt`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `Receipt` | no trait; a type building itself is never a violation |

## Why this proves the code is correct

- **It pins:** that a function-level trait from `rules.yaml` is checked in Lua.
- **It would catch:** a check that reads function tags only from the source.
- **It does not cover:** `allow` lists (covered in Python and C#).

## How to run and debug

```bash
make test-case CASE=enforce/traits/lua/yaml-no-instantiation
make debug-case CASE=enforce/traits/lua/yaml-no-instantiation
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/lua/yaml-no-instantiation`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
