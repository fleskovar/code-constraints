# `forbidden-hazards` — the collector that retains its planner (C#)

## What this proves

This is the C# twin of [`../../python/collector`](../../python/collector/README.md), the collector example of spec 18.8. The same three findings come out of the C# walker. The differences are in how C# expresses the same design:

- an interface `ISystem` instead of a base class;
- `foreach` over a `List<ISystem>`;
- implicit `this` in `Commands.Clear()` and `Count = …`;
- `planner.Count += 1` on an `int` field.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** C#  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: csharp` |
| `inputs/rules.yaml` | `planner-is-safe` on `Game.Planner.Plan`, forbidding `retained_escape`, `overwritten_effect` and `wide_handle` |
| `inputs/src/Game/Planner.cs` | `Planner`, `ISystem`, `SpawnSystem` and `AuditSystem` |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `ISystem.Collect` | an interface method. Dispatch resolves to every implementation |
| `SpawnSystem.Collect` | `planner.Commands.Add(...)`. A write through the handle |
| `AuditSystem.Collect` | `_lastPlanner = planner` retains the handle; `planner.Count += 1` is overwritten by the owner |
| `Count` (an `int`) | a value-type field. Writing it is an effect on the owner; the `int` itself is not an object lane |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `planner-is-safe` | `Game.Planner.Plan` | `overwritten_effect:self:Count` |
| `planner-is-safe` | `Game.Planner.Plan` | `retained_escape:AuditSystem` |
| `planner-is-safe` | `Game.Planner.Plan` | `wide_handle:self` |

## Walkthrough

```
s1 plain   Commands.Clear()          mutate → self (Commands)
s2 call    Collect()                 call → _systems ◆retained;
                                     mutate → self (Commands) via SpawnSystem;
                                     mutate → self (Count)    via AuditSystem
s3 plain   Count = Commands.Count;   mutate → self (Count)
s4 return  return Commands
```

The reasoning is the same as in the Python case:

- **retained:** `_lastPlanner = planner`;
- **overwritten:** `Count` at `s2` is overwritten at `s3` with no read between;
- **wide handle:** all of `Planner` is passed, but only `Commands` and `Count` change.

`Commands` is read at `s3` (`Commands.Count`), so `SpawnSystem`'s write is not overwritten.

## Why this proves the code is correct

- **It pins:** parity between the two walkers on the owner-state hazards.
- **It would catch:**
  - interface dispatch not reaching the implementations;
  - implicit-`this` writes not attributed to `self`;
  - `Count += 1` misread as a mutation of an `int` object.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/csharp/collector
cdec esd Game.Planner.Plan
```

**Start here:** `code_constraints/csharp/esd.py`, then `code_constraints/effects/owner.py`.

## When to change this case

Only together with the Python twin. The two must report the same three kinds.
