# `@stateless({ mode: "constants" })`: constants only (TypeScript)

## What this proves

In `constants` mode a `static readonly` field is a constant and passes. A `static` field that is not `readonly` and an instance field are state.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** TypeScript
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/svc/counter.ts` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `svc.Counter.MAX` | `static readonly`: a constant. Silent |
| `svc.Counter.hits` | `static` but not `readonly`: it can change. **A violation.** |
| `svc.Counter.count` | an instance field. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:count",
    "element": "svc.Counter",
    "rule": "stateless"
  },
  {
    "detail": "attr:hits",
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
2. In `constants` mode a **constant** is allowed and everything else is state. In TypeScript a constant is a `static readonly` field.
3. A finding is attributed to the tagged class, with the discriminator `attr:<name>`.

### Applying them

| Member | Constant? | Verdict |
| --- | --- | --- |
| `static readonly MAX` | ✅ | silent |
| `static hits` | ❌ not `readonly` | **`attr:hits`** |
| `count` | ❌ instance field | **`attr:count`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `MAX` | a constant, which this mode allows |
| `peek` | a method |

## Why this proves the code is correct

- **It pins:** that only `static readonly` is a TypeScript constant.
- **It would catch:** a regression that treated every `static` field as a constant.
- **It does not cover:** writes and in-place changes, which TypeScript checks only with `analysis: effects` (`enforce/stateless/typescript/effects`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/typescript/constants
make debug-case CASE=enforce/stateless/typescript/constants
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/typescript/constants`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
