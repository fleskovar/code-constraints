# `@effects` — a declared effect signature that cannot drift (Python)

## What this proves

`@effects(reads=..., writes=..., emits=..., nondeterministic=...)` states what a function does. The inferred transitive summary is compared with the declaration in both directions:

- **undeclared**: the function does something the tag does not list;
- **stale**: the tag lists something the function no longer does.

The case also shows how a project describes its own infrastructure. `inputs/effects.yaml` gives the stub client `orders.Bus.publish` an **E** effect, with the topic taken from the call's first literal argument.

**Engine:** B — conformance — `tag-conformance`. `@effects` is checked whenever the tag is present.  
**Constraint:** [`effects`](../../../../../../docs/RULES_CATALOGUE.md#effects)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_enforce`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine, language and `analysis: effects` |
| `inputs/effects.yaml` | one project rule: `orders.Bus.publish` emits on `topic:{arg0}` |
| `inputs/src/orders/bus.py` | the stub bus client; its body is `...` |
| `inputs/src/orders/service.py` | three tagged methods |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `effects.yaml` rule | a rule on a **project** function replaces its body. `{arg0}` renders the first literal argument into the lane |
| `log = logging.getLogger(__name__)` | a module-level logger. The stdlib pack's `returns: logging.Logger` types it, so `log.warning` is W on `log` |
| `OrderService.place` | emits `topic:orders.placed`, which `topic:orders.*` covers. Silent |
| `OrderService.cancel` | also logs. **Undeclared W on `log`** |
| `OrderService.archive` | declares `writes=["files"]` but writes no file. **Stale W `files`** |

## Expected output

`outputs/findings.json`. The detail is `function:undeclared:kind:lane` or `function:stale:kind:glob`.

```json
[
  {"detail": "archive:stale:W:files",   "element": "orders.OrderService", "rule": "effects"},
  {"detail": "cancel:undeclared:W:log", "element": "orders.OrderService", "rule": "effects"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

1. Each declared list is a set of lane globs. `writes` covers both W and M.
2. **Undeclared**: every inferred `(kind, lane)`, other than `?`, must match a glob in its kind's list. N is allowed only by `nondeterministic=True`.
3. **Stale**: every declared glob must match at least one inferred lane of its kind.

| Method | Inferred | Declared | Rows |
| --- | --- | --- | --- |
| `place` | E `topic:orders.placed` | emits `topic:orders.*` | — |
| `cancel` | W `log`, E `topic:orders.cancelled` | emits `topic:orders.*` | `cancel:undeclared:W:log` |
| `archive` | E `topic:orders.archived` | emits `topic:orders.*`, writes `files` | `archive:stale:W:files` |

## Why this proves the code is correct

- **It pins:** both directions of the comparison; glob matching on lanes; project rules overriding project stubs; lane templates; and typing of module-level singletons through `returns:`.
- **It would catch:** a regression that matched lanes exactly instead of as globs (`place` would fail), one that stopped applying project rules to project functions (every method would go stale on E), or one that lost the logger's type (`cancel` would go silent).
- **It does not cover:** `nondeterministic`, or `reads`. Both follow the same two rules.

## How to run and debug

```bash
make test-case CASE=enforce/effects/python/effects
```

**Start here:** `code_constraints/effects/conformance.py::_declared_effects`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
