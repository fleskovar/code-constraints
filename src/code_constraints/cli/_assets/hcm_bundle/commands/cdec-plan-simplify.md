---
description: Find what to simplify in an area and plan a refactor that keeps the behaviour, with cdec
argumentHint: "[the area, e.g. a namespace, a subsystem or a list of functions]"
---

Plan the simplification of: $ARGUMENTS

Use the `cdec-simplify` skill. Do Phases 1 to 4 now:

1. Record the start: a snapshot, and the diagrams of the area in a new shared view if
   `cdec ui` runs.
2. Find what to simplify, and give me the ranked table of signals with their evidence.
3. Propose the locks that freeze the behaviour that must stay, with their YAML.
4. Propose the steps. For each step, the intended behaviour change in diagram words, the
   locks that stay green, and the rule that keeps the result.

Then stop. Do not change code, record locks or turn on rules until I approve the plan.
