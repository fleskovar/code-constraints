# Abstraction candidates

`cdec` finds functions, methods and classes that are candidates for one shared
abstraction. It parses the code and does not run it. It reads every language that `cdec`
parses: Python, C#, TypeScript, Svelte, Odin, Lua and Julia.

The engine is `code_constraints.abstraction`. The Odin port (`cdec-odin/src/abstraction`)
gives the same result, byte for byte. Both ports read one file of grammar profiles,
`src/code_constraints/abstraction/profiles.json`.

## Use it

Two front ends use the engine:

- **`cdec abstractions`** writes a report. It is read-only and does not gate.
- **The `abstraction-candidates` rule** puts the same pairs into `cdec check`. Each pair
  is one issue with a stable key. Accept a pair with `cdec exceptions allow KEY`, or accept
  all pairs of today with `cdec check -A rules`. Then the gate fails only on new pairs.

```bash
cdec abstractions                              # the source tree of .cdec/rules.yaml
cdec abstractions src --lang python            # an explicit tree
cdec abstractions --threshold 0.9 --min-tokens 60
cdec abstractions --verdict equivalent --verdict guard-extension --kind method
cdec abstractions --format json
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--threshold` | 0.8 | The minimum verdict score, from 0 to 1. |
| `--min-tokens` | 40 | Ignore units with fewer AST tokens (stubs, accessors). |
| `--kind` | all | Report only `function`, `method` or `class` pairs. Use it more than once for more kinds. |
| `--verdict` | all | Report only these verdicts. Use it more than once for more verdicts. |
| `--format` | `text` | `text` or `json`. |

```yaml
# .cdec/rules.yaml
rules:
  - id: duplicated-logic
    type: abstraction-candidates
    severity: warning
    threshold: 0.8          # the minimum verdict score
    min_tokens: 40          # smaller units are not compared
    verdicts: [equivalent, guard-extension, parameterizable]
    units: [function, method]   # optional: function | method | class
    ignore: ["tests.**"]    # a pair is ignored when either name matches
```

The placeholders for `message:` are `{a}`, `{b}`, `{verdict}`, `{score}`, `{reason}`,
`{notes}` and `{hint}`.

The key of an issue is `V-` plus a hash of the two qualified names, in sorted order. A
change of the verdict, the score, the notes or the rule `id` does not change the key. An
exception thus says "these two units stay apart", and it stays valid while the two units
exist.

## Read the output

```text
1.000  guard-extension  same-signature    guards.py:7 function guards.total_price
                                          guards.py:15 function guards.checked_total_price
       - b only: if not (items): return 0.0 (line 17)
       hint: Keep the guard where it is needed, and call one shared function after it.
```

| Part | Meaning |
| --- | --- |
| `1.000` | The verdict score: the part of the behavior that the two units have in common. |
| `guard-extension` | The verdict: what blocks a plain merge. |
| `same-signature` | The reason why blocking compared the two units. |
| The two lines | The first unit (`a`) and the second unit (`b`). |
| `- ...` | One note for each difference. `a only` and `b only` name an output that has no counterpart. |
| `hint:` | A refactor suggestion for the verdict. |

| Verdict | Meaning |
| --- | --- |
| `equivalent` | Each output has an identical counterpart, and the constant values are the same. Only names differ. |
| `guard-extension` | The same, plus a guard on one side: a raise, or a return of a constant, under a condition. |
| `parameterizable` | Each output has a counterpart, but some differ: a constant, a name, an operator, a condition. |
| `effect-mismatch` | A side effect has no counterpart, or the effects run in a different order. Do not merge without a design decision. |
| `different` | A return, raise or yield has no counterpart. |
| `structural` | Two classes with the same shape. Classes get stage 1 only. |

A qualified name starts with the module path of the file (`orders/billing.py` gives
`orders.billing`), or with the namespace when the code declares one (C# `namespace`,
TypeScript `namespace`, Julia `module`). Nested functions add `.<locals>.`.

## How it works

The pipeline:

```text
source ─► 1. index ─► 2. normalize ─► 3. block ─► 4. prefilter ─► 5. behavior ─► pairs
          (tree-sitter) (token stream)  (signatures) (token bags)    (outputs, slices)
```

Stages 1, 2 and the output collection of stage 5 are in `frontend.py`. They read the
profile of the language. Stages 3 and 4, and the pairing and the verdict of stage 5, are in
`compare.py`. These parts see only token strings, so they are the same for each language.
A unit is compared only with units of the same language.

### 1. Index

The engine parses each file with tree-sitter. Each function, method and class becomes one
`Unit`. Nested functions and the methods of nested classes are units too. A unit that holds
a syntax error is skipped. The rest of the file is indexed.

| Part | Function or method | Class |
| --- | --- | --- |
| Signature key (`returns`, `params`) | The return type, and the sorted parameter types. A missing type is `?`. `self` and `cls` (Python), `*args` and `**kwargs` are not counted. The C# `ref`, `out`, `in` and `params` modifiers are part of the key. | `returns` is `class`. `params` is the sorted list of member names: the methods, or the fields of an Odin or Julia struct. |
| Token stream (`tokens`) | The normalized tree of the full definition. See stage 2. | The normalized tree of the full class. |

The signature key is text. `def f(items: list[float], flag: bool) -> float` gives
`returns = "float"` and `params = ("bool", "list[float]")`. The engine removes white space
and the prefix `typing.`. It does not resolve other aliases. Thus `Optional[int]` and
`int | None` are different keys.

### 2. Normalize

The normalizer turns a subtree into a token stream. The goal is that two bodies that
differ only in names and literal values give the same stream.

| What the source has | What the token stream has |
| --- | --- |
| Parameters and local variables | `v0`, `v1`, `v2`, ... in the order of first binding |
| Comprehension variables | The same, with the `for` targets first |
| Global names and builtins (`sum`, `csv`, `len`) | Unchanged |
| Member names (`.append`, `.items`) | Unchanged |
| Literals (`0.0`, `"active"`, `2`) | The node type (`float`, `string`, `integer`) |
| Comments, docstrings, decorators, attributes, modifiers | Removed |
| Types of parameters, locals and returns | Removed |
| The name of a function or a class | `_` |
| Punctuation | Removed |

A name is a local when the unit binds it: a parameter, a declaration, an assignment (in
Python and Julia), a loop variable, a `catch` or `as` name. Other names keep their
identity, because a call to `sum` and a call to `max` do different things.

### 3. Block

A comparison of each unit with each other unit is O(n²). Blocking uses the signature keys
to select a small set of pairs. A pair that blocking does not select is never scored.

The engine puts each unit into a bucket by its return type. Each class of the scanned code
becomes `T` in the bucket key, so `User` and `Order` share the bucket `T`. In each bucket,
it sorts the units by their number of tokens. It looks at a pair only when the smaller
unit has at least 43% of the tokens of the larger unit. Units with fewer than `min_tokens`
tokens go into no bucket.

The first rule that applies gives the reason:

| Reason | Rule |
| --- | --- |
| (none, skipped) | One unit is nested in the other in the same file. |
| `shared-members` | Two classes. 50% or more of their member names are the same (Jaccard index). |
| `untyped` | Neither function has a type. |
| `same-signature` | The same return type and the same parameter types (in any order). |
| `sub-signature` | The same return type, and the parameter types of one unit are a subset of those of the other (as a multiset). |
| `generic-signature` | One of the two rules above is true after each project class becomes `T`. |
| (none, skipped) | No rule applies. |

### 4. Prefilter

For each pair, the engine counts the tokens that the two streams have in common, without
their order: `bound = 2 × common / (len(A) + len(B))`. This is the `quick_ratio()` of
`difflib`, an upper bound of the order-aware token score. A pair continues when the bound
is 0.6 or more.

The limit 0.6 is lower than the report threshold, because a guard or an extra effect adds
tokens to one side only. The size window of stage 3 follows from the same formula: the bound
is below 0.6 when `small / large < 0.6 / 1.4 ≈ 0.43`.

The order-aware token score (`SequenceMatcher.ratio()`) is slow. The engine computes it
only for a pair that stage 5 reports, and the pair must also score 0.6 or more. The report
shows it as `token_score`. Classes do not go to stage 5: their score is the token score,
and their verdict is `structural`.

### 5. Compare the behavior

An *output* is something that a caller can observe. The engine walks the body of each
function and records four kinds of output:

| Kind | Source |
| --- | --- |
| `return` | Each `return`. If the end of the body can be reached, also an implicit return. In Julia, the last expression is the return value. |
| `raise` | Each `raise` / `throw`, and a call to `panic` (Odin) or `error` (Lua, Julia). |
| `yield` | Each `yield`. |
| `effect` | A side effect. See below. |

**Path conditions.** The engine keeps the conditions of the current path. In the body of
`if t`, the condition is `t`; in the `else` branch, `not t`. After an `if` whose body always
ends in a return or a raise, the rest of the block gets `not t`: this is how the engine
sees an early-exit guard. A loop, a `catch` and a `case` also add a condition. Each
condition has one canonical form: `x <= 0` and `not (x > 0)` give the same condition, and so
do `x is not None` and `not (x is None)`.

**Backward slice.** The slice of an output is the set of statements that the output
depends on. The engine starts with the names in the output and its conditions, adds each
statement that binds or changes one of these names, and repeats until nothing new is
added. A dead assignment is in no slice, so it does not change the comparison.

**Side effects.** These count as effects:

- A write to a member or an item of something that the function did not create:
  `self.x = 1`, `order["audited"] = True`, `item.billed = True`.
- A write to a name that is not a local: a field, a global, a `ref` / `out` parameter.
- A call statement on such a receiver: `items.sort()`, `print(x)`, `self.save()`.
- Entering a `with` / `using` resource: `with open(path) as f:`.

A local is *fresh* when each binding gives it a new object: a literal, a container, a
comprehension, a `new` expression, or a call to a builtin container such as `list()` or
`make()`. A write into a fresh local (`rows.append(x)`) is not an effect. It goes into the
slices of the outputs that use the local.

**Guards.** An output is a guard when it is a raise, or a return of a literal, a name or
an empty container, under at least one condition, with an empty slice. Examples:
`if x is None: return None`, `if not items: return []`.

**Pairing.** The key of an output is its slice tokens plus its condition tokens, without
the condition "the guard did not fire". The engine scores each pair of outputs of the same
kind with `SequenceMatcher.ratio()`, and pairs them greedily from the best score down. Two
outputs pair at 0.5 or more; two effects need 0.7.

**Verdict.** The first rule that applies wins:

| Verdict | Rule |
| --- | --- |
| `effect-mismatch` | An effect that is not a guard has no pair, or the paired effects run in a different order. |
| `different` | A return, raise or yield that is not a guard has no pair. |
| `parameterizable` | Each output has a pair, but at least one pair scores below 1. |
| `guard-extension` | Each output has a pair that scores 1, and one side has unpaired guards. |
| `equivalent` | Each output has a pair that scores 1. |

An `equivalent` pair whose literal values differ becomes `parameterizable`, with a note
such as `constant values differ: "active" vs "paid"`.

**Score.** `Σ over pairs (pair score × (len(key a) + len(key b))) / Σ len(key)` over all
outputs, without the unpaired guards. A function plus a guard scores 1.0. An unpaired effect
stays in the sum, so a large extra effect lowers the score. The score answers "how much of
the behavior do the two units share?". The verdict answers "what blocks a plain merge?".

## Worked example: a guard clause

```python
def f(x):
    return x + 1

def g(x):
    if x is not None:
        return x + 1
    return None
```

| Function | Output | Conditions | Guard |
| --- | --- | --- | --- |
| `f` | `return x + 1` | none | no |
| `g` | `return x + 1` | `not (x is None)` | no |
| `g` | `return None` | `x is None` | yes |

The condition of the first output of `g` is "the guard did not fire", so it is not in the
key. The two `return x + 1` outputs pair with a score of 1.0. The guard has no pair and does
not count. Result: `guard-extension`, score 1.0, note `b only: if x is None: return None`.
These functions are smaller than 40 tokens: use `--min-tokens 0` to see them.

## The profiles: one engine for each language

The engine knows no node type. `profiles.json` maps the node types of each tree-sitter
grammar to the roles of the method: a function, a class, a return, an `if`, a loop, an
assignment, a call. A selector names the child that holds a part, for example `"condition"`
(a field), `"@identifier"` (a child of a type) or `"<:="` (the named children before the
first `:=`). The `_doc` key of the file lists the selector steps.

To add a language, or to fix one:

1. Dump the tree of a sample: in `cdec-odin`, `bin\cdec-dev tree LANG FILE` prints the node types.
   The field names are in the `grammar.js` of the grammar.
2. Add or change the profile. Run `pytest tests/test_abstraction.py`.
3. Rebuild the Odin binary (`make odin`), and run `cdec-odin/tests/run_diff.py`. It compares
   the two ports on every demo and on `tests/fixtures/abstraction/`.

The profile file is the one source of truth. The Odin port loads it with `#load`, so a
profile change needs no Odin code. A new *role* needs code in both ports.

## Limits

- **One function at a time.** The engine does not look into the called functions. A call
  statement on a parameter, a global or `self` always counts as an effect.
- **No alias analysis.** After `y = x`, a write to `y` changes `x`. The engine sees
  `y = x` as a binding that is not a new object, so a write to `y` is an effect. It does not
  follow aliases through containers or attributes.
- **Flow-insensitive slices.** A slice has each binding of a name, also one that a later
  binding overwrites.
- **Only simple guards.** A guard that logs or computes before it returns is extra logic.
- **Blocking can hide true duplicates.** Two units with similar bodies but different return
  types are never compared.
- **The `untyped` bucket is large.** Python without annotations, Lua, and Julia without
  types: only the size window limits the comparisons. Short functions with a common pattern
  give many pairs. Raise `min_tokens` there.
- **Groups give many pairs.** Five similar classes give ten pairs. The report does not
  group them.
- **Classes get stage 1 only.** Two classes with the same methods in a different order get a
  lower score.
- **Types are compared as text.** See stage 1.

## Sources

- Komondoor and Horwitz, *Using Slicing to Identify Duplication in Source Code*, SAS 2001.
  Backward slices as the unit of comparison.
- Gabel, Jiang and Su, *Scalable Detection of Semantic Clones*, ICSE 2008.
- Person et al., *Differential Symbolic Execution*, FSE 2008. A function as a set of
  (path condition, effect) pairs. Stage 5 is a cheap, syntactic form of this model.
- Tsantalis, Mazinanian and Krishnan, *Assessing the Refactorability of Software Clones*,
  TSE 2015. Side effects and unmatched statements are the main blockers of a merge.
