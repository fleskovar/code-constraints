# The JSON model format

A model file is one JSON object. `cdec parse`, `cdec convert`, `cdec propose` and
`cdec reference set` all read and write this format. A field that you omit gets its
default value.

## Project (the top level)

| Field | Type | Meaning |
| --- | --- | --- |
| `source_language` | string | `python`, `csharp`, `typescript`, `svelte`, `odin`, `lua` or `julia`. |
| `packages` | list of package | The top-level packages. |
| `associations` | list of association | Explicit associations. Most models leave this list empty. |
| `activities`, `sequences` | list | Activity and sequence diagrams. Keep what `cdec parse` wrote. Add a sequence to plan the order of calls of a loop or a handler (see [Sequence](#sequence)). |
| `root_path` | string | The source folder of the parse. Keep what `cdec parse` wrote. |

## Sequence

A sequence is a UML sequence diagram. `cdec parse` writes one for each region tagged
`<uml-sequence>` and for each function tagged `@spine` (C# `[Spine]`) or by a `spine`
entry of `traits:` in `rules.yaml`, named after the `name` of the tag. Sequences match on `name` in a diff, so a planned sequence with the
name of a `@spine` tag is compared with the code: `cdec propose` shows the planned calls
that the code does not make yet in green, and the calls that the plan removes in red.

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The name. Use the `name` of the `@spine` tag of the function. |
| `lifelines` | list | `{"name": "world", "represents": "game.World"}`: a participant and its class. |
| `messages` | list | `{"sender": "game", "receiver": "world", "label": "step(dt)"}`, in order. `"is_return": true` for a return. `"guard": "dt > 0"` for a call in a branch. |
| `fragments` | list | Optional: `{"kind": "loop", "label": "each entity", "start_row": 1, "end_row": 3}`, over message rows. `kind` is `alt`, `opt` or `loop`. See [Frames](#frames). |

```json
{
  "name": "Game loop",
  "lifelines": [
    {"name": "game", "represents": "game.Game"},
    {"name": "world", "represents": "game.World"},
    {"name": "renderer", "represents": "game.Renderer"}
  ],
  "messages": [
    {"sender": "game", "receiver": "world", "label": "step(dt)"},
    {"sender": "game", "receiver": "renderer", "label": "draw(world)"}
  ]
}
```

### Frames

A frame (`fragments`) covers the messages `start_row` to `end_row`, both included. The first
message has row 0, and a return message is a row too.

`cdec parse` writes a frame for each loop and each `if`:

| Code | Frame | Label |
| --- | --- | --- |
| `while` (and `do` in C#) | `loop` | The header, for example `while queue.ready()`. The calls of the condition are in the frame, because they run on each pass. The same is true of the condition and the update of a C# `for`. |
| `for`, `async for` (and `foreach` in C#) | `loop` | The header, for example `for step in job.steps()`. The call that gives the collection is before the frame, because it runs one time. |
| `if` | `opt`, or `alt` with an `else` | The condition. The messages in it also have the condition as their `guard`. |

A message in a loop has no `guard`. `with`, `try`, `using` and `lock` have no frame, but a loop in
one of them has its frame. A frame with no message does not exist.

List an inner frame before the frame that holds it. This is the plan of a worker:

```json
"messages": [
  {"sender": "worker", "receiver": "queue", "label": "ready()"},
  {"sender": "worker", "receiver": "queue", "label": "take()"},
  {"sender": "worker", "receiver": "log", "label": "warn()", "guard": "job.late"}
],
"fragments": [
  {"kind": "opt", "label": "job.late", "start_row": 2, "end_row": 2},
  {"kind": "loop", "label": "while queue.ready()", "start_row": 0, "end_row": 2}
]
```

To compare a plan with the code, use the same labels and rows as the parser, return messages
included. If the function exists, start from what `cdec parse` wrote.

## Package

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The last segment, for example `billing`. |
| `qualified_name` | string | The full name with dots, for example `orders.billing`. |
| `classes` | list of class | The classes of the package. |
| `sub_packages` | list of package | The nested packages. |
| `description` | string | Optional text. |

A package name is a module name in Python, a namespace segment in C#, and a folder in
TypeScript and Svelte. Use no spaces and no hyphens.

## Class

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The short name, for example `Invoice`. |
| `qualified_name` | string | The package name, a dot, and the short name: `billing.Invoice`. |
| `kind` | string | `class`, `interface`, `abstract`, `enum`, `struct`, `record` or `static`. The default is `class`. |
| `bases` | list of string | The base classes. Each one draws an inheritance edge. Write each name as the source writes it. |
| `attributes` | list of attribute | The fields and properties. |
| `operations` | list of operation | The methods. |
| `rules` | list of rule tag | The constraint tags on the class. |
| `dependencies` | list of string | Classes that the method bodies use. `cdec parse` fills this list. |
| `modifiers` | list of string | Declaration modifiers as source text: `sealed` in C#, `metaclass=ABCMeta` in Python. `cdec parse` fills this list. |
| `description` | string | Why the class exists. Write it for each new class. |

The class is matched with the code by `qualified_name`. A different qualified name is a
removed class and an added class. Copy the names from `cdec parse`. In Python the package is
the folder, not the module: `circus/state.py` gives `circus.Avatar`, not `circus.state.Avatar`.
The names start at the source folder. With `source: [src, tools/src]`, the file
`tools/src/panels/main.py` gives the package `panels`, not `tools.src.panels`.

The parser keeps a base name as source text. `class EmailNotifier(Notification)` gives
`"bases": ["Notification"]`, not `notifications.Notification`. Use the same form for a new
class, or the reference gate reports that the bases changed.

## Attribute

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The name. |
| `type` | string | The type as source text, for example `float` or `list[Invoice]`. |
| `visibility` | string | `public`, `protected`, `private` or `package`. The default is `public`. |
| `is_static`, `is_readonly` | boolean | The default is `false`. |
| `default` | string | The default value as source text. |
| `description` | string | Optional text. |

A `type` that names a class of the model draws an association edge. The viewer removes
collection wrappers first, so `list[Invoice]`, `List<Invoice>` and `Invoice[]` all point
to `Invoice`.

## Operation

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The method name. |
| `parameters` | list of `{ "name", "type", "default" }` | Do not list `self` or `this`. |
| `return_type` | string | The return type as source text. |
| `visibility` | string | `public`, `protected`, `private` or `package`. The default is `public`. |
| `is_static`, `is_abstract` | boolean | The default is `false`. |
| `rules` | list of rule tag | The constraint tags on the method. |
| `description` | string | Optional text. |

Members are matched with the code by signature. The signature of an attribute is
`name:type`. The signature of an operation is `name(p:T,q:U):return_type`. Write the types
exactly as the parser writes them, or the diff shows a removed member and an added member.

## Rule tag

```json
{ "name": "sealed" }
{ "name": "layer", "args": ["'domain'"] }
{ "name": "layer", "args": ["'domain.billing'"] }
{ "name": "factory", "kwargs": { "creates": "['Receipt']" } }
{ "name": "no-instantiation", "kwargs": { "allow": "['AuditEntry']" } }
{ "name": "locked", "kwargs": { "reason": "'the wording is contractual'" } }
```

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The catalogue id: `layer`, `sealed`, `immutable`, `factory`, `no-instantiation`, `no-side-effects` or `locked`. |
| `args` | list of string | The positional arguments, as source text. |
| `kwargs` | object of string | The keyword arguments, as source text. |

The id uses hyphens (`no-instantiation`), not the Python spelling (`no_instantiation`).

**The arguments are source text, and the comparison is exact.** The `frozen-rules` rule
compares the tag in the reference with the tag in the code, character by character. A
string argument keeps its quotes. To get the exact form, tag one class in the code, run
`cdec parse`, and copy what the parser wrote. For Python, the parser writes single quotes:
`'domain'` and `['Receipt']`.

The meaning of each tag, and the element that each tag can go on, is in the
`cdec-guardrails` skill.

## Association

Most associations come from attribute types, and you do not write them. Use an explicit
entry only for a relation that no attribute shows.

| Field | Type | Meaning |
| --- | --- | --- |
| `source`, `target` | string | The qualified names of the two classes. |
| `name` | string | Optional label. |
| `source_multiplicity`, `target_multiplicity` | string | Optional, for example `1` or `0..*`. |
| `source_role`, `target_role` | string | Optional role names. |

## Fields that you do not write

`cdec parse` also writes `status`, `location` and `layout`. Do not edit them, and do not
add them to a new element. `status` is the output of a diff. `location` is the place of
the element in the source. `layout` is for the canvas.

## Naming rules

- Class names use PascalCase.
- Members use the convention of the language: snake_case in Python, camelCase or
  PascalCase in C#, camelCase in TypeScript.
- Qualified names use a dot as the separator.
- In Svelte, one `.svelte` file is one component class. Its name is the file name.
- In Odin and Julia, a procedure belongs to the type of its first parameter. In Lua, a
  method belongs to its table.
- In Odin, Lua and Julia, a function with no receiver goes in a `static` class with the
  name of the file.
