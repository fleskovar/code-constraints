# `@stateless(mode="init")` with `analysis: effects`: writes from anywhere (Python)

## What this proves

Under `analysis: effects` a `stateless` class is also protected from other classes: `Auditor.reset` changes a `Pricer` field from outside, which the heuristic analysis cannot see. The class's own in-place change keeps the key it has under the heuristic.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/pricing/pricer.py` | source under test |
| `inputs/src/pricing/auditor.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `pricing.Pricer.__init__` | construction. Silent |
| `pricing.Pricer.price` | reads. Silent |
| `pricing.Pricer.remember` | changes `history` in place. **A violation**, same key as under the heuristic |
| `pricing.Auditor.reset` | writes `p.rate` from another class. **A violation** only `effects` sees |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "pricing.Auditor.reset.rate",
    "element": "pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "remember.history",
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

1. With `tag-conformance` `analysis: effects`, the writes and in-place changes come from effect summaries, not from reading each method's syntax. An `M` (mutate) effect on a field of a `stateless` class, outside its constructors, is a finding, whoever the writer is.
2. A write by the class's own method keeps the heuristic's discriminator, `<method>.<field>`, so an exception granted under one analysis is still valid under the other.
3. A write from another class is `<writer qualified name>.<field>`. The heuristic analysis cannot see these: it reads only the tagged class's own methods.
4. The attribute, cache and deep checks do not change with the analysis.

### Applying them

| Writer | Field | Own method? | Verdict |
| --- | --- | --- | --- |
| `Pricer.__init__` | `rate`, `history` | constructor | silent |
| `Pricer.remember` | `history` (append) | ✅ | **`remember.history`** |
| `Auditor.reset` | `rate` | ❌ | **`pricing.Auditor.reset.rate`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `Pricer.__init__` | construction |
| `Pricer.price` | reads only |

## Why this proves the code is correct

- **It pins:** that writes from other classes are caught under effects, and that own-method keys equal the heuristic's.
- **It would catch:** a regression that dropped writes from other classes, or that changed the key of an own-method write between analyses.
- **It does not cover:** the heuristic analysis of the same source, which reports only `remember.history` (`enforce/stateless/python/init`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/python/effects
make debug-case CASE=enforce/stateless/python/effects
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/python/effects`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
