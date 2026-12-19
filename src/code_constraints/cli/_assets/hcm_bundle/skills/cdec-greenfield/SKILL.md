---
description: Starts a new codebase with code-constraints so that the complexity stays low while it grows. Gives the folder layout, the building blocks and their responsibilities, a starter rule set that is strict from the first commit, the first model, the decisions about behaviour (services, contexts, owners of state, the order of the main loops), and the loop that grows the code one reviewed slice at a time. Use when you start a new project, a new service or a new module from nothing.
---

# Start a new codebase

A new codebase has no old violations. Each rule that you turn on now costs nothing, and
each rule that you turn on later costs a cleanup. Thus turn on the rules on the first day,
with `severity: error`, and keep the `exceptions:` list empty.

The order is: the shape, then the rules, then the model, then the code.

The other skills of this bundle:

- `cdec-guardrails` — each rule type and tag. Its file `shape.md` explains the layers and
  the couplings. Its file `patterns.md` has the recipes that this skill names.
- `cdec-design-patterns` — the patterns that give the hierarchy its structure.
- `cdec-clean-architecture` — the principles and the smells to look for in a review.
- `cdec-architecture-first` — the procedure for each change after the start.
- `cdec-behaviour-first` — the decisions about behaviour: which services talk, who owns
  each piece of state, which contexts run at once, and the steps of each main loop. Do
  them with the shape, in step 2 and step 4. In Python, C# and TypeScript, each one
  becomes a rule that is strict from the first commit.

## Step 1 — Set up the tool

1. `pip install code-constraints`.
2. `cdec init --lang <language> --source <source folder>`. Repeat `--source` for several
   folders. For each further codebase (another language or another service), run
   `cdec codebase add <name> --lang <language> --source <source folder>`. The file
   `codebases.md` of the `cdec-guardrails` skill tells when to make one or several.
3. For a language with tags, `cdec update-assets --no-agents`. Put the shim where the code
   can import it.
4. Commit `.cdec/` and the shim.

## Step 2 — Choose the layout

Use folders for the layers. A folder rule needs no tags, so a new class cannot escape it.

For one feature, use one folder for each layer. For more than one feature, use one folder
for each feature, with one sub-folder for each layer:

```
src/shop/
  kernel/                 shared value objects and ids; depends on nothing
  orders/
    domain/               entities, value objects, ports (interfaces)
    application/          use cases
    infrastructure/       adapters: storage, network, files, clock
    presentation/         controllers, CLI commands, views
  billing/
    domain/ application/ infrastructure/ presentation/
  app/                    the composition root
```

- In Python, the package of a class is its folder. `src/shop/orders/domain/order.py` gives
  `shop.orders.domain.Order`.
- Start with one feature. Add a second feature folder only for a second business capability.
- Do not make a `common`, `utils` or `helpers` folder. Put shared types in `kernel/`, and
  keep `kernel/` small.

## Step 3 — Give each building block one responsibility

Two classes with one responsibility are a duplication. One class with two responsibilities
is a hub. Use this table to decide where a responsibility goes. Each concept has one owner.

| Building block | Layer | It owns | It does not | Guardrail |
| --- | --- | --- | --- | --- |
| Value object | `domain` or `kernel` | A value and its rules, for example `Money` | Have an identity, change after construction | `immutable` + `sealed` |
| Entity | `domain` | An identity, its state and its invariants | Save itself, call the network | layer rules |
| Domain service | `domain` | A rule that uses more than one entity | Hold state | `no-side-effects` |
| Port | `domain` | The interface that the domain needs from outside | Have an implementation | `frozen-members` |
| Use case | `application` | One operation of the system, from start to end | Construct an adapter, hold business rules | `no-instantiation` |
| Adapter | `infrastructure` | One technology behind one port | Call a use case, hold business rules | `subclass-naming` |
| Entry point | `presentation` | The translation of one request into one use case call | Use an adapter, hold business rules | layer rules |
| Factory | `domain` | The construction of a type with rules, for example a new id | Do other work | `factory` |
| Composition root | `app` | The construction and the connection of the objects | Hold business rules | the only package that knows each class |

Apply these tests to each new class:

1. Write its responsibility in one sentence in the `description` of the model. If the
   sentence has "and", the class has two responsibilities. Split it.
2. Find the owner of each concept that the class uses. If the owner exists, use it. Do not
   make a second class for the same concept with a different name.
3. Put the class in the layer of its responsibility. If it fits two layers, split it.

## Step 4 — Turn on the starter rules

Put this list in `.cdec/rules.yaml`. Each rule is an error from the first commit. It was run
against the layout of step 2: the clean layout passes, and each rule fails on its violation.

```yaml
rules:
  - id: no-cyclic-package-dependencies
    type: no-cyclic-package-dependencies
    severity: error
    message: |
      Cyclic package dependency: {cycle}. Move the shared type to a package below
      the two, or invert one edge with an interface that the lower package owns.

  - id: domain-depends-on-nothing
    type: forbidden-package-references
    severity: error
    from: ["shop.*.domain.**"]
    to:   ["shop.*.application.**", "shop.*.infrastructure.**",
           "shop.*.presentation.**", "shop.app.**"]
    message: |
      Layering violation: '{source}' must not depend on '{target}'. The domain is
      the business rules only. Define the interface that you need in the domain,
      and implement it in the infrastructure.

  - id: use-cases-do-not-know-the-adapters
    type: forbidden-package-references
    severity: error
    from: ["shop.*.application.**"]
    to:   ["shop.*.infrastructure.**", "shop.*.presentation.**", "shop.app.**"]
    message: |
      Layering violation: '{source}' must not depend on '{target}'. A use case
      gets its adapters through the constructor, as domain interfaces.

  - id: entry-points-do-not-know-the-adapters
    type: forbidden-package-references
    severity: error
    from: ["shop.*.presentation.**"]
    to:   ["shop.*.infrastructure.**"]
    message: |
      '{source}' must not depend on '{target}'. An entry point calls a use case.
      The use case uses the adapter through its interface.

  - id: only-the-root-knows-each-class
    type: forbidden-package-references
    severity: error
    from: ["shop.*.infrastructure.**", "shop.*.presentation.**"]
    to:   ["shop.app.**"]
    message: |
      '{source}' must not depend on '{target}'. Only the composition root knows
      each class. Get the collaborator through the constructor.

  - id: kernel-is-a-leaf
    type: forbidden-package-references
    severity: error
    from: ["shop.kernel.**"]
    to:   ["shop.orders.**", "shop.app.**"]        # add each new feature here
    message: |
      '{source}' must not depend on '{target}'. The shared kernel is at the bottom
      of the graph. Move the code that needs '{target}' into that feature.

  - id: tags-must-be-honoured
    type: tag-conformance
    severity: error
    message: |
      [{rule}] {message}
      A constraint tag is a design decision. Obey it, or propose a design change.

  - id: freeze-architectural-tags
    type: frozen-rules
    severity: error
    scope: diff

  - id: bounded-class-fanout
    type: max-class-fanout
    severity: error
    limit: 7
    ignore: ["shop.app.**"]
    message: |
      Class '{qualified_name}' references {fanout} classes (limit: {limit}). It has
      more than one responsibility. Split it, or depend on fewer interfaces.

  - id: no-dangling-classes
    type: dangling-classes
    severity: warning
    entry_points: ["shop.app.**"]
```

Change `shop` to the root package of the project. For TypeScript and Svelte, keep the
package rules and remove `tag-conformance` and `frozen-rules`: these languages have no tags.

Add these rules when the code reaches the point that needs them:

| When | Add | Recipe in `cdec-guardrails` |
| --- | --- | --- |
| The first port has two adapters | `subclass-naming` for the adapters, `frozen-members` on the port | 3 |
| The first family of strategies, handlers or commands | `new-class-constraints` with the approved bases | 9, 16 |
| An external system uses a package | `frozen-members` + `no-removed-classes` | 10 |
| A calculation is approved by the business | `locked` + `implementation-locks` | 12 |
| Each structural change must be a decision | `reference-architecture` | 11 |
| The first piece of state that two contexts touch | `contexts:` + `context-boundaries`, `writers-only` | `behaviour-rules.md` |
| The first handler that writes a database or a queue | `forbidden-hazards` (`exposure`, `dual_write`, `unobserved_future`), `require-guard` | `behaviour-rules.md` |
| The main loop or the first entry point works | `@spine(name=…, locked=True)` + `spine-lock` | `tags.md`, `behaviour-rules.md` |
| A second service | `.cdec/architecture.yaml` + `architecture` | `behaviour-rules.md` |

## Step 5 — Draw the first model

Draw the first slice before you write it. A slice is one use case through each layer: one
entity, one port, one use case, one adapter, one entry point and the composition root.

```bash
cdec design .cdec/proposals/first-slice.json --from code --title "First slice" -m "why"
# Edit the file. The format is in the cdec-architecture-loop skill.
cdec propose .cdec/proposals/first-slice.json
```

- Give each class its `description`: the one sentence of step 3.
- Add the tags of the building block to the `rules` list of the class.
- Get the approval of a senior developer. Then run
  `cdec reference set .cdec/proposals/first-slice.json --title "First slice" -m "why"`.

The `cdec ui` web app can draw the model too. Open the project, go to **Diagrams**, and use
**Edit**.

## Step 6 — Grow one slice at a time

Do this loop for each new use case or feature. The `cdec-architecture-first` skill gives
the full procedure.

1. Model the slice. Reuse each class that already owns a concept. If the slice has a main
   loop or a handler whose order matters, add its planned calls as a sequence (the
   `cdec-behaviour-first` skill shows the format).
2. Do the coupling review of the `cdec-architecture-first` skill.
3. `cdec propose`, and get the approval.
4. `cdec reference set` (or `cdec plan lock`).
5. Build the structure, then the logic, with its tests. Run `cdec check` after each step.
6. Compare the built spines with the plan: `cdec spines`, and `cdec esd <function>` for
   each handler of the slice. In `cdec ui`, save them in a shared view named after the
   slice, so the next slice compares with them.
7. `cdec snapshot take "<what you built>"`. The snapshot records the watched spines.

Each slice adds classes. It does not add new kinds of class. A new kind of class (a new
building block, a new pattern) is a design decision: propose it on its own.

## Keep the complexity low

| Budget | Value | The check |
| --- | --- | --- |
| Package cycles | 0 | `no-cyclic-package-dependencies` |
| Classes that one class uses | 7 or fewer, the composition root excepted | `max-class-fanout` |
| Levels of inheritance between project classes | 2 or fewer | Review. `review_model.py` of the `cdec-brownfield` skill reports a deep chain. |
| Parameters of an operation | 4 or fewer | Review. `review_model.py` reports a long list. |
| Exceptions in `rules.yaml` | 0 | `cdec exceptions list` |
| Dead classes | 0 | `dangling-classes` |
| Writers of one piece of state | 1 (its owner) | `writers-only`, `max-writers` |
| Steps of a handler | 20 or fewer | `max-spine-steps` |
| Unguarded writes across contexts, lost updates, dual writes | 0 | `context-boundaries`, `forbidden-hazards` |
| Undeclared relations between services | 0 | `architecture` |
| Unknown calls (`?`) in the handlers | as few as possible | `cdec effects unresolved`, then `.cdec/effects.yaml` |

No rule counts the members of a class or the depth of a hierarchy. Run the review script of
the `cdec-brownfield` skill on a parse of the code at the end of each slice.

## Design patterns at the start

Use only the patterns that the first slices need:

- **Ports and adapters** at each boundary to the outside world.
- **Value object** for each value with rules: money, quantities, ids, ranges.
- **Composition root** for each construction of a concrete class.
- **Factory** only when the construction has rules, for example the allocation of an id.

Add a different pattern when the third case of a variation appears, not before. Two cases
are an `if`. Three cases are a strategy. The `cdec-design-patterns` skill gives each pattern
with its guardrails.

## Do not do these things

- Do not turn on a rule as a `warning` "for now". A warning on a new codebase becomes an
  error that nobody turns on.
- Do not record an exception to finish a slice. Change the design, or ask for a decision.
- Do not add an interface for each class. Add one at a layer boundary, or for a second
  implementation.
- Do not write the code of a slice before its model is approved.
