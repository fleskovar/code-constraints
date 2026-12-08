# `@stateless` (strict): no attributes at all (Python)

## What this proves

A bare `@stateless` forbids every attribute: a class-level constant and an instance field alike. A class with methods only, and with the `__slots__` housekeeping the language needs, is silent.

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
| `svc.Counter.LIMIT` | a class-level value. Even a constant is an attribute in strict mode. **A violation.** |
| `svc.Counter.count` | an instance field set in `__init__`. **A violation.** |
| `svc.Counter.peek` | a method that reads `count`. Methods are not attributes, and the read is not a finding of its own |
| `svc.Formatter` | the sanctioned shape: behaviour with no data. Silent |
| `svc.Formatter.__slots__` | a dunder the language needs. Never an attribute |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:LIMIT",
    "element": "svc.Counter",
    "rule": "stateless"
  },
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

1. The `tag-conformance` rule re-parses the source. For a class tagged `@stateless`, it lists every attribute the class declares, its own and the ones it inherits from project base classes.
2. In `strict` mode (the default of a bare `@stateless`), **every** attribute is state: a class-level value and an instance field alike. Only the names the language needs for the class to work (Python dunders, Lua metamethods) and computed properties with no backing field are exempt.
3. A finding is attributed to the tagged class, with the discriminator `attr:<name>`, so each attribute has its own review key.

### Applying them

| Class | Attribute | Exempt? | Verdict |
| --- | --- | --- | --- |
| `svc.Counter` | `LIMIT` (class level) | ❌ | **`attr:LIMIT`** |
| `svc.Counter` | `count` (set in `__init__`) | ❌ | **`attr:count`** |
| `svc.Formatter` | `__slots__` | ✅ dunder (clause 2) | silent |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `svc.Counter.peek` | a method, not an attribute |
| `svc.Formatter` | it declares no attribute besides a dunder |

## Why this proves the code is correct

- **It pins:** that strict mode forbids class-level values and instance fields alike, and that dunders are exempt.
- **It would catch:** a regression that let constants through in strict mode, one that missed fields set in `__init__`, or one that flagged `__slots__`.
- **It does not cover:** writes to fields outside `__init__`, which are body findings (`enforce/stateless/python/init`), and inherited attributes (the unit tests in `tests/test_stateless.py`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/python/strict
make debug-case CASE=enforce/stateless/python/strict
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/python/strict`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
