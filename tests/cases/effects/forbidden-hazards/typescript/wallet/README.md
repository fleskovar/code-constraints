# `forbidden-hazards` — a lost update behind an await (spec 11.2, TypeScript)

## What this proves

This is spec 11.2's `WalletService.debit`, verbatim, run through the TypeScript walker. It is the acceptance case for its three documented hazards:

- the **lost update**, a read-compute-write across awaits in a `×N` handler on a `READ COMMITTED` table;
- the **unobserved future** of `void this.bus.publish(...)`;
- the **dual write** of the database and the bus.

The fix in the same file, `WalletServiceFixed`, reports none of them. The Python port of the same example is [`../../python/wallet`](../../python/wallet/README.md). Both cases expect the same rows.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards)  
**Language:** TypeScript  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: typescript` |
| `inputs/rules.yaml` | `handlers-safe`: in `shop.handlers.**`, forbid `exposure`, `unobserved_future` and `dual_write` |
| `inputs/effects.yaml` | `EventBus.publish` as `E` on the queue lane `bus`; `db` at `READ COMMITTED`; both `debit` methods `×N` |
| `inputs/src/shop/infra/bus.ts` | the `EventBus` interface: `publish(event): Promise<void>` |
| `inputs/src/shop/handlers/errors.ts` | `InsufficientFunds extends Error` |
| `inputs/src/shop/handlers/wallet.ts` | `WalletService` (the bug) and `WalletServiceFixed` (the fix) |

`Pool` comes from `pg`, which is not in the source tree. Its `query` is classified by the default `node-postgres` pack: `sql: true` on lane `db`, returning a promise. The receiver's type comes from the constructor parameter property `private readonly db: Pool`.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `const { rows } = await this.db.query("SELECT …")` | **R** on `db`, target `wallets`; a destructured binding defined by the awaiting step |
| `const balance = Number(rows[0].balance)` | `Number` is pure, so this is a `plain` step; `balance` depends on `rows` |
| `if (balance < amount) throw new InsufficientFunds(walletId)` | the exception's construction folds into its `raise` step |
| `await this.db.query("UPDATE … $1", [balance - amount, …])` | **W** on `db`, using `balance`: the write that loses updates |
| `void this.bus.publish({...})` | a promise-returning call that is neither awaited nor returned: an `async_call` whose pending window never closes |
| `WalletServiceFixed.debit` | one data-modifying CTE: `WITH debited AS (UPDATE … AND balance >= $1 RETURNING id) INSERT INTO outbox …`, then a `rowCount` check |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `dual_write:bus` |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `exposure:db:lost_update` |
| `handlers-safe` | `shop.handlers.WalletService.debit` | `unobserved_future:bus` |

There are no rows for `WalletServiceFixed.debit`.

## Walkthrough

`cdec esd shop.handlers.WalletService.debit` reproduces the table in spec 11.2:

```
s0 entry       debit(walletId, amount)
s1 await       query()  → rows   [R]  read ← db (wallets)          suspension (event loop: settles (microtask))
s2 plain       const balance = Number(rows[0].balance)             resume
s3 raise       throw new InsufficientFunds(walletId)               (then of balance < amount)
s4 await       query()           [W]  write → db (wallets)         suspension
s5 async_call  publish()         [E]  emit → bus                   pending, never awaited
exposure on db: s1 → s4 (lost_update)
```

1. **Exposure, lost update (error).** `s4` writes `db` using `balance`, which depends on `rows`, which `s1` read from `db (wallets)`. `READ COMMITTED` does not prevent a lost update. The handler is `×N`, so another instance of itself is a writer.
2. **Unobserved future (warning).** `publish` returns a promise (the `EventBus` interface says so). `void` discards it, so its rejection is lost.
3. **Dual write (warning).** `s4` writes `db` and `s5` emits on `bus`, and no atomic scope covers both.

The fix has one step, `s1 await query() [W] write → db (wallets)`:

- **No exposure.** The CTE is classified W on `wallets`, the first table it modifies, and nothing is read into a local first.
- **No dual write.** The event goes to `outbox` in the same statement, on the same `db` lane.
- **No future.** Nothing is fired and forgotten.

## Why this proves the code is correct

- **It pins:**
  - receiver types from constructor parameter properties, matched against a library pack (`Pool.query`);
  - interface dispatch to a project file through a relative import (`../infra/bus`);
  - promise detection from a declared `Promise<…>` return type;
  - `void` as an unobserved future;
  - destructured `const { rows } = await …` as a definition of the awaiting step;
  - `sql: true` on a data-modifying `WITH`.
- **It would catch:**
  - an unawaited promise treated as finished;
  - a lost `Pool` type (no `db` effects, so no exposure);
  - a `WITH … UPDATE` classified as a read (a spurious exposure in the fix);
  - a destructured await result counted as held.
- **It does not cover:** `Promise.all` joins, `.catch` handlers or `for await`; [`tests/test_typescript_effects.py`](../../../../../test_typescript_effects.py) does.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-hazards/typescript/wallet
cd tests/cases/effects/forbidden-hazards/typescript/wallet/inputs
cdec esd shop.handlers.WalletService.debit src --lang typescript --config .
cdec esd shop.handlers.WalletServiceFixed.debit src --lang typescript --config .
```

**Start here:** `code_constraints/typescript/esd.py::_Spine.call` (the pending window) and `code_constraints/effects/hazards.py::_exposures`.

## When to change this case

A red run is a regression until proven otherwise. Spec 11.2 documents these three findings and their fix.
