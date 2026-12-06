# `@pure` — no effects, and no unknowns (Python)

## What this proves

`@pure` is the strictest behavioural tag. The function's transitive summary must be **empty**, and any call the analysis cannot resolve counts as an effect (`?`). That is the difference from `@no_side_effects`: there an unknown call is silent, because unknown is never a violation by default. A function tagged `@pure` has asked for proof.

**Engine:** B — conformance — `tag-conformance` with `analysis: effects`. `@pure` is checked whenever the tag is present, under either analysis.  
**Constraint:** [`pure`](../../../../../../docs/RULES_CATALOGUE.md#pure)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/src/calc/maths.py` | four tagged module functions and one untagged helper |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `norm` | `sum`, `**`, a generator, and the effect-free helper `_square`. Silent |
| `jitter` | `random.random()`, which the stdlib pack marks N. **N on `ambient`** |
| `scale` | `xs[i] = …` writes into the caller's list. **M on `param:xs`** |
| `apply` | `fn(x)`, where `fn` is an untyped parameter. **Unresolved, `?`** |

## Expected output

`outputs/findings.json`. Module functions have no class, so `element` is the function's qualified name. The detail is `function:kind:lane`, and an unknown is `?:?`.

```json
[
  {"detail": "apply:?:?",        "element": "calc.maths.apply",  "rule": "pure"},
  {"detail": "jitter:N:ambient", "element": "calc.maths.jitter", "rule": "pure"},
  {"detail": "scale:M:param:xs", "element": "calc.maths.scale",  "rule": "pure"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. The summary of a function is its direct effects plus its callees' summaries, with callee parameters remapped to the caller's arguments.
2. A call that resolves to nothing — no project function, no library rule, no pure builtin — adds `?`.
3. `@pure` fails once for each `(kind, lane)` in the summary, `?` included. `allow` globs are honoured, as for `@no_side_effects`.

| Function | Summary | Rows |
| --- | --- | --- |
| `norm` | `_square` has none; `sum` is a pure builtin | — |
| `jitter` | N (`random.*`) | `jitter:N:ambient` |
| `scale` | M on parameter `xs` | `scale:M:param:xs` |
| `apply` | `?` from `fn(x)` | `apply:?:?` |

## Why this proves the code is correct

- **It pins:** that `@pure` rejects unknowns, that pure builtins and effect-free project helpers are accepted, and that element-wise writes into a parameter are mutation.
- **It would catch:** a regression that treated an unresolved call as pure (which would silently weaken every `@pure`), or one that dropped subscript assignment.
- **It does not cover:** exceptions. Raising is not an effect in this model.

## How to run and debug

```bash
make test-case CASE=enforce/pure/python/effects
```

**Start here:** `code_constraints/effects/conformance.py::_side_effects` with `tag == "pure"`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
