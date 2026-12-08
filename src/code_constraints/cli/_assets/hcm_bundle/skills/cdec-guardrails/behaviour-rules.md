# Behaviour rules and tags

These rules check what the code *does*, from the effect summaries of the behaviour model.
They run on Python, C# and TypeScript. The `cdec-behaviour` skill explains the model, the
effect kinds (`R W M E N ?`) and the lanes.

An unresolved call (`?`) is never treated as pure, and never a violation unless the rule
asks (`unknown: true`, or `@pure`). Run `cdec effects unresolved` before you trust a rule
that passes.

Each finding has an `E-` key. `cdec explain <key> --diagram` prints its evidence and the
spine. The key of a finding does not contain a line number, so it survives edits.

## Choose the rule

| The decision | Rule |
| --- | --- |
| "The domain does no I/O, reads no clock, emits nothing." | `forbidden-effects` |
| "This function keeps touching the same state." | `effect-signature-lock` |
| "This loop keeps doing these steps, in this order." | `spine-lock` (with `@spine(locked=True)`) |
| "No lost updates, no stale reads, no lost failures, no dual writes." | `forbidden-hazards` |
| "Each write to the database is in a transaction." | `require-guard` |
| "A handler stays short." | `max-spine-steps` |
| "The UI reads the domain, and never changes it." | `forbidden-interactions` |
| "Only `OrderBook` writes the orders." | `writers-only` (or `@owns`) |
| "No state has more than two writers." | `max-writers` |
| "No write crosses from one thread or loop into another's state without a guard." | `context-boundaries` |
| "Nobody keeps the `Planner` after the call." | `no-retained-escape` |
| "The analysis agrees with what production does." | `trace-agreement` |
| "The services talk only as declared, and each table has one writer." | `architecture` |

`cdec ui`, page **Rules**, tries a rule before you turn it on, and offers each one as a
starter.

## Contexts

Several rules select by execution context. Declare the contexts in `rules.yaml`, above
`rules:`:

```yaml
contexts:
  simulation: ["Game.SceneManager", "Game.SceneManager.**"]
  view:       ["Game.View.**"]
  network:    {match: ["Net.**"], multiplicity: "1"}
```

A `@context("name")` tag on a class or a function does the same, and wins.

## The rules

### `forbidden-effects`

```yaml
  - id: domain-is-pure
    type: forbidden-effects
    severity: error
    in: ["shop.domain.**"]        # function or class globs, or "context:<name>"
    effects: [R, W, E, N]         # required
    allow: ["log"]                # lanes that stay permitted
    # allow_self: true            # allow M on the owner's own fields
    # unknown: true               # also fail on unresolved calls
    # transitive: false           # only direct effects
```

Detail: `kind:lane`. One finding per function, kind and lane.

### `effect-signature-lock`

```yaml
  - id: checkout-behaviour
    type: effect-signature-lock
    severity: error
    targets: ["shop.Checkout.place"]
```

Records the effect signature in `effect_locks:` of `rules.yaml`. Moving code into helpers
passes. A new write, emit, clock read or unknown call fails. Not exceptable.
`cdec check -A effects` records new targets. A lead accepts a change with
`cdec check -A effects --target <function> --force`.

### `spine-lock`

```yaml
  - id: locked-spines
    type: spine-lock
    severity: error
    # targets: ["game.Game.tick"]   # optional: @spine(locked=True) functions are targets anyway
```

Records the steps of each target in `spine_locks:`, one readable line per step. A new,
removed or reordered step, or a new hazard, fails. Moved lines pass. Not exceptable.
`cdec check -A spines` records new targets. A lead accepts a change with
`cdec check -A spines --target <function> --force`.

### `forbidden-hazards`

```yaml
  - id: handlers-safe
    type: forbidden-hazards
    severity: error
    in: ["shop.handlers.**"]
    hazards: [exposure, held_value, dual_write, unobserved_future]
    # traces: [.cdec/traces]      # a hazard a trace demonstrates becomes an error
    # evidence: observed          # report only demonstrated hazards
```

The hazards are in the file `reading.md` of the `cdec-behaviour` skill. Detail:
`hazard:lane:target`. Set `multiplicity:` in `.cdec/effects.yaml` for handlers that run as
several copies, or `exposure` stays hidden.

### `require-guard`

```yaml
  - id: db-writes-in-transaction
    type: require-guard
    severity: error
    lane: db
    guard: transaction           # lock | transaction | semaphore | using; default any
    # strength: SERIALIZABLE
```

Detail: `lane:step label`. The first unguarded write of each function is reported.

### `max-spine-steps`

```yaml
  - id: short-handlers
    type: max-spine-steps
    severity: warning
    in: ["shop.handlers.**"]
    max: 20
```

Counts what `cdec esd` draws: calls, waits, exits and branches, not lines.

### `forbidden-interactions`

```yaml
  - id: ui-reads-domain-only
    type: forbidden-interactions
    severity: error
    from: ["shop.ui.**"]
    to: ["shop.domain.**"]
    kinds: [W, M, E]             # calls R W M E new holds; default all
```

A call that changes the target counts: `cart.add(x)` writes the cart. Detail:
`source->target:kinds`.

### `writers-only`

```yaml
  - id: orders-single-writer
    type: writers-only
    severity: error
    lane: "shop.orders.OrderBook.orders"
    allow: ["shop.orders.OrderBook"]
    # kinds: [W, M, E]
```

Only the direct writer is named, not its callers. Detail: `kind:lane`.

### `max-writers`

```yaml
  - id: state-has-few-writers
    type: max-writers
    severity: warning
    lane: "shop.**"
    max: 2
```

The element is the lane. Detail: `writers:N`. A good observation rule on old code.

### `context-boundaries`

```yaml
  - id: no-unguarded-cross-context-writes
    type: context-boundaries
    severity: error
    forbid_overlays: [unguarded_write]     # also held_read, retained_access
    # contexts: [simulation]
```

Needs `contexts:`. Detail: `overlay:source->target`. `resources:` in `.cdec/effects.yaml`
says which lanes are protected (`guarantee: single-writer`, a lock, a database isolation).

### `no-retained-escape`

```yaml
  - id: planner-not-retained
    type: no-retained-escape
    severity: error
    of: ["game.Planner"]
    escape: [retained, published]   # also captured, returned, argument
```

Detail: `escape:type:what`.

### `trace-agreement`

```yaml
  - id: traces-agree
    type: trace-agreement
    severity: error
    traces: [.cdec/traces]
    # checks: [unpredicted, unmatched]   # also filled, unobserved
```

Reads OpenTelemetry traces (OTLP/JSON). `unpredicted`: production did something the rules
of `.cdec/effects.yaml` do not say. `unmatched`: the code changed since the trace.

### `architecture`

```yaml
  - id: platform-architecture
    type: architecture
    severity: error
    hazards: [dual_write]
    # checks: [undeclared, stale]
```

Compares `cdec architecture` with `.cdec/architecture.yaml` and the pinned baseline
`.cdec/architecture.json`. Keys are `R-`. Categories: `undeclared`, `undeclared-kind`,
`stale`, `ownership`, `hazard`, `new-container`, `removed-container`, `new-relation`,
`removed-relation`, `unpredicted`. `cdec architecture --derive` writes the first declared
layer. `cdec architecture --pin` or `cdec check -A reference` pins the baseline. Both need
approval.

## The behaviour tags

Checked by `tag-conformance` through the effect summaries, in Python, C# and TypeScript.
TypeScript writes them as decorators from `cdec-rules.ts`, or as `//@cdec name(...)` above
a free function.

| Tag | Python | C# | Means |
| --- | --- | --- | --- |
| `pure` | `@pure` | `[Pure]` | No effect at all, through any callee. An unknown call fails. |
| `effects` | `@effects(reads=[…], writes=[…], emits=[…], nondeterministic=True)` | `[Effects(Reads = …, Writes = …, Emits = …)]` | The declared lanes, both ways: an undeclared effect fails, and so does a declared one that no code has. |
| `no-side-effects` | `@no_side_effects(allow=[…])` | `[NoSideEffects(Allow = …)]` | No `R W E N`, no `M` except on new objects. Needs `analysis: effects`. |
| `spine` | `@spine(name=…, allow=[…], forbid=[…], locked=True)` | `[Spine(Name = …, Allow = …, Forbid = …, Locked = true)]` | A watched function. `allow` bounds its lanes, `forbid` names hazards, `locked` freezes its steps. |
| `context` | `@context("ui")` | `[Context("ui")]` | The execution context of a class or a function. |
| `multiplicity` | `@multiplicity("N")` | `[Multiplicity("N")]` | How many copies run at once. |
| `owns` | `@owns("count")`, `@owns("db")` | `[Owns("count")]` | Only this class and its subclasses write the lane. |
| `invariant` | `@invariant("count == len(commands)")` | `[Invariant("…")]` | Fields that change together. A method that changes some of them and not the others fails. |

For the structural tags (`no-instantiation`, `factory`, `immutable`) to be checked through
the effect summaries too, set `analysis: effects` on `tag-conformance`:

```yaml
  - id: tags-must-be-honoured
    type: tag-conformance
    severity: error
    analysis: effects
```

## Adopt them on old code

1. Add the rule as `severity: warning`. Run `cdec check --fail-on none`.
2. Read the findings with `cdec explain`. Fix the ones that are bugs.
3. Make it an error. Accept the rest with `cdec check -A rules` (approval), so that only
   new findings fail.
4. Lower the accepted findings step by step. The `cdec-simplify` skill plans the steps.
