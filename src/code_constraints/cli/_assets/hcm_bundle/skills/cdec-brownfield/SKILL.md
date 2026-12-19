---
description: Reviews an existing codebase with code-constraints and plans a refactor that lowers its complexity. Records the start, measures the class hierarchy, finds duplicated and overlapping classes, duplicated functions, hubs, cycles and weak hierarchies with a review script and `cdec abstractions`, finds shared state with many writers, races and long handlers with the behaviour diagrams, chooses the rules to adopt, and splits the refactor into small reviewed designs with a ratchet. Use when you adopt cdec on existing code, audit a codebase, review a class hierarchy, or plan a refactor.
---

# Review an existing codebase and plan its refactor

An existing codebase has a shape already. Before you change it, see it, measure it and
record it. Then change it in small reviewed steps. Each step makes one property better, and
a rule keeps that property from then on.

The principles:

- **Observe before you enforce.** The first runs fail nothing.
- **Record the start.** Each later step shows its distance from the start.
- **Ratchet.** Accept the current issues of a rule, so that only new issues fail. Then
  decrease the accepted issues step by step.
- **One step, one design.** Each step is a model that a senior developer approves.
- **Freeze the behaviour first.** The tests must not change while the structure changes.

The other skills of this bundle:

- `cdec-clean-architecture` — the principles, and the catalogue of smells in its file
  `smells.md`.
- `cdec-design-patterns` — the patterns to refactor toward.
- `cdec-guardrails` — each rule type and tag. Its file `shape.md` explains the layers.
- `cdec-architecture-first` — the procedure for each step.
- `cdec-behaviour` — the diagrams of what the code does: spines, components, the
  solution architecture. `cdec-codebase-tour` uses them to explain the code, and
  `cdec-simplify` to plan and prove a refactor that keeps the behaviour.

## Phase 1 — Record the start

1. If the project has no `.cdec/` folder, run `cdec init --lang <language> --source <source>`.
   Repeat `--source` for several folders. The command records the start in the `history/` folder
   of the codebase and writes its `reference.xmi`. For a project with several languages or
   services, run `cdec codebase add <name> --lang <language> --source <source>` for each one.
   The file `codebases.md` of the `cdec-guardrails` skill tells when to make one or several.
2. Run `cdec snapshot take "Start of the review"`. The Timeline of `cdec ui` starts here.
3. Run `cdec check --fail-on none` and keep the report. Nothing fails.

## Phase 2 — Measure

### Run the review script

The script `review_model.py` in the folder of this skill reads the model of the code. It
reports the candidates for a refactor that no rule of `cdec check` reports.

```bash
cdec parse <source> --lang <language> --out .cdec_cache/review.json
python <folder of this skill>/review_model.py .cdec_cache/review.json --top 20 > .cdec_cache/review.md
```

If `source:` in `rules.yaml` is a list of folders, use
`cdec design .cdec_cache/review.json --from code` as the first command. With several
codebases, do this phase for each one.

`.cdec_cache/` is not committed. Do not write the review model to `.cdec/proposals/`: a file
there is a plan.

| Section of the report | What it means | What to examine |
| --- | --- | --- |
| Same name in more than one place | One concept with two owners, or two concepts with one name | Merge the classes, or rename one |
| Overlapping classes | Two classes share most of their own members, and no common base explains it | A duplicated responsibility, or a missing base or interface |
| Largest classes | Many attributes and operations | A god class. Split it by responsibility |
| Hubs | High fan-in and high fan-out | A change breaks many classes. Split it, or put an interface in front of it |
| Mutual references | Two classes that know each other | Remove one direction, or merge them |
| Deep hierarchies | More than 3 levels of project classes | Replace a level with composition |
| Abstractions with one implementation | An interface or abstract class with one subclass | Speculative generality, unless it is a port or a test seam |
| Abstractions with no implementation | Nothing implements it | Dead code, or an implementation outside the source |
| Data classes | Attributes and no behaviour | In the domain, move the behaviour that uses the fields into the class |
| Long parameter lists | More than 4 parameters | A parameter object, or a split |

The options `--min-shared`, `--min-overlap`, `--max-params` and `--max-depth` change the
limits. Each row is a candidate for a person to judge. It is not a violation.

### Find the duplicated logic

The review script reads the model, so it sees the names of the members, not the bodies.
`cdec abstractions` reads the bodies. It reports the functions, methods and classes that do
the same job, in each language of `cdec`. It writes nothing.

```bash
cdec abstractions --format json > .cdec_cache/abstractions.json
cdec abstractions --verdict equivalent --verdict guard-extension   # the easy merges first
```

Each pair has a verdict. Use it to decide:

| Verdict | The decision |
| --- | --- |
| `equivalent` | Keep one. The other calls it, or goes. |
| `guard-extension` | One shared unit. The guard stays at the caller that needs it. |
| `parameterizable` | Extract one unit. The notes name the parameters. |
| `effect-mismatch` | A design decision: one copy changes state. Extract the pure part, or keep both. |
| `different` | Review by hand. An output has no counterpart. |
| `structural` | Two classes of one shape: a missing base class or generic class. |

Five similar units give ten pairs. Group the pairs by unit before you count the findings.

### Run the observation rules

Add these rules to `.cdec/rules.yaml` and run `cdec check --fail-on none`. They report the
couplings. The YAML of each rule is in the `cdec-guardrails` skill.

| Rule | What the report shows |
| --- | --- |
| `no-cyclic-package-dependencies` | Each package cycle, with its chain |
| `max-class-fanout` with `limit: 10` | The classes that use too many classes |
| `dangling-classes` | The classes that nothing uses |
| `forbidden-package-references` for the layers that you expect | Each edge that goes up |

In `cdec ui`, the **Rules** page tries a rule before you turn it on. It shows the issues
that the rule finds and writes nothing.

### Look at the diagrams

Run `cdec ui` and open the project. On the **Diagrams** page:

1. Open the package diagram. Each edge is a dependency between two packages. Look for
   edges in two directions and for packages with many edges.
2. Open the class diagram of one package. Select a class and press `w` and `s` to walk up
   and down its hierarchy and its references.
3. In the **Visibility** card, set **Namespaces** to **Area**. Classes of one package that
   have edges to many other areas are candidates to move.
4. Save a view of each area of the review with **Shared views**. The views go to
   `.cdec/views/`, so the team can open them in the review.

### Look at the behaviour

In Python, C# and TypeScript, the class diagram is half of the picture. The other half is
who changes what at run time. The `cdec-codebase-tour` skill does this in full. At least:

1. `cdec effects unresolved`. Add the rules of the main libraries to `.cdec/effects.yaml`,
   so that the diagrams are complete.
2. `cdec architecture`, if the code has more than one service.
3. `cdec components --scope subsystem:<namespace>` for each subsystem of the review.
4. `cdec effects who-writes <lane>` for each piece of state that more than one class
   touches.
5. `cdec esd` on the entry points and main loops. Note the hazards.
6. Add the observation rules `max-writers` (`max: 2`) and `forbidden-hazards` as
   warnings. The `cdec-guardrails` skill, file `behaviour-rules.md`, gives the YAML.
7. Save the diagrams in a shared view, `Review: start`. Each later step compares with it.

## Phase 3 — Review the class hierarchy

Answer these questions for each hierarchy of project classes. The `cdec-clean-architecture`
skill gives the smell that each "no" points to, and its fix.

1. **Is the base a real abstraction?** Each subclass can replace the base at each call
   site. A subclass that overrides a method to do nothing, or to raise an error, refuses
   its base.
2. **Is the hierarchy for behaviour, not for reuse?** A subclass that extends a base only
   to reuse its code is a composition in the wrong form.
3. **Is it flat?** Two levels of project classes are usually sufficient.
4. **Is there one hierarchy for each axis of variation?** Two hierarchies that grow
   together (a `PdfReport` for each `PdfExporter`) are one variation in two places.
5. **Does code switch on the type?** A chain of `isinstance` or a `switch` on a type code
   is a missing polymorphic method.

### Find the overlaps and the duplicates

The script finds the overlaps of names and members. Find the overlaps of meaning by hand:

1. Make a table of the classes of the subsystem. For each class, write its responsibility
   in one sentence.
2. Sort the table by the noun of the sentence. Two rows with the same noun are an overlap,
   for example `Customer`, `Client` and `AccountHolder`.
3. For each external system (database, queue, API), list the classes that call it. More
   than one class for one system is a missing adapter.
4. For each business rule, list the classes that apply it. More than one class for one
   rule is a duplication of knowledge.

Decide what to do with each overlap:

| The two classes | The decision |
| --- | --- |
| Have the same responsibility | Merge them. Keep the name that the business uses. |
| Share a part | Extract the part into one class. The two classes use it. |
| Have the same shape and a different meaning | Keep them. Rename them so that the names show the difference. |
| Are a domain type and its copy at a boundary (a DTO) | Keep them, if the boundary is real. Map in the adapter. |

### Assign each class to a layer

Make a table with one row for each class: its package, its responsibility and its target
layer. A class that needs two layers is a class to split. A layer with one or two classes
is probably not a layer. The `cdec-guardrails` skill, file `shape.md`, gives the layers and
the matrix.

## Phase 4 — Design the target

1. Start a design from the code. It records its starting point and its reason:

   ```bash
   cdec design .cdec/proposals/target.json --from code --title "Target architecture" -m "why"
   ```

2. Edit the model to the target: the layers, the merged classes, the extracted ports, the
   split hubs. The format is in the `cdec-architecture-loop` skill.
3. Run `cdec propose .cdec/proposals/target.json`. Green is what the code must add, red is
   what it must remove.
4. Get the approval of the target as a direction, not as one change. Do not lock it yet.

`cdec info .cdec/proposals/target.json` shows the distance from the code to the target:
the classes still to build, to change, and the classes that the target does not plan.

## Phase 5 — Plan the refactor as steps

Divide the distance into steps. Each step is one design, one approval and one merge. Do the
steps in this order. Each one makes the next one smaller.

| Order | Step | The rule that keeps the result |
| --- | --- | --- |
| 0 | Freeze the behaviour: lock the characterisation tests | `implementation-locks` with `targets` |
| 1 | Delete the dead classes | `dangling-classes` |
| 2 | Break the package cycles | `no-cyclic-package-dependencies` |
| 3 | Merge the duplicated classes | `no-new-classes` on the merged area, for one step |
| 3a | Merge the duplicated functions | `abstraction-candidates`, with the pairs of today as exceptions |
| 4 | Extract a port at each boundary to the outside world | layer rules, `frozen-members` on the port |
| 5 | Move the construction into a composition root | `no-instantiation`, the composition rule |
| 6 | Split the god classes and the hubs | `max-class-fanout` |
| 7 | Flatten the hierarchies, replace inheritance for reuse with composition | `sealed`, `new-class-constraints` |
| 8 | Move each class into its layer | the layer rules as errors |
| 9 | Give each shared state one owner, and remove the races | `writers-only`, `context-boundaries`, `forbidden-hazards` (the `cdec-simplify` skill) |

### Step 0 — Freeze the behaviour

A refactor changes the structure and keeps the behaviour. The tests prove the behaviour, so
they must not change during the refactor. In Python, C# and TypeScript, also freeze what
the refactored functions touch with `effect-signature-lock`, and the order of the main
loops with `spine-lock`. The `cdec-simplify` skill, Phase 3, tells which lock fits which
step. Lock the tests:

```yaml
  - id: frozen-tests
    type: implementation-locks
    severity: error
    targets: ["tests.characterisation.**"]
```

A person runs `cdec check --automatic-exceptions locks` to record the digests. Then a change
to a locked test fails the gate. Before the refactor, write a characterisation test for each
class that a step changes and that has no test.

### Each step

1. Start a design for the step from the code:
   `cdec design .cdec/proposals/<step>.json --from code --title "<step>" -m "why"`.
2. Change only what the step needs. Copy the target of Phase 4 for that part.
3. `cdec propose`, and get the approval.
4. `cdec plan lock <step>.json --title "<step>" -m "why"`. Then `cdec check` fails until
   the code matches the step.
5. Do the refactor. Run `cdec check` after each change. The tests must pass. Compare the
   spines of the changed functions with the start: `cdec esd <function> --against
   view:<the review view>`. Each `+` and `-` must be one that the step planned.
6. `cdec snapshot take "<step>"`. The snapshot that matches the locked plan ends the plan.
7. Turn on the rule of the step as an error. Its exceptions are now the work list of a
   later step, or zero.

Do not combine two steps in one design. A big design is a big review, and a big review is
a slow approval.

## Phase 6 — Adopt the rules with a ratchet

Turn each rule from observation into a gate:

1. Add the rule as an error.
2. Run `cdec check --automatic-exceptions rules`. Each current issue becomes an exception.
   A person approves this. New issues now fail.
3. Fix the exceptions in the steps of Phase 5. After each step, run
   `cdec exceptions prune` to remove the exceptions whose issue is gone.
4. The count of exceptions is the debt. Report it after each step with
   `cdec exceptions list`.

Turn on the rules in the order of the `cdec-guardrails` skill, file `shape.md`, section
"A rule set to start with". Add `frozen-rules` before the first tag, so that a tag cannot
disappear.

## The refactor plan

Write the plan in this form, and give it to the reviewer before the first step.

```markdown
# Refactor plan: <subsystem>

## Start
- Snapshot: <id>     `cdec check --fail-on none`: <N> issues
- Review report: .cdec_cache/review.md

## Findings
| # | Finding | Evidence | Decision |
| 1 | `Customer` and `Client` overlap 80% | review report, overlapping classes | Merge into `Customer` |
| 2 | `fetch_text` and `fetch_json` are `parameterizable` (0.98) | `cdec abstractions` | One `fetch(decode)` |

## Target
- Model: .cdec/proposals/target.json   `cdec info`: <to build / to change / unplanned>
- Layers and matrix: <the allow matrix or the folder rules>

## Steps
| Order | Step | Design file | Rule turned on after it | Status |
| 0 | Lock the characterisation tests | — | implementation-locks | |

## Debt
| After step | Exceptions | Cycles | Classes over fan-out |
```

## Do not do these things

- Do not refactor and change the behaviour in the same step.
- Do not change a locked test to make a refactor pass.
- Do not turn on each rule as an error on the first day. On old code, that is a wall of
  errors, and the team turns the rules off.
- Do not accept the current issues without a plan to decrease them. An exception list that
  only grows is a disabled rule.
- Do not move classes between packages without a new reference. In Python, the package
  name is the folder, so a move is a removed class and an added class.
