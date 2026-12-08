"""A starter entry for every rule type — the rule gallery of the web app.

Each starter is a complete, valid `rules.yaml` entry that a person adapts. The
values with a `myapp` prefix are placeholders. `tests/test_journey.py` builds
every entry, and fails when a rule type has no starter.

`group` orders the gallery. `needs_reference` marks the types that compare the
code against `.cdec/reference.xmi`: with a snapshot as the reference they
report only what changes after today, which makes them safe to turn on first.
"""

from __future__ import annotations

from typing import Any

from code_constraints.lint.rules import get_rule_class

GROUPS = (
    ("dependencies", "Dependencies", "Which parts of the code may use which other parts."),
    ("change", "Change control", "What may change after the reference model was set."),
    ("shape", "Shape", "Limits on the form of a class."),
    ("source", "Code tags and locks", "Checks that read the source code, not only the model."),
    ("behaviour", "Behaviour",
     "What the code does: effects, ownership, escapes and interactions (Python, C# and TypeScript)."),
)

_STARTERS: list[dict[str, Any]] = [
    {
        "type": "forbidden-package-references",
        "group": "dependencies",
        "title": "A package must not use another package",
        "summary": "Fails when a class in the `from` packages references a class in the `to` packages.",
        "entry": {
            "id": "domain-does-not-use-ui",
            "type": "forbidden-package-references",
            "severity": "error",
            "from": ["myapp.domain.**"],
            "to": ["myapp.ui.**"],
            "message": "'{source}' must not depend on '{target}'.\n"
                       "Move the reference to the package that owns the workflow.\n",
        },
    },
    {
        "type": "forbidden-references",
        "group": "dependencies",
        "title": "A class must not use another class",
        "summary": "The same check at class level: `from` and `to` are class name globs.",
        "entry": {
            "id": "views-do-not-use-repositories",
            "type": "forbidden-references",
            "severity": "error",
            "from": ["myapp.ui.*View"],
            "to": ["myapp.data.*Repository"],
        },
    },
    {
        "type": "layer-dependencies",
        "group": "dependencies",
        "title": "Layers",
        "summary": "Reads the `@layer` tags in the code. A layer may reference only the layers that `allow` lists for it.",
        "entry": {
            "id": "layering",
            "type": "layer-dependencies",
            "severity": "error",
            "allow": {"ui": ["domain"], "domain": ["data"], "data": []},
        },
    },
    {
        "type": "no-cyclic-package-dependencies",
        "group": "dependencies",
        "title": "No dependency cycles between packages",
        "summary": "Fails when packages depend on each other in a cycle. It has no options.",
        "entry": {
            "id": "no-package-cycles",
            "type": "no-cyclic-package-dependencies",
            "severity": "error",
        },
    },
    {
        "type": "no-new-classes",
        "group": "change",
        "title": "No class outside the reference model",
        "summary": "Fails for a class that is in the code and not in the reference. With a target model as the reference, the code can grow only what the plan contains.",
        "entry": {
            "id": "no-unplanned-classes",
            "type": "no-new-classes",
            "severity": "error",
            "ignore": ["tests.**"],
            "message": "'{qualified_name}' is not in the reference model.\n"
                       "Add it to the plan first, then set the plan as the reference.\n",
        },
    },
    {
        "type": "no-removed-classes",
        "group": "change",
        "title": "No class of the reference model may disappear",
        "summary": "Fails for a class that is in the reference and not in the code.",
        "entry": {"id": "no-removed-classes", "type": "no-removed-classes", "severity": "warning"},
    },
    {
        "type": "new-class-constraints",
        "group": "change",
        "title": "A new class must extend an approved base",
        "summary": "Checks only the classes that are not in the reference. Old code stays as it is.",
        "entry": {
            "id": "new-classes-extend-a-base",
            "type": "new-class-constraints",
            "severity": "error",
            "bases": ["myapp.domain.Entity"],
        },
    },
    {
        "type": "frozen-members",
        "group": "change",
        "title": "Freeze the members of a class",
        "summary": "Fails when an attribute or an operation of the named classes is added or removed.",
        "entry": {
            "id": "public-contract-is-frozen",
            "type": "frozen-members",
            "severity": "error",
            "classes": ["myapp.api.**"],
            "kinds": ["operation"],
        },
    },
    {
        "type": "frozen-rules",
        "group": "change",
        "title": "Freeze the constraint tags",
        "summary": "Fails when a tag that the reference model carries is removed from the code or made weaker.",
        "entry": {"id": "agreed-tags", "type": "frozen-rules", "severity": "error"},
    },
    {
        "type": "reference-architecture",
        "group": "change",
        "title": "The code must match the reference model exactly",
        "summary": "The strictest gate: any structural difference from the reference fails. Use it when the architecture is stable.",
        "entry": {
            "id": "matches-the-reference",
            "type": "reference-architecture",
            "severity": "error",
        },
    },
    {
        "type": "architecture",
        "group": "change",
        "title": "Services talk only through declared relations",
        "summary": "Fails when the solution architecture derived from the code (services, "
                   "databases, topics, external systems) has a relation that "
                   "`.cdec/architecture.yaml` does not declare, a declared one that is gone, a "
                   "write to data another service owns, or a change against the pinned baseline.",
        "entry": {
            "id": "declared-architecture",
            "type": "architecture",
            "severity": "error",
        },
    },
    {
        "type": "max-class-fanout",
        "group": "shape",
        "title": "A class may not reference too many classes",
        "summary": "Fails when a class references more than `limit` other classes.",
        "entry": {
            "id": "max-fanout",
            "type": "max-class-fanout",
            "severity": "warning",
            "limit": 10,
        },
    },
    {
        "type": "subclass-naming",
        "group": "shape",
        "title": "Subclasses of a base follow a name pattern",
        "summary": "Fails when a subclass of `base` has a name that does not match `name_pattern`.",
        "entry": {
            "id": "repositories-are-named-repository",
            "type": "subclass-naming",
            "severity": "error",
            "base": "*Repository",
            "name_pattern": ".*Repository",
        },
    },
    {
        "type": "dangling-classes",
        "group": "shape",
        "title": "No unused classes",
        "summary": "Fails for a class that no other class references. List the entry points of the program.",
        "entry": {
            "id": "no-unused-classes",
            "type": "dangling-classes",
            "severity": "warning",
            "entry_points": ["myapp.main.*"],
        },
    },
    {
        "type": "tag-conformance",
        "group": "source",
        "title": "The code obeys its own tags",
        "summary": "Reads the method bodies and checks the `@sealed`, `@immutable`, `@stateless`, "
                   "`@factory`, `@no_instantiation`, `@no_side_effects`, `@pure` and `@effects` tags. "
                   "`analysis: effects` checks them through effect inference (Python, C#).",
        "entry": {
            "id": "tags-must-be-honoured",
            "type": "tag-conformance",
            "severity": "error",
            "analysis": "effects",
        },
    },
    {
        "type": "stateless-classes",
        "group": "source",
        "title": "Services hold no state",
        "summary": "The classes the globs match may not keep state between calls: in `init` mode the "
                   "constructor sets the fields and nothing changes them after. The rule lives in "
                   "rules.yaml, so it cannot be deleted from the code by accident.",
        "entry": {
            "id": "services-are-stateless",
            "type": "stateless-classes",
            "severity": "error",
            "classes": ["myapp.services.*"],
            "mode": "init",
        },
    },
    {
        "type": "abstraction-candidates",
        "group": "source",
        "title": "Find code that does the same job",
        "summary": "Reads the function bodies and reports functions, methods and classes that are candidates "
                   "for one shared abstraction. Each pair has a verdict: what blocks a plain merge.",
        "entry": {
            "id": "duplicated-logic",
            "type": "abstraction-candidates",
            "severity": "warning",
            "threshold": 0.8,
            "min_tokens": 40,
            "verdicts": ["equivalent", "guard-extension", "parameterizable"],
        },
    },
    {
        "type": "implementation-locks",
        "group": "source",
        "title": "A locked body may not change",
        "summary": "Fails when the body of a `@locked` class or function changes. Accept a change with `cdec check --automatic-exceptions locks --force`.",
        "entry": {
            "id": "frozen-implementations",
            "type": "implementation-locks",
            "severity": "error",
        },
    },
    {
        "type": "forbidden-effects",
        "group": "behaviour",
        "title": "A layer must not do I/O",
        "summary": "Fails when a selected function reads or writes a resource, emits a message, "
                   "or reads a clock or randomness, directly or through any callee.",
        "entry": {
            "id": "domain-is-pure",
            "type": "forbidden-effects",
            "severity": "error",
            "in": ["myapp.domain.**"],
            "effects": ["R", "W", "E", "N"],
            "message": "Domain code must not touch I/O, queues, clocks or randomness.\n",
        },
    },
    {
        "type": "effect-signature-lock",
        "group": "behaviour",
        "title": "Freeze what a function does, not how",
        "summary": "Records the lanes a function touches and the kind of each effect; "
                   "refactors pass, a new write, emit or clock read fails. Changes are "
                   "accepted with `--automatic-exceptions effects --force`.",
        "entry": {
            "id": "checkout-behaviour",
            "type": "effect-signature-lock",
            "severity": "error",
            "targets": ["myapp.checkout.Checkout.place"],
        },
    },
    {
        "type": "spine-lock",
        "group": "behaviour",
        "title": "Freeze the order of a main loop or a handler",
        "summary": "Every function tagged `@spine(locked=True)` keeps its recorded spine: "
                   "a step added, removed or moved, or a step's effects changed, fails. "
                   "Record with `--automatic-exceptions spines`; accept a change with "
                   "`--automatic-exceptions spines --target <function> --force`.",
        "entry": {
            "id": "locked-spines",
            "type": "spine-lock",
            "severity": "error",
        },
    },
    {
        "type": "writers-only",
        "group": "behaviour",
        "title": "Only the owner writes this state",
        "summary": "Names the functions or classes allowed to write a lane; any other "
                   "direct writer anywhere in the codebase fails.",
        "entry": {
            "id": "orders-single-writer",
            "type": "writers-only",
            "severity": "error",
            "lane": "myapp.orders.OrderBook.orders",
            "allow": ["myapp.orders.OrderBook"],
        },
    },
    {
        "type": "no-retained-escape",
        "group": "behaviour",
        "title": "Don't keep handles you were lent",
        "summary": "A handle of the listed types must not outlive the call that received "
                   "it: no storing it in a field, a queue or another thread.",
        "entry": {
            "id": "planner-not-retained",
            "type": "no-retained-escape",
            "severity": "error",
            "of": ["myapp.game.Planner"],
            "escape": ["retained", "published"],
        },
    },
    {
        "type": "forbidden-interactions",
        "group": "behaviour",
        "title": "The UI reads the domain, never writes it",
        "summary": "Fails on an edge of the listed kinds between two groups of components, "
                   "whether the write is direct or through a handle it was given.",
        "entry": {
            "id": "ui-reads-domain-only",
            "type": "forbidden-interactions",
            "severity": "error",
            "from": ["myapp.ui.**"],
            "to": ["myapp.domain.**"],
            "kinds": ["W", "M"],
        },
    },
    {
        "type": "max-writers",
        "group": "behaviour",
        "title": "Few writers per piece of state",
        "summary": "A lane may be written by at most this many components.",
        "entry": {
            "id": "state-has-few-writers",
            "type": "max-writers",
            "severity": "warning",
            "lane": "myapp.**",
            "max": 2,
        },
    },
    {
        "type": "context-boundaries",
        "group": "behaviour",
        "title": "No unguarded writes across threads",
        "summary": "Fails when a component in one execution context (`contexts:`) writes "
                   "state owned by another and nothing guards the lane.",
        "entry": {
            "id": "no-unguarded-cross-context-writes",
            "type": "context-boundaries",
            "severity": "error",
            "forbid_overlays": ["unguarded_write"],
        },
    },
    {
        "type": "forbidden-hazards",
        "group": "behaviour",
        "title": "No stale reads across awaits",
        "summary": "Fails when a function's execution spine shows a listed hazard: a value "
                   "held across a suspension while others can write it, a lost update, "
                   "a dual write, a retained handle.",
        "entry": {
            "id": "no-stale-reads",
            "type": "forbidden-hazards",
            "severity": "error",
            "in": ["myapp.**"],
            "hazards": ["held_value", "exposure"],
        },
    },
    {
        "type": "trace-agreement",
        "group": "behaviour",
        "title": "What runs is what the analysis predicts",
        "summary": "Fails when an OpenTelemetry trace (OTLP/JSON in `.cdec/traces/`) shows an "
                   "effect the static analysis does not predict, or a span in analysed code "
                   "that no step accounts for: a rule in `.cdec/effects.yaml` is missing or "
                   "wrong.",
        "entry": {
            "id": "traces-agree",
            "type": "trace-agreement",
            "severity": "error",
            "traces": [".cdec/traces"],
        },
    },
    {
        "type": "require-guard",
        "group": "behaviour",
        "title": "Writes happen inside a transaction",
        "summary": "Every write to the lane must sit inside a guard of it (a lock, a "
                   "transaction), optionally of a given kind and strength.",
        "entry": {
            "id": "db-writes-in-transaction",
            "type": "require-guard",
            "severity": "error",
            "lane": "db",
            "guard": "transaction",
        },
    },
    {
        "type": "max-spine-steps",
        "group": "behaviour",
        "title": "Keep handlers readable",
        "summary": "A function's execution spine has at most this many steps.",
        "entry": {
            "id": "short-handlers",
            "type": "max-spine-steps",
            "severity": "warning",
            "in": ["myapp.handlers.**"],
            "max": 20,
        },
    },
]


def starters() -> list[dict[str, Any]]:
    """The gallery, with the facts that come from the rule classes."""
    out = []
    for starter in _STARTERS:
        cls = get_rule_class(starter["type"])
        assert cls is not None, starter["type"]
        out.append(
            {
                **starter,
                "needs_reference": cls.default_scope == "diff"
                or starter["type"] == "reference-architecture",
            }
        )
    return out
