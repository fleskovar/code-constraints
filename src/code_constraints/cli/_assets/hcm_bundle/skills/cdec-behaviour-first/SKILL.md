---
description: Designs the behaviour of a new codebase, service or feature before the code, with code-constraints. Declares the services and their relations in `.cdec/architecture.yaml`, names the execution contexts and the owner of each piece of state, plans the main loops and entry points as UML sequences in the proposal, turns each decision into a behaviour rule that is strict from the first commit, tags the main loops with `@spine`, and compares the built spines with the plan. Use when you start a greenfield project, add a service, design a feature with concurrency, async code, queues or shared state, or plan a main loop.
---

# Design the behaviour first

The class diagram decides what may know what. It does not decide who may change what,
when, and in which order. On a new codebase, decide that too, before the code exists. Then
write each decision as a check, so that the first commit already obeys it.

This skill adds the behaviour to the `cdec-greenfield` skill (layout, layers, starter
rules) and to the `cdec-architecture-first` skill (the proposal and its approval). Use them
together. The `cdec-behaviour` skill explains the diagrams.

## The decisions

Write them in this order. Each later one needs the earlier ones.

| # | Decision | Where it is written | What checks it |
| --- | --- | --- | --- |
| 1 | The services, stores, topics and external systems, and which may talk to which | `.cdec/architecture.yaml` | `architecture` |
| 2 | Who owns each table and topic | `ownership:` in `architecture.yaml` | `architecture` |
| 3 | The execution contexts: request, worker, UI, network, simulation | `contexts:` in `rules.yaml`, or `@context` | `context-boundaries` |
| 4 | Who may write each important piece of state | `writers-only`, `@owns` | `writers-only`, `tag-conformance` |
| 5 | What the domain may not do (I/O, clock, messages) | `forbidden-effects` | `forbidden-effects` |
| 6 | Who may change whom (the UI reads the domain, never writes it) | `forbidden-interactions` | `forbidden-interactions` |
| 7 | The steps of each main loop and entry point, in order | A UML sequence in the proposal, then `@spine` | `spine-lock`, `--against` |
| 8 | The hazards that must never happen | `forbidden-hazards`, `require-guard` | the same |
| 9 | How many copies of each handler run | `multiplicity:` in `effects.yaml`, or `@multiplicity` | the hazard analysis |

The `cdec-guardrails` skill, file `behaviour-rules.md`, gives the YAML of each rule.

## Step 1 — The system, if there is more than one process

Write `.cdec/architecture.yaml` by hand, before the services exist:

```yaml
root: .
containers:
  orders:   {path: services/orders, language: python, kind: service}
  payments: {path: services/payments, language: csharp, kind: service}
stores:
  postgres: {lanes: [db]}
  kafka:    {lanes: [kafka]}
relations:
  - {from: orders, to: postgres, via: orders, kinds: [R, W]}
  - {from: orders, to: kafka, via: orders, kinds: [E]}
  - {from: payments, to: kafka, via: orders, kinds: [R]}
ownership:
  postgres/orders: orders
```

Add the rule `architecture` with `hazards: [dual_write]`. From the first service on, an
undeclared relation or a write to another team's table fails `cdec check`. `cdec
architecture` draws the result for the review.

## Step 2 — Contexts and owners

1. Name each context where code runs at the same time as other code. A web service has
   at least `request`. A game has `simulation`, `view`, `network`. A desktop app has `ui`
   and `worker`.
2. Map each context to a namespace in `rules.yaml`:

   ```yaml
   contexts:
     simulation: ["game.sim.**"]
     view:       ["game.view.**"]
     network:    {match: ["game.net.**"], multiplicity: "1"}
   ```

3. For each piece of state that more than one context reads, name one owner. The others
   send it a message or a command.
4. Write the matching rules: `context-boundaries` (no unguarded write across contexts),
   `writers-only` for each owned state, `forbidden-interactions` for the one-way flows.

## Step 3 — Plan the main loops as sequences

For each main loop and each entry point that matters, decide its steps before you write
it. Put it in the proposal model of the `cdec-architecture-first` skill as a sequence:

```json
"sequences": [
  {
    "name": "Game loop",
    "lifelines": [
      {"name": "game", "represents": "game.Game"},
      {"name": "input", "represents": "game.Input"},
      {"name": "world", "represents": "game.sim.World"},
      {"name": "renderer", "represents": "game.view.Renderer"}
    ],
    "messages": [
      {"sender": "game", "receiver": "input", "label": "poll()"},
      {"sender": "game", "receiver": "world", "label": "step(dt)"},
      {"sender": "game", "receiver": "renderer", "label": "draw(world)"}
    ]
  }
]
```

`cdec propose` shows it with the classes. The reviewer approves the order of the calls
with the structure.

For a handler, write its plan in words in the proposal summary too: what it reads, where it
waits, what it writes, in one transaction or not, and what it emits after.

## Step 4 — Tag the loops, then build them

Tag each planned function before or while you write it:

```python
@spine(name="Game loop", allow=["self", "game.sim.**"], forbid=["held_value"], locked=True)
def tick(self, dt: float) -> None: ...
```

- `name` is the name of the planned sequence. The parser makes a UML sequence of the code
  with that name, so `cdec ui` can show the plan and the code side by side on the
  **Diagrams** page. Plan the `while` or `for` of the loop as a `loop` frame: see "Frames" in
  `model-format.md` of the `cdec-architecture-loop` skill.
- `allow` is the state the plan lets it touch. `forbid` is the hazards it must not have.
- `locked=True` freezes the steps after the first approved version. Add it when the loop
  is built, not before: an unbuilt loop has nothing to freeze.

## Step 5 — Turn on the rules from the first commit

On a new codebase there are no old issues, so each rule can be an error from the start.
A good first set, after the rules of `cdec-greenfield`:

| Rule | Starts as |
| --- | --- |
| `forbidden-effects` on the domain: `effects: [R, W, E, N]`, `allow: [log]` | error |
| `forbidden-interactions`: the UI or the API layer does not `W`/`M` the domain directly | error |
| `writers-only` on each owned state | error |
| `context-boundaries` | error |
| `forbidden-hazards` on the handlers: `exposure`, `dual_write`, `unobserved_future` | error |
| `require-guard` on `db` with `guard: transaction` | error, if the team writes in transactions |
| `max-spine-steps` on the handlers, `max: 25` | warning, then error |
| `spine-lock` | error, after the first loop is built |
| `architecture` | error |

In `cdec ui`, the **Rules** page tries each one before it is on.

## Step 6 — Compare the built code with the plan

After each slice:

1. `cdec spines` lists the watched functions. `cdec esd <function>` draws each one. Compare
   its steps with the planned sequence. A step that the plan does not have is a question
   for the reviewer, not a detail.
2. `cdec components --scope context:<name>` must show no `!unguarded_write`.
3. `cdec architecture` must show no `undeclared` relation.
4. When the slice is approved, a lead records the spines: `cdec check -A spines`.
5. Save the diagrams of the slice in a shared view (`Slice: <name>`) and run
   `cdec snapshot take "<slice>"`. The next slice compares with both.

## Do not do these things

- Do not write the code first and the decisions after. A rule that is written after the
  code accepts what the code does.
- Do not give one piece of state two owners "for now".
- Do not mark a function `locked` before it works. Lock the approved version.
- Do not leave `multiplicity:` unset for a handler that runs as replicas. The lost
  updates of `×N` are hidden at `×1`.
- Do not plan the effects of a library call that `.cdec/effects.yaml` does not describe.
  Add the rule first, or the spine shows `?`.
