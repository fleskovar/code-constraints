---
description: Plans a change so that the architecture is agreed before the code is written. Analyse the class hierarchy and its constraints, propose the changes as a UML JSON model with `cdec propose`, get the approval of a senior developer, then implement. Use when you write a work plan, split work into tasks, or start a change that adds, removes, renames or moves a class, a public member or a dependency.
---

# Plan the architecture first

In a project that uses code-constraints (`cdec`), the class hierarchy is an agreed
contract. A change to the hierarchy is a design decision. A senior developer makes that
decision before the code changes, not in the code review afterwards.

Thus each work plan starts with the same three steps:

1. Analyse the changes that the class hierarchy needs, with the current constraints in view.
2. Propose those changes as a UML diagram for the senior developers.
3. Implement the logic only after they approve the proposal.

## When this skill applies

Use the full procedure when the change does one of these things:

- It adds, removes, renames or moves a class, an interface, an enum or a struct.
- It adds, removes or changes a public attribute or a public method signature.
- It changes a base class, or makes one class refer to a different class.
- It adds a dependency between two packages or two layers.
- It adds, removes or changes a constraint tag or a rule in `.cdec/rules.yaml`.

If the change stays in the body of existing methods and adds no reference between classes,
go to [Phase 5](#phase-5--implement). If you are not sure, do Phase 1. It is fast, and it
tells you the answer.

## The phases

| Phase | What you produce | What must be true before the next phase |
| --- | --- | --- |
| 1. Analyse | An impact analysis of the hierarchy and its constraints | You know each constraint that the change touches |
| 2. Model | One JSON model file of the target architecture | The model has only the changes that the task needs |
| 3. Propose | The diagram diff in the viewer, and a review summary | **A senior developer approves the current model** |
| 4. Lock | The approved model as `.cdec/reference.xmi`, and the agreed guardrails | The gate fails only on work that is still to do |
| 5. Implement | The structure first, then the logic | `cdec check` passes |
| 6. Verify | The final report | — |

Phases 1 to 3 change no production code. Phase 3 has a hard stop.

### Phase 1 — Analyse the hierarchy and its constraints

1. Run `cdec check`. Record the result. You must know which issues exist before your change.
   Run `cdec codebase list`. With several codebases, find the one that the change touches and
   add `--codebase <name>` to the commands below. If the change touches two, make one model for
   each one.
2. Read `.cdec/rules.yaml`: the rules, the `exceptions:` section and the `locks:` section.
3. Export the current architecture as a model:

   ```bash
   cdec parse <source> --lang <language> --out .cdec/proposals/<change>.json
   ```

   Take `<source>` and `<language>` from the `source:` and `language:` settings in
   `.cdec/rules.yaml`. If `source:` is a list of folders, run
   `cdec design .cdec/proposals/<change>.json --from code` instead. If the reference is ahead of the code, start from the reference:
   `cdec convert .cdec/reference.xmi .cdec/proposals/<change>.json`.
4. Find the classes that the change touches. For each class, read its bases, its
   subclasses, the classes that it refers to, and the classes that refer to it.
5. List the constraints on each of those classes:
   - The tags in the `rules` list of the class and of its operations.
   - The rules in `.cdec/rules.yaml` whose globs match the class or its package.
   - The layer of the class, and the `allow:` matrix of the `layer-dependencies` rule.
   - The `locks:` entries whose `target` is the class or one of its methods.
6. In Python, C# and TypeScript, look at the behaviour that the change touches. The
   `cdec-behaviour` skill tells how to read it.
   - `cdec esd <function>` for each function that the change modifies, and for the entry
     point or main loop that calls it. Note its steps, its writes and its hazards.
   - `cdec effects who-writes <lane>` for each piece of state that the change writes.
   - `cdec components --scope component:<Class>` for the classes that the change touches.
   - `cdec architecture`, if the change adds a call between services.
   - The behaviour constraints: `effect_locks:` and `spine_locks:` entries, `@spine`,
     `@owns`, `@pure` and `@effects` tags, and the behaviour rules whose `in`, `lane` or
     `from` match.
   A new writer of an owned state, a change to a locked spine, or a new hazard is a
   conflict, like a structural one.
7. Put each necessary change in one of three groups:

   | Group | Meaning | What you do |
   | --- | --- | --- |
   | Free | No constraint applies. | Put the change in the model. |
   | Constrained | A constraint applies, and the design can obey it. | Design the change so that it obeys. Name the constraint in the plan. |
   | Conflict | The change breaks a constraint. | Find a design that obeys first. If there is none, give the conflict to the reviewer as a question. |

A conflict is a question for the reviewer. It is not a decision for you. Examples of a
conflict are a subclass of a `sealed` class, a change to a `@locked` body, a change to a
member under `frozen-members`, a reference that a dependency rule forbids, a new step in
a locked spine, and a new writer of a state that `writers-only` or `@owns` gives to
another class.

The `cdec-guardrails` skill tells you what each rule type and each tag means.

### Phase 2 — Write the proposal as a model

1. Edit the JSON model from Phase 1 until it shows the target architecture. The format is
   in the `cdec-architecture-loop` skill.
2. Add each new class with its package, its kind, its bases, its attributes and its
   public methods. Write why the class exists in its `description`.
3. Give each new class one layer. If the project uses `layer` tags, add the tag to the
   `rules` list of the class.
4. Add the constraint tags that the new structure needs to the `rules` lists.
5. Examine each new reference between two packages or two layers. Do the
   [coupling review](#coupling-review) below.
6. Keep one model file for the change. Do not make a second copy for each idea.
7. Change only what the task needs. A proposal that also renames unrelated classes is
   hard to review.
8. Write the new rules for `.cdec/rules.yaml` as text in the plan. Do not add them to the
   file yet.
9. If the order of calls of a main loop or a handler is part of the change, add the
   planned order as a sequence in the model, and write the intended behaviour change in
   diagram words: "`place` gains a step `reserve()` before `charge()`", "`Cart.total` keeps
   one writer". The `cdec-behaviour-first` skill shows the format.

#### Coupling review

A new reference between two classes is a new coupling. For each new reference between two
packages or two layers, answer these questions:

1. Does the task need it? If not, remove it.
2. Does it point down, to the more stable code? If not, invert it with an interface that
   the lower layer owns.
3. Does the layer matrix permit it? If not, it is a conflict.
4. Does it make a cycle between packages? If so, move the shared type to a leaf package.
5. Does a class construct a concrete collaborator? If so, inject it, and let the
   composition root construct it.

Do not add an interface only to pass a rule. The `cdec-guardrails` skill gives the full
guidance in its file `shape.md`.

### Phase 3 — Propose, and stop for approval

1. Save the model as a proposal. Then walk the reviewer through the design in the
   browser:

   ```bash
   cdec propose .cdec/proposals/<change>.json --no-browser --focus pkg.ClassA,pkg.ClassB
   cdec show <review>.yaml
   ```

   Write the review with the `cdec-walkthrough` skill. Start with what the code does today and with
   its problem. Then add the changes part by part, with the code of today and the planned code.
   Show the map of the design two times: a `components` step for the code of today, and one for the
   proposal. In `focus`, name the classes that change and the packages around them. The reviewer then
   sees where the change is in the architecture, and which parts it does not touch.
   Green is what the code must add. Red is what the code must remove: the text says why each red
   element goes, and what does its work now.
2. Give the reviewer a review summary with these parts:
   - The viewer URL and the path of the model file.
   - The classes and members that the proposal adds, removes and changes.
   - The constraints that apply, and how the design obeys each one.
   - Each new reference between two packages or two layers, with its direction.
   - The intended behaviour change: new writers, new or changed steps of a watched
     spine, new relations between services, hazards removed or possibly added.
   - Each conflict, with the options and your recommendation.
   - The new tags and the new rules that you propose as guardrails.
   - The open questions.
3. Read the comments of the reviewer with `cdec comments`. Change the model when the reviewer
   asks, and run the two commands again with the same title. Repeat until the reviewer agrees.
   `APPROVED <change>.json` in the output is the approval: the reviewer selected **Approve** on the
   last page. With no such line, the design has no approval.
4. **Stop here.** Do not write production code, do not run `cdec reference set`, and do not
   edit `.cdec/rules.yaml`. Continue only when a senior developer approves the current
   model, on the last page of the walkthrough or in explicit words.

The approval of an earlier version does not apply to a changed model. If you changed the
model after the approval, ask again.

If no reviewer is available in this session, write the plan, set its status to "waits for
architecture approval", and end your work. On a task board, make the proposal and its
review the first task. Make each implementation task depend on it.

### Phase 4 — Lock the approved design

Do this phase on the work branch, after the approval.

1. Make the model the target architecture. **If `cdec comments` printed `APPROVED <change>.json`, this
   is done already:** go to the snapshot below. The plan is now in `.cdec/proposals/reviewed/`. For an
   approval in the chat, record it:

   ```bash
   cdec reference set .cdec/proposals/<change>.json --title "<change>" -m "<why>"
   ```

   Without this record, the project continues to show the proposal as waiting for a review.

   The project history (`.cdec/history/`) records the model as a goal, with the title and
   the reason. After each implementation task, run `cdec history add "<what changed>"`. The
   checkpoint records how far the code is from the goal.

   If the reviewer asks to lock the plan, run this command instead. After an approval on the page,
   the name is `reviewed/<change>.json`:

   ```bash
   cdec plan lock <change>.json --title "<change>" -m "<why>"
   ```

   The lock also adds the rule `locked-plan` and a Stop hook. Then `cdec check` fails until
   the code matches the plan.

   Run `cdec snapshot take "Before <change>"` before the first implementation task, and
   `cdec snapshot take "<what changed>"` after each task. The Timeline shows the steps.
   When the code matches a locked plan, the snapshot ends the plan.

2. Add the approved rules to `.cdec/rules.yaml`. See the `cdec-guardrails` skill.
3. Run `cdec check`. The rules that compare the code with the reference now fail on each
   class, member and tag that the reference has and the code does not have. Those rules
   are `reference-architecture` and the rules with `scope: diff`. Their failures are your
   work list. The report says "was removed" for an element that the code does not have
   yet. Read that as "still to build".
4. If the project has none of those rules, the check does not show the work list. Compare the plan
   with the code on the **Compare** page of `cdec ui`: green is still to build. Do not propose the
   approved model again for this.
5. If the check also fails on something that is not in the proposal, stop and tell the
   reviewer. Do not record an exception to hide it.

### Phase 5 — Implement

1. Build the structure first: the classes, the signatures, the base classes and the
   constraint tags of the model. Give each method an empty body or a placeholder.
2. Run `cdec check`. Continue until no structural issue is left.
3. Write the logic in the method bodies, with its tests.
4. Run `cdec check` after each step. Use the `cdec-gate` skill when it fails.

If the implementation shows that the design must change, stop the implementation. Go back
to Phase 2, change the model, and get a new approval. Do not let the code and the approved
model become different. Do not run `cdec check --automatic-exceptions reference` to make
the difference go away.

### Phase 6 — Verify and report

1. Run `cdec check`. It must exit with code 0.
2. Compare the behaviour with the plan: `cdec spines --against rev:<base>`, and
   `cdec esd <function> --against rev:<base>` for each function that the change modified.
   Each `+` and `-` must be one that the plan intended.
3. Report these items:
   - The result of the last `cdec check`, with the rules that it skipped.
   - The behaviour change that the comparison shows, and each difference from the plan.
   - Each exception that you recorded: the key, the reason, and who approved it.
   - Each difference between the approved model and the code. The correct number is zero.

## The shape of a work plan

A plan for a change in a `cdec` project has these sections, in this order. The template is
`./plan-template.md`.

1. **Architecture analysis.** The output of Phase 1.
2. **Proposed architecture.** The model file, the `cdec propose` command and the summary of
   the diff.
3. **Review gate.** Who approves, and the status of the approval.
4. **Lock and guardrails.** The `cdec reference set` command and the new rules.
5. **Implementation tasks.** Structure, then logic, then tests. Each task depends on the
   review gate.
6. **Verification.** `cdec check` passes.

A plan that starts with an implementation task is not complete.

## Rules

- Do not skip the review gate because the change looks small. If the change is truly
  small, the review is fast.
- Do not approve your own proposal. A subagent cannot approve it. A person approves it.
- Do not hide a conflict in the summary. Put each conflict where the reviewer sees it first.
- Prefer the design that obeys the current constraints to the design that needs a new
  exception.
- Prefer the design with fewer new references between packages and layers.
