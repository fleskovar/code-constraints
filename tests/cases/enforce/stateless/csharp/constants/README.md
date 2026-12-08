# `[Stateless(Mode = "constants")]`: constants only (C#)

## What this proves

In `constants` mode a `const` field and a `static readonly` field are constants and pass. An instance field is state.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** C#
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/Counter.cs` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Svc.Counter.Max` | a `const`: a constant. Silent |
| `Svc.Counter.Unit` | `static readonly`: a constant. Silent |
| `Svc.Counter._count` | an instance field. **The violation.** |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:_count",
    "element": "Svc.Counter",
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
2. In `constants` mode a **constant** is allowed and everything else is state. In C# a constant is a `const` field, a `static readonly` field, or a static property with a getter only.
3. A finding is attributed to the tagged class, with the discriminator `attr:<name>`.

### Applying them

| Member | Constant? | Verdict |
| --- | --- | --- |
| `const int Max` | ✅ | silent |
| `static readonly string Unit` | ✅ | silent |
| `int _count` | ❌ instance field | **`attr:_count`** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `Max`, `Unit` | constants, which this mode allows |
| `Peek` | a method |

## Why this proves the code is correct

- **It pins:** both C# constant forms, and that an instance field is still state.
- **It would catch:** a regression that read `const` as an instance field (the model does not mark it static), or that let instance fields through.
- **It does not cover:** a `static` field that is not `readonly`, covered by `tests/test_stateless.py::test_csharp_constants_allows_const_and_static_readonly`.

## How to run and debug

```bash
make test-case CASE=enforce/stateless/csharp/constants
make debug-case CASE=enforce/stateless/csharp/constants
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/csharp/constants`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
