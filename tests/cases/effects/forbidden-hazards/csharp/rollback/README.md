# `forbidden-hazards` — rollback netcode: `HitFlash` and `AdvanceFrame` (C#)

## What this proves

This is the Phase 5 acceptance case for the two C# examples of the spec:

- **`HitFlash`** (spec 10.3) is a Unity coroutine. It reads an entity, yields for 0.1 s, then uses what it read. A rollback may have rewritten the entity in the meantime: a **held value**.
- **`AdvanceFrame`** (spec 16) is the simulation step. It reads the confirmed remote input, then marks it confirmed. The network thread can write the same buffer in between: a **lost update**.

`HitFlashFixed` reads the entity again after the yield, and reports nothing. The fixed `AdvanceFrame` is in the sibling case [`../rollback-fixed`](../rollback-fixed/README.md).

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: csharp` |
| `inputs/rules.yaml` | the `contexts:` of spec 19.6, and two rules: `viewers-revalidate` (`held_value` in `context:view`) and `frame-is-safe` (`exposure` in `AdvanceFrame`) |
| `inputs/effects.yaml` | the rules file of spec 12.3 / 16, described below |
| `inputs/src/Game/SceneManager.cs` | `SceneManager` with `AdvanceFrame`, `Restore`, `Tick` and `TryGetEntity`; `InputBuffer`; the value types |
| `inputs/src/Game/View/EntityViewer.cs` | `HitFlash`, `HitFlashFixed` and `ViewerRegistry.Reconcile` |
| `inputs/src/Net/Receiver.cs` | `OnPacket`, which writes the input buffer from the network thread |

`effects.yaml` contains:

- the `unity` pack (`WaitForSeconds` suspends, and `material.SetFloat` mutates);
- `TryGetEntity` as **R** on `Game.SceneManager._entities`;
- the `InputBuffer` reads, and `MarkConfirmed`/`Write` as **W**, on `Game.SceneManager._inputs`;
- both lanes as shared with guarantee `none`;
- `HitFlash` and `HitFlashFixed` at multiplicity `N`.

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `frame-is-safe` | `Game.SceneManager.AdvanceFrame` | `exposure:Game.SceneManager._inputs:lost_update` |
| `viewers-revalidate` | `Game.View.EntityViewer.HitFlash` | `held_value:Game.SceneManager._entities` |

## Walkthrough

### `HitFlash`

```
s1 call   TryGetEntity()  → e     read ← Game.SceneManager._entities
s3 call   SetFloat()              mutate → material
s4 yield  WaitForSeconds(0.1f)    suspension w0 (unity runner)
s5 call   SetFloat()              resume; uses e.Invulnerable
```

1. `e` is defined at `s1` from a read of `_entities` (the `out` argument counts as a definition), and used at `s5`, after the suspension `w0`.
2. Other writers of `_entities` exist: `AdvanceFrame`, `Restore` and `Tick` (from the effect index). Constructors are excluded. The hazard is therefore an **error**, not the `×N`-only warning.
3. `HitFlashFixed` assigns `e` again with `TryGetEntity(Id, out e)` after the yield. That redefinition revalidates `e`, so it reports nothing.
4. `ViewerRegistry.Reconcile` reads `_entities` but never suspends. It reports nothing.

### `AdvanceFrame`

```
s1 call  LatestConfirmed() → confirmed   read ← _inputs
s2 call  Remote()          → remote      read ← _inputs
s3 call  Predicted()                     read ← _inputs
s4 call  MarkConfirmed()                 write → _inputs   (uses confirmed, remote)
exposure on _inputs: s2 → s4 (lost_update)
```

1. `s4` writes `_inputs` with values that depend on reads of `_inputs`. The latest such read is `s2`, so the exposure window is `s2 → s4`.
2. `Net.Receiver.OnPacket` also writes `_inputs`. The guarantee is `none`, and no guard covers the window. That is a lost update (**error**).
3. `Restore` and `Tick` mutate `_entities`, `_frame` and `_ring`, which are owned by `SceneManager` itself. No exposure applies, because no other writer exists.

## Why this proves the code is correct

- **It pins:**
  - coroutine suspensions from the Unity pack;
  - `out` arguments as definitions;
  - writers from the effect index (constructors excluded);
  - revalidation by redefinition;
  - exposure windows chosen by the definition-use chain.
- **It would catch:**
  - `HitFlashFixed` flagged;
  - `Reconcile` flagged;
  - a constructor counted as a writer;
  - an exposure that ignores the other writer.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/csharp/rollback
cdec esd Game.View.EntityViewer.HitFlash
cdec esd Game.SceneManager.AdvanceFrame
```

**Start here:** `code_constraints/effects/hazards.py::_held_values` and `::_exposures`.

## When to change this case

Only together with [`../rollback-fixed`](../rollback-fixed/README.md), which must stay empty.
