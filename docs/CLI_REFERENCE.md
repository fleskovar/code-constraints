# code-constraints — CLI & CI/CD Reference Guide

A developer reference for the `cdec` command-line tool: every command, the `.cdec/`
configuration files, a summary of the architectural-rule catalogue, and how to wire it all
into CI/CD so pull requests that drift from the intended architecture are rejected
automatically.

For the constraints themselves — every rule type and source tag with its options, a sample
configuration, and a passing *and* failing example — see the
**[Rules & constraints catalogue](RULES_CATALOGUE.md)**.

> **Invocation.** All examples use `cdec`. If the console script isn't on your
> `PATH`, the equivalent is `python -m code_constraints.cli …` (on Windows with the bundled venv:
> `.venv/Scripts/python.exe -m code_constraints.cli …`). The two are interchangeable.

---

## Table of contents

> **New here?** Start with the [Tutorial](TUTORIAL.md) — a guided path from parsing your
> first codebase to a fully gated CI pipeline. This document is the exhaustive reference.
>
> **Choosing what to enforce?** §4 and §5 below summarise the tags and rule types. The
> per-rule reference — every option, a sample configuration, and a passing *and* failing
> example each — is the [Rules & constraints catalogue](RULES_CATALOGUE.md).

1. [Mental model](#1-mental-model)
   - [`frozen-members` vs `reference-architecture`](#frozen-members-vs-reference-architecture)
2. [Command reference](#2-command-reference)
   - [Project setup](#21-project-setup)
   - [Parsing, rendering & diffing](#22-parsing-rendering--diffing)
   - [`cdec check` — the gate](#23-cdec-check--the-gate)
   - [Accepting known violations](#24-accepting-known-violations-cdec-exceptions) — the review loop
   - [The reference model](#25-the-reference-model-cdec-reference)
   - [Web viewer & the design loop](#26-web-viewer)
   - [The project history](#27-the-project-history-cdec-history)
   - [The behaviour model](#29-the-behaviour-model-cdec-esd-cdec-effects) — execution spine diagrams, effect queries and traces
   - [The solution architecture](#210-the-solution-architecture-cdec-architecture) — containers, stores, topics and their relations
3. [`.cdec/rules.yaml`](#3-cdecrulesyaml)
   - [Codebases](#30-codebases) — several codebases in one project
   - [Settings](#31-settings)
   - [`rules:`](#32-rules)
   - [`exceptions:`](#33-exceptions)
   - [`locks:`](#34-locks)
   - [`effect_locks:` and `effects.yaml`](#34b-effect_locks-and-effectsyaml)
   - [`reference.xmi`](#35-referencexmi)
   - [`history/`](#36-history)
   - [`.gitignore` & `cache/`](#37-gitignore--cache)
4. [Architectural-rule tags](#4-architectural-rule-tags) — *full detail: [catalogue §2](RULES_CATALOGUE.md#2--source-level-constraint-tags)*
5. [Lint-rule catalogue (`rules.yaml` types)](#5-lint-rule-catalogue-rulesyaml-types) — *full detail: [catalogue §1](RULES_CATALOGUE.md#1--configured-rules-cdecrulesyaml)*
   - [Complete sample `rules.yaml`](#complete-sample-rulesyaml)
6. [Exit codes](#6-exit-codes)
7. [CI/CD recipes](#7-cicd-recipes)

---

## 1. Mental model

code-constraints parses a source tree into a language-agnostic UML model, serialised to
**XMI 2.1** as the on-disk source of truth. From there it can diagram the code in the
browser, diff two snapshots, and enforce architectural constraints.

A project is a collection of **codebases**. Each codebase has one language, one or more
source folders, and its own rules in `.cdec/<name>/` ([§3.0](#30-codebases)).

**One file, one command.** The rules of a codebase live in its `rules.yaml`, and
`cdec check` is the whole gate. Four kinds of rule run inside it. They share a rule
catalogue but no logic, and they answer different questions:

| Rule kind | `type:` values | Question it answers | Reads method bodies? | Needs a baseline? |
|---|---|---|---|---|
| **Model rules** | `no-new-classes`, `forbidden-references`, `layer-dependencies`, … | "Did the architecture drift, and does it obey the laws we wrote down?" | No (model only) | Only `scope: diff` rules |
| **Conformance** | `tag-conformance` | "Does the code actually obey the constraint tags written on it?" | Yes | No |
| **Freeze** | `implementation-locks` | "Did this specific implementation change **at all**?" | Yes (digests them) | Yes (the `locks:` list) |
| **Reference gate** | `reference-architecture` | "Has *anything* structural changed vs the reference snapshot?" | No (model only) | Yes (the reference model) |

Each is opt-in: an entry in `rules.yaml` turns it on, `severity: off` or deleting the entry
turns it off. `cdec check` enforces exactly what the file asks for and nothing more.

- **Model rules** are the everyday policy engine: dependency direction, layering, naming,
  cycles, fanout, and drift against a baseline.
- **`tag-conformance`** is tag-driven: it re-parses the source and inspects bodies for
  `@no_instantiation`, `@factory`, `@immutable` and `@stateless`, plus the structural `@sealed`.
- **`implementation-locks`** is the strictest and narrowest: it freezes a specific class or
  function *body* by digesting its normalised AST. Reformatting, renaming a local, moving
  the function down the file, or editing a comment do **not** trip it; any semantic change
  does. Scope is opt-in per element via `@locked` / `[Locked]`, or by glob.
- **`reference-architecture`** is an all-or-nothing structural gate: it fails on *every*
  structural deviation (added/removed classes and members, signature and return-type
  changes, access-level and modifier changes, class-kind changes, base-class changes). Use
  it to freeze the public shape of a codebase and review every change deliberately.

**Choosing between them.** They operate at descending levels of granularity — the reference
gate over the whole public shape, model rules over the laws you name, `tag-conformance`
over tagged bodies, `implementation-locks` over individual bodies:

| You want to say | Add this rule |
|---|---|
| "Nothing about the public shape changes without review" | `reference-architecture` |
| "These specific architectural laws are never broken" | any model rule |
| "Code tagged with a constraint must actually honour it" | `tag-conformance` |
| "*This function* is settled — nobody touches it" | `implementation-locks` |

They compose, and they all run in one `cdec check`, so CI has one command and one exit
code.

### `frozen-members` vs `reference-architecture`

These two look alike — both compare the current code against a reference model — but they
answer different questions and behave differently. The distinction matters when choosing
your CI gate.

**`frozen-members` (and the other `scope: diff` rules) are a configurable, opt-in policy
engine.** They flag only what you asked for: a named set of classes, a named set of member
kinds, with a severity, `ignore` globs, and an exceptions list to grandfather pre-existing
cases.

**`reference-architecture` is an all-or-nothing structural gate.** It has no per-element
configuration. *Any* structural deviation from the reference fails it. You do not tell it
what to care about — it cares about everything.

| | `frozen-members` | `reference-architecture` |
|---|---|---|
| What it flags | Only the classes and member kinds you name | Every structural change |
| Configuration | `classes`, `members`, `kinds` | `categories` at most |
| Suppress known issues | The `exceptions:` list | The `exceptions:` list |
| Severity levels | `error` / `warning` / `off`, tuned via `--fail-on` | Same, but effectively binary in practice |
| Baseline source | git ref (`--base-ref`) **or** the reference model | The reference model only |
| Granularity | The classes and member kinds you choose | Fixed: classes, members, signatures, modifiers, kinds, bases |

#### The subtle technical gap

Even where they overlap, **they detect different things**, because they sit on two
different comparison engines:

- The `scope: diff` rules read the statuses produced by `diff_projects`
  (`src/code_constraints/core/diff.py`). That engine matches members by **`signature()`**
  (`name:type` for attributes, `name(params):return_type` for operations) and only marks a
  *matched* member changed when its constraint **tags** differ. It is therefore **blind**
  to:
  - access-level changes (`public` → `private`),
  - modifier changes (`static`, `abstract`, `readonly`),
  - class-kind changes (concrete → abstract).
- `reference-architecture` runs its **own dedicated comparator**
  (`src/code_constraints/reference/compare.py`) that walks both models field by field and
  *does* catch all of those.

So a pull request that flips a public method to private, or makes a concrete class
abstract, would **pass** `frozen-members` but **fail** `reference-architecture`. This is
the main reason the reference gate exists as a rule type of its own rather than an option
on another.

#### When to use which

- **`reference-architecture`** — "freeze the shape of this codebase; nothing changes
  without a reviewer deliberately accepting it." The intended-change workflow is: gate
  fails → reviewer approves → author runs `cdec check --automatic-exceptions reference`,
  commits the new `reference.xmi` → gate passes. Ideal for stable public APIs or a locked
  architecture.
- **Model rules** — "enforce these specific architectural laws" (no UI→domain references,
  no package cycles, factories must be named `*Factory`, do not remove classes). Targeted
  governance where most change is fine but certain rules are sacred. They are also the only
  ones that can diff against a **live git ref** (`--base-ref origin/main`) instead of a
  committed snapshot.

They are complementary, and since they live in the same file you can run both: many teams
keep `reference-architecture` as a hard backstop **and** the specific model and tag rules
that carry semantic meaning.


---

## 2. Command reference

Running `cdec` with **no subcommand** launches an interactive session in the current
directory. Every subcommand below is non-interactive and CI-safe.

### 2.1 Project setup

#### `cdec init`

Set up a project. The command writes `.cdec/project.yaml` (the list of codebases) and
`.cdec/<name>/` with the `rules.yaml` and the first `reference.xmi` of one codebase.

```
cdec init [--config .cdec] [--lang python] [--source DIR]... [--name main] [--force]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `--config` | `.cdec` | Directory to create. |
| `--lang` | `python` | `python \| csharp \| odin \| lua \| julia \| typescript \| svelte`. |
| `--source` | `.` | A folder with the code. Repeat it for several folders. |
| `--name` | `main` | The name of the codebase, and of its folder in `.cdec/`. |
| `--force` | off | Overwrite existing files instead of refusing. |
| `--migrate` | off | Fold the files of an older `cdec` into `rules.yaml` and delete them. |

For code in two folders, with nothing else in the analysis:

```bash
cdec init --lang csharp --source src/code --source Editor/src
```

A project that already has `.cdec/rules.yaml` keeps that layout.

#### `cdec codebase`

List the codebases of the project, or add one:

```
cdec codebase list
cdec codebase add NAME --lang L --source DIR [--source DIR]... [--first NAME] [--yes]
```

```bash
cdec codebase add frontend --lang svelte --source frontend/src
```

A project with `.cdec/rules.yaml` has one codebase with no name. The first
`cdec codebase add` gives it the name of `--first` (default `main`) and moves its files to
`.cdec/<first>/`. The command asks before the move; `--yes` skips the question. The rules, the
issue keys, the exceptions, the locks and the history stay valid.

#### `--codebase NAME`

Every command that reads the project config accepts `--codebase NAME`, for example
`cdec exceptions list --codebase backend`. A project with one codebase does not need it. In a project
with several codebases:

- `cdec check` runs on every codebase.
- `cdec init`, `cdec codebase`, `cdec update-assets` and `cdec agent-hook` work on the project.
- Each other command needs the option. Without it, the command stops and lists the names.

`--config .cdec/backend` has the same effect as `--codebase backend`.

#### `cdec set`

Choose the analysis backend of the project, or show it:

```
cdec set                     # show the backend and the Odin binary
cdec set --backend odin      # the compiled Odin port of the engines
cdec set --backend python    # the Python engines (the default)
```

The command writes `backend:` into `.cdec/rules.yaml` and keeps every other byte. With
`backend: odin`:

- `cdec parse`, `convert`, `diff`, `diff-vs-xmi`, `diff-xmi`, `check` and `exceptions`
  run in the Odin binary. `cdec check -A reference` and `-A all` stay in Python, because the
  Python side records the checkpoint in the project history.
- Every other command, the web viewer and the MCP tools stay in Python. They parse the code,
  analyze the tags and digest the locks with the Odin binary.

The two backends give the same models, issue keys and reports. One difference: the Odin port
digests Python locks as `py-ts/1`, the Python engines as `py-ast/1`. After a change of
backend, a Python lock reports `algo-mismatch`. Confirm that the body is unchanged, then run
`cdec check -A locks --force`. The C#, Odin, Lua and Julia digests are the same.

`CDEC_BACKEND=python|odin` overrides the setting for one shell or one CI job.
`CDEC_ODIN_BIN` names another Odin binary. The package ships the binary for Windows
(x86-64); on another platform `cdec set --backend odin` refuses until `CDEC_ODIN_BIN` names
one.

#### `cdec update-assets`

Refresh the bundled assets (Claude agents, language shims) in an existing project after
upgrading code-constraints. The agents here are the older Claude-only set; the current
agent configuration is the [hcm bundle](#cdec-hcm).

```
cdec update-assets [--project-root .] [--no-agents] [--no-shims] [--lang L]
```

`--lang` is auto-detected from `.cdec/rules.yaml` when omitted. Use `--no-agents` /
`--no-shims` to limit what is refreshed.

#### `cdec update`

Update the code-constraints installation itself in place (pull latest, re-sync deps, rebuild
the web UI). `--branch` targets a specific branch; `--no-frontend` skips the UI rebuild.

#### `cdec hcm`

code-constraints ships an [hcm](https://github.com/fleskovar/harness_config_manager) bundle
with the agent configuration: four skills, the `cdec-architect` subagent, the `/cdec-plan`
command and a context section. These commands give the bundle to hcm.

```
cdec hcm install [-t HARNESS]...
cdec hcm uninstall
cdec hcm init [--dev]
cdec hcm update [HCM UPDATE OPTIONS...]
```

| Command | What it does |
|---------|--------------|
| `cdec hcm install -t claude-code` | Installs the bundle of this environment into the current project, with `hcm install <bundle folder> --track source`. The project follows that folder, not the registry, so each project gets the bundle of its own `code-constraints` version. Run it with the `cdec` of the project `.venv`. With no `-t`, it points the harnesses that have the bundle at this folder (`hcm update --from`). After an upgrade, run `hcm update`. The command needs an hcm with `--track`. |
| `cdec hcm uninstall` | Removes the bundle from every harness of the current project. |
| `cdec hcm init` | Registers the bundle of this installation in the hcm registry. You can run it again at any time. The registry entry keeps its id. |
| `cdec hcm init --dev` | Registers the working copy in place, for the development of the bundle. hcm then reads each edit on the next `hcm update`. |
| `cdec hcm update` | Registers the bundle again, then runs `hcm update code-constraints` in the current folder. Run it after an upgrade of code-constraints. It sends its options to `hcm update`, for example `-t claude-code`, `-s user`, `--no-prompt` and `--dry-run`. |

`cdec hcm update` does not change a `--dev` registration. Both commands need the `hcm`
command on `PATH`. If it is not there, they print the install command and exit with code 1.
If an hcm command fails, they exit with the exit code of hcm.

The bundle does not copy the language shim. Use `cdec update-assets --lang L --no-agents`
for that.

#### `cdec apm`

These commands install the same agent files (skills, subagents, commands and the context
section) with [APM](https://github.com/microsoft/apm), the Agent Package Manager. The files
come from this installation, not from the network.

```
cdec apm install [-t TARGET]...
cdec apm uninstall
```

| Command | What it does |
|---------|--------------|
| `cdec apm install -t claude` | Runs `apm install` in the current folder, on the APM package in this installation (`code_constraints/cli/_assets/apm/code-constraints/`). It does not copy the package into the project. Run it with the `cdec` of the project `.venv`. It adds the `-t` targets to the targets of `apm.yml`. With no `-t`, it uses the targets of `apm.yml`, or else the harnesses that APM detects. Run it again after an upgrade of code-constraints. |
| `cdec apm uninstall` | Runs `apm uninstall` on the package. The package folder stays, because it is a part of the installed `cdec`. |

Both commands need the `apm` command on `PATH`. If an apm command fails, they exit with the
exit code of apm. An unknown target changes nothing in the project.

`apm.yml` records the path of the package: relative if the `.venv` is in the project, `~/…` if
`cdec` is below the home folder, and absolute in other cases. The path can be different on
another machine, so on a new clone run `cdec apm install`, not `apm install`. The command
replaces the path of another installation. It also replaces the package that versions up to
0.1.5 wrote to `.cdec_cache/apm/`, and deletes that folder. It refuses to run from the
temporary environment of `uvx` or `pipx run`.

To update the agent files of a project, upgrade code-constraints, then run `cdec apm install`
in the project. Commit `apm.yml` and `apm.lock.yaml`. If you changed a deployed file by hand,
APM keeps it, and it names the file in the output. To get the new version of that file, move
your copy to another folder and run the command again. If the path of the package changed too,
the command stops until you move the file. If the project uses the shim, also run
`cdec update-assets --no-agents`.

### 2.2 Parsing, rendering & diffing

#### `cdec parse`

Parse a source tree and write an XMI 2.1 file.

```
cdec parse PATH --lang L --out FILE.xmi
```

#### `cdec diff`

Diff two **git revisions** and emit an annotated XMI (added/removed/changed elements).
Checks both refs out into a temp dir, so your working tree is untouched.

```
cdec diff OLD_REF NEW_REF --lang L --out FILE.xmi [--repo .] [--subpath ""]
```

`--subpath` restricts parsing to one directory of each revision.

#### `cdec diff-vs-xmi`

Diff a freshly-parsed source tree against a **reference XMI** (the XMI is the *old*
side, the source is the *new* side).

```
cdec diff-vs-xmi REFERENCE_XMI SOURCE_PATH --lang L --out FILE.xmi
```

#### `cdec diff-xmi`

Diff two **existing XMI files** (e.g. CI artefacts from two branches) without re-parsing.

```
cdec diff-xmi OLD_XMI NEW_XMI --out FILE.xmi
```

#### `cdec convert`

Convert a model file between **XMI 2.1** and **editor JSON**. The direction is inferred
from the file extensions, so one command covers both ways.

```
cdec convert SRC DEST        # .xmi -> .json, or .json -> .xmi
```

The JSON shape is the same document the web editor and the proposal endpoint use. It is a
snake_case mirror of the internal model (packages → classes → attributes/operations, with
rule tags), which makes it far easier to author or edit by hand — or by an AI agent — than
XMI. Converting back produces standard XMI again.

> Every command that reads or writes a model file accepts **either** format. `parse --out
> model.json`, `reference set model.json` and `propose model.json` all
> work, so `convert` is only needed when you explicitly want the other representation on
> disk.

### 2.3 `cdec check` — the gate

Runs every rule in `.cdec/rules.yaml` and exits non-zero when violations remain after the
`exceptions:` list is applied. This is the only enforcement command; the rule types decide
what it actually does.

```
cdec check [--config .cdec] [--source DIR] [--lang L] [--rules-file NAME] \
           [--reference MODEL] [--base-ref REF] \
           [--repo .] [--fail-on error|warning|none] [--format human|json] \
           [--json-out FILE] [--log-out FILE] \
           [--automatic-exceptions WHAT] [--force] [--target GLOB] \
           [--bypass-locks] [--bypass-reason TEXT]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `--codebase` | every codebase | Check one codebase of the project. |
| `--config` | `.cdec` | The `.cdec/` folder, or the folder of one codebase. |
| `--source` | from `rules.yaml` | Override the source folders with one folder. |
| `--lang` | from `rules.yaml` | Override the language. |
| `--rules-file` | all of them | Run only the rules in these files from `.cdec/rules/`. Repeatable, or comma-separated. Short form `-R`. Needs the folder layout — see below. |
| `--reference` | from `rules.yaml` / `.cdec/reference.xmi` | Baseline model for `scope: diff` rules and for `reference-architecture`. |
| `--base-ref` | — | Use a git ref as the baseline instead of a stored model (parsed live). Wins over `--reference`. |
| `--repo` | `.` | Git repo root (only used with `--base-ref`). |
| `--fail-on` | `error` | Minimum severity that fails the run: `error \| warning \| none`. |
| `--format` | `human` | `human \| json` stdout format. |
| `--json-out` | from `rules.yaml` | Also write a JSON report to a file. |
| `--log-out` | from `rules.yaml` | Tee the human report to a file. That file is directly patchable — see [§2.4](#24-accepting-known-violations-cdec-exceptions). |
| `--automatic-exceptions` | — | Accept the current state instead of failing on it. See below. Repeatable, or comma-separated. Short form `-A`. |
| `--force` | off | With `--automatic-exceptions locks`, also re-baseline **changed** implementations and prune released entries; with `--automatic-exceptions effects`, accept **changed** effect signatures and drop missing ones. The privileged operation. |
| `--target` | every lock | With `--automatic-exceptions locks` or `effects`, limit the operation to the locked elements (or functions) that match these qualified-name globs. Repeatable, or comma-separated. Use it with `--force`, so that one approval accepts one change. |
| `--bypass-locks` | off | Report lock violations but do not fail on them. Prints an audit banner and sets `summary.bypassed`. |
| `--bypass-reason` | `""` | Why locks are being bypassed. Recorded in the output and the JSON report. |

Baseline resolution order: `--base-ref` → `--reference` → the `reference:` setting in
`rules.yaml` → `.cdec/reference.xmi`. Rules declared `scope: diff` are **skipped** (not
failed) when no baseline is available, and the report says so — a rule that could not run
must never look like one that passed.

#### A project with several codebases

`cdec check` runs on every codebase and prints one section for each. The exit code is the
worst one. `--format json` gives one report for each codebase:

```json
{"codebases": {"backend": {"summary": {}}, "frontend": {"summary": {}}}}
```

With one codebase, the output has no sections and no `codebases` key. The options that name
one model or one file need `--codebase` when there are several: `--source`, `--lang`,
`--reference`, `--rules-file`, `--json-out` and `--log-out`. The settings `output.json` and
`output.log` of each `rules.yaml` also work: each codebase then writes its own file.

#### Two rule layouts, and `--rules-file`

A project declares its laws in one of two layouts:

| Layout | Where the rules are | When to use it |
|---|---|---|
| single file | the `rules:` list in `.cdec/rules.yaml` | the default; fine for any number of laws |
| folder | `.cdec/rules/*.yaml`, one `rules:` list per file | when you want to run a subset: cheap checks per commit, the full set per release |

**The two never mix.** If `rules.yaml` declares a `rules:` list *and* `.cdec/rules/` holds
rule files, `cdec check` exits 2 and says so. Running one set and ignoring the other would
silently drop laws the team committed. An empty `rules:` list, or an empty folder, is not a
second layout — `cdec init` scaffolds both, and the project stays on the single file until
the first file lands in the folder.

Settings, `exceptions:` and `locks:` stay in `rules.yaml` in both layouts, because that is
the only file the tool writes. A file in the folder that carries anything but `rules:` is
rejected by name rather than ignored. So is one with no `rules:` list at all — a rule set
that did not load must never look like one that passed. Rule ids stay unique across files.

`--rules-file` picks documents out of the folder layout:

```bash
cdec check                          # every file in .cdec/rules/
cdec check --rules-file fast        # only .cdec/rules/fast.yaml
cdec check -R fast -R release       # two of them
cdec check -R fast,release          # the same, comma-separated
```

A name resolves with or without the `.yaml`. An unknown name fails the run and lists the
files that do exist.

Exception keys do not change with the selection. A key is derived from the identity of the
issue, never from the file its rule was configured in, so a violation accepted during a
full run stays accepted during a subset run.

#### `--automatic-exceptions` — accepting the current state

The counterweight to enforcement, and the thing that makes adoption on an existing codebase
possible. Each value accepts a different kind of "yes, this is fine":

| Value | Effect |
|---|---|
| `rules` | Grandfather every currently-reported violation into the `exceptions:` list. Only **new** violations of the same rule fail afterwards — the ratchet. |
| `locks` | Record digests for elements newly tagged `@locked`. Safe for anyone to run: without `--force` it only *adds*. |
| `effects` | Record the effect signatures of functions selected by an `effect-signature-lock` rule into `effect_locks:`. Without `--force` it only *adds*. |
| `spines` | Record the shape of the spines a `spine-lock` rule freezes (its `targets`, and every `@spine(locked=True)` function) into `spine_locks:`. Without `--force` it only *adds*; `--target GLOB` limits it to some functions. |
| `reference` | Re-snapshot `.cdec/reference.xmi` from the current source, and pin `.cdec/architecture.json` when an `architecture` rule is configured. |
| `all` | All five. |

Order is fixed and matters: `reference`, `locks`, `effects` and `spines` settle first, then the checks re-run,
and only what is *still* reported is grandfathered. The other way round would write
exceptions for issues the re-snapshot was about to erase.

**Lock violations are never grandfathered.** `--automatic-exceptions rules` reports them
and refuses; accepting a change to frozen code is `--automatic-exceptions locks --force`,
which leaves a reviewable ledger diff. Add `--target GLOB` to accept one element and not
every lock that drifted. See the privilege boundary below.

**Common flows**

```bash
# The CI gate
cdec check

# Pre-merge, against the target branch (parsed live, no stored model needed)
cdec check --base-ref origin/main --json-out report.json

# Adopting on an existing codebase: grandfather today's violations
cdec check --automatic-exceptions rules

# Record digests for newly @locked code
cdec check --automatic-exceptions locks

# Accept a deliberate architectural change
cdec check --automatic-exceptions reference
```

#### The source-reading rules

Three rule types re-read the code rather than the model. They are documented in full in the
[catalogue](RULES_CATALOGUE.md); what follows is what you need to operate them.

**`tag-conformance`** confirms the code obeys its constraint tags. It checks
`no-instantiation`, `factory`, `immutable` and `stateless` (body analysis) plus `sealed` (structural),
and consults no baseline or diff — the question is only what the code does right now.
`rules: [...]` narrows it to a subset of tags so a team can adopt them one at a time.
Available for **python, csharp, odin, lua and julia**; the other languages have no tag
syntax and the rule reports as skipped.

With `analysis: effects` (Python and C#), `tag-conformance` checks the tags against
the effect summaries of the behaviour model rather than the syntactic heuristic: it
follows calls through helpers, and it also checks `no-side-effects`, `pure` and
`effects`. Without the option the heuristic runs and `no-side-effects` is captured and
frozen but not checked. See [catalogue §8](RULES_CATALOGUE.md#8--behavioural-rules-the-effects-engine).

**`implementation-locks`** freezes the *body* of a class or function so it cannot change
without an explicit, reviewable re-baseline. Identity is **AST-derived, not line-based**:
inserting code above a locked function, reformatting it, renaming a local variable, or
editing a comment never trips the lock. Any semantic change does.

Declare intent in the source with `@locked` / `[Locked]` / `@cdec locked`, then record the
approved digest with `cdec check --automatic-exceptions locks`. Available for **python,
csharp, odin, lua and julia** — the languages with an AST fingerprinter. TypeScript and
Svelte are refused **by name**, so the rule reports as skipped rather than "nothing locked".

It catches five distinct failures, each reported with its own kind:

| Kind | Headline | Meaning |
|---|---|---|
| `changed` | frozen implementation changed | The body's digest no longer matches the ledger. |
| `missing` | declared `@locked` but not baselined | An element is tagged `@locked` but was never recorded. |
| `removed` | frozen element no longer exists | A locked element was deleted or renamed. |
| `unlocked` | `@locked` tag was removed | The tag was deleted while the ledger entry remains. |
| `algo-mismatch` | digest algorithm changed | The ledger was written by a different fingerprinter — re-baseline required. |

These are the `rule` values in the JSON report, so CI can branch on them.

**The privilege boundary.** `cdec check --automatic-exceptions locks` freely *adds* locks
for newly tagged elements, so it is safe for anyone to run and can never erase evidence
that frozen code changed. Accepting a change to already-locked code — or pruning an entry
whose tag was deleted — requires `--force`, which shows up as a reviewable diff on the
`locks:` section of `.cdec/rules.yaml`:

```bash
cdec check --automatic-exceptions locks           # safe: only adds new locks
cdec check --automatic-exceptions locks --force   # privileged: accepts every change
cdec check --automatic-exceptions locks --target orders.Receipt.formatted --force
                                                  # privileged: accepts that one change
```

Gate `.cdec/rules.yaml` with a CODEOWNERS entry to keep re-baselining a lead-only action.
`cdec exceptions allow` refuses an `L-` key for the same reason, and prints that command
instead.

**Bypass** is `--bypass-locks` (or `CDEC_LOCK_BYPASS=1`). It still collects violations and
prints an audit banner, and sets `summary.bypassed` in the JSON report so CI can reject
bypassed runs rather than silently accepting them.

**Target identity.** Classes use the UML qualified name (`orders.Receipt`); module-level
Python functions additionally carry the module stem (`orders.billing.compute_tax`), since
two modules in a package may define the same name. Same-named siblings — overloads,
`@property` + its setter — are **grouped into one target**, so adding an overload to a
locked name is itself a violation.

**`reference-architecture`** fails on every structural deviation from the reference model.
See [§1](#frozen-members-vs-reference-architecture) for what it catches that the diff-based
rules cannot, and `cdec reference` in [§2.5](#25-the-reference-model-cdec-reference) for
authoring the model it gates against.

#### Inspecting what is lockable

```
cdec locks [SOURCE] [--lang L] [--config .cdec] [--all] [--json]
```

Read-only. Shows what is frozen and whether each entry still matches; `--all` also lists
every *lockable* element, so you can see what you could freeze before you tag it.
The exit code is 0 also when a lock does not match. It is 2 for a language with no lock
support and for a `rules.yaml` that does not load.
Verification is `cdec check`; recording is `cdec check --automatic-exceptions locks`.

#### Finding code that does the same job

```
cdec abstractions [SOURCE] [--lang L] [--threshold 0.8] [--min-tokens 40]
                  [--kind function|method|class ...] [--verdict V ...] [--format text|json]
                  [--config .cdec]
```

Read-only. Reports the functions, methods and classes that are candidates for one shared
abstraction, for every supported language. Each pair has a score, a verdict (`equivalent`,
`guard-extension`, `parameterizable`, `effect-mismatch`, `different`, `structural`), the
reason why the pair was compared, one note for each difference and a refactor hint. The
summary line goes to stderr. To gate on the pairs, add an `abstraction-candidates` rule:
`cdec check` then reports each pair with a stable `V-` key, and `cdec check -A rules`
accepts the pairs of today. The method is in [ABSTRACTION_CANDIDATES.md](ABSTRACTION_CANDIDATES.md).

#### Retired commands

`cdec enforce`, the `cdec lock` group, `cdec reference test` and `cdec reference update`
were separate gates with separate reports and separate exit codes. They are rule types now.
The old commands still exist as hidden stubs that print where the behaviour went:

| Old command | Now |
|---|---|
| `cdec enforce` | the `tag-conformance` rule, run by `cdec check` |
| `cdec lock check` | the `implementation-locks` rule, run by `cdec check` |
| `cdec lock set` | `cdec check --automatic-exceptions locks` |
| `cdec lock set --force` | `cdec check --automatic-exceptions locks --force` |
| `cdec lock set --target X --force` | `cdec check --automatic-exceptions locks --target X --force` |
| `cdec lock list` | `cdec locks` |
| `cdec lock remove` | delete the `@locked` tag, then `--automatic-exceptions locks --force` |
| `cdec reference test` | the `reference-architecture` rule, run by `cdec check` |
| `cdec reference update` | `cdec check --automatic-exceptions reference` |
| `cdec check --update-baseline` | `cdec check --automatic-exceptions rules` |
| `cdec check --update-reference` | `cdec check --automatic-exceptions reference` |
| `cdec check --enforce` | `cdec check` (add a `tag-conformance` rule) |
| `cdec baseline …` | `cdec exceptions …` (the old name still works, hidden) |

### 2.4 Accepting known violations (`cdec exceptions`)

Enforcement that can only ever say *no* gets switched off. `cdec exceptions` is the other
half of the loop: read the report, decide which issues are acceptable, record the decision
**with a reason** in the `exceptions:` section of `.cdec/rules.yaml`, and keep moving. The recorded decision is a
committed, reviewable diff — and it can be withdrawn later.

**Every issue prints a stable key.**

```
[no-new-classes] (error)
  - [V-DD3EA5B2] animals.Cat — animals/cat.py:1: New class 'animals.Cat' was added.
```

| Prefix | Reported by | Acceptable as an exception |
|--------|-------------|----------------------------|
| `V-` | a model rule (drift, dependencies, naming, shape) | yes |
| `F-` | `tag-conformance` | yes |
| `L-` | `implementation-locks` | **no** — see below |
| `R-` | `reference-architecture` | yes |
| `T-` | a trait declared in the code and in `.cdec/rules.yaml` with different options (`traits:`) | **no** — fix one side; cdec does not choose |

The key is a hash of *what* the issue is (which kind of rule, the element, a
discriminator), never of *where* it is, and never of which `rules.yaml` entry surfaced it.
So re-running over unchanged code always yields the same key; inserting lines above the
offending element does not change it; and renaming the rule entry does not either. The flip
side is deliberate: a key names an equivalence class, so two identical violations of one
rule on one element share a key and one exception covers both.

#### Two ways in

**By file** — the review path, for a batch of issues:

```bash
cdec exceptions review --out review.txt   # one markable line per issue
#  …edit review.txt, adding [ALLOW] to the lines you accept…
cdec exceptions patch --file review.txt
```

A marked line looks like this; the marker can go anywhere on the line, and
`[ALLOW: reason]` records why:

```
- [ALLOW: legacy, tracked in ARCH-42] [V-DD3EA5B2] [error] [no-new-classes] [animals/cat.py:1] animals.Cat: New class 'animals.Cat' was added.
```

`cdec check --log-out report.txt` output works as a patch file too — the parser only needs
a marker and a key on the same line, so any text file will do. A `#` at the start of a line
comments it out, which is how you cancel a decision without deleting the evidence.

**By key** — the one-liner / agent path:

```bash
cdec exceptions allow V-DD3EA5B2 --reason "agreed in ARCH-42"
cdec exceptions allow V-DD3EA5B2 F-5BBDCC93        # several at once
```

`--format json` on `cdec check` and `cdec exceptions review` both emit the keys, so an
agent or an MCP server can go report → decision → `allow` without parsing prose.

#### Subcommands

```
cdec exceptions review [--config .cdec] [--out FILE] [--all] [--format text|json] \
                     [--source DIR] [--reference XMI] [--base-ref REF] [--repo .]
cdec exceptions patch  --file FILE|-  [--reason TEXT] [--dry-run] [--ignore-unknown] …
cdec exceptions allow  KEY...         [--reason TEXT] [--dry-run] …
cdec exceptions remove KEY...         [--dry-run]
cdec exceptions list   [--engine check|enforce|reference] [--format human|json]
cdec exceptions prune  [--dry-run]
```

| Command | What it does |
|---------|--------------|
| `review` | Writes every current issue as one markable line. `--all` includes already-accepted ones (mark them `[REMOVE]` to withdraw). |
| `patch` | Applies the `[ALLOW]` / `[REMOVE]` marks in a file. `--file -` reads stdin. |
| `allow` | Accepts issues named by key. |
| `remove` | Withdraws exceptions by key, so the issue blocks again. Needs no source parse. |
| `list` | Shows what is accepted, with reason, date, and who granted it. |
| `prune` | Drops exceptions whose issue no longer occurs — a stale one silently pre-approves a *future* violation of the same rule on the same element. Only prunes engines whose rules actually ran. |

`review`, `patch`, `allow`, and `prune` re-run the rules, and take the same
baseline-resolution options as `cdec check` (`--source`, `--reference`, `--base-ref`,
`--repo`). Pass the same ones you passed to `check`, or the keys won't line up.

`cdec baseline` is a hidden alias for this group, kept so scripts written against the old
name keep working.

**A key that matches no current issue is an error, not a no-op** (exit `1`), because it
almost always means the report being quoted is stale. `--ignore-unknown` downgrades that on
`patch`.

#### Locks are not acceptable as exceptions

`implementation-locks` violations appear in the report with an `L-` key, but
`cdec exceptions allow` refuses them and prints the privileged command instead:

```
cdec check --automatic-exceptions locks --force
```

That form accepts every lock that drifted. To accept only the change that was approved,
name the element: `cdec check --automatic-exceptions locks --target <element> --force`.

`--automatic-exceptions rules` refuses them too, and says which ones it would not
grandfather. That is by design. Accepting a changed frozen implementation is meant to
produce a reviewable diff on the `locks:` section of `.cdec/rules.yaml` behind a CODEOWNERS
entry; routing it through the ordinary exceptions list would quietly undo that guarantee.

### 2.5 The reference model (`cdec reference`)

The `reference-architecture` rule gates against a stored model, and every `scope: diff`
rule uses the same model as its baseline. These commands **author and visualise** that
model; checking against it is `cdec check`.

Both subcommands resolve their inputs from **explicit arguments with a `.cdec/`
fallback**: `SOURCE` falls back to the `source:` setting, `--lang` to `language:` (then
auto-detection), and `--reference` to `.cdec/reference.xmi`.

There are two ways to produce a reference model, and the difference is the point:

| Command | Meaning |
|---|---|
| `cdec check --automatic-exceptions reference` | "Snapshot **what the code is**." — accept a change that already happened. |
| `cdec reference set MODEL` | "Declare **what the code should become**." — accept a design. |

#### `cdec reference set`

Promote an **authored** model file (hand-written or agent-written, `.json` or `.xmi`) to be
the project's reference. This is the "accept the proposal" step of the design loop.

```
cdec reference set MODEL [--reference MODEL] [--config .cdec] [--title TEXT] [-m TEXT]
```

The project history records the model as a goal. `--title` is the name of the goal
(default: the file name). `-m` / `--message` is the reason for it.

After it runs, `cdec check` immediately starts constraining development against the target
architecture. Because the target usually contains classes that do not exist yet,
`cdec reference show` renders them as green "still to build".

#### `cdec reference show`

Parse the current code, diff it against the reference, and open the web viewer straight to
the diff — added/removed/changed elements highlighted, with the change walkthrough
populated.

The later state is the new side. A **goal** (`cdec reference set`) is ahead of the code, so
elements that only the goal has show as green additions ("the code still needs to grow
this"). A **snapshot** (`-A reference`, `cdec init`) is behind the code, so elements that the
code gained since the snapshot show as green additions.

```
cdec reference show [SOURCE] [--reference MODEL] [--lang L] [--config .cdec] \
                    [--host 127.0.0.1] [--port 8765]
```

#### Snapshotting from the code

```
cdec check --automatic-exceptions reference [--source DIR] [--reference MODEL] [--config .cdec] [-m TEXT]
```

Re-parses the source and writes the model. The command does not need a
`reference-architecture` rule: the reference is also the baseline of every `scope: diff`
rule. The project history records the snapshot as a checkpoint, with the text of `-m` as
the note. An open goal closes. `cdec init` takes the first snapshot for you, so
most projects only run this when a reviewer has approved an architectural change — and the
regenerated `reference.xmi` belongs in the same pull request as the code that caused it,
because that is what makes the delta reviewable.

### 2.6 Web viewer

#### `cdec ui`

Start the FastAPI + Svelte viewer (default `http://127.0.0.1:8765`) and open it in the
default browser. Pass `--no-browser` to start the viewer only, for example in a
background process or on a machine with no display.

```
cdec ui [--host 127.0.0.1] [--port 8765] [--no-browser] [--until-sent]
```

The viewer runs until you stop it with Ctrl+C. With `--until-sent` it stops when the user sends
the answers of a review to the agent. A viewer that `cdec show` or the MCP server starts in the
background does this, because no terminal shows it.

`cdec serve` is the old name of this command. It still works as a hidden alias.

**Open in editor** in the menu of a class uses VS Code when VS Code is installed, for every
file type. Without VS Code, the viewer uses the application of the desktop for the file
type. `CDEC_EDITOR` sets a different command. `{file}` and `{line}` are replaced with the
file and the line of the class, for example `vim +{line} {file}`.

The viewer creates a `.cdec_cache/` folder in the directory where you start it. The folder
holds the parse cache, the list of recent paths (`recent.json`) and the views of each path
(`<project>/views/*.json`). The viewer saves a view while you work. The folder contains a
`.gitignore`, so git ignores it. It is safe to delete: you lose the recent list and the
views, not your code.

> Port 8000 is reserved by Windows `http.sys` on some machines; 8765 is the default for
> that reason. Change with `--port`.

`cdec ui` needs no argument. What opens depends on the folder that you start it in:

| The folder | The viewer opens |
|---|---|
| A cdec project with one codebase | The **Project** page. |
| A cdec project with several codebases | The overview: each codebase with its folders, its number of classes and the result of its check. |
| No cdec project | The home page, with the question "Set up a cdec project in this folder?". |

A sub-folder of a project opens the project. The list at the top of the window goes to another
codebase, and **All codebases…** goes back to the overview. **code-constraints** at the top left opens the home page. It
offers four ways to start:

| Choice | Result |
|---|---|
| **This folder** | The folder that the command ran in: **Open the project**, or **Set up this folder…**. The setup asks for the folders with the code, the language and a name. |
| **Open a folder** | A path that you type, or choose with **Browse…**. The viewer detects the language. |
| **Recent folders** | The folders that the viewer opened before, each with its saved views. |
| **Open a model file** | A `.xmi` or `.json` model file, with no source code. A second file gives a comparison. |

The viewer has these pages for an open folder:

| Page | Purpose |
|---|---|
| **Project** | The overview of the project: one card for the proposals to review, the diagrams of the code, the snapshots, the plans, the walkthroughs, the saved views, the rules and the reference. For a folder with no `.cdec/` folder, it creates the project config. A folder opens on this page. |
| **Diagrams** | One diagram of one model, with no comparison. The tree on the left has every model (the code of today, the reference, the snapshots, the plans), and under each model the diagrams that it has: class, package, spines, sequences, activities, components and architecture. Under each class diagram are its views: the **Default view** with every class, and the saved views of `.cdec/views/`. **Save view…** saves the classes that show and their places. In **Edit** mode, **Save as plan** keeps the edited diagram as a plan, and **Set as goal…** writes it to `.cdec/reference.xmi` and records a goal. |
| **Compare** | What changed between two models. **Original** is the earlier model and **New** the later one. **Original / Changes / New** switches between the two models and their differences. |
| **Diagrams**, the behaviour diagrams | What the code does, drawn as `cdec esd`, `cdec components` and `cdec architecture` draw it. **Spines**: every function of the behaviour model (filter by name, by "writes", by "calls something unresolved"); the execution spine of the one you pick, with pan and zoom. Click a step for its effects and their provenance, and for **Open its spine** on a call to a known function; click a lane for its type; click a hazard to mark the steps it spans. **Show … on the class diagram** opens the class on the class diagram. With trace files in `.cdec/traces/`, **Traces** lays them over the spine (`--traces`) and lists the disagreements. **Components**: the component view of a scope (`all`, `subsystem:`, `context:`, `lane:`, `neighbourhood:`); click a component for its edges, an edge for the functions and lines behind it. **Architecture**: containers, topics, data stores and external systems against `.cdec/architecture.yaml` and the baseline, with the findings; click a finding to mark its relation, a relation for its evidence. **Watched spines** (functions tagged `@spine`) come first in the list, with the state of their lock. **From the class diagram**: right-click a method for *Execution spine* or *Components around it*; right-click a class for *Component diagram* (the class and its neighbours, scope `component:`), *Solution architecture* (the container that holds its file selected) or *Spines of its methods*. **Keep and compare**: above a diagram of the code of today, *Save to view* adds it to a saved view of `.cdec/views/` (a new one or one that exists). The view keeps no copy: it names a snapshot of the code of now, and the snapshot keeps the diagram, the commit and the time. A snapshot that a view names cannot be deleted. A diagram shows alone until you ask for a comparison. *Compare with…* picks an older version: the snapshot of a view, another snapshot, a recent commit or any git revision. The changes are marked on the drawing (green added, amber changed, red removed) and listed; *Show the older version* draws the old one with what went away. *View* lists the diagrams a view keeps; one click opens each against its snapshot, and *Record all again* takes a snapshot of the code of now as the new baseline. Spine and Components need a language of the behaviour model; Architecture works for any repository. The page writes only to `.cdec/views/` and `.cdec/snapshots/`, and only when you save. |
| **Rules** | What the project demands, in three tabs. **Rules**: each entry of `rules.yaml`, with its severity, **Change…** and **Remove**. **Constraints in the code**: each constraint tag, with the class or the method that has it. **Locks**: each locked element with the state of its digest. |
| **Checks** | `cdec check`, in two tabs. **Run cdec check**: the options of the CLI (**Fail on**, the rule files, the baseline, the bypass of the locks), the command line, the verdict and the exit code, the issues to filter and group, and the change since the run before. Each issue has **Diagram**, **Editor** (the file at the line) and **Accept…**. **Text output** is the text of the CLI; **Download JSON** is `--format json`. **Accepted issues**: the `exceptions:` list, with **Withdraw** and the removal of stale entries. |
| **Timeline** | How the project came here and where it goes. The snapshots of `.cdec/snapshots/` are on one line, oldest first from the epoch; the newest is the code of today. Two lanes above the line mark the changes of the rules and of the locks. Each plan (a proposal) is a branch below the line, from the snapshot that it starts from to the snapshot where the code reached it. A step shows its diagrams, its comparisons and its actions: rename, delete, set the epoch, go back, start a plan. The lock of a plan makes the plan the goal, the rule `locked-plan` makes `cdec check` fail until the code matches it, and a Stop hook in `.claude/settings.local.json` makes Claude Code run `cdec check` before it ends a turn. |
| **Library** | Every asset of the project, by kind: the proposals to review, the snapshots, the plans, the walkthroughs, the saved views, the model files and the decision log of `.cdec/history/`. Open, rename or delete each one. It marks the snapshots that are outdated: of another language or of other code folders than the project has now. |
| **Options** | A tree: each codebase with its language, code folders, analysis engine and reference; then the automatic checks (the agent hook, CI) and the data of the project. |

A page names a model in one of these ways: the code of today, the target (the reference
model), a proposal, a step of the timeline, a git revision, a model file in `.cdec/`, or a
model file that you add (`.xmi` or `.json`). The
**Diagrams** page shows one model, and the **Compare** page the change between two. The **Checks** page runs the
rules on one model against another.

The **Checks** page and the CLI call one library function (`lint.pipeline.run_check`),
so the page and `cdec check` give the same JSON report and the same exit code. A test
compares the two. The page writes nothing: `--automatic-exceptions`, `--json-out` and
`--log-out` stay on the command line. Only the run of the code against the reference
accepts an issue. With a model in **Check**, the rules that read source code
(`tag-conformance`, `implementation-locks`, `reference-architecture`) do not run, the
page says so, and there is no command line for the run.

A rule that the viewer turns on, changes or removes is an entry of the timeline, of the
kind `rules`. A rule that you change by hand in `rules.yaml` shows in the next entry.

Each task of the CLI has a place in the viewer:

| Task | Where | The command it runs |
|---|---|---|
| Open a project | Home: **This folder**, **Open a folder** (with **Browse…**), **Recent folders** | `cdec ui parse PATH` |
| Open a model file, or compare two model files | Home: **Open a model file** | `cdec diff-xmi` |
| Set up a project | The question at the start, or Home: **Set up this folder…** | `cdec init` |
| Change the language | **Options**, **Language** | an edit of `language:` |
| Choose the folders with the code | **Options**, **Code folders**, **Change…** | an edit of `source:` and `scopes:` |
| Add a codebase | **Options** or the overview, **Add a codebase…** | `cdec codebase add` |
| See the state of every codebase | The list at the top, **All codebases…** | `cdec check`, `cdec codebase list` |
| Choose the analysis backend | **Options**, **Analysis engine** | `cdec set --backend odin` |
| Fold the files of an older cdec into `rules.yaml` | **Options**, **Data and files** | `cdec init --migrate` |
| Add a rule | **Add a rule** wizard: choose, fill in a form, try it on the code of today, turn it on | an edit of `rules:`, then `cdec exceptions allow` for the issues that you accept |
| Change or remove a rule, change a severity | **Rules** | an edit of `rules:` |
| See the constraint tags of the code | **Rules**, **Constraints in the code** | none: the tags are in the model |
| Put a constraint tag on a class or a method | **Put a constraint on a class** wizard | none: it gives the line to paste, then parses the code again to confirm the tag |
| Copy the shim file | the tag wizard | `cdec update-assets --no-agents` |
| Record new locks, accept a change to locked code | **Rules**, **Locks** | `cdec check -A locks`, `cdec check -A locks --force --target …` |
| Find code that does the same job | **Add a rule** wizard, **Find code that does the same job**, try it on the code of today | `cdec abstractions` |
| Run the check, see why it fails | **Checks**, **▶ Run cdec check** | `cdec check`, `--fail-on`, `--rules-file`, `--bypass-locks` |
| Check the code against a snapshot or a git revision | **Checks**, **More options**, **against** | `cdec check --reference FILE`, `cdec check --base-ref REV` |
| Check a target model or a snapshot with the rules | **Checks**, **More options**, **Check** | none: only the viewer does this |
| Accept one issue, or all open issues | **Checks** | `cdec exceptions allow`, `cdec check -A rules` |
| Withdraw an accepted issue, remove the stale ones | **Checks**, **Accepted issues** | `cdec exceptions remove`, `cdec exceptions prune` |
| Plan a change | **Diagrams**, **Edit**, **Set as goal…** | `cdec reference set` |
| Show a model alone, with each diagram that it has | **Diagrams**, the tree | `cdec info MODEL`, `cdec reference show` |
| Compare two models | **Compare**, **Original** and **New** | `cdec diff`, `cdec diff-vs-xmi`, `cdec diff-xmi` |
| See the code against the goal | **Project**, **Reference**, **Compare it with the code** | `cdec reference show` |
| See the rules that were on at each step | **Library**, **Decision log** | `cdec history` |
| Record progress | **Project** or **Timeline**, **Take a snapshot** | `cdec snapshot take`; `cdec history add` (a checkpoint of the decision log) |
| See the snapshots and the plans | **Library** or **Timeline** | `cdec timeline` |
| Rename or delete a snapshot | **Library**, **Timeline**, or a right click in the tree of **Diagrams** | `cdec snapshot rename`, `cdec snapshot delete` |
| Set the epoch | **Timeline**, right-click a snapshot | `cdec snapshot epoch` |
| Add or edit a plan | **Project**, **New plan…**; **Timeline**, the snapshot or the plan; **Diagrams**, **Edit**, **Save as plan** | `cdec propose MODEL`, `cdec plan set`, `cdec design --from snapshot:ID` |
| Accept or dismiss a waiting plan | **Project** or **Library**, **To review**, or the last page of a walkthrough | `cdec plan accept`, `cdec plan dismiss` |
| Discuss diagrams with an agent | **Review** (it shows after the first `cdec show`) | `cdec show`, `cdec comments` |
| Keep an explanation as a document | **Review**, **Save** | `cdec walkthrough save` |
| Find, open or delete an earlier explanation | **Library**, **Walkthroughs** | `cdec walkthrough list`, `cdec walkthrough open`; to delete one, remove its file |
| Delete a plan | **Library** or **Timeline** | `cdec plan delete` |
| Go back to a snapshot, or restart the timeline | **Timeline**, **Go back to here…** or **Restart the timeline…** | `cdec timeline rollback`, `cdec timeline restart` |
| Lock a plan for the coding agent | **Timeline**, the plan, **Lock the plan…** | `cdec plan lock`, `cdec plan unlock` |
| Turn the agent hook on or off | **Options**, **Automatic checks**, or **Checks** | `cdec agent-hook on`, `cdec agent-hook off` |
| Accept the code as the reference | **Accept the code as the reference** wizard | `cdec check -A reference` |
| See what a function does: its steps, lanes, waits and hazards | **Diagrams**, **Spines** | `cdec esd FUNCTION` |
| Lay recorded traces over a spine or the architecture | **Diagrams**, a spine or **Architecture**, **Traces** | `cdec esd --traces`, `cdec architecture --traces`, `cdec traces` |
| See which components read, write, call and hold which | **Diagrams**, **Components** | `cdec components --scope …` |
| See the services, stores, topics and external systems | **Diagrams**, **Architecture** | `cdec architecture` |
| Run the check in CI, set up a coding agent | **Options**, **Automatic checks**, **Set up the automatic check…** | writes `cdec-ci.sh` / `cdec-ci.bat`; shows the CI, pre-commit, hcm and MCP texts |

The wizards:

- **Add a rule** / **Change a rule**. A form with one field for each option of the rule.
  A name field suggests the classes and the packages of the project. **Edit as text**
  shows the YAML of the entry. **Try it** runs the draft on the code of today and writes
  nothing. The last step adds the rule, and can accept the reported issues.
- **Put a constraint on a class**. Choose a class or a method, then a tag. The wizard
  gives the import and the tag in the syntax of the language, opens the file in the
  editor, and copies the shim file. **Check it** parses the code again: the wizard
  continues only when cdec sees the tag. The last step turns on the rule that enforces
  the tag.
- **Accept the code as the reference**. It lists the classes that join, leave and change
  in the reference, then asks for a name and a reason. An open goal closes.
- **Run the check automatically**. The texts for GitHub Actions, GitLab CI and pre-commit,
  the two CI scripts, and the setup of the agent bundle and of the MCP server.

The pages and the wizards that write into `.cdec/` accept requests from this machine only.
The folder browser has the same limit. They change the `rules:` list only when the rules
are in `rules.yaml`: the tool does not write into `.cdec/rules/`.

#### `cdec ui parse`

Shortcut: parse a tree and open the browser directly to its class diagram. Language is
auto-detected when `--lang` is omitted. The viewer continues the view that the path was
last seen in. A path that is new to this folder gets the view `Untitled 1`.

```
cdec ui parse [PATH] [--lang L] [--codebase NAME] [--host 127.0.0.1] [--port 8765]
```

#### `cdec propose`

Put a **proposed** architecture up for review, diffed against a baseline. This is the
interactive half of the design loop: green = still to build, red = to be removed.

```
cdec propose MODEL [--source DIR] [--lang L] [--config .cdec] \
             [--against source|reference|none] [--focus A,B] \
             [--host 127.0.0.1] [--port 8765] [--no-browser]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `MODEL` | — | Proposed architecture (`.json` is easiest to author). |
| `--source` | `scopes.proposals`, then `source` | Source tree the proposal is for. |
| `--lang` | from config / auto | Language. |
| `--against` | `source` | Baseline: `source` (current code) · `reference` (`.cdec/reference.xmi`) · `none`. |
| `--focus` | — | Comma-separated qualified class names; the viewer pre-filters to these. |
| `--no-browser` | off | Open no tab and start no viewer. The command returns at once. |

**Every proposal is saved in `.cdec/proposals/`.** The project in `cdec ui` then shows that
it waits for a review, also when no viewer ran at the time of the push. A second push of one
file replaces the first. A file that an agent writes directly into the folder counts too.
**Set as goal…** and **Dismiss** in the viewer move the file to `.cdec/proposals/reviewed/`, and so does
the decision on the last page of a walkthrough. `cdec reference set` does the same for the proposal of
that file. A model that was accepted does not wait again when you propose it with no change.

**Re-running `propose` refreshes an already-open viewer tab in place** — no new tabs, no
manual reload — which is what makes it usable as a conversation loop: edit the model,
re-propose, discuss, repeat. If a `cdec ui` instance is already listening on the port it
is reused. If none runs, a server is started (blocking) with the proposal pre-loaded, unless
you pass `--no-browser`.

Once the design is agreed, freeze it with `cdec reference set MODEL`.

#### `cdec show`

Open the browser on a walkthrough. Each step has a story on the left and a diagram on the right. The
story has texts and extracts of the source, in the order of `note`. The page shows one step at a time,
with no other tools. The user selects **Next**, and can write a comment. The last page asks for the
answer to the whole walkthrough, and sends it to the agent. When the steps show a proposal that waits,
the user also approves or dismisses it there. An approval makes the proposal the goal.

```
cdec show FILE [--step N] [--no-browser] [--config .cdec] [--host 127.0.0.1] [--port 8765]
```

`FILE` is YAML or JSON. `-` reads stdin.

```yaml
title: Split billing
steps:
  - diagram: class
    model: proposal:target.json
    focus: [billing.Invoice.settle, billing.TaxPolicy]
    highlight: [billing.TaxPolicy, billing.Invoice.settle]
    note:                                # texts and extracts, in the order of the page
      - "`Invoice.settle` computes the amount to pay. Today it also knows the tax rate:"
      - symbol: billing.Invoice.settle
        mark: ["amount * 1.21"]
      - "The rate in `amount * 1.21` changes by region. `TaxPolicy` is new, and it holds the rate:"
      - symbol: billing.TaxPolicy.rate
        file: src/billing.py
        text: |                          # planned code: it is not in the source yet
          def rate(self, region: str) -> float:
              return self.rates[region]
  - highlight: [Invoice -> TaxPolicy]    # no `diagram`: stay on the one before
    note: "`TaxPolicy` does not know `Invoice`."
  - diagram: spine
    target: billing.Invoice.settle
  - diagram: components                  # the map: `shop` and `reports` are packages, one box each
    model: proposal:target.json
    focus: [billing.Invoice, billing.TaxPolicy, shop, reports]
    highlight: [Invoice -> TaxPolicy, shop]
    note: "`shop` talks to `Invoice` only. It does not know `TaxPolicy`."
```

| Key of a step | Default | Meaning |
|--------|---------|---------|
| `diagram` | — | `class`, `package`, `activity`, `sequence`: a model. `spine`, `components`, `architecture`: what the code does. `components` also shows how the parts of a plan fit together. `code`: no diagram, the story fills the page. Not given: the diagram of the step before, and the step has `title`, `note`, `highlight` and `see` only. |
| `title` | — | A short name. |
| `note` | — | A text, or a list of texts and extracts of the source. An empty line starts a new paragraph. Backticks mark a name of the code. No other Markdown renders. See below for an extract. |
| `highlight` | — | The elements to mark, by the names on the diagram. See below. |
| `model` | `code` | `code`, `reference`, `proposal:NAME`, `snapshot:ID`, `history:ID` or `git:REF`. |
| `against` | the baseline of a proposal, else none | The older model, for the diff colours. |
| `target` | — | `sequence`, `activity`: its name. `spine`: the function. `components`: the scope, as in `cdec components --scope` (nothing: all). `architecture`: a source file. |
| `focus` | the highlighted and the changed classes, and the ones next to them, when the model has more than 20 | `class`: show these classes and hide the others. `pkg.Class.member` shows only that member of the class. When a later step adds names, the classes that are there keep their place. `components`: show these boxes. See below. |
| `lines` | `effects` for `model: code`, else `structure` | `components` only. `effects`: who calls, creates, reads and writes whom (code in Python, C# or TypeScript). `structure`: who holds, uses and inherits from whom (each model and each language). |
| `see` | — | Earlier decisions that the step builds on: a list of saved walkthroughs (`ID`, or `ID#3` for a step) and entries of the decision log (`history:ID`). The user selects one to open it. |

`replaces: ID`, next to `title`, says that this walkthrough replaces a saved one.

**The map of a design.** A `components` step with a `focus` shows how a design fits in the system. A name
in `focus` is a class, a field, a resource or a **package**. A package is one box: the classes in it are
folded into it, and their lines become its lines. A class that `focus` also names keeps its own box. Use
`lines: structure` on `model: code` to compare the map of today with the map of a proposal.

Names for `highlight`. `A -> B` is a line on each diagram that has lines.

| Diagram | Name |
|--------|---------|
| `class` | `pkg.Class`, or `pkg.Class.member` for an attribute or a method. The short class name works too. `A -> B` goes in the direction of the dependency: `Child -> Base`. |
| `package` | The package. |
| `sequence` | A lifeline, a message, or the label of a frame. `A -> B` marks each message from A to B. |
| `activity` | The text of a node. |
| `spine` | A step id (`s3`, from `cdec esd`), the text of a step, or a lane. |
| `components`, `architecture` | The id or the label of a component or a container. |

**Colours.** A name in backticks gets one colour in the text, on the diagram and in the code, when
`highlight`, a `mark` or the `symbol` of an extract has the same name. There are 5 colours for a step.

An extract in `note` has these keys. The older form, with a `code` list next to a text `note`, is the same as a
`note` that has the text first and then the extracts.

| Key | Meaning |
|--------|---------|
| `symbol` | A function, a method or a class, in each supported language. `Class.method` is enough when it is the only one. With `file`, the symbol of that file, also in another codebase. Tags and comments directly above it belong to it. |
| `file` | A text file of the project, relative to the project folder. With no `lines` it shows the text around the marks. |
| `lines` | The lines of `file`: `12` or `12-40`. |
| `mark` | A list of texts to mark, copied from the code. The white space does not count. `a ... b` marks all from `a` to `b`. `text -> X` also links the text to the extract `X` of the same step (its symbol or its file): the two get the same number. |
| `at` | `code` (the default), or `git:REF` for the text at a revision. The same symbol two times gives before and after. Two extracts in a row are side by side when the page has room. |
| `text` | Code that does not exist yet. `file` is then the file that will hold it, and `symbol` its name. The page shows it as **planned**. A `mark` works in it too. |

The server keeps the text in the review, so the page shows what the agent explained, also after an
edit. Run `cdec show` again to refresh it. A long extract hides the lines that are far from a mark.
The limit is 300 lines. The tool finds the marked text, but it does not prove that a link between two extracts is a call.

The command also warns about a walkthrough that a reader cannot follow:

- A paragraph above 90 words, a file above 20 steps, a step above 5 extracts or 5 colours, and an extract
  above 30 lines with no mark.
- A class diagram above 20 classes, a map of components above 20 boxes with no `focus`, and a large
  behaviour diagram with no `highlight`.
- A walkthrough of 5 steps or more with no map of the parts. This one is advice.
- A text that names a class in common words ("the chase handler") and not as `ChaseHandler`. An exact
  class name with no backticks gets them from the tool.
- An element or a text that a step marks and does not name.
- A class or a member that a diagram shows as removed or new, and that no text names.

The command checks each step. If one shows nothing, the command shows none of them, gives the
names that exist, and exits 1. It starts a viewer in the background when none runs, and it
always returns. It opens a tab only when no tab shows the project.

A viewer that the command started stops after the user selects **Send to the agent**: some seconds
after the agent reads the answers, or after 10 seconds when no agent waits. While another project
uses the same viewer, it stays. The answers stay in `.cdec_cache/`, and the next `cdec show` starts
a new viewer. A viewer that you started with `cdec ui` does not stop.

A second `cdec show` with the same title refreshes the open tab and keeps the comments. The
user stays on their step, unless `--step` names one. A comment follows its step by the title of the step. There is one review for each codebase, in
`.cdec_cache/`: it is a part of a chat, and it is not committed. To keep it, use
[`cdec walkthrough save`](#cdec-walkthrough).

#### `cdec comments`

Print the comments that the user wrote. `NEW` marks a comment that was not read before. It also prints the
decision of the user on the proposal: `APPROVED target.json` (it is the goal now, so `cdec reference set`
is not necessary) or `DISMISSED target.json`. No such line means that the user did not decide.

```
cdec comments [--wait SECONDS] [--json] [--config .cdec] [--host 127.0.0.1] [--port 8765]
```

`--wait` returns when the user selects **Send to the agent** in the browser, or after that time.
The command starts no viewer. When none runs, it reads the comments from `.cdec_cache/` in the
current directory and does not wait.

#### `cdec walkthrough`

Keep the walkthroughs as documents of the project, and open them again later.

```
cdec walkthrough save [--config .cdec] [--host 127.0.0.1] [--port 8765]
cdec walkthrough list [TEXT...] [--json] [--config .cdec]
cdec walkthrough open NAME [--step N] [--no-browser] [--config .cdec] [--host 127.0.0.1] [--port 8765]
```

`save` writes the walkthrough that the viewer shows to `.cdec/walkthroughs/<time>-<title>.yaml`. It
is the button **Save as a document** on the last page of a review. The file has the text of each step, the code that the user
saw, the comments, the author and the commit.

It has no diagram. Each step names a full model, and what to show of it:

```yaml
models:
  proposal:target.json: 9c1b3f2a7d40e815
  snapshot:20261220-101500-3f2a9c1b: 3f2a9c1b52d08e64
steps:
- diagram: class
  model: proposal:target.json
  against: snapshot:20261220-101500-3f2a9c1b
  focus: [orders.PricingPolicy, orders.Cart]   # a filter: the model has all the classes
```

Thus there is one model for each point in time. The walkthrough, the Timeline and the Diagrams page
use the same one.

| The step showed | The saved step names |
| --- | --- |
| `code` | The snapshot of that code. If the Timeline has none, `save` adds one. |
| `git:<ref>` | The snapshot of that commit. A new one gets the date of the commit. |
| `proposal:<plan>` | The plan. The fingerprint in `models` finds it after it moves. |
| `reference` | The same model in the decision log, or the snapshot or plan with that model. |
| `spine`, `components`, `architecture` | The snapshot of the code. It records these diagrams next to its model, because a model has no function bodies. |

`save` prints the files to commit: the walkthrough, and the models that git does not have.

- `save` uses the code that the user saw. An edit after `cdec show` does not change the document.
- A new snapshot is a step of the Timeline. As with `cdec snapshot take`, it ends a locked plan that
  the code reached.
- `cdec` refuses to delete a snapshot, a plan or an entry of the log that a walkthrough shows. It names
  the walkthroughs. When a new version of a plan takes its file, the old version moves to
  `.cdec/proposals/reviewed/` with the decision `revised`.
- Do not edit by hand a plan file that a walkthrough shows. Its steps then keep their text only.
- Commit the code first, then save. If the commit has another version of an extract, `save`
  continues and names the file. The document then records it in `differs`. To correct this, commit
  the code and save again.
- A second save of the same discussion replaces the file.
- `save` exits 1 in these cases: no walkthrough is in the viewer, the project has no git commit, or
  a plan changed after the user saw it. For a changed plan, run `cdec show` again first.

`list` gives the saved walkthroughs, newest first. With `TEXT` it gives the ones that contain each
word: a class, a file, the id of a snapshot, a part of the text, of the code or of a comment.

`open` opens a browser tab on one. `NAME` is the id, or its part after the time. The app makes the
diagrams from the models of `.cdec/`, with no git history and no parse of the code. **Open the full
model** shows the same classes on the Diagrams page. **Compare with the code of today** shows what
changed since then. Both open a new tab with a link back to the step. If somebody removed a model by hand, the step keeps its text and its code, and
says what is missing.

### 2.7 The project history (`cdec history`)

`.cdec/history/` records how the architecture got to where it is. Each entry is a model
and a note. See [§3.6](#36-history) for the files.

```
cdec history [--config .cdec]
cdec history add TITLE [-m TEXT] [--source DIR] [--config .cdec]
```

`cdec history` lists the entries, oldest first. `cdec history add` records a checkpoint:
the model of the code as it is now. A checkpoint changes no rule and does not change the
reference. While a goal is open, the checkpoint records the distance to the goal.

Three other commands write an entry:

| Command | Entry |
|---|---|
| `cdec init` | `start` |
| `cdec reference set MODEL` | `goal` |
| `cdec check --automatic-exceptions reference` | `checkpoint`. The model became the reference, so an open goal closes. |

### 2.9 The behaviour model (`cdec esd`, `cdec effects`)

Python, C# and TypeScript. These commands are read-only and use the same effect summaries as the
behaviour rules. `SOURCE` and `--lang` default to `.cdec/rules.yaml`.

```
cdec esd FUNCTION [SOURCE] [--lang L] [--format text|json|svg] [-o FILE] [--config .cdec] [--traces FILES] [--against V]
cdec effects of FUNCTION [SOURCE] [--direct] [--format text|json]
cdec effects who-writes LANE_GLOB [SOURCE] [--format text|json]
cdec effects who-holds TYPE_GLOB [SOURCE]
cdec effects unresolved [SOURCE]
cdec components [SOURCE] [--scope S] [--focus A,B] [--lang L] [--format text|json|svg] [-o FILE] [--config .cdec] [--against V]
cdec spines [SOURCE] [--lang L] [--format text|json] [--against V] [--fail-on-change]
cdec explain KEY [--diagram] [--source DIR] [--config .cdec]
cdec traces [FILES...] [--source DIR] [--lang L] [--format text|json] [--coverage] [--config .cdec]
```

`cdec esd` draws the **execution spine diagram** of one function: its steps in program
order (calls, awaits, yields, returns), the lanes it touches (its own state, collaborators,
resources, queues, the scheduler that resumes it), loops, guards and branches, the windows
in which it is suspended or a task is pending, and its effect signature. `-o x.svg` and
`-o x.json` pick the format from the extension. The SVG is deterministic: the same code
gives the same bytes. An unknown name suggests near matches.

```
$ cdec esd Game.EntityViewer.HitFlash
HitFlash(): IEnumerator  ×?  (Game/EntityViewer.cs:22)
lanes: entities [resource], material [object], unity runner [resumer]
    s0 entry      HitFlash()
    s1 call       TryGetEntity()  → e: Entity  [R]  — read ← entities (entities[*])
      ┌ then of `!SceneManager.Instance.TryGetEntity(_id, out Entity e)`
    s2 return     yield break
      └
    s3 call       SetFloat()  [M]  — mutate → material
    s4 yield      WaitForSeconds(0.1f)  — emit → unity runner (suspend)
      ≈≈ suspended (unity runner: ≥ 0.1f s scaled) ≈≈
    s5 call       SetFloat()  [M]  — resume ← unity runner; mutate → material
effects: entities: R (entities[*]) · material: M
```

`cdec effects of` prints a function's signature with the evidence chain of each effect
(`place → save → Session.add`); `--direct` keeps only its own. `who-writes` lists every
function that writes, mutates or emits on a lane. `who-holds` lists functions that keep a
handle of a type beyond the call. `unresolved` lists the calls the analysis could not
resolve, most frequent first: each one is a `?` somewhere, and an entry in
`.cdec/effects.yaml` ([§3.4b](#34b-effect_locks-and-effectsyaml)) resolves it.

The diagram ends with the **hazards** the spine shows. These include a value held across a
suspension while others can write it (`held_value`), a lost update (`exposure`), a dual
write, an unawaited task, a retained `self`, and an owner's write that overwrites a
collaborator's. The text form also lists each owner field the function touches, with its
role (`input`, `output`, `inout`, `scratch`) and its sequence of writes, plus the retention
and exposure windows. The full list of hazards is in
[RULES_CATALOGUE §8](RULES_CATALOGUE.md#hazards--what-a-spine-shows).

`cdec components` draws the **component view**: which classes, lanes and resources read,
write, mutate, emit on, call, create and hold which. Components are grouped by the
execution context set in `contexts:` in `rules.yaml` or by `@context` tags. Each edge
lists the functions and lines behind it, and edges that a behaviour rule cares about carry
an overlay: `!unguarded_write`, `!held_read` or `!retained_access`. `--scope` takes one of
`all` (the default), `subsystem:<namespace>`, `context:<name>`, `lane:<glob>`,
`neighbourhood:<function>[:depth]` or `component:<A,B,…>[:depth]` (the classes or lanes
named and what is within `depth` edges of them). An unknown scope exits with 2.

`--focus` selects the boxes: `--focus orders.Cart,shop,reports` shows the class `Cart` and the packages
`shop` and `reports`, with one box for each package. It does not work together with `--against`.

`--format svg` draws a UML component diagram. The **Diagrams** page of `cdec ui` shows the
same drawing. It reads from left to right:

- A component is to the right of the components that use it. The components that start the
  work are on the left. The components that everything depends on are on the right. A line
  that goes back (a cycle) runs around the boxes.
- Every line leaves a box on its right side and enters a box on its left side.
- A box has one port for each kind of relation, with its name:

| Relation | Port on the right (out) | Port on the left (in) |
|---|---|---|
| call | a socket, `calls` | a ball, with the names of the operations |
| create | a dashed line, `creates` | an open arrow, `«create»` |
| read | an empty square, `reads` | an empty square, `read` |
| write | a full square, `writes` or `changes` | a full square, `written` or `changed` |
| emit | a flag, `emits` | a flag, `receives` |
| hold | a diamond, `holds` | `held` |

- Each execution context is a horizontal band.
- An overlay is a warning in words on its line, for example `⚠ unguarded write`.

```
$ cdec components --scope subsystem:Game
components (subsystem:Game): 12 components, 12 edges
  Game.SceneManager → Game.SceneManager._inputs  R,W  [simulation]  (AdvanceFrame:49, AdvanceFrame:53)
  Game.View.EntityViewer → Game.SceneManager._entities  R  [view → simulation]  !held_read  (HitFlash:15, HitFlashFixed:23)
  Net.Receiver → Game.SceneManager._inputs  W  [network → simulation]  !unguarded_write  (OnPacket:15)
  …
```

**Watched spines and older versions.** `cdec spines` lists the functions tagged `@spine`
(C# `[Spine]`) with their title and constraints. `--against V` compares a diagram, or every
watched spine, with an older version of it. `V` is one of:

- `rev:<git ref>`: the code at a commit, branch or tag (`rev:main`, `rev:HEAD~3`), parsed
  from a temporary checkout;
- `snapshot:<id>`: the diagrams that a snapshot recorded (every snapshot records the watched spines);
- `view:<name>`: the snapshot that a saved view of `.cdec/views/` names (see the Diagrams page);
- a `.json` file written by `--format json`.

The text output lists the steps added (`+`), removed (`-`) and changed (`~`, with their
effects), then the lanes and hazards. With `--format json`, `esd` and `components` print
`{doc, against, label, diff}`. `cdec spines --against rev:origin/main --fail-on-change`
exits with 1 when a watched spine changed, so a pull request shows how its main loops
changed.

```
$ cdec spines --against rev:HEAD
game.Game.tick  "Game loop"  allow=['self'] locked
  against git HEAD: steps: 1 added
  + call: draw()  M self(renderer.frames)
1 watched spine(s), 1 changed
```

`cdec explain KEY` prints the evidence behind one finding of `cdec check`:

- its rule, location and message;
- for `E-` keys, the call chain behind each effect;
- for a hazard, its steps, the other writers and the fix;
- the command that accepts the finding, or the re-baseline command when the finding is
  not acceptable as an exception.

`--diagram` appends the function's spine. A key that is not reported any more exits with 2.

**Traces.** `--traces` lays OpenTelemetry traces over a spine. It takes OTLP/JSON files,
globs or folders, relative to the current folder, and can be repeated. Steps the traces
show are marked `◉×n`, with the number of traced invocations, and the effects they confirm
become `observed`. A `?` is replaced by the effects observed under it. A hazard the traces
demonstrate is shown as `[error, observed]`, with the trace that demonstrates it.

`cdec traces` is the disagreement report for every function the traces touch:

- `unpredicted`: an effect a resolved step does not have statically;
- `unmatched`: a span in analysed code that no step accounts for;
- `filled`: a `?` the traces resolve;
- `unobserved`: an effect no trace shows (only with `--coverage`).

It also lists the hazards the traces demonstrate. It exits with 1 when there is an
`unpredicted` or `unmatched` span, and with 2 when no trace file matches. Without `FILES`,
it reads `.cdec/traces/`. Span matching and the semantic conventions are described in
[RULES_CATALOGUE §8](RULES_CATALOGUE.md#traces--observed-vs-possible).

```
$ cdec traces .cdec/traces
16 span(s); 2 function(s) observed; 0 span(s) outside the analysed code
  shop.handlers.WalletQueries.balance  ◉×1
  shop.handlers.WalletService.debit  ◉×2

hazards the traces demonstrate:
  [error] shop.handlers.WalletService.debit: exposure: Lost update on db (wallets): … Observed: …

disagreements:
  [unpredicted] shop.handlers.WalletQueries.balance (shop/handlers/wallet.py:32): `get_or_load()` at s1 writes cache in trace c3c3c3c3, which its static effects do not include: …
  [filled] shop.handlers.WalletService.debit (shop/handlers/wallet.py:23): `record()` at s5 is `?` statically; traces show it writes db (audit_log) in plugins.audit.SqlAudit.record. …
```

### 2.10 The solution architecture (`cdec architecture`)

Read-only, except for `--derive` and `--pin`. The view and the rule are described in
[RULES_CATALOGUE §9](RULES_CATALOGUE.md#9--solution-architecture).

```
cdec architecture [ROOT] [--format text|json|svg] [-o FILE] [--config .cdec]
cdec architecture --derive [--force]     # write a first .cdec/architecture.yaml
cdec architecture --pin                  # pin the view as .cdec/architecture.json
cdec architecture --traces FILES         # mark the relations that ran
```

The command draws **containers** (services, apps, jobs), **data stores**, **topics** and
**external systems**, and the relations between them. They are derived from:

- entry points (`.csproj`, `package.json`, FastAPI/Flask/Django apps);
- compose, Kubernetes, Helm and Terraform files;
- each container's effects, analysed in its own language with `.cdec/effects.yaml`.

`ROOT` defaults to `root:` in `.cdec/architecture.yaml`, and otherwise to the folder that
holds `.cdec/`. Each relation says whether it is **declared**, **derived** or both. A
relation that is only derived is `undeclared`; one that is only declared is `stale`. The
text form ends with the **unresolved** effects (a URL built at run time, a lane with two
candidate stores) and the findings against the declared layer and the baseline. `-o x.svg`
and `-o x.json` pick the format from the extension, and the SVG is deterministic.

```
$ cdec architecture
…
relations:
  relation                           style  kinds  declared  derived  finding
  orders → kafka (orders)            async  E      yes       yes      dual_write@app.OrderService.place
  payments → postgres (orders)       data   W      no        yes      undeclared
  notifications → kafka (payments)   async  R      yes       no       stale
…
```

`--traces` matches spans to containers by `service.name`. A relation that ran is marked
`observed`, and a relation of a traced container that no span shows is marked `observed: no`.
An unresolved URL is filled when a span sits at its code location. A relation that ran but
that no code derives is reported as `unpredicted`. A declared relation that ran is not stale,
even when no code derives it.

`--derive` declares every derived relation, so the next change shows as a finding. It
refuses to overwrite an existing file without `--force`. The `architecture` rule type
turns the findings into `cdec check` issues with `R-` keys. `cdec check
--automatic-exceptions reference` re-pins the baseline along with `reference.xmi`.

### 2.8 The Timeline (`cdec snapshot`, `cdec timeline`, `cdec plan`)

These commands make the same edits as the **Timeline** page of `cdec ui`. The web app,
the CLI and the MCP server call one library, `code_constraints.timeline`.

```
cdec timeline [--format text|json] [--config .cdec]
cdec timeline rollback SNAPSHOT [--reference]
cdec timeline restart [--keep-plans] [--clear-log] [--source DIR] [--lang L]

cdec snapshot take [NAME] [--source DIR] [--lang L]
cdec snapshot rename SNAPSHOT NAME
cdec snapshot delete SNAPSHOT
cdec snapshot epoch [SNAPSHOT]

cdec plan set PLAN [--base SNAPSHOT] [--merged SNAPSHOT] [--title T]
cdec plan accept PLAN [--title T] [-m TEXT]
cdec plan dismiss PLAN
cdec plan lock PLAN [--title T] [-m TEXT] [--no-hook]
cdec plan unlock PLAN
cdec plan delete PLAN

cdec agent-hook [on|off]
```

| Command | Effect |
|---|---|
| `cdec timeline` | Lists the snapshots (oldest first, `*` marks the epoch), the plans with their state, and the agent hook. It writes nothing. |
| `cdec snapshot take` | Parses the code (`scopes.snapshots`, then `source`) and adds the model to `.cdec/snapshots/`. When the newest snapshot has the same structure, it writes nothing. When the code matches the locked plan, the plan ends at the new snapshot and the rule `locked-plan` goes. A snapshot needs no `rules.yaml`. |
| `cdec snapshot epoch` | Starts the line at one snapshot. With no id, the line starts at the oldest. The older snapshots stay. |
| `cdec snapshot delete` | Deletes one snapshot. A plan that starts or ends in it loses that end. |
| `cdec timeline rollback` | Deletes the snapshots after `SNAPSHOT`. `--reference` also makes `SNAPSHOT` the reference. The code does not change. |
| `cdec timeline restart` | Deletes every snapshot and every plan, then takes a snapshot of the code. `--keep-plans` keeps the plans. `--clear-log` also deletes `.cdec/history/`. The reference and the rules stay. |
| `cdec plan set` | Sets the snapshot that a plan starts from (`--base`) or ends in (`--merged`), or renames the plan. `""` removes an end. |
| `cdec plan accept` | Makes a waiting plan the goal, as `cdec reference set` does. |
| `cdec plan dismiss` | Moves a waiting plan to `.cdec/proposals/reviewed/` with no other change. |
| `cdec plan lock` | Makes the plan the goal and adds the rule `locked-plan` to `rules.yaml`. Then `cdec check` fails until the code matches the plan. A waiting plan is accepted, and the plan that was locked before is unlocked. Without `--no-hook`, it also adds the Stop hook (below). It needs `rules.yaml`, and it refuses a project with the folder layout `.cdec/rules/`. |
| `cdec plan unlock` | Removes the rule `locked-plan`. The goal and the hook stay. |
| `cdec plan delete` | Deletes a plan. A locked plan takes its rule with it; the goal stays. |
| `cdec agent-hook` | Shows the Stop hook in `.claude/settings.local.json`, or adds (`on`) or removes (`off`) it. The hook runs `cdec check` before Claude Code ends a turn. Do not commit that file: the command names the Python of this install. |

`PLAN` is the name of a proposal file, as `cdec timeline` lists it: `billing.json` while
it waits, `reviewed/billing.json` after a decision. `SNAPSHOT` is an id from
`cdec timeline`. The model names `snapshot:ID` and `proposal:PLAN` also work in
`cdec design --from` and `cdec info`.

An unknown snapshot or plan, or a project that cannot take the edit, prints the reason
and exits with code `2`.

---

## 3. `.cdec/rules.yaml`

Created by `cdec init`. Commit everything except `cache/`.

```
.cdec/
├── project.yaml         # the list of the codebases
├── backend/             # one folder for each codebase
│   ├── rules.yaml       # settings, rules, exceptions, lock digests — the whole contract
│   ├── reference.xmi    # committed reference snapshot
│   ├── history/         # the decision log
│   ├── snapshots/       # the Timeline
│   ├── proposals/       # the plans that wait for a review
│   ├── README.md        # human notes (generated)
│   ├── .gitignore       # ignores cache/
│   └── cache/           # transient parse artefacts (gitignored)
└── frontend/
    └── …
```

### 3.0 Codebases

`.cdec/project.yaml` is the master file. Each name in it is a folder next to it:

```yaml
codebases:
  - backend
  - frontend
```

The codebases are independent. Each one has its own language, folders, rules, reference,
exceptions, locks and Timeline. A rule of one codebase does not see the classes of another.

- A name has letters, digits, `-` and `_`. The names of the folders that cdec uses, for
  example `rules` and `history`, are not permitted.
- A name in the list with no folder is a configuration error (exit code 2).
- Paths in `rules.yaml` are relative to the project root: the folder that holds `.cdec/`.

**The layout with one file.** A project with no `project.yaml` has one codebase, and its files
are directly in `.cdec/`: `.cdec/rules.yaml`, `.cdec/reference.xmi`, `.cdec/history/`. This
layout stays valid. This document and the other guides write the paths in this short form. For
a named codebase, read `.cdec/rules.yaml` as `.cdec/<name>/rules.yaml`, and the same for each
other file.

`rules.yaml` has four top-level parts. You write the first two; the tool writes the last
two, into a marked section at the end of the file:

```yaml
language: python                  # settings — §3.1
source: src
reference: .cdec/reference.xmi

rules:                            # the laws — §3.2
  - id: domain-must-not-depend-on-ui
    type: forbidden-package-references
    ...

# >>> cdec: managed section — rewritten by `cdec check --automatic-exceptions`
# >>> and by `cdec exceptions ...`. Edit the rules above this line, not below it.
exceptions:                       # accepted violations — §3.3
  - key: V-7C1E90AB
    ...
locks:                            # approved digests — §3.4
  - target: orders.Receipt.formatted
    ...
```

**Writes are surgical.** A tool write keeps every byte above the marker verbatim and
regenerates only what is below it, so the comments and `message:` blocks that make a failed
build teach something are never reflowed or deleted.

> **Upgrading from an older version?** Older versions split the same content across `config.yaml`,
> `baseline.yaml` and `locks.yaml`. All three are still read when present, so nothing
> breaks on upgrade, and `cdec init --migrate` folds them into `rules.yaml` and deletes
> them. `cdec check` prints a one-line note while they remain.

### 3.1 Settings

Top-level keys that say what to check and where.

```yaml
language: python                 # python | csharp | odin | lua | julia | typescript | svelte
source: [src/code, Editor/src]   # one folder or a list, relative to the project root
scopes:                          # optional: other folders for one step
  snapshots: src/code
reference: .cdec/reference.xmi   # default baseline model; omit to require --base-ref
output:
  json: null                     # optional default for --json-out
  log: null                      # optional default for --log-out
```

| Key | Required | Meaning |
|-----|----------|---------|
| `language` | yes | Parser to use: `python`, `csharp`, `odin`, `lua`, `julia`, `typescript` or `svelte`. |
| `source` | yes | The code folders: one path or a list of paths, relative to the project root. cdec analyzes these folders and ignores the rest of the project. See below. |
| `scopes` | no | Other folders (one path or a list) for one step: `diagrams` (the code in the viewer), `snapshots` (`-A reference`, `cdec history add`), `proposals` (`cdec propose`, `cdec design --from code`), `check` (`cdec check`, `cdec exceptions`). A step with no entry reads `source`. Another key is an error. `--source` overrides both. |
| `reference` | no | Default baseline model. Omit it and `scope: diff` rules need `--base-ref`. |
| `output.json` | no | Default path for the JSON report (`--json-out` overrides). |
| `output.log` | no | Default path for the teed human log (`--log-out` overrides). |
| `backend` | no | `python` (default) or `odin`: the engine that parses and analyzes the code (`cdec set --backend`). `CDEC_BACKEND` overrides it. |

#### Several source folders

```yaml
source:
  - src/code
  - Editor/src
```

cdec reads `src/code` and `Editor/src`. It does not read `Editor/misc` or `misc`, because they
are not in the list. No `exclude:` setting is necessary.

- **Package names start at each folder.** `Editor/src/panels/main.py` is in the package
  `panels`, not in `Editor.src.panels`. List the folder that your imports start from.
- **The folders are one model.** A class in one folder can extend a class in another one.
- **A file belongs to one folder.** If one folder is in another, the file belongs to the inner
  one. cdec reads it one time.
- **Equal package names merge.** If two folders each have a package `utils`, the model has one
  package `utils`. If the two are not related, make them two [codebases](#30-codebases).

Class names come from the folders. Two steps that compare their models need matching
folders: `check` with `snapshots`, and `proposals` with the folder that the proposal was
written for.

The legacy nesting `baseline: {reference: …}` still resolves, for projects that have not
migrated.

### 3.2 `rules:`

The list of rules `cdec check` runs. Each entry:

```yaml
rules:
  - id: domain-must-not-depend-on-ui   # stable id, used to group the report
    type: forbidden-package-references  # rule implementation (see §5)
    severity: error                     # error | warning | off
    scope: snapshot                     # diff | snapshot (default depends on type)
    message: |                          # optional: explain WHY and HOW to fix
      The domain layer must stay UI-agnostic. Move presentation
      concerns into myapp.ui, or invert the dependency.
    ignore:                             # qualified-name globs to exempt
      - "myapp.domain.legacy.**"
    # …any further keys are rule-specific options (e.g. from/to, classes, allow)
    from: ["myapp.domain.**"]
    to:   ["myapp.ui.**"]
```

| Field | Meaning |
|-------|---------|
| `id` | Stable identifier. Groups the violations in the report, so name it after the law it states. It is **not** part of the issue key, so renaming it never invalidates an exception. Must be unique. |
| `type` | Which rule to run (catalogue in §5). |
| `severity` | `error` (fails at default `--fail-on`), `warning`, or `off` (rule not loaded at all). |
| `scope` | `diff` rules need a baseline and inspect what changed; `snapshot` rules evaluate the current model. Each type has a sensible default. |
| `message` | Optional explanation printed when the rule fires. Supports `{placeholders}` (see the generated `rules.yaml` comments for the set available per type) and multi-line YAML block scalars. Write these for your teammates — say why the rule exists and how to satisfy it. |
| `ignore` | List of qualified-name globs exempted from the rule. `*` matches across dots, and `pkg.**` covers `pkg` itself and everything under it. The same glob syntax applies to `from`, `to`, `classes` and `targets`. |
| *other keys* | Rule-specific options, e.g. `classes`, `from`/`to`, `base`/`name_pattern`, `allow`, `limit`, `targets`. |

`rules: []` (the default scaffold) means no rules run — `cdec check` passes trivially until
you opt in. That is deliberate: you add laws one at a time, as the team agrees on them.

### 3.3 `exceptions:`

The ledger of accepted violations — used to adopt the tool on an existing codebase without
fixing every pre-existing issue at once, and to keep evolving afterwards. Written by
[`cdec exceptions`](#24-accepting-known-violations-cdec-exceptions) (with a reason
attached) or wholesale by `cdec check --automatic-exceptions rules`.

```yaml
exceptions:
  - key: V-7C1E90AB
    engine: check
    rule: no-removed-classes
    qualified_name: myapp.legacy.OldThing
    reason: replaced by myapp.core.Thing in ARCH-42
    added: '2026-08-04T09:00:00+00:00'
    added_by: fran
  - key: F-5BBDCC93
    engine: enforce
    rule: no-instantiation
    qualified_name: myapp.billing.Ledger
    detail: settle->Invoice
```

An entry is matched by its identity — `(engine, rule, qualified_name, detail)` — with `key`
as the human-quotable form of exactly that tuple. **Older ledgers load unchanged**: the key
is derived, so there is nothing to migrate, and the legacy `violations:` / `findings:`
shape is still read. A matching violation is reported as *suppressed* rather than failing
the run; new violations of the same rule on other elements still fail.

`reason`, `added`, and `added_by` are metadata only — they exist so the commit that accepts
a violation explains itself to the next reviewer.

`implementation-locks` has no entries here on purpose: a frozen implementation is
re-baselined through `cdec check --automatic-exceptions locks --force` (with `--target` to
name one element), which is separately reviewable. `cdec exceptions allow` refuses an `L-` key, and a hand-written entry for one
is ignored rather than honoured.

### 3.4 `locks:`

The approved-digest ledger, written by `cdec check --automatic-exceptions locks`.

```yaml
locks:
- target: orders.Receipt.formatted
  kind: method
  algo: py-ast/1
  digest: def9d237e48b6d2aae2cc46251c3b670d563130c551bf3116d394a097fe35863
  file: orders/billing.py
  locked_at: '2026-08-02T21:00:38+00:00'
  locked_by: Fran
  reason: receipt wording is contractual; finance signed off on it
```

`algo` records which fingerprinter produced the digest. A mismatch surfaces as an
`algo-mismatch` violation ("re-baseline") rather than a false "implementation changed", so
upgrading the tool never looks like tampering.

This is the section to put behind a CODEOWNERS entry — see the privilege boundary in
[§2.3](#the-source-reading-rules).

### 3.4b `effect_locks:` and `effects.yaml`

`effect_locks:` is the ledger of the `effect-signature-lock` rule, written by
`cdec check --automatic-exceptions effects`. The signature is kept in the readable form,
so that a re-baseline is a diff a reviewer can read:

```yaml
effect_locks:
- target: shop.Checkout.place
  signature: 'bus: E · db: W'
  digest: 4c1e…
```

Kinds are `R` read, `W` write, `M` mutate, `E` emit, `N` nondeterminism (clock,
randomness) and `?` an unresolved call. Put this section behind CODEOWNERS with `locks:`.

`spine_locks:` is the ledger of the `spine-lock` rule, written by
`cdec check --automatic-exceptions spines`. Each watched spine is kept as its steps, one
readable line each, with no line numbers, so the review of a re-baseline is the list of
steps that changed:

```yaml
spine_locks:
- target: game.Game.tick
  steps:
  - 'entry: tick(dt)'
  - 'call: step()  M self(world.entities)'
  - 'call: draw()  M self(renderer.frames)'
  hazards: []
  digest: 9b2e…
```

`.cdec/effects.yaml` (optional) says what library calls do, keyed by language. Entries in
the file win over the starter packs:

```yaml
packs: [sqlalchemy, unity]       # extra starter packs; the standard library is on by default
python:
  orders.Bus.publish: {effects: [E], lane: "topic:{arg0}", lane_kind: queue}
  shop.Db.transaction: {guard: transaction, lane: db}
csharp:
  Game.SceneManager.TryGetEntity: {effects: [R], lane: entities, target: "entities[{arg0}]"}
resources:                       # read by the hazard analysis and the component view
  db:       {shared: true, guarantee: READ COMMITTED}
  entities: {shared: true, guarantee: none, writers: [Net.Receiver.OnPacket]}
multiplicity:                    # functions that run as many concurrent instances
  shop.handlers.WalletService.debit: N
```

`guarantee` decides whether a read-then-write can lose an update: `serializable`,
`repeatable read`, `snapshot` and `single-writer` prevent it, and `none` and
`read committed` do not. `writers` names writers that are not in the source.

The summaries are cached in `.cdec/cache/`; set `CDEC_BEHAVIOUR_CACHE=0` to disable it.

### 3.5 `reference.xmi`

The committed model snapshot of the architecture. It is the baseline for:

- every `scope: diff` rule (when `--base-ref` is not given), and
- the `reference-architecture` rule and `cdec reference show`.

`cdec init` takes the first snapshot. Regenerate it — the explicit "accept this change"
action — with:

```bash
cdec check --automatic-exceptions reference    # snapshot what the code IS
cdec reference set target.json                 # declare what it SHOULD BECOME
```

Commit the regenerated file in the same pull request that makes the architectural change,
so reviewers see the model delta in the diff.

`architecture.yaml` and `architecture.json` are the declared layer and the pinned baseline
of the solution architecture ([§2.10](#210-the-solution-architecture-cdec-architecture)).
Commit both; `--automatic-exceptions reference` rewrites the second.

### 3.6 `history/`

The recorded journey. The tool writes it. Commit it.

```
.cdec/history/20261115-143210-goal.yaml    # title, note, author, commit, rules, statistics
.cdec/history/20261115-143210-goal.xmi     # the model at that moment
```

A file name starts with the UTC time of the entry, so the names sort in the order of the
events. One entry is two files and no entry changes later, so two branches that each
record an entry merge with no conflict.

| Key of the note file | Meaning |
|---|---|
| `kind` | `start`, `goal` or `checkpoint`. |
| `title`, `note` | The name of the entry and the reason for it. |
| `created`, `author`, `commit` | UTC time, the user, and the short hash of HEAD. A `+` after the hash shows uncommitted changes. |
| `journey` | `greenfield` or `brownfield`. Only the `start` entry has it. |
| `reference` | `true` when the model became `.cdec/reference.xmi`. |
| `stats` | The number of classes, packages, exceptions and locks. |
| `rules` | The rules at that moment: `id`, `type`, `severity`. |
| `goal`, `distance` | On a checkpoint that was recorded while a goal was open: the goal, and the classes `to_build`, `to_change` and `unplanned`. |

The open goal is the last entry with `reference: true`, when its kind is `goal`. To turn
the history off, add `history: false` to the settings of `rules.yaml`.

### 3.7 `.gitignore` & `cache/`

`.cdec/.gitignore` ignores `cache/`, which holds transient parse artefacts. Everything else
in `.cdec/` should be committed.

---

## 4. Architectural-rule tags

> Summary table only. For each tag's parameters, detection semantics per language, and a
> worked passing/failing pair, see
> [Rules & constraints catalogue §2](RULES_CATALOGUE.md#2--source-level-constraint-tags).

Tags are applied in source as **Python decorators** (imported from the `cdec_rules`
shim), **C# attributes** (`using CodeConstraints.Rules;`) or **TypeScript decorators**
(imported from the `cdec-rules.ts` shim; a free function takes a `//@cdec spine(...)`
comment on the line above it). They are captured on the model,
round-trip through XMI, render as badges in the web viewer, participate in the diff, and
are enforced. A tag is only recognised when imported from the shim namespace, so
unrelated decorators never false-match.

`cdec init` scaffolds `.cdec/` only — run **`cdec update-assets`** to drop the shim (and the
bundled Claude agents/skill) into your project root. It reads the language from
`.cdec/rules.yaml`, so after `cdec init` it needs no `--lang`. The interactive session
(`cdec` with no subcommand) does both with prompts. For the agent configuration, prefer the
[hcm bundle](#cdec-hcm) and pass `--no-agents` here.

| Tag (`id`) | Python / C# | Applies to | Enforced by | Meaning |
|------------|-------------|-----------|-------------|---------|
| `no-instantiation` | `@no_instantiation` / `[NoInstantiation]` | class, method | `tag-conformance` (body) | May not construct objects, except types listed in `allow`. |
| `factory` | `@factory` / `[Factory]` | class, method | `tag-conformance` (body) | The designated constructor of the types in `creates`; construction elsewhere is forbidden. |
| `immutable` | `@immutable` / `[Immutable]` | class | `tag-conformance` (body) | Fields may not be reassigned after construction. |
| `stateless` | `@stateless(mode=…, deep=…, allow=…)` / `[Stateless(...)]` | class | `tag-conformance` (body and fields) | Keeps no state between calls: no attributes (`strict`), constants only (`constants`), or fields set only during construction (`init`). `deep` also checks the field types. |
| `sealed` | `@sealed` / `[Sealed]` | class | `tag-conformance` (structural) | May not be subclassed (composition over inheritance). |
| `no-side-effects` | `@no_side_effects` / `[NoSideEffects]` | method | `tag-conformance` with `analysis: effects` (Python, C#); otherwise `frozen-rules` only | No write, mutation of non-local state, or emit, directly or through a callee. Reads and nondeterminism are allowed. |
| `pure` | `@pure` / `[Pure]` | method, function | `tag-conformance` with `analysis: effects` | No effect at all, including reads and nondeterminism; an unresolved call fails it. |
| `effects` | `@effects(reads=…, writes=…, emits=…)` / `[Effects(...)]` | method, function | `tag-conformance` with `analysis: effects` | The declared lanes are an upper bound on what the function touches. |
| `spine` | `@spine(name=…, allow=…, forbid=…, locked=…)` / `[Spine(...)]` | method, function | `tag-conformance` (`allow`, `forbid`); `spine-lock` (`locked`) | A watched function, such as a game loop or a request handler. It gets a UML sequence (Python, C#), is listed first on the Diagrams page and by `cdec spines`, and is recorded in every snapshot. `allow` bounds the lanes it touches, `forbid` names hazards it must not show. |
| `layer` | `@layer("name")` / `[Layer("name")]` | class | `layer-dependencies` | Assigns the class to an architectural layer for dependency-direction checks. |
| `locked` | `@locked` / `[Locked]` | class, method, function | `implementation-locks` | The implementation is frozen: any semantic change to the body fails CI until re-baselined. Optional `reason` / `owner` are recorded in the ledger and echoed in violations. |

Applying or removing the `locked` tag never changes a digest — the fingerprinters strip it
recursively, including a method-level lock nested inside a locked class — so tagging code
does not require an immediate re-baseline of everything around it.

To freeze the *presence* of these tags over time (so removing or weakening one fails CI),
add a `frozen-rules` entry to `rules.yaml` (see §5). That is drift detection on the tags
themselves — distinct from the `tag-conformance` rule, which checks the code actually obeys them.

---

## 5. Lint-rule catalogue (`rules.yaml` types)

These are the `type:` values usable in `rules.yaml`, grouped by concern. `scope` shows
the default (override per entry).

> Summary tables only. Each rule's full option list, message `{placeholders}`, and a
> passing/failing example are in
> [Rules & constraints catalogue §1](RULES_CATALOGUE.md#1--configured-rules-cdecrulesyaml).

**Structural drift** (default `scope: diff` — needs a baseline)

| `type` | Key options | Fires when… |
|--------|-------------|-------------|
| `no-new-classes` | `ignore` | A class is added vs the baseline. |
| `new-class-constraints` | `bases`, `csharp` (`require_modifiers`, `forbid_modifiers`), `python` (`require_metaclass`, `forbid_metaclass`) | A class added vs the baseline does not extend an approved base, or breaks a constraint of its language block. |
| `no-removed-classes` | `ignore` | A class is removed vs the baseline. |
| `frozen-members` | `classes`, `members`, `kinds` | An attribute/operation on a matched class is added, removed, or changed. |
| `frozen-rules` | `classes` | An architectural-rule tag present in the baseline is removed or weakened. |

**Dependency rules** (default `scope: snapshot`, except cycles)

| `type` | Key options | Fires when… |
|--------|-------------|-------------|
| `forbidden-references` | `from`, `to` | A class in `from` references a class in `to`. |
| `forbidden-package-references` | `from`, `to` | A package in `from` references a package in `to`. |
| `no-cyclic-package-dependencies` | — | A dependency cycle exists between packages. |
| `layer-dependencies` | `allow` | A class references another class in a layer not permitted by the `allow` matrix (reads `@layer` tags). |

**Shape rules** (default `scope: snapshot`)

| `type` | Key options | Fires when… |
|--------|-------------|-------------|
| `dangling-classes` | `entry_points`, `framework_bases` | No other class in the project references it (and it isn't an `entry_points` glob or a subclass of a `framework_bases` type). |
| `subclass-naming` | `base`, `name_pattern` | A subclass of `base` has a name not matching `name_pattern`. |
| `max-class-fanout` | `limit` (default `10`) | A class references more than `limit` other classes. |

**Source rules** (default `scope: snapshot`) — these re-read the code rather than the
model, and are the three that used to be separate commands. See
[§2.3](#the-source-reading-rules) for how to operate them.

| `type` | Key options | Fires when… |
|--------|-------------|-------------|
| `tag-conformance` | `rules` | A method body breaks the constraint tag written on it (`no-instantiation`, `factory`, `immutable`, `stateless`), or a `@sealed` class is subclassed. |
| `stateless-classes` | `classes`, `mode`, `deep`, `allow`, `analysis` | A class matched by `classes` holds state that `mode` forbids. The same checks as the `stateless` tag, kept in `rules.yaml`. |
| `implementation-locks` | `targets`, `include_docstrings` | A frozen body changed, was deleted, lost its tag, or was never baselined. **Not acceptable as an exception.** |
| `reference-architecture` | `reference`, `categories` | The code deviates structurally from the reference model in any way. |
| `abstraction-candidates` | `threshold`, `min_tokens`, `verdicts`, `units` | Two functions, methods or classes are candidates for one shared abstraction. The key names the pair. |

**Behaviour rules** (Python, C# and TypeScript; default `scope: snapshot`) — these read the effect
summaries of the behaviour model ([§2.9](#29-the-behaviour-model-cdec-esd-cdec-effects)).
Their keys start with `E-`.

| `type` | Key options | Fires when… |
|--------|-------------|-------------|
| `forbidden-effects` | `in`, `effects`, `allow`, `allow_self`, `transitive`, `unknown` | A selected function has an effect of a forbidden kind, directly or through a callee, on a lane not listed in `allow`. |
| `effect-signature-lock` | `targets` | A target's effect signature differs from the one recorded in `effect_locks:` (a new write, emit, clock read or unresolved call), or none is recorded. Refactors that keep the effects pass. **Not acceptable as an exception.** |
| `spine-lock` | `targets` (optional) | The shape of a watched spine (its steps and their effects, its lanes and hazards, in order) differs from the one recorded in `spine_locks:`, or none is recorded. Every `@spine(locked=True)` function is a target. Moving code passes; a new, removed or reordered step fails. **Not acceptable as an exception.** |
| `forbidden-hazards` | `in`, `hazards`, `traces`, `evidence` | A selected function's execution spine shows a listed hazard (`held_value`, `exposure`, `dual_write`, …). |
| `require-guard` | `lane`, `guard`, `strength`, `in` | A write to the lane is outside a guard of it (lock, transaction), or of the wrong kind or strength. |
| `max-spine-steps` | `in`, `max` | A selected function's spine has more than `max` steps. |
| `forbidden-interactions` | `from`, `to`, `kinds` | A component in `from` reads, writes, calls, creates or holds one in `to` with a listed kind, directly or through a call. |
| `max-writers` | `lane`, `max` | A lane is written by more than `max` distinct components. |
| `context-boundaries` | `forbid_overlays`, `contexts` | A component-view edge carries a listed overlay (default `unguarded_write`: a write across execution contexts into a lane nothing guards). |
| `writers-only` | `lane`, `allow`, `kinds` | A function or class not in `allow` writes the lane directly. |
| `no-retained-escape` | `of`, `escape` | A handle of a listed type outlives the call that received it (stored in a field, published to a queue). |
| `trace-agreement` | `traces`, `checks`, `in` | An OpenTelemetry trace shows an effect the static analysis does not predict (`unpredicted`), or a span in analysed code that no step accounts for (`unmatched`). `filled` and `unobserved` are opt-in. |
| `architecture` | `hazards`, `checks`, `baseline`, `traces` | The derived solution architecture disagrees with `.cdec/architecture.yaml` (an undeclared, stale or wrongly-typed relation, a write to data another container owns, a listed hazard on a relation) or with the pinned `architecture.json`. Keys are `R-`. |

Every rule also accepts the common fields `id`, `type`, `severity`, `scope`, `message`,
and `ignore` (§3.2). See the comment block at the top of the generated `rules.yaml` for
the `{placeholders}` available in each rule's `message`.

### Complete sample `rules.yaml`

A maximal, annotated configuration exercising **every** rule type with several variants.
Copy what you need — this is a menu, not a recommended baseline (running all of these at
`error` on a real codebase would be very strict). Defaults are shown explicitly for
clarity even where they could be omitted.

```yaml
# .cdec/rules.yaml — every rule type, with variants.

language: python
source: src
reference: .cdec/reference.xmi

# Common fields on every entry:
#   id        unique, stable; the heading violations are grouped under
#   type      the rule implementation (see §5)
#   severity  error | warning | off          (off disables the entry entirely)
#   scope     diff | snapshot                (each type has a sensible default)
#   message   optional explanation, supports {placeholders} + multi-line `|`
#   ignore    list of qualified-name globs to exempt (* matches across dots;
#             pkg.** covers pkg itself and everything under it)

rules:

  # ─────────────────────────── structural drift (scope: diff) ───────────────────────────

  # Forbid any new class anywhere outside tests.
  - id: no-new-classes
    type: no-new-classes
    severity: error
    scope: diff
    message: |
      A new class '{qualified_name}' appeared. New top-level types must be
      reviewed by an architect — add it to the design doc first.
    ignore:
      - "tests.**"
      - "**.conftest"

  # Forbid deleting classes (API stability).
  - id: no-removed-classes
    type: no-removed-classes
    severity: error
    scope: diff
    message: "Class '{qualified_name}' was removed — this is a breaking change."

  # Variant A: lock the ENTIRE public API surface — any member add/remove/change fails.
  - id: freeze-public-api
    type: frozen-members
    severity: error
    scope: diff
    classes: ["myapp.api.**"]
    message: >
      Member '{member}' on '{qualified_name}' was {action}. The public API is
      frozen; bump the major version and update the design doc to change it.

  # Variant B: freeze only the operations (methods) of the domain model, ignoring
  # attribute churn, and only for a named set of classes.
  - id: freeze-domain-methods
    type: frozen-members
    severity: warning
    scope: diff
    classes:
      - "myapp.domain.Order"
      - "myapp.domain.Invoice"
    kinds: ["operation"]          # attribute | operation (default: both)
    members: ["*"]                # member-name/signature globs (default: all)

  # Freeze the architectural-rule TAGS recorded in the baseline: removing or
  # weakening @sealed/@immutable/@layer/… on these classes fails.
  - id: freeze-architectural-tags
    type: frozen-rules
    severity: error
    scope: diff
    classes: ["myapp.**"]
    message: >
      Architectural tag '{rule}' on '{qualified_name}' was {action}. These tags
      encode deliberate constraints — re-add it, or run
      `cdec check --automatic-exceptions reference` to deliberately retire it.

  # ─────────────────────────── dependency rules (scope: snapshot) ───────────────────────

  # Class-level: nothing in the domain may touch a concrete HTTP client.
  - id: domain-no-http-client
    type: forbidden-references
    severity: error
    from: ["myapp.domain.**"]
    to:   ["myapp.infra.HttpClient", "myapp.infra.http.**"]
    message: "{source} must not reference {target}; depend on an interface instead."

  # Package-level: the domain package must not depend on the UI package.
  - id: domain-must-not-depend-on-ui
    type: forbidden-package-references
    severity: error
    from: ["myapp.domain.**"]
    to:   ["myapp.ui.**"]
    message: |
      The domain layer must stay UI-agnostic ({source} -> {target}).
      Move presentation concerns into myapp.ui, or invert the dependency.

  # No import cycles between packages.
  - id: no-package-cycles
    type: no-cyclic-package-dependencies
    severity: error
    message: "Package dependency cycle detected: {cycle}."

  # Layered architecture: each layer may only reference the layers listed.
  # Reads @layer("name") tags on classes; an empty list means "depends on nothing".
  - id: enforce-layering
    type: layer-dependencies
    severity: error
    allow:
      ui:      [domain]
      domain:  [data]
      data:    []
    message: >
      {source} ({source_layer}) may not reference {target} ({target_layer}).
      Allowed targets for '{source_layer}' are restricted by the layer matrix.

  # ─────────────────────────── shape rules (scope: snapshot) ────────────────────────────

  # Flag classes that nothing references and that reference nothing (dead code),
  # excluding declared entry points and framework-managed base classes.
  - id: no-dangling-classes
    type: dangling-classes
    severity: warning
    entry_points:                 # globs that are allowed to be unreferenced
      - "myapp.cli.**"
      - "myapp.Main"
    framework_bases:              # subclasses of these are never "dangling"
      - "django.db.models.Model"
      - "unittest.TestCase"
    message: "'{qualified_name}' is unreferenced — dead code, or a missing wiring?"

  # Naming convention: every subclass of IFactory must end in "Factory".
  - id: factories-must-end-in-Factory
    type: subclass-naming
    severity: error
    base: "IFactory"
    name_pattern: ".*Factory$"
    message: "{name} extends {base} but doesn't match /{pattern}/."

  # A second naming rule: repositories.
  - id: repositories-naming
    type: subclass-naming
    severity: warning
    base: "myapp.data.Repository"
    name_pattern: ".*Repository$"

  # Cap coupling: no class may reference more than 12 others.
  - id: limit-fanout
    type: max-class-fanout
    severity: warning
    limit: 12
    message: "'{qualified_name}' references {fanout} classes (limit {limit}); split it up."

  # ──────────────────────── source rules (scope: snapshot) ─────────────────────────
  # These three re-read the code rather than the model. They used to be separate
  # commands; they are rule types now, so `cdec check` is the whole gate.

  # Does the implementation obey the constraint tags written on it? Inspects
  # method bodies. `rules:` narrows it to a subset, which is how you adopt one
  # tag at a time on a codebase that cannot pass all of them yet.
  - id: tags-must-be-honoured
    type: tag-conformance
    severity: error
    rules: [no-instantiation, factory, immutable, sealed]
    ignore:
      - "tests.**"
    message: |
      [{rule}] {message}
      A constraint tag is a promise the code has to keep. Route the call through
      the designated collaborator, or widen the tag with `allow=[...]` — do not
      delete it.

  # A frozen body may not change at all. Digests live in the `locks:` section at
  # the end of this file; record new ones with
  # `cdec check --automatic-exceptions locks`.
  - id: frozen-implementations
    type: implementation-locks
    severity: error
    include_docstrings: false     # do docstring edits count as implementation changes?
    targets:                      # freeze these WITHOUT needing a tag in the source
      - "myapp.pricing.**"

  # The wall behind the scalpels: any structural deviation from the reference
  # model at all, including the access-level and modifier changes the diff engine
  # cannot see. `categories:` narrows it if the full gate is too strict.
  - id: public-shape-is-frozen
    type: reference-architecture
    severity: error
    reference: .cdec/reference.xmi
    message: |
      [{category}] {message}
      If this change is intended, re-snapshot with
      `cdec check --automatic-exceptions reference` and commit reference.xmi in
      the same pull request.

  # An entry kept on the books but disabled — `off` skips it entirely.
  - id: experimental-rule
    type: dangling-classes
    severity: off

# ───────────────────────────────────────────────────────────────────────────────
# Below this point the tool writes. Everything above it is yours, and a tool
# write preserves it byte for byte.

# >>> cdec: managed section — rewritten by `cdec check --automatic-exceptions`
# >>> and by `cdec exceptions ...`. Edit the rules above this line, not below it.
exceptions:
- key: V-7C1E90AB
  engine: check
  rule: no-removed-classes
  qualified_name: myapp.legacy.OldThing
  reason: replaced by myapp.core.Thing in ARCH-42
  added: '2026-08-04T09:00:00+00:00'
  added_by: fran
locks:
- target: myapp.pricing.compute_tax
  kind: function
  algo: py-ast/1
  digest: def9d237e48b6d2aae2cc46251c3b670d563130c551bf3116d394a097fe35863
  file: myapp/pricing.py
  locked_at: '2026-08-02T21:00:38+00:00'
  locked_by: alice
  reason: tax rule signed off by finance
```

---

## 6. Exit codes

Every command returns `0` on success. Non-zero codes for CI gating:

| Command | `1` | `2` |
|---------|-----|-----|
| `cdec check` | Any violation at or above `--fail-on`, from any rule type | Missing or invalid `rules.yaml`, unknown rule type, or a language mismatch in a diff |
| `cdec exceptions patch` / `allow` | A key matched no current issue, was malformed, or named a lock | Config error, or an unreadable ledger |
| `cdec exceptions remove` | A key was not accepted in the first place | Unreadable ledger |
| `cdec reference set` / `show` | — | Model unreadable, or unresolvable arguments |
| `cdec parse` / `diff*` / `convert` / `init` / `update*` | Operation error (e.g. refused overwrite, diff language mismatch) | — |
| `cdec enforce` / `cdec lock` / `cdec reference test` | — | Retired — prints the rule type that replaced it |

`cdec check` is the only exit code CI needs. Every rule type you switched on contributes to
it, so there is no way to satisfy the gate by running part of it.

Two things a pipeline should read from `--json-out` rather than the exit code:
`summary.bypassed` (a `--bypass-locks` run passes, and a protected branch should reject it
anyway) and `summary.skipped` (a rule that could not run, which is not a failure but is
also not a pass).

No command needs an external binary. Diagrams are JSON graphs the browser lays out, so a
CI runner with Python alone can run the whole gate.

---

## 7. CI/CD recipes

### 7.1 Which rules to switch on

The pipeline step is always the same:

```bash
cdec check
```

What it enforces is decided in `rules.yaml`, not on the command line:

- **Freeze the whole architecture** → add `reference-architecture`. Any structural change
  fails until a reviewer runs `cdec check --automatic-exceptions reference` and commits the
  new `reference.xmi`.
- **Targeted, rule-by-rule governance** → add the model rules you want: dependency
  direction, layering, naming, cycles, fanout, drift.
- **Make tagged code honour its tags** → add `tag-conformance`.
- **Freeze specific implementations** → tag them `@locked` and add
  `implementation-locks`.

They compose. A pragmatic default for a team onboarding external contributors is all four,
with `reference-architecture` as the hard backstop behind the specific rules that carry
semantic meaning.

The gate communicates purely through its **exit code**, so it slots into any CI system
without parsing output. Add `--json-out` when you want a machine-readable artefact too.

### 7.2 When the gate blocks a change you want to keep

The failing report names every issue with a stable key, so accepting one is a two-command
round trip that leaves a reviewable record:

```bash
cdec check --log-out check.log          # fails; every line carries a V-/F-/L-/R- key
#  …mark the lines you accept with [ALLOW: why]…
cdec exceptions patch --file check.log  # records them in .cdec/rules.yaml
git add .cdec/rules.yaml                # the decision goes through code review
```

Or, when you already know which issue you mean (and for agents driving the CLI):

```bash
cdec exceptions allow V-DD3EA5B2 --reason "agreed in ARCH-42"
```

Adopting a rule on an existing codebase is the bulk version of the same thing:

```bash
cdec check --automatic-exceptions rules   # grandfather today's violations
```

Two habits keep this from turning into a rubber stamp:

- **Require a reason.** It ends up in the diff a reviewer reads.
- **Run `cdec exceptions prune` periodically.** An exception for an issue that no longer
  exists silently pre-approves the next one just like it.

A lock violation (`L-`) is deliberately outside this loop — it needs
`cdec check --automatic-exceptions locks --target <element> --force`, which produces its own
reviewable diff.

### 7.3 Generated helper scripts

`cdec` can emit ready-made wrappers (`cdec-ci.sh` and `cdec-ci.bat`) from the interactive
session. They are one line of real work, because the gate is one command:

```bash
#!/usr/bin/env bash
set -euo pipefail
python -m code_constraints.cli check --config .cdec
echo "code-constraints checks passed."
```

### 7.4 GitHub Actions

```yaml
name: architecture
on: [pull_request]

jobs:
  constraints:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }            # need history for --base-ref
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install code-constraints

      - name: Architectural constraints
        run: cdec check --base-ref origin/${{ github.base_ref }} --json-out report.json

      - if: always()
        uses: actions/upload-artifact@v4
        with:
          name: constraint-report
          path: report.json
```

`fetch-depth: 0` matters whenever you use `--base-ref` — the runner needs the baseline
commit in history. Drop `--base-ref` to gate against the committed `reference.xmi` instead.

With several codebases, `--json-out` needs `--codebase`. Use this command instead. It writes one
report for all codebases, and it shows the report in the log when the check fails:

```bash
cdec check --format json > report.json || { cat report.json; exit 1; }
```

When a change is intentional, the author accepts it locally — `cdec exceptions allow` for a
single issue, or `cdec check --automatic-exceptions reference` for an approved
architectural change — and commits the updated `.cdec/` in the same pull request, so the
delta is visible to reviewers.

### 7.5 GitLab CI

```yaml
architecture:
  image: python:3.11
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
  before_script:
    - pip install code-constraints
  script:
    - cdec check --base-ref origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME --json-out report.json
  artifacts:
    when: always
    paths: [report.json]
```

### 7.6 Pre-commit hook

Catch drift before it is even pushed:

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

### 7.7 Rejecting bypassed runs

A `--bypass-locks` run passes on purpose, so a protected branch has to reject it
explicitly. With several codebases, test the `summary` of each report in `codebases`:

```bash
cdec check --json-out report.json
python -c "
import json, sys
if json.load(open('report.json'))['summary'].get('bypassed'):
    sys.exit('locks were bypassed — not allowed on this branch')
"
```

### 7.8 Operating the gate day-to-day

1. A pull request changes the code → the gate fails, listing every violation with its key.
2. The reviewer evaluates whether the change is *intended*.
   - **Unintended** → the author fixes the code; the gate passes.
   - **Intended, and specific** → the author runs `cdec exceptions allow <key> --reason
     "…"`, and the recorded decision is part of the diff.
   - **Intended, and architectural** → the author runs
     `cdec check --automatic-exceptions reference`, commits the new `.cdec/reference.xmi`
     in the same pull request, and the reviewer sees the model delta as part of code
     review.
   - **Intended, and inside frozen code** → a lead runs
     `cdec check --automatic-exceptions locks --target <element> --force`, which rewrites
     that entry of the `locks:` section behind CODEOWNERS.

This makes every change to the architecture an explicit, reviewable event rather than
something that slips through unnoticed.
