# `forbidden-hazards` — rollback netcode, fixed (C#)

## What this proves

This is the other half of [`../rollback`](../rollback/README.md). It applies the fixes the spec gives, runs the same two rules, and expects **no findings**:

- **`HitFlash`** (spec 10.3): after the yield, the coroutine reads the entity again (`TryGetEntity(Id, out e)`).
- **`AdvanceFrame`** (spec 16): the network thread no longer writes `InputBuffer`. It enqueues packets into a `ConcurrentQueue<Packet>`, and `AdvanceFrame` drains the queue into the buffer in its first step. `effects.yaml` now declares `_inputs` as `single-writer`.

A hazard analysis that only ever says "yes" is useless. This case pins the "no".

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

The inputs are the same as in `../rollback`, except:

| File | Change |
| --- | --- |
| `inputs/src/Game/SceneManager.cs` | a `Packet` struct; a `ConcurrentQueue<Packet> _incoming` field; `AdvanceFrame` starts with `while (_incoming.TryDequeue(out Packet packet)) _inputs.Write(...)` |
| `inputs/src/Net/Receiver.cs` | `OnPacket` calls `_incoming.Enqueue(packet)` instead of `_inputs.Write(...)` |
| `inputs/src/Game/View/EntityViewer.cs` | only the revalidating `HitFlash` |
| `inputs/effects.yaml` | `Game.SceneManager._inputs: { shared: false, guarantee: single-writer }` |

## Expected output

`outputs/effects.json` is `[]`.

## Walkthrough

1. **`HitFlash`.** `e` is defined at `s1` and again after the suspension. Its use at the end reads the second definition, so nothing is held across `w0`.
2. **`AdvanceFrame`.** The other writers of `_inputs` are only `SceneManager`'s own functions: `Net.Receiver` now mutates its queue, not the buffer. `AdvanceFrame` is not `×N`, so no exposure opens. The `single-writer` guarantee would prevent one anyway.
3. **The new step.** `TryDequeue` on the concurrent queue is a mutation of `_incoming`. It reads nothing that a later write depends on.

## Why this proves the code is correct

- **It pins:** that the documented fixes remove the documented hazards, with no leftovers.
- **It would catch:** a held-value analysis that ignores redefinition, or an exposure analysis that ignores the guarantee and the writer set.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/csharp/rollback-fixed
cdec esd Game.SceneManager.AdvanceFrame
```

## When to change this case

Never to make it non-empty: a row here is a false positive.
