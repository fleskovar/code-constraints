# Control the shape of the codebase

The shape of a codebase is the graph of references between its classes, its packages and
its layers. `cdec` sees this graph, and its rules keep the graph in a known form. This
file tells you which form to aim for, and which rule keeps each property of that form.

A good shape has three properties:

1. Few edges. Each edge between two packages or two layers has a reason.
2. One direction. The edges go from the code that changes often to the code that is stable.
3. No cycles. Each package can be read, tested and changed with only the packages below it.

The recipes in `./patterns.md` give the YAML for each rule below. The options of each rule
type are in `./rules.md`.

## The principles and their checks

| Principle | The check that keeps it | Recipe |
| --- | --- | --- |
| The dependencies point down, to the stable code. | `layer-dependencies` or `forbidden-package-references` | 1, 2, 17 |
| The package graph has no cycle. | `no-cyclic-package-dependencies` | 5 |
| A boundary is crossed through an interface that the lower layer owns. | `layer-dependencies` + `frozen-members` on the port | 3 |
| One place constructs the concrete classes. | A `composition` layer + `no-instantiation` | 8, 19 |
| The shared code is a leaf. | `forbidden-package-references` | 18 |
| The features do not know each other. | `forbidden-package-references` | 17 |
| No class becomes a hub. | `max-class-fanout` | 13 |
| A class is extended only when its design permits it. | `sealed` + `new-class-constraints` | 7, 16 |
| Each new edge is a decision. | The proposal review + `reference-architecture` | 11 |

Turn on `no-cyclic-package-dependencies` in each project with more than a few packages. It
needs no tags and no configuration, and a cycle is the most expensive coupling to remove.

## Organise the code in layers

A layer is a group of classes with one kind of responsibility. The layers put the edges in
order: a class can use a class of its own layer or of a layer below it.

### Choose the layers

Start with this set. Remove a layer that the project does not need.

| Layer | Responsibility | Examples |
| --- | --- | --- |
| `domain` | The business concepts and their rules. No I/O, no framework. | Entities, value objects, domain services, ports |
| `application` | The use cases. One class for each operation of the system. | `PlaceOrder`, `CancelSubscription` |
| `infrastructure` | The adapters to the world outside: storage, network, files, clock. | `SqlOrderRepository`, `HttpPaymentGateway` |
| `presentation` | The entry points for users and other systems. | Controllers, CLI commands, views, API handlers |
| `composition` | The code that constructs the objects and connects them. | `CompositionRoot`, the DI container setup |

- Use three to five layers. Each extra layer adds a row to the matrix and a choice to each
  new class.
- Name a layer after its responsibility, not after a technology. `infrastructure` stays
  correct when the database changes. `sql` does not.
- Give each class one layer. A class that has two responsibilities is two classes.
- Do not make a layer for one class. Put the class in the layer of its responsibility.

### Write the matrix

The `allow:` matrix of the `layer-dependencies` rule is the policy. Write it with these
rules:

- **Make each layer a key.** A layer that is not a key has no constraint. A misspelt
  `layer` tag thus gives an unconstrained layer, and `cdec check` does not report it.
- **Write `domain: []`.** The empty list says "this layer depends on nothing". An absent
  key says "this layer can depend on anything".
- **List each permitted layer.** The matrix is not transitive. With
  `presentation: [application]` and `application: [domain]`, a reference from
  `presentation` to `domain` fails.
- **Start relaxed.** Let a layer use each layer below it, for example
  `presentation: [application, domain]`. A strict matrix makes each layer copy the types
  of the layer below it. Choose strict only when a layer must not see those types, for
  example a public API that returns its own data classes.
- **Put the ports in one layer.** Put each interface that an adapter implements in
  `domain`, or put each one in `application`. Then give `infrastructure` that layer only.
- **Let only `composition` use each layer.** No other layer lists `composition`. Thus a
  class that asks the container for an object fails the rule.

The matrix for the set above:

```yaml
    allow:
      composition:    [presentation, application, infrastructure, domain]
      presentation:   [application, domain]
      application:    [domain]
      infrastructure: [domain]
      domain:         []
```

### Split a layer into sub-layers

A sub-layer is a smaller group inside a layer. A dot in the name makes it:
`@layer("domain.billing")` is in `domain`. Use a sub-layer when one part of a layer needs a
different rule from the rest of the layer.

How the rule reads a sub-layer:

- **The most specific key governs.** A class in `domain.billing.tax` follows the key
  `domain.billing.tax`, else `domain.billing`, else `domain`.
- **A sub-layer with no key follows its layer.** A new sub-layer changes nothing until you
  give it a key.
- **A reference inside the governing key is free.** With only `domain: []`, the sub-layers
  of `domain` can use each other.
- **A listed layer covers its sub-layers.** `infrastructure: [domain]` permits each
  sub-layer of `domain`. List `domain.shared` to permit that sub-layer only.

How deep to go:

| Levels | Example | When |
| --- | --- | --- |
| 0 | `domain` | The default. Most projects need no sub-layer. |
| 1 | `domain.billing` | One part of a layer needs its own rule. This is the usual case. |
| 2 | `domain.billing.tax` | A large layer with an inner boundary of its own. Rare. |
| 3 or more | `domain.billing.tax.eu` | Almost never. Use a package rule or a smaller design. |

- Use one level of sub-layers. Use two levels only in a large codebase.
- Give a sub-layer a key only when it needs its own rule. A key also closes the sub-layer
  to its sibling sub-layers, also with the same list as its layer (example 2).
- Name a sub-layer after a business area or a responsibility, not after a class.
- Do not make a sub-layer for one or two classes.
- Keep the top-level layers as the main policy. A sub-layer refines a layer. It does not
  replace the layer.

Examples:

1. **Bounded contexts in the domain.** `billing` and `shipping` must not know each other.
   Both may use the shared kernel.

   ```yaml
       allow:
         domain:          []
         domain.billing:  [domain.shared]
         domain.shipping: [domain.shared]
         domain.shared:   []
   ```

   A reference from `domain.billing` to `domain.shipping` fails. A reference from either one
   to `domain.shared` passes.

2. **The adapters do not use each other.** Each adapter implements a port of the domain.
   An adapter that calls another adapter hides a dependency.

   ```yaml
       allow:
         infrastructure:           [domain]
         infrastructure.db:        [domain]
         infrastructure.messaging: [domain]
   ```

   A reference from `infrastructure.db` to `infrastructure.messaging` fails. Without the two
   sub-layer keys, the key `infrastructure` governs both, and the reference is free.

3. **A public API in the application layer.** Only the API part is visible to the
   presentation layer.

   ```yaml
       allow:
         presentation:        [application.api]
         application:         [domain]
         application.api:     [application, domain]
   ```

   `presentation` can use `application.api` and its sub-layers, but not the rest of
   `application`.

Why sub-layers help:

- One layer can hold two rules. Without sub-layers, the matrix gives each class of a layer
  the same rule.
- The top level stays short. Three to five layers stay readable, and the detail goes one
  level down.
- The diagram shows the structure. In **Area** mode, each sub-layer is a frame inside its
  layer, so a reviewer sees the inner boundaries.
- A new part of a layer starts with the rule of its layer. Its own key is a later decision.

### Map the layers to the code

The rule that you use depends on where the layers are in the folders.

| The folders are | Use | Recipe |
| --- | --- | --- |
| One folder for each layer: `shop/domain/`, `shop/infrastructure/` | `forbidden-package-references`. No tags. | 1 |
| One folder for each feature, with a sub-folder for each layer: `shop/orders/domain/` | `forbidden-package-references` with `*` in the glob. No tags. | 17 |
| One folder for each feature, with mixed files | The `layer` tag + `layer-dependencies` | 2 |

Prefer a folder layout when the project can have one. A folder rule needs no tags, so a new
class cannot escape it. It also works in TypeScript and Svelte, which have no tags.

When you use tags:

- **Tag each class of the layered subsystem.** `layer-dependencies` ignores a class that
  has no `layer` tag, as a source and as a target.
- **Tag each new class in the proposal.** In the JSON model, the tag is
  `{ "name": "layer", "args": ["'domain'"] }`. In the editor of the viewer, use
  **Set layer…** on a class.
- **Keep the logic in classes (Python).** The model has no module-level functions. A
  reference from a free function is not seen by a dependency rule.

### Verify the layers

A layer rule that matches nothing looks like a rule that passes. Do these steps after you
add or change the layers.

1. Open the class diagram. In the **Visibility** card, set **Namespaces** to **Area** and
   **Group by** to **Layer**.
2. Make sure that each group is a key of `allow:`, and that no class is outside a group.
3. Add one forbidden reference to the code, for example a `domain` attribute of an
   `infrastructure` type.
4. Run `cdec check`. Make sure that the layer rule reports the reference.
5. Remove the reference.

## Keep the couplings few and simple

An edge between two classes is a coupling: a change to the target can break the source.
Each guideline below removes an edge, or makes an edge less expensive.

- **Add an edge only when the task needs it.** In a proposal, list each new edge between
  two packages and between two layers. The reviewer approves each one.
- **Point each edge down.** If a lower class needs a higher class, invert the edge. Define
  an interface in the lower layer, and implement it in the higher layer (recipe 3).
- **Do not add an interface for each class.** An interface is a second element to keep in
  step. Add one at a layer boundary, for a second implementation, or for a test double.
- **Prefer composition to inheritance.** A subclass depends on the full body of its base.
  Tag `sealed` on each class that is not designed for extension. Use
  `new-class-constraints` to permit new subclasses of approved bases only (recipe 16).
- **Inject the collaborators.** A class that constructs a concrete class depends on it.
  Give the collaborator to the constructor. Tag the use cases `no-instantiation`. Let the
  composition root construct the objects (recipe 19).
- **Pass values across a boundary.** At a layer boundary, pass an `immutable`, `sealed`
  value object. Do not pass a mutable object that a different layer owns (recipe 7).
- **Keep the shared code small and at the bottom.** A `common` or `utils` package collects
  edges in each direction. Make the shared package a leaf (recipe 18). Move code that only
  one feature uses into that feature.
- **Keep the features independent.** If two features need the same type, move the type to
  the shared package. If two features need each other, they are one feature.
- **Limit the fan-out.** Start `max-class-fanout` as a `warning` with a limit from 7 to 10.
  Exempt the composition root, because it knows each class by design.
- **Delete the dead classes.** A class that nothing uses is still an element to read and
  to keep in step. `dangling-classes` finds it (recipe 13).

## Read a coupling problem in the report

| The report says | The usual cause | The fix |
| --- | --- | --- |
| `Cyclic package dependency: a -> b -> a` | The two packages share a type. | Move the type to a leaf package, or invert one edge with an interface. |
| `domain` may not depend on `infrastructure` | A domain class names a concrete adapter. | Define a port in the domain. Give the adapter to the constructor. |
| A layer may not depend on `composition` | A class asks the container for an object (service locator). | Give the object to the constructor. |
| A shared package refers to a feature | The shared code knows a feature. | Move the code into the feature. |
| A feature refers to a different feature | The features share a type, or one feature is not complete. | Move the type to the shared package, or merge the features. |
| `references N classes (limit: M)` | The class has too many responsibilities, or it builds its collaborators. | Split the class. Inject the collaborators through interfaces. |
| `[no-instantiation]` in a use case | The use case constructs an adapter. | Give the adapter to the constructor. Construct it in the composition root. |

A fix that removes an edge is better than a fix that moves an edge. A fix that adds an
interface only to pass the rule adds a coupling. Do not do it.

## A rule set to start with

Turn on the rules in this order. Each step is useful alone.

1. `no-cyclic-package-dependencies` (recipe 5).
2. The layers: recipe 1, 17 or 2, as the folders permit. Add the shared leaf (recipe 18).
3. `frozen-rules` (recipe 14), when the project uses tags.
4. `tag-conformance` with `rules: [no-instantiation]` on the use cases (recipe 8). Add
   `sealed` and `immutable` when the value objects are tagged.
5. `max-class-fanout` and `dangling-classes` as `warning` (recipe 13).
6. `reference-architecture` (recipe 11), when each structural change must be a decision.

On a mature codebase, accept the current issues of each new rule first. See
[Existing violations](./SKILL.md#existing-violations). Then only a new coupling fails.

## Do not do these things

- **Do not widen `allow:` to pass the gate.** A new direction in the matrix is a design
  change. It needs a proposal and an approval.
- **Do not leave a class untagged to escape the matrix.** An untagged class in a layered
  subsystem is a hole in the rule.
- **Do not add an `ignore:` glob for new code.** An ignore glob is for code that the rule
  cannot judge, for example generated code or a composition root.
- **Do not use `ignore:` to exempt the source from a wide `to:` glob.** `ignore` applies to
  the two ends of the edge. `from: ["shop.kernel.**"]`, `to: ["shop.**"]` with
  `ignore: ["shop.kernel.**"]` exempts the kernel itself, and the rule checks nothing.
  Write each forbidden package in `to:`.
- **Do not add a package only to break a cycle.** A cycle that moves to a new package is
  still a cycle. Find the shared type, and put it below the two packages.

## Limits to tell the reviewer

- Only references to project classes are edges. An import of a third-party library, for
  example an ORM in the domain, is not seen. Review such imports in the code review.
- `forbidden-package-references` with a list of packages in `to:` does not cover a package
  that is added later. Add each new top-level package to the list.
- `layer-dependencies` examines each class on each run. To adopt it on old code, accept
  the current issues with `cdec check --automatic-exceptions rules`.
- TypeScript and Svelte have no tags. Their layers must be folders.
