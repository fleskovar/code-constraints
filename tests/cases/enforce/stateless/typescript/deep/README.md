# `@stateless({ mode: "init", deep: true })`: held objects must be stateless too (TypeScript)

## What this proves

Deep mode accepts `readonly` fields of primitive and `ReadonlyArray<string>` type, and rejects an untagged collaborator.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** TypeScript
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/billing/invoicer.ts` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `rate: number` | a primitive. Silent |
| `codes: ReadonlyArray<string>` | a safe wrapper of a safe type. Silent |
| `repo: Repo` | an untagged class with a `Map` cache. **The violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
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
2. A type is **proven safe** when it is a built-in immutable value type of the language (`number`, `string`, `boolean`, `bigint`, `symbol`, `null`, `undefined`, and string literal types), a safe generic wrapper whose type arguments are all safe (`ReadonlyArray`, `readonly T[]`), an enum of the project, a project type that is itself `stateless` in strict mode or with `deep=True`, or a name listed in `allow`.
3. Anything else is a finding, `deep:<field>-><Type>`: a mutable collection, a project type that is not proven stateless (an `immutable` tag does not count, since its default check allows in-place changes), a third-party type. A field with no declared type is `deep:<field>->?`: it cannot be proven.

### Applying them

| Field | Type | Proven? | Verdict |
| --- | --- | --- | --- |
| `rate` | `number` | ✅ | silent |
| `codes` | `ReadonlyArray<string>` | ✅ | silent |
| `repo` | `Repo` | ❌ untagged | **`deep:repo->Repo`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `rate`, `codes` | proven safe |

## Why this proves the code is correct

- **It pins:** that deep mode reads TypeScript field types and rejects an untagged class.
- **It would catch:** a regression that stopped checking TypeScript field types in deep mode.
- **It does not cover:** other wrappers and unions, covered by the Python and C# cases.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/typescript/deep
make debug-case CASE=enforce/stateless/typescript/deep
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/typescript/deep`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
