---
description: Explains an existing codebase, or one subsystem of it, with the diagrams of code-constraints, from the services down to single functions. Goes top-down through the solution architecture, the package and class diagrams, the component views and the execution spines of the entry points and main loops, writes a behaviour map that a new developer can read, keeps the diagrams in a shared view, and tags the functions to watch. Use when you join a codebase, onboard someone, must explain how a subsystem works, or need to understand code before you change it.
---

# Tour an existing codebase

The goal is a map that a person can read in fifteen minutes: what runs, what talks to what,
who owns which state, and what the main loops do, step by step. Each claim of the map points
to a diagram that a reader can open again.

Go from the outside in. Stop at the depth that the question needs.

| Level | Diagram | Answers |
| --- | --- | --- |
| 1. The system | `cdec architecture` | Which services, stores, topics and external systems exist, and how they connect. |
| 2. The structure | Package and class diagrams (`cdec ui`) | How the code is organised, and which classes are hubs. |
| 3. The interaction | `cdec components` | Who reads and writes which state, inside a subsystem. |
| 4. The behaviour | `cdec esd` | What each entry point and main loop does, in order. |

The `cdec-behaviour` skill explains each diagram. Its file `reading.md` tells how to read
them, and `review-targets.md` which functions to draw.

## Step 0 — Set up, and write nothing in the code

1. If the project has no `.cdec/` folder, run `cdec init --lang <language> --source <source>`.
   It writes only `.cdec/`. Ask before you commit it.
   If the project has `.cdec/`, run `cdec codebase list`. With several codebases, do steps 2
   to 4 for each codebase that the question needs, with `--codebase <name>`.
2. Run `cdec snapshot take "Start of the tour"`. A later reader can compare with it.
3. Run `cdec effects unresolved | head -30`. If one library dominates the list, add its
   rules to `.cdec/effects.yaml` first. The `cdec-behaviour` skill tells how. A spine full
   of `?` hides what the code does.

The tour reads. It does not change source code. Only the last step proposes tags.

## Step 1 — The system

Run `cdec architecture`. If there is one container, write one line about it and go to
step 2.

Otherwise, for each container write: what it is (service, app, job), its language, how many
copies run, the stores and topics it reads and writes, and the external systems it calls.
Read the `unresolved` list: each item is a relation that a person must explain.

If the team has no `.cdec/architecture.yaml`, do not write one now. `cdec architecture
--derive` writes the first one. That is a decision of the team, so propose it at the end.

## Step 2 — The structure

Run `cdec ui` in the folder of the project. It opens the project. With several codebases, it
opens an overview: choose the codebase there, or in the list at the top.

1. On the **Diagrams** page, open the package diagram. Name the layers that you see, and
   each edge that goes the wrong way.
2. For the packages of the area, open the class diagram. Note the hubs: the classes with
   many edges in and out.
3. Optionally, run the review script of the `cdec-brownfield` skill for the numbers.

## Step 3 — The interaction

For each subsystem of the area:

```bash
cdec components --scope subsystem:<namespace>
```

Write down:

- **The owner of each piece of state.** `cdec effects who-writes <lane>` for each field,
  table or topic that more than one class touches. One writer is an owner. Many writers
  are a finding.
- **The contexts.** If the code has threads, a UI, a network loop or workers, ask the team
  for the execution contexts and write them as `contexts:` in `rules.yaml` (after
  approval). Then `cdec components --scope context:<name>` shows the writes that cross.
- **The overlays.** Each `!unguarded_write`, `!held_read` and `!retained_access`.

For a class that the question is about, use `cdec components --scope component:<Class>`. For a map of
the area, use `cdec components --focus <class>,<package>,<package>`: each package is one box.
In `cdec ui`, right-click the class on the class diagram and choose **Component diagram**.

## Step 4 — The behaviour

Choose the functions with the file `review-targets.md` of the `cdec-behaviour` skill: the
entry points and main loops first, then the writers of shared state. Five spines are
usually enough.

For each one:

```bash
cdec esd <function>
cdec effects of <function>          # the chain of calls behind each effect
```

Write it in one paragraph: what it does, in order, in the words of the business; where it
waits; what it writes; and each hazard, with the steps. In `cdec ui`, right-click the
method on the class diagram and choose **Execution spine**.

With OpenTelemetry traces in `.cdec/traces/`, add `--traces .cdec/traces`. Steps that ran
are marked `◉`, and a hazard that a run demonstrated is `observed`.

## Step 5 — Keep the map

1. On the **Diagrams** page, save each diagram of the tour in one shared view with
   **Save to view**, named after the area: `Tour: checkout`. The file goes to
   `.cdec/views/`. Each diagram names the snapshot of today.
2. Write the behaviour map (below) to the file that the user asks for. A good default is
   `docs/behaviour/<area>.md`. Link each claim to the command that shows it.
3. Run `cdec snapshot take "Tour of <area>"`.
4. To explain the main flow to a person, make a walkthrough. Follow one real case from its start to
   its end. Show the extracts of the code that call each other between the paragraphs, and link each
   call to the part that it calls. Then offer to save
   it with `cdec walkthrough save`, so that the next developer can open it. The
   `cdec-walkthrough` skill tells how.

## Step 6 — Propose what to watch

Propose, and do not apply without approval:

- A `spine` tag on each main loop and entry point that the map describes, with `name`
  set. Then each snapshot records them, and `cdec spines --against` compares them later.
- `contexts:` in `rules.yaml`, if the code has more than one execution context.
- `.cdec/architecture.yaml` from `cdec architecture --derive`, if there is more than one
  container.
- The behaviour rules that would have caught the findings. The `cdec-guardrails` skill,
  file `behaviour-rules.md`, gives the YAML. Add them first with `severity: warning`.

## The behaviour map

```markdown
# <Area>: how it works

Snapshot: <id>   Shared view: .cdec/views/<file>.json   Unknown calls: <N>

## The system
<containers, stores, topics, external systems; one line each. Or "One process.">

## The structure
<the layers and the hubs, in three to five lines>

## The state and its owners
| State (lane) | Owner | Other writers | Context |
| `orders` table (db) | OrderRepository | — | request |

## The main flows
### <Entry point or loop> (`cdec esd <qualified name>`)
<one paragraph: the steps in business words, the waits, the writes>
Hazards: <each hazard and its steps, or "none">

## Findings
| # | Finding | Evidence | Severity |
| 1 | Two writers of `Cart.total` | `cdec effects who-writes Cart.total` | medium |

## Unknowns
<the calls that stay unresolved, and what they probably do>

## Proposed next steps
<the tags to watch, the contexts, the rules, each waiting for approval>
```

## Do not do these things

- Do not draw every function. A map of everything is a map of nothing.
- Do not state a hazard as a bug. Write it as a question with its steps.
- Do not guess what an unknown call does. List it.
- Do not edit source code, `rules.yaml` or `effects.yaml` during the tour without approval.
- Do not save a view over a view that the team uses. Make a new one.
