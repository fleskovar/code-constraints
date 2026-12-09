# enforce / traits / python / yaml-no-instantiation

## What this proves

`no-instantiation` from `rules.yaml` works on a class, with its `allow` list, and on a free function, which the model does not carry: the `methods` selector names it as `<package>.<module>.<function>`.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/orders/service.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | `no-instantiation` with `allow: [AuditEntry]` on `OrderService` |
| `traits[1]` | `no-instantiation` on the free function `build_receipt` |
| `OrderService.checkout` | builds `AuditEntry` (allowed) and `Receipt`. **A violation** for `Receipt`. |
| `build_receipt` | builds `Receipt`. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "build_receipt->Receipt",
    "element": "build_receipt",
    "rule": "no-instantiation"
  },
  {
    "detail": "checkout->Receipt",
    "element": "orders.OrderService",
    "rule": "no-instantiation"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. A `classes` entry adds the trait to the model class; the check merges it over the decorators.
2. A `methods` entry that names a free function reaches the check through the project's trait index, keyed `<package>.<module>.<function>`.
3. `no-instantiation` flags each construction of a type not in `allow`; the detail is `<function>-><Type>`. A free function's element is its own name, as for a code tag.

### Applying them

| Function | Builds | Allowed? | Verdict |
| --- | --- | --- | --- |
| `OrderService.checkout` | `AuditEntry` | ✅ (`allow`) | silent |
| `OrderService.checkout` | `Receipt` | ❌ | **`checkout->Receipt`** |
| `build_receipt` | `Receipt` | ❌ | **`build_receipt->Receipt`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `AuditEntry()` in `checkout` | listed in `allow` |
| `AuditEntry`, `Receipt` | no trait |

## Why this proves the code is correct

- **It pins:** that `allow` survives the trip through `rules.yaml`, and that a free function can be given a trait.
- **It would catch:** an `allow` list rendered in a form the check cannot read, or a free function name built differently from the effects engine's.
- **It does not cover:** methods selected by glob across classes; the effects analysis.

## How to run and debug

```bash
make test-case CASE=enforce/traits/python/yaml-no-instantiation
make debug-case CASE=enforce/traits/python/yaml-no-instantiation
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/python/yaml-no-instantiation`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
