---
description: Runs the `cdec check` gate of code-constraints and resolves its failures. Read the report, find the issue keys, and choose between a code fix, a design change, a recorded exception and a rule change. Use before and after each code change in a project that has a `.cdec/` folder, and when `cdec check` fails or blocks a change.
---

# Run the gate and resolve its failures

`cdec check` is the full gate. It runs each rule in `.cdec/rules.yaml` and gives one
report and one exit code. There is no second command to run.

## Run the gate

```bash
cdec check                              # the full gate, for each codebase of the project
cdec check --codebase backend           # one codebase. With several, --log-out, --json-out
                                        # and --rules-file need this option
cdec check --format json                # the same report as JSON
cdec check --log-out check.log          # also write the report to a file
cdec check --base-ref origin/main       # diff rules compare with a git revision
cdec check --rules-file fast            # only the rules in .cdec/rules/fast.yaml
cdec check --fail-on warning            # warnings also fail the run
```

| Exit code | Meaning |
| --- | --- |
| `0` | No issue at or above the `--fail-on` severity. |
| `1` | One or more issues. Read the report. |
| `2` | The configuration is not valid: no `rules.yaml`, an unknown rule type, or a language mismatch. |

Run the gate at these times:

1. Before you start, so that you know which issues exist without your change.
2. After each step of the implementation.
3. Before you report the task as complete.

With the MCP tools, `cdec_check` runs the gate and `cdec_issues` gives the issues as a
list. The keys are the same as the keys of the command line.

## A project with several codebases

`cdec check` prints one section for each codebase, for example `== backend ==`. An issue key
belongs to the codebase of its section. Give that name to each command that you run for the
issue:

```bash
cdec explain <key> --codebase backend
cdec exceptions allow <key> --reason "<why>" --codebase backend
```

The Stop hook checks each codebase, also the ones that you did not change. If a command stops with
"Name one with --codebase", it works on one codebase: add the option. The file `codebases.md`
of the `cdec-guardrails` skill has the full list. The MCP tools take the name as `config_dir`.

## The Stop hook and a locked plan

A person can lock a plan in the Timeline drawer of the web app, or with
`cdec plan lock <plan>`. Then three things are true:

- The plan is the goal in `.cdec/reference.xmi`.
- The rule `locked-plan` fails for each class, base, attribute or method of the plan that
  the code does not have, and for each class that the plan does not have.
- A Stop hook in `.claude/settings.local.json` runs `cdec check` before you end a turn.
  While the check fails, you get the report and you continue.

To see the locked plan, run `cdec timeline`. The MCP tool is `cdec_timeline`, and its
field `locked_plan` names the plan.

Build the plan until `cdec check` passes. Then run `cdec snapshot take "<what you built>"`
(MCP: `cdec_snapshot_take`). When the code matches the plan, the snapshot ends the plan:
the plan gets the snapshot as its end, and the rule `locked-plan` goes.

Do not remove the rule, the hook or the lock: the person unlocks the plan. If a fix needs
a decision of the person, stop and ask. The hook lets you stop when one more attempt gives
the same report.

## Read the report

```
[catalog-is-a-leaf-package] (error)
  - [V-DD3EA5B2] catalog — Layering violation: 'catalog' must not depend on 'orders'. ...

[tags-must-be-honoured] (error)
  - [F-5A5D24E3] orders.CheckoutService.quick_receipt — orders/billing.py:97: ... constructs 'Receipt' outside its designated factory (ReceiptFactory).

Summary: 2 error(s), 0 warning(s).
```

- The heading is the `id` of the rule in `.cdec/rules.yaml`. Read that entry, and read its
  `message:`. The message tells you why the rule exists and how to fix the issue.
- Each issue starts with a stable key. The prefix names the engine:

  | Prefix | Engine | The question it answers |
  | --- | --- | --- |
  | `V-` | Model rules | Did the architecture drift, and does it obey the written laws? |
  | `F-` | `tag-conformance` | Does the code obey its constraint tags? |
  | `L-` | `implementation-locks` | Did a frozen implementation change? |
  | `R-` | `reference-architecture`, `architecture` | Is the public shape different from the reference? Do the services talk as declared? |
  | `E-` | Behaviour rules | Does the code do only what it may: effects, writers, hazards, contexts, locked behaviour? |
  | `T-` | Trait conflicts | Do the code and `.cdec/rules.yaml` declare a trait the same way? |

- A key comes from what the issue is, not from where it is. It stays the same when the
  code moves or when the format changes.
- Read the **skipped** list. A skipped rule did not run. It is not a pass. Two usual causes
  are a `scope: diff` rule with no baseline, and a tag rule on Svelte. Behaviour rules
  are skipped for languages without a behaviour model (Odin, Lua, Julia, Svelte).
- `cdec explain <key>` prints the evidence behind one issue. For an `E-` key, it gives the
  chain of calls behind each effect, the steps of a hazard and its fix. `--diagram` adds
  the spine of the function.

## Decide what to do

Find the cause first. Then use the first row that applies.

| The cause | What you do | Approval |
| --- | --- | --- |
| The code is wrong. It breaks a constraint that is correct. | Fix the code. This is the usual case. | Not necessary |
| The design changed on purpose. | Use the `cdec-architecture-first` skill: change the model, propose it, then run `cdec reference set`. | Necessary |
| One known case is acceptable, and the rule stays correct for all other cases. | Record an exception: `cdec exceptions allow <key> --reason "..."`. | Necessary |
| The rule is wrong for the project. | Change the rule in `.cdec/rules.yaml`, and give the reason. | Necessary |

When approval is necessary, stop and ask. Give the key, the message, the cause and your
recommendation. Do not select the second, third or fourth row because the first row is
more work.

### Fix by engine

**`V-` — a model rule.**

- `forbidden-references`, `forbidden-package-references`, `layer-dependencies`: remove the
  reference, or invert it. Define an interface in the lower layer and implement it in the
  higher layer.
- `no-cyclic-package-dependencies`: move the shared types to a leaf package, or invert one
  direction with an interface.
- `subclass-naming`: rename the class so that it matches the pattern.
- `max-class-fanout`: split the class, or make it depend on an interface.
- `dangling-classes`: delete the dead class. If a framework creates it, ask to add it to
  `entry_points`.
- `new-class-constraints`: make the new class extend an approved base, or correct the
  modifier or the metaclass that the message names. Do not add a new base class without
  approval.
- `no-new-classes`, `no-removed-classes`, `frozen-members`: the shape changed against the
  baseline. Revert the change, or go through the design loop.
- `frozen-rules`: a constraint tag was removed or its arguments changed. Put the tag back
  exactly as it was.
- `abstraction-candidates`: two functions, methods or classes do the same job. See the
  next section.

**`V-` from `abstraction-candidates` — two units do the same job.**

The issue names the two units, the verdict, the score and one note for each difference.
To see the full report of all pairs, run `cdec abstractions` (`--format json` for a script).
Read both units before you change one. Then use the row of the verdict:

| Verdict | What you do |
| --- | --- |
| `equivalent` | Keep one unit. Call it from the other place, or delete the other unit. |
| `guard-extension` | Keep the guard where it is necessary. After the guard, call the other unit. |
| `parameterizable` | Extract one unit. Make each difference that the notes name into a parameter. |
| `effect-mismatch` | Stop and ask. One unit changes state that the other does not change, so a merge changes the behaviour. If the person agrees, extract only the pure part, or give the effect as a callback. |
| `different` | Stop and ask. An output of one unit has no counterpart in the other. |
| `structural` | Two classes have the same shape. Propose one base class or one generic class with the `cdec-architecture-first` skill. |

- If the merge removes or renames a public member or a class, it is a design change. Use the
  `cdec-architecture-first` skill before you change the code.
- Run the tests after the merge. The behaviour must not change.
- If the two units must stay apart (two policies that change for different reasons), ask
  for an exception for that one pair. The key names the pair: it stays valid when the score
  or the verdict changes.
- Do not change one copy only to lower its score below the threshold. The duplication stays.

**`F-` — the code does not obey a tag.**

- `factory`: get the object from the designated factory. Do not construct it directly.
- `no-instantiation`: inject the collaborator. Do not construct it in the tagged class.
- `immutable`: return a new instance. Do not assign to a field after construction.
- `sealed`: hold an instance of the sealed class. Do not extend it.
- A false positive in Python is possible, because a call to a capitalised name counts as a
  construction. The fix is a wider `allow=[...]` on the tag. That edit changes a tag, so
  `frozen-rules` reports it. Ask for approval first.

**`L-` — a frozen implementation changed.**

- Revert your change to the locked body. This is the only fix that you can do alone.
- If the task cannot be done without the change, stop and tell the user. A lead approves
  the change with `cdec check --automatic-exceptions locks --target <element> --force`.
  The `--target` option limits the approval to that element.
- A `missing` lock means that a new `@locked` tag has no recorded digest. Ask before you
  run `cdec check --automatic-exceptions locks`. That command only adds digests.

**`E-` — a behaviour rule.** Run `cdec explain <key> --diagram` first. The `cdec-behaviour`
skill, file `reading.md`, tells what each hazard and overlay means.

- `forbidden-effects`: the function, or a callee, does I/O, reads the clock or emits where
  it may not. Follow the chain of `cdec explain` to the call that brings the effect. Move
  that call out, behind a port, or to the caller. Do not wrap it to hide it.
- `forbidden-interactions`, `writers-only`, `max-writers`, `@owns`: a component changes
  state that it may not change. Ask the owner to do it: call a method of the owner, or
  send it a command.
- `context-boundaries`: a write crosses into the state of another context. Send it through
  a queue to the owner's context, or guard it. Do not mark the lane as protected in
  `.cdec/effects.yaml` unless the system really protects it.
- `forbidden-hazards`: read the steps of the hazard. `exposure`: one atomic statement or a
  guard. `held_value`: read again after the wait. `dual_write`: an outbox, or one writer.
  `unobserved_future`: await it, or handle its error. If the hazard cannot happen (one
  writer, a strong isolation), say so and ask. The answer goes in `resources:` or
  `multiplicity:` of `.cdec/effects.yaml`, with approval.
- `require-guard`: put the write inside the guard that the rule names.
- `max-spine-steps`: split the function where its jobs change, not at a random line.
- `no-retained-escape`: do not store the handle. Pass it per call.
- `trace-agreement`: `unpredicted` means a rule of `.cdec/effects.yaml` is missing or
  wrong. `unmatched` means the code changed since the trace was recorded.
- `effect-signature-lock`, `spine-lock`: a frozen behaviour changed. Like a lock, it has no
  exception. Compare with `cdec esd <function> --against rev:<base>`. If you did not
  intend the change, revert it. If the task needs it, stop and show the ledger diff to a
  lead, who runs `cdec check -A effects --target <function> --force` or
  `cdec check -A spines --target <function> --force`. An `unrecorded` issue is a new
  target: ask before you run `cdec check -A effects` or `cdec check -A spines`. These only
  add.
- `tag-conformance` on `spine`: `outside` means an effect on a lane that `allow` does not
  list. `hazard` means the spine shows a hazard that `forbid` names.

**`R-` — the public shape is different from the reference.**

- If you did not intend the change, revert it. The report names the class and the member.
- If the reference is the target of an approved proposal, the issue is work that is still
  to do. Continue the implementation until the code matches.
- If you intended the change and no proposal covers it, go through the design loop.
- From the `architecture` rule: `undeclared` means the code has a relation between services
  that `.cdec/architecture.yaml` does not allow. Remove it, or ask to declare it.
  `ownership` means a container writes a table or topic of another. `stale` means a
  declared relation that no code does. `new-relation` and `new-container` compare with the
  pinned baseline: a decision for a person.

**`T-` — the code and `.cdec/rules.yaml` disagree about a trait.**

- The message names both declarations, with file and line. It cannot be accepted as an
  exception, and cdec does not choose.
- Do not pick a side. Tell the user what each side says and ask: change the tag in the code,
  change the entry in `.cdec/rules.yaml`, or delete one of them. Then make that change.

## Record an exception

Do this only after a person approves it.

```bash
cdec exceptions allow V-DD3EA5B2 --reason "legacy adapter, removal tracked in ARCH-42"
```

For many issues at one time:

```bash
cdec exceptions review --out review.txt     # one line for each issue
#  add [ALLOW: the reason] to each line that the reviewer accepts
cdec exceptions patch --file review.txt
```

| Command | Effect |
| --- | --- |
| `cdec exceptions list` | Show the recorded exceptions and their reasons. |
| `cdec exceptions remove <key>` | Remove an exception, so that the issue blocks again. |
| `cdec exceptions prune` | Remove the exceptions whose issue does not occur any more. |

- Always give a reason. The exception goes into a committed file, and a person reviews it.
- One exception covers one element. Prefer it to an `ignore:` glob, which stops the rule
  for each element that matches.
- For `abstraction-candidates`, one exception covers one pair. The other pairs of the same
  units still fail. Example: `cdec check` reports four pairs, and the reviewer accepts one.
  Give `cdec exceptions allow` the key of that pair only.
- `cdec exceptions allow` refuses an `L-` key. A lock has no exception.
- A file from `cdec check --log-out` also works as the input of `cdec exceptions patch`.

## Commands that need explicit approval

These commands change what the gate accepts. Do not run them on your own initiative.

| Command | What it accepts |
| --- | --- |
| `cdec exceptions allow`, `cdec exceptions patch` | One or more named issues. |
| `cdec check --automatic-exceptions rules` | Each current issue, except the lock issues. |
| `cdec check --automatic-exceptions reference` | The current code as the new reference. |
| `cdec check --automatic-exceptions locks` | New digests for newly tagged code. It only adds. |
| `cdec check --automatic-exceptions locks --force` | Each change to frozen code. Only a lead approves this. |
| `cdec check --automatic-exceptions locks --target <glob> --force` | The change to the named elements only. Only a lead approves this. |
| `cdec check --bypass-locks` | A run that ignores lock issues. It prints an audit banner. |
| `cdec check --automatic-exceptions effects` / `spines` | New effect signatures or spine shapes. They only add. |
| `cdec check --automatic-exceptions effects` / `spines` `--target <glob> --force` | A changed behaviour of the named functions. Only a lead approves this. |
| `cdec architecture --derive`, `cdec architecture --pin` | A new declared architecture, or a new baseline of it. |
| **Record all again** on a shared view of `cdec ui` | A new snapshot that the team compares with. |
| `cdec reference set` | A new target architecture. |
| `cdec plan lock`, `cdec plan accept` | A plan as the new target. The lock also adds the rule `locked-plan` and the Stop hook. |
| `cdec plan unlock`, `cdec plan delete` | The end of the lock on a plan. |
| `cdec agent-hook off` | A turn that ends with no `cdec check`. |
| `cdec timeline rollback`, `cdec timeline restart`, `cdec snapshot delete` | The loss of snapshots. They do not come back. |

The MCP tools `cdec_allow`, `cdec_accept`, `cdec_reference_set`, `cdec_plan_lock`,
`cdec_plan_review`, `cdec_plan_unlock`, `cdec_plan_delete`, `cdec_agent_hook`,
`cdec_timeline_rollback`, `cdec_timeline_restart` and `cdec_snapshot_edit` (delete) have
the same effects and need the same approval.

`cdec snapshot take` (MCP: `cdec_snapshot_take`) needs no approval. It only adds a
snapshot, and it writes nothing when the code did not change.

`cdec` refuses to delete a snapshot, a plan or the decision log that a saved walkthrough shows.
Do not delete a file of `.cdec/walkthroughs/` to get past this. Ask a person.

## Things that you must not do

- Do not delete a constraint tag so that a check passes.
- Do not change a rule to `severity: off` or `severity: warning` so that a check passes.
- Do not add an `ignore:` glob so that a check passes.
- Do not report "the gate passes" when a rule was skipped or bypassed. Report the skip.
- Do not edit the `exceptions:` or `locks:` sections of `.cdec/rules.yaml` by hand. The
  tool writes them.
