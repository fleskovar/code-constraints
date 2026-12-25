# code-constraints (`cdec`)

**Architecture decisions that a machine checks.** `cdec` parses your code into a UML model,
shows it as an interactive diagram in the browser, and fails the build when the code breaks
a rule that the team agreed on. Junior developers, external contributors and coding agents
then work inside the agreed boundaries, not around them.

```bash
# Install
pip install code-constraints

# Add the agent files (skills, subagents, commands, context) to a project, or remove them.
# Run this in the root of the project. It needs apm: https://github.com/microsoft/apm
cdec apm install -t claude
cdec apm uninstall

# Update cdec, then the agent files of the project
pip install -U code-constraints          # standalone install: cdec update
cdec apm install

# Start the web app on the folder of your project
cdec ui

# Create the .cdec/ files, then run the gate: one command, one exit code
cdec init --lang python --source src
cdec check
```

`cdec apm install` takes the agent files from the installed `cdec`, not from the network.
Thus the files always match the version of `cdec`. See [Agent skills](#agent-skills).

It supports Python, C#, Odin, Lua, Julia, TypeScript and Svelte 5. It needs Python only:
there is no Graphviz, no Java and no other external program to install.

---

## Contents

- [Why cdec](#why-cdec)
- [How it works](#how-it-works)
- [Install](#install)
- [Quick start](#quick-start)
- [Put cdec in your workflow](#put-cdec-in-your-workflow)
- [Features](#features)
- [Supported languages](#supported-languages)
- [Command overview](#command-overview)
- [Documentation](#documentation)
- [Development](#development)

---

## Why cdec

An architecture is a set of decisions: which layer calls which, which class nobody
subclasses, which function nobody changes. Most teams keep these decisions in a wiki page or
in the heads of the seniors. A code review then has to catch each violation by eye. Reviews
miss structural drift, because a diff shows lines, not the shape of the design.

The problem grows with each new contributor, and it grows fast with coding agents. An agent
writes a lot of code that compiles and passes the tests, but it does not know your layers.

`cdec` turns the decisions into checks:

| You want to… | `cdec` gives you |
|---|---|
| See the architecture that the code really has | A class, package, activity and sequence diagram of the code, parsed live, on an interactive canvas. |
| Agree on a target before anybody writes code | A model of the target that you draw or edit as JSON, shown as a diff against the code. Green is still to build. |
| Stop the design from drifting | Rules in one YAML file: layers, forbidden dependencies, cycles, naming, fan-out, new or removed classes, a frozen reference. |
| Put a constraint on one class or one method | Tags in the code (`@sealed`, `@immutable`, `@stateless`, `@factory`, `@layer`, …) that the gate checks against the method bodies. |
| Put the same constraints on many classes, without touching the code | `traits:` in `.cdec/rules.yaml`: classes or methods by glob. The diagrams mark them with `⚙`. When the code and the file disagree, the check fails until you fix one side; cdec does not choose. |
| Freeze code that nobody may change | `@locked`: a digest of the syntax tree. Reformatting passes. A changed operator fails. |
| Adopt rules on a codebase that already breaks them | Accept today's violations once. After that, only new violations fail. |
| Make each exception a reviewed decision | Each issue has a stable key. An exception is a line in `.cdec/rules.yaml`, with a reason, in the pull request diff. |
| Keep a coding agent on the plan | A locked plan, plus a Claude Code Stop hook: the agent cannot end its turn while `cdec check` fails. |

The value is in three properties:

1. **One file, one command.** The team commits `.cdec/rules.yaml`. `cdec check` runs every
   rule and returns one exit code, so it fits any CI system, a pre-commit hook or an agent
   hook with no output parser.
2. **Every "yes" is on record.** An exception, a new lock digest and a new target model
   each change a file under `.cdec/`. A reviewer sees the decision in the diff, and
   CODEOWNERS can gate it.
3. **The same workflow for people and agents.** The CLI, the web app and the MCP server
   call the same library and print the same issue keys. A person and an agent can share
   one review loop.

---

## How it works

```
source code ──► parser ──► UML model (XMI 2.1) ──► JSON graph ──► canvas in the browser
                               │
                               ├──► diff against a baseline (reference, git ref, snapshot)
                               │
                               └──► cdec check ──► report + exit code
                                      ├─ model rules            V- keys
                                      ├─ tag-conformance        F- keys
                                      ├─ implementation-locks   L- keys
                                      └─ reference-architecture R- keys
```

A project is a collection of **codebases**: for example a backend in Python and a frontend in
Svelte. Each codebase has its own language, source folders, rules and reference, in its own
folder of `.cdec/`. One `cdec check` covers all of them.

```
.cdec/
  project.yaml      # codebases: [backend, frontend]
  backend/          # rules.yaml, reference.xmi, history/, snapshots/, proposals/, views/, walkthroughs/
  frontend/
```

This document writes `.cdec/rules.yaml` for the file of a codebase. A project with one codebase
can also have its files directly in `.cdec/`.

| File | What it holds | Who writes it |
|---|---|---|
| `.cdec/rules.yaml` | The settings and the rules (hand-written, with comments). Below a marker line: the accepted exceptions and the lock digests. | You write the rules. The tool writes only below the marker, and keeps every byte above it. |
| `.cdec/reference.xmi` | The reference model: the agreed architecture, or the target. | `cdec init`, `cdec reference set`, `cdec check -A reference`, the web app. |
| `.cdec/history/` | The decision log: the start, each goal, each checkpoint. | `cdec init`, `cdec reference set`, `cdec history add`. |
| `.cdec/snapshots/` | The Timeline: the model of the code at each step, with the rules and locks in force. | `cdec snapshot take`, the web app. |
| `.cdec/proposals/` | The plans that wait for a review, and the decided ones in `reviewed/`. | `cdec propose`, the web app, the MCP server. |
| `.cdec/views/` | Shared diagram views, saved by name. | The web app. |
| `.cdec/walkthroughs/` | The saved walkthroughs: the reasons of the decisions, with the code of that time and links to the full models that they show. | `cdec walkthrough save`, the web app, the MCP server. |

The `.cdec_cache/` folder holds the parse cache and your local diagram views. It ignores
itself in git.

---

## Install

```bash
pip install code-constraints
pip install "code-constraints[mcp]"     # with the MCP server for coding agents
```

This requires Python 3.11 or later. The package includes the web app.

To install from a clone or from git (`pip install .`, `pipx install .`,
`pip install git+https://github.com/fleskovar/code-constraints`), you also need Node.js 20
or later and npm. The build compiles the web app and puts it in the package. Without npm,
the build stops with an error. To build a package with no web app on purpose, set
`CDEC_SKIP_UI_BUILD=1`.

**Standalone installer.** It clones the repository, manages its own virtual environment,
builds the web app and puts `cdec` on your `PATH`. It needs `git`, Python 3.11+ and
Node 20+. To update it, run `cdec update`.

```bash
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/fleskovar/code-constraints/main/install/install.sh | bash
```

```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/fleskovar/code-constraints/main/install/install.ps1 | iex
```

See [install/README.md](install/README.md) for the configuration and the uninstall steps.

---

## Quick start

### Option A: the web app

```bash
cdec ui
```

Run it in the folder of your project. If the folder has a `cdec` project, the browser opens it.
If not, the app asks to set one up: choose the folders with the code, the language and a name.
Every task has a page or a wizard, so you need no other command.

The setup also asks how you start:

- **Start a new design** (greenfield). Draw the target model first, set it as the goal,
  and turn on the rules that keep the code in the plan.
- **Adopt the code that exists** (brownfield). Record the code as it is, then turn rules
  on one at a time.

The [user manual](docs/USER_MANUAL.md) gives each step of both journeys.

### Option B: the command line

The steps below use a Python project with its code in `src/`. Run each command from the
root of the repository. For other languages, change `--lang` and read the
[per-language guides](docs/languages/README.md).

**1. Look at the class diagram.**

```bash
cdec ui parse src
```

**2. Create the project config.** This writes `.cdec/main/rules.yaml` and a reference snapshot
of the code (`.cdec/main/reference.xmi`). Commit the `.cdec/` folder. If the code is in several
folders, repeat `--source`.

```bash
cdec init --lang python --source src
```

**3. Add rules.** Each rule has an `id`, a `type` and a `severity`. A `message` tells the
developer why the rule exists and how to fix a violation:

```yaml
rules:
  - id: domain-does-not-depend-on-ui
    type: forbidden-package-references
    severity: error
    from: ["myapp.domain.**"]
    to:   ["myapp.ui.**"]
    message: |
      Layering violation: '{source}' must not depend on '{target}'.
      Move the reference to the package that owns the workflow.

  - id: layering
    type: layer-dependencies     # reads the @layer tags in the code
    severity: error
    allow:
      ui:     [domain]
      domain: []

  - id: tags-must-be-honoured
    type: tag-conformance        # checks the method bodies against their tags
    severity: error
```

**4. Tag the code.** The tags come from a small shim module that does nothing at run time:

```bash
cdec update-assets --lang python --no-agents     # writes cdec_rules.py
```

```python
from cdec_rules import layer, sealed

@sealed
@layer("domain")
class Invoice:
    ...
```

**5. Run the gate.**

```bash
cdec check
```

```
[tags-must-be-honoured] (error)
  - [F-5A5D24E3] myapp.domain.SpecialInvoice — myapp/domain/invoice.py:40: 'myapp.domain.SpecialInvoice' subclasses sealed class 'Invoice'; sealed types may not be subclassed.

Summary: 1 error(s), 0 warning(s).
```

The exit code is 1. Fix the code, or accept the issue with its key and a reason:

```bash
cdec exceptions allow F-5A5D24E3 --reason "agreed in ARCH-42"
```

To see every engine in one run, try the bundled demo. One violation is seeded on purpose,
so the command exits 1:

```bash
cdec check --config examples/python_demo/.cdec --source examples/python_demo
```

The [tutorial](docs/TUTORIAL.md) continues from here to a gated CI pipeline.

---

## Put cdec in your workflow

### The gate in CI

The pipeline step is always `cdec check`. The rules are in `rules.yaml`, not on the command
line. GitHub Actions:

```yaml
name: architecture
on: [pull_request]

jobs:
  constraints:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }            # --base-ref needs the history
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install code-constraints
      - run: cdec check --base-ref origin/${{ github.base_ref }} --json-out report.json
      - if: always()
        uses: actions/upload-artifact@v4
        with: { name: constraint-report, path: report.json }
```

Remove `--base-ref` to compare with the committed `reference.xmi` instead. The
[CLI reference](docs/CLI_REFERENCE.md#7-cicd-recipes) has the GitLab CI recipe, the
generated `cdec-ci.sh` / `cdec-ci.bat` scripts, and a check that rejects a run with
bypassed locks. In the web app, the **Run the check automatically** wizard gives the same
texts.

With several codebases, use `--format json > report.json` in place of `--json-out report.json`:
the file then has one report for each codebase.

### Before the push

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: cdec-check
        name: cdec check
        entry: cdec check
        language: system
        pass_filenames: false
        always_run: true
```

To keep the hook fast, split the rules into `.cdec/rules/*.yaml` and run a subset on each
commit (`cdec check --rules-file fast`). Run the full set in CI.

### In code review

Each decision to accept something is a change to a file under `.cdec/`. Review that diff
like code. When the gate fails on a pull request, choose one answer:

| The change is… | The author does this | The reviewer sees |
|---|---|---|
| Not intended | Fixes the code. | A green check. |
| Intended, for one element | `cdec exceptions allow KEY --reason "…"` | One new entry in `exceptions:`, with the reason. |
| Intended, architectural | `cdec check -A reference` | The new `reference.xmi` and a checkpoint in `history/`. |
| Inside frozen code | A lead runs `cdec check -A locks --target ELEMENT --force` | One changed digest in `locks:`. |

Put `.cdec/rules.yaml` behind a CODEOWNERS entry. A change to frozen code, a weaker rule or
a new exception then needs the approval of a lead.

### Adopt cdec on an existing codebase

Do not turn on ten rules at once. Use a ratchet:

1. Run `cdec init`. The reference is the code of today.
2. Add one rule. Run `cdec check -A rules`: this accepts the current violations of that
   rule. Commit the result.
3. From now on, only a new violation fails the build.
4. Fix the accepted issues over time. Run `cdec exceptions prune` to remove the stale
   exceptions, because a stale exception also accepts the next issue of the same kind.

The **Add a rule** wizard of the web app does steps 2 and 3 in one go. It shows what a rule
reports before it turns the rule on, and it can accept those issues in the same step.

### Plan a change before you write it

1. Start a design from the code: `cdec design target.json --title "Split billing"`. Or
   select **Edit** on the **Diagrams** page.
2. Edit the model. Show it as a diff against the code: `cdec propose target.json`. The
   open browser tab refreshes on each push. To discuss it with an agent, let the agent open the
   diagrams with `cdec show`. You read one step at a time, write comments, and the agent reads the
   answers. To keep the explanation, select **Save as a document**: it becomes a document in `.cdec/walkthroughs/`. The
   document keeps the code that you saw, and its diagrams are views of the snapshots and the plans.
3. When the team agrees, set the plan as the goal: `cdec reference set target.json`.
4. Turn on the rules that keep the code in the plan, for example `frozen-rules` or
   `reference-architecture`.
5. Record progress with `cdec snapshot take`. The Timeline shows the distance to the goal.

### Coding agents

Three integrations work together:

- **MCP server.** An MCP-capable harness (Claude Code, Cursor, VS Code, Windsurf, Zed)
  runs `cdec-mcp` as a stdio server. The agent calls the gate, the review loop, the model
  pipeline and the Timeline as tools, and reads structured JSON. See
  [the MCP guide](docs/MCP.md).
- **The agent files.** Skills, subagents and commands that teach the agent the workflow:
  plan the architecture first, propose it, wait for approval, then implement. Install them
  with `cdec apm install` or `cdec hcm install`. See [Agent skills](#agent-skills).
- **A locked plan with the Stop hook.** `cdec plan lock PLAN` makes the plan the goal and
  adds the rule `locked-plan`. It also adds a Stop hook to `.claude/settings.local.json`.
  Claude Code then runs `cdec check` before it ends a turn. While the check fails, the agent
  gets the report and continues. When the next snapshot matches the plan, the rule goes.

The issue keys are the same in the CLI, the web app and the MCP tools. An agent can run
`cdec check --format json`, decide, and call `cdec exceptions allow KEY` with no prose to
parse. The privileged actions stay privileged on every transport: an agent cannot accept a
lock violation as an exception.

---

## Features

### The four kinds of rule

`cdec check` runs four decoupled engines. Each one answers a different question, and each
one is opt-in:

| Kind | `type:` | The question |
|---|---|---|
| **Model rules** | `no-new-classes`, `new-class-constraints`, `no-removed-classes`, `frozen-members`, `frozen-rules`, `forbidden-references`, `forbidden-package-references`, `no-cyclic-package-dependencies`, `layer-dependencies`, `dangling-classes`, `subclass-naming`, `max-class-fanout` | Did the architecture change? |
| **Conformance** | `tag-conformance` | Does the implementation obey its tags? |
| **Freeze** | `implementation-locks` | Did this body change at all? |
| **Reference gate** | `reference-architecture` | Did anything structural change against the reference? |

A fifth rule is a review aid: `abstraction-candidates` reads the function bodies and reports
functions, methods and classes that do the same job, with a verdict that tells what blocks a
merge (a guard, a constant, a side effect). `cdec abstractions` prints the same pairs without a
rule. The method is in [ABSTRACTION_CANDIDATES.md](docs/ABSTRACTION_CANDIDATES.md).

A `scope: diff` rule compares with a baseline: the reference, a git revision
(`--base-ref`) or a model file (`--reference`). With no baseline, the report lists the rule
as skipped. A skipped rule never shows as a pass. The
[rules catalogue](docs/RULES_CATALOGUE.md) gives each rule type with its options, and a
passing and a failing example.

### Constraint tags in the code

Python, C# and Julia tags are no-op decorators, attributes and macros from a shim.
`cdec` recognises a tag only when the shim is in scope (`from cdec_rules import …`,
`using CodeConstraints.Rules;`, `using CdecRules`). Lua has no declaration modifiers, and
the Odin compiler rejects unknown attributes, so these two languages put the tag in a
comment. The `@cdec` prefix does the job of the import.

| Tag | Python | C# | Julia | Lua / Odin | Meaning |
| --- | --- | --- | --- | --- | --- |
| no-instantiation | `@no_instantiation(allow=[...])` | `[NoInstantiation(Allow = ...)]` | `@no_instantiation allow=[...]` | `@cdec no_instantiation(allow = [...])` | The body may not construct objects, except the `allow` types. |
| factory | `@factory(creates=[...])` | `[Factory(Creates = ...)]` | `@factory creates=[...]` | `@cdec factory(creates = [...])` | The only place that may build the listed types. |
| immutable | `@immutable` | `[Immutable]` | `@immutable` | `@cdec immutable` | Fields may not change after construction. |
| stateless | `@stateless(mode="init")` | `[Stateless(Mode = "init")]` | `@stateless mode="init"` | `@cdec stateless(mode = "init")` | The class keeps no state between calls: no attributes (`strict`), constants only (`constants`), or fields set only in the constructor (`init`). `deep=True` checks the field types too. The `stateless-classes` rule does the same for classes chosen by glob in `rules.yaml`. |
| sealed | `@sealed` | `[Sealed]` | `@sealed` | `@cdec sealed` | The class may not be subclassed. |
| layer | `@layer("name")` | `[Layer("name")]` | `@layer "name"` | `@cdec layer("name")` | Puts the class in a layer. A dotted name is a sub-layer. |
| no-side-effects | `@no_side_effects` | `[NoSideEffects]` | `@no_side_effects` | `@cdec no_side_effects` | No write, mutation or emit, through any callee. Checked by `tag-conformance` with `analysis: effects` (Python, C#); elsewhere shown and frozen by `frozen-rules`. |
| locked | `@locked(reason="...")` | `[Locked(Reason = "...")]` | `@locked reason="..."` | `@cdec locked(reason = "...")` | The implementation is frozen. |

Lua writes the comment as `---@cdec …` and Odin as `//@cdec …`. Julia macro arguments are
**separated by spaces**: `@layer "orders"` is correct, and `@layer("orders")` is a syntax
error.

The tags are part of the model. They show as badges on the diagram and take part in the
diff. `frozen-rules` fails when a tag of the baseline is removed or weakened. Detection in
`tag-conformance` is precise in C# and Odin, heuristic in Python (`allow` is the escape
hatch), name-based in Julia and idiom-based in Lua.

`cdec` does not change source code. The **Put a constraint on a class** wizard gives the
exact line for your language, opens the file, and parses the code again to confirm the tag.

### Implementation locks

A locked class or function may not change **at all**. Use a lock to pin down test logic, or
an agreed sequence of steps that nobody may reorder.

The lock applies to the **syntax tree**, not to a range of lines. New code above a locked
function, reformatted code and edited comments change nothing. A renamed local, a swapped
operator, a new statement or two reordered steps fail the check.

```python
from cdec_rules import locked

class Invoice:
    @locked(reason="settlement order agreed with finance")
    def settle(self, amount):
        tax = amount * 0.2
        return amount + tax
```

```yaml
  - id: frozen-implementations
    type: implementation-locks
    severity: error
    targets: ["tests.**"]        # optional: also freeze code with no tag
```

1. Run `cdec check -A locks` to record the digests in the `locks:` section. Commit it.
2. `cdec check` then fails when a body changes, an element is removed, a tag is deleted,
   a tag has no digest, or the digest algorithm changes (`algo-mismatch`).

Anybody can run `cdec check -A locks`. It only **adds** locks. To accept a changed body, a
lead adds `--force`, and `--target ELEMENT` limits the approval to one element.
`cdec exceptions allow` refuses an `L-` key. To ship a hotfix without a re-baseline, run
`cdec check --bypass-locks --bypass-reason "…"`. A bypassed run prints a banner and sets
`summary.bypassed` in the JSON report, so CI can reject it.

### The review loop

A rule that can only say no gets switched off. `cdec` gives a recorded, reviewable and
revocable way to say "this one is fine":

```bash
cdec check --log-out check.log
#  …add [ALLOW: agreed in ARCH-42] to the lines that you accept…
cdec exceptions patch --file check.log     # writes the exceptions, with the reasons

cdec exceptions allow V-DD3EA5B2 --reason "agreed in ARCH-42"   # one known key
cdec exceptions list | remove KEY | prune
```

A key is a hash of *what* the issue is (engine, rule, element, detail), never of *where* it
is. An exception therefore survives moved and reformatted code. A rename of the rule entry
does not change the key.

### The Timeline, plans and the decision log

The **Timeline** is the record of the code over time. Each snapshot holds the model of the
code, the rules in force and the lock digests. Plans branch off a snapshot, and each
revision of a plan is a new step below it.

```bash
cdec snapshot take "Receipt moved to billing"   # writes nothing if the structure is the same
cdec timeline                                    # the snapshots, the plans, the agent hook
cdec plan lock billing.json                      # the goal + the rule locked-plan + the Stop hook
cdec timeline rollback SNAPSHOT                  # delete the snapshots after one snapshot
```

The decision log in `.cdec/history/` is append-only. It records the start, each goal and
each checkpoint, with the author, the commit, the reason and the rules in force. While a
goal is open, each checkpoint records the distance to it: the classes to build, the classes
to change, and the classes that are not in the plan.

`cdec info MODEL` tells what a model is and how far the code is from it. A model name is
`code`, `reference`, `history:ID`, `snapshot:ID`, `proposal:PLAN` or a model file.

### The web app

`cdec ui` serves one app with these pages:

| Page | What it holds |
|---|---|
| **Project** | The overview: the diagrams, the snapshots, the plans, the walkthroughs, the rules, and the proposals to review. |
| **Diagrams** | One diagram of one model. A tree lists every model (the code, the snapshots, the plans) with its diagrams below it: class, package, spines, sequences, components, architecture. **View** and **Edit** modes on one canvas. |
| **Compare** | What changed between two models. |
| **Timeline** | The snapshots and the plans, in time. |
| **Library** | Every asset of the project: open, rename or delete it. |
| **Rules** | The rules of `rules.yaml`, the constraint tags in the code, and the locks. |
| **Checks** | The report of `cdec check`, the comparison with the run before, and the accepted issues. |
| **Options** | The language, the code folders, the engine, the reference and the automatic checks. |

The canvas:

- **Class, package, activity and sequence diagrams**, laid out in the browser. A diff shows
  added elements in green, removed in red and changed in yellow, with a Prev / Next walk
  through each change.
- **Explore** a large model: search, isolate, reveal one ring of neighbours **↑ upstream**
  or **↓ downstream**, and hide what you do not need.
- **Namespaces and layers** as nodes or as nested frames (Area mode). A sub-layer is a
  frame inside the frame of its layer.
- **Color & filter reference lines.** Give a group of classes a color for the references
  that leave it, enter it, or both. Optionally show only those lines and classes.
- **The editor.** Add classes, draw inheritance and associations, add members, and edit the
  same model as JSON in a side panel. A live diff against a baseline shows while you edit.
- **Right-click a class** to open its file in your editor at the line of the class
  (VS Code when installed, or `CDEC_EDITOR`), or in the file explorer.
- **Views.** Each class diagram has a **Default view** with every class. **Save view…** keeps
  the classes that show under a name, in `.cdec/views/` for the team.

The file actions run only for a request from the machine that runs `cdec ui`. A web page in
another browser tab cannot change your rules or read your folders.

<details>
<summary>Keyboard shortcuts on the class and package canvas</summary>

The **Keys** menu of the toolbar shows this list. A click on an element selects it and does
not move the view.

| Key | Action |
|---|---|
| **Shift + click** | Add an element to the selection, or take it out. |
| **a** | Select every visible element. **Esc** clears the selection. |
| **Tab** / **Shift + Tab** | Select the next / previous element on the same level. Hold **Tab** and press **a** to select the level. |
| Double tap **Tab** | Change "follow": Inheritance, References, All. |
| **w** / **s** | Move the selection upstream / downstream. Hidden elements there show first. |
| **f** | Fit the view on the selection. |
| **h** | Hide the selection. **a** then **h** clears the canvas. |
| **l** | Run the automatic layout again. |
| **Ctrl + c** | Copy the selection as text: `Namespace.Class (path/to/File.cs)`, or a Markdown list. While "follow" is Inheritance, the list is nested by base type. |
| **Space** | Move to the search box. |
| **Ctrl + drag** | Pan the view, also from a node or an area. |

While an element is selected, **Tab** belongs to the canvas. Press **Esc** first to move the
keyboard focus with **Tab**.

</details>

### Activity and sequence diagrams from tagged regions

Mark a code region with an XML-style comment tag. This works in Python and C#:

```python
# <uml-activity name="checkout" granularity="control-flow">
def checkout(cart):
    if cart.is_empty():
        return
    pay(cart)
# </uml-activity>
```

```csharp
// <uml-sequence name="login" root="HandleLogin">
public void HandleLogin(User u) {
    _auth.Verify(u);
    _session.Start(u);
}
// </uml-sequence>
```

A loop in the region is a `loop` frame in the sequence diagram, and an `if` is an `alt` or an
`opt` frame.

The tags are `<uml-class />`, `<uml-activity name="..." granularity="control-flow|statement|calls">`
and `<uml-sequence name="..." root="...">`.

### Watched functions and diagrams across versions

Tag the functions your design hangs on (the main loop of a game, the handler of a request)
with `spine`. The tag has the same meaning in Python, C# and TypeScript:

```csharp
[Spine(Name = "Game loop", Allow = new[] { "Game.World.*" }, Forbid = new[] { "exposure" }, Locked = true)]
public void Tick(float dt) { _input.Poll(); _world.Step(dt); _renderer.Draw(_world); }
```

- The function gets a UML sequence diagram (Python and C#) and is listed first under
  **Spines** on the Diagrams page of `cdec ui`.
- Every snapshot records its execution spine.
- `allow` bounds the lanes it may touch, and `forbid` names hazards it must not show.
- With `locked`, the `spine-lock` rule fails when its steps change. A lead accepts a change
  with `cdec check -A spines --force`, and the review sees the list of steps that changed.

`cdec spines --against rev:main` shows how each watched function changed in a branch.
`cdec esd` and `cdec components` take `--against` too.

In `cdec ui`, right-click a method on the class diagram for its execution spine or the
components around it. Right-click a class for its component diagram, its place in the
solution architecture, or the spines of its methods. **Save to view** keeps any of these
diagrams in a saved view of `.cdec/views/`. The view names a snapshot of the code of now,
and the snapshot keeps the diagram. **Compare with** marks what changed since that
snapshot, another snapshot or a git revision.

### The Odin analysis backend

The package ships a compiled port of the engines in Odin, for Windows (x86-64). It gives
the same models, issue keys and reports as the Python engines:

```bash
cdec set --backend odin      # or Options, Analysis engine, in cdec ui
cdec set --backend python    # the default
```

`CDEC_BACKEND=python|odin` overrides the setting for one shell or one CI job, and
`CDEC_ODIN_BIN` names another binary. One difference: Python lock digests are `py-ts/1` in
the Odin port and `py-ast/1` in Python. After a change of backend, a Python lock reports
`algo-mismatch`. Confirm that the body did not change, then run `cdec check -A locks --force`.

### Codebases, folders and rule sets

- `source:` in `rules.yaml` is the folder with the code, or a list of folders:
  `source: [src/code, Editor/src]`. `cdec` analyses nothing outside them.
- `cdec codebase add frontend --lang svelte --source frontend/src` adds a codebase to the
  project. `cdec check` checks every codebase. `--codebase NAME` limits a command to one.
- `scopes:` gives one step its own folders: `diagrams`, `snapshots`, `proposals` or `check`.
- The `rules:` list can go in `.cdec/rules/*.yaml` instead, one file for each rule set.
  `cdec check --rules-file NAME` runs a subset. Use one layout or the other, not both.

---

## Agent skills

`cdec` ships the agent files for coding agents: skills, subagents, commands and a context
section. [APM](https://github.com/microsoft/apm) or
[hcm](https://github.com/fleskovar/harness_config_manager) installs them into Claude Code,
GitHub Copilot, Cursor, OpenCode and other harnesses. With these files, the agent plans the architecture first, proposes it as a
model with `cdec propose`, and writes the implementation only after a person approves it.
It also reads what the code does with the behaviour diagrams, explains a codebase, plans
refactors that keep the behaviour, and reports how a change made the code evolve.

| Resource | Name | What it gives the agent |
| --- | --- | --- |
| Context section | `code-constraints` | The rules of each session: plan first, run the gate, do not weaken a constraint. |
| Skill | `cdec-architecture-first` | The work-plan procedure: analyse, model, propose, wait for approval, lock, implement. |
| Skill | `cdec-architecture-loop` | The propose → review → lock loop, and the JSON model format. |
| Skill | `cdec-walkthrough` | How to explain a design step by step with `cdec show`: the size of a step, the language, how to use the answers, how to save it and how to name earlier decisions. |
| Skill | `cdec-guardrails` | Each rule type and each tag, with a cookbook: layers, ports and adapters, factory, value object, frozen implementation. |
| Skill | `cdec-gate` | How to run `cdec check`, read the report, and fix a failure without a weaker rule. |
| Skill | `cdec-greenfield` | How to start a new codebase with a strict starter rule set. |
| Skill | `cdec-brownfield` | How to review existing code and plan a refactor in small reviewed steps. |
| Skill | `cdec-clean-architecture` | Clean architecture principles with the check for each, and a catalogue of smells. |
| Skill | `cdec-design-patterns` | How to choose a pattern, make it binding with rules, and refactor toward it. |
| Skill | `cdec-behaviour` | The behaviour diagrams (spines, component views, the solution architecture, watched spines): what each shows, how to read it, which code is worth one, views and comparisons. |
| Skill | `cdec-codebase-tour` | How to explain an existing codebase top-down, and write a behaviour map that a new developer can read. |
| Skill | `cdec-simplify` | How to find what to simplify, freeze the behaviour with effect and spine locks, and prove each refactor step with `--against`. |
| Skill | `cdec-behaviour-first` | How to decide services, owners of state, contexts and the steps of the main loops before the code, and check them from the first commit. |
| Skill | `cdec-change-review` | How to review a branch with the diagrams, and write a change report on how the behaviour evolved. |
| Subagent | `cdec-architect` | An architect that writes the proposal and its guardrails. It does not approve its own proposal. |
| Subagent | `cdec-behaviour-analyst` | Explains what code does at run time, finds hazards and simplification targets, and proposes what to watch. It reads only. |
| Subagent | `cdec-change-reviewer` | Compares a change with its base through every diagram and writes the change report. It reads only. |
| Command | `/cdec-plan` | Writes an architecture-first work plan for a change, and stops for the review. |
| Command | `/cdec-tour` | Explains an area or answers a question about how the code works. |
| Command | `/cdec-plan-simplify` | Plans the simplification of an area, and stops for the review. |
| Command | `/cdec-review-change` | Reviews the current work against a base, and writes the change report. |

**Install it with APM.** Run the `cdec` of the project environment in the root of the
project:

```bash
cdec apm install -t claude                         # more harnesses: -t claude -t copilot
cdec apm uninstall                                 # remove every file that it installed
```

`cdec apm install` runs `apm install` on the APM package in the folder of the installed
`cdec`. Nothing comes from the network, so the files match the version of `cdec`. The project
gets no copy of the package from `cdec`, only the files of `apm`:

| File | In git |
| --- | --- |
| `apm.yml`, `apm.lock.yaml`, `.gitattributes` | Yes |
| The installed agent files (`.claude/`, `.github/`, …) | Not recommended: `apm` can refuse to update them in a clone |
| `apm_modules/`, `.apm-local/` | No. They are ignored already |

`apm.yml` records the path of the package: relative for a `.venv` in the project, `~/…` or
absolute for a global install. That path can be different on another machine, for example on
Windows or with another Python version. Thus run `cdec apm install` on a new clone and after
an upgrade of `code-constraints`. It replaces a path from another installation. Do not run it
with `uvx` or `pipx run`: their environment is temporary, and the command refuses it.

**Install it with hcm.** This needs Node.js for hcm. Run the `cdec` of the project
environment in the root of the project:

```bash
npm install -g harness-config-manager
.venv/Scripts/cdec hcm install -t claude-code      # Windows
.venv/bin/cdec hcm install -t claude-code          # Linux, macOS
uv run cdec hcm install -t claude-code             # uv
```

The project then follows the bundle in its own `.venv`, so two projects can use two
versions of `code-constraints`. Repeat `-t` for more harnesses (`hcm targets` lists them).
Commit `.hcm/state.json` with the installed files. After an upgrade of `code-constraints`,
run `hcm update`. Do not run the install with `uvx` or `pipx run`: their environment is
temporary.

For one install on each machine (for example with `pipx`), run `cdec hcm init`, then
`hcm install code-constraints -t claude-code`. To remove the bundle from a project, run
`cdec hcm uninstall`.

The bundle does not copy the language shim. Run `cdec update-assets --lang L --no-agents`.

---

## Supported languages

| Language   | `--lang`     | Class / package | Rule tags | `tag-conformance` | `implementation-locks` | `abstraction-candidates` | Activity / sequence |
| ---------- | ------------ | --------------- | --------- | ----------------- | ---------------------- | ------------------------ | ------------------- |
| Python     | `python`     | ✅ | decorators          | ✅ | ✅ | ✅ | ✅ |
| C#         | `csharp`     | ✅ | attributes          | ✅ | ✅ | ✅ | ✅ |
| Odin       | `odin`       | ✅ | `//@cdec` comments  | ✅ | ✅ | ✅ | — |
| Lua        | `lua`        | ✅ | `---@cdec` comments | ✅ | ✅ | ✅ | — |
| Julia      | `julia`      | ✅ | macros              | ✅ | ✅ | ✅ | — |
| TypeScript | `typescript` | ✅ | decorators, `//@cdec` comments (behavioural tags) | behavioural tags | — | ✅ | — |
| Svelte 5   | `svelte`     | ✅ | —                   | — | — | ✅ | — |

A rule that cannot check a language reports itself as skipped, never as passed.

---

## Command overview

Each command also runs as `python -m code_constraints.cli <command>`. The
[CLI reference](docs/CLI_REFERENCE.md) documents every option. `cdec` with no subcommand
starts an interactive session.

| Command | What it does |
| --- | --- |
| `cdec ui` / `cdec ui parse [PATH]` | Start the web app / open the class diagram of a codebase. `--no-browser` starts the server only. |
| `cdec init` | Set up a project: `.cdec/project.yaml`, and a `rules.yaml` and a reference snapshot for its first codebase. `--migrate` folds the files of an older `cdec` in. |
| `cdec codebase list\|add` | List the codebases of the project / add one with its language and folders. |
| `cdec set --backend python\|odin` | Choose the analysis backend. |
| `cdec check` | The gate: run every rule, exit non-zero on a violation. `--base-ref`, `--reference`, `--rules-file`, `--json-out`, `--format json`. |
| `cdec check -A rules\|locks\|effects\|spines\|reference\|all` | Accept the current state instead of a failure. `--force` and `--target GLOB` for locks, effects and spines. |
| `cdec spines` | List the watched functions (`@spine`). `--against rev:REF\|snapshot:ID\|view:NAME` shows how each one changed. |
| `cdec exceptions …` | `allow`, `review`, `patch`, `list`, `remove`, `prune`: accept issues by key. |
| `cdec locks` | Show what is lockable and what is locked. It writes nothing. |
| `cdec abstractions` | Report the functions, methods and classes that do the same job. It writes nothing. |
| `cdec parse` / `cdec convert` | Parse code into a model file / convert between XMI 2.1 and JSON. |
| `cdec design` / `cdec info` | Start a design from a model / show what a model is and how far the code is from it. |
| `cdec propose` | Show a proposed model as a diff in the web app, and save it in `.cdec/proposals/`. |
| `cdec show` / `cdec comments` | Open the browser on a walkthrough: one story in steps, with the code between the paragraphs and a diagram next to them / read your comments. |
| `cdec walkthrough save` / `list` / `open` | Keep a walkthrough as a document / find the decisions about a class or a file / open one as it was when you saved it. |
| `cdec reference set` / `show` | Set a model as the reference / show the code against it. |
| `cdec diff` / `diff-vs-xmi` / `diff-xmi` | Compare two git revisions / the code with a model / two models. |
| `cdec history` / `history add` | List the decision log / record a checkpoint. |
| `cdec snapshot …` / `cdec timeline …` | Take, rename, delete snapshots; list, roll back or restart the Timeline. |
| `cdec plan …` | `set`, `accept`, `dismiss`, `lock`, `unlock`, `delete` a plan. |
| `cdec agent-hook [on\|off]` | Add or remove the Claude Code Stop hook that runs `cdec check`. |
| `cdec update-assets` | Copy the language shim (and older Claude agents) into a project. |
| `cdec apm install\|uninstall` | Install or remove the agent files with APM. |
| `cdec hcm install\|uninstall\|init\|update` | Manage the agent bundle with hcm. |
| `cdec update` | Update a standalone install. |
| `cdec-mcp` | The MCP server (needs the `[mcp]` extra). |

---

## Documentation

| Document | What it is |
| --- | --- |
| **[Tutorial](docs/TUTORIAL.md)** | **Start here.** From the first parse to a gated CI pipeline, with examples on the bundled demos. |
| **[User manual](docs/USER_MANUAL.md)** | The web app, step by step, for a greenfield and a brownfield project. |
| **[Rules & constraints catalogue](docs/RULES_CATALOGUE.md)** | Every rule type and every tag, with options, a sample configuration, and a passing and a failing example. |
| [CLI reference](docs/CLI_REFERENCE.md) | Every command and option, the `.cdec/` files, exit codes and CI/CD recipes. |
| [MCP server](docs/MCP.md) | Install, the configuration for each harness, and the tool list. |
| [Abstraction candidates](docs/ABSTRACTION_CANDIDATES.md) | How `cdec abstractions` and the `abstraction-candidates` rule find code that does the same job. |
| **[Per-language guides](docs/languages/README.md)** | [Python](docs/languages/PYTHON.md) · [C#](docs/languages/CSHARP.md) · [Odin](docs/languages/ODIN.md) · [Lua](docs/languages/LUA.md) · [Julia](docs/languages/JULIA.md) · [TypeScript & Svelte](docs/languages/TYPESCRIPT-SVELTE.md) |
| [Examples](examples/README.md) | The demo projects for every language. |
| [Installers](install/README.md) | Standalone install scripts, configuration and uninstall steps. |

---

## Development

The `Makefile` is the front door. `make help` lists every target. The recipes run through
`sh`; on Windows, use Git Bash or another shell with `sh` on `PATH`.

```bash
make setup      # venv + editable install with dev extras + frontend build
make test       # full test suite
make verify     # ruff + mypy + pytest: run it before a push
make demo       # run cdec check on the bundled examples
make serve      # http://127.0.0.1:8765
```

| Target | What it does |
| --- | --- |
| `make install-dev` | Editable install with dev extras. |
| `make install` / `make install-pipx` | Install from source into the venv / globally with `pipx`. |
| `make dist` | Build the wheel and the sdist in `dist/`. Each build includes the web app. |
| `make check-dist` | Build, then validate the artifacts with `twine`. |
| `make ui` | Build the web app for every editable install of this checkout. |
| `make odin` | Build the Odin backend and copy it into the package (Windows; needs Odin and Visual Studio C++ tools). |
| `make frontend-check` | `svelte-check` (TypeScript). |
| `make clean` / `make distclean` | Remove build artifacts / everything generated, `node_modules` included. |

To change the interpreter, the venv or the port, set them on the command line:
`make setup BASE_PYTHON=python3.12 VENV=/tmp/cdec-venv`, `make serve PORT=9000`.

**Frontend** (Svelte 5 + Vite):

```bash
cd frontend
npm install
npm run dev      # Vite dev server with HMR, sends /api to :8765
npm run build    # production build into frontend/dist/
npm run check    # svelte-check
```

Run `cdec ui` and `npm run dev` together. `cdec ui` serves the built bundle in
`frontend/dist/`. After a frontend edit, run `make ui` or `npm run build` again, then reload
the browser tab.

After a change to an engine, run `make odin` too, or the two backends disagree.
`cdec-odin/tests/run_diff.py` compares the two ports on every demo.
