# `stateless` (strict): no fields at all (Lua)

## What this proves

A bare `stateless` tag forbids every field. A type with no data is silent. Lua metamethods (`__index`) are not fields.

**Engine:** B — conformance — the `tag-conformance` rule
**Constraint:** [`stateless`](../../../../../../docs/RULES_CATALOGUE.md#stateless)
**Language:** Lua
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language: the ambient inputs, written down so nothing about the run is implicit |
| `inputs/src/pricing/pricer.lua` | source under test |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `pricing.Pricer.rate` | a field set in the constructor. **The violation.** |
| `pricing.Pricer.__index` | the metatable idiom (`__index`). A metamethod is housekeeping, never a field |

Every element has a line. An element nobody can justify is an element to delete.

## Expected output

`outputs/findings.json`: One row per finding, sorted by `(rule, element, detail)`. `element` is the class the finding is attributed to; `detail` is the stable discriminator (`attr:<name>`, `<method>.<field>`, `cache:<member>`, `deep:<field>-><Type>`) that gives each finding its own review key.

```json
[
  {
    "detail": "attr:rate",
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

1. The `tag-conformance` rule re-parses the source. For a type tagged `stateless`, it lists every field the type declares, its own and the ones it inherits from project base types.
2. In `strict` mode (the default of a bare tag), every field is state.
3. A finding is attributed to the tagged type, with the discriminator `attr:<name>`.

### Applying them

| Type | Field | Verdict |
| --- | --- | --- |
| `pricing.Pricer` | `rate` | **`attr:rate`** |
| `pricing.Pricer.__index` | (none) | silent |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `pricing.Pricer.__index` | it declares no field |

## Why this proves the code is correct

- **It pins:** that strict mode forbids fields in Lua, and that a type with behaviour only passes.
- **It would catch:** a regression that stopped reading Lua fields from the model, or that flagged a type with none.
- **It does not cover:** writes after construction (`enforce/stateless/lua/init`).

## How to run and debug

```bash
make test-case CASE=enforce/stateless/lua/strict
make debug-case CASE=enforce/stateless/lua/strict
```

**Start here:** breakpoint in `tests/case_runner.py::_run_enforce`, then step into `code_constraints/enforce/stateless.py::check`.

## When to change this case

A red run is a regression until proven otherwise: do not regenerate the baseline to get green. If the requirement genuinely changed, add a new case for the new behaviour and retire this one explicitly. Regenerating (`UPDATE_BASELINES=1 make test-case CASE=enforce/stateless/lua/strict`) produces a diff a human reads line by line, in a commit that changes baselines and nothing else.
