# `@stateless(mode="init", deep=True)`: held objects must be stateless too (Python)

## What this proves

Deep mode accepts value types, a stateless collaborator, an enum, a `frozenset` of strings and a type listed in `allow`. It rejects an untagged collaborator with a cache, a `list`, and a field whose type it cannot read.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/billing/clock.py` | source under test |
| `inputs/src/billing/repo.py` | source under test |
| `inputs/src/billing/invoicer.py` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `rate: Decimal` | a built-in immutable value type. Silent |
| `currency: Currency` | an enum of the project. Silent |
| `clock: Clock` | a collaborator tagged `@stateless` (strict). Silent |
| `codes: frozenset[str]` | a safe wrapper of a safe type. Silent |
| `metrics: Metrics` | a third-party type listed in `allow`. Silent |
| `repo: Repo` | an untagged project class that keeps a cache. **A violation.** |
| `lines: list[str]` | a mutable collection. **A violation.** |
| `hook` | no annotation: the type cannot be read. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "deep:hook->?",
    "element": "billing.Invoicer",
    "rule": "stateless"
  },
  {
    "detail": "deep:lines->list",
    "element": "billing.Invoicer",
    "rule": "stateless"
  },
  {
    "detail": "deep:repo->Repo",
    "element": "billing.Invoicer",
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
2. A type is **proven safe** when it is a built-in immutable value type of the language (`int`, `float`, `str`, `bytes`, `Decimal`, `datetime`, `UUID`, `Path`, …), a safe generic wrapper whose type arguments are all safe (`tuple`, `frozenset`, `Optional`, `Union`, `Final`, `ClassVar`), an enum of the project, a project type that is itself `stateless` in strict mode or with `deep=True`, or a name listed in `allow`.
3. Anything else is a finding, `deep:<field>-><Type>`: a mutable collection, a project type that is not proven stateless (an `immutable` tag does not count, since its default check allows in-place changes), a third-party type. A field with no declared type is `deep:<field>->?`: it cannot be proven.

In Python the type of a field set in `__init__` is its annotation, or the annotation of the constructor parameter assigned to it directly (`self.repo = repo` with `repo: Repo`).

### Applying them

| Field | Type | Proven? | Verdict |
| --- | --- | --- | --- |
| `rate` | `Decimal` | ✅ built-in | silent |
| `currency` | `Currency` | ✅ enum | silent |
| `clock` | `Clock` | ✅ `@stateless` | silent |
| `codes` | `frozenset[str]` | ✅ wrapper of `str` | silent |
| `metrics` | `Metrics` | ✅ `allow` | silent |
| `repo` | `Repo` | ❌ untagged | **`deep:repo->Repo`** |
| `lines` | `list[str]` | ❌ `list` | **`deep:lines->list`** |
| `hook` | (none) | ❌ unknown | **`deep:hook->?`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `rate`, `currency`, `clock`, `codes`, `metrics` | each type is proven safe (clause 2) |

## Why this proves the code is correct

- **It pins:** each way a type is proven safe, and that an untagged class, a mutable collection and an unknown type each fail.
- **It would catch:** a regression that passed a type because the class is tagged `@immutable`, that stopped reading the constructor parameter's annotation, or that passed an untyped field.
- **It does not cover:** recursion into nested type arguments (`tuple[Clock, ...]`, `Optional[Config]`), covered by `tests/test_stateless.py::test_deep_recurses_into_type_arguments`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/python/deep
make debug-case CASE=enforce/stateless/python/deep
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/python/deep`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
