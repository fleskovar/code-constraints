# Pattern catalogue

Each pattern gives the problem that it solves, its shape in the class diagram, the
guardrails that keep contributors inside it, and how to grow it. The examples use the
package `shop`. Change the globs to the names of the project. The full recipes are in the
file `patterns.md` of the `cdec-guardrails` skill. "Recipe N" points there.

The four kinds of guardrail are in the `SKILL.md` of this skill: membership, shape, wiring
and placement.

| Pattern | Problem | Kind |
| --- | --- | --- |
| [Ports and adapters](#ports-and-adapters) | The business rules must not depend on a technology. | Architecture |
| [Repository](#repository) | The domain needs to store and find aggregates. | Architecture |
| [Composition root](#composition-root) | Each class must not build its collaborators. | Architecture |
| [Value object](#value-object) | A value has rules and no identity. | Domain |
| [Factory](#factory) | A construction has rules. | Creational |
| [Strategy](#strategy) | One operation has several interchangeable algorithms. | Behavioural |
| [State](#state) | The behaviour of an object depends on its state, and the states grow. | Behavioural |
| [Template method](#template-method) | Several classes share the steps of an algorithm and differ in one step. | Behavioural |
| [Command and handler](#command-and-handler) | Each request of the system is one object, handled in one place. | Behavioural |
| [Observer and domain event](#observer-and-domain-event) | A change must reach other parts that the source does not know. | Behavioural |
| [Adapter](#adapter) | A class must use an interface that does not fit. | Structural |
| [Decorator](#decorator) | Add behaviour around an object without a subclass for each mix. | Structural |
| [Facade](#facade) | A subsystem has one simple entry for its clients. | Structural |
| [Composite](#composite) | A tree of parts that the client treats as one part. | Structural |

---

## Ports and adapters

**Shape.** An interface (the port) in `domain`. One class (the adapter) in
`infrastructure` for each technology. The domain and the use cases refer to the port only.

**Guardrails.** Recipe 3: the layer matrix, `subclass-naming` for the adapters, and
`frozen-members` on the ports.

**Grow.** A new technology is a new adapter of an existing port. It needs no change to the
domain. A new need of the domain is a new port, and that is a design change.

**Trap.** Do not make a port for a class that is not at a boundary. A port inside the
domain is speculative generality.

## Repository

**Shape.** A port `<Aggregate>Repository` in `domain` with `save`, `get` and the queries
that the use cases need. One adapter for each store.

**Guardrails.**

```yaml
  - id: repositories-are-named-repositories
    type: subclass-naming
    severity: error
    base: "*Repository"
    name_pattern: ".*Repository$"

  - id: repository-ports-are-stable
    type: frozen-members
    severity: error
    scope: diff
    classes: ["shop.*.domain.*Repository"]
    kinds: [operation]
    message: |
      The {kind} '{member}' on port '{qualified_name}' was {action}. Each adapter
      implements this port. Change the port and its adapters as one design change.
```

**Grow.** A new query is a change of the port. Propose it. Do not add a generic
`find(filter)` to avoid the review: it moves the query language into the callers.

**Trap.** One repository for each aggregate, not for each table.

## Composition root

**Shape.** One class (or one class for each entry point) in a package `app` that constructs
each concrete class and connects them. No other class refers to it.

**Guardrails.** Recipe 19: the matrix with a `composition` layer, or the folder rule
`only-the-root-knows-each-class` of the `cdec-greenfield` skill. `no-instantiation` on the
use cases. Exempt the root from `max-class-fanout` and from `dangling-classes`.

**Grow.** A new class is connected in the root, and nowhere else.

**Trap.** In Python, keep the root in a class. The model has no module-level functions.

## Value object

**Shape.** A small class in `domain` or `kernel`, with no identity. Each operation returns
a new value.

**Guardrails.** Recipe 7: `immutable` + `sealed` + `tag-conformance`. `frozen-rules` keeps
the two tags.

**Grow.** Replace each primitive attribute that has rules (an amount, an email, an id) with
a value object.

## Factory

**Shape.** One class or method that constructs a type with rules: validation, an id,
registration. The other classes get the object from it.

**Guardrails.** Recipe 6: `factory(creates=[...])` on the factory, `no-instantiation` on
the clients, `tag-conformance`.

**Grow.** A new type with rules gets its own factory, or joins the `creates` list of the
factory of its aggregate.

**Trap.** Do not add a factory for a type that a constructor builds correctly. The
constructor is the factory then.

## Strategy

**Shape.** An interface `<Name>Strategy` with one operation. One class for each algorithm.
The context holds one strategy and calls it. The composition root, or a factory, selects
the strategy.

**Guardrails.** Recipe 9, and the membership rule:

```yaml
  - id: pricing-strategies-are-named-strategies
    type: subclass-naming
    severity: error
    base: "PricingStrategy"
    name_pattern: ".*Strategy$"

  - id: the-strategy-interface-is-stable
    type: frozen-members
    severity: error
    scope: diff
    classes: ["shop.pricing.PricingStrategy"]
    kinds: [operation]

  - id: the-context-knows-the-interface-only
    type: forbidden-references
    severity: error
    from: ["shop.pricing.PriceCalculator"]
    to:   ["shop.pricing.*Strategy"]
    ignore: ["shop.pricing.PricingStrategy"]
    message: |
      '{source}' references the concrete strategy '{target}'. Depend on
      `PricingStrategy`, and let the composition root select the implementation.
```

`new-class-constraints` (recipe 16) examines each new class of the project. It has no
option for one package. Use it only when each new class of the project must extend an
approved base, for example `bases: ["*Strategy", "*Handler", "*Repository"]`.

**Grow.** A new algorithm is a new class that implements the interface. With these rules it
needs no design review: its name and its base are checked, and the context does not
change.

**Trap.** Two algorithms are an `if`. Introduce the strategy at the third.

## State

**Shape.** An interface `<Name>State` with one operation for each event. One `sealed` class
for each state. The context holds the current state and delegates each event to it. A state
returns the next state.

**Guardrails.** The same four rules as the strategy, with `State` in place of `Strategy`.
Add `sealed` on each state class, so that a state cannot be a variant of a different state.

**Grow.** A new state is a new class. A new event is a new operation on the interface: a
change of a frozen interface, and thus a design change.

**Trap.** A state machine with two states and no growth is a boolean.

## Template method

**Shape.** An abstract base with one public method that runs the steps, and abstract or
default methods for the steps. Each subclass implements the steps.

**Guardrails.**

```python
from cdec_rules import locked

class ReportExporter:                          # abstract base
    @locked(reason="the export steps are agreed; subclasses change the steps only")
    def export(self, report: Report) -> bytes:
        header = self.header(report)
        body = self.body(report)
        return header + body

    def header(self, report: Report) -> bytes: ...
    def body(self, report: Report) -> bytes: ...
```

```yaml
  - id: frozen-implementations
    type: implementation-locks
    severity: error

  - id: exporters-are-named-exporters
    type: subclass-naming
    severity: error
    base: "ReportExporter"
    name_pattern: ".*Exporter$"
```

The lock keeps the order of the steps. `frozen-members` on the base keeps the list of steps.

**Grow.** A new variant is a subclass that implements the steps.

**Trap.** A template method with many optional hooks is a base that each subclass refuses
in part. Prefer a strategy for each step.

## Command and handler

**Shape.** One immutable command class for each request (`PlaceOrder`). One handler for
each command (`PlaceOrderHandler`). A dispatcher selects the handler. The entry points
create commands and do not know the handlers.

**Guardrails.**

```yaml
  - id: handlers-are-named-handlers
    type: subclass-naming
    severity: error
    base: "Handler"
    name_pattern: ".*Handler$"

  - id: entry-points-do-not-know-the-handlers
    type: forbidden-references
    severity: error
    from: ["shop.*.presentation.**"]
    to:   ["*Handler"]
    message: |
      '{source}' references the handler '{target}'. Send the command to the
      dispatcher. The composition root registers the handlers.
```

Tag each command class `immutable` and `sealed`. Tag each handler `no-instantiation`.

**Grow.** A new request is a new command and a new handler.

## Observer and domain event

**Shape.** An immutable event class for each fact (`OrderPlaced`). A publisher interface in
`domain`. Subscribers in `application` or `infrastructure`. The source of the event does
not know the subscribers.

**Guardrails.**

```yaml
  - id: the-domain-does-not-know-the-subscribers
    type: forbidden-references
    severity: error
    from: ["shop.*.domain.**"]
    to:   ["*Subscriber", "*Listener"]
    message: |
      '{source}' references the subscriber '{target}'. Publish an event. The
      composition root connects the subscribers.

  - id: subscribers-are-named-subscribers
    type: subclass-naming
    severity: error
    base: "Subscriber"
    name_pattern: ".*Subscriber$"
```

Tag each event class `immutable` and `sealed`. `frozen-members` on the event classes keeps
their fields stable for the subscribers.

**Grow.** A new reaction is a new subscriber. The source does not change.

**Trap.** An event that a subscriber changes is a shared mutable object. Keep events
immutable.

## Adapter

**Shape.** A class that implements the interface of the project and holds the object of a
library or a legacy class. Each call translates.

**Guardrails.** Put the adapter in `infrastructure`. Name it after the interface that it
implements (`subclass-naming`). The layer rules keep the domain from the adapter.

**Grow.** One adapter for each foreign interface. Do not let the foreign types pass
through the adapter into the domain.

## Decorator

**Shape.** A class that implements an interface and holds an object of the same interface.
Each call adds behaviour (a cache, a retry, a log) and delegates.

**Guardrails.**

```yaml
  - id: decorators-are-named-after-their-role
    type: subclass-naming
    severity: error
    base: "PaymentGateway"
    name_pattern: '^(Caching|Retrying|Logging|Http|Fake)\w*PaymentGateway$'
```

Write a regular expression in single quotes. In a YAML single-quoted string, a backslash
is a backslash.

The pattern of the name is the list of the approved roles. A new role is a change of the
rule, and thus a decision. Put the decorators in `infrastructure`, and connect them in the
composition root.

**Grow.** A new cross-cutting behaviour is a new decorator. The core class does not change.

**Trap.** `cdec` cannot check that the decorator holds the same interface. Review it.

## Facade

**Shape.** One class in front of a subsystem with the few operations that its clients use.
The clients refer to the facade only.

**Guardrails.**

```yaml
  - id: clients-use-the-billing-facade
    type: forbidden-package-references
    severity: error
    from: ["shop.orders.**", "shop.shipping.**"]
    to:   ["shop.billing.internal.**"]
    message: |
      '{source}' must not depend on '{target}'. Use `shop.billing.BillingFacade`.
      The internals of billing can change without notice.

  - id: the-facade-is-stable
    type: frozen-members
    severity: error
    scope: diff
    classes: ["shop.billing.BillingFacade"]
```

**Grow.** A new need of a client is a new operation on the facade, and thus a design
change. The internals can change freely.

**Trap.** A facade that forwards each method of each internal class is a middle man.

## Composite

**Shape.** An interface for a part. A leaf class and a composite class that both implement
it. The composite holds a list of parts.

**Guardrails.** `frozen-members` on the part interface. `sealed` on the leaf classes.
`subclass-naming` on the part interface, so that each new part shows its role.

**Grow.** A new kind of part is a new leaf. The client code does not change.
