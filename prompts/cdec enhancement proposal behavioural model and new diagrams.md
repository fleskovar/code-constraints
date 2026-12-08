# cdec enhancement proposal: behavioural model and new diagrams

Dec 5, 2026 · @Francisco

## Summary

We propose adding a behavioural model to cdec: an inferred record of what each function reads, writes, mutates and emits, and of when it hands control or references to someone else. On top of it come three new views and a family of rule types.

- **Execution spine diagram (ESD):** what one function does, step by step.
- **Component view:** which components interact, how, and in which execution context.
- **Solution-architecture view:** containers, stores and topics, derived from code and deployment files.

The work slots into cdec's existing machinery as a fifth engine behind the `Rule` interface, with `E-` keys. Exceptions, the ratchet, `--base-ref`, the Timeline, proposals, the MCP server and the Stop hook all apply unchanged. The install keeps needing Python only: types come from cdec's own class model, and compilers are optional extras.

The first phase has no UI work and fixes two tags users already rely on. `@no_side_effects` is recorded but never checked, and `@immutable` misses mutation through containers and writes from other classes. After that, each phase ships independently and closes one documented gap.

This proposal is the decision document. The full notation, IR and algorithms are in the companion specification, and the code-level findings that motivate it are in the companion review (section 10 lists the package).

## 1. Motivation

cdec's thesis is that an architecture is a set of decisions a machine should check. Today it can check decisions about *structure*: who subclasses whom, which package mentions which, which bodies are frozen. Many of the decisions teams care about most are about *behaviour*:

- the domain does no I/O
- the UI reads the domain but never changes it
- one aggregate owns the order's state
- the network thread never writes simulation state
- this handler's side effects are frozen

cdec has no model to check these against. The gaps below are from the code at commit `8c05b56`; the companion review has the detail.

| Gap | Where | Consequence |
| --- | --- | --- |
| Dependencies are name mentions | `Class.dependencies`, built by `_body_type_refs` (PascalCase names in bodies) | Layer rules cannot tell a read from a write, and miss calls through injected services and parameters |
| `@no_side_effects` is never analysed | `core/rules.py`; guardrails `tags.md` says nothing examines the body | Agents are told to rely on it (`cdec-architect.md`) for "no direct DB calls", and nothing enforces it |
| `@immutable` checks only `self.x = …` | `python/conformance.py` `_self_assignments`; the C# analyzer is equivalent | `self.items.append(x)` and `receipt.total = 0` from another class pass |
| Construction is guessed by name | `_constructions`, `_callee_name` | `factory` and `no-instantiation` miss factories, `cls()` and aliases, and flag capitalised functions |
| Sequence diagrams are tag-bounded and untyped | `<uml-sequence>` regions; lifelines from `_receiver_name` | Aliases split lifelines; async, `yield` and loops are not represented; nothing can be checked against them |
| No execution context or concurrency | Not in the model | Thread, handler and `await` boundaries cannot appear in rules |
| Nothing above packages | Not in the model | Service, store and topic relations are unchecked |

The second row is the most urgent. A tag that is documented, recommended to agents and protected by `frozen-rules`, but never checked, gives false confidence in exactly the situation cdec exists for: code written by coding agents and new contributors.

## 2. Goals and non-goals

**Goals**

1. Every existing tag means what its documentation says: `@no_side_effects` and `@immutable` become checked, and `factory` and `no-instantiation` use resolved types where available.
2. Rules can constrain behaviour: effects per scope, interactions by kind, field ownership, escapes, execution-context boundaries, and frozen effect signatures.
3. Developers and reviewers can see behaviour for any function, with no tags required, at three zoom levels above it: owner state, components, solution architecture.
4. Behavioural changes show up in `cdec check --base-ref` as a diff of what code does, not of lines.
5. The default install still needs Python only, and every existing workflow keeps working unchanged.
6. Every finding carries its evidence: the steps that produce it and how precisely it was resolved.

**Non-goals**

- **Soundness in the type-theory sense.** Analysis is best-effort and states its precision. An unresolved call is unknown (`?`), never pure.
- **Equal coverage for all seven languages from the start.** Python, C# and TypeScript come first. Elsewhere, the new rules report "skipped", using the existing convention.
- **Replacing XMI or the class diagram.** Both stay. Behaviour is a sidecar.
- **Runtime tracing as a requirement.** Trace enrichment is a late, optional phase.
- **A general-purpose static analyser.** Analyses exist only where a rule or a view needs them.

## 3. User-facing changes

All changes are additive. Section numbers in parentheses refer to the companion specification.

### 3.1 Diagrams

| Diagram | Shows | Replaces or extends |
| --- | --- | --- |
| Execution spine (3, 5, 6) | One function as a vertical spine of typed steps, with lanes for collaborators and resources, effect badges, and async, `yield` and concurrency windows | Extends the UML sequence diagram. `<uml-sequence>` regions become named focuses on the ESD |
| Owner state (18) | The owning object's fields as tracks: who writes each field, writes through an escaped `self`, retained references, field roles | New; also a panel on the class node |
| Component view (19) | Components grouped by execution context, with edges typed R, W, M, E, `new`, holds and resumes, each linked to its evidence steps | Extends the package diagram, whose edges today are mentions |
| Solution architecture (21) | Containers, stores, topics and external systems derived from code, config and deployment files | New top level |

### 3.2 Rule types

All rule types use the existing `rules.yaml` schema and produce `E-` keys.

| `type:` | Fails when | Waivable |
| --- | --- | --- |
| `forbidden-effects` | A selected function has a listed effect (R, W, M, E, N), directly or transitively | Yes |
| `forbidden-hazards` | A listed hazard is found in scope (held value, exposure, dual write, unobserved future, non-idempotent retry, re-entrant partial state, order-dependent effects) | Yes |
| `forbidden-interactions` | An edge from `from` to `to` has a listed kind | Yes |
| `writers-only` | A field or lane has a writer outside `allow` | Yes |
| `max-writers` | A lane has more than `max` writer components | Yes |
| `no-retained-escape` | A handle of a listed type is retained or published | Yes |
| `context-boundaries` | An edge crosses contexts with a listed overlay (`unguarded_write`, `held_read`) | Yes |
| `require-guard` | A write to a lane falls outside the required lock or transaction | Yes |
| `effect-signature-lock` | A target's effect signature differs from its recorded digest | No: re-baselined like `implementation-locks` |
| `max-spine-steps` | A function's spine is longer than `max` | Yes |

### 3.3 Tags

The shims gain six tags, with the same recognition rule as the existing ones:

- `@pure`
- `@effects(reads=, writes=, emits=)`
- `@context("name")`
- `@multiplicity("N")`
- `@owns("lane")`
- `@invariant("expr")`

An `@effects` tag is compared with the inferred signature, so it cannot drift. The existing `@no_side_effects`, `@immutable`, `@factory` and `@no_instantiation` keep their names and F-keys, but are now checked through effect summaries (section 4.5).

### 3.4 Command line

| Command | Purpose |
| --- | --- |
| `cdec esd <qualified-name> [--focus STEP] [-o FILE]` | Render one execution spine |
| `cdec components --scope <neighbourhood:…\|subsystem:…\|context:…\|lane:…>` | Render a component view |
| `cdec architecture [--derive]` | Render, or derive a first version of, the solution architecture |
| `cdec effects who-writes <lane>` / `who-holds <type>` | Query the effect index |
| `cdec explain <key>` | Print the evidence chain for any finding |
| `cdec check -A effects --target … --force` | Re-baseline effect-signature locks (privileged, like locks) |

`cdec check` needs no new flag: the effects engine runs with the others.

### 3.5 Web app and MCP

The Diagrams page gains the ESD, component and architecture views, all linked to one another:

- **Class to ESD:** a class node opens its operations' ESDs.
- **ESD to class:** an ESD lane opens its class.
- **Edge to steps:** a component edge lists the ESD steps that produce it.

The existing diff colouring applies to steps and edges against any baseline. The MCP server gains `esd`, `effects_of`, `who_writes`, `interactions` and `explain`, so an agent can see what a function does before changing it.

## 4. Design

The effects engine is a new package that reads the same `Project` the other engines read. It adapts its findings into `Violation`s, like the conformance, lock and reference engines already do. Nothing in the existing engines has to change, except that tag conformance delegates four tags to it.

&#91;embedded content: Where the effects engine sits in cdec's pipeline\]

### 4.1 Module layout

```text
src/code_constraints/
  effects/
    model.py          # TypeRef, Effect, Message, Lane, Window, Hazard, EffectSummary (spec 7, 18.6)
    resolve.py        # resolution tiers 0-2 (spec 8.4); tier 1 uses Project as the type environment
    summary.py        # per-function summaries; fixed point over the call graph (spec 13.1)
    index.py          # canonical lanes, effect index, writers and holders
    escapes.py        # escape and retention analysis (spec 18.3)
    analyses/         # held_values.py, exposure.py, reentrancy.py, dual_writes.py (spec 13)
    effects_file.py   # .cdec/effects.yaml loader; starter packs
    cache.py          # summaries keyed by AST fingerprint
    esd.py            # ESD documents, built lazily per operation (spec 7)
    components.py     # component graphs and scopes (spec 19)
    architecture/     # derivation from code, config and deployment files (spec 21)
  python/effects.py      csharp/effects.py      typescript/effects.py   # tier 0-1 walkers
  semantic/              # optional tier 2 backends: jedi, roslyn sidecar, tsserver
  lint/rules/            # one module per new rule type, registered as today
frontend/src/components/diagram/
  EsdCanvas.svelte  ComponentView.svelte  ArchitectureView.svelte
```

### 4.2 Model

- **`Project.behaviour`** is a new optional field (`BehaviourModel | None`) holding operation summaries, execution contexts and graphs. It is `None` for models from older cdec versions and for languages without an effects walker, so every consumer has to handle its absence.
- **XMI stays structural.** Behaviour is written to a sidecar (`<model>.behaviour.json`) next to `reference.xmi` and snapshot files, so `test_xmi_roundtrip` is unaffected. A UML profile with stereotypes can mirror it later for external tools.
- **`Class.dependencies` stays** as the fallback for languages without effects. Where effects exist, the package and component graphs use typed interactions instead.

### 4.3 Resolution tiers

As specified in section 8.4 of the spec. Tier 0 reuses `core/receivers.py` and the import maps. Tier 1 resolves receivers through attribute, parameter and return types already in `Project`: the class model is the type environment. Tier 2 backends are optional extras (`code-constraints[semantic]`), discovered at run time and never required. Every effect carries its tier, and rules accept `min_resolution`.

### 4.4 Storage

| Data | Location | Committed |
| --- | --- | --- |
| Library effect rules | `.cdec/effects.yaml` | Yes |
| Effect-signature lock digests | Below the marker line in `.cdec/rules.yaml`, beside lock digests | Yes |
| Execution contexts | `contexts:` in the settings part of `.cdec/rules.yaml`, or `@context` tags | Yes |
| Architecture baseline and declared layer | Beside `reference.xmi` | Yes |
| Behaviour sidecars of snapshots | `.cdec/snapshots/` | Yes, with their snapshots |
| Summaries and ESD cache | `.cdec_cache/behaviour/`, keyed by the lock engine's AST fingerprints | No |

Keying the cache by AST fingerprint means formatting-only edits are cache hits, for the same reason they pass a lock.

### 4.5 Engine, keys and tag conformance

- **Keys.** `core/keys.py` gains `"effects": "E"` in `ENGINE_PREFIX`, and `KEY_RE` accepts `E`. Keys follow `make_key(engine, rule, qualified_name, detail)`, with the detail built from the lane, the effect kind and the target, never from line numbers. That keeps keys stable across unrelated edits, as the rest of cdec's keys are.
- **Waivers.** `effect-signature-lock` violations are `waivable=False` and re-baselined with `cdec check -A effects --target … --force`, mirroring `implementation-locks`. Everything else is waivable through `exceptions:`.
- **Tag conformance** keeps its F-keys and rule names. For languages with an effects walker it checks:
  - `@immutable` as "no M on the class's fields outside construction, from anyone"
  - `@no_side_effects` as "no R, W, E or N, and no M outside locals"
  - `@factory` and `@no_instantiation` against resolved constructions

  For the other languages it keeps today's heuristics.

### 4.6 Rendering

- **Graph builders.** `core/graph_model.py` gains `build_esd_graph`, `build_component_graph` and `build_architecture_graph`.
- **ESD layout.** The ESD layout (spec 15) is computed server-side, so the CLI's SVG and the web canvas are identical and deterministic. `EsdCanvas.svelte` draws the laid-out graph without re-laying it.
- **Component and architecture views** use SvelteFlow and the existing reveal, hide, saved-view and diff-colouring machinery.

### 4.7 MCP and agents

- **New tools.** `esd`, `effects_of`, `who_writes`, `interactions` and `explain` return the same JSON the web app consumes.
- **Stop hook.** It needs no change.
- **Bundled assets.** `cdec-architect.md` and the guardrails skill are updated to describe each tag's actual enforcement in each phase, so agents never rely on a constraint that is not checked yet.

## 5. Compatibility and migration

No existing file format, command or key changes meaning. The one visible behaviour change is that four tags become stricter, and that is introduced behind an option so no project's build turns red on upgrade.

| Area | Impact | Handling |
| --- | --- | --- |
| `rules.yaml`, XMI, snapshots, proposals | None; new fields and sidecars are optional | Readers treat a missing sidecar as "no behaviour data". Behavioural diffs against old snapshots report skipped |
| Stricter tag conformance | `@immutable` and `@no_side_effects` find more violations; `@factory` and `@no_instantiation` change some results | `tag-conformance` gains `analysis: heuristic \| effects`, defaulting to `heuristic` for one minor release. Then the default flips, with a release note and the `cdec check -A rules` ratchet to accept the new findings |
| Existing F-keys | Exceptions must stay valid | Findings equivalent to today's keep their detail format (`func.field`, `func->callee`), so their keys do not move. New kinds of finding get new details |
| `E-` keys in older cdec | An older cdec does not match `E-` in `KEY_RE` | A `requires: ">=X.Y"` setting in `rules.yaml` fails fast with a clear message when an older cdec reads a newer config |
| Cost of `cdec check` | Effect inference adds work | The engine runs only when an E rule, a delegated tag or a behaviour view needs it. Summaries are cached by AST fingerprint |
| Languages without an effects walker | No behaviour data | E rules report skipped, never pass. Tag conformance keeps its heuristics there |
| `<uml-sequence>`, `<uml-activity>` tags | Keep working | They become named focuses on the ESD. The UML sequence model remains available as an export |

## 6. Delivery plan

Seven phases, each a minor release that stands on its own. Phase 1 comes first because it has no UI work, fixes two tags users rely on today, and builds the summaries every later phase reads. Each phase is done when its acceptance criteria pass in CI, as case folders.

| Phase | Scope | Acceptance criteria |
| --- | --- | --- |
| 1. Effect summaries | `effects/` core, Python and C# walkers at tiers 0–1, `effects.yaml` with starter packs, cache, `E-` keys, `forbidden-effects`, `tag-conformance` `analysis: effects` | Section 2 of the review passes as cases: `self.items.append` and `receipt.total = 0` from another class fail `@immutable`; a database call fails `@no_side_effects`. Existing enforce cases are unchanged under `analysis: heuristic` |
| 2. Execution spine | ESD IR and layout, `cdec esd`, `EsdCanvas.svelte`, links to class nodes, diff colouring, `effect-signature-lock`, MCP `esd` and `effects_of` | Golden ESD IRs for the spec's examples (sections 9.2, 10.3, 11.2, 16) match field by field. SVGs are byte-identical across two runs. A refactor that keeps effects passes the lock; an added write fails it |
| 3. Owner state and escapes | Field tracks, escape and retention analysis, `writers-only`, `no-retained-escape`, `@owns`, `@invariant`; `factory` and `no-instantiation` by resolved type | The collector example (spec 18.8) reports exactly its three findings, in Python and C# |
| 4. Component view | Component graphs and scopes, `@context`, `contexts:`, `forbidden-interactions`, `max-writers`, `context-boundaries`, `cdec components`, MCP `interactions` | The rollback example (spec 19.6) reproduces its edge table. `ui-reads-domain-only` fails on a write and passes on a read |
| 5. Hazards and TypeScript | Held values, exposures, multiplicity, dual writes, re-entrancy; `forbidden-hazards`, `require-guard`; TypeScript walker | `HitFlash` (spec 10.3), `AdvanceFrame` (16) and `WalletService.debit` (11.2) report their documented hazards, and their fixed versions report none |
| 6. Solution architecture | Derivation from entry points, deployment and infrastructure files; cross-service relations; architecture baseline; `cdec architecture` | The order platform (spec 21.6) reproduces its relation table, including the undeclared and stale relations |
| 7. Traces (optional) | OpenTelemetry ingestion, observed vs possible, disagreement report | A traced run of an example fills an unresolved `?` and promotes a possible hazard to observed |

## 7. Testing strategy

The existing case-folder convention carries over unchanged. A new engine directory joins `check`, `enforce`, `lock` and `reference`, so every rule type gets a hand-solvable proof per language, discovered by `tests/test_case_folders.py` with no code change.

```text
tests/cases/effects/forbidden-effects/python/
    inputs/case.yaml
    inputs/src/...
    inputs/rules.yaml
    inputs/effects.yaml          # library rules the case relies on
    outputs/effects.json          # expected E-findings, canonicalised
    README.md                     # walkthrough that derives the findings by hand
tests/cases/enforce/immutable/python/heuristic/   # today's behaviour, expectations unchanged
tests/cases/enforce/immutable/python/effects/     # adds container mutation and a write from another class
```

The enforce cases for the four delegated tags use a fourth path segment, one per analysis mode. That extends the four-segment form `lock/locked` already uses, and the `heuristic` folders prove that upgrading changes nothing until a project opts in.

Above the case folders:

- **Golden IR fixtures.** `tests/fixtures/esd/<lang>/*.esd.json` holds each spec example's ESD, compared field by field. These are the acceptance tests of phases 2–5.
- **Layout snapshots.** SVG output is compared byte for byte, which also proves the layout is deterministic.
- **Invariant checks.** The validator for spec section 7.1 runs on every IR the suite produces. A grammar-based generator feeds random functions through the extractor and asserts the invariants hold.
- **Fixed-point properties.** Summary inference must terminate and reach the same result regardless of the order the call graph is visited in, including recursive components.
- **Precision corpus.** Per language and tier, the suite records the share of calls left `?` on `examples/` and fails if it rises. This tracks coverage debt explicitly instead of letting it hide.
- **Hazard recall.** Each documented hazard has a positive case and a fixed counterpart that must be clean.
- **Performance.** `cdec check` on `examples/` and on a large open-source project per language is timed in CI. The maintainers set the budget; the effects engine is opt-in until it fits.

## 8. Alternatives considered

| Alternative | Strongest argument for it | Why not as proposed |
| --- | --- | --- |
| Delegate analysis to an external analyser (CodeQL, Semgrep, Pyright plugins) | Mature data-flow engines with years of precision work | Each needs its own install, and some carry licence limits; their models cannot feed cdec's diagrams or keys. They remain candidates for tier 2 backends |
| Require compilers (Roslyn, `tsc`) for all analysis | Precise types and symbols from day one | Breaks cdec's Python-only install. Kept as optional tier 2, with tier 1 covering most of the gap at no cost |
| Extend UML sequence diagrams instead of adding the ESD | Standard notation that existing tools can read | UML has no effect typing, no resolution displaced from its call, no suspension or exposure windows, and combined fragments do not scale. Any extension would be non-standard anyway. UML stays available as an export |
| Declared effects only: developers annotate, cdec trusts | Cheap and precise wherever annotations exist | Annotations drift silently, which is the problem cdec exists to solve. The proposal checks `@effects` against inference instead of trusting it |
| A separate tool | Faster to prototype, no risk to cdec | Duplicates the governance loop (keys, exceptions, ratchet, Timeline, MCP), which is cdec's most valuable part |
| Start with the diagrams, add rules later | Visible value early | Diagrams without checks repeat today's sequence-diagram limitation. Starting with summaries fixes real gaps first and gives every view its data |

## 9. Open questions for the maintainers

1. **Key letter and detail format.** Is `E-` acceptable, and should the detail string be lane, kind and target, or should it include the step's path in the spine so that two writes in one function stay separate?
2. **Opt-in period.** How long should `analysis: heuristic` stay the default for tag conformance: one minor release, or until the precision corpus reaches a threshold?
3. **Architecture baseline location.** Sidecar next to `reference.xmi`, or mirrored into the XMI through a UML profile?
4. **Language order after Python, C# and TypeScript.** Julia and Odin attach operations to types through `core/receivers.py`, which helps tier 1. Lua has no declared types and would stay at tier 0.
5. **Tier 2 packaging.** For Roslyn: a `dotnet tool`, a prebuilt sidecar like the Odin binary, or both? For TypeScript: the project's own `typescript` package, or a bundled one?
6. **ESD rendering.** Is a custom renderer outside SvelteFlow acceptable for the ESD, given that its layout must stay vertical and deterministic?
7. **`<uml-sequence>` future.** Keep it as a focus on the ESD permanently, or deprecate it once ESDs ship?
8. **Performance budget.** What time can the effects engine add to `cdec check` on a large repository before it must stay opt-in?
9. **Static export.** Is an HTML site of all ESDs and views in scope, or are saved views in the web app enough?

## 10. Documentation package

Read this proposal first. The specification is the reference to implement against, and the review is the evidence for the motivation.

| Document | Purpose | File in the package |
| --- | --- | --- |
| Doc | Decision document: what, why, design, phases, open questions | `01-enhancement-proposal.md` |
| Doc | Normative reference: notation, IR, extraction per language, analyses, layout, component and architecture views, and the cdec mapping (sections 1.1, 8.4, 20.9) | `02-execution-spine-diagrams-spec.md`, with figures `esd-*.svg` |
| Doc | Code-level review of cdec at `8c05b56`: strengths, gaps with file references, risks | `03-cdec-review.md` |

The specification's worked examples (sections 9.2, 10.3, 11.2, 16, 18.8, 19.6, 21.6) double as the acceptance fixtures named in section 6.
