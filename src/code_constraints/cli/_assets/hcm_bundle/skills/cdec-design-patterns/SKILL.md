---
description: Uses design patterns to structure the class hierarchy of a project gated by code-constraints, and turns each pattern into checks so that contributors follow it and do not drift from the design. Tells how to choose a pattern, how to record it in the model, the four kinds of guardrail for a pattern, how to grow the code inside a pattern, and how to refactor toward a pattern with cdec designs, plans and snapshots. Includes a catalogue of patterns with their rules. Use when you choose a pattern, add a class to an existing pattern, review a hierarchy, or refactor toward a pattern.
---

# Design patterns and class hierarchies

A design pattern gives a class hierarchy a known shape: each class has a known role, and a
new class has a known place. A pattern that only the author knows decays with the first
contributor who does not know it. With `cdec`, a pattern is also a set of checks. Then a
contributor who adds a class in the wrong form gets a failed gate with a message that
teaches the pattern.

The file `./catalog.md` of this skill gives each pattern with its shape, its guardrails and
how it grows. Each rule in it was run against the engine.

## Choose a pattern

Choose a pattern for a force that is in the code now, not for a future case.

| The problem in the code | The pattern |
| --- | --- |
| The business rules call a database, a network or a framework directly | Ports and adapters, repository |
| Classes construct their collaborators | Composition root, factory |
| A primitive carries a rule: an amount, an id, an email | Value object |
| A `switch` or an `if` chain selects one of three or more algorithms | Strategy |
| A `switch` on a status field in many methods | State |
| Several classes repeat the same steps with one different step | Template method, or a strategy for the step |
| Each request goes through a different path, with no common entry | Command and handler |
| A class calls each part that must react to its change | Observer and domain event |
| A library or a legacy interface does not fit the project | Adapter |
| One subclass for each mix of extra behaviour (`CachedRetryingClient`) | Decorator |
| Clients use the internals of a subsystem | Facade |
| A tree of parts, and code that tests if a node is a leaf | Composite |

Rules for the choice:

- **Wait for the third case.** One case is a class. Two cases are an `if`. The third case
  shows the axis of variation, and the pattern fits that axis.
- **One axis, one hierarchy.** A hierarchy varies on one thing. A second axis is a second
  hierarchy, connected by composition (a strategy inside the subclass).
- **Prefer the pattern with the fewest classes.** A pattern adds classes and edges. It must
  remove more complexity than it adds.
- **Name the pattern.** Name the classes after their role in it (`*Strategy`, `*Handler`,
  `*Repository`). The name is the documentation, and a naming rule can check it.

## Record the pattern

A pattern is a design decision. Record it where the team sees it.

1. Put the pattern in the model. Add the abstraction, the first implementations and the
   context. Write the role in the `description` of each class, for example
   "Strategy: computes the price for one customer segment."
2. Propose it with `cdec propose`, and get the approval. The `cdec-architecture-first`
   skill gives the procedure.
3. Lock it with `cdec reference set` (or `cdec plan lock`). The reference now holds the
   pattern.
4. Save a shared view of the pattern in `cdec ui`: open the class diagram, show only the
   classes of the pattern, and save the view in **Shared views**. The view goes to
   `.cdec/views/`, and a new contributor can open it.
5. Add the guardrails of the pattern to `.cdec/rules.yaml`, with messages that name the
   pattern.

## Make the pattern binding: four kinds of guardrail

Each pattern needs one guardrail of each kind that applies. The catalogue gives the rule
entries.

| Kind | It answers | Rules and tags |
| --- | --- | --- |
| **Membership** | Which classes join the pattern, and with which name? | `subclass-naming`, `new-class-constraints`, `sealed` on the classes outside it |
| **Shape** | Does the abstraction stay stable? | `frozen-members` on the interface or base, `locked` on a template method, `frozen-rules` on the tags |
| **Wiring** | Who knows the concrete classes, and who constructs them? | `forbidden-references` from the context to the concrete classes, `no-instantiation`, `factory`, the composition root |
| **Placement** | In which layer is each role? | The layer rules of the `cdec-guardrails` skill |
| **Behaviour** | Does each role do only its part at run time? | The behaviour rules of the `cdec-guardrails` skill, file `behaviour-rules.md` (Python, C#, TypeScript) |

Add `reference-architecture` (recipe 11 of the `cdec-guardrails` skill) when a new
abstraction or a new kind of class must always be a decision. Then a contributor can add a
member of an existing family, and a new family needs a proposal.

The structure of a pattern can be right while its behaviour drifts: an observer that
writes back into its subject, a command handler that emits before it commits, a value
object that a method changes. The behavioural guardrails of the usual patterns:

| Pattern | The behaviour it promises | Rule or tag |
| --- | --- | --- |
| Value object | No method changes it. | `immutable` with `analysis: effects`, or `@pure` on its methods |
| Strategy, policy | It computes. It does no I/O. | `forbidden-effects` on the family, or `@pure` |
| Repository, gateway (adapter) | Only it talks to its store or system. | `writers-only` with `lane: db`, `forbidden-effects` on the domain |
| Command and handler | One handler changes one aggregate, in one transaction, and emits after. | `writers-only`, `require-guard`, `forbidden-hazards` with `dual_write` |
| Observer, domain event | A listener reacts. It does not change its subject. | `forbidden-interactions` from the listeners to the subject, `kinds: [W, M]` |
| Template method | The skeleton keeps its steps. | `@spine(locked=True)` on the template method, `spine-lock` |
| Facade | It calls. It owns no state of the subsystem. | `forbidden-effects` with `effects: [M]` and `allow_self: false` |
| Single owner, actor | Only the owner writes its state, from its own context. | `@owns`, `writers-only`, `contexts:` + `context-boundaries` |

`cdec components --scope component:<the classes of the pattern>` draws the roles and who
touches whom. Save it in the shared view of the pattern.

Write each `message:` for a contributor who does not know the pattern:

```
Class '{qualified_name}' inherits from `{base}`, but its name ({name}) does not match
/{pattern}/. Each pricing rule is a Strategy: it implements `PricingStrategy` and its name
ends in `Strategy`. The shared view "Pricing strategies" shows the family.
```

## Grow the code inside a pattern

A good pattern makes the common change cheap. With its guardrails, the common change also
needs no design review.

1. Find the pattern that owns the change. Open its shared view, or search the
   `description` fields of the model for the role.
2. Add the class in the role that the pattern gives it: a new strategy, a new handler, a
   new adapter. Use the name that the naming rule expects.
3. Connect it in the composition root or in the factory. Do not change the context.
4. Run `cdec check`. The membership, shape and wiring rules confirm that the new class fits.
5. If the change needs a change of the abstraction (a new method on the interface), stop.
   That is a design change: propose it with the `cdec-architecture-first` skill.

A contributor must never change a guardrail to add a class. If the class does not fit, the
pattern does not fit the change, and that is a question for the reviewer.

## Refactor toward a pattern

Do the refactor as a sequence of reviewed designs, with the behaviour frozen. The
`cdec-brownfield` skill gives the full procedure.

1. Freeze the behaviour. Lock the tests of the area with `implementation-locks` `targets`.
2. Start a design from the code:
   `cdec design .cdec/proposals/<pattern>.json --from code --title "<pattern>" -m "why"`.
3. Draw the target shape of the pattern in the model. Keep the old classes that the
   pattern replaces until the last step, so that the diff shows them in red.
4. `cdec propose`, and get the approval.
5. `cdec plan lock <pattern>.json`. The gate fails until the code has the pattern.
6. Refactor in small commits. Run `cdec check` after each one.
7. `cdec snapshot take "<pattern>"` when the plan matches. Then add the guardrails of the
   pattern as errors.

Common refactorings toward a pattern:

| The smell | The refactoring | The pattern |
| --- | --- | --- |
| A `switch` on a type code | Replace the conditional with polymorphism | Strategy or state |
| Subclasses for each mix of behaviour | Replace inheritance with delegation | Decorator |
| A subclass that extends a base only to reuse code | Replace inheritance with composition | Strategy for the varying part |
| A constructor call of a concrete class in many places | Move the construction into one place | Composition root, factory |
| A domain class that calls the database | Extract an interface, move the implementation | Ports and adapters |
| Two hierarchies that grow together | Connect them by composition | Bridge: one hierarchy holds the other |
| A god class that each client uses | Split it, keep one entry | Facade over the new classes |
| Steps duplicated in sibling classes | Pull the steps up, keep the varying step down | Template method |
| A base with many optional hooks | Replace each hook with a collaborator | Strategy for each step |

## Review a hierarchy against its pattern

For each hierarchy that a change touches:

1. Name the pattern of the hierarchy. If it has none, ask if it needs one, or if it is a
   hierarchy for reuse that composition can replace.
2. Read the guardrails of that pattern in `.cdec/rules.yaml`. A missing kind of guardrail
   (membership, shape, wiring, placement) is a gap. Propose the rule.
3. Check each new class against its role: the name, the base, the layer, the
   collaborators that it constructs.
4. Check that the context still depends on the abstraction only.
5. Run the review script of the `cdec-brownfield` skill. A new overlap between two members
   of a family shows code to pull up into the base. A deep chain shows a second axis.

## Do not do these things

- Do not add a pattern for a case that does not exist. Speculative generality is a smell.
- Do not add a pattern without its guardrails. Without them, the second contributor
  breaks it.
- Do not mix two patterns in one class. A class has one role.
- Do not let the context of a pattern name a concrete member of the family.
- Do not change the abstraction of a pattern in the same commit as a new member. The first
  is a design change, the second is not.
- Do not invent tags for TypeScript or Svelte. Use the rules in `.cdec/rules.yaml`: naming,
  references and frozen members work in each language.
