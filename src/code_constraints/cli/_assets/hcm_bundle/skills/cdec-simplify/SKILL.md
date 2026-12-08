---
description: Simplifies existing code and plans a refactor that keeps the behaviour, with the behaviour diagrams of code-constraints. Finds what makes the behaviour hard to follow (long spines, many writers of one state, writes that cross contexts, dual writes, lost updates, held references, duplicated logic), freezes the behaviour of the functions to refactor with effect and spine locks, plans small steps, and proves after each step with `--against` that the behaviour stayed or changed only as planned. Use when you simplify a subsystem, reduce coupling at run time, remove a race, split a long function, or refactor code that must keep doing the same thing.
---

# Simplify code and refactor it safely

A refactor changes the structure and keeps the behaviour. A simplification makes the
behaviour easier to follow: fewer steps, fewer writers, fewer waits between a read and a
write. The behaviour diagrams show both: what to simplify, and that the behaviour stayed.

This skill adds the behaviour to the `cdec-brownfield` skill, which handles the class
structure. Use both for a large refactor. The `cdec-behaviour` skill explains the diagrams.

## Phase 1 — Choose the area and record it

1. Name the area: a subsystem, a feature, a handful of functions. Smaller is better.
2. Run `cdec snapshot take "Before simplifying <area>"`.
3. Draw the area and keep it: the component view of the area and the spine of each entry
   point or main loop of it. In `cdec ui`, save them to a new shared view
   `Simplify: <area>`. That copy is the "before" for the whole refactor.

## Phase 2 — Find what to simplify

Run these and collect the results in one table.

```bash
cdec components --scope subsystem:<namespace>
cdec effects who-writes '<namespace>.**'      # every writer of the state of the area
cdec esd <each entry point and main loop>
cdec abstractions                              # duplicated logic
cdec effects unresolved                        # what the diagrams cannot see yet
```

| Signal | What it means | The simplification | The guardrail after it |
| --- | --- | --- | --- |
| A lane with many writers | The invariant of that state is spread over many places. | One owner writes it. The others ask the owner. | `writers-only`, or `@owns` on the owner |
| A long spine (many steps, many branches) | One function does several jobs. | Split it at the waits and the writes. Each part has one job. | `max-spine-steps` |
| `!unguarded_write` across contexts | Two threads or loops write one state. | A queue into the owner's context, or one writer. | `context-boundaries` |
| `!held_read`, `held_value` | A value is used after a wait, and it can be stale. | Read after the wait, or copy under a guard. | `forbidden-hazards` |
| `exposure` | A read, then a write that depends on it: a lost update. | One atomic statement, or a guard with the right isolation. | `forbidden-hazards`, `require-guard` |
| `dual_write` | Two systems written with nothing over both. | An outbox, or one writer for the second system. | `forbidden-hazards`, `architecture` with `hazards: [dual_write]` |
| `unobserved_future` | A task whose failure is lost. | Await it, or handle its error. | `forbidden-hazards` |
| `retained_escape`, `!retained_access`, `wide_handle` | A collaborator keeps or sees more than it needs. | Pass a narrow interface, per call. | `no-retained-escape` |
| UI or view writes the domain | The presentation decides. | The UI sends a command. The domain changes itself. | `forbidden-interactions` |
| I/O in the domain | The domain is hard to test and to reason about. | A port in the domain, the adapter outside. | `forbidden-effects` |
| `equivalent` or `parameterizable` pairs | One algorithm in two places. | One function. | `abstraction-candidates` |
| An `undeclared` relation between services | Coupling that nobody decided. | Remove it, or declare it. | `architecture` |

Rank the table: first what is a bug (`exposure`, `dual_write`, `unguarded_write` on shared
state), then what multiplies the cost of change (many writers, long spines, duplicated
logic), then the rest. Show it to the user. They choose.

## Phase 3 — Freeze the behaviour that must stay

Before the first change, freeze the behaviour of each function that the refactor touches
and that must keep doing the same thing.

| Freeze | Rule | It fails when |
| --- | --- | --- |
| Which state it touches | `effect-signature-lock` with `targets` | A new write, emit, clock read or unknown call. Moving code into helpers passes. |
| What it does, in which order | `spine-lock`, or `@spine(locked=True)` | A new, removed or reordered step, or a new hazard. Moved lines pass. |
| The tests | `implementation-locks` on the characterisation tests | A test changes. |

```yaml
  - id: refactor-keeps-behaviour
    type: effect-signature-lock
    targets: ["shop.checkout.**"]
  - id: refactor-keeps-order
    type: spine-lock
    targets: ["shop.checkout.CheckoutService.place"]
```

A person runs `cdec check -A effects` and `cdec check -A spines` to record them. Ask first.

Choose the lock by the step:

- A pure restructuring (extract method, move class, rename): use both. Nothing should
  move.
- A simplification that removes a step or a writer on purpose: lock the signature only.
  Then the spine lock does not fail on the planned change, and a new effect still fails.
- A fix of a hazard: lock neither on that function. Compare with `--against` instead.

## Phase 4 — Plan the steps

One step is one simplification of the table. For each step, write:

- the functions and classes it changes;
- the behaviour change it **intends**, in diagram words: "`Cart.total` loses the writer
  `CartView.on_click`", "the spine of `place` loses steps s4 and s5", "the hazard
  `exposure` on `db (wallets)` goes away";
- the locks that must stay green, and the ones that a lead will re-record;
- the rule that keeps the result.

If a step changes classes or public members, it is also a design change. Use the
`cdec-architecture-first` skill for the proposal. Put the intended behaviour change in
the proposal summary, and the planned order of calls as a UML sequence in the model when
the order matters.

## Phase 5 — Do one step, and prove it

1. Change the code.
2. Run the tests and `cdec check`. The locks of Phase 3 tell you whether the behaviour
   moved.
3. Compare each touched function with the start:

   ```bash
   cdec esd <function> --against view:<the view of Phase 1>
   cdec components --scope subsystem:<namespace> --against rev:<base>
   ```

4. Compare the result with the intended change of the step. Each `+` and `-` must be in
   the plan. An unplanned `+` effect or a new hazard is a regression. Revert, or explain.
5. If the plan changed a locked behaviour on purpose, stop. Show the diff of the ledger to
   a lead. They run `cdec check -A effects --target <function> --force` or
   `cdec check -A spines --target <function> --force`.
6. Turn on the guardrail of the step.
7. Run `cdec snapshot take "<step>"`.

## Phase 6 — Report

```markdown
# Simplification of <area>

Before: snapshot <id>, view .cdec/views/<file>.json

| Step | Intended change | Observed change (`--against`) | Guardrail |
| 1 | `Cart.total`: 3 writers → 1 | `who-writes Cart.total`: Cart.add only | `writers-only` |
| 2 | `place`: 14 steps → 8, no `dual_write` | `cdec esd … --against view:…`: −6 steps, −1 hazard | `max-spine-steps: 10` |

Locks re-recorded with approval: <function, by whom>
Unknowns left: <N>
```

Numbers that tell the story: writers per lane, steps of the main spines, hazards, edges
that cross contexts, undeclared relations, duplicated pairs. Give them before and after.

## Do not do these things

- Do not refactor and change the behaviour in one step. A step either keeps the behaviour
  (locks green) or changes it as planned (diff matches the plan).
- Do not re-record a lock to make a step pass. A lead does it, after reading the diff.
- Do not remove a hazard by hiding it: no `ignore`, no wider `allow`, no `guarantee` in
  `resources:` that the system does not give.
- Do not trust a "no change" while the function has `?` calls. Resolve them first.
- Do not split a function only to pass `max-spine-steps`. Split it where its jobs change.
