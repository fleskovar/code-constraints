# enforce / traits / python / yaml-immutable

## What this proves

An `immutable` trait given in `rules.yaml`, with no tag in the code, is checked exactly as `@immutable` would be: the same finding, with the same detail and so the same key.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/orders/receipt.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | gives `orders.Receipt` the trait `immutable` |
| `Receipt.__init__` | sets `total`: construction. Silent |
| `Receipt.with_discount` | returns a new object. Silent |
| `Receipt.apply_discount` | reassigns `self.total`. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "apply_discount.total",
    "element": "orders.Receipt",
    "rule": "immutable"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The overlay gives every class that `classes:` selects the trait, as a `RuleAnnotation` with origin `rules.yaml#traits[0]`.
2. The Python body check merges the traits that the code does not declare over the tags it reads from the decorators.
3. `immutable` flags `self.<field> = …` outside `__init__`; the detail is `<method>.<field>`.

### Applying them

| Method | Writes `self.*`? | In `__init__`? | Verdict |
| --- | --- | --- | --- |
| `__init__` | `total` | ✅ | silent |
| `with_discount` | — | — | silent |
| `apply_discount` | `total` | ❌ | **`apply_discount.total`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `__init__` | construction (clause 3) |
| `with_discount` | builds a new object |

## Why this proves the code is correct

- **It pins:** that a trait from `rules.yaml` reaches the Python body check, with the detail of the code tag.
- **It would catch:** an overlay that only reaches the diagrams, or a check that reads tags only from the decorators.
- **It does not cover:** a conflict with a tag in the code (`enforce/traits/python/conflict`).

## How to run and debug

```bash
make test-case CASE=enforce/traits/python/yaml-immutable
make debug-case CASE=enforce/traits/python/yaml-immutable
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/python/yaml-immutable`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
