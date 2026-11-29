# Code smells and weak class hierarchies

Each smell gives what it looks like, the `cdec` signal that finds it, the fix, and the
guardrail that keeps the fix. "Review script" is `review_model.py` of the `cdec-brownfield`
skill. The recipes are in the file `patterns.md` of the `cdec-guardrails` skill.

A signal is a candidate, not a proof. Read the code before you call a smell.

## Smells of a class

| Smell | It looks like | The `cdec` signal | The fix | The guardrail after the fix |
| --- | --- | --- | --- | --- |
| **God class** | One class does the work of a subsystem. | Review script: largest classes, hubs. `max-class-fanout`. | Split it by responsibility. Keep a facade if the callers need one entry. | `max-class-fanout` as an error |
| **Divergent change** | One class changes for different reasons. | `cdec diff` over several commits: the same class in unrelated changes. | Split it along the reasons. | `max-class-fanout` |
| **Shotgun surgery** | One change touches many classes. | `cdec diff` of one feature change: many changed classes in many packages. | Move the knowledge into one class. | `forbidden-package-references` that keep it in one package |
| **Feature envy** | A method uses the data of a different class more than its own. | The diagram: an edge to a class whose attributes the method reads. Review the body. | Move the method into the class that has the data. | Review |
| **Data class** | Attributes and no behaviour, in the domain. | Review script: data classes. | Move the behaviour that uses the fields into the class. | `immutable` if it is a value |
| **Primitive obsession** | `str`, `int` or `float` for a domain concept: an amount, an id, an email. | The diagram: attributes and parameters of primitive types in the domain. | Introduce a value object. | `immutable` + `sealed`, recipe 7 |
| **Long parameter list** | More than 4 parameters. | Review script: long parameter lists. | A parameter object, or a split of the operation. | Review |
| **Lazy class** | A class that does almost nothing, and one class uses it. | The diagram: one member and a fan-in of 1. | Merge it into its user. | `dangling-classes` |
| **Middle man** | A class that only forwards each call to one other class. | The diagram: each operation of the class has a twin on its one target. | Call the target directly. | Review |
| **Speculative generality** | An interface, a base or a parameter for a case that does not exist. | Review script: abstractions with one implementation, and with none. | Remove the abstraction. Add it again when the second case comes. | `reference-architecture` makes each new abstraction a decision |
| **Service locator** | A class asks a container or a registry for its collaborators. | A layer rule fails on an edge to the composition root. | Give the collaborators to the constructor. | Recipe 19 |
| **Hidden construction** | A use case constructs an adapter, a client or a repository. | `tag-conformance` with `no-instantiation`. The diagram: an edge from a use case to an adapter. | Inject it. Construct it in the composition root. | `no-instantiation`, recipe 8 |
| **Mutable value** | A value object with a setter, or a method that changes a field. | `tag-conformance` with `immutable`. | Return a new value from each operation. | `immutable` + `sealed` |
| **Duplicated function** | Two functions or methods with one algorithm, copied and changed a little. | `cdec abstractions`: the verdicts `equivalent`, `guard-extension`, `parameterizable`. | Extract one function. The differences become parameters. | `abstraction-candidates` with a ratchet (`cdec-guardrails`, recipe 21) |
| **Duplicated class** | Two classes with one responsibility and two names. | Review script: same name, overlapping classes. The responsibility table of the `cdec-brownfield` skill. | Merge them. Keep the name of the business. | `no-new-classes` on the area for one step, then `reference-architecture` |

## Smells of a hierarchy

| Smell | It looks like | The `cdec` signal | The fix | The guardrail after the fix |
| --- | --- | --- | --- | --- |
| **Deep hierarchy** | More than 2 or 3 levels of project classes. | Review script: deep hierarchies. The diagram: a long vertical chain. | Replace a level with composition: the subclass holds a collaborator. | `new-class-constraints` with the approved bases |
| **Inheritance for reuse** | A subclass that extends a base only to call its helpers. | The diagram: a base with helpers and no abstract operation. | Move the helpers into a collaborator. | `sealed` on the former base |
| **Refused bequest** | A subclass overrides a method to do nothing or to raise an error. | Review the overrides. `cdec` cannot see a body that does nothing. | Remove the method from the base, or split the base into two interfaces. | `frozen-members` on the smaller interfaces |
| **Fat interface** | An interface with many operations, and each client uses a few. | The diagram: an interface with many operations and many implementers. | Split it by client. | `frozen-members` on each new interface |
| **Parallel hierarchies** | Each new class in one hierarchy needs a new class in a second one. | The diagram: two trees of the same shape, with matching name prefixes (`Pdf*`, `Html*`). | Merge the two, or connect them by composition (bridge). | `new-class-constraints` on one hierarchy only |
| **Switch on type** | `isinstance` chains or a `switch` on a type code outside the hierarchy. | Review the bodies. `cdec` sees the references to each subclass from one class. | Add a polymorphic method to the base. The context calls it. | `forbidden-references` from the context to the concrete subclasses |
| **Unstable base** | Each change to the base breaks its subclasses. | `cdec diff`: the base changes in many commits. | Freeze the base and move the variation into the subclasses. | `frozen-members` on the base, recipe 9 |
| **Open by accident** | A class that is not designed for extension has subclasses. | The diagram: a concrete class with subclasses. | Make it `sealed`. Replace the subclasses with composition. | `sealed` + `tag-conformance` |
| **Wide family with no rule** | Many subclasses of one base with names that do not show the role. | The diagram: a base with many children. | Name each subclass after the role. | `subclass-naming` |

## Smells of the packages

| Smell | It looks like | The `cdec` signal | The fix | The guardrail after the fix |
| --- | --- | --- | --- | --- |
| **Cycle** | Two packages that depend on each other, directly or through others. | `no-cyclic-package-dependencies` | Move the shared type below the two, or invert one edge with an interface. | `no-cyclic-package-dependencies` |
| **Mutual reference** | Two classes that know each other. | Review script: mutual references. | Remove one direction, or merge the two. | Review |
| **Upward dependency** | The domain refers to the infrastructure or to the UI. | The layer rules. | A port in the domain, the adapter in the infrastructure. | Layer rules, recipe 3 |
| **Utility dump** | A `common` or `utils` package that many packages use, and that uses many packages. | The package diagram: a package with edges in each direction. Review script: hubs. | Move each helper into the one feature that uses it. Keep only shared value types in a leaf kernel. | Recipe 18 |
| **Feature tangle** | Each feature refers to the internals of the others. | The package diagram. `forbidden-package-references` between features. | Let a feature use another only through its domain or a published interface. | Recipe 17 |
| **Dead code** | Classes that nothing uses. | `dangling-classes`. Review script: abstractions with no implementation. | Delete them. | `dangling-classes` as an error |

## What `cdec` cannot see

Tell the reviewer that these smells need a reading of the code:

- The body of a method: a long method, a `switch` on a type, an override that does nothing.
  A duplicated algorithm is the exception: `cdec abstractions` reads the bodies.
- A dependency on a third-party library. Only references to project classes are edges.
- In Python, a module-level function.
- The history of a class. Use `cdec diff` between two git refs for divergent change and
  shotgun surgery.
