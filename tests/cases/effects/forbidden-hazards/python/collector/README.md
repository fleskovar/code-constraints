# `forbidden-hazards` — the collector that retains its planner (Python)

## What this proves

This is the collector example of spec 18.8, and the Phase 3 acceptance case: it reports **exactly its three findings**. `Planner.plan` hands `self` to every system so each can add commands. One system keeps the handle, and also bumps a counter that the planner overwrites a line later. No single file shows either problem, but the execution spine of `plan` shows both:

- the escape of `self` into `collect`;
- the writes made through that handle;
- the owner's later write.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`  
**C# twin:** [`../../csharp/collector`](../../csharp/collector/README.md)

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | one rule, `planner-is-safe`, on `game.Planner.plan`, forbidding `retained_escape`, `overwritten_effect` and `wide_handle` |
| `inputs/src/game/planner.py` | `Planner`, the `System` base class, `SpawnSystem` and `AuditSystem` |

There is no `effects.yaml`, because every function here is owned code: its effects are inferred, not declared.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `Planner.plan` | clears `commands`, calls `s.collect(self, frame)` for each system, then sets `count`. The focal function |
| `self.systems: list[System]` | the loop target. Class-hierarchy analysis resolves `s.collect` to both overrides |
| `SpawnSystem.collect` | appends to `planner.commands`. A write through the handle, which is what the planner asked for |
| `AuditSystem.collect` | `self.last_planner = planner` **retains** the handle; `planner.count += 1` writes a field the owner overwrites |
| `Spawn`, `Command` | plain values, so the walker has real constructors to resolve |

## Expected output

`outputs/effects.json`:

| rule | element | detail |
| --- | --- | --- |
| `planner-is-safe` | `game.Planner.plan` | `overwritten_effect:self:count` |
| `planner-is-safe` | `game.Planner.plan` | `retained_escape:AuditSystem` |
| `planner-is-safe` | `game.Planner.plan` | `wide_handle:self` |

The detail is `kind:lane:target`, where the target is the field or anomaly when there is one. Messages, steps and line numbers are not part of the key.

## Walkthrough

`cdec esd game.Planner.plan`:

```
s1 plain   self.commands.clear()            mutate → self (commands)
  ┌ loop self.systems
s2 call    collect()                        call → systems ◆retained;
                                            mutate → self (commands) via SpawnSystem;
                                            mutate → self (count)    via AuditSystem
  └
s3 plain   self.count = len(self.commands)  mutate → self (count)
s4 return  return self.commands
retained: AuditSystem holds self from s2 (self.last_planner)
```

1. **Escape.** `s2` passes `self` to an owned callee, so the spine adds one collaborator lane per override: `SpawnSystem` and `AuditSystem`. The effects each override has on its `planner` parameter come back as messages `via` that lane. `AuditSystem.collect` stores the parameter in a field, so the call carries `◆retained` and a retention window opens.
2. **`retained_escape` (warning).** A retention window exists, so the hazard is reported. `AuditSystem` can now write `Planner.count` at any time, not only during `plan`.
3. **`overwritten_effect` (warning).** `AuditSystem` writes `count` at `s2`. The owner writes `count` at `s3`, and nothing reads `count` in between. The collaborator's write is lost.
4. **`wide_handle` (info).** The collaborators receive all of `Planner` (`systems`, `commands`, `count`) but change only `commands` and `count`. A narrower interface would say so.
5. **Not reported.** `SpawnSystem`'s write to `commands` is not overwritten: `s3` *reads* `commands` before writing `count`. Writes of `last_planner` are the collaborator's own state.

## Why this proves the code is correct

- **It pins:** collaborator lanes per override; `via` messages; retention windows; and the three owner-state hazards, each reported exactly once.
- **It would catch:**
  - a lost `via` (no overwritten row);
  - retention not detected (no retained row);
  - a duplicate hazard per override;
  - `SpawnSystem`'s write reported as overwritten.
- **It does not cover:** `reentrant_partial_state`, which needs a collaborator that calls back into the owner.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/python/collector
cdec esd game.Planner.plan
cdec components --scope neighbourhood:game.Planner.plan
```

**Start here:** `code_constraints/effects/owner.py::escaped_handles`, then `code_constraints/effects/hazards.py`.

## When to change this case

A red run is a regression until proven otherwise. Spec 18.8 documents exactly these three findings.
