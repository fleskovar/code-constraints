# Constraint tags

A tag puts a design constraint on the declaration of a class or a method. `cdec` records
each tag in the model, shows it as a badge on the diagram, and includes it in the diff.

## The eight tags

| Tag id | Goes on | Meaning | What enforces it |
| --- | --- | --- | --- |
| `layer` | class | The class is in the named architectural layer. | The `layer-dependencies` rule |
| `sealed` | class | No class extends this class. | The `tag-conformance` rule |
| `immutable` | class | No method assigns to a field after construction. | The `tag-conformance` rule |
| `stateless` | class | The class keeps no state between calls. `mode`: `strict` (no attributes), `constants` (constants only), `init` (fields set only during construction). `deep=True` also checks the field types. | The `tag-conformance` rule, or `stateless-classes` for classes chosen by glob |
| `factory` | class, method | Only this class constructs the types in `creates`. | The `tag-conformance` rule |
| `no-instantiation` | class, method | The body constructs no object, except the types in `allow`. | The `tag-conformance` rule |
| `no-side-effects` | method | The method writes, mutates and emits nothing, directly or through a callee. | The `tag-conformance` rule with `analysis: effects` (Python and C#). In other languages, or without that option, nothing examines the body; `frozen-rules` protects the tag. |
| `locked` | class, method, function | The implementation is frozen. | The `implementation-locks` rule |

A tag enforces nothing until its rule is in `.cdec/rules.yaml`. Add a `frozen-rules` rule
too, or a developer can delete the tag to make a check pass.

## Traits in `.cdec/rules.yaml`

Every tag can also be given in `.cdec/rules.yaml`, by glob, without changing the code:

```yaml
traits:
  - classes: ["app.domain.*"]          # or methods: ["app.Pricer.price"]
    ignore: ["app.domain.Legacy"]
    immutable: true
    stateless: {mode: init}
```

A trait from the file is the same trait as the tag: the same rules check it, and the diagrams
draw it with a `⚙` mark (`⚙+` when the code and the file both declare it). A
`stateless-classes` rule and the `targets` of `implementation-locks` give traits too.

When the code and the file declare one trait with different options, `cdec check` reports a
`T-` conflict. It cannot be accepted as an exception, and cdec does not choose. Do not pick a
side yourself: tell the user what each side says, and ask whether to change the tag in the
code, change the entry in `.cdec/rules.yaml`, or delete one of them.

## The watched function: `spine`

`spine` marks a function the team follows from one version to the next: the main loop of a
game, the handler of a request. It is a behavioural tag, for Python, C# and TypeScript.

| Option | Meaning | What enforces it |
| --- | --- | --- |
| `name` | The title of its diagram. | — |
| `allow` | Lane globs. An effect on a lane outside them fails. | `tag-conformance` |
| `forbid` | Hazard kinds (`exposure`, `dual_write`, …). The spine showing one fails. | `tag-conformance` |
| `locked` | The shape of the spine (its steps, in order, with their effects) is frozen. | The `spine-lock` rule |

The function gets a UML sequence (Python and C#), comes first on the Behaviour page of
`cdec ui` and in `cdec spines`, and every snapshot records its spine.
`cdec spines --against rev:main` shows how each watched function changed.

The other behaviour tags (`pure`, `effects`, `context`, `multiplicity`, `owns`,
`invariant`) are in the file `behaviour-rules.md`.

## How to write each tag

| Tag id | Python | C# | Julia |
| --- | --- | --- | --- |
| `layer` | `@layer("domain")` | `[Layer("domain")]` | `@layer "domain"` |
| `sealed` | `@sealed` | `[Sealed]` | `@sealed` |
| `immutable` | `@immutable` | `[Immutable]` | `@immutable` |
| `stateless` | `@stateless(mode="init", deep=True)` | `[Stateless(Mode = "init", Deep = true)]` | `@stateless mode="init" deep=true` |
| `factory` | `@factory(creates=["Receipt"])` | `[Factory(Creates = new[] { "Receipt" })]` | `@factory creates=["Receipt"]` |
| `no-instantiation` | `@no_instantiation(allow=["AuditEntry"])` | `[NoInstantiation(Allow = new[] { "AuditEntry" })]` | `@no_instantiation allow=["AuditEntry"]` |
| `no-side-effects` | `@no_side_effects` | `[NoSideEffects]` | `@no_side_effects` |
| `locked` | `@locked(reason="...", owner="...")` | `[Locked(Reason = "...", Owner = "...")]` | `@locked reason="..."` |

| Tag id | Lua | Odin |
| --- | --- | --- |
| `layer` | `---@cdec layer("domain")` | `//@cdec layer("domain")` |
| `sealed` | `---@cdec sealed` | `//@cdec sealed` |
| `immutable` | `---@cdec immutable` | `//@cdec immutable` |
| `stateless` | `---@cdec stateless(mode = "init")` | `//@cdec stateless(mode = "init")` |
| `factory` | `---@cdec factory(creates = {"Receipt"})` | `//@cdec factory(creates = ["Receipt"])` |
| `no-instantiation` | `---@cdec no_instantiation(allow = {"AuditEntry"})` | `//@cdec no_instantiation(allow = ["AuditEntry"])` |
| `no-side-effects` | `---@cdec no_side_effects` | `//@cdec no_side_effects` |
| `locked` | `---@cdec locked(reason = "...")` | `//@cdec locked(reason = "...")` |

| Tag id | Python | C# | TypeScript |
| --- | --- | --- | --- |
| `spine` | `@spine(name="Game loop", allow=["self"], locked=True)` | `[Spine(Name = "Game loop", Allow = new[] { "self" }, Locked = true)]` | `@spine({ name: "Game loop", allow: ["self"], locked: true })`; on a free function, `//@cdec spine(name = "Boot")` on the line above |
| `stateless` | see above | see above | `@stateless({ mode: "init" })` |

TypeScript has decorators for the members of a class, from the `cdec-rules.ts` shim, and
`//@cdec` comments for free functions. Only the behavioural tags (`pure`, `effects`,
`spine`, `owns`, `invariant`) and `stateless` are checked there. Svelte has no tags. Use rules in
`.cdec/rules.yaml` for it.

## The shim

In Python, C# and Julia, a tag is a decorator, an attribute or a macro that does nothing
at run time. It comes from a shim file. Copy the shim into the project:

```bash
cdec update-assets --no-agents     # for Python, writes cdec_rules.py
```

The command reads the language of each codebase from its `rules.yaml`. Before `cdec init`, give it
`--lang <language>`.

| Language | Shim file | The import that makes the tags valid |
| --- | --- | --- |
| Python | `cdec_rules.py` | `from cdec_rules import layer, sealed, immutable, stateless, factory, no_instantiation, no_side_effects, locked` |
| C# | `CodeConstraintsRules.cs` | `using CodeConstraints.Rules;` |
| Julia | `CdecRules.jl` | `using CdecRules` |
| Lua | `cdec_rules.lua` | None. The `@cdec` prefix in the comment is the namespace. |
| Odin | `cdec_rules.odin` | None. The `@cdec` prefix in the comment is the namespace. |
| TypeScript | `cdec-rules.ts` | `import { spine } from "./cdec-rules";` (any path that ends in `cdec-rules`) |

**`cdec` recognises a tag only when the shim is in scope.** A file that has `@sealed` and
no import from `cdec_rules` has no tag. If a tag does not show in the diagram, examine the
import first.

## Traps for each language

- **Julia.** The arguments are separated by spaces. `@layer "domain"` is correct.
  `@layer("domain")` is a syntax error.
- **Lua and Odin.** The comment must be on the line directly above the declaration. An
  empty line between them removes the tag.
- **Lua.** A list argument uses braces: `{"Receipt"}`. Odin and Julia use brackets.
- **Python.** `tag-conformance` has no type resolution. A call to a project class or to a
  capitalised name counts as a construction. `Decimal("1.00")` and `Path(p)` thus count.
  Put such types in `allow=[...]`.

How `tag-conformance` finds a construction:

| Language | Method | Result |
| --- | --- | --- |
| C#, Odin | The grammar marks a construction. | Exact. `allow` is rarely necessary. |
| Python | A call to a capitalised name or to a project class. | False positives are possible. Use `allow`. |
| Julia | A call to a type that the parse found. | No false positive. A type from outside the parse is missed. |
| Lua | `T.new(...)` and `setmetatable(t, T)`. | An unusual constructor convention is missed. |

In Lua, Odin and Julia, a type can always construct itself.

## Each tag in detail

The examples are in Python. The other languages use the same meaning.

### `layer`

Declares the layer of a class. The `layer-dependencies` rule reads it. The argument is the
layer name.

```python
@layer("domain")
class Order: ...
```

A dot in the name makes a sub-layer. `@layer("domain.billing")` puts the class in
`domain.billing`, and so also in `domain`. Read "Split a layer into sub-layers" in
`./shape.md` before you add one.

To see the layers in the class diagram, open the **Visibility** card. Set **Groups** to
**Layers** and **Draw as** to **Node** or **Area**. In **Area** mode, a sub-layer is a frame
inside the frame of its layer.

### `sealed`

Fails when a class of the project extends the tagged class. The match is by short name.

```python
@sealed
class Receipt: ...

class DiscountedReceipt(Receipt): ...      # fails

class AnnotatedReceipt:                    # passes: it holds a Receipt
    def __init__(self, receipt: Receipt, note: str) -> None: ...
```

### `immutable`

Fails when a method that is not the constructor assigns to a field of the class.

```python
@immutable
class Receipt:
    def __init__(self, total: float) -> None:
        self.total = total                               # passes: the constructor

    def with_discount(self, pct: float) -> "Receipt":
        return Receipt(self.total * (1 - pct))           # passes: a new object

    def apply_discount(self, pct: float) -> None:
        self.total *= (1 - pct)                          # fails
```

### `stateless`

Fails when the class holds state that its `mode` forbids. Put it on services, strategies,
policies and handlers, where one call must not leave data behind for the next.

| `mode` | The class may hold |
| --- | --- |
| `strict` (the default) | Nothing: no instance field, no class-level value. |
| `constants` | Constants only: UPPER_CASE or `Final` in Python, `const` or `static readonly` in C#. |
| `init` | Constants, and instance fields that only the constructor sets. |

In every mode, a write to a field after construction fails, and so does an in-place change
(`self.items.append(x)`) and a cache (`cached_property`, `lru_cache`, `Lazy<T>`).
`deep=True` also fails a field whose type can change: a list, a dict, a class that is not
itself `stateless`. `allow` names the types that deep mode trusts.

```python
@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate                                 # passes: the constructor

    def price(self, amount: float) -> float:
        return amount * self.rate                        # passes: a read

    def set_rate(self, rate: float) -> None:
        self.rate = rate                                 # fails
```

### `factory`

Fails when a type in `creates` is constructed outside the class that has the tag. The
argument `creates` is a list of short type names. If the tag is on a method, the class of
that method is the factory.

```python
@factory(creates=["Receipt"])
class ReceiptFactory:
    def for_cart(self, cart: Cart) -> Receipt:
        return Receipt(cart.total())                     # passes: this is the factory

class CheckoutService:
    def quick_receipt(self, cart: Cart) -> Receipt:
        return Receipt(cart.total())                     # fails
```

### `no-instantiation`

Fails when the tagged class or method constructs an object whose type is not in `allow`.
With no `allow`, the body constructs nothing. A tag on a method replaces the tag of its
class for that method.

```python
@no_instantiation(allow=["AuditEntry"])
class CheckoutService:
    def __init__(self, receipts: ReceiptFactory) -> None:
        self.receipts = receipts                         # injected

    def checkout(self, cart: Cart) -> Receipt:
        self.audit(AuditEntry("checkout"))               # passes: in allow
        return self.receipts.for_cart(cart)              # passes: delegated

    def quick(self, cart: Cart) -> Receipt:
        return Receipt(cart.total())                     # fails
```

### `no-side-effects`

Declares that a method changes nothing outside itself: no write, no mutation of state it
did not create, no emit. Reads and clock reads are allowed (`@pure` forbids those too).
In Python and C#, `tag-conformance` with `analysis: effects` checks the body and every
callee it reaches; a call the analysis cannot resolve does not fail it. Elsewhere the tag
is documentation that `frozen-rules` protects.

```yaml
rules:
  - id: tags-must-be-honoured
    type: tag-conformance
    analysis: effects
```

```python
class PriceCalculator:
    @no_side_effects
    def subtotal(self, cart: Cart) -> float: ...
```

### `locked`

Declares that an implementation is frozen. `reason` says why. `owner` says who approves a
change. The `implementation-locks` rule compares the syntax tree with a recorded digest.

```python
class Receipt:
    @locked(reason="the receipt wording is contractual; finance approved it")
    def formatted(self) -> str:
        return f"{self.lines} line(s) - total {self.total:.2f}"
```

After you add the tag, a person approves `cdec check --automatic-exceptions locks`, which
records the digest. A later change to the body fails the gate. The deletion of the tag
also fails the gate, because the recorded digest stays.

### `spine`

Watches a function, and with `locked=True` freezes what it does in which order. The
`spine-lock` rule compares the steps of its execution spine with the ones recorded in the
`spine_locks:` section of `rules.yaml`. Moving code passes; a new call, a reordered step or
a new hazard fails.

```python
from cdec_rules import spine

class Game:
    @spine(name="Game loop", allow=["self", "game.World.*"], forbid=["exposure"], locked=True)
    def tick(self, dt: float) -> None:
        self.input.poll()
        self.world.step(dt)
```

```yaml
rules:
  - id: locked-spines
    type: spine-lock
    severity: error
```

After you add the tag, a person approves `cdec check --automatic-exceptions spines`, which
records the steps. A change of the loop then fails the gate until a lead accepts it with
`cdec check -A spines --force --target game.Game.tick`. The ledger is a readable list of
steps, so the review of the change is the diff of those lines.
