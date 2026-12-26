## Architecture constraints (code-constraints)

This project uses code-constraints (`cdec`) to gate its architecture. The contract is
`.cdec/rules.yaml` and `.cdec/reference.xmi`. The gate is `cdec check`.

- **Find the files of the codebase.** A project has one or more codebases, listed in
  `.cdec/project.yaml`. Each codebase has its files in `.cdec/<name>/`. The skills write
  `.cdec/rules.yaml`, `.cdec/reference.xmi` and `.cdec/proposals/` for these files: read
  `.cdec/rules.yaml` as `.cdec/<name>/rules.yaml`. With no `.cdec/project.yaml`, the files are
  directly in `.cdec/`. `cdec codebase list` shows the names, the languages and the folders.
  `codebases.md` in the `cdec-guardrails` skill has the details.
- **Name the codebase.** With several codebases, `cdec check` checks all of them. Add
  `--codebase <name>` to each other `cdec` command, and to `cdec check` with `--log-out`,
  `--json-out` or `--rules-file`.
- **Plan the architecture first.** Use the `cdec-architecture-first` skill before you write
  a work plan, and before you add, remove, rename or move a class, a public member or a
  dependency. The first step of each plan is the analysis of the class hierarchy and of
  its constraints. The second step is a proposal as a UML JSON model, shown with
  `cdec propose`. Do not write the implementation until a senior developer approves the
  proposal.
- **Show the diagram, do not describe it.** When you discuss a design, a refactor or how code
  works, open the browser for the user with `cdec show <file>`: the class diagram of the
  proposal, its sequence, the spine of a function, and the map of how the parts fit together
  (`components`, with `focus` on the classes and the packages that matter). Read the comments and
  the decision of the user with `cdec comments`. `APPROVED <plan>` means that the plan is the goal now.
  Record an approval in the chat with `cdec plan accept <plan>`. To explain the reasons of a design, make a
  walkthrough with the `cdec-walkthrough` skill. It tells the whole story to a person who does not
  know the code. It uses the exact names in backticks, and it shows the code between the paragraphs.
  For each thing that goes away, it says why, and what does its work now.
- **Read and keep the decisions.** `.cdec/walkthroughs/` holds the reasons of earlier changes.
  Before you change a design, run `cdec walkthrough list <class>` and read the files that it
  names. When the user is happy with an explanation, offer to save it with
  `cdec walkthrough save`. Then commit the files that the command names: the walkthrough and
  the models that its diagrams use.
- **Run the gate.** Run `cdec check` before you start and after each change. Do not report
  a task as complete while `cdec check` fails. Use the `cdec-gate` skill when it fails.
- **Follow a locked plan.** `cdec timeline` shows the plan that is locked. Build it until
  `cdec check` passes. Then run `cdec snapshot take "<what you built>"` to record the step.
- **Do not weaken a constraint to pass the gate.** Without the approval of a person, do
  not delete a constraint tag, edit a rule, add an `ignore:` glob or record an exception.
- **Do not change locked code.** A `@locked` implementation changes only when a lead
  approves it. Do not run `cdec check --automatic-exceptions locks --force` or
  `cdec check --bypass-locks` on your own initiative.
- **Ask before you change the contract.** `cdec reference set`,
  `cdec check --automatic-exceptions` and `cdec exceptions allow` change what the gate
  accepts. Run them only after explicit approval.
- **Reuse before you write.** Before you add a function or a class, look for one that does
  the same job. `cdec abstractions` reports the code that does the same job. Do not add a
  copy.
- **Keep the shape.** Give each new class one layer. Add a reference between two packages
  or two layers only when the task needs it. Point it down, to the more stable code.
  Do not make a cycle.
- **Use the skill for the kind of work.** For a new codebase, use `cdec-greenfield`. For a
  review or a refactor of existing code, use `cdec-brownfield`. To judge a design, use
  `cdec-clean-architecture`. To add a class to a pattern or to choose a pattern, use
  `cdec-design-patterns`.
- **Look at what the code does, not only at what it mentions.** In Python, C# and
  TypeScript, `cdec esd <function>` draws what a function does in order, `cdec components`
  who writes which state, and `cdec architecture` how the services connect. Draw the
  functions that you change before and after the change (`--against rev:<base>`). Use the
  `cdec-behaviour` skill to read them. To understand an area, use `cdec-codebase-tour`. To
  simplify or refactor, use `cdec-simplify`. To design who may change what in new code,
  use `cdec-behaviour-first`. To review a change, use `cdec-change-review`.
- **Keep the watched behaviour.** A function tagged `@spine` (C# `[Spine]`) is a main loop
  or a handler that the team follows. Run `cdec spines --against rev:<base>` after a change
  and report each changed step. Do not run `cdec check -A effects` or `cdec check -A spines`
  to accept a changed behaviour without the approval of a lead.
- **Add guardrails with the catalogue.** Use the `cdec-guardrails` skill to write a rule or
  a constraint tag. If the project has no `.cdec/` folder, that skill tells you how to
  create it.
