---
description: Explain how an existing codebase or subsystem works, with the behaviour diagrams of cdec
argumentHint: "[the area or the question, e.g. 'checkout' or 'who writes the cart total']"
---

Explain how this works: $ARGUMENTS

Use the `cdec-codebase-tour` skill, and the `cdec-behaviour` skill to read the diagrams.
If the argument is a question, answer it with the fewest diagrams that show the answer.
If it is an area, go top-down: the solution architecture, the structure, the component
view, then the execution spines of the entry points and main loops.

Give me the behaviour map of the skill. Give each claim the command that shows it. List
the unknown calls and the hazards as questions, with their steps.

Do not change source code, `.cdec/rules.yaml` or `.cdec/effects.yaml`. Propose the
functions to tag `@spine`, the contexts and the rules, and wait for my approval.
