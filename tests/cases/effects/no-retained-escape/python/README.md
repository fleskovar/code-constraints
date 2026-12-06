# `no-retained-escape` — a lent handle must not be kept (Python)

## What this proves

`no-retained-escape` states a design rule that types cannot express: "a `Planner` you are handed during `collect` is yours only for that call." The rule finds every function that lets a handle of a listed type outlive the call that received it. By default that covers storing it in a field (`retained`) and sending it to a queue or another thread (`published`).

It uses the collector of spec 18.8, the source of the `forbidden-hazards` collector case. Spec 20.8 names this exact check: "`AuditSystem.collect` fails `planner-not-retained`, at the assignment `self.last_planner = planner`."

**Engine:** effects (`E-` keys)  
**Constraint:** [`no-retained-escape`](../../../../../docs/RULES_CATALOGUE.md#no-retained-escape)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `planner-not-retained`: `of: [game.Planner]`, with the default `escape: [retained, published]` |
| `inputs/src/game/planner.py` | `Planner`, `SpawnSystem` and `AuditSystem` |

### Why each element is there

| Element | Escape of a `Planner` handle | Fails? |
| --- | --- | --- |
| `AuditSystem.collect` | `self.last_planner = planner` is **retained** | yes |
| `SpawnSystem.collect` | uses `planner.commands` during the call only | no |
| `Planner.plan` | passes `self` to `collect` as an **argument** | no (`argument` is not in the default list) |
| `Planner.__init__` | keeps `systems`, a `list[System]`, not a `Planner` | no (wrong type) |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `planner-not-retained` | `game.AuditSystem.collect` | `retained:game.Planner:planner` |

The detail is `escape:type:what`. `what` is the parameter or local that escaped.

## Walkthrough

1. The walker records each escape of a parameter or local: its kind, its holder, and the line of the assignment.
2. The rule resolves the type of the escaped value from the parameter annotation `planner: Planner`. It keeps the escape when that type matches `of`.
3. Only `AuditSystem.collect` has a `retained` escape of a `game.Planner`.

## Why this proves the code is correct

- **It pins:** retention through a field assignment; type matching through annotations; and the default escape kinds.
- **It would catch:**
  - `SpawnSystem` reported because it *uses* the handle;
  - `plan` reported for passing `self`;
  - the constructor's own fields reported.

## How to run and debug

```bash
make test-case CASE=effects/no-retained-escape/python
cdec components --scope neighbourhood:game.Planner.plan   # the ◆ holds edge
```

**Start here:** `code_constraints/lint/rules/owner_rules.py::NoRetainedEscape.check`.

## When to change this case

A red run is a regression until proven otherwise.
