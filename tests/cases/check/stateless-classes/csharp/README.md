# `stateless-classes`: a namespace of services holds constants only (C#)

## What this proves

One `rules.yaml` entry with `mode: constants` covers `App.Services`. A class with an instance field fails; a class with a `const` only passes; an ignored class and a class outside the glob are not checked.

**Engine:** A — the `stateless-classes` rule of `rules.yaml`
**Constraint:** [`stateless-classes`](../../../../../docs/RULES_CATALOGUE.md#stateless-classes)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_check`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | The `stateless-classes` entry under test |
| `inputs/src/Services.cs` | source under test |
| `inputs/src/Models.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `App.Services.Formatter` | a `const` and methods. Silent |
| `App.Services.Pricing` | an instance field `_count`. **The violation.** |
| `App.Services.LegacyCache` | matched by `ignore`. Not checked |
| `App.Models.Order` | outside `classes`. Not checked |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/violations.json`: One row per violation, sorted by `(rule, element, member)`. `rule` is the id of the `rules.yaml` entry, `member` the stable discriminator (`attr:<name>`, `<method>.<field>`, …).

```json
[
  {
    "element": "App.Services.Pricing",
    "member": "attr:_count",
    "rule": "services-are-stateless",
    "severity": "error"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. A `stateless-classes` entry selects classes by glob on their qualified names (`classes:`), minus the ones its `ignore:` globs match. No tag is needed on the class.
2. Each selected class is checked exactly as if it carried `@stateless` with the entry's `mode`, `deep` and `allow`: the same checker, the same discriminators.
3. A violation is keyed under the entry's `id` (a `V-` key), so it is granted or refused in `rules.yaml` like every other rule.
4. A class outside the globs is not checked, whatever it holds.

### Applying them

| Class | In `classes`? | Ignored? | Non-constant attribute? | Verdict |
| --- | --- | --- | --- | --- |
| `App.Services.Formatter` | ✅ | ❌ | ❌ | silent |
| `App.Services.Pricing` | ✅ | ❌ | ✅ `_count` | **`attr:_count`** |
| `App.Services.LegacyCache` | ✅ | ✅ | (not checked) | silent |
| `App.Models.Order` | ❌ | — | (not checked) | silent |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `App.Services.LegacyCache` | ignored |
| `App.Models.Order` | outside the globs |
| `App.Services.Formatter` | constants only |

## Why this proves the code is correct

- **It pins:** glob selection and `ignore` in C#, with no tag and no `using` of the shim in the code.
- **It would catch:** a regression that needed the attribute in the code, or that checked classes outside the globs.
- **It does not cover:** the other modes, which share the tag's checker (`enforce/stateless/csharp/*`).

## How to run and debug

```bash
make test-case CASE=check/stateless-classes/csharp
make debug-case CASE=check/stateless-classes/csharp
```

**Start here:** breakpoint in `tests/case_runner.py::_run_check`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=check/stateless-classes/csharp`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
