# `@stateless(mode="constants")`: constants only (Python)

## What this proves

In `constants` mode an UPPER_CASE class value and a `Final`-annotated one are constants and pass. An instance field is state.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/svc/counter.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `svc.Counter.LIMIT` | an UPPER_CASE class value: a constant. Silent |
| `svc.Counter.TIMEOUT` | annotated `Final`: a constant. Silent |
| `svc.Counter.count` | an instance field. **The violation.** |
| `svc.Counter.peek` | reads only |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:count",
    "element": "svc.Counter",
    "rule": "stateless"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. The `tag-conformance` rule re-parses the source. For a class tagged `@stateless(mode="constants")`, it lists every attribute the class declares, its own and the ones it inherits from project base classes.
2. In `constants` mode a **constant** is allowed and everything else is state. In Python a constant is a class-level name in UPPER_CASE, or one annotated `Final`.
3. A finding is attributed to the tagged class, with the discriminator `attr:<name>`.

### Applying them

| Attribute | Constant? | Verdict |
| --- | --- | --- |
| `LIMIT` | ✅ UPPER_CASE | silent |
| `TIMEOUT` | ✅ `Final` | silent |
| `count` | ❌ instance field | **`attr:count`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `LIMIT`, `TIMEOUT` | constants, which this mode allows |
| `peek` | a method, not an attribute |

## Why this proves the code is correct

- **It pins:** both spellings of a Python constant, and that an instance field is still state.
- **It would catch:** a regression that treated every class-level name as a constant, or that let instance fields through in `constants` mode.
- **It does not cover:** a lowercase class-level value (`scale = 1.0`), covered by `tests/test_stateless.py::test_constants_allows_upper_case_and_final_python`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/python/constants
make debug-case CASE=enforce/stateless/python/constants
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/python/constants`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
