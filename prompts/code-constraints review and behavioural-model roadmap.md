# code-constraints: review and behavioural-model roadmap

Dec 5, 2026 · @Francisco

## 1. Where cdec stands today

cdec already has the hardest part of an architecture-control tool: the governance loop. Rules live in one committed file, every issue has a stable key, every exception is a reviewed line with a reason, the ratchet makes adoption possible, and the CLI, web app and MCP server share one library. What it lacks is a model of *behaviour*. The model is structural (packages, classes, attributes, operations, tags and raw type mentions), with activity and sequence diagrams that exist only for comment-tagged regions and carry no types, effects or concurrency. The execution spine, component and architecture views are that missing behavioural model, and they plug into the governance loop that is already there.

| Area | What the code does (v0.1.1, commit 8c05b56) | Assessment |
| --- | --- | --- |
| Parsing | Python via `ast`; C#, TypeScript, Svelte, Lua, Julia via tree-sitter; Odin via a bundled binary. No type resolution: `python/conformance.py` states detection is heuristic | Broad and dependency-light; the absence of types limits every body-level check |
| Model | `core/model.py`: `Project` with packages, classes (attributes, operations, bases, `rules`, `dependencies` as raw type-name strings), plus `Activity` and `Sequence`; XMI 2.1 round-trip | Clean and language-agnostic; behaviour is a thin add-on |
| Behaviour diagrams | `<uml-activity>` and `<uml-sequence>` comment tags (`core/tags.py`) select a region; `python/sequence.py` emits post-order calls with paired returns and `alt`/`opt` fragments; `loop` is reserved but not emitted | Opt-in and region-bound; useful for documentation, not for analysis |
| Rules | Four engines with key prefixes: model rules (V), tag conformance (F), implementation locks (L), reference gate (R), plus `abstraction-candidates` | Well separated; each engine is an adapter behind one `Rule` interface (`lint/rules/base.py`) |
| Tags | `@layer`, `@sealed`, `@immutable`, `@factory`, `@no_instantiation`, `@locked`, `@no_side_effects` via no-op shims | Good ergonomics; `@no_side_effects` is recorded but its body analysis is "not available yet" |
| Workflow | Exceptions with reasons, ratchet adoption, reference/target designs, proposals, snapshots and Timeline, Claude Code Stop hook, MCP tools | The strongest part of the product; nothing in this review needs to change it |

## 2. Gaps found in the code

Each gap below is something a developer or reviewer cannot control today, because the model has nothing to represent it.

**Dependencies are mentions, not interactions.** `Class.dependencies` holds PascalCase names found in method bodies (`_body_type_refs` in `python/parser.py`; the C# parser uses the same heuristic). An edge therefore means "the name appears". It cannot tell a read from a write, a call from a construction, or a held reference from a passing one. Calls through injected services, parameters and return values (`self.repo.save(order)`, `get_bus().publish(e)`) add no edge at all unless a PascalCase name happens to appear. `forbidden-package-references` and `layer-dependencies` inherit both limits: they can forbid "UI mentions domain" but not "UI writes domain state", and they miss interactions that never name a type.

**`@immutable` is unsound.** `python/conformance.py` flags only `self.<field> = …` outside `__init__`, and the C# analyzer matches field reassignment in the same way. These all pass today:

```python
@immutable
class Receipt:
    def __init__(self, items: list[Item]):
        self.items = list(items)

    def add(self, item: Item) -> None:
        self.items.append(item)          # mutation through a container: not detected


class Till:
    def close(self, receipt: Receipt) -> None:
        receipt.total = Money(0)         # write from another class: not detected
        receipt.items.clear()            # same
```

**`@no_side_effects` is not checked at all.** `core/rules.py` registers it and `frozen-rules` protects the tag, but nothing examines the body (stated in `skills/cdec-guardrails/tags.md`). The bundled agent assets nevertheless tell coding agents to use it for "no direct DB calls" on application-layer query methods (`agents/cdec-architect.md`). That is a trap: the agent and the reviewer both believe a constraint is enforced, and it is not.

**Sequence diagrams are documentation, not analysis.** They exist only inside a `<uml-sequence>` region. Lifelines are receiver *names* (`_receiver_name` in `python/sequence.py`): `self.repo` and a local alias `repo` become two lifelines, and two different objects called `client` merge into one. Every call gets a synchronous return arrow, so `await`, `create_task`, fire-and-forget and `yield` look the same. Loops are reserved in `Fragment` but not emitted. Nothing carries a type or an effect, so a sequence diagram cannot be checked against anything.

**`no-instantiation` and `factory` guess by name.** A call counts as a construction when the callee is a project class name or is capitalised (`_constructions`, `_callee_name`). Factory functions, `cls(...)`, aliased imports and constructor calls through modules are missed. Capitalised non-constructors are flagged.

**No execution context, multiplicity or concurrency.** Nothing in the model says that two methods run on different threads, in different request handlers or across an `await`. Rules therefore cannot express "the network thread never writes simulation state" or "handlers that run `×N` must not read-modify-write a row".

**No level above packages.** The package diagram is the top of the model. Services, deployables, topics and data stores, and the relations between them, are outside cdec's view, so the architecture that matters most in a multi-service system is unchecked.

## 3. What each diagram adds to developer control

The four views form a zoom stack over one model. The class diagram stays the structural view. The others add what the code *does*: to state, resources and other components, across time and threads. Each view brings constraints that cdec cannot express today, and each one fixes at least one gap from section 2.

| View | What a developer sees that cdec cannot show today | Constraints it enables | Gaps it closes |
| --- | --- | --- | --- |
| Execution spine (ESD) | Any function, without tags: steps with types, effect badges, async and yield windows, held values, exposures | `forbidden-effects`, `effect-signature-lock`, `no-held-values-across-suspension`, and a real `@no_side_effects` | Sequence diagrams as analysis; `@no_side_effects`; `factory` and `no-instantiation` resolved by type, not by name |
| Owner state and escapes | Every field of a class as a track, who writes it (the owner, or a collaborator through an escaped `self`), field roles, retained references | `writers-only` per field or class, `no-retained-escape`, a sound `@immutable` | `@immutable` misses container mutation and writes from other classes |
| Component view | Components grouped by execution context, edges typed R, W, M, E, `new`, holds, with evidence back to ESD steps | `forbidden-interactions` (edges filtered by kind), `max-writers`, context boundaries, unguarded cross-context writes | Dependencies as mentions; no context, multiplicity or concurrency |
| Solution architecture | Containers, data stores, topics and external systems derived from code, config and deployment files, with typed, evidenced relations | A container baseline in `reference`, architecture diffs as R-keys, declared data ownership | No level above packages |

### 3.1 Rules in cdec syntax

Each new rule type fits the existing `rules.yaml` schema: `id`, `type`, `severity`, selectors with the same glob semantics as `match_any_glob`, and a `message` template.

```yaml
rules:
  # The layering rule cdec cannot express today: reading is fine, changing is not.
  - id: ui-reads-domain-only
    type: forbidden-interactions
    severity: error
    from: ["myapp.ui.**"]
    to:   ["myapp.domain.**"]
    kinds: [W, M]
    message: |
      '{source}' changes domain state in '{target}'. UI code may read the domain,
      but must change it through an application command.

  # Makes @no_side_effects mean something, and extends it to whole layers.
  - id: domain-is-pure
    type: forbidden-effects
    severity: error
    in: ["myapp.domain.**"]
    effects: [R, W, E, N]          # M on the owner's own fields stays allowed
    message: Domain code must not touch I/O, queues, clocks or randomness.

  # Ownership: one aggregate root writes the order's state.
  - id: order-single-writer
    type: writers-only
    severity: error
    lane: myapp.domain.Order.*
    allow: ["myapp.domain.Order", "myapp.domain.OrderFactory"]

  # Collaborators may use a handle during a call, but not keep it.
  - id: planner-not-retained
    type: no-retained-escape
    severity: warning
    of: ["game.Planner"]

  # Like implementation-locks, but freezes what the function does to the world,
  # not its syntax. Refactors pass; a new write or emit fails.
  - id: handler-behaviour-frozen
    type: effect-signature-lock
    severity: error
    targets: ["myapp.handlers.OrderHandler.handle"]

  # Concurrency, with contexts from @context tags or the config.
  - id: no-unguarded-cross-context-writes
    type: context-boundaries
    severity: error
    forbid_overlays: [unguarded_write]
```

### 3.2 Tags

The tags extend the existing shims and follow the same recognition rule (a tag counts only when the shim is in scope):

| Tag | Meaning | Checked by |
| --- | --- | --- |
| `@no_side_effects` (existing) | No effects other than local computation and the return value | Effect inference, finally |
| `@pure` | No effects at all, including `M` on the owner | Effect inference |
| `@effects(writes=[...], emits=[...])` | The declared effect signature | Compared with the inferred one, so the tag cannot drift |
| `@context("simulation")` | Execution context of a class or function | Component view and `context-boundaries` |
| `@multiplicity("N")` | How many instances run at once | Exposure analysis |
| `@owns("orders")` | Declared data ownership | `writers-only`, generated |
| `@invariant("count == len(commands)")` | Fields that must change together | Re-entrancy hazard |

### 3.3 The @immutable example, revisited

With effect inference and escape remapping, every line in section 2's example becomes an `M` effect on a `Receipt` field:

- **Owner's method:** `Receipt.add` mutates `self.items`.
- **Other class:** `Till.close` mutates `Receipt.total` and `Receipt.items` through its parameter.

`@immutable` then compiles down to `writers-only` with an empty allow list outside construction, and both violations are reported with the step that causes them and a link to the ESD.

## 4. How it fits cdec's architecture

The behavioural model should be a fifth engine behind the existing `Rule` interface, not a second tool. Everything users already rely on then applies unchanged: keys, exceptions, the ratchet, `--base-ref`, the Timeline, proposals, MCP and the Stop hook. The one real design decision is how to resolve types without breaking cdec's promise that it needs Python only.

### 4.1 Semantic resolution in tiers

Effect inference needs to know that `self.repo.save(order)` is `OrderRepo.save`, whose summary writes `orders`. cdec's parsers have no type resolution, and making Roslyn or the TypeScript compiler mandatory would break the zero-dependency install. Three tiers keep the promise and still raise precision:

| Tier | Source of types | Available for | Dependency |
| --- | --- | --- | --- |
| 0, syntactic | Names, import maps (`build_import_map`), `core/receivers.py` | All 7 languages | None |
| 1, model-typed | cdec's own `Project`: attribute types, parameter annotations, return types and bases, used as the type environment for receivers | All 7 languages; strong for C#, TypeScript and annotated Python | None: pure Python on the model cdec already builds |
| 2, compiler-backed | Jedi for Python; a Roslyn sidecar for C# when `dotnet` exists; the TypeScript checker when `node` exists | Python, C#, TypeScript | Optional extras (`code-constraints[semantic]`) |

Tier 1 is the key insight: the class diagram becomes the type environment of the behaviour analysis. Every effect records its tier as provenance (as `ModelInfo` already records where a model comes from). A rule can set `min_resolution: 1` to ignore weaker evidence, and unresolved calls show `?` rather than being treated as pure.

### 4.2 Model and files

- **Model.** `Project` gains a `behaviour` section: one `EffectSummary` per operation (direct and transitive effects, escapes, field roles), execution contexts, and the component graph. ESD documents are built lazily per operation for the canvas, from the same summaries.
- **XMI.** XMI stays structural. Behaviour goes in a sidecar JSON next to it, optionally mirrored as stereotypes in a UML profile for tools that read XMI. That keeps `test_xmi_roundtrip` stable.
- **Committed files.** `.cdec/effects.yaml` holds library effect rules, with starter packs in the style of `lint/starters.py` (SQLAlchemy, httpx, aiokafka, EF Core, Unity, node-postgres). `effect-signature-lock` digests go below the marker line in `rules.yaml`, exactly as lock digests do now.
- **Cache.** Summaries go in `.cdec_cache/`, keyed by the AST fingerprints that the lock engine already computes (`python/fingerprint.py` and siblings). Reformatting is a cache hit, for the same reason it passes a lock.

### 4.3 Engine and keys

A new engine, `effects`, adapts into `Violation` like the conformance and lock engines do, with its own key prefix (for example `E-`). Most effect findings are waivable through `exceptions:`. `effect-signature-lock` should behave like `implementation-locks`: not waivable, re-baselined by a lead with `cdec check -A effects --target … --force`. The existing tag-conformance engine (F-keys) then delegates `@immutable`, `@no_side_effects`, `@factory` and `@no_instantiation` to the effect summaries, so the tags keep their keys and become sound.

### 4.4 Diagrams in the web app

- **Execution spine.** Generated for any operation, with no tags. The existing `<uml-sequence>` and `<uml-activity>` tags keep working as named views: a region becomes a focus on the ESD, and `granularity` maps to the ESD detail levels. The ESD needs its own deterministic layout component under `frontend/src/components/diagram/`, because a force or dagre layout cannot keep the spine vertical.
- **Component and architecture views.** These are graphs, so they fit SvelteFlow and the existing reveal, hide and saved-view machinery directly.
- **Linking.** A class node links to its operations' ESDs. An ESD lane links to its class node. A component edge lists its evidence steps.
- **Diff mode.** `DiffStatus` already colours classes against a baseline. The same colouring on ESD steps and component edges gives a *behavioural* diff for `--base-ref`, which addresses the README's own point that a diff shows lines, not the shape of the design.

### 4.5 Agents, proposals and the Timeline

- **MCP tools:** `effects_of(qn)`, `who_writes(lane)`, `esd(qn)`, `interactions(scope)` and `explain(key)`. An agent can then check what a function does before editing it, not after the gate fails.
- **Stop hook.** It needs no change. A coding agent that adds a database write to a domain function, or a write from the UI into domain state, is stopped by `cdec check` like any other violation.
- **Designs and proposals** can declare intended interactions and effect signatures. Those are diffed against the code the same way class designs are, so a locked plan constrains behaviour as well as structure.
- **Snapshots** store effect signatures, so the Timeline shows behavioural drift, not only structural drift.
- **Agent assets.** `cdec-architect.md` and the guardrails skill should describe each tag's real enforcement status until `@no_side_effects` is checked, so agents do not rely on a constraint that does not exist.

## 5. Risks and trade-offs

The largest risk is noise. A gate that cries wolf gets its rules switched off, which undoes the trust cdec's governance loop depends on. Most mitigations below exist to keep false positives visible and cheap to handle.

| Risk | Why it matters | Mitigation |
| --- | --- | --- |
| Imprecision in dynamic languages | Duck typing in Python, Lua and Julia leaves receivers unresolved, which produces `?` effects | Tiered resolution with provenance; `min_resolution` per rule; unresolved calls reported as "unknown", never as violations by default; the ratchet for existing code |
| Uneven language coverage | Seven languages today; a behaviour engine for all of them is a large effort | Python, C# and TypeScript first. Elsewhere, rules report "skipped" (the existing convention never shows a skipped rule as a pass) |
| Interprocedural cost on large repos | Transitive effects need a fixed point over the call graph | Summaries cached by AST fingerprint; propagation only when a summary changes; per-rule scopes |
| Library knowledge | Effects of third-party calls come only from `effects.yaml` | Starter packs per ecosystem; `?` badges count as coverage debt, and the web app lists the most frequent unresolved calls as rule suggestions |
| Two kinds of sequence diagram | Tagged UML sequences and ESDs would overlap | Keep UML sequences as a documentation export of the ESD, not as a second extractor |
| Product focus | Concurrency hazards and service architecture widen the scope | Ship in phases that each close a gap users already hit (section 6); concurrency rules stay opt-in |
| Locked behaviour vs locked syntax | Two lock kinds could confuse users | Name them by intent in the docs: `@locked` freezes *how* code is written; `effect-signature-lock` freezes *what* it does to the world |

## 6. Roadmap

Start with effect summaries, because they fix two tags users already rely on and every later view is built from them. Each phase ships on its own and closes a gap from section 2. Effort is relative (S, M, L) to cdec's current engines.

| Phase | Deliverable | Closes | Effort |
| --- | --- | --- | --- |
| 1. Effect summaries | Direct and transitive effects for Python and C# at tiers 0–1; `.cdec/effects.yaml` with starter packs; `forbidden-effects`; `@no_side_effects` checked; `@immutable` sound for container mutation and writes through parameters | The unchecked `@no_side_effects`; unsound `@immutable` | M |
| 2. Execution spine | ESD canvas for any operation: types, loops, async, `await`, `yield`, effect badges; behavioural diff against `--base-ref`; `effect-signature-lock`; MCP `esd` and `effects_of` | Sequence diagrams as documentation only | L |
| 3. Owner state and escapes | Field tracks and roles, escape remapping, retention; `writers-only`, `no-retained-escape`, `@owns`; `factory` and `no-instantiation` by resolved type | Name-based construction checks; writes from other classes | M |
| 4. Component view | Typed interaction edges replace mention dependencies (mentions stay as a fallback); `@context`; `forbidden-interactions`, `context-boundaries`, `max-writers` | Dependencies as mentions; no execution context | M |
| 5. Hazards and TypeScript | Held values across suspensions, exposures, multiplicity, dual writes; TypeScript at tier 2 | No concurrency model | L |
| 6. Solution architecture | Containers, stores, topics and external systems derived from code, config and deployment files; cross-service edges; a container baseline in `reference`; architecture diffs as R-keys | No level above packages | L |
| 7. Traces (optional) | OpenTelemetry enrichment: observed vs possible effects, unresolved calls filled in, provoked interleavings | Precision limits of static analysis | M |

Phase 1 is the right first step. It touches only the conformance engine and a new effects module, it needs no UI work, and its result shows up as violations in the existing report. Users see the value on day one.
