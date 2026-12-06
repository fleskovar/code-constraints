# `trace-agreement` — a traced run of the wallet (spec 14)

## What this proves

This is the acceptance case of phase 7, traces. The wallet of [`forbidden-hazards/python/wallet`](../../../forbidden-hazards/python/wallet/README.md) runs under load with OpenTelemetry. Its spans, laid over the behaviour model:

- **fill an unresolved `?`.** `self.audit.record(...)` calls a plugin injected at run time, so static analysis sees `?`. The trace shows that the call runs `plugins.audit.SqlAudit.record`, which inserts into `audit_log`. The step becomes `W db (audit_log)`, marked observed.
- **promote a possible hazard to observed.** The lost update of `debit` is possible statically. In the trace, another run's `UPDATE wallets` lands inside the 34 ms between this run's read and its write. The hazard gets `evidence: observed`.
- **report the disagreements:**
  - an observed write that no rule predicts (`get_or_load` also writes the cache);
  - the `?` the traces resolve;
  - a predicted emit that no trace shows.

**Engine:** effects (`E-` keys)  
**Constraint:** [`trace-agreement`](../../../../../../docs/RULES_CATALOGUE.md#trace-agreement), and [`forbidden-hazards`](../../../../../../docs/RULES_CATALOGUE.md#forbidden-hazards) with `evidence: observed`  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `traces-agree`: all four categories. `demonstrated-hazards`: `exposure`, `dual_write` and `unobserved_future`, only when the traces demonstrate them |
| `inputs/effects.yaml` | the wallet's library facts, plus `Cache.get_or_load` as `R` on `cache` |
| `inputs/src/shop/handlers/wallet.py` | `WalletService.debit` (with the injected `audit`) and `WalletQueries.balance` |
| `inputs/src/shop/infra/db.py` | stubs for `Pool`, `EventBus` and `Cache` |
| `inputs/traces/load-test.json` | OTLP/JSON: three traces from the service `wallet` |

### The traces

Times are in ms from the start of the trace file.

| Trace | Span | Attributes | Lands on |
| --- | --- | --- | --- |
| `a1…` | `WalletService.debit`, 1–65 | `code.namespace: shop.handlers.wallet.WalletService`, `code.function: debit` | an invocation of `debit` (the runtime module path differs from the model's; class and name match) |
| | `SELECT wallets`, 2–6 | `db.system: postgresql`, `db.operation: SELECT`, `db.sql.table: wallets`, `code.lineno: 17` | s1, by line: `R db (wallets)`, observed |
| | `UPDATE wallets`, 40–45 | `db.operation: UPDATE`, `code.lineno: 21` | s4, by line: `W db (wallets)`, observed |
| | `SqlAudit.record`, 46–55 | `code.namespace: plugins.audit.SqlAudit`, `code.function: record`, in `plugins/audit.py` (not analysed) | s5, by the callee's name: the observed callee |
| | `INSERT audit_log`, under `record` | `db.statement: INSERT INTO audit_log …` (the table comes from the statement) | s5, through `record`: fills the `?` |
| `b2…` | a second `debit`, 11–75 | the same spans, earlier: its `UPDATE wallets` runs 20–25 | `debit`, another invocation |
| `c3…` | `WalletQueries.balance` | `GET` then `SET` on `db.system: redis`, both at line 32 | s1 of `balance`: `GET` matches `R cache`, `SET` matches nothing |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `demonstrated-hazards` | `shop.handlers.WalletService.debit` | `exposure:db:lost_update` |
| `traces-agree` | `shop.handlers.WalletQueries.balance` | `unpredicted:get_or_load:W:cache` |
| `traces-agree` | `shop.handlers.WalletService.debit` | `filled:record:W:db:audit_log` |
| `traces-agree` | `shop.handlers.WalletService.debit` | `unobserved:create_task:E:bus` |

## Walkthrough

1. **The `?` is filled.** s5 `record()` has the static effect `? self (audit)`. Its two invocations show a `SqlAudit.record` span under `debit`. That span's name matches s5's call, so the `INSERT INTO audit_log` under it lands on s5. Enrichment never adds steps. It replaces the `?` with `W db (audit_log)` (provenance `observed`) and records the callee `plugins.audit.SqlAudit.record`. The `filled` row says that a rule in `effects.yaml` would make this static.
2. **The exposure is demonstrated.** In trace `a1`, s1 ends at 6 ms and s4 starts at 40 ms. Trace `b2`'s `UPDATE wallets` (20–25 ms) is another actor's write to the same lane and table, inside that window. The hazard becomes `evidence: observed`, so `demonstrated-hazards` reports it.
3. **The other hazards stay possible.** Nothing failed between the database write and the publish, so the dual write was not demonstrated. The unobserved future is not a window that can be observed. With `evidence: observed`, neither is reported.
4. **Unpredicted.** `effects.yaml` says `get_or_load` only reads. Trace `c3` shows a Redis `SET` on the same line: a write to `cache`, which s1 does not have. That is an error: the rule is wrong.
5. **Unobserved.** s6 publishes to `bus`, and no trace shows a messaging span. The publish runs in a task that nothing instruments, so this is a coverage note, not an error.

```
$ cdec esd shop.handlers.WalletService.debit inputs/src --lang python --config inputs --traces inputs/traces
    s1 await      fetchval()  → row: ?  [R]  — read ← db (wallets) ◉; …  ◉×2
    s4 await      execute()  [W]  — write → db (wallets) ◉; …  ◉×2
    s5 await      record()  [W]  — …; write → db (audit_log) ◉  ◉×2 (plugins.audit.SqlAudit.record)
hazard [error, observed] exposure: Lost update on db (wallets): … Observed: in trace a1a1a1a1,
  another run of shop.handlers.WalletService.debit writes db (wallets) (trace b2b2b2b2) inside
  the 34 ms window s1 → s4.
```

## Why this proves the code is correct

- **It pins:**
  - OTLP/JSON loading;
  - the database semantic conventions, including the table taken from the statement;
  - matching by code location, by function span (with a runtime module path that differs from the model's) and by callee name through a function that is not analysed;
  - filling a `?` without adding a step;
  - promotion by interference across traces;
  - the `evidence: observed` filter;
  - three of the four disagreement categories.
- **It would catch:**
  - spans matched to the wrong step (the `?` or the promotion would move);
  - a hazard promoted without interference (the dual write would appear);
  - an observed effect taken as predicted (the `unpredicted` row would vanish).
- **It does not cover:** `unmatched` spans, dual writes torn by a failure, HTTP and messaging spans, and the architecture view. [`tests/test_traces.py`](../../../../../test_traces.py) does.

## How to run and debug

```bash
make test-case CASE=effects/trace-agreement/python/wallet-traced
cd tests/cases/effects/trace-agreement/python/wallet-traced
cdec esd shop.handlers.WalletService.debit inputs/src --lang python --config inputs --traces inputs/traces
cdec traces inputs/traces --source inputs/src --lang python --config inputs --coverage
```

**Start here:** `code_constraints/effects/traces/enrich.py::TraceIndex._attribute`, then `enrich` and `_interference`.

## When to change this case

A red run is a regression until proven otherwise. `inputs/traces/load-test.json` is plain OTLP/JSON, edited by hand. If you move a line of `wallet.py`, move its `code.lineno` too, or the span turns `unmatched`.
