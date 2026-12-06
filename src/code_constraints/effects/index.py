"""Canonical lanes and the effect index (spec 13.1).

Frame lanes (`self`, `param:receipt`) are only meaningful inside one function.
Rules, the component view and the owner-state view need global names, so every
effect is canonicalised:

* state lanes become `Type.field` — the class whose field actually changes.
  `self.cart.items.append(x)` in `Order` changes the `items` field of a `Cart`,
  so the lane is `shop.Cart.items` (with `shop.Order.cart.items` as the
  fallback when `cart`'s type is unknown);
* module state becomes `module.name`;
* resources and queues keep their rule name (`db`, `kafka`);
* `N` effects land on `ambient`.

A lane whose root type is unknown canonicalises to `?.<field>`, which no class
glob matches, so an unresolved receiver is never mistaken for a known one.

The **effect index** is the inverse map: for each canonical lane, every
function that reads, writes, mutates or emits to it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from code_constraints.effects.model import EffectKey, EffectSummary, Evidence
from code_constraints.effects.resolve import UNKNOWN, TypeEnv, TypeInfo


def root_type(env: TypeEnv, text: str) -> TypeInfo:
    if not text:
        return UNKNOWN
    if text in env.classes:
        return TypeInfo(text=text, qn=text)
    return env.type_info(text)


def canonical_lane(env: TypeEnv, key: EffectKey) -> str:
    lane = key.lane
    state = lane in ("self", "obj") or lane.startswith(("param:", "static:"))
    if not state:
        if lane.startswith("global:"):
            return lane[len("global:"):]
        return lane
    owner = key.owner
    if not owner and lane.startswith("static:"):
        owner = lane[len("static:"):]
    cur = root_type(env, owner)
    segments = [s for s in key.target.split(".") if s] if key.target else []
    best: tuple[str, str] | None = None
    rest: list[str] = []
    for raw in segments:
        seg = raw.split("[", 1)[0]
        if not seg:
            # `[]` on the root: an element of a container parameter.
            cur = TypeInfo(qn=cur.element) if cur.element else UNKNOWN
            continue
        if not cur.qn:
            # The type chain broke: the object that changes is not known. Keep
            # the path below the last known field, so `Order.cart.items` still
            # matches `Order.*` but never reads as a field of `Order` itself.
            rest.append(seg)
            continue
        best = (cur.qn, seg)
        info = env.attribute_type(cur.qn, seg)
        if raw.endswith("]"):
            cur = TypeInfo(qn=info.element or info.qn) if (info.element or info.qn) else UNKNOWN
        else:
            cur = info
    if best is not None:
        return ".".join([best[0], best[1], *rest])
    if not segments:
        return cur.qn or lane
    first = next((s.split("[", 1)[0] for s in segments if s.split("[", 1)[0]), "")
    return f"?.{first}" if first else (cur.qn or lane)


def field_of(canonical: str) -> str:
    return canonical.rsplit(".", 1)[-1]


@dataclass(frozen=True)
class Access:
    function: str
    kind: str
    lane: str  # canonical
    key: EffectKey
    evidence: Evidence


@dataclass
class EffectIndex:
    """canonical lane -> who touches it."""

    by_lane: dict[str, list[Access]] = field(default_factory=dict)

    def add(self, access: Access) -> None:
        self.by_lane.setdefault(access.lane, []).append(access)

    def writers(self, lane_glob_match: str, *, direct_only: bool = True) -> list[Access]:
        return [
            a for a in self.by_lane.get(lane_glob_match, [])
            if a.kind in ("W", "M", "E") and (not direct_only or not a.evidence.via)
        ]

    def lanes(self) -> list[str]:
        return sorted(self.by_lane)


def build_index(env: TypeEnv, summaries: dict[str, EffectSummary]) -> EffectIndex:
    idx = EffectIndex()
    for qn in sorted(summaries):
        for key, ev in summaries[qn].effects.items():
            idx.add(Access(qn, key.kind, canonical_lane(env, key), key, ev))
    return idx
