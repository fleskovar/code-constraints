# `[Stateless(Mode = "init", Deep = true)]`: held objects must be stateless too (C#)

## What this proves

Deep mode accepts value types, an immutable collection of strings, a strict-stateless collaborator and an `Allow`ed type. It rejects an untagged collaborator, a `List<T>` and an `[Immutable]` class.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/Invoicer.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `_rate: decimal`, `_id: Guid` | built-in value types. Silent |
| `_codes: ImmutableArray<string>` | a safe wrapper of a safe type. Silent |
| `_clock: Clock` | a collaborator tagged `[Stateless]` (strict). Silent |
| `_metrics: Metrics` | listed in `Allow`. Silent |
| `_repo: Repo` | an untagged class with a cache. **A violation.** |
| `_lines: List<string>` | a mutable collection. **A violation.** |
| `_settings: Settings` | tagged `[Immutable]`, which does not promise depth. **A violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "deep:_lines->List",
    "element": "Billing.Invoicer",
    "rule": "stateless"
  },
  {
    "detail": "deep:_repo->Repo",
    "element": "Billing.Invoicer",
    "rule": "stateless"
  },
  {
    "detail": "deep:_settings->Settings",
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
2. A type is **proven safe** when it is a built-in immutable value type of the language (the primitives, `string`, `decimal`, `DateTime`, `TimeSpan`, `Guid`, …; also a `readonly struct` whose fields are safe), a safe generic wrapper whose type arguments are all safe (`ImmutableArray`, `ImmutableList`, `ImmutableDictionary`, …, `Nullable`), an enum of the project, a project type that is itself `stateless` in strict mode or with `deep=True`, or a name listed in `allow`.
3. Anything else is a finding, `deep:<field>-><Type>`: a mutable collection, a project type that is not proven stateless (an `immutable` tag does not count, since its default check allows in-place changes), a third-party type. A field with no declared type is `deep:<field>->?`: it cannot be proven.

### Applying them

| Field | Type | Proven? | Verdict |
| --- | --- | --- | --- |
| `_rate`, `_id` | `decimal`, `Guid` | ✅ built-in | silent |
| `_codes` | `ImmutableArray<string>` | ✅ wrapper | silent |
| `_clock` | `Clock` | ✅ `[Stateless]` | silent |
| `_metrics` | `Metrics` | ✅ `Allow` | silent |
| `_repo` | `Repo` | ❌ untagged | **`deep:_repo->Repo`** |
| `_lines` | `List<string>` | ❌ `List` | **`deep:_lines->List`** |
| `_settings` | `Settings` | ❌ `[Immutable]` is not deep | **`deep:_settings->Settings`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `_rate`, `_id`, `_codes`, `_clock`, `_metrics` | each type is proven safe |

## Why this proves the code is correct

- **It pins:** that `[Immutable]` does not count as deep, that immutable collections of safe types pass, and that `List<T>` fails.
- **It would catch:** a regression that accepted `[Immutable]` classes, or that read `ImmutableArray<T>` as unsafe.
- **It does not cover:** nullable and array types, covered by `tests/test_stateless.py::test_deep_csharp_value_types_immutable_collections_and_list`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/csharp/deep
make debug-case CASE=enforce/stateless/csharp/deep
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/csharp/deep`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
