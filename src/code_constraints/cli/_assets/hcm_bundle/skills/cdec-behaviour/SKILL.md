---
description: The behaviour model of code-constraints and its diagrams. Tells what each diagram shows (the execution spine of a function, the component view, the solution architecture, the UML sequence of a watched function), the commands that draw and query them, how to read their steps, lanes, effects, hazards and overlays, how to keep diagrams in shared views and compare them with a commit, a snapshot or an older view, and how to remove the unknowns. Use when you need to know what code does at run time, who writes some state, which functions to watch, or how a function or a subsystem changed. Python, C# and TypeScript.
---

# The behaviour model and its diagrams

The class diagram shows what the code *mentions*. The behaviour model shows what the code
*does*: which state, resources and messages each function touches, in which order, and
which hazards that order makes possible. `cdec` infers it from the source of Python, C#
and TypeScript. It needs no compiler, no run and no instrumentation.

Use the behaviour diagrams to understand code, to plan a change, to check that a refactor
keeps the behaviour, and to show a reviewer how the code changed.

The reference files of this skill:

- `./reading.md` — how to read each diagram: the steps, the lanes, the effect kinds, the
  windows, each hazard and each overlay, and what each one asks you to do.
- `./review-targets.md` — which parts of a codebase are worth a diagram, how to find
  them, and which diagram answers which question.

The skills that use these diagrams for a kind of work:

| Work | Skill |
| --- | --- |
| Understand an existing codebase, or one subsystem of it | `cdec-codebase-tour` |
| Simplify existing code, or plan a refactor that must keep the behaviour | `cdec-simplify` |
| Design the behaviour of a new codebase or a new feature before the code | `cdec-behaviour-first` |
| Review a change and tell the team how the code evolved | `cdec-change-review` |
| Turn a behaviour decision into a rule or a tag | `cdec-guardrails`, file `behaviour-rules.md` |

## The four diagrams

| Diagram | It shows | Draw it | Read it for |
| --- | --- | --- | --- |
| **Execution spine** | One function as a column of steps in program order (calls, awaits, yields, loops, guards, writes), the lanes it touches, the windows in which it waits, its effect signature and its hazards. | `cdec esd <function>` | What one function does, in which order. Where it waits. What can go wrong between a read and a write. |
| **Component view** | The classes, fields and resources of a scope, and who reads, writes, mutates, emits on, calls, creates and holds whom. Grouped by execution context. | `cdec components --scope <scope>` | Who changes some state. Which parts know each other at run time. Writes that cross a thread or a context. |
| **Solution architecture** | Services, apps and jobs, the stores, topics and external systems, and the relations between them, derived from the code and the deployment files. | `cdec architecture` | What talks to what across processes. Which relations nobody declared. Who owns a table or a topic. |
| **UML sequence of a watched function** | A function tagged `@spine` (C# `[Spine]`) as a UML sequence diagram, in the class model. Python and C#. | `cdec ui`, page **Diagrams** | The same loop in the notation of the class model: each `while`, `for`, `do` and `foreach` is a `loop` frame, each `if` an `opt` or `alt` frame. It takes part in `cdec diff` and in proposals. |

`cdec ui` draws the first three on the **Diagrams** page, with pan, zoom and details on
click. Each diagram there links to the others: a call in a spine opens the spine of its
callee, an edge of the component view lists the functions behind it, a class opens on the
class diagram.

## The commands

All of them read the source. Only `cdec architecture --derive` and `--pin` write.
`SOURCE` and `--lang` default to `.cdec/rules.yaml`, with all its source folders. In a project
with several codebases, add `--codebase <name>`: a diagram shows one codebase. `cdec
architecture` is the exception. It reads the full repository, and `--codebase` only selects the
`architecture.yaml`.

| Command | What it gives |
| --- | --- |
| `cdec esd <function>` | The spine as text. `--format svg -o x.svg` draws it. `--format json` gives the full document. An unknown name lists near matches. |
| `cdec effects of <function>` | The effect signature, with the chain of calls behind each effect. `--direct` keeps only its own effects. |
| `cdec effects who-writes <lane glob>` | Each function that writes, mutates or emits on a lane, at the direct site. |
| `cdec effects who-holds <type glob>` | Each function that keeps a handle of a type beyond the call. |
| `cdec effects unresolved` | The calls the analysis could not resolve, most frequent first. Each one is a `?`. |
| `cdec components --scope <scope>` | The component view as text, or `--format svg`. |
| `cdec architecture` | The solution architecture and its findings. `--format svg` draws it. |
| `cdec spines` | The watched functions (`@spine`), with their constraints. |
| `cdec explain <key>` | The evidence behind one finding of `cdec check`. `--diagram` adds the spine. |
| `cdec traces` | Where OpenTelemetry traces disagree with the analysis. |

Scopes of the component view:

| Scope | Draws |
| --- | --- |
| `all` | Everything. Too large for most projects: start smaller. |
| `subsystem:<namespace>` | The classes of a namespace or package, and what they touch. |
| `context:<name>` | One execution context of `contexts:` in `rules.yaml`, or of `@context` tags. |
| `lane:<glob>` | Who touches some state, for example `lane:db` or `lane:Game.SceneManager._entities`. |
| `neighbourhood:<function>[:depth]` | What one function reaches, `depth` calls away (default 1). |
| `component:<A,B>[:depth]` | Some classes or lanes and their neighbours, `depth` edges away (default 1). |

The MCP server gives the same answers: `cdec_esd`, `cdec_effects_of`, `cdec_who_writes`,
`cdec_interactions`, `cdec_architecture`, `cdec_explain`, `cdec_traces`.

### Names of functions

A function is named by its qualified name: `package.Class.method` in Python and C#,
`dir.Class.method` in TypeScript, `module.function` for a free function. A name that does
not exist gives a list of near matches. Use that list. Do not guess.

## Compare a diagram with an older version

Each diagram command takes `--against <version>`:

| Version | Is |
| --- | --- |
| `rev:<git ref>` | The code at a commit, a branch or a tag: `rev:main`, `rev:HEAD~5`, `rev:v1.2`. |
| `snapshot:<id>` | The diagrams that a snapshot recorded. Each snapshot records the watched spines. |
| `view:<name>` | The snapshot that a shared view of `.cdec/views/` names. |
| a `.json` file | A document that `--format json` wrote before. |

```bash
cdec esd shop.Checkout.place --against rev:main          # one function
cdec components --scope subsystem:shop.orders --against rev:main
cdec spines --against rev:main --fail-on-change           # every watched function
```

The text lists the steps added (`+`), removed (`-`) and changed (`~`, with the effects that
came or went), then the lanes and the hazards. Line numbers are not part of the
comparison: moved code is not a change.

## Keep diagrams in a shared view

A shared view is a file of `.cdec/views/`. It names classes of the class diagram and
behaviour diagrams. It keeps no copy of a diagram: each diagram names the snapshot of the
moment when it was saved. The snapshot has the diagram, the commit and the time. Commit
the view and `.cdec/snapshots/`. Then each later reader can compare the same diagrams with
that snapshot. A snapshot that a view names cannot be deleted.

In `cdec ui`, on the **Diagrams** page:

1. Open a diagram from the tree on the left. From the class diagram, right-click a method for *Execution spine* or
   *Components around it*. Right-click a class for *Component diagram*, *Solution
   architecture* or *Spines of its methods*.
2. Use **Save to view** to add it to a new view or to one that exists.
3. The diagram shows alone. Use **Compare with…** to see the changes since the snapshot of a view, another snapshot, a commit
   or any git revision. Added steps and edges are green, changed amber, removed red.
   **Show the older version** draws the old one.
4. Open the diagrams of a view under **Saved behaviour** in the tree. To compare one with its snapshot,
   use **Compare with…** and choose the view. **Record all again** takes a snapshot of the code of now, and the view names it. Ask before you do this: it moves the
   baseline that the team compares with.

## Watch the functions that matter

Tag the functions that the design hangs on with `spine`. The `cdec-guardrails` skill, file
`tags.md`, gives the spelling in each language.

```python
@spine(name="Checkout", allow=["db", "topic:orders.*", "self"], forbid=["exposure", "dual_write"])
def place(self, order: Order) -> None: ...
```

A watched function is listed first on the Diagrams page and by `cdec spines`, every
snapshot records its spine, and `cdec spines --against` compares all of them in one
command. `allow` and `forbid` are checked by `tag-conformance`. `locked=True` with a
`spine-lock` rule freezes its steps.

## Remove the unknowns

A call that the analysis cannot resolve is `?`. An unknown is never treated as pure, so a
spine with many `?` hides what the function does. Before you trust a diagram:

1. Run `cdec effects unresolved`. The most frequent calls come first.
2. For each library call, add a rule to `.cdec/effects.yaml`:

   ```yaml
   python:
     mylib.cache.Cache.get: {effects: [R], lane: cache}
     mylib.text.slug: {pure: true}
   ```

3. In TypeScript, annotate a local that holds the result of a library call, or add a
   `returns:` rule. The walker sees only declared types.
4. Run the command again. Report the unknowns that stay.

`.cdec/effects.yaml` also says what the code cannot say: `resources:` (who else writes a
lane, and its isolation level) and `multiplicity:` (how many copies of a function run at
once). The hazards depend on both. Ask the team for these facts. Do not guess them.

## Limits to tell the reader

- The analysis is static. A spine shows what *can* happen. Traces (`--traces`) show what
  *did* happen. A hazard is a question to check, not a proof of a bug.
- Loops are drawn once. They are not unrolled.
- Callbacks (`.then`, event handlers, timers) are deferred code. They are not in the
  spine of the function that registers them.
- A UML sequence is drawn for watched functions of Python and C# only. TypeScript gets the
  spine.
- Julia, Lua, Odin and Svelte have no behaviour model.

## Do not do these things

- Do not report a hazard as a bug before you read the steps it names.
- Do not call a function pure because its spine shows no effect. Look for `?` first.
- Do not guess `resources:` or `multiplicity:`. A wrong `guarantee` hides lost updates.
- Do not run **Record all again**, `cdec check -A effects` or `cdec check -A spines`
  without approval. They move the baseline.
