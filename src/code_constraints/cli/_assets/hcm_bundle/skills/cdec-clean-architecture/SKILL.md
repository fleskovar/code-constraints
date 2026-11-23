---
description: The best practices of clean code, object-oriented design and clean architecture for a project gated by code-constraints, each with the cdec check that keeps it. Explains the dependency rule, SOLID, cohesion and coupling and the package principles, gives a review procedure for a design or a change, and a catalogue of code smells and weak class hierarchies with how to detect each one and how to fix it. Use when you review a design, a change or a class hierarchy, judge if a structure is clean, or decide how to fix a smell.
---

# Clean architecture with code-constraints

A clean architecture is easy to change. A change touches few classes, the classes that it
touches are in one place, and the business rules do not depend on the technology. `cdec`
sees the classes, their members, their bases and their references. Thus most principles
below have a check, and the others have a review question.

The file `./smells.md` of this skill is the catalogue of smells: what each smell looks like,
how to detect it with `cdec`, and how to fix it.

## The dependency rule

The source code dependencies point inward, toward the business rules. The business rules
know nothing of the database, the network, the UI or the framework.

| Ring | Layer in `cdec` | It knows |
| --- | --- | --- |
| Entities and value objects | `domain` | Nothing outside the domain |
| Use cases | `application` | The domain |
| Interface adapters | `infrastructure`, `presentation` | The use cases and the domain |
| Frameworks and drivers | outside the parsed source, or the composition root | Each class |

When an inner class needs an outer service, the inner ring defines an interface (a port),
and the outer ring implements it. The dependency at run time goes out. The dependency in the
source goes in.

The check: the layer rules of the `cdec-guardrails` skill (file `shape.md`), and recipe 3
(ports and adapters) of its file `patterns.md`.

## SOLID, in the diagram and in the gate

| Principle | What it means for the class diagram | The check |
| --- | --- | --- |
| **Single responsibility.** A class has one reason to change. | A class has one sentence in its `description`, few members and a low fan-out. | `max-class-fanout`. The review script of the `cdec-brownfield` skill reports large classes and overlaps. |
| **Open for extension, closed for modification.** New behaviour is a new class, not an edit of an old one. | A variation is a subclass of a stable abstraction. The context depends on the abstraction only. | `new-class-constraints` (approved bases), `frozen-members` on the abstraction, `forbidden-references` from the context to the concrete classes. |
| **Liskov substitution.** A subclass can replace its base. | A subclass keeps the signatures of its base and does not refuse a method. | `frozen-members` on the base. The rest is a review: read each override. |
| **Interface segregation.** A client depends only on the methods that it uses. | Small interfaces with few operations. A class implements several small interfaces. | `frozen-members` keeps each interface small after the review. The diagram shows the size. |
| **Dependency inversion.** High-level code and low-level code both depend on abstractions. | The use cases and the domain refer to interfaces. Only the composition root refers to the concrete adapters. | Layer rules, `no-instantiation` on the use cases, recipe 19 (composition root). |

## Cohesion and coupling

- **High cohesion.** The members of a class work on the same data. The classes of a package
  change for the same reason. A class whose methods use disjoint sets of fields is two
  classes.
- **Low coupling.** A class uses few other classes, through their interfaces. Each edge in
  the diagram is a coupling. The `cdec-guardrails` skill, file `shape.md`, lists how to keep
  the edges few.
- **Composition over inheritance.** Inheritance couples a subclass to the full body of its
  base. Use it for a real "is a" relation with substitution. Use composition to reuse code.
- **Tell, do not ask.** Put the behaviour in the class that holds the data. A method that
  reads many fields of a different class belongs in that class (feature envy).
- **Law of Demeter.** A method uses its own fields, its parameters and the objects that it
  creates. It does not walk a chain such as `order.customer.address.city`. A long chain
  shows as a fan-out to classes that the method does not need.
- **Do not repeat knowledge.** Two classes that apply the same business rule are a
  duplication. Two classes that look similar and change for different reasons are not.
- **You do not need it yet.** Do not add an abstraction, a parameter or a hook for a future
  case. An interface with one implementation is a cost with no benefit, except at a
  boundary or for a test.

## Package principles

| Principle | Meaning | The check |
| --- | --- | --- |
| Acyclic dependencies | The package graph has no cycle. | `no-cyclic-package-dependencies` |
| Stable dependencies | A package depends on packages that change less often than it does. | The layer rules. The domain and the kernel are at the bottom. |
| Stable abstractions | A stable package is abstract: it holds interfaces and value objects. | Review. A package at the bottom with concrete technology classes is a smell. |
| Common closure | The classes that change together are in one package. | Review with `cdec diff <old> <new>`: a typical change touches one package. |
| Common reuse | The classes that are used together are in one package. | The package diagram: a package whose classes have different clients is two packages. |

## Review a design or a change

Do these steps for a proposal, a pull request or a subsystem.

1. Run `cdec check`. Read each issue. A clean design has no new exception.
2. See the change. For a proposal, `cdec propose`. For two commits,
   `cdec diff <old ref> <new ref> --lang <language> --out .cdec_cache/change.xmi`, then
   open it in `cdec ui`.
3. For each new class, answer the questions of the
   [class checklist](#class-checklist).
4. For each new edge between two packages or two layers, do the coupling review of the
   `cdec-architecture-first` skill.
5. For each new or changed hierarchy, answer the questions of the
   [hierarchy checklist](#hierarchy-checklist).
6. Run the review script of the `cdec-brownfield` skill on the model of the change. Compare
   its sections with the run before the change. A new overlap, hub or deep chain is a
   finding.
7. For each finding, give the smell from `./smells.md`, the fix and the guardrail that
   keeps the fix.

### Class checklist

- Its responsibility is one sentence with no "and".
- No other class owns the same concept.
- It is in the layer of its responsibility.
- It uses 7 classes or fewer, through interfaces where it crosses a layer.
- Its operations have 4 parameters or fewer.
- It does not construct its collaborators, unless it is a factory or the composition root.
- A value without identity is `immutable` and `sealed`.

### Hierarchy checklist

- The base is an abstraction that the callers use. Each subclass can replace it.
- No subclass overrides a method to do nothing or to raise an error.
- It has 2 levels of project classes or fewer.
- It varies on one axis. A second axis is a second hierarchy, connected by composition.
- No code outside the hierarchy switches on the concrete type.
- Each class that is not designed as a base is `sealed`.
- A new subclass is limited to the approved bases (`new-class-constraints`).

## Rules

- Name the principle and the smell in each finding. "This is not clean" is not a finding.
- Propose the smallest fix that removes the smell. A fix that adds a pattern needs a reason
  that is in the code now.
- Give each fix a guardrail, so that the smell does not come back. If no check can keep it,
  say so.
- A structural fix is a design change. Use the `cdec-architecture-first` procedure.
