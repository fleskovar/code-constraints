# enforce / traits / julia / yaml-immutable

## What this proves

An `immutable` trait from `rules.yaml`, on a Julia type with no tag in the code, is checked as the tag would be.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Julia
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/orders/receipt.jl` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | gives `orders.Orders.Receipt` the trait `immutable` |
| the constructor | a function named after the struct. Silent |
| `apply_discount` | assigns `total` through the receiver. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "apply_discount.total",
    "element": "orders.Orders.Receipt",
    "rule": "immutable"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The overlay gives the model type the trait. Julia's check reads a type's tags from the model, so it sees it.
2. `immutable` flags an assignment to a field rooted at the receiver, outside construction; the detail is `<function>.<field>`.

### Applying them

| Function | Assigns `recv.total`? | Construction? | Verdict |
| --- | --- | --- | --- |
| the constructor | — | ✅ | silent |
| `apply_discount` | yes | ❌ | **`apply_discount.total`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| the constructor | construction |

## Why this proves the code is correct

- **It pins:** that a type-level trait from `rules.yaml` reaches the Julia check.
- **It would catch:** an overlay that is missing from the parse the check uses.
- **It does not cover:** function-level traits (`yaml-no-instantiation`).

## How to run and debug

```bash
make test-case CASE=enforce/traits/julia/yaml-immutable
make debug-case CASE=enforce/traits/julia/yaml-immutable
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/julia/yaml-immutable`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
