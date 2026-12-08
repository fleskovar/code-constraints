# `stateless-classes`: a package of services holds no state (Python)

## What this proves

One `rules.yaml` entry makes every class in `app.services` stateless (`mode: init`) without a tag in the code. A class that changes a field after construction fails; an ignored class and a class outside the glob are not checked.

**Engine:** A — the `stateless-classes` rule of `rules.yaml`
**Constraint:** [`stateless-classes`](../../../../../docs/RULES_CATALOGUE.md#stateless-classes)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_check`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | The `stateless-classes` entry under test |
| `inputs/src/app/services/pricer.py` | source under test |
| `inputs/src/app/services/legacy.py` | source under test |
| `inputs/src/app/models/order.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `app.services.Pricer` | sets `rate` in `__init__` and only reads it after. Silent |
| `app.services.Throttle` | `hit` changes `calls` after construction. **The violation.** |
| `app.services.LegacyCache` | matched by `ignore`. Not checked, though it holds state |
| `app.models.Order` | outside `classes`. Not checked, though it holds state |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/violations.json`: One row per violation, sorted by `(rule, element, member)`. `rule` is the id of the `rules.yaml` entry, `member` the stable discriminator (`attr:<name>`, `<method>.<field>`, …).

```json
[
  {
    "element": "app.services.Throttle",
    "member": "hit.calls",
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

| Class | In `classes`? | Ignored? | Holds state after construction? | Verdict |
| --- | --- | --- | --- | --- |
| `app.services.Pricer` | ✅ | ❌ | ❌ | silent |
| `app.services.Throttle` | ✅ | ❌ | ✅ `calls += 1` | **`hit.calls`** |
| `app.services.LegacyCache` | ✅ | ✅ | (not checked) | silent |
| `app.models.Order` | ❌ | — | (not checked) | silent |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `app.services.LegacyCache` | ignored (clause 1) |
| `app.models.Order` | outside the globs (clause 4) |
| `app.services.Pricer` | it obeys init mode |

## Why this proves the code is correct

- **It pins:** glob selection, `ignore`, and that the rule applies the same checks as the tag.
- **It would catch:** a regression that checked every class, that ignored `ignore`, or that needed a tag on the class.
- **It does not cover:** a class covered by both the rule and a tag (each reports on its own: `tests/test_stateless.py::test_rule_and_looser_tag_both_report`).

## How to run and debug

```bash
make test-case CASE=check/stateless-classes/python
make debug-case CASE=check/stateless-classes/python
```

**Start here:** breakpoint in `tests/case_runner.py::_run_check`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=check/stateless-classes/python`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
