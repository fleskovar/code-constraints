# `require-guard` — database writes happen inside a transaction (Python)

## What this proves

`require-guard` reads the guard regions of each execution spine. A write to a selected lane must sit inside a guard **of that lane**, such as a lock or a transaction, optionally of a given kind and strength. The case reuses the wallet sources of [`forbidden-hazards/python/wallet`](../../forbidden-hazards/python/wallet/README.md):

- the original `debit` writes `db` outside any transaction;
- the fixed `debit` writes `db` only inside `async with self.db.transaction()`.

**Engine:** effects (`E-` keys)  
**Constraint:** [`require-guard`](../../../../../docs/RULES_CATALOGUE.md#require-guard)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `db-writes-in-transaction`: `lane: db`, `guard: transaction` |
| `inputs/effects.yaml` | `Pool.execute` writes `db` (`sql: true`); `Pool.transaction` is a `transaction` guard on `db` |
| `inputs/src/shop/…` | `WalletService` and `WalletServiceFixed` |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `db-writes-in-transaction` | `shop.handlers.WalletService.debit` | `db:execute()` |

The detail is `lane:step label`. The first unguarded write is reported once per function.

## Walkthrough

1. In `WalletService.debit`, `s4` (`execute()`, `UPDATE wallets`) writes `db`, and no guard region covers it. One row.
2. In `WalletServiceFixed.debit`, the `async with` opens a `guard` region on `db`, of kind `transaction`. The region spans both `execute()` steps, so there is no row.
3. The publish to `bus` is an emit on another lane, which the rule does not select.

## Why this proves the code is correct

- **It pins:** guard regions from library guard rules; the guard kind filter; and lane selection.
- **It would catch:**
  - a guard on another lane accepted;
  - the region's step span computed wrongly, which would flag the fixed version;
  - one row per write instead of one per function.

## How to run and debug

```bash
make test-case CASE=effects/require-guard/python
cdec esd shop.handlers.WalletServiceFixed.debit
```

**Start here:** `code_constraints/lint/rules/hazard_rules.py::RequireGuard`.

## When to change this case

A red run is a regression until proven otherwise.
