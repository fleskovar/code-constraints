# `context-boundaries` — overlays on the rollback component view (C#)

## What this proves

`context-boundaries` turns the overlays of the component view (spec 19.2) into findings. This case is the rollback example of spec 19.6 and checks two of its edges:

- **`unguarded_write` (red).** The network context writes simulation state that has guarantee `none`. This is the lost update of section 16, found without opening an ESD.
- **`held_read` (amber).** A view component reads simulation state and holds the value across a suspension while others can write it. This is the `HitFlash` problem of section 10.3.

The second rule is limited to `contexts: [view]`, to show that option.

**Engine:** effects (`E-` keys)  
**Constraint:** [`context-boundaries`](../../../../../docs/RULES_CATALOGUE.md#context-boundaries)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: csharp` |
| `inputs/rules.yaml` | the contexts `simulation`, `view` and `network`; `no-unguarded-cross-context-writes` (default overlay `unguarded_write`); `view-reads-not-held` (`held_read`, only in context `view`) |
| `inputs/effects.yaml` | the rollback rules file (spec 12.3 / 16) |
| `inputs/src/…` | the rollback sources of [`forbidden-hazards/csharp/rollback`](../../forbidden-hazards/csharp/rollback/README.md) |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `no-unguarded-cross-context-writes` | `Net.Receiver` | `unguarded_write:Net.Receiver->Game.SceneManager._inputs` |
| `view-reads-not-held` | `Game.View.EntityViewer` | `held_read:Game.View.EntityViewer->Game.SceneManager._entities` |

## Walkthrough

`cdec components --scope subsystem:Game` reproduces the edge table of spec 19.6:

```
Game.SceneManager → Game.SceneManager._entities  M    [simulation]
Game.SceneManager → Game.SceneManager._inputs    R,W  [simulation]
Game.View.EntityViewer → Game.SceneManager._entities  R  [view → simulation]  !held_read
Game.View.ViewerRegistry → Game.SceneManager._entities R [view → simulation]
Net.Receiver → Game.SceneManager._inputs         W    [network → simulation]  !unguarded_write
```

1. **`unguarded_write`.** The edge is a W edge from `network` into a lane whose context is `simulation`, and `effects.yaml` gives that lane guarantee `none`. The edge is red.
2. **`held_read`.** `EntityViewer.HitFlash` has a `held_value` hazard on `_entities` (see the `forbidden-hazards` case). The R edge of its class carries the amber overlay.
3. **`ViewerRegistry → _entities`** also crosses from `view` to `simulation`, but it is a read that is never held. It has no overlay.
4. **`SceneManager`'s own writes** stay within `simulation`, so they cross nothing.

## Why this proves the code is correct

- **It pins:** contexts from `rules.yaml`; cross-context detection; guarantees from `resources:`; `held_read` derived from ESD hazards; and the `contexts` filter.
- **It would catch:**
  - same-context writes marked red;
  - plain reads marked amber;
  - a guarantee ignored.

## How to run and debug

```bash
make test-case CASE=effects/context-boundaries/csharp
cdec components --scope subsystem:Game
cdec components --scope context:view --format svg -o view.svg
```

**Start here:** `code_constraints/effects/components.py::_overlays`.

## When to change this case

A red run is a regression until proven otherwise. Spec 19.6 documents this edge table.
