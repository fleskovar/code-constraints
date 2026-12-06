# `forbidden-hazards` — a lost update behind an await (Python port of `WalletService`)

## What this proves

Spec 11.2's `WalletService.debit` is TypeScript. This case ports the example line for line to Python `asyncio`; the original runs through the TypeScript walker in [`../../typescript/wallet`](../../typescript/wallet/README.md), with the same expected rows. It pins three documented hazards:

- the **lost update**, a read-compute-write across awaits in a `×N` handler on a `READ COMMITTED` table;
- the **unobserved future** of a fire-and-forget publish;
- the **dual write** of the database and the bus.

The fixed version in the same file reports none of them.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `handlers-safe`: in `shop.handlers.**`, forbid `exposure`, `unobserved_future` and `dual_write` |
| `inputs/effects.yaml` | the library facts of spec 12.3, written for Python |
| `inputs/src/shop/infra/db.py` | stubs for `Pool`, `Transaction` and `EventBus`, so calls resolve |
| `inputs/src/shop/handlers/wallet.py` | `WalletService` (the bug) and `WalletServiceFixed` (the fix) |

`effects.yaml` declares:

- `Pool.fetchval` and `Pool.execute` with `sql: true`. The first keyword of the literal decides R or W, and the table becomes the target.
- `Pool.transaction` as a `transaction` guard on `db`.
- `EventBus.publish` as `E` on the queue lane `bus`.
- `db` as a shared resource with guarantee `READ COMMITTED`.
- Both `debit` methods as `×N`, because they are HTTP handlers.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `row = await self.db.fetchval("SELECT …")` | **R** on `db`, target `wallets`. The read the update depends on |
| `balance = int(row)` | the value flows to `balance` through a definition chain |
| `await self.db.execute("UPDATE … $1", balance - amount, …)` | **W** on `db`, using `balance`. The write that loses updates |
| `asyncio.create_task(self.bus.publish(...))` | an `async_call` whose pending window is never joined |
| `WalletServiceFixed.debit` | one atomic `UPDATE … SET balance = balance - $1 … AND balance >= $1`, plus an outbox `INSERT`, in one transaction |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `dual_write:bus` |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `exposure:db:lost_update` |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `unobserved_future:bus` |

There are no rows for `WalletServiceFixed.debit`.

## Walkthrough

`cdec esd shop.handlers.WalletService.debit` matches the table in spec 11.2:

```
s1 await       fetchval()   → row     read ← db (wallets)      suspension w0
s2 plain       balance = int(row)     resume
s3 raise       raise InsufficientFunds(wallet_id)               (then of balance < amount)
s4 await       execute()              write → db (wallets)     suspension w1
s5 async_call  create_task(publish)   emit → bus               pending, never awaited
exposure on db: s1 → s4 (lost_update)
```

1. **Exposure, lost update (error).** `s4` writes `db` using `balance`, which depends on `row`, which `s1` read from `db (wallets)`. Nothing guards `s1…s4`. `READ COMMITTED` does not prevent a lost update; `SERIALIZABLE` or `REPEATABLE READ` would. The handler is `×N`, so another instance of itself is a writer.
2. **Unobserved future (warning).** The task created at `s5` is never awaited, so its failure is lost.
3. **Dual write (warning).** `s4` writes `db` and `s5` emits on `bus`, and no atomic scope covers both.
4. **No `held_value`.** `row` is defined *by* the awaiting step. Its value arrives when the suspension ends, so it is not held across one.

The fix, `WalletServiceFixed.debit`, works like this:

- **No exposure.** The `UPDATE` computes from the row itself, so no local carries a read into a write.
- **No dual write.** The event goes to `outbox`, the same `db` lane, inside the transaction. A relay publishes it.
- **No future.** Nothing is fired and forgotten.

It does still show a `held_resource` warning: the transaction is held across its awaits. That is a deliberate trade-off this rule does not list.

## Why this proves the code is correct

- **It pins:**
  - `sql: true` classification;
  - definition-use chains across awaits;
  - the guarantees that prevent a lost update;
  - pending windows that are never joined;
  - dual writes across resource and queue lanes;
  - the fix removing exactly these hazards.
- **It would catch:**
  - `READ COMMITTED` treated as safe;
  - a lost `uses` chain (no exposure row);
  - an await result counted as held (a spurious `held_value`, if listed);
  - `create_task` treated as joined.
- **It does not cover:** the TypeScript walker; see `../../typescript/wallet`.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/python/wallet
cdec esd shop.handlers.WalletService.debit
cdec esd shop.handlers.WalletServiceFixed.debit
```

**Start here:** `code_constraints/effects/hazards.py::_exposures`.

## When to change this case

A red run is a regression until proven otherwise. Spec 11.2 documents these three findings and their fix.
