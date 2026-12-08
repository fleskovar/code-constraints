# `@stateless mode="init" deep=true`: held objects must be stateless too (Julia)

## What this proves

Deep mode accepts primitive fields and rejects a field whose type is a `mutable struct` of the project.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Julia
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/billing.jl` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `rate::Float64`, `name::String` | primitives. Silent |
| `repo::Repo` | a `mutable struct`, not tagged. **The violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "deep:repo->Repo",
    "element": "Billing.Invoicer",
    "rule": "stateless"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. `deep=True` (in `constants` or `init` mode) checks the type of every field the mode allows: the instance fields set at construction, and the constants.
2. A type is **proven safe** when it is a built-in immutable value type of the language (`Int`, `Float64`, `Bool`, `Char`, `String`, `Symbol`, …; also a non-mutable struct whose fields are safe), a safe generic wrapper whose type arguments are all safe (`Tuple`, `NTuple`, `Union`, `Some`), an enum of the project, a project type that is itself `stateless` in strict mode or with `deep=True`, or a name listed in `allow`.
3. Anything else is a finding, `deep:<field>-><Type>`: a mutable collection, a project type that is not proven stateless (an `immutable` tag does not count, since its default check allows in-place changes), a third-party type. A field with no declared type is `deep:<field>->?`: it cannot be proven.

### Applying them

| Field | Type | Proven? | Verdict |
| --- | --- | --- | --- |
| `rate`, `name` | `Float64`, `String` | ✅ | silent |
| `repo` | `Repo` (mutable) | ❌ | **`deep:repo->Repo`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `rate`, `name` | primitives |

## Why this proves the code is correct

- **It pins:** that deep mode reads Julia field types and rejects a mutable struct.
- **It would catch:** a regression that accepted any project struct in deep mode.
- **It does not cover:** a non-mutable struct accepted for its own safe fields, covered by the unit tests.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/julia/deep
make debug-case CASE=enforce/stateless/julia/deep
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/julia/deep`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
