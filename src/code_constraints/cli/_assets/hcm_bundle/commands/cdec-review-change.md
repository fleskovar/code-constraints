---
description: Review a branch or a change with cdec and report how the behaviour and the structure evolved
argumentHint: "[the base: a branch, a tag or snapshot:<id>; default origin/main]"
---

Review the current work against this base: $ARGUMENTS
If no base is given, use the target branch of the pull request, or `origin/main`.

Use the `cdec-change-review` skill. Collect the evidence (the gate, the structure, the
watched spines, the spines of the changed functions, the component views of the changed
subsystems, the architecture and the lock ledgers), rank the findings, and write the
change report of the skill.

Read only. Do not change files, record locks, move a view or comment on a pull request.
