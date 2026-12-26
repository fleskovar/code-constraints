# How to read the behaviour diagrams

Each section gives what you see, what it means, and what it asks you to do.

## The execution spine (`cdec esd`)

```
$ cdec esd shop.handlers.WalletService.debit
debit(wallet_id, amount)  ×N  (shop/handlers/wallet.py:18)
lanes: db [resource], bus [queue], self [state]
    s0 entry      debit(wallet_id, amount)
    s1 await      fetchval()  [R]  — read ← db (wallets)
      ≈≈ suspended (db) ≈≈
    s2 plain      balance = int(row)
      ┌ then of `balance < amount`
    s3 raise      InsufficientFunds(wallet_id)
      └
    s4 await      execute()  [W]  — write → db (wallets)
    s5 async_call create_task(publish)  [E]  — emit → bus
effects: bus: E · db: R W (wallets)
hazard [error] exposure: Lost update on db (wallets), s1 → s4 …
hazard [warning] unobserved_future: the task of s5 is never awaited …
hazard [warning] dual_write: db and bus are written with no guard over both …
```

### The header

| Part | Meaning |
| --- | --- |
| `×N` | How many copies run at once: `1`, `N` (many, from `@multiplicity`, `multiplicity:` or replicas) or `?`. At `N`, the function races against itself. |
| `lanes:` | Each piece of state, resource or queue it touches, with its kind. |

### Steps

| Kind | Is |
| --- | --- |
| `entry` | The start. |
| `call` | A call. Its effects come from the callee, transitively. |
| `await`, `yield` | A suspension. Other code runs until it resumes. |
| `async_call` | A task started and not awaited at that point. A pending window opens. |
| `plain` | A statement with an effect of its own, such as `self.total += x`. |
| `raise`, `return` | An exit. |
| `internal` | A guard: a lock, a transaction, a `using` block. |

`┌ then of …` and `└` mark a branch. `≈≈ suspended ≈≈` marks a window in which the
function waits. A loop is drawn once.

### Effects

| Kind | Means | Example |
| --- | --- | --- |
| `R` | reads a resource | `SELECT`, `requests.get`, a file read |
| `W` | writes a resource | `UPDATE`, `session.commit()`, a log line |
| `M` | mutates program state | `self.items.append(x)` |
| `E` | emits a message | `bus.publish(...)` |
| `N` | non-determinism | the clock, randomness |
| `?` | an unresolved call | a callback, an untyped library call |

The effect signature at the bottom is the whole function, through every callee. Lanes:
`Type.field` for a field, `param:name`, `global:module.name`, a resource by name (`db`,
`http`, `files`, `log`, `topic:orders.placed`), and `ambient` for `N`. Effects on an
object that the function has just built are construction. They are not shown.

### Hazards

| Hazard | What happened | What to do |
| --- | --- | --- |
| `exposure` | A write depends on an earlier read of shared state, with nothing in between that stops a second writer: a lost update. | One atomic statement (`UPDATE … SET x = x - 1 WHERE …`), a lock, a transaction with a strong enough isolation, or one writer. |
| `held_value` | A value read before a suspension is used after it, and something else can write the source meanwhile. | Read it again after the resume, or hold a guard over both. |
| `dual_write` | Two resources or queues are written with no guard over both. A crash between them leaves them out of step. | An outbox in the same transaction, or one owner that writes the second one from the first. |
| `unobserved_future` | A task is started and never awaited. Its failure is lost. | Await it, gather it, or attach an error handler. |
| `held_resource` | A lock or a transaction is held across a suspension. | Shorten the guard. Do the slow work outside it. |
| `effect_outside_tx` | A lane that the function opens a transaction on is written outside it. | Move the write inside. |
| `unguaranteed_abandon` | A suspension that may never resume while a guard is held. | A timeout, or release before the wait. |
| `order_dependent_effects` | Effects in a loop over an unordered collection. | Sort the items, or make the effect independent of order. |
| `retained_escape` | A collaborator keeps `self` after the call returns. | Give it only what it needs, for the call only. |
| `overwritten_effect` | The owner overwrites a field that a collaborator wrote through `self`. | One writer for the field. |
| `wide_handle` | `self` is handed out whole, and the receivers change only a few fields. | Give them a narrow interface. |
| `reentrant_partial_state` | `self` is handed out between the writes of fields that an `@invariant` ties together. | Finish the writes first. |

Each hazard names its steps (`s1 → s4`), the lane and the other writers. A hazard is a
possibility. Before you call it a bug, read the steps and ask whether a second writer
exists. `resources:` in `.cdec/effects.yaml` records the answer. With traces, a hazard
that a run demonstrated is marked `observed`.

## The component view (`cdec components`)

```
$ cdec components --scope subsystem:Game
components (subsystem:Game): 12 components, 12 edges
  Game.SceneManager → Game.SceneManager._inputs  R,W  [simulation]  (AdvanceFrame:49, AdvanceFrame:53)
  Game.View.EntityViewer → Game.SceneManager._entities  R  [view → simulation]  !held_read  (HitFlash:15)
  Net.Receiver → Game.SceneManager._inputs  W  [network → simulation]  !unguarded_write  (OnPacket:15)
```

| Part | Meaning |
| --- | --- |
| A component | A class, a field (`Type.field`) or a resource. |
| An edge | `calls`, `new`, `holds`, or an effect kind (`R`, `W`, `M`, `E`) from the component that does it to the one it is done to. |
| `[view → simulation]` | The edge crosses from one execution context to another. |
| `(HitFlash:15)` | The functions and lines behind the edge. |

The drawing (`--format svg`, and **Components** in `cdec ui`) is a UML component diagram. A
component is to the right of the components that use it. Lines leave on the right and enter on
the left. A box has one port for each kind of relation, with its name: `calls`, `creates`,
`reads`, `writes`, `emits`, `holds`. Each execution context is a horizontal band.

A large scope has too many boxes to read. Select the ones that you need:

```bash
cdec components --focus orders.Cart,orders.Order,shop,reports
```

`--focus` shows these boxes only. A package (`shop`) is one box, and it has the lines of all the classes
in it. The same `focus` in a `components` step of `cdec show` puts the map in a walkthrough, also for a
plan that has no code yet.

Overlays turn an edge into a finding:

| Overlay | Means | What to do |
| --- | --- | --- |
| `!unguarded_write` | A write crosses into the state of another context, and nothing protects it. | A queue into the owner's context, a lock, or one writer. |
| `!held_read` | A value read across a context is held over a suspension while the owner writes it. | Read it again after the wait, or copy it under a guard. |
| `!retained_access` | A component keeps a reference to another. | Pass it per call, or own it. |

What to look for:

- **A lane with many writers.** Each writer is a place that can break its invariant.
- **Edges in two directions** between two classes: a cycle at run time.
- **A `holds` edge into another context**: a reference that outlives the call.
- **A class with edges to many lanes of other classes**: it does their work.

## The solution architecture (`cdec architecture`)

```
relation                           style  kinds  declared  derived  finding
orders → kafka (orders)            async  E      yes       yes      dual_write@app.OrderService.place
payments → postgres (orders)       data   W      no        yes      undeclared
notifications → kafka (payments)   async  R      yes       no       stale
```

| Part | Meaning |
| --- | --- |
| A container | A service, an app or a job, from its entry point and its deployment files. `×N` when it runs as replicas. |
| A store, a topic, an external system | From compose, Kubernetes, Helm, Terraform, SDK lanes and outbound hosts. |
| `(orders)` | The table, topic or route. It is part of the relation: a new table is a new relation. |
| `style` | `sync` (calls), `async` (topics), `data` (stores). |
| `declared` / `derived` | In `.cdec/architecture.yaml` / in the code. |
| `undeclared` | The code does it, and nobody decided it. |
| `stale` | It was decided, and no code does it. |
| `unresolved` | What the analysis cannot place: a URL built at run time, a lane with two candidate stores. Never guessed. |

A hazard rolls up onto the relation it is on: `dual_write@app.OrderService.place` on
`orders → kafka` means that function writes the database and emits on the topic with
nothing over both. Run `cdec esd` on it.

## The UML sequence of a watched function

A function tagged `@spine` (C# `[Spine]`) becomes a sequence diagram in the class model.
A `spine` entry of `traits:` in `rules.yaml` has the same effect. This is for Python and C#.
Lifelines are the receiver and its collaborators. Messages are the calls, in order, with
the guard of a branch as `[condition]`. A frame with the title `loop` holds the messages that
repeat, and its label is the header of the loop. A frame in a frame is a nested loop or branch.
A model that an older cdec wrote has no `loop` frames, so a comparison with it can show them as
new although the code did not change. It shows the same order as the spine, without the
effects and the hazards. Use it to talk about a loop with people who read UML, and to
plan a new order of calls in a proposal.

## The report of a comparison

```
game.Game.tick  "Game loop"  allow=['self'] locked
  against git main: steps: 1 added; lanes: 1 added
  + call: draw()  M self(renderer.frames)
  + lane renderer
```

| Mark | Means |
| --- | --- |
| `+` | A step, lane, hazard, component or edge that is new. |
| `-` | One that went away. |
| `~` | A step at the same place whose effects changed. The effects added and removed follow. |
| `no change` | The diagram has the same shape. Moved lines do not count. |

A new hazard in a comparison is the most important line. Read it first.
