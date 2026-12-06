"""Data types of the behavioural model (spec sections 4, 7, 13.1, 18.6).

Two layers live here.

**Facts** are what a language walker reads off one function body, with no
knowledge of any other function: the state it mutates, the library calls it
makes, the owned calls it makes (with the receiver and the arguments expressed
in the function's own frame), what it constructs, and where a reference to its
owner or a parameter leaves the frame. A walker never decides what a call to
owned code does; it records the call site and lets the fixed point decide.

**Summaries** are the result of that fixed point: the direct and transitive
effects of every function, expressed in the function's own frame so that a
caller can remap them through its receiver and arguments (spec 13.1), plus the
parameters each function retains.

Frame lanes. An effect names the thing it touches with a *frame lane*:

    self              the owner instance (Python `self`, C# `this`)
    param:<name>      a parameter of the function
    obj               some other object reached through a call or a local;
                      identified only by its type (`owner`)
    global:<qn>       module state (`orders.billing._cache`)
    static:<ClassQN>  static fields of a class
    <resource>        a resource or queue named by a library rule (`db`, `kafka`)
    ambient           the source of an `N` effect (clock, randomness, env)

`canonical lanes` (see `index.py`) turn these into the global names rules
match against: `orders.Receipt.items`, `db`, `orders.billing._cache`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EffectKind = Literal["R", "W", "M", "E", "N", "?"]
#: The definite kinds, in the order the badges are drawn (spec 4).
EFFECT_KINDS: tuple[str, ...] = ("R", "W", "M", "E", "N")
ALL_KINDS: tuple[str, ...] = (*EFFECT_KINDS, "?")

#: Paths into a lane are cut to this depth so the effect lattice stays finite
#: and the fixed point terminates on recursive code (spec 4.1, 13.1).
DEFAULT_DEPTH = 3

STATE_ROOTS = ("self", "param", "obj", "global", "static")

EscapeKind = Literal["argument", "retained", "returned", "captured", "published"]


def lane_root(lane: str) -> str:
    """`param:order` -> `param`; `self` -> `self`; `db` -> `db`."""
    return lane.split(":", 1)[0]


def is_state_lane(lane: str) -> bool:
    return lane_root(lane) in STATE_ROOTS


def cut_path(path: str, depth: int = DEFAULT_DEPTH) -> str:
    if not path:
        return ""
    parts = path.split(".")
    return ".".join(parts[:depth])


def join_path(prefix: str, rest: str) -> str:
    if not prefix:
        return rest
    if not rest:
        return prefix
    return f"{prefix}.{rest}"


# ---------------------------------------------------------------- references


@dataclass(frozen=True)
class Ref:
    """An abstract location in a function's frame: a root plus an attribute path.

    `type` is the type of the *root* object, as a project class qualified name
    when it resolves to one, else the source text of the type ("" when nothing
    is known). `fresh` marks an object created in this frame: mutating it is
    local computation, not a side effect.
    """

    root: str  # "self" | "param:<n>" | "obj" | "global:<qn>" | "static:<qn>" | "fresh" | "none"
    path: str = ""
    type: str = ""
    resolution: int = 0

    @property
    def is_fresh(self) -> bool:
        return self.root == "fresh"

    @property
    def is_trackable(self) -> bool:
        """True when changing this location is a side effect worth recording."""
        return self.root not in ("fresh", "none")

    def child(self, attr: str) -> Ref:
        return Ref(self.root, join_path(self.path, attr), self.type, self.resolution)


NONE_REF = Ref("none")
FRESH_REF = Ref("fresh")


# ---------------------------------------------------------------- facts


@dataclass(frozen=True)
class Loc:
    file: str
    line: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file


@dataclass(frozen=True)
class DirectEffect:
    """An effect the function has by itself, at one source location."""

    kind: str
    lane: str
    target: str = ""
    owner: str = ""  # type of the lane's root object (state lanes)
    resolution: int = 0
    loc: Loc | None = None
    text: str = ""  # the source construct, for messages


@dataclass
class CallSite:
    """A call whose effects come from another function's summary."""

    line: int
    text: str
    #: Owned functions the call may dispatch to (more than one under CHA).
    targets: list[str] = field(default_factory=list)
    receiver: Ref = NONE_REF
    #: Arguments in the caller's frame, by position and by keyword.
    args: list[Ref] = field(default_factory=list)
    kwargs: dict[str, Ref] = field(default_factory=dict)
    #: Set when the call constructs an object: its type.
    constructs: str = ""
    #: True when some possible target lies outside the project (an interface
    #: with implementations elsewhere): the caller also gets a `?` effect.
    open_world: bool = False
    resolution: int = 0
    #: Bound local the result went to, for ESD labels.
    bind: str = ""


@dataclass(frozen=True)
class Construction:
    """`Order(...)`, `new Order()`, `cls()` — resolved where possible."""

    type_name: str  # short name, the detail format conformance has always used
    type_qn: str  # project class qualified name, or "" for external types
    line: int
    resolved: bool  # True when the type is known rather than guessed by capitalisation


@dataclass(frozen=True)
class EscapeFact:
    """A reference to the owner (or a parameter) leaving the frame (spec 18.3)."""

    kind: str  # EscapeKind
    what: str  # "self", "self.commands", "param:planner"
    holder: str = ""  # who keeps it: "self.last_planner", "obj", a callee, a queue
    line: int = 0
    text: str = ""


@dataclass(frozen=True)
class StateRead:
    lane: str
    target: str
    owner: str
    line: int


@dataclass
class FunctionFacts:
    """Everything a walker extracts from one function, before summaries."""

    qn: str
    name: str
    owner: str  # class qualified name, or "" for a module function
    file: str
    line: int
    language: str
    params: list[tuple[str, str]] = field(default_factory=list)  # (name, type)
    returns_type: str = ""
    is_static: bool = False
    is_constructor: bool = False
    flavor: str = "sync"  # sync | async | generator | async_generator
    tags: dict[str, dict[str, str]] = field(default_factory=dict)  # tag id -> kwargs
    tag_args: dict[str, list[str]] = field(default_factory=dict)
    direct: list[DirectEffect] = field(default_factory=list)
    calls: list[CallSite] = field(default_factory=list)
    constructions: list[Construction] = field(default_factory=list)
    escapes: list[EscapeFact] = field(default_factory=list)
    reads: list[StateRead] = field(default_factory=list)
    #: Return values, as refs in this frame (aliasing for the caller).
    returns: list[Ref] = field(default_factory=list)
    #: Parameters this function stores outside its frame (directly).
    retains: set[str] = field(default_factory=set)
    #: For each call site index, the parameter names passed straight through
    #: (`param -> callee param`), used for transitive retention.
    passes: list[tuple[int, str, str]] = field(default_factory=list)

    @property
    def param_names(self) -> list[str]:
        return [p for p, _ in self.params]


# ---------------------------------------------------------------- summaries


@dataclass(frozen=True)
class EffectKey:
    kind: str
    lane: str
    target: str = ""
    owner: str = ""


@dataclass(frozen=True)
class Evidence:
    """Where an effect comes from: the chain of calls down to the direct site."""

    function: str  # the function whose body holds the direct effect
    loc: Loc | None
    text: str
    via: tuple[str, ...] = ()  # call chain from the summarised function to `function`
    resolution: int = 0

    def chain(self) -> str:
        hops = " -> ".join(self.via)
        where = f" ({self.loc})" if self.loc else ""
        return f"{hops} -> {self.text}{where}" if hops else f"{self.text}{where}"


@dataclass
class EffectSummary:
    qn: str
    facts: FunctionFacts
    effects: dict[EffectKey, Evidence] = field(default_factory=dict)
    #: Parameters (and "self") retained, directly or through a callee, with
    #: the escape that retains them.
    retained: dict[str, EscapeFact] = field(default_factory=dict)

    def direct_keys(self) -> set[EffectKey]:
        return {k for k, ev in self.effects.items() if not ev.via}

    def kinds(self) -> set[str]:
        return {k.kind for k in self.effects}


@dataclass
class Unresolved:
    """A call left `?`, kept so the web app and `cdec effects` can list the
    most frequent ones as missing library rules (coverage debt)."""

    function: str
    text: str
    line: int
