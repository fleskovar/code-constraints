# enforce / traits / python / yaml-pure

## What this proves

`pure` is checked by the effects engine, which reads a function's tags from its facts. A `pure` trait from `rules.yaml` is merged into those facts, so the method is held to `pure` exactly as `@pure` in the code would hold it.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`traits`](../../../../../../docs/RULES_CATALOGUE.md#traits-in-rulesyaml)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/rules.yaml` | `.cdec/rules.yaml` with the `traits:` entry under test (the case runner passes `inputs/` as the config folder) |
| `inputs/src/app/counter.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `traits[0]` | `pure` on `app.Counter.bump` |
| `Counter.bump` | `self.n += 1` changes `n`: an effect. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. The rows are the ones the same tag written in the code would give: the trait from `rules.yaml` is checked as a tag.

```json
[
  {
    "detail": "bump:M:app.Counter.n",
    "element": "app.Counter",
    "rule": "pure"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. `pure` allows no effect at all. It is checked through effect summaries whatever the analysis mode.
2. The trait from `rules.yaml` is added to the function's facts after the walk (and after the effects cache), before the summaries are built.
3. The detail is `<function>:<kind>:<lane>`: `M` for a change of state, on the lane of the field.

### Applying them

| Function | Effect | Verdict |
| --- | --- | --- |
| `bump` | `M` on `app.Counter.n` | **`bump:M:app.Counter.n`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| the constructor | no trait |

## Why this proves the code is correct

- **It pins:** that a method's trait from `rules.yaml` reaches the effects engine.
- **It would catch:** an overlay applied only to the UML model, or written into the effects cache.
- **It does not cover:** free functions (see `tests/test_traits.py::test_yaml_spine_is_a_spine`).

## How to run and debug

```bash
make test-case CASE=enforce/traits/python/yaml-pure
make debug-case CASE=enforce/traits/python/yaml-pure
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/core/traits.py::overlay_function_tags`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/traits/python/yaml-pure`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
