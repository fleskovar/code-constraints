# `writers-only` — who may write the input buffer (C#)

## What this proves

"Only the simulation writes inputs" is a statement about every writer in the codebase. A layer rule cannot see it: `Net.Receiver` may legitimately reference `InputBuffer`. The effect index sees the *write*. This case is the rollback example of spec 16, with:

- one rule that fails, because the network thread writes `_inputs`;
- one rule that passes, because only the simulation writes `_entities`.

**Engine:** effects (`E-` keys)  
**Constraint:** [`writers-only`](../../../../../docs/RULES_CATALOGUE.md#writers-only)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: csharp` |
| `inputs/rules.yaml` | `inputs-single-writer` (`allow: [Game.SceneManager]`, a class glob) and `entities-owned-by-simulation` (`allow: [Game.SceneManager.*]`, a function glob) |
| `inputs/effects.yaml` | `MarkConfirmed` and `Write` are **W** on `Game.SceneManager._inputs`; `TryGetEntity` is **R** on `_entities` |
| `inputs/src/…` | the rollback sources of [`forbidden-hazards/csharp/rollback`](../../forbidden-hazards/csharp/rollback/README.md) |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `inputs-single-writer` | `Net.Receiver.OnPacket` | `W:Game.SceneManager._inputs` |

## Walkthrough

| Lane | Direct writers (`cdec effects who-writes`) | Allowed? |
| --- | --- | --- |
| `Game.SceneManager._inputs` | `SceneManager.AdvanceFrame` (`MarkConfirmed`) | yes: its class is `Game.SceneManager` |
| | `Net.Receiver.OnPacket` (`Write`) | **no** |
| `Game.SceneManager._entities` | `SceneManager.Restore`, `SceneManager.Tick` | yes: their names match `Game.SceneManager.*` |

1. Only **direct** writers count. `AdvanceFrame` also writes `_entities` through `Restore` and `Tick`, but the rule names the function that performs the write.
2. `allow` matches either the function's qualified name or its class.
3. `ViewerRegistry.Reconcile` reads `_entities` and is not a writer.

## Why this proves the code is correct

- **It pins:** library-declared writes on canonical lanes; direct writers only; and both forms of `allow`.
- **It would catch:**
  - a transitive caller reported, which would duplicate `AdvanceFrame` rows;
  - a reader reported;
  - a class glob that does not match the methods of the class.

## How to run and debug

```bash
make test-case CASE=effects/writers-only/csharp
cdec effects who-writes Game.SceneManager._inputs
```

**Start here:** `code_constraints/lint/rules/owner_rules.py::WritersOnly.check`.

## When to change this case

A red run is a regression until proven otherwise.
