# enforce / traits / python / conflict

## What this proves

When the code and `rules.yaml` declare one trait with different options, both declarations are checked until the conflict is fixed: the findings are the union of what each would give. (The conflict itself is a `T-` error of `cdec check`, not of this engine.)

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/pricing/pricer.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `@stateless(mode="init")` | the code's declaration |
| `traits[0]` | `stateless: {mode: strict}`, the conflicting one |
| `Pricer.__init__` | sets `rate`. Allowed by `init`; an attribute that `strict` forbids |
| `Pricer.retune` | reassigns `rate` after construction: a violation in every mode |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "attr:rate",
    "element": "pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "retune.rate",
    "element": "pricing.Pricer",
    "rule": "stateless"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The class carries two `stateless` annotations whose options differ: a conflict.
2. The engine checks two views: one where the code's declaration stands, one where the `rules.yaml` one does. It keeps each finding once.
3. `init` allows instance fields set in construction; `strict` allows no attribute. Both forbid a write after construction.

### Applying them

| Finding | Code view (`init`) | YAML view (`strict`) | In the output |
| --- | --- | --- | --- |
| `attr:rate` | — | ✅ | **yes** |
| `retune.rate` | ✅ | ✅ | **yes, once** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `__init__` | construction: not a write after construction in either view |

## Why this proves the code is correct

- **It pins:** that a conflict never hides either side: the stricter declaration is checked even while the looser one is in the code.
- **It would catch:** an engine that picks one declaration (for example the first), so the conflict loosens the check.
- **It does not cover:** the `T-` conflict finding itself (`tests/test_traits.py::test_conflict_is_a_t_violation`).

## How to run and debug

```bash
make test-case CASE=enforce/traits/python/conflict
make debug-case CASE=enforce/traits/python/conflict
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::apply_traits`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/python/conflict`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
