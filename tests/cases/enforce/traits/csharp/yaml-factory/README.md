# enforce / traits / csharp / yaml-factory

## What this proves

A `factory` trait from `rules.yaml`, with its `creates` list, makes construction of `Receipt` anywhere else a violation, as `[Factory(Creates = new[] { "Receipt" })]` would.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/Orders/Checkout.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | makes `ReceiptFactory` the factory of `Receipt` |
| `ReceiptFactory.Create` | builds `Receipt` in the factory. Silent |
| `CheckoutService.QuickReceipt` | builds `Receipt` elsewhere. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "QuickReceipt->Receipt",
    "element": "Orders.CheckoutService",
    "rule": "factory"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The factory index is built from the model's tags, so the trait from `rules.yaml` is in it.
2. A construction of a type in a factory's `creates`, outside that factory, is a violation; the detail is `<Method>-><Type>`.

### Applying them

| Method | Builds | In the factory? | Verdict |
| --- | --- | --- | --- |
| `ReceiptFactory.Create` | `Receipt` | ✅ | silent |
| `CheckoutService.QuickReceipt` | `Receipt` | ❌ | **`QuickReceipt->Receipt`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `ReceiptFactory.Create` | the designated factory |

## Why this proves the code is correct

- **It pins:** that `creates` reaches the factory index in C#'s spelling (`Creates`).
- **It would catch:** an option name or list rendered in a form the index cannot read.
- **It does not cover:** `factory` on a method.

## How to run and debug

```bash
make test-case CASE=enforce/traits/csharp/yaml-factory
make debug-case CASE=enforce/traits/csharp/yaml-factory
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/csharp/yaml-factory`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
