---
description: Runs the propose, review and lock loop of code-constraints. Write a JSON model of the target architecture, show it in the browser as a diff against the code with `cdec propose`, change it until the reviewer agrees, then lock it with `cdec reference set`. Use when you propose, discuss or review a class or package design, compare a design with the code, or update the reference architecture.
---

# The propose, review and lock loop

The reviewer looks at live diagrams in a browser. You edit one JSON model file, push it to the
viewer, and open the browser on the diagrams of the question with `cdec show`. The diagram diff
is the review medium. The reviewer answers in the chat, or with comments next to the diagram.
Use the chat for reasons and decisions. Do not paste the full model or raw XMI into the chat for review.

To decide when a change needs this loop, use the `cdec-architecture-first` skill.

## The loop

```bash
# 1. Get a model that you can edit. Use ONE of these.
cdec parse <source> --lang <language> --out target.json   # start from the code
cdec design target.json --from code                       # the same, for several source folders
cdec convert .cdec/reference.xmi target.json              # start from the locked design

# 2. Edit target.json until it shows the target architecture.

# 3. Save it as a proposal. Then open the browser on the diagrams under discussion.
cdec propose target.json --no-browser --focus pkg.ClassA,pkg.ClassB
cdec show review.yaml

# 4. Discuss. Read the comments with `cdec comments`. Edit target.json, and run the two
#    commands of step 3 again. Repeat.

# 5. Lock the design. Do this ONLY after the reviewer approves the current model.
#    When `cdec comments` prints "APPROVED target.json", the page did it. Skip this step.
#    Give the goal a name and the reason. The project history records both.
cdec reference set target.json --title "<goal>" -m "<why>"   # writes .cdec/reference.xmi

# 6. The gate now compares the code with the locked design.
cdec check
```

`<language>` is one of `python`, `csharp`, `typescript`, `svelte`, `odin`, `lua`, `julia`.
`.json` and `.xmi` model files are interchangeable in each command.

In a project with several codebases, a proposal belongs to one codebase. Add
`--codebase <name>` to `cdec propose`, `cdec design` and `cdec reference set`. If a change
touches two codebases, make one model and one proposal for each.

If `cdec` is not on `PATH`, use `python -m code_constraints.cli <command>`.

## Show the diagrams and read the comments

`cdec show FILE` opens the browser on a walkthrough. Each step has a story, with paragraphs and
blocks of code, and a diagram next to it. The reviewer goes on with **Next**, and can comment. Use it for each discussion of a design or of how the code works. Do
not describe in the chat a diagram that the reviewer can look at.

```yaml
# review.yaml. JSON works too, and `cdec show -` reads stdin.
title: Split the tax rules
steps:
  - diagram: class
    model: proposal:target.json
    focus: [billing.Invoice, billing.TaxPolicy]
    title: One owner for the rate
    highlight: [billing.TaxPolicy, billing.Invoice.settle]
    note:                                 # a text, or texts and extracts of the code in order
      - "`Invoice` computes the amount to pay. Today it also knows the tax rate:"
      - symbol: billing.Invoice.settle
        mark: ["amount * 1.21"]
      - >-
        The rate `amount * 1.21` changes by region, and the invoice does not. `TaxPolicy` is new,
        and it holds the rate. `Invoice.settle` asks it.
  - title: Invoice asks for the rate      # no `diagram`: stay on the one before
    highlight: [Invoice -> TaxPolicy]
    note: "`TaxPolicy` does not know `Invoice`. A test of a rate thus needs no invoice."
```

The `cdec-walkthrough` skill tells how to write the story, and it has the full format. Read it
before you write a file with more than two steps.

- The command checks each step. If a name does not exist, it shows nothing and tells you the
  names that exist. Correct the file and run it again.
- Continue with the same `title`. The tab refreshes, and the comments stay.
- `cdec comments` prints the answers. Read them before each change of the proposal.
- To show where a design is in the system, add a `components` step for the code and one for the
  proposal. `focus` selects the boxes: the classes that change, and whole packages around them.
- The reviewer decides on the last page. `APPROVED target.json` in the output of `cdec comments` says
  that the plan is the goal now, so do not run `cdec reference set`. `DISMISSED` says that the reviewer
  does not want it. With neither, the design has no approval.
- When the reviewer approves in the chat, record it with `cdec reference set` or
  `cdec plan accept <plan>`. If not, the project continues to show the plan as waiting.
- After the approval, offer to keep the reasons with `cdec walkthrough save`. The document keeps
  the code that the reviewer saw, and names the snapshot and the plan of its diagrams.

## Start the viewer

`cdec propose` saves the model in `.cdec/proposals/`. The project in `cdec ui` then tells the
reviewer that a proposal waits. No viewer has to run.

- To leave the proposal for a later review, run `cdec propose target.json --no-browser`. The
  command returns immediately.
- To show the proposal now, start the viewer as a background process before the first push:
  `cdec ui --no-browser`. Then each `cdec propose` returns immediately and prints the URL.
  Give the URL to the reviewer after the first push.
- Without `--no-browser` and with no viewer, `cdec propose` starts a viewer and does not
  return. That blocks your shell.
- If you have the MCP tools, `cdec_propose` starts the viewer for you and returns the URL.
  With `start_viewer=false` it only saves the proposal.

## Options of `cdec propose`

| Option | Effect |
| --- | --- |
| `--focus A,B` | The viewer shows only these classes. Use qualified names. |
| `--against source` | The diff baseline is the current code. This is the default. |
| `--against reference` | The diff baseline is `.cdec/reference.xmi`. |
| `--against none` | The viewer shows the proposal alone. Use it for a new project. |
| `--no-browser` | Open no browser tab and start no viewer. |
| `--source DIR`, `--lang L` | Set the source tree and the language. The default comes from `.cdec/rules.yaml`: `scopes.proposals`, then `source`. `--source` takes one folder, so do not use it when `source:` is a list. |
| `--port N` | Use a viewer on a different port. |

How to read the diff: the proposal is the new side.

- **Green**: the proposal has it and the code does not. The code must add it.
- **Red**: the code has it and the proposal does not. The code must remove it.
- **Yellow**: the element is in the two sides, and it is different.

## How to run the review

- **Keep one model file.** Change the same file through the full discussion. Make a second
  file only when the reviewer asks to compare two alternatives.
- **Push small changes.** Push after each change that has a meaning. Set `--focus` to the
  two to six classes of the current question.
- **Tell the difference, not the model.** After each push, say in one or two sentences
  what changed and what the reviewer must look at.
- **Do not change `--source` between pushes.** The viewer finds the open tab by the source
  path and the language. The same pair refreshes the tab. A different pair opens a new
  project.
- **Ask before you lock.** `cdec reference set` changes what `cdec check` fails on for
  each developer. Run it only after the reviewer approves the current model in the chat. An
  approval on the page needs no command. The approval
  of an earlier version does not apply.

## The model file

The model is the same JSON document that the web editor uses. All field names are
snake_case. Do not write the file from nothing when the code exists. Run `cdec parse` and
edit the result.

```json
{
  "source_language": "python",
  "packages": [
    {
      "name": "billing",
      "qualified_name": "billing",
      "classes": [
        {
          "name": "Invoice",
          "qualified_name": "billing.Invoice",
          "kind": "class",
          "description": "Why this class exists.",
          "bases": ["Document"],
          "rules": [{ "name": "sealed" }],
          "attributes": [{ "name": "total", "type": "float" }],
          "operations": [
            {
              "name": "pay",
              "parameters": [{ "name": "amount", "type": "float" }],
              "return_type": "bool"
            }
          ]
        }
      ],
      "sub_packages": []
    }
  ]
}
```

Each field, with its permitted values, is in `./model-format.md`. Read it before you add a
constraint tag with arguments to the model. The form of the arguments is exact.

To plan the order of calls of a main loop or a handler, add a sequence with the name of
its `@spine` tag. The section "Sequence" of `./model-format.md` gives the format. The
reviewer sees the planned calls next to the classes. In Python, C# and TypeScript, also
give the reviewer the current spine (`cdec esd <function>`), so that they see the effects
and hazards that the sequence does not show.

## The Timeline: snapshots and plans

The Timeline of the web app shows how the architecture moves. Its main line is the
snapshot collection in `.cdec/snapshots/`. Each proposal is a plan below the snapshot that
it starts from (`base`). A plan that the code reached has a solid line to that snapshot
(`merged`). A plan with `parent` is a revision of that plan: the person saved a changed
model in the web app. The decision `revised` means that a newer revision replaced the plan.
A second `cdec propose` also makes a revision when a saved walkthrough shows the plan.
Work from the newest revision.

```bash
cdec timeline                                    # the snapshots, the plans, the lock, the hook
cdec timeline --format json                      # the same as JSON
cdec snapshot take "<step name>"                 # keep the model of the code now
cdec design plan.json --from snapshot:<id>       # start a design from a snapshot
cdec design plan.json --from proposal:<plan>     # start a design from a plan
cdec plan set <plan> --base <snapshot id>        # the snapshot that the plan starts from
cdec plan lock <plan> --title "<goal>" -m "<why>"   # ONLY after approval
```

- `cdec propose` makes a plan. The plan name is the file name in `.cdec/proposals/`, for
  example `target.json`. After a review, the name is `reviewed/target.json`. A model that the
  reviewer accepted does not wait again when you propose it with no change.
- Take a snapshot before you start a plan, and after each step that works. A snapshot
  needs no approval. A snapshot with no change writes nothing.
- The newest snapshot is the code of today on the Timeline. When `new_commit` is true in
  `cdec timeline --format json`, git has a commit that the newest snapshot does not have.
  Take a snapshot after you commit.
- A snapshot also records the rules in force (`rules`) and the approved lock digests
  (`locks`). `new_rules` is true when they changed after the newest snapshot. Take a snapshot
  after a rule or a lock change too, so the Timeline shows when it happened.
- `cdec plan lock` is a stronger form of `cdec reference set`. The plan becomes the goal,
  the rule `locked-plan` makes `cdec check` fail until the code matches the plan, and a
  Stop hook runs `cdec check` before you end a turn. Lock a plan only when the reviewer
  asks for it.
- When the code matches the locked plan, `cdec snapshot take` ends the plan and removes
  the rule `locked-plan`.
- `cdec plan accept <plan>` and `cdec plan dismiss <plan>` record the decision of the
  reviewer on a waiting plan. `accept` is the same as `cdec reference set`.

| Command | MCP tool |
| --- | --- |
| `cdec timeline` | `cdec_timeline` |
| `cdec snapshot take` | `cdec_snapshot_take` |
| `cdec snapshot rename`, `delete`, `epoch` | `cdec_snapshot_edit` |
| `cdec plan set` | `cdec_plan_edit` |
| `cdec plan accept`, `cdec plan dismiss` | `cdec_plan_review` |
| `cdec plan lock`, `cdec plan unlock` | `cdec_plan_lock`, `cdec_plan_unlock` |
| `cdec plan delete` | `cdec_plan_delete` |
| `cdec timeline rollback`, `cdec timeline restart` | `cdec_timeline_rollback`, `cdec_timeline_restart` |
| `cdec agent-hook on`, `off` | `cdec_agent_hook` |

`cdec_propose` returns the plan name in `plan`. `cdec_show` is `cdec show`, with `title` and
`steps` as arguments, and `cdec_comments` is `cdec comments`. `cdec_walkthroughs`,
`cdec_walkthrough_save` and `cdec_walkthrough_open` are the `cdec walkthrough` commands.

## After the lock

- The gate is `cdec check`. Use the `cdec-gate` skill to read its report and to decide what
  to do when it blocks a change.
- To change a locked design, run the loop again: edit the model, propose, get the approval,
  and run `cdec reference set`.
- `cdec reference set` declares what the code must become.
  `cdec check --automatic-exceptions reference` records what the code is now. Do not use
  the second command to accept a design. It deletes the difference that the reference
  exists to show.
- Offer guardrails for the new structure. The `cdec-guardrails` skill has the rule types,
  the tags and a pattern cookbook.

## Problems

| Problem | Cause and solution |
| --- | --- |
| `cdec propose` does not return. | No viewer was in operation, so the command started one. Use `--no-browser`, or start `cdec ui --no-browser` in the background first. |
| "Name one with --codebase." | The project has several codebases. Add `--codebase <name>` to the command. |
| The tab does not refresh. | You changed `--source` or `--lang` between pushes. Use the same values. |
| `cdec show` gives "step N: …". | The step names a model, a diagram, a function or a class that does not exist. The text gives the names that exist. |
| `cdec walkthrough save` says "that commit has another version of …". | The document is saved, but the code that it shows is not in the commit. Commit the code and save again. |
| `cdec walkthrough save` says "is not a model that stays". | The plan changed after the last `cdec show`. Run `cdec show` again, let the reader see it, and then save. |
| "the saved walkthroughs … show it" | You tried to delete a snapshot, a plan or the decision log that a document shows. Keep it. Do not delete the walkthrough without the approval of a person. |
| A new class has no edge to its base. | `bases` must name a class of the model, as the source writes the name. An unknown name shows as an external node. |
| The viewer does not start on port 8000. | The default port is 8765. Do not use 8000. Some Windows machines reserve it. |
| A tag in the model shows as changed. | The tag arguments are not in the exact source form. See `./model-format.md`. |
