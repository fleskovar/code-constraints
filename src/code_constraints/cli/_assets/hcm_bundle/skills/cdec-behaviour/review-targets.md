# What is worth a diagram

A codebase has thousands of functions. Most of them are not worth a diagram. Draw the
places where behaviour is decided, shared or hard to see in one file.

## The functions to draw first

| Target | Why | How to find it |
| --- | --- | --- |
| **Entry points**: request handlers, message consumers, CLI commands, jobs | Each one is a transaction of the system. Its spine is what one request does. | The routes and consumers of the framework. `cdec architecture` lists the containers and the evidence of each relation. |
| **Main loops**: a game loop, a simulation step, a scheduler tick, a render frame | Everything else hangs from it. A change of its order changes the product. | The function that calls the most subsystems once per frame or tick. Tag it `@spine`. |
| **Writers of shared state** | Each writer is a place that can break an invariant. | `cdec effects who-writes <lane>`. A lane with more than two writers. |
| **Async code that writes**: an `await` between a read and a write | The classic lost update and stale read. | `cdec esd` on each `async` handler that writes. The `exposure` and `held_value` hazards. |
| **Code that writes two systems**: a database and a queue, a database and an API | A crash between the two leaves them out of step. | The `dual_write` hazard. Relations of one container to a store and a topic in `cdec architecture`. |
| **Transactions and locks** | A guard that is too short loses updates. One that is too long blocks. | `internal` steps in a spine. The `held_resource` and `effect_outside_tx` hazards. |
| **Code that crosses threads or contexts**: UI and worker, network and simulation | A write from another context needs a guard or a queue. | `contexts:` in `rules.yaml`, then `cdec components --scope context:<name>` and the `!unguarded_write` overlay. |
| **Long functions** | Many steps, many branches. Hard to change safely. | The step count of `cdec esd`. The `max-spine-steps` rule as an observation. |
| **Functions with many unknowns** | Their spine is not complete. | `cdec effects unresolved`. |
| **The functions a change touches** | A review needs the before and the after. | `git diff --stat`, then `cdec esd <function> --against rev:<base>`. |

Do not draw getters, mappers, DTO constructors, pure helpers and tests. Their spine is
one or two steps.

## The question and the diagram that answers it

| Question | Diagram |
| --- | --- |
| What does this request, job or frame do, step by step? | `cdec esd <function>` |
| Where does this function wait, and what can change while it waits? | `cdec esd`: the suspended windows and `held_value` |
| Can two runs of this lose an update? | `cdec esd`: `exposure`. Set `multiplicity:` first. |
| Who changes this field, table or topic? | `cdec effects who-writes <lane>`, then `cdec components --scope lane:<lane>` |
| What does this class touch, and who touches it? | `cdec components --scope component:<Class>` |
| What does this function reach, two calls away? | `cdec components --scope neighbourhood:<function>:2` |
| Does the UI change the domain? Does the network thread write the simulation? | `cdec components --scope context:<name>` and its overlays |
| Which services talk to which, and through which table or topic? | `cdec architecture` |
| Who keeps a reference to this object? | `cdec effects who-holds <type>` |
| Why did `cdec check` report this `E-` key? | `cdec explain <key> --diagram` |
| What changed in the behaviour of this branch? | `cdec spines --against rev:<base>`, `cdec esd <function> --against rev:<base>` |
| Did it behave like this in production? | `cdec esd <function> --traces <files>`, `cdec traces` |

## A budget for one session

A person can read about five spines and two component views in one sitting. Choose them:

1. The one or two main loops or entry points of the area.
2. The function that writes the most shared state.
3. The function that the task changes.
4. One component view of the area, by `subsystem:` or `component:`.
5. The architecture, if the code has more than one service.

Save them in one shared view, named after the question, for example
`Checkout: who writes the order`. The next reader starts from there.
