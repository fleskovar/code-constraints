---
description: Reviews a change (a branch, a pull request, the work since a snapshot or a release) with code-constraints and tells the team how the code evolved. Compares the class structure, the watched spines, the execution spines of the changed functions, the component views and the solution architecture with the base version, reads the ledger diffs of the locks, and writes a change report that names each new effect, writer, hazard and relation. Use when you review a pull request, prepare a release note for developers, explain what a branch does, or track how a subsystem changed over time.
---

# Review a change and tell how the code evolved

A text diff shows lines. A reviewer needs to know what the change does: which new state it
writes, which new service it calls, which steps a main loop gained, which hazard it adds or
removes. `cdec` compares each diagram with the base, so the review can say that in a few
lines.

The `cdec-behaviour` skill explains the diagrams and their comparison. This skill does
not change code, rules or baselines.

## Step 1 — Fix the two versions

| Review of | Base | Head |
| --- | --- | --- |
| A branch or pull request | `rev:<target branch>`, for example `rev:origin/main` | the working tree |
| Work since a snapshot | `snapshot:<id>` (`cdec timeline` lists them) | the working tree |
| Work since a release | `rev:<tag>` | the working tree, or check out the next tag |
| A saved set of diagrams | `view:<name>` | the working tree |

Fetch the base first (`git fetch`). `rev:` reads it from a temporary checkout, so the
working tree is not touched.

## Step 2 — Collect the evidence

Run these, and keep the output. Skip what the project does not have.

```bash
git diff --stat <base>...HEAD                  # the files
cdec check --base-ref <base>                   # the gate, against the base
cdec diff <base> HEAD --lang <language> --subpath <source> --out .cdec_cache/change.xmi
cdec spines --against rev:<base>               # every watched function
cdec architecture                              # the services, if there are several
```

With several codebases (`cdec codebase list`), `cdec check` covers all of them. Run the other
commands with `--codebase <name>` for each codebase that has changed files. `cdec diff` takes one
folder in `--subpath`: run it one time for each source folder.

`cdec diff` compares two commits, so commit the work first, or read the structure from
the class diagram of `cdec ui` instead. Open the annotated XMI from the home page of
`cdec ui`: the added classes and members are green, the removed ones red.

Then, for each function that the change touches and that has effects (start with the
handlers, loops and writers that `git diff` names):

```bash
cdec esd <function> --against rev:<base>
```

For each subsystem that the change touches:

```bash
cdec components --scope subsystem:<namespace> --against rev:<base>
```

Read the lock ledgers in the diff of `.cdec/rules.yaml`. A change to `effect_locks:` or
`spine_locks:` is a behaviour that someone accepted. The lines show what changed.

## Step 3 — Read the evidence

Rank the findings in this order. The first ones need a reviewer's attention.

| Finding | Where it shows | Why it matters |
| --- | --- | --- |
| A new hazard | `+` hazard in `esd --against` or `spines --against` | A possible lost update, dual write or lost failure. |
| A new relation between services, or one that is `undeclared` | `cdec architecture`, `cdec check` | New coupling across processes. |
| A new writer of shared state | `+` edge `W`/`M` in `components --against` | One more place that can break an invariant. |
| A new write across contexts | `+` edge with `!unguarded_write` | A race. |
| A changed watched spine | `cdec spines --against` | The main loop or handler does something new. |
| A re-recorded lock | the ledger diff of `rules.yaml` | A frozen behaviour was changed on purpose. Who approved it? |
| A new effect on an existing function | `~` step, or a new lane | A function that read now writes, or calls a new system. |
| New `?` steps | `?` in a spine | Behaviour that the analysis cannot see. |
| A removed hazard, writer or relation | `-` lines | The good news. Say it. |
| Structure: classes and members added or removed | `cdec diff` | The usual review. |

A `no change` on a watched spine is evidence too: the refactor kept the main loop.

## Step 4 — Keep the evidence

1. In `cdec ui`, on the **Diagrams** page, open each diagram that the report cites. Set
   **Compare with…** to the base, and save it to a shared view named after the change:
   `PR 142: payment retries`. Reviewers open the view and see the same marks.
2. After the merge, run `cdec snapshot take "<change>"`. The next review compares with it.

If the author or a reviewer asks why the behaviour changed, show the findings as a walkthrough
with `cdec show`. A step can show a function before and after the change, with text between the two. A
`components` step with `against` and a short `focus` shows which parts of the system the change
connects. The `cdec-walkthrough` skill tells how. `cdec walkthrough list <class>` finds the earlier decisions
that the change goes against. If the answer matters after the merge, save the walkthrough.

Do not run **Record all again** on a view the team uses. It moves their baseline.

## Step 5 — Write the change report

Write it for the reviewers of the change: developers who know the codebase and not this
branch. Lead with what changed in the behaviour. Keep each line to one fact and its
evidence.

```markdown
## What this change does to the behaviour

**Base:** origin/main @ <commit>   **Head:** <branch> @ <commit>

### Needs attention
- New hazard `dual_write` in `orders.OrderService.place`: writes `db (orders)`, then
  emits on `kafka (orders)` with no guard over both.
  `cdec esd orders.OrderService.place --against rev:origin/main`
- New relation `payments → postgres (orders)`, not declared in `.cdec/architecture.yaml`.

### Behaviour changes
- `Game loop` (`game.Game.tick`): + `draw(world)` after `step(dt)`. Planned in <proposal>.
- `Cart.total` has a new writer: `CartView.on_click` (through `Cart.add`).

### Kept as before
- The spines of `checkout.place` and `payments.capture`: no change.

### Structure
- + `RetryPolicy` (application), − `LegacyRetrier`.

### Approvals in this change
- `spine_locks: game.Game.tick` re-recorded (+1 step).

### Open questions
- Can two `place` calls for one order run at once? If yes, the `exposure` on `orders` is real.

Diagrams: shared view `.cdec/views/pr-142-payment-retries.json`
```

If the change has no behaviour change, say so in one line, and give the commands that
show it.

## Track a subsystem over time

To tell how an area evolved over several releases:

1. List the points: `cdec timeline` for the snapshots, `git tag` for the releases.
2. For each pair of neighbouring points, run `cdec spines --against` and
   `cdec components --scope subsystem:<area> --against` with the older point.
3. Count per point: steps of each watched spine, writers of each owned state, hazards,
   undeclared relations, unknown calls.
4. Write one table, one row per point. A count that only grows is a trend for the team.

## Do not do these things

- Do not summarise the text diff. The reviewers have it.
- Do not call a new hazard a bug. Give the steps and the question to answer.
- Do not run `cdec check -A …`, `cdec reference set` or **Record all again** during a
  review. A review reads.
- Do not leave out a re-recorded lock. It is the most important approval of the change.
