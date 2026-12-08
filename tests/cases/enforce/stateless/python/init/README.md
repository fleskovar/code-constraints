# `@stateless(mode="init")`: set at construction, then never changed (Python)

## What this proves

In `init` mode the constructor sets the object's starting values, and nothing changes them after: not a reassignment, not an in-place change of a field, not a cache that fills up between calls. Reads and returning a new object are free.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/pricing/pricer.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `pricing.Pricer.__init__` | sets `rate` and `history`. Construction, not a change. Silent |
| `pricing.Pricer.quote` | reads a field. Silent |
| `pricing.Pricer.with_rate` | returns a new object: the way to get a changed one. Silent |
| `pricing.Pricer.retune` | reassigns `self.rate` after construction. **A violation.** |
| `pricing.Pricer.remember` | calls `self.history.append`. **A violation.** |
| `pricing.Pricer.label` | a `functools.cached_property`. **A violation** in every mode. |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "cache:label",
    "element": "pricing.Pricer",
    "rule": "stateless"
  },
  {
    "detail": "remember.history",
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

1. In `init` mode an instance field is allowed. Its value is set during construction: `__init__`, `__new__` or `__post_init__`.
2. Outside construction, these are changes of state: an assignment, augmented assignment or `del` whose target starts at the receiver (`self.x`, `self.x[k]`, `self.x.y`), and a call to a method that changes a collection in place (`append`, `extend`, `insert`, `pop`, `remove`, `clear`, `update`, `add`, `discard`, `setdefault`, `popitem`, `sort`, `reverse`) on a field of the receiver.
3. A cache decorator (`functools.cached_property`, `functools.cache`, `functools.lru_cache`) is state in every mode: it carries data from one call to the next.
4. The discriminator is `<method>.<field>` for a change and `cache:<member>` for a cache.

### Applying them

| Method | Touches the receiver? | Construction? | Verdict |
| --- | --- | --- | --- |
| `__init__` | writes `rate`, `history` | ✅ | silent |
| `quote` | reads `rate` | — | silent |
| `with_rate` | builds a new `Pricer` | — | silent |
| `retune` | writes `rate` | ❌ | **`retune.rate`** |
| `remember` | `history.append(...)` | ❌ | **`remember.history`** |
| `label` | `@cached_property` | — | **`cache:label`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `__init__` | construction (clause 1) |
| `quote`, `with_rate` | they read, or build a new object |

## Why this proves the code is correct

- **It pins:** that construction is exempt, that reassignment and in-place change are both caught, and that a cache is state.
- **It would catch:** a regression that flagged constructor writes (making the mode useless), one that missed `append` on a field, or one that let `cached_property` through.
- **It does not cover:** writes from other classes (`p.rate = 0`), which only `analysis: effects` sees (`enforce/stateless/python/effects`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/python/init
make debug-case CASE=enforce/stateless/python/init
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/python/init`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
