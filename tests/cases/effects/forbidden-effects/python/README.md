# `forbidden-effects` — a layer must not do I/O, however it is reached (Python)

## What this proves

`forbidden-effects` is the behavioural counterpart of the dependency rules. A layer rule can forbid the domain from *mentioning* the network package. This rule forbids the domain from *doing* network I/O, including through an injected collaborator, a helper, or a chain of calls.

The case uses both kinds of selector:

- a glob over qualified names: `shop.domain.**`;
- an execution context, `context:ui`, declared under `contexts:` in `rules.yaml`.

It also shows `unknown: true`, which turns unresolved calls into findings.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-effects`](../../../../../docs/RULES_CATALOGUE.md#forbidden-effects)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | a `contexts:` map and two `forbidden-effects` rules |
| `inputs/src/shop/infra/repo.py` | `PriceFeed`, which talks HTTP through `requests` |
| `inputs/src/shop/domain/pricing.py` | the domain service under the first rule |
| `inputs/src/shop/ui/page.py` | the UI under the second rule |

The `python-stdlib` and `requests` starter packs supply the library facts:

- `requests.get` is **R** on `http`;
- `requests.post` is **W** on `http`;
- `Logger.debug` is **W** on `log`.

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `domain-is-pure` | forbids R, W, E and N in `shop.domain.**`, with `log` allowed |
| `ui-does-not-write` | forbids W in `context:ui`, and also fails on unknowns |
| `Pricing.discount` | logs only, and `log` is allowed. Silent |
| `Pricing.current` | `self.feed.latest(...)`, where `PriceFeed.latest` calls `requests.get`. **R on `http`** |
| `Pricing.reprice` | both `latest` and `publish`. **R and W on `http`**: two rows, one per kind |
| `PriceFeed.*` | outside both selectors. Their effects are the evidence, never findings |
| `PricePage.show` | reaches R on `http` through `current`, but the UI rule forbids only W. Silent |
| `PricePage.on_click` | reaches `reprice`, so W on `http`; and `discount`, so W on `log`. `allow` belongs to each rule, and this rule does not allow `log`. **Two rows** |
| `PricePage.on_hook` | `callback()` cannot be resolved. With `unknown: true`, **`?:?`** |

## Expected output

`outputs/effects.json`. Rows are sorted by `(rule, element, detail)`, where:

- `rule` is the entry's `id`;
- `element` is the function;
- `detail` is `kind:lane`.

The review key is `E-…`, derived from the rule type, the function and the detail. It never depends on line numbers.

```json
[
  {"detail": "R:http", "element": "shop.domain.Pricing.current",  "rule": "domain-is-pure"},
  {"detail": "R:http", "element": "shop.domain.Pricing.reprice",  "rule": "domain-is-pure"},
  {"detail": "W:http", "element": "shop.domain.Pricing.reprice",  "rule": "domain-is-pure"},
  {"detail": "W:http", "element": "shop.ui.PricePage.on_click",   "rule": "ui-does-not-write"},
  {"detail": "W:log",  "element": "shop.ui.PricePage.on_click",   "rule": "ui-does-not-write"},
  {"detail": "?:?",    "element": "shop.ui.PricePage.on_hook",    "rule": "ui-does-not-write"}
]
```

## Baseline provenance

**Computed by hand**, then checked against the engine.

## Walkthrough

### The rules, stated once

1. A function's summary is its direct effects plus, transitively, those of every callee. A call through `self.feed: PriceFeed` resolves to `PriceFeed`'s method.
2. `in:` selects a function if its qualified name or its class matches a glob, or if its context is the named one. Contexts come from `contexts:` globs or from `@context` tags.
3. A `(kind, lane)` in the summary fails if the kind is listed in `effects:` and no `allow:` glob matches the lane. Each pair is reported once per function. `?` fails only with `unknown: true`.

### Applying them

| Function | Selected by | Summary | Fails |
| --- | --- | --- | --- |
| `Pricing.discount` | `domain-is-pure` | W `log` | — (`log` allowed) |
| `Pricing.current` | `domain-is-pure` | R `http` | R `http` |
| `Pricing.reprice` | `domain-is-pure` | W `log`, R `http`, W `http` | R `http`, W `http` |
| `PricePage.show` | `ui-does-not-write` | R `http` | — (R not forbidden) |
| `PricePage.on_click` | `ui-does-not-write` | W `log`, R `http`, W `http` | W `http`, W `log` |
| `PricePage.on_hook` | `ui-does-not-write` | `?` | `?` (`unknown: true`) |
| `PricePage.__init__`, `Pricing.__init__` | both | none | — |

## Why this proves the code is correct

- **It pins:** transitive effects through typed collaborators; both selector forms; per-rule `allow`; `unknown: true`; and a detail of the form `kind:lane`.
- **It would catch:** a non-transitive check (no `current` or `on_click` rows), `allow` leaking between rules (no `W:log` row), or unknowns reported by default.
- **It does not cover:** `min_resolution` and `allow_self`. Both are option filters on the same rows.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-effects/python
cdec esd shop.ui.PricePage.on_click     # the diagram each message points to
```

**Start here:** `code_constraints/lint/rules/forbidden_effects.py::ForbiddenEffects.check`.

## When to change this case

A red run is a regression until proven otherwise. Regenerate only for a deliberate change in behaviour, and read the diff line by line.
