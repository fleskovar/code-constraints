"""Rule registry. Importing this package side-effect-registers every rule."""

from __future__ import annotations

from collections.abc import Callable

from code_constraints.lint.rules.base import Rule

_REGISTRY: dict[str, type[Rule]] = {}


def register(type_name: str) -> Callable[[type[Rule]], type[Rule]]:
    def decorator(cls: type[Rule]) -> type[Rule]:
        cls.type_name = type_name
        _REGISTRY[type_name] = cls
        return cls

    return decorator


def get_rule_class(type_name: str) -> type[Rule] | None:
    return _REGISTRY.get(type_name)


def known_rule_types() -> list[str]:
    return sorted(_REGISTRY.keys())


# Side-effect imports — every rule module must be imported here so its
# @register decorator runs.
from code_constraints.lint.rules import (  # noqa: F401
    # The adapter of the abstraction engine: it reads the function bodies.
    abstraction_candidates,
    # The solution architecture view (R- keys, like the reference gate).
    architecture_rule,
    cyclic_package_dependencies,
    dangling_classes,
    # The effects engine (`E-` keys): rules over what the code does.
    effect_signature_lock,
    forbidden_effects,
    forbidden_package_references,
    forbidden_references,
    frozen_members,
    frozen_rules,
    hazard_rules,
    implementation_locks,
    interaction_rules,
    layer_dependencies,
    max_class_fanout,
    new_class_constraints,
    no_new_classes,
    no_removed_classes,
    owner_rules,
    reference_architecture,
    # Watched spines: `@spine(locked=True)` freezes a spine's shape.
    spine_lock,
    # `rules.yaml` side of `@stateless`: classes matched by glob hold no state.
    stateless_classes,
    subclass_naming,
    # Adapters for the three decoupled engines that used to be separate
    # commands. They import their engine lazily and translate its results into
    # `Violation`s, so the engines stay independent packages while the user sees
    # one file of rules and one `cdec check`.
    tag_conformance,
    # Traces laid over the behaviour model (spec 14): observed vs possible.
    trace_rules,
)
