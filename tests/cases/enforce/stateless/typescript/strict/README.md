# `@stateless` (strict): no fields (TypeScript)

## What this proves

A bare `@stateless` forbids a `static readonly` field and an instance field alike. A class with methods and a getter only is silent.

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
| `svc.Counter.MAX` | `static readonly`. Even a constant is an attribute in strict mode. **A violation.** |
| `svc.Counter.count` | an instance field. **A violation.** |
| `svc.Formatter.prefix` | a getter: a method, not a field. Silent |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:MAX",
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

| Class | Member | Exempt? | Verdict |
| --- | --- | --- | --- |
| `svc.Counter` | `static readonly MAX` | ❌ | **`attr:MAX`** |
| `svc.Counter` | `count` | ❌ | **`attr:count`** |
| `svc.Formatter` | `get prefix()` | ✅ a method | silent |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `svc.Formatter` | getters and methods only |
| `peek` | a method |

## Why this proves the code is correct

- **It pins:** that strict mode forbids static and instance fields in TypeScript, and that a getter is not a field.
- **It would catch:** a regression that let `static readonly` through in strict mode, or that read a getter as a field.
- **It does not cover:** `init` mode and `readonly`, covered by `tests/test_stateless.py::test_typescript_init_requires_readonly`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/typescript/strict
make debug-case CASE=enforce/stateless/typescript/strict
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/typescript/strict`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
