# code-constraints as an MCP server

`cdec-mcp` exposes the gate, the model pipeline, and the exception review loop
over the [Model Context Protocol](https://modelcontextprotocol.io) as a **stdio
server**, so any MCP-capable coding harness can run code-constraints as tools
instead of shelling out to the CLI and parsing human output.

The tools call the library in-process, so results come back as structured JSON
and issue keys (`V-`/`F-`/`L-`/`R-`) are derived by the same code path the CLI
uses — a key an agent reads from `cdec_check` is the same key
`cdec exceptions allow` accepts on the command line.

The server gives an agent the tools. The *workflow* — plan the architecture first, propose
it for review, then implement — ships separately as an
[hcm](https://github.com/fleskovar/harness_config_manager) bundle of skills. See
[Agent skills (hcm bundle)](../README.md#agent-skills-hcm-bundle). The bundle does not
configure this server; do that with the steps below.

## Install

```bash
pip install "code-constraints[mcp]"
```

The `[mcp]` extra pulls in the `mcp` Python SDK (>= 2.0). Installing the package
puts a `cdec-mcp` console script next to `cdec`.

Verify it starts:

```bash
cdec-mcp --help
```

## Configuration

Copy the project-root [`.mcp.json`](../.mcp.json) into whatever repo you want
constrained:

```json
{
  "mcpServers": {
    "code-constraints": {
      "type": "stdio",
      "command": "cdec-mcp",
      "args": [],
      "env": {}
    }
  }
}
```

This shape — a `mcpServers` object keyed by server name, with
`command`/`args`/`env` — is what Claude Code, Cursor, Windsurf, Zed, Cline and
most other harnesses read. Only the *filename* differs; see the table below.

| Harness | Config file | Notes |
| --- | --- | --- |
| Claude Code | `.mcp.json` at the repo root | Committed and shared with the team. Or run `claude mcp add code-constraints -- cdec-mcp`. |
| Claude Desktop | `claude_desktop_config.json` | Same `mcpServers` shape. `cdec-mcp` must be on the GUI app's PATH — prefer the absolute-path variant below. |
| Cursor | `.cursor/mcp.json` (or `~/.cursor/mcp.json`) | Same `mcpServers` shape. |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` | Same `mcpServers` shape. |
| Cline / Roo | `cline_mcp_settings.json` | Same `mcpServers` shape. |
| Zed | `settings.json` → `context_servers` | Key is `context_servers`, entry shape is the same. |
| VS Code (Copilot) | `.vscode/mcp.json` | Top-level key is `servers`, not `mcpServers`. |

VS Code's variant:

```json
{
  "servers": {
    "code-constraints": {
      "type": "stdio",
      "command": "cdec-mcp"
    }
  }
}
```

### If `cdec-mcp` isn't on PATH

A harness spawns the server as a bare subprocess, so it does **not** inherit an
activated virtualenv. When code-constraints lives in a project venv, point at
that interpreter explicitly — this is also the most reliable option for GUI apps
launched from a desktop shortcut:

```json
{
  "mcpServers": {
    "code-constraints": {
      "type": "stdio",
      "command": "C:/path/to/.venv/Scripts/python.exe",
      "args": ["-m", "code_constraints.mcp"]
    }
  }
}
```

On macOS/Linux the interpreter is `.venv/bin/python`. To keep it off PATH
entirely, `uvx --from "code-constraints[mcp]" cdec-mcp` works as the `command`
+ `args` pair too.

### Project root

Relative paths in tool arguments resolve against, in order:

1. `--project-root DIR`
2. `$CDEC_PROJECT_ROOT`
3. the process working directory — which is what most harnesses set to the open
   workspace, so usually nothing needs configuring.

Set it explicitly when one server should always target a fixed repo:

```json
{
  "mcpServers": {
    "code-constraints": {
      "type": "stdio",
      "command": "cdec-mcp",
      "args": ["--project-root", "/srv/checkouts/my-service"]
    }
  }
}
```

`--log-level DEBUG` turns on verbose logging; logs always go to stderr, never
stdout (stdout is the protocol stream).

### Projects with several codebases

A project can have several codebases, each with its files in `.cdec/<name>/`. The argument
`config_dir` of a tool then takes the **name** of the codebase, for example
`config_dir: "backend"`. A path also works.

- `cdec_status` with no `config_dir` lists the codebases. Call it first.
- `cdec_check` with no `config_dir` checks every codebase. The result has `ok` for the project
  and one report for each name in `codebases`.
- Each other tool needs the name. Without it, the tool stops and lists the names.

A project with one codebase needs no `config_dir`. This document writes `.cdec/rules.yaml` for
the file of the codebase.

## Tools

### Orientation

| Tool | What it does |
| --- | --- |
| `cdec_status` | How code-constraints is configured here: language, source, reference, which rules are active, how many exceptions and locks are recorded. Start here. |
| `cdec_rules` | The catalogue of constraint *tags* (`@no_instantiation`, `[Sealed]`, …), their legal targets and parameters. Read it before writing a tag. |
| `cdec_rule_types` | The `type:` values that can appear in `.cdec/rules.yaml`. Read it before writing a rule. |

### The gate

| Tool | What it does |
| --- | --- |
| `cdec_check` | Runs **every** rule in `.cdec/rules.yaml` and returns one verdict. Model rules, `tag-conformance`, `implementation-locks` and `reference-architecture` alike. There is no second gate to call. |
| `cdec_accept` | Records the current state as approved instead of failing on it: `what=["rules"]` grandfathers today's violations, `["locks"]` records new lock digests, `["effects"]` records the effect signatures of `effect-signature-lock` targets, `["spines"]` records the shape of the locked spines (`spine-lock` targets and `@spine(locked=True)` functions), `["reference"]` re-snapshots the reference model (and pins `.cdec/architecture.json` when an `architecture` rule is configured) and records a checkpoint in the project history (`note` is the reason). `target` narrows `["locks"]`, `["effects"]` and `["spines"]` to the named elements. |
| `cdec_locks` | Read-only: what is lockable, what is tagged, what is baselined, what is stale. `state` tells if the code still matches each lock. |

Each violation carries a key whose prefix names the engine that produced it — `V-` a model
rule, `F-` `tag-conformance`, `L-` `implementation-locks`, `R-` `reference-architecture` and `architecture`,
`E-` a behaviour rule (`forbidden-effects`, `effect-signature-lock`, `forbidden-hazards`,
`forbidden-interactions`, `context-boundaries`, `writers-only`, …), `T-` a trait that the code
and `.cdec/rules.yaml` declare with different options (never acceptable; ask the user which
side to change).

### The behaviour model (Python, C# and TypeScript)

| Tool | What it does |
| --- | --- |
| `cdec_esd` | The execution spine diagram of one function: `format="text"` to read, `"json"` for the full document, `"svg"` for the drawing. `out` writes it to a file. `traces` lays OpenTelemetry traces (OTLP/JSON) over it: observed steps, `?` filled, demonstrated hazards. |
| `cdec_traces` | What the traces show against what the code can do: `unpredicted` effects (a missing or wrong rule), `unmatched` spans, `?` the traces resolve, and with `coverage=True` effects never observed; plus the hazards a traced run demonstrates. `ok` is false on an unpredicted or unmatched span. |
| `cdec_effects_of` | A function's effect signature with the evidence chain per effect. `direct=True` for its own effects only. |
| `cdec_who_writes` | Every function that writes, mutates or emits on a lane glob. |
| `cdec_interactions` | The component view: components grouped by execution context, edges (`calls`, `new`, `holds`, `R`, `W`, `M`, `E`) with the functions and lines behind them, and overlays (`unguarded_write`, `held_read`, `retained_access`). `scope` is `all`, `subsystem:…`, `context:…`, `lane:…` or `neighbourhood:<function>[:depth]`; `format` `json` (default), `text` or `svg`. |
| `cdec_explain` | The evidence behind one issue key: location and rule, the call chain behind each effect, the hazard's steps, writers and fix, and how to accept it. `diagram=True` appends the spine. |
| `cdec_architecture` | The solution architecture: containers, data stores, topics and external systems, derived from entry points, compose/Kubernetes/Helm/Terraform files and each container's effects. Each relation says whether it is `declared`, `derived` or both; `findings` lists undeclared and stale relations, ownership breaches and changes against the pinned baseline. `format` `json` (default), `text` or `svg`. `traces` marks the relations that ran as observed. |

### The review loop

| Tool | What it does |
| --- | --- |
| `cdec_issues` | Every issue `cdec_check` reports, as one keyed list. The triage view; filter by `engine` or `rule_id`. |
| `cdec_allow` | Accept issues by key into the `exceptions:` section of `.cdec/rules.yaml`, with a reason. |
| `cdec_exceptions_list` | What is currently accepted, and why. Needs no source parse. |
| `cdec_exception_remove` | Withdraw exceptions by key so those issues block again. |
| `cdec_exceptions_prune` | Drop exceptions for issues that no longer occur. |

### The model pipeline

| Tool | What it does |
| --- | --- |
| `cdec_parse` | Parse a source tree into a model file (`.xmi` or `.json`). |
| `cdec_convert` | Convert a model between XMI 2.1 and editor JSON. |
| `cdec_propose` | Put a proposed architecture up for review, diffed against the code. Saves it in `.cdec/proposals/`. Starts the viewer if needed. |
| `cdec_show` | Open the browser on a walkthrough: steps that tell one story, with extracts of the code between the paragraphs and a diagram next to them. An open tab goes there in place. See [Show and discuss](#typical-flows). |
| `cdec_comments` | Read the comments of the user, with the step of each one, and in `decisions` what the user decided on the proposal. `wait_seconds` waits until the user selects **Send to the agent**. |
| `cdec_walkthroughs` | The saved walkthroughs: the reasons of earlier decisions. `text` finds a class, a file or a word. `id` gives the full text of one. |
| `cdec_walkthrough_save` | Save the walkthrough that the user accepted to `.cdec/walkthroughs/`, with the code that the user saw and the names of the full models. `differs` names the files that the git commit has in another version. |
| `cdec_walkthrough_open` | Open a saved walkthrough as it was when it was saved, at a `step`. |
| `cdec_reference_set` | Promote an authored model to be the target architecture — what the code *should become*. The project history records it as a goal: pass `title` and `note`. |
| `cdec_design` | Start a design file from a model: `code`, `reference`, `history:<id>`, `snapshot:<id>`, `proposal:<plan>` or a file. |
| `cdec_info` | What a model is (snapshot or design), where it starts, and how far the code is from a design. |

### The Timeline

The same edits as the Timeline page of `cdec ui`, through one library (`code_constraints.timeline`).

| Tool | What it does |
| --- | --- |
| `cdec_timeline` | Read-only: the snapshots (oldest first), the plans with `base` / `merged` / `locked`, `locked_plan`, and the state of the agent hook. |
| `cdec_snapshot_take` | Parse the code and keep its model in `.cdec/snapshots/`. Writes nothing when the code did not change. `converged` names the locked plan that the code reached: that plan ends here and its rule goes. |
| `cdec_snapshot_edit` | `action="rename"`, `"delete"` or `"epoch"` (start the line at a snapshot). |
| `cdec_timeline_rollback` | Delete the snapshots after one snapshot. `reference=True` also makes it the reference. |
| `cdec_timeline_restart` | Delete every snapshot (and every plan unless `keep_plans`; the decision log with `clear_log`), then take a snapshot of the code. |
| `cdec_plan_edit` | Set the `base` or `merged` snapshot of a plan, or rename it (`title`). |
| `cdec_plan_review` | `decision="accepted"` (the plan becomes the goal) or `"dismissed"`. |
| `cdec_plan_lock` | The plan becomes the goal, the rule `locked-plan` joins `rules.yaml`, and with `hook` the Stop hook goes in `.claude/settings.local.json`. |
| `cdec_plan_unlock` | Remove the rule `locked-plan`. The goal and the hook stay. |
| `cdec_plan_delete` | Delete a plan; a locked plan takes its rule with it. |
| `cdec_agent_hook` | Add (`on=true`) or remove the Stop hook that runs `cdec check` before Claude Code ends a turn. |

`cdec_propose` returns the name of the plan that it saved in `plan`. `cdec_status`
has a `timeline` summary: the number of snapshots and plans, the locked plan, the hook.

## Operations that need the user's say-so

These tools change what the project is gated on, accept something a rule
rejected, or delete a record. An agent should confirm with the user before calling them:

- **`cdec_allow`** — switches off a rule for a specific element. Always pass a
  `reason`; that is what makes the entry reviewable.
- **`cdec_accept`** — accepts the current state wholesale. Each value is a different
  size of decision:
  - `what=["rules"]` grandfathers every current violation. The adoption move on an
    existing codebase, and a blunt one anywhere else.
  - `what=["locks"]` records digests for newly tagged code. Safe on its own — without
    `force` it only *adds* and can never erase evidence that locked code changed.
    `force=True` accepts a change to a *frozen* implementation: only with explicit
    approval. Pass `target=["orders.Receipt.formatted"]` with it, so that only the
    approved element is re-baselined and not every lock that drifted.
  - `what=["effects"]` records effect signatures for functions that have none. Like
    locks, `force=True` accepts a *changed* behaviour — a new write, emit or clock read —
    and needs explicit approval; pass `target` with it.
  - `what=["spines"]` records the shape of locked spines that have none. `force=True`
    accepts a *changed* spine — a new, removed or reordered step of a game loop or a
    handler — and needs explicit approval; pass `target` with it.
  - `what=["reference"]` re-snapshots the current code, erasing the drift the reference
    existed to detect.
    With an `architecture` rule it also pins the derived solution architecture, so
    an undeclared relation stops being a `new-relation` finding.
- **`cdec_reference_set`** — replaces the target architecture.
- **`cdec_plan_lock`, `cdec_plan_review`, `cdec_plan_unlock`, `cdec_plan_delete`** —
  set or release the goal that the code is held to.
- **`cdec_agent_hook`** — adds or removes the check at the end of each agent turn.
- **`cdec_timeline_rollback`, `cdec_timeline_restart`, `cdec_snapshot_edit(action="delete")`**
  — delete snapshots. They do not come back.

`cdec_snapshot_take` needs no approval: it only adds a snapshot.

Lock violations are deliberately **not acceptable** through `cdec_allow`; the tool refuses
them and points at `cdec_accept(what=["locks"], force=True, target=[…])`, which leaves a reviewable diff
on the `locks:` section of `.cdec/rules.yaml` that CODEOWNERS can gate.
`cdec_accept(what=["rules"])` refuses them too, and reports which ones it would not
grandfather.

Most tools that write accept `dry_run=True` to preview the change first.

## Typical flows

**Gate a change.** One call runs every rule the project configured:

```json
{"tool": "cdec_check", "arguments": {}}
```

`ok` is the verdict; `text` is the human report with keys inline.

**Triage and accept.**

```json
{"tool": "cdec_issues", "arguments": {}}
{"tool": "cdec_allow", "arguments": {"keys": ["V-DD3EA5B2"], "reason": "agreed in ARCH-42"}}
```

**Agree a design.** Write a model `.json`, then iterate — re-proposing the same
model refreshes the already-open browser tab in place:

```json
{"tool": "cdec_propose", "arguments": {"model": "target.json", "focus": ["orders.Billing"]}}
{"tool": "cdec_reference_set", "arguments": {"model": "target.json"}}
```

`cdec_propose` returns a `url`; hand it to the user so they can look at the
diagram. It starts `cdec ui` in the background when nothing is listening on
the port. With `start_viewer=false` and no viewer, the tool returns no `url`. The
proposal waits in `.cdec/proposals/`, and the project shows it when the user opens
`cdec ui`.

**Show and discuss.** `cdec_show` opens the browser on what the user must look at. Each step
has a story (`note`), with texts and extracts of the code, and a diagram next to it. The user goes
on with **Next**, and can comment:

```json
{"tool": "cdec_propose", "arguments": {"model": "target.json", "start_viewer": false}}
{"tool": "cdec_show", "arguments": {
  "title": "Split billing from orders",
  "steps": [
    {"diagram": "class", "model": "proposal:target.json",
     "focus": ["orders.Order", "orders.Billing"], "highlight": ["orders.Billing"],
     "note": [
       "`Order.total` computes the price. Today it also knows the tax:",
       {"symbol": "orders.Order.total", "mark": ["* 1.21"]},
       "The tax changes by region, and the order does not. `Billing` is new, and it holds the tax."]},
    {"highlight": ["Order -> Billing"], "note": "`Billing` does not know `Order`."},
    {"diagram": "sequence", "model": "proposal:target.json", "target": "Checkout"},
    {"diagram": "spine", "target": "orders.Order.place", "note": "What `place` does today."},
    {"diagram": "components", "model": "proposal:target.json",
     "focus": ["orders.Order", "orders.Billing", "shop", "reports"], "highlight": ["orders.Billing", "shop"],
     "note": "`shop` does not know `Billing`. It still talks to `Order` only."}
  ]}}
{"tool": "cdec_comments", "arguments": {}}
```

- `diagram` is `class`, `package`, `activity` or `sequence` (a model), or `spine`, `components`
  or `architecture` (the code: Python, C# and TypeScript).
- `components` is also the map of a design, for each model and each language: `focus` names the boxes, and
  a package is one box. `lines` is `effects` (who calls, reads and writes whom, code only) or `structure`
  (who holds, uses and inherits from whom).
- On the last page the user approves or dismisses the proposal. `cdec_comments` returns
  `{"proposal:target.json": "accepted"}` in `decisions`: the proposal is the goal now. For an approval in
  the chat, call `cdec_plan_review`.
- `model` is `code`, `reference`, `proposal:<plan>`, `snapshot:<id>`, `history:<id>` or
  `git:<ref>`. `against` is the older model for the diff colours.
- A step with no `diagram` stays on the diagram of the step before. `highlight` takes the names
  on the diagram, `Class.member`, or `A -> B` for a line. See
  [`cdec show`](CLI_REFERENCE.md#cdec-show).
- `note` is a text, or a list of texts and extracts of the source. `mark` is the text to mark, and
  `text -> X` links it to another extract of the step, with the same number on the two. `text` is planned
  code that does not exist yet. `diagram: "code"` shows the story with no diagram.
- Write each name of the code exactly, in backticks. It has the same colour in the text, on the diagram
  and in the code.
- The tool warns about a text that a reader cannot follow: a class in common words, a removed member that
  no text explains, a paragraph above 90 words. Correct the text and call again.
- The tool checks each step. One fault refuses the call and gives the names that exist.
- The same `title` refreshes the open tab and keeps the comments. The user stays on their step,
  unless `step` names one. A new `title` starts a new review.
- The tool opens a tab only when no tab shows the project. `open_browser=false` opens none.
- A viewer that a tool started stops after the user selects **Send to the agent**. `cdec_comments`
  still reads the answers, and the next `cdec_show` starts a new viewer.
- When the user is happy with the explanation, ask to commit the code that it shows, and call
  `cdec_walkthrough_save`. Then commit the files that it names. Before the next design, `cdec_walkthroughs(text="Order")` gives the
  earlier reasons. A new walkthrough names them: `see` on a step, and `replaces` on `cdec_show`. See
  [`cdec walkthrough`](CLI_REFERENCE.md#cdec-walkthrough).
- The viewer opens the browser, on the machine that runs it. In a container or over SSH, give
  the `url` to the user.
- Set `wait_seconds` below the tool timeout of the harness. 50 is safe everywhere.

**Follow a locked plan.** The user locks the plan (on the Timeline page, or by asking
for `cdec_plan_lock`). Build until `cdec_check` passes, then record the step:

```json
{"tool": "cdec_timeline", "arguments": {}}
{"tool": "cdec_check", "arguments": {}}
{"tool": "cdec_snapshot_take", "arguments": {"name": "Billing split"}}
```

`converged` in the result of `cdec_snapshot_take` names the plan that the code
reached. The plan then ends at that snapshot, and the rule `locked-plan` goes.

## Troubleshooting

**"the MCP server needs the optional `mcp` dependency"** — the package is
installed without the extra. Run `pip install "code-constraints[mcp]"` into the
same environment the `command` points at.

**Server shows as failed with no output** — almost always `command` not being
resolvable from the harness's environment. Use the absolute-interpreter variant
above.

**Tools report "missing .cdec/rules.yaml"** — the project isn't scaffolded, or
the server's project root isn't the repo. Check `cdec_status`'s `project_root`,
and run `cdec init` in the target project.

**`cdec_show` says that the viewer is from an older version** — a `cdec ui` from before an
upgrade still runs on the port. Stop it and call the tool again.

**`cdec_propose` can't reach the viewer** — port 8765 is the default. Note port
8000 is reserved by Windows `http.sys` on some machines; pass `port` explicitly
if 8765 is taken.
