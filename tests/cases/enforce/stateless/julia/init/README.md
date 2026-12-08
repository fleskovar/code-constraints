# `stateless` (init): set at construction, then never changed (Julia)

## What this proves

In `init` mode the constructor sets the fields, and no function changes them after: not an assignment and not an in-place change of a collection field. Reads are free.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Julia
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/pricing.jl` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Pricer(rate)` | the outer constructor, named after the struct. Construction. Silent |
| `price` | reads `p.rate` |
| `retune` | writes `p.rate`. **A violation.** |
| `remember` | calls `push!(p.history, x)`. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "remember.history",
    "element": "Pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "retune.rate",
    "element": "Pricing.Pricer",
    "rule": "stateless"
  }
]
```

**Deliberately absent:** messages, file paths and line numbers. What the baseline pins is the *identity* of each finding.

## Baseline provenance

**Computed by hand** from the constraint's definition in the catalogue, then checked against the engine. The walkthrough below is the derivation: every row in the baseline appears in it, and no row appears that the walkthrough does not produce.

## Walkthrough

### The rules, stated once

1. A function belongs to a struct when its first argument is typed with it (`p::Pricer`). That argument is the receiver.
2. A function named after the struct is a constructor: it sets the starting values.
3. Outside construction, an assignment or compound assignment whose target starts at the receiver (`p.rate = …`, `p.items[k] = …`, `p.n += 1`) is a change of state, and so is a call to a function whose name ends in `!` with such an expression as its first argument (`push!(p.history, x)`).
4. The discriminator is `<function>.<field>`.

### Applying them

| Function | Touches the receiver? | Construction? | Verdict |
| --- | --- | --- | --- |
| `Pricer(rate)` | sets the fields | ✅ | silent |
| `price` | reads | — | silent |
| `retune` | writes `p.rate` | ❌ | **`retune.rate`** |
| `remember` | calls `push!(p.history, x)` | ❌ | **`remember.history`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `Pricer(rate)` | construction |
| `price` | reads only |

## Why this proves the code is correct

- **It pins:** that construction is exempt and that both a write and an in-place change after it are caught.
- **It would catch:** a regression that flagged the constructor, or that missed the in-place call on a field.
- **It does not cover:** deep mode (`enforce/stateless/julia/deep`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/julia/init
make debug-case CASE=enforce/stateless/julia/init
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/julia/init`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
