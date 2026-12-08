# `[Stateless(Mode = "init")]` with `analysis: effects`: writes from anywhere (C#)

## What this proves

Under `analysis: effects` a write to a `Stateless` class's public field from another class is caught.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/Pricer.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| the constructor | construction. Silent |
| `Price` | reads. Silent |
| `Pricing.Auditor.Reset` | writes `p.Rate` from another class. **The violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "Pricing.Auditor.Reset.Rate",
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

1. With `tag-conformance` `analysis: effects`, the writes and in-place changes come from effect summaries, not from reading each method's syntax. An `M` (mutate) effect on a field of a `stateless` class, outside its constructors, is a finding, whoever the writer is.
2. A write by the class's own method keeps the heuristic's discriminator, `<method>.<field>`, so an exception granted under one analysis is still valid under the other.
3. A write from another class is `<writer qualified name>.<field>`. The heuristic analysis cannot see these: it reads only the tagged class's own methods.
4. The attribute, cache and deep checks do not change with the analysis.

### Applying them

| Writer | Field | Own method? | Verdict |
| --- | --- | --- | --- |
| constructor | `Rate` | constructor | silent |
| `Auditor.Reset` | `Rate` | ❌ | **`Pricing.Auditor.Reset.Rate`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| the constructor | construction |
| `Price` | reads only |

## Why this proves the code is correct

- **It pins:** that a write from another class is caught in C# under effects.
- **It would catch:** a regression that dropped writes from other classes.
- **It does not cover:** own-method writes, covered by `enforce/stateless/csharp/init`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/csharp/effects
make debug-case CASE=enforce/stateless/csharp/effects
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/csharp/effects`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
