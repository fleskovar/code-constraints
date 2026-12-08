# Stateless classes: the `@stateless` tag and the `stateless-classes` rule

## Intent

Some classes must not carry state from one call to the next: a service, a strategy, a
policy, a handler. When such a class keeps a field that changes, one call can leave data
behind that changes the result of the next call. These bugs are hard to find.

`cdec` must let a team mark these classes and fail the gate when one of them holds state.
The team can also want customized objects: the constructor sets the initial conditions,
and after that nothing changes. These objects are configured, but they still have no state
that changes over time.

The requirement can be written in two places:

- **On the class**, as a tag (`@stateless`). The requirement stays next to the code it
  controls.
- **In `.cdec/rules.yaml`**, as a rule that selects classes by glob (`stateless-classes`).
  The requirement is outside the code. Only a reviewed change to `.cdec/` can change it, so
  nobody can remove it by accident.

## Goals

- Three modes, from strict to lenient:
  - `strict`: the class declares no attributes. This includes class-level attributes,
    instance attributes and attributes inherited from a project base class.
  - `constants`: the class declares constants only. It has no instance state and no
    class-level value that can change.
  - `init`: the constructor sets the fields. After construction, nothing changes them.
- Two depths for `constants` and `init`:
  - **shallow**: check only the fields of the class itself.
  - **deep**: also check that each object the class holds is itself free of state that
    changes.
- One checker. The tag and the `rules.yaml` rule both call it.
- The languages that have tags: Python, C#, TypeScript, Julia, Lua and Odin.
- Findings, exceptions, `ignore` and `frozen-rules` work as for the other tags and rules.

## Non-goals

- Svelte. It has no tag syntax, and `TAGGED_LANGUAGES` does not list it. The
  `stateless-classes` rule skips Svelte with `RuleSkipped`, as `tag-conformance` does.
- Module-level state, such as globals and module singletons. This change covers classes
  only.
- Free functions. The tag targets classes only.
- Proof at run time. The analysis is static. In each language it is as heuristic as the
  existing `@immutable` check, or as precise as the effects analysis.

## Anti-goals

These results make the feature a failure, even when it works technically:

- A class passes `deep`, but it holds an object with state that changes. When the checker
  cannot prove a type is safe, it fails. It does not pass the type silently.
- The tag and the rule report different results for the same class and mode. This is the
  reason they share one checker.
- An exception that was granted changes its key when the user switches between
  `analysis: heuristic` and `analysis: effects`.

## Approaches considered

- **A. One tag with options**: `@stateless(mode=…, deep=…, allow=[…])`. **Chosen.** It adds
  one name to the shim of each language. It follows the pattern of `@spine(allow=, forbid=)`
  and `@effects(reads=, …)`. A wrong option value needs validation.
- **B. One tag for each mode**: `@stateless`, `@constants_only`, `@init_only`, and a deep
  variant of each. Rejected. It adds up to six names to each shim, and the checks repeat
  each other.
- **C. A `rules.yaml` rule only**, which selects classes by glob. **Also chosen, in
  addition to A.** The reason is in the user's words: "this would allow us to define the
  rules outside of the code and make sure it doesn't get changed accidentally." It can also
  cover a whole package with no change to the code.

A and C share one checker.

## Design

### The tag

| Language | Syntax |
|---|---|
| Python | `@stateless`, `@stateless(mode="init", deep=True, allow=["Clock"])` |
| C# | `[Stateless]`, `[Stateless(Mode = "init", Deep = true, Allow = new[] { "Clock" })]` |
| TypeScript | `@stateless`, `@stateless({ mode: "init", deep: true, allow: ["Clock"] })`. Use the same argument form as the other parameterized TS tags. |
| Julia | `@stateless`, `@stateless(mode="init", deep=true, allow=["Clock"])` |
| Lua | `---@cdec stateless`, `---@cdec stateless(mode="init", deep=true)` |
| Odin | `//@cdec stateless`, `//@cdec stateless(mode="init", deep=true)` |

- A new `RuleSpec` in `core/rules.py`: `id="stateless"`, `python_name="stateless"`,
  `csharp_name="Stateless"`, `targets={"class"}`, `params=("mode", "deep", "allow")`,
  `enforcement="implementation"`.
- `mode` takes `"strict"` (the default), `"constants"` or `"init"`.
- `deep` defaults to false. It has no effect in `strict` mode, because a strict class holds
  nothing.
- `allow` lists type names that deep mode accepts without proof. It works like `allow` on
  `@no_instantiation`.
- Each shim in `shims/` gets the new no-op entry. The docs list it everywhere `@immutable`
  is listed.

**Option names (my call).** Earlier messages showed `allow="init"` and `trust=[…]`. In this
design, `mode` selects the flavor and `allow` is the list of types to trust. This matches
`allow` on the other tags, where it is always the escape-hatch list.

### The `rules.yaml` rule

```yaml
- id: services-are-stateless
  type: stateless-classes
  classes: ["app.services.*", "app.policies.*"]   # globs on the qualified name, required
  mode: init                                      # strict | constants | init, default strict
  deep: true                                      # default false
  allow: ["Clock", "Logger"]                      # trusted types for deep mode
  ignore: ["app.services.LegacyCache"]            # the standard ignore option
```

- It reads the source as `tag-conformance` does (`ctx.source`, `ctx.language`).
- Its violations are keyed under the rule entry, as the other configured rules are (`V-`).
  The tag reports under `F-`.
- It checks every class that matches, not only new ones: `default_scope = "snapshot"`.
  **My call:** a requirement for a class is about its current shape, not about the diff.
  `scope: diff` stays available, as on other rules.
- A glob that matches no class is not an error. The rule just reports nothing for it.
  **My call:** a new class in a covered package is protected from day one, and the glob
  does not need to match today.
- Validation of the options fails at load time with a `ValueError`, as in
  `NewClassConstraints._validate_options`.

**When the tag and the rule both cover a class (my call).** Each one reports its own
findings, under its own key. The rule is the guarantee outside the code. If the tag is
looser or missing, the rule still holds. No merging and no "the stricter one wins" logic.

### The shared checker

Create a new module, `code_constraints/enforce/stateless.py`:

```python
@dataclass(frozen=True)
class StatelessSpec:
    mode: Literal["strict", "constants", "init"]
    deep: bool
    allow: frozenset[str]

def check(root, language, project, targets: dict[str, StatelessSpec], *, analysis) -> list[Finding]
```

- The tag path builds `targets` from the class tags. The `stateless-classes` rule builds it
  from its globs. The checker returns `Finding(rule="stateless", …)` in both cases. The rule
  adapter turns the findings into `Violation`s, as `tag-conformance` does.
- The checker has two parts:
  1. **The structural part works on the parsed `Project` and is the same for every
     language.** It reads the declared attributes (`Class.attributes`) of the class and of
     each project base class up the inheritance chain. This is like the cross-file
     `sealed` check in `enforce/engine.py`.
  2. **The body part is different for each language.** Each language's `conformance.py`
     gets a function that finds the writes the model does not show. It reuses the walkers
     that `@immutable` already has.

### What each mode allows

| | strict | constants | init |
|---|---|---|---|
| Instance attributes | no | no | yes, set during construction only |
| Class-level / static attributes | no | constants only | constants only |
| Writes to a field outside construction | no | no | no |
| In-place change of a field (`self.items.append`) | — | no (on a constant) | no |
| Inherited from a project base class | the same limits apply | the same | the same |

**A constant in each language:**

- **Python:** a name in the class body that is UPPER_CASE, or that is annotated `Final` or
  `ClassVar[Final[...]]`. A write through `self.X`, `cls.X` or `<Class>.X` anywhere is a
  finding.
- **C#:** a `const` field, a `static readonly` field, or a static property with a getter
  only (`{ get; }`). An instance property or field counts as instance state.
- **TypeScript:** a `static readonly` field.
- **Lua:** an UPPER_CASE field that is set either in the class table constructor or by a
  top-level `Class.NAME = …` statement in the file that declares the class. A write to it
  anywhere else is a finding.
- **Julia and Odin:** these languages have no constants scoped to a type. So `constants`
  works the same as `strict`, and the docs say so.

**These do not count as state (my call):** the class housekeeping the language needs:

- Python: dunder names in the class body (`__slots__`, `__doc__`, `__match_args__`,
  `__hash__`, …);
- methods, properties with no backing field, and nested types.

**These count as state in every mode (my call):** caches that fill up between calls. They
carry data from one call to the next, which is the bug this feature exists to prevent:

- Python: `functools.cached_property` and `@functools.cache`/`@lru_cache` on a method;
- C#: a `Lazy<T>` field, which is already a field;
- the equivalents in other languages, where the parser can see them.

`detail` is `cache:<member>`.

**Base classes outside the project (my call).** These are third-party and standard-library
bases. Their fields are not visible, so they are not checked. The docs state this.

**Construction in each language:** reuse what `@immutable` already treats as the
constructor:

- Python: `__init__`, and also `__new__` and `__post_init__`. **My call:** dataclasses use
  `__post_init__`.
- C#: constructors.
- TypeScript: `constructor`.
- Lua: `new`, `create` or `init`.
- Julia: the struct constructors.
- Odin: the existing receiver rule.

A base-class constructor counts as construction for its subclass.

**Writes and in-place changes outside construction (body part):**

- **Shallow, heuristic analysis.** Flag these, in each language's syntax:
  - an assignment, augmented assignment or delete whose target is rooted at the receiver:
    `self.x`, `self.x[k]`, `self.x.y`;
  - a call to a known mutating method on a receiver field. Each language has its own list:
    - Python: `append`, `extend`, `insert`, `pop`, `remove`, `clear`, `update`, `add`,
      `discard`, `setdefault`, `popitem`, `sort`, `reverse`;
    - C#: `Add`, `AddRange`, `Insert`, `Remove`, `RemoveAt`, `Clear`, `Push`, `Pop`,
      `Enqueue`, `Dequeue`, `TryAdd`, `Sort`, `Reverse`;
    - TypeScript: `push`, `pop`, `shift`, `unshift`, `splice`, `sort`, `reverse`, `fill`,
      `set`, `delete`, `clear`, `add`;
    - Julia: `push!`, `pop!`, `append!`, `insert!`, `delete!`, `empty!`, `setindex!`, and
      any `f!(self.x, …)`;
    - Lua: `table.insert`, `table.remove`, and `self.x[k] = …`;
    - Odin: `append`, `delete`, `clear`, `pop`, `inject_at`, `ordered_remove`,
      `unordered_remove` with `&recv.x`.
- **Shallow, `analysis: effects`** (Python, C#, TypeScript). The `M` effects on the class's
  fields, from the class itself or from any other class, replace the heuristic. This uses
  the same logic as `effects/conformance.py::_immutable`, so the two share one helper.
- **TypeScript with the heuristic analysis.** TypeScript has no heuristic body walker. So:
  - in `init` mode, every instance field must be `readonly`, which the compiler enforces;
  - in-place changes are caught only with `analysis: effects`.

  The docs state this limit.
- **Julia.** A non-`mutable` struct passes the "no writes" check by definition. The
  in-place check still applies.

### Deep mode

Deep mode checks each field that is allowed: each instance field in `init` mode, and each
constant in `constants` mode. The declared type of the field must be one of these:

1. a built-in immutable value type of the language:
   - Python: `int`, `float`, `complex`, `bool`, `str`, `bytes`, `None`, `Decimal`,
     `Fraction`, `datetime.date/time/datetime/timedelta`, `UUID`, `Path`, `range`,
     `frozenset[T]`, and `tuple[T, ...]` when its element types are safe too;
   - C#: the primitives, `string`, `decimal`, `DateTime`, `DateTimeOffset`, `TimeSpan`,
     `Guid`, `readonly struct`, `record` whose members are all `init`/get-only,
     `ImmutableArray<T>`/`ImmutableList<T>`/… when T is safe;
   - TypeScript: `number`, `string`, `boolean`, `bigint`, `symbol`, `null`, `undefined`,
     `ReadonlyArray<T>`/`readonly T[]` when T is safe, and string literal unions;
   - Julia: an `isbits` primitive, `String`, `Symbol`, or a non-mutable struct whose fields
     are safe;
   - Odin: the primitives, `string`, and enums;
2. an enum of the project;
3. a project class that is `@stateless` in `strict` mode, or `@stateless` with `deep=True`,
   or a class covered by a `stateless-classes` rule with those settings. It is accepted on
   the strength of its own check. Deep mode does not repeat that check;
4. a name in `allow`.

Anything else is a finding:

- a project class that is not tagged;
- a shallow `@stateless`, or an `@immutable` class;
- `list`, `dict` or `set`;
- a third-party type;
- an unknown type.

**The case of a field with no type (my call).** When the field has no declared or
annotated type, the finding says the type "cannot be proven stateless". Examples are a
Python attribute with no annotation and no annotated constructor parameter, and every
field in Lua. **Why:** the anti-goal above. In Lua, deep mode is therefore usable only with
`allow`, and the docs state this.

**`@immutable` does not count as deep (my call).** Its default check allows in-place
changes, so it does not promise depth. A team that trusts a particular `@immutable` class
adds it to `allow`.

**Where the type comes from in Python.** In this order:

1. the annotation on the attribute (in the class body or on `self.x: T = …`);
2. the annotation of the constructor parameter that is assigned directly
   (`self.x = x` where `x: T`).

### Finding keys (`detail`)

| Case | `detail` |
|---|---|
| A declared attribute that the mode forbids | `attr:<name>` |
| An attribute inherited from a project base class | `attr:<Base>.<name>` |
| A write or in-place change outside construction | `<func>.<field>`, the same format as `@immutable`, so the key does not change between the heuristic and effects analyses |
| Deep mode cannot prove a field's type | `deep:<field>-><Type or ?>` |
| An option value that is not valid on the tag | `option:<name>` |

A finding message names the mode. Example: `'Pricing' is @stateless(mode="constants") but
declares instance attribute 'rate'.`

### Where it hooks in

- `enforce/engine.py::_enforce_heuristic` calls `stateless.check` for the classes that are
  tagged `@stateless`. With `analysis: effects`, the in-place part uses the effects model
  instead.
- `"stateless"` is added to `DELEGATED` in `effects/conformance.py`.
- The new `lint/rules/stateless_classes.py` is registered as `stateless-classes`.
- `lint/starters.py` and the `rules.yaml` scaffold comments in `cli/scaffold.py` list the
  new rule and tag.
- `tag-conformance`'s `rules:` filter accepts `"stateless"`.
- `frozen-rules` covers the new tag with no change, because it reads `Class.rules`.

### Tests

- Case folders under `tests/cases/enforce/stateless/<lang>/<mode>/`, in the same format as
  the `immutable` cases (inputs, outputs, and a README that says why each element is there).
  For each mode in each tagged language:
  - one silent class;
  - one violation of each kind.
- Deep mode cases in Python and C#. In the other languages, one deep case each.
- For Python, C# and TypeScript, a case with `analysis: effects` that catches a write from
  another class.
- A `tests/cases/lint/stateless-classes/` case for the `rules.yaml` rule:
  - glob matching;
  - `ignore`;
  - a class covered by both the rule and a looser tag, where both findings are reported
    under different keys.
- A unit test of option validation for the tag and the rule.
- Docs: a new section in `RULES_CATALOGUE.md` for each of the tag and the rule, with a row
  in the coverage table. Updates to `USER_MANUAL.md`, `TUTORIAL.md` if it lists the tags,
  and the shim docstrings.

## Left to the builder

- The parsing details of each language, such as how each `rules_extract` exposes the
  keyword values of `mode` and `deep`.
- Whether the structural part reads `Class.attributes` alone, or also re-reads the
  source:
  - Python records only the attributes set in `__init__` and in the class body. The body
    part covers the rest;
  - Lua records fields from the constructor.
- The exact lists of mutating method names. The lists above are a starting point.
- How the deep check resolves a type name to a project class. Reuse the existing
  resolution of the effects engine where it is available, and otherwise the short name
  that the `sealed` check uses.
