# `max-writers` — fan-in on owner state (Python)

## What this proves

`max-writers` counts the distinct **components** that write a lane, across the whole codebase. Spec 19.7 calls the collector's fan-in "invisible in any single file": two components plus the owner write `Planner`'s fields. This case makes that smell a finding.

**Engine:** effects (`E-` keys)  
**Constraint:** [`max-writers`](../../../../../docs/RULES_CATALOGUE.md#max-writers)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `planner-state-single-writer`: `lane: "game.Planner.*"`, `max: 1` |
| `inputs/src/game/planner.py` | the collector of spec 18.8 |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `planner-state-single-writer` | `game.Planner.commands` | `writers:2` |
| `planner-state-single-writer` | `game.Planner.count` | `writers:2` |

The element is the lane. The detail is the writer count.

## Walkthrough

`cdec components`, restricted to the lanes the rule selects:

| Edge | Kind | Evidence |
| --- | --- | --- |
| `game.Planner` → `game.Planner.commands` | M | `plan:20` (`clear`) |
| `game.SpawnSystem` → `game.Planner.commands` | M | `collect:33` (`append`) |
| `game.Planner` → `game.Planner.count` | M | `plan:23` |
| `game.AuditSystem` → `game.Planner.count` | M | `collect:42` (`+= 1`) |

1. Edges come from each function's **direct** effects, attributed to the function's class.
2. `Planner.__init__` also writes `systems`, `commands` and `count`, but constructor self-writes are initialisation, not interaction. So `game.Planner.systems` has no writer edge at all.
3. `commands` has two writers and `count` has two. Each is above `max: 1`.

## Why this proves the code is correct

- **It pins:** writers counted per component (not per function); the exclusion of constructors; and lane globs.
- **It would catch:**
  - constructors counted, which would add a row for `systems`;
  - transitive effects counted as writers, which would make `Planner` a writer through `collect`;
  - duplicate rows per function.

## How to run and debug

```bash
make test-case CASE=effects/max-writers/python
cdec effects who-writes "game.Planner.*"
```

**Start here:** `code_constraints/lint/rules/interaction_rules.py::MaxWriters.check`.

## When to change this case

A red run is a regression until proven otherwise.
