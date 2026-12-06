# `max-spine-steps` — a handler's spine stays short (Python)

## What this proves

`max-spine-steps` counts the steps of a function's execution spine, entry included. The count follows suspensions, raises and returns, and folds calls that do nothing visible. That makes it a better readability bound than line count, and it agrees with what `cdec esd` draws. The case reuses the wallet sources, with `max: 5`.

**Engine:** effects (`E-` keys)  
**Constraint:** [`max-spine-steps`](../../../../../docs/RULES_CATALOGUE.md#max-spine-steps)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `short-handlers`: `in: [shop.handlers.**]`, `max: 5` |
| `inputs/effects.yaml` | the wallet library facts |
| `inputs/src/shop/…` | `WalletService` and `WalletServiceFixed` |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `short-handlers` | `shop.handlers.WalletService.debit` | `steps` |

## Walkthrough

| Function | Spine | Steps | Fails? |
| --- | --- | --- | --- |
| `WalletService.debit` | `s0` entry, `s1` await `fetchval`, `s2` `balance = int(row)`, `s3` raise, `s4` await `execute`, `s5` `create_task(publish)` | 6 | yes |
| `WalletServiceFixed.debit` | `s0` entry, `s1` `transaction()`, `s2` await `execute`, `s3` raise, `s4` await `execute` | 5 | no |
| `__init__` methods | entry and the field assignments | ≤ 3 | no |
| `InsufficientFunds` | no methods | none | no |

The `async with` is not a step of its own. It opens a guard region around the steps it contains.

## Why this proves the code is correct

- **It pins:** the step count of the drawn spine, the inclusive bound, and the `in` selector.
- **It would catch:** an off-by-one at the bound, which would flag the fixed version, or a count that includes region markers.

## How to run and debug

```bash
make test-case CASE=effects/max-spine-steps/python
cdec esd shop.handlers.WalletService.debit
```

**Start here:** `code_constraints/lint/rules/hazard_rules.py::MaxSpineSteps`.

## When to change this case

When a deliberate change to step folding changes a count. Update the table above with it.
