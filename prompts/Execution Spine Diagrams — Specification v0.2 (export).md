# Execution Spine Diagrams — Specification v0.2

Dec 5, 2026 · @Francisco

## 1. Purpose and scope

An execution spine diagram (ESD) shows one function or process as a vertical run of steps. Every object it touches is a lane, every side effect is a typed message, and every interval in which the world can change under it is a visible window. Diagrams are generated from source code through the AST and semantic model, and can optionally be enriched with runtime traces.

An ESD answers five questions about a single focal function:

- What happens, in what order, including loops, branches and early exits.
- Which collaborators are involved, and when they are created.
- What changes outside the function: state, resources and messages.
- Where control leaves the function: async calls, awaits, yields.
- Where shared state is exposed to other actors, and whether that exposure is guarded.

The scope is one focal function per diagram. Callees appear either collapsed into one step or expanded as a nested spine. An ESD is not an architecture or class diagram. A system view is a set of ESDs linked through the lanes they share.

### Design principles

1. **Spine first.** The control flow of the focal function is the vertical axis. Time flows downward in program order but is not drawn to scale.
2. **Effects are messages.** A side effect is drawn as an arrow to the thing it changes, not as a note beside a step.
3. **Windows are first-class.** Async gaps, suspensions and unguarded intervals are drawn as regions, because most concurrency bugs live there.
4. **Everything is derivable.** Every element traces back to a code location or a trace event. Human edits go into an overlay file that survives regeneration.
5. **Honest uncertainty.** What static analysis says is possible is drawn differently from what a trace observed. An unknown effect is shown as unknown, never as pure.
6. **Deterministic layout.** The same IR always produces the same picture, so diagrams can be diffed in code review.

### Relation to UML sequence diagrams

ESDs keep lifelines and messages. They add phases, effect typing, async resolution drawn at a different row from the call, suspension windows, exposure bars and computed hazards. The combined-fragment boxes (`loop`, `alt`, `par`) are replaced by gutter loop arrows and split spine columns, which stay readable when nested.

### How to read this document

Sections 2–6 define the notation. Sections 7–13 define the intermediate representation (IR) and how to extract it from C#, Python and TypeScript. Sections 14–15 cover trace enrichment, layout and rendering. Section 16 is an end-to-end worked example, and section 17 defines conformance levels. Sections 18–20 extend the model to the owner's state and the references to it that escape, add the component view, and describe how every diagram is served from the code and used to enforce constraints. Section 21 adds the solution architecture view at the top of the stack. MUST, SHOULD and MAY are used as in RFC 2119.

### 1.1 Hosting in code-constraints (cdec)

This specification is tool-neutral, and it is also the reference for adding behavioural diagrams to code-constraints (`cdec`). The accompanying enhancement proposal gives the cdec-specific plan, and where the two differ, the proposal wins for cdec. The table maps each concept here to the cdec mechanism that hosts it.

| This specification | In cdec |
| --- | --- |
| ESD IR (section 7) | A behaviour sidecar next to the UML model; XMI stays structural |
| Callee summaries and the effect index (13.1) | `.cdec_cache/`, keyed by the AST fingerprints the lock engine already computes |
| Library rules file, `esd.rules.yaml` (12) | `.cdec/effects.yaml`, seeded from starter packs |
| Constraints file, `esd.constraints.yaml` (20.4) | New rule types in `.cdec/rules.yaml` (20.9) |
| Findings and hazards (13) | `Violation`s from a new `effects` engine, with `E-` keys |
| `esd:accept` annotations and the baseline file (12.4, 20.4) | `cdec exceptions allow KEY --reason …` and the existing ratchet; cdec keeps exceptions out of source code |
| `effect_signature: locked` and `esd.signatures.json` (20.6) | Rule type `effect-signature-lock`; digests below the marker line of `rules.yaml`, re-baselined like implementation locks |
| Extraction bindings (9–11) | Tier 2 of the resolution tiers (8.4); tiers 0 and 1 run on cdec's own parsers |
| Annotations (`@esd.effects`, `[Effects]`, `@esd-effects`) | Tags in the cdec shims: `@effects`, `@pure`, `@context`, `@multiplicity`, `@owns`, `@invariant` |
| `esd` CLI (20.3) | `cdec` subcommands (20.9) |
| ESD and component canvases (15, 19) | Web app pages: a custom ESD renderer, and the component and architecture views on SvelteFlow |

Version 0.2 adds this mapping, the resolution tiers (8.4), the cdec rule syntax (20.9) and the solution architecture view (21). Nothing that version 0.1 defined in sections 1–20 changes meaning.

## 2. Core concepts

An ESD is built from eight concepts: focal function, spine, step, phase, lane, message, effect and window. Hazards are findings computed from them.

| Concept | Definition | Drawn as |
| --- | --- | --- |
| Focal function | The function, method, coroutine or generator being diagrammed | The whole diagram |
| Spine | The control flow of the focal function, in program order | Central vertical column |
| Step | One unit of the spine: a statement, or a group of consecutive pure statements | Box on the spine |
| Phase | A named, contiguous group of steps | Horizontal band behind the steps |
| Lane | A participant other than the spine: a collaborator, state, a resource, a queue, a resumer or a concurrent actor | Header plus dashed lifeline to the right |
| Message | An interaction between a step and a lane, attached to the step's row | Horizontal arrow |
| Effect | An observation or change beyond the step's return value | Badge on the step plus a message to the affected lane |
| Window | An interval in which the focal function does not control some state | Bar on a lane, or a band across the diagram |
| Hazard | A computed finding, such as a stale read across a window or an exposed read-modify-write | Red marks plus an entry in the findings list |

### Step kinds

`entry`, `plain`, `call` (owned code, collapsible), `internal` (opaque library or framework work), `async_call`, `await`, `yield`, `resume`, `raise` and `return`. Branches and loops are regions over steps, not steps themselves.

### Lane kinds

- `object`: a collaborator the function calls, such as a repository, service or factory product.
- `state`: fields of `self`/`this`, static fields, module globals and captured closure variables. There is at most one state lane, and it sits next to the spine. Local variables are never lanes.
- `resource`: something that outlives the process or is shared across processes: a database, file, cache or external HTTP service.
- `queue`: a message broker, channel, event bus or command queue.
- `resumer`: whatever resumes a suspended spine, such as a scheduler, event loop, coroutine runner or iterator consumer.
- `ghost`: a concurrent actor that the focal function does not call but that can touch the same lanes, including other instances of the focal function itself.

### Ordering semantics

Vertical order on the spine is program order: a step happens before every step below it on the same path. A message happens at its step's row. Vertical position on a lane has no meaning beyond the messages attached to it, with one exception: a ghost message drawn inside a window means it may happen anywhere within that window.

## 3. Visual notation

Every element has a shape cue and a colour cue, so a diagram stays readable in greyscale and for colour-blind readers. Colour roles are fixed: purple for entry and exit, grey for neutral, teal for the owner's state lane, coral for effects, amber for async and suspension, red for hazards and writes by other actors, green for revalidation.

### 3.1 Spine elements

| Element | Drawn as | Source construct |
| --- | --- | --- |
| Entry | Purple box at the top, with the signature; multiplicity tag `×1`, `×N` or `?` | Function declaration |
| Plain step | Neutral rectangle | One or more consecutive pure statements |
| Call step | Neutral rectangle with a ⊕ marker when expandable | Call that resolves to owned code |
| Internal step | Grey pill | Library or framework work with no lane, such as a physics update |
| Branch | Spine splits into side-by-side columns that merge at a bar | `if`, `switch`, `match`, ternaries with effects |
| Loop | Back-arrow in the left gutter, labelled with the iteration source and an optional `×N` | `for`, `foreach`, `while`, `do` |
| Async call | Amber rectangle | Call that returns a future, promise or `Task` without awaiting it |
| Await | Amber rectangle that receives a resolution arrow | `await`, `.Result`, `.then` continuation |
| Yield | Amber rectangle that sends an arrow to the resumer lane, followed by a zigzag cut in the spine | `yield`, `yield return`, `yield*` |
| Raise | Red arrow leaving to the left gutter, ending at the handling band or at the diagram's edge | `raise`, `throw` |
| Return | Purple box at the bottom; early returns are purple pills at the end of their branch | `return`, end of body |

### 3.2 Lanes

| Lane | Header | Lifeline |
| --- | --- | --- |
| Object | Grey box | Dashed; starts at the top, or at the creation row for created objects |
| State | Teal box labelled `self` (or `this`, `module`) with the owner's type, immediately right of the spine, over a teal-tinted column that holds one track per field | Dashed |
| Resource | Hatched box; red when shared and unguarded, with its guarantee as a subtitle | Dashed |
| Queue | Grey box with a notch | Dashed |
| Resumer | Grey box placed right of the spine's collaborators, labelled with the scheduler's name | Dashed |
| Ghost | Dashed outline, faded text, multiplicity in the label (`net ×1`) | Dotted |

### 3.3 Messages

| Message | Line | End | Label |
| --- | --- | --- | --- |
| Call | Solid | Arrowhead on the lane | Method and key arguments |
| Return | Dashed, back to the step | Arrowhead on the step | Returned value |
| Create | Dashed | Arrowhead on the new lane's header | `new` or the factory method |
| Emit | Solid, no return | Arrowhead on a queue or resumer lane | Message or command type |
| Read | Dashed, from the lane | Hollow square at the lane, arrowhead on the step | What is read, with key when known |
| Write or mutate | Solid | Filled square on the lane | Target path, such as `orders[id]` or `self.status` |
| Resolve | Dashed amber, from the end of a pending bar | Arrowhead on the awaiting step | Resolved value |
| Resume | Dashed amber, from the resumer lane | Arrowhead on the first step after the window | Resume condition |
| Ghost write | Dashed red, from a ghost lane | Arrowhead on the affected lane, inside a window | Operation |

### 3.4 Bars, windows and markers

| Element | Drawn as | Meaning |
| --- | --- | --- |
| Pending bar | Narrow amber bar on the target lane, from the call row to the resolve row | An async operation in flight |
| Suspension window | Shaded band across all lanes, plus a zigzag cut in the spine | The spine is suspended at a yield or await |
| Exposure bar | Red bar on a resource lane from a read to the last write that depends on it, labelled with the anomaly class | An unguarded interval where another actor can interfere |
| Guard bracket | Bracket on a lane (lock) or in the left gutter (transaction), with acquire and release ticks and the isolation level | Protection over the steps it spans |
| Atomic tick | Short double bar on a lane | A single atomic operation; its exposure is zero |
| CAS marker | `=v?` tag on a write, with a retry loop back to the read | Optimistic concurrency |
| Held-value line | Red line in the left gutter, from the defining step to the using step | A value carried across a window from a lane that others can write |
| Effect badges | Up to five letters on the step's right edge (section 4) | The step's effects; no badge means pure |
| Unknown badge | `?` | The effects of an unresolved call are unknown |
| Revalidation badge | Green `ok` | The step re-checks a held value; hazards it covers turn neutral |
| Abandon path | Dotted line from a window to a cleanup step or the diagram's edge | The spine may never resume |
| Possible vs observed | Hollow or faded for possible (static); solid for observed (trace) | Provenance of a message |
| Effect signature | Footer line per lane | The function's aggregated effects |

### 3.5 Types

Every value that crosses between the spine and a lane carries its type, and every lane shows the type of the component it stands for. A reader can then see what flows where without opening the code. Types are printed in the source language's own syntax, minimally qualified, with the fully qualified name in a tooltip.

| Element | Type shown | Example (compact) |
| --- | --- | --- |
| Entry | Parameter types, return type, multiplicity | `handle(cmd: PlaceOrder): Task<Receipt>  ×N` |
| Lane header | Field or variable name, then its declared type; the concrete runtime type after `→` when it differs | `_repo` / `IOrderRepo → SqlOrderRepo` |
| Step, first line | The call with argument types; names too in full mode | `Remote(confirmed: int)` |
| Step, second line | `→` the bound local and its type, or the result type when nothing is bound | `→ remote: Input` |
| Create message | The constructed type | `new Order` |
| Read and resolve messages | The value type, unwrapped from its future | `ChargeResult` (from `Task<ChargeResult>`) |
| Pending bar | The future type | `Task<ChargeResult>` |
| Emit message | The message or command type | `OrderPlaced` |
| Yield step | The yielded type; the resume value's type when the consumer sends one | `yield WaitForSeconds`, `send: int` |
| Effect target | The key type when the key is not a literal | `orders[OrderId]` |
| Raise step | The exception type | `throw InsufficientFunds` |

Rules:

- **Detail levels.** `none`, `compact` (default) and `full`. Compact shows argument types only. Full adds parameter names, generic arguments and default values.
- **Abbreviation.** A type longer than 24 characters collapses its generic arguments in compact mode, as in `Dictionary<…>`.
- **Inferred types.** Types inferred by the checker rather than written in the source (Python without annotations, C# `var`, TypeScript inference) are drawn in italics.
- **Unknown types.** A type the extractor cannot determine is printed `?`. `Any`, `object`, `dynamic` and `unknown` are printed as they are, so weak typing stays visible.
- **Nullability.** `Entity?`, `Optional[Entity]` and `Entity | undefined` are always shown, because they decide whether a revalidation needs a null check.
- **Value types.** In full mode, C# structs and other value types carry a `val` tag. A held struct is a copy: other actors cannot mutate it, but it can go stale.
- **Declared vs runtime type.** A lane typed by an interface shows the interface. The concrete type comes from DI registrations (`AddScoped<IOrderRepo, SqlOrderRepo>()`) or from traces, and is drawn hollow when it comes from registration and solid when observed.

The anatomy of a full diagram is shown in section 16, which draws a complete example.

## 4. Side effects

A side effect is a message to a lane whose state outlives the step. Every effect has a kind and a target, and every step carries a badge for each effect kind it has, so pure steps are visible because they carry none.

| Badge | Kind | Target lane | Examples |
| --- | --- | --- | --- |
| R | External read | Resource, queue | `SELECT`, `File.ReadAllText`, `fetch`, `cache.get` |
| W | External write | Resource | `INSERT`, `File.WriteAllText`, `requests.post`, `cache.set` |
| M | Mutation | State or object | `self.status = "paid"`, `list.append` on a field, `entities[i] = e` |
| E | Emit | Queue or resumer | `producer.send`, `bus.Publish`, `create_task`, `queue.Enqueue` |
| N | Non-determinism | Ambient (no lane) | `datetime.now()`, `Random`, `Math.random()`, environment variables, iteration over unordered sets |

### 4.1 Targets

An effect target is a lane plus an optional path: `orders[order.id]`, `self.cart.items`, `ring[f % 600]`. Paths are cut to a configurable depth k (default 3) so the effect lattice stays finite (section 13.1). Keys that cannot be resolved statically are written `*`.

### 4.2 Transitive effects

A collapsed call step MUST show the union of its callee's transitive effects, with the callee's `self` effects remapped onto the caller's receiver. If `self.cart.add(item)` mutates `self.items` inside `Cart`, the caller's step shows `M` on `self.cart.items`. Collapsing a step never hides an effect. A call whose effects cannot be determined shows `?`. Unknown is never treated as pure.

### 4.3 Effect signature

The footer lists the function's aggregated effects per lane, in lane order: `orders DB: W (orders[*], ledger[*]) · broker: E (OrderPlaced) · self: M (status, total) · clock: N`. The same data is in the IR (`effectSignature`), so CI can fail a build when a function's signature changes unexpectedly, for example when a function that was pure starts writing.

The signature doubles as a checklist. For a rollback-capable simulation, every lane with M or W must be included in the snapshot or provably reset each frame. For a retryable handler, every W and E must be idempotent.

### 4.4 Transactions and units of work

A transaction or unit-of-work scope is drawn as a bracket in the left gutter, spanning the steps it covers, labelled with the store and isolation level. Effects on that store inside the bracket are atomic together. These are reported as hazards:

- **Effect outside the bracket.** A write to the transactional store that falls outside the bracket.
- **Dual write.** A W or E on a different lane inside the bracket, or between the commit and the end of the function, such as publishing an event before or after commit. The usual fix is the transactional outbox pattern.
- **External call inside a transaction.** An external call or suspension inside the bracket, which holds locks open for an unbounded time.

### 4.5 Retries and idempotency

A step inside a retry region (a loop whose condition depends on a caught exception, or a call matched as a retry policy by the rules file) is marked `↻`. Any W or E inside it whose rule is not marked `idempotent: true` is a hazard.

## 5. Async, generators and coroutines

Every point where the focal function gives up control is drawn as a break in the spine, and everything that can happen during that break is drawn inside a window. This covers `await` as well as `yield`. Every await is a suspension point where other tasks on the same scheduler can run.

### 5.1 Futures and pending bars

An `async_call` returns a future at once. A pending bar starts on the target lane at the call row and ends at the row of the step that awaits it, where a dashed amber resolve arrow lands. Steps between the call and the await run concurrently with the operation, and the bar's length makes that visible.

The extractor tracks futures by the variable that holds them. `t = create_task(f())` ... `await t` produces one bar. A future that is never awaited is an `E` to the resumer lane, marked `unobserved`, because its exceptions are lost.

### 5.2 Fan-out and join

`asyncio.gather`, `TaskGroup`, `Task.WhenAll` and `Promise.all` produce one pending bar per operation and a single join step that receives every resolve arrow. `WhenAny`, `Promise.race` and `asyncio.wait(FIRST_COMPLETED)` draw only the first resolve arrow as solid. The others continue as orphaned bars, flagged unless cancelled.

### 5.3 Suspension windows

A `yield` or `await` step sends an arrow to the resumer lane and the spine is cut with a zigzag. The window is the band between the suspension step and the first step after resumption. The resume arrow is labelled with the resume condition.

| Language | Construct | Resume condition label |
| --- | --- | --- |
| Python | `yield x` | consumer calls `next()` or `send(v)`; `v` is the resume value |
| Python | `await aw` | `aw` completes (event loop) |
| Python | `await asyncio.sleep(t)` | ≥ t s |
| C# | `yield return x` | consumer calls `MoveNext()` |
| C# (Unity) | `yield return null` | next frame, after `Update` |
| C# (Unity) | `WaitForSeconds(t)` / `WaitForSecondsRealtime(t)` | ≥ t s scaled / real time |
| C# (Unity) | `WaitForFixedUpdate` / `WaitForEndOfFrame` | after the physics step / after rendering |
| C# (Unity) | `WaitUntil(p)` / `WaitWhile(p)` | when `p` changes |
| C# (Unity) | nested `IEnumerator` | nested routine completes (drawn as a sub-spine) |
| C# | `await task` | task completes, on the captured context |
| C# | `await task.ConfigureAwait(false)` | task completes, on the thread pool (thread hop) |
| TypeScript | `yield x` | consumer calls `next(v)` |
| TypeScript | `await p` | `p` settles, as a microtask |

A thread hop (`ConfigureAwait(false)`, `run_in_executor`, `Task.Run`) labels the spine segment after it with its execution context. A state-lane access from two contexts is a hazard.

### 5.4 What a window contains

1. **Writes by other actors.** Ghost writes into any lane, from the ghost index (section 13) or a trace. They are drawn hollow when possible and solid when observed.
2. **Held values.** A local defined from a read before the window and used after it. When the source lane has writers inside the window, it is drawn as a red held-value line: a stale-read (TOCTOU) hazard.
3. **Held resources.** A lock, transaction, open file, pooled connection or semaphore whose scope contains the suspension. It is drawn as a bracket spanning the band and flagged, because it is held for the whole resume delay. C# rejects `await` inside `lock`, but semaphores, transactions and `using` scopes are not checked by the compiler.
4. **Owner lifetime.** The object that owns the coroutine may be disabled, destroyed or pooled during the window.

### 5.5 Abandon paths

A window MAY end without resumption. It is drawn as a dotted exit to whatever cleanup the language guarantees:

- **Python generators.** `close()` raises `GeneratorExit` at the yield, so `finally` blocks run.
- **Python asyncio.** Cancelling a task raises `CancelledError` at the await.
- **C# iterators.** `Dispose()` runs pending `finally` blocks.
- **TypeScript generators.** `return()` runs `finally` blocks. Promises cannot be cancelled. Abandonment needs an `AbortSignal`, drawn as a ghost lane.
- **Unity.** When a runner simply stops calling `MoveNext()` (Unity's `StopCoroutine`, or a destroyed `MonoBehaviour`), cleanup is not guaranteed, so the dotted exit ends at the diagram's edge. Verify the behaviour of your engine version before relying on `finally`.

### 5.6 Revalidation

A step after resumption that re-reads a held value's source, or checks its identity (a generation counter, a version stamp, `this == null` in Unity, `is_alive`), gets a green `ok` badge. Held-value lines it dominates turn neutral. A revalidation MUST check the property the window can break. Checking that a slot is occupied does not catch a slot reused with a new generation.

## 6. Concurrency and shared resources

Without a guard, every interval between two dependent accesses to a shared resource is a window, even when the spine never suspends. The ESD moves that window onto the resource's lane as an exposure bar, and the anomaly class is read off the pattern of operations inside it.

### 6.1 Multiplicity

The entry node carries how many instances of the focal function may run at once: `×1` (singleton, single-threaded loop), `×N` (worker pool, consumer group, web handler, replicas) or `?` (unknown). Multiplicity usually comes from outside the function: deployment config, consumer count, thread-pool size, or an annotation (section 12). An exposure bar on a shared lane in a function marked `×N` is a race by construction, whether or not any other writer is found.

### 6.2 Resource guarantees

A resource lane's header states its guarantee: `none`, `advisory lock`, `mutex`, `row lock`, an isolation level (`READ COMMITTED`, `REPEATABLE READ`, `SNAPSHOT`, `SERIALIZABLE`), `optimistic (version)` or `single-writer (owner)`. Lanes that are shared and have guarantee `none` get a red header.

### 6.3 Exposure

For a resource lane r, an exposure is an interval \[v, w\] such that:

1. Step v reads r (or checks it).
2. Step w writes r, or performs an effect, and w's value or the condition that reaches w depends on the value read at v.
3. No guard on r with sufficient strength covers both v and w.
4. Another writer of r exists: a ghost, `×N` multiplicity or `?`.

The bar is drawn on r from v's row to w's row and labelled with its anomaly class.

| Pattern inside the bar | Anomaly | Typical fix |
| --- | --- | --- |
| Read key k, then a dependent write of k | Lost update | Atomic update (`x = x + 1` in SQL), compare-and-swap on a version, `SELECT … FOR UPDATE`, lock |
| Read k, then read k again | Non-repeatable read | Read once, snapshot isolation |
| Range read, then a write that depends on the range | Write skew or phantom | `SERIALIZABLE`, a constraint, a materialised conflict row |
| Several writes that together form one logical value | Torn write (visible intermediate state) | One statement or transaction, write-temp-then-rename for files |
| Check existence, then act on it | TOCTOU | Act and handle the failure (`O_EXCL`, upsert, `INSERT … ON CONFLICT`) |
| Write r1, then write or emit to r2 | Dual write (crosses lanes; drawn as a bar spanning both) | Transactional outbox, idempotent consumers |

### 6.4 Guards

- **Lock or transaction.** A bracket on the lane (lock, `flock`, row lock) or in the gutter (transaction), with acquire and release ticks. Exposure bars fully inside it turn neutral if the guarantee is strong enough for the anomaly class. For example, `READ COMMITTED` does not prevent a lost update from a plain read followed by a write.
- **Optimistic concurrency.** A CAS marker on the write (`WHERE version = v`, ETag, `If-Match`) plus a retry loop back to the read. The bar stays, but turns amber: it is detected, not prevented.
- **Atomic operations.** An atomic tick collapses the bar to zero length.

### 6.5 Ghost actors

Ghost lanes come from three sources. The whole-program effect index lists every other function that writes the same lane and target. Self-concurrency comes from multiplicity above 1. Traces show actual concurrent writers. Each ghost lane is labelled with the actor and its multiplicity, such as `net thread ×1` or `OrderConsumer ×4`. When the same function is its own ghost, the ghost lane is labelled `self ×N`.

### 6.6 Severity

A finding's severity combines the anomaly class, the multiplicity and the evidence. Observed interference is worse than possible interference, and possible is worse than unknown. Findings are listed under the diagram with their code location and suggested fix. Each finding links to the bar it comes from.

## 7. Intermediate representation

The IR is a single JSON document per focal function. It is the contract between extractors (one per language) and the renderer (one for all languages). It is defined below as TypeScript types. A JSON Schema is generated from them with `ts-json-schema-generator`.

```typescript
export type Loc = { file: string; line: number; col?: number };
export type Provenance = "static" | "observed" | "annotated" | "overlay";
export type EffectKind = "R" | "W" | "M" | "E" | "N";

export interface TypeRef {
  display: string;             // minimally qualified, in the source language's syntax: "Task<Receipt>"
  symbol?: string;             // fully qualified id for tooltips and click-through: "Shop.Orders.Receipt"
  kind?: "class" | "struct" | "interface" | "enum" | "union" | "primitive"
       | "function" | "generic_param" | "unknown";
  args?: TypeRef[];            // generic arguments
  nullable?: boolean;
  inferred?: boolean;          // not written in the source: inferred by the checker
}

export interface Param { name: string; type: TypeRef; default?: string; passing?: "ref" | "out" | "in" }
export interface Arg { param?: string; type: TypeRef; expr: string }

export interface EsdDocument {
  version: "0.1";
  focal: { name: string; signature: string; loc: Loc; multiplicity: "1" | "N" | "?";
           params: Param[]; returns: TypeRef; owner?: TypeRef;
           flavor: "sync" | "async" | "generator" | "async_generator" | "coroutine" };
  lanes: Lane[];
  steps: Step[];               // program order; branch arms appear in arm order
  regions: Region[];           // loops, branches, guards, retries
  windows: Window[];           // pending, suspension, exposure
  hazards: Hazard[];
  effectSignature: Record<string, Effect[]>;   // laneId -> aggregated effects
  phases: Phase[];
}

export interface Lane {
  id: string;                  // stable: derived from the receiver symbol, e.g. "self.repo"
  label: string;
  kind: "object" | "state" | "resource" | "queue" | "resumer" | "ghost";
  type?: TypeRef;              // declared type of the field, parameter or local
  runtimeType?: TypeRef;       // concrete type, from DI registration or a trace
  typeProvenance?: Provenance; // of runtimeType
  createdAt?: string;          // step id that creates it (factory, new)
  endedAt?: string;            // step id that disposes it
  guarantee?: string;          // resources: "none" | "row lock" | "SERIALIZABLE" | ...
  shared?: boolean;
  multiplicity?: "1" | "N" | "?";            // ghosts
  provenance: Provenance;
}

export interface Step {
  id: string;
  kind: "entry" | "plain" | "call" | "internal" | "async_call" | "await"
      | "yield" | "resume" | "raise" | "return";
  label: string;
  loc: Loc;
  effects: Effect[];           // direct + transitive (call steps)
  messages: Message[];         // in evaluation order within the step
  callee?: { symbol: string; owned: boolean; expandable: boolean };
  resumeCondition?: string;    // yield/await
  context?: string;            // execution context after a thread hop
  revalidates?: string[];      // lane ids whose held values this step re-checks
  defines?: { name: string; type: TypeRef }[];  // locals defined here, typed (held values, 2nd label line)
  resultType?: TypeRef;        // result of the step's expression when nothing is bound
  uses?: string[];             // locals used here
  reads?: { lane: string; target?: string }[];  // state-lane reads: no badge, but tracked
  phase?: string;
}

export interface Effect { kind: EffectKind | "?"; lane: string; target?: string; provenance: Provenance;
                         resolution?: 0 | 1 | 2 }   // tier that resolved it (section 8.4)

export interface Message {
  kind: "call" | "return" | "create" | "emit" | "read" | "write" | "mutate"
      | "resolve" | "resume" | "ghost_write";
  lane: string;
  label?: string;
  args?: Arg[];                // call and create messages
  valueType?: TypeRef;         // returned, read, resolved (unwrapped), yielded or emitted value
  future?: string;             // links async_call -> resolve
  atomic?: boolean;
  cas?: boolean;
  provenance: Provenance;
  resolution?: 0 | 1 | 2;      // section 8.4
  observedCount?: number;
}

export type Region =
  | { kind: "loop"; id: string; first: string; last: string; over: string; depth: number;
      iterations?: { p50: number; max: number } }
  | { kind: "branch"; id: string; test: string; arms: { label: string; first: string; last: string }[];
      frequencies?: number[] }
  | { kind: "guard"; id: string; first: string; last: string; lane: string;
      guard: "lock" | "transaction" | "semaphore" | "using"; strength?: string }
  | { kind: "retry"; id: string; first: string; last: string };

export type Window =
  | { kind: "pending"; id: string; lane: string; from: string; to?: string /* undefined = never awaited */;
      futureType?: TypeRef; valueType?: TypeRef }
  | { kind: "suspension"; id: string; from: string; to: string; resumer: string;
      abandon?: { to?: string; guaranteed: boolean } }
  | { kind: "exposure"; id: string; lane: string; from: string; to: string;
      anomaly: "lost_update" | "non_repeatable_read" | "write_skew" | "torn_write" | "toctou" | "dual_write";
      guardedBy?: string };

export interface Hazard {
  id: string;
  kind: "held_value" | "exposure" | "held_resource" | "dual_write" | "unobserved_future"
      | "non_idempotent_retry" | "cross_context_state" | "effect_outside_tx";
  severity: "info" | "warning" | "error";
  window?: string;
  from?: string;               // defining step (held values)
  to?: string;                 // using step
  lane?: string;
  message: string;
  fix?: string;
  evidence: Provenance;
}

export interface Phase { id: string; label: string; first: string; last: string; provenance: Provenance }
```

### 7.1 Invariants

A conforming IR MUST satisfy these. The validator checks them before rendering.

1. Step ids are unique, and `steps` is in program order: every region's `first` precedes its `last`.
2. Every message, effect, window and hazard references existing step and lane ids.
3. Regions nest properly: two regions are either disjoint or one contains the other. Guards are the exception, because a lock acquired in one loop iteration and released in the next is legal and is reported as a hazard.
4. Every `async_call` message with a `future` has exactly one pending window. That window's `to`, if present, is an `await` step with a `resolve` message carrying the same `future`.
5. Every `yield` step, and every `await` step that can suspend, starts exactly one suspension window. Its `to` is the next step on that path.
6. A lane with `createdAt` has no messages above that step.
7. A `call` step with `owned: true` has effects equal to the union of the callee document's `effectSignature`, remapped through the receiver.
8. Phases are contiguous and do not overlap.
9. Every parameter, lane, defined local, call argument and value-carrying message has a `TypeRef`. A type the extractor could not determine is `{ "display": "?", "kind": "unknown" }`; it is never omitted.

### 7.2 Overlay

Human intent lives in a sibling file, `<focal>.esd.overlay.json`, and is merged after extraction. It holds phase names and boundaries, collapsed or expanded call steps, hidden lanes, lane renames, step label overrides, and accepted hazards with a justification. Overlay entries reference steps by `loc` plus a label hash rather than by id, so they survive small edits to the code. Entries that no longer match are reported, never silently dropped.

## 8. Extraction from the AST

Extraction is a ten-stage pipeline. Only stages 2–4 and parts of 6 are language-specific. Everything after call classification works on the IR. A syntax tree alone is not enough, because classifying calls and receivers needs symbol and type resolution. Each binding therefore pairs a parser with a semantic model: Roslyn for C#, the TypeScript type checker, and LibCST metadata plus Pyright for Python.

1. **Locate the focal function** by qualified name (`Shop.Orders.Handler.handle`) or by `file:line`.
2. **Parse and bind.** Build the AST and the semantic model for the focal file and everything it references in the workspace.
3. **Build the control-flow graph** of the focal body. Find loops from back edges (the target dominates the source), branches, exception edges and suspension points.
4. **Segment into steps.** Walk statements in program order. Within a statement, walk expressions in evaluation order: receiver, then arguments left to right, then the call itself. Each call, await, yield, effectful assignment, raise and return becomes a step. Runs of consecutive pure statements merge into one `plain` step labelled with the first statement, or with an overlay label.
5. **Resolve and classify calls.** Resolve each call to its declaring symbol, then classify it in this order: annotations in code, rules file (section 12), owned code (the declaration is in the workspace, giving a `call` step whose effects come from the callee), and finally unresolved (an `internal` step with effect `?`).
6. **Map receivers to lanes.** The lane id is the receiver's root symbol: a field (`self.repo` gives lane `repo`), a parameter, a module or static member, or a local that holds the result of a `create` message. Two names are merged into one lane only when the semantic model proves they are the same symbol. Full alias analysis is optional (section 17).
7. **Detect direct effects.** Assignments and in-place mutations whose root is `self`/`this`, a static field, a module global or a captured variable give `M` on the state lane. Rule matches give R, W, E or N.
8. **Assign phases** from, in priority order: overlay, annotations (`@phase("build")`, `[Phase("build")]`, `// esd:phase build`), and trace span names. With none of these, the diagram has no bands.
9. **Run analyses** (section 13): transitive effects, windows, held values, exposures, held resources.
10. **Emit the IR**, merge the overlay, validate the invariants and render.

### 8.1 Construct mapping

| Construct | C# (Roslyn `IOperation`) | Python (`ast`) | TypeScript (`ts.SyntaxKind`) | IR |
| --- | --- | --- | --- | --- |
| Function | `IMethodBodyOperation`, `ILocalFunctionOperation` | `FunctionDef`, `AsyncFunctionDef` | `FunctionDeclaration`, `MethodDeclaration`, `ArrowFunction` | `entry` step |
| Call | `IInvocationOperation` (`TargetMethod`) | `Call` | `CallExpression` (`getResolvedSignature`) | `call` / `internal` / `async_call` step |
| Construction | `IObjectCreationOperation` | `Call` to a class | `NewExpression` | `create` message, new lane |
| Await | `IAwaitOperation` | `Await` | `AwaitExpression` | `await` step + suspension window |
| Yield | `IReturnOperation` with `Kind == YieldReturn` | `Yield`, `YieldFrom` | `YieldExpression` | `yield` step + suspension window |
| Loop | `IForLoopOperation`, `IForEachLoopOperation`, `IWhileLoopOperation` | `For`, `AsyncFor`, `While` | `ForStatement`, `ForOfStatement`, `WhileStatement`, `DoStatement` | `loop` region |
| Branch | `IConditionalOperation`, `ISwitchOperation` | `If`, `Match` | `IfStatement`, `SwitchStatement` | `branch` region |
| Guard | `ILockOperation`, `IUsingOperation` | `With`, `AsyncWith` | `using` declarations, `try`/`finally` release pattern | `guard` region |
| Mutation | `ISimpleAssignmentOperation`, `ICompoundAssignmentOperation` on an `IInstanceReferenceOperation` root | `Assign`, `AugAssign` to an `Attribute`/`Subscript` rooted at `self` | `BinaryExpression` with an assignment operator on a `this` root | `mutate` message, `M` |
| Raise | `IThrowOperation` | `Raise` | `ThrowStatement` | `raise` step |
| Return | `IReturnOperation` | `Return` | `ReturnStatement` | `return` step |

### 8.2 Deferred code

Lambdas, local functions and callbacks are not executed where they are written. They are not part of the spine. When one runs as a continuation (`.then(cb)`, `ContinueWith`, `add_done_callback`), it is normalised to an `await` followed by the callback body inlined after the window. When it is stored or passed elsewhere, it is a separate focal function, linked by reference from the step that creates it.

### 8.3 Types

Types are attached during stages 5–7, from the same semantic model that resolves calls. Each binding fills a `TypeRef` (section 7) for the focal function's parameters and return, every lane, every defined local, every call argument and every value-carrying message.

| What | C# (Roslyn) | Python | TypeScript |
| --- | --- | --- | --- |
| Display string | `ITypeSymbol.ToDisplayString(SymbolDisplayFormat.MinimallyQualifiedFormat)` | The annotation's source text (`ast.unparse`), else Jedi's inferred name | `checker.typeToString(type)` |
| Focal parameters and return | `IMethodSymbol.Parameters[i].Type`, `.ReturnType` | `arg.annotation`, `fn.returns` | `checker.getSignatureFromDeclaration(fn)`, `.getParameters()`, `checker.getReturnTypeOfSignature(sig)` |
| Lane declared type | `IFieldSymbol.Type`, `IPropertySymbol.Type`, `IParameterSymbol.Type` | Class-body or `__init__` annotation (`self.repo: Repo`), else Jedi | `checker.getTypeAtLocation(receiver)` |
| Argument types and parameter names | `IArgumentOperation.Value.Type`, `IArgumentOperation.Parameter.Name` | Jedi `infer` on each argument | `checker.getTypeAtLocation(arg)`, `sig.getParameters()[i].name` |
| Result and bound local | `IInvocationOperation.Type`; `ILocalSymbol.Type` for `var` | Return annotation of the callee; Jedi `Name.execute()` | `checker.getTypeAtLocation(call)` |
| Unwrapping futures | `((INamedTypeSymbol)t).TypeArguments[0]` for `Task<T>` and `ValueTask<T>` | The `T` in `Awaitable[T]` / `Coroutine[Any, Any, T]` | `checker.getTypeArguments(t as ts.TypeReference)[0]` for `Promise<T>` |
| Nullability | `ITypeSymbol.NullableAnnotation` | `Optional[T]`, `T \| None` | Union members `null` / `undefined` |
| Value type | `ITypeSymbol.IsValueType` | (none) | (none) |
| Inferred flag | Declared with `var`, or a lambda parameter without a type | No annotation | No type annotation on the declaration |
| Runtime type | DI registrations found by a rule (`AddScoped<I, T>`); traces | Traces (`type(obj)` in a `sys.monitoring` callback) | Traces |

The Python reference extractor gets types from annotations first and Jedi second:

```python
import ast
import jedi


class Types:
    """TypeRefs for the reference extractor: annotations first, Jedi inference second."""

    def __init__(self, path: str, source: str):
        self.script = jedi.Script(source, path=path)

    def annotation(self, node: ast.expr | None) -> dict | None:
        return None if node is None else {"display": ast.unparse(node)}

    def param(self, arg: ast.arg) -> dict:
        return self.annotation(arg.annotation) or self.at(arg.lineno, arg.col_offset)

    def expr(self, node: ast.expr) -> dict:
        """Type of a name or attribute, inferred at its last character."""
        return self.at(node.end_lineno, node.end_col_offset - 1)

    def result(self, call: ast.Call) -> dict:
        """Type of a call's result: infer the callee, then execute it."""
        names = self.script.infer(call.func.end_lineno, call.func.end_col_offset - 1)
        results = names[0].execute() if names else []
        return self.ref(results[0]) if results else {"display": "?", "kind": "unknown"}

    def at(self, line: int, col: int) -> dict:
        names = self.script.infer(line, col)
        return self.ref(names[0]) if names else {"display": "?", "kind": "unknown"}

    @staticmethod
    def ref(name: jedi.api.classes.Name) -> dict:
        return {"display": name.name, "symbol": name.full_name, "inferred": True}
```

`Extractor` calls `Types.param` for the entry, `Types.expr` for each receiver when it creates a lane, `Types.result` for each call step's bound local, and `Types.expr` for each argument. Jedi columns are 0-based and lines 1-based, which matches `ast`. `col_offset` counts UTF-8 bytes, so lines with non-ASCII characters before the expression need a byte-to-character conversion.

### 8.4 Resolution tiers

A host that cannot require a compiler toolchain (cdec promises an install that needs Python only) resolves receivers and types in tiers. Every tier produces the same IR. Only the precision differs, and every effect records the tier that produced it.

| Tier | Source of types | Covers | Dependency |
| --- | --- | --- | --- |
| 0, syntactic | Names, import maps, receiver heuristics | Any language with a parser | None |
| 1, model-typed | The host's own structural model (attribute types, parameter annotations, return types, bases) used as the type environment | Any language whose parser records declared types: strong for C#, TypeScript and annotated Python | None beyond the structural model |
| 2, compiler-backed | Roslyn, the TypeScript checker, Jedi or Pyright (sections 9–11) | Python, C#, TypeScript | Optional installs |

Tier 1 is what makes the approach practical without a compiler. In a host that already parses classes, attributes and signatures, that structural model is a type environment. `self.repo.save(order)` resolves to `OrderRepo.save` because the class model says `repo: OrderRepo`.

The IR records the tier in `resolution` on each `Effect` and `Message` (section 7). Rules may set a minimum tier (`min_resolution`), below which evidence is reported as unknown rather than as a violation. An unresolved call is always `?` (section 4.2), never pure.

## 9. Python binding

The Python extractor below is the reference implementation of stages 1–7. The C# and TypeScript bindings follow the same structure and differ only in the walker and the semantic model. It uses the standard-library `ast` and resolves receivers by root name. Production use adds a semantic model for imports and attribute types:

- **Imports:** LibCST's `FullyQualifiedNameProvider` resolves names through imports.
- **Attribute types:** Jedi's `Script.infer` or Pyright resolves the declared types of attributes such as `self.repo`.

| Concern | Tooling |
| --- | --- |
| Parsing | `ast` (3.10+ for `match`) or LibCST when source positions and comments matter |
| Names and types | LibCST metadata, Jedi, Pyright |
| CFG and dominators | Built from the statement walk; `staticfi` or a hand-rolled CFG for exception edges |
| Dynamic enrichment | `sys.monitoring` (3.12+), OpenTelemetry auto-instrumentation |

### 9.1 Reference extractor

```python
"""esd_py — reference Python extractor for execution spine diagrams (IR 0.1).

Usage: python esd_py.py orders.py OrderHandler.handle rules.json > handle.esd.json
The rules file is the JSON form of section 12 (YAML parses to the same structure).
"""
from __future__ import annotations

import ast
import fnmatch
import json
import sys
from dataclasses import asdict, dataclass, field

MUTATING = {"append", "extend", "insert", "pop", "remove", "clear",
            "update", "setdefault", "add", "discard", "sort", "reverse"}
DEFERRED = (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
MSG_FOR = {"R": "read", "W": "write", "M": "mutate", "E": "emit", "N": None}


@dataclass
class Msg:
    kind: str
    lane: str
    label: str = ""
    future: str | None = None
    provenance: str = "static"


@dataclass
class Step:
    id: str
    kind: str
    label: str
    loc: dict
    effects: list[dict] = field(default_factory=list)
    messages: list[Msg] = field(default_factory=list)
    callee: dict | None = None
    resumeCondition: str | None = None


class Rules:
    """Glob patterns over call targets -> classification (section 12)."""

    def __init__(self, table: dict[str, dict]):
        self.table = table

    def match(self, target: str) -> dict | None:
        hits = [(p, spec) for p, spec in self.table.items() if fnmatch.fnmatch(target, p)]
        hits.sort(key=lambda h: (h[0].count("*"), -len(h[0])))  # most specific first
        return hits[0][1] if hits else None


def dotted(node: ast.AST) -> str:
    match node:
        case ast.Name(id=name):
            return name
        case ast.Attribute(value=value, attr=attr):
            return f"{dotted(value)}.{attr}"
        case ast.Call(func=func):
            return f"{dotted(func)}()"
        case ast.Subscript(value=value):
            return f"{dotted(value)}[]"
    return "<expr>"


def eval_order(node: ast.AST):
    """Calls, awaits and yields in evaluation order: children before parents,
    receiver before arguments. Deferred code is skipped (section 8.2)."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, DEFERRED):
            yield from eval_order(child)
    if isinstance(node, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom)):
        yield node


def find(tree: ast.Module, qualname: str):
    scope, (*outer, name) = tree.body, qualname.split(".")
    for part in outer:
        scope = next(n.body for n in scope if isinstance(n, ast.ClassDef) and n.name == part)
    return next(n for n in scope
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


class Extractor:
    def __init__(self, path: str, rules: Rules, owned: set[str]):
        self.path, self.rules, self.owned = path, rules, owned
        self.steps: list[Step] = []
        self.regions: list[dict] = []
        self.windows: list[dict] = []
        self.lanes: dict[str, dict] = {"self": {"id": "self", "kind": "state"}}
        self.futures: dict[str, dict] = {}   # local name -> pending window
        self.created: dict[str, str] = {}    # local name -> lane created for it
        self.open_window: dict | None = None
        self.merge_ok = False

    # ---- steps, lanes, regions -------------------------------------------
    def new(self, kind: str, label: str, node: ast.AST) -> Step:
        step = Step(f"s{len(self.steps)}", kind, label, {"file": self.path, "line": node.lineno})
        if self.open_window is not None:                 # first step after a suspension
            self.open_window["to"] = step.id
            step.messages.append(Msg("resume", self.open_window["resumer"], "resume"))
            self.open_window = None
        self.steps.append(step)
        self.merge_ok = False
        return step

    def lane(self, lane_id: str, kind: str = "object") -> str:
        self.lanes.setdefault(lane_id, {"id": lane_id, "kind": kind})
        return lane_id

    def receiver_lane(self, func: ast.AST) -> str | None:
        """self.repo.save -> 'self.repo'; kafka.send -> 'kafka'; created local -> its lane."""
        parts = dotted(func).split(".")
        if len(parts) < 2:
            return None
        if parts[0] == "self":
            return "self" if len(parts) == 2 else f"self.{parts[1]}"
        return self.created.get(parts[0], parts[0])

    def span(self, body: list[ast.stmt]) -> tuple[str, str] | None:
        start, self.merge_ok = len(self.steps), False
        for stmt in body:
            self.stmt(stmt)
        self.merge_ok = False                            # never merge across a region edge
        return (self.steps[start].id, self.steps[-1].id) if len(self.steps) > start else None

    def region(self, kind: str, sp, **extra) -> None:
        if sp:
            self.regions.append({"kind": kind, "id": f"r{len(self.regions)}",
                                 "first": sp[0], "last": sp[1], **extra})

    def effect(self, step: Step, kind: str, lane: str, target: str | None) -> None:
        step.effects.append({"kind": kind, "lane": lane, "target": target, "provenance": "static"})
        if MSG_FOR.get(kind):
            step.messages.append(Msg(MSG_FOR[kind], lane, target or ""))

    def suspend(self, step: Step, resumer: str, condition: str) -> None:
        self.lane(resumer, "resumer")
        step.resumeCondition = condition
        step.messages.append(Msg("emit", resumer, "suspend"))
        self.open_window = {"kind": "suspension", "id": f"w{len(self.windows)}",
                            "from": step.id, "to": None, "resumer": resumer}
        self.windows.append(self.open_window)

    def pure(self, s: ast.stmt) -> None:
        if self.merge_ok:                                 # extend the current pure run
            self.steps[-1].label = self.steps[-1].label.removesuffix(" …") + " …"
        else:
            self.new("plain", ast.unparse(s).splitlines()[0][:60], s)
            self.merge_ok = True

    # ---- entry -------------------------------------------------------------
    def run(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict:
        params = ", ".join(a.arg for a in fn.args.args if a.arg != "self")
        self.new("entry", f"{fn.name}({params})", fn)
        self.span(fn.body)
        return {"version": "0.1",
                "focal": {"name": fn.name, "signature": f"{fn.name}({params})",
                          "loc": {"file": self.path, "line": fn.lineno}, "multiplicity": "?"},
                "lanes": list(self.lanes.values()),
                "steps": [asdict(s) for s in self.steps],
                "regions": self.regions, "windows": self.windows,
                "hazards": [], "effectSignature": {}, "phases": []}

    # ---- statements ----------------------------------------------------------
    def stmt(self, s: ast.stmt) -> None:
        match s:
            case ast.For() | ast.AsyncFor():
                self.exprs(s.iter)
                self.region("loop", self.span(s.body), over=ast.unparse(s.iter), depth=0)
            case ast.While():
                self.exprs(s.test)
                self.region("loop", self.span(s.body), over=ast.unparse(s.test), depth=0)
            case ast.If():
                self.exprs(s.test)
                arms = [{"label": label, "first": sp[0], "last": sp[1]}
                        for label, body in (("then", s.body), ("else", s.orelse))
                        if (sp := self.span(body))]
                if arms:
                    self.regions.append({"kind": "branch", "id": f"r{len(self.regions)}",
                                         "test": ast.unparse(s.test), "arms": arms})
            case ast.With() | ast.AsyncWith():
                for item in s.items:
                    self.exprs(item.context_expr)
                ctx = s.items[0].context_expr
                lane = self.receiver_lane(ctx.func if isinstance(ctx, ast.Call) else ctx)
                self.region("guard", self.span(s.body), guard="using", lane=lane or "?")
            case ast.Try():
                for body in (s.body, *(h.body for h in s.handlers), s.orelse, s.finalbody):
                    self.span(body)
            case ast.Raise():
                if s.exc:
                    self.exprs(s.exc)
                self.new("raise", ast.unparse(s), s)
            case ast.Return():
                if s.value:
                    self.exprs(s.value)
                self.new("return", ast.unparse(s), s)
            case ast.Assign() | ast.AugAssign() | ast.AnnAssign():
                first_new = len(self.steps)
                targets = s.targets if isinstance(s, ast.Assign) else [s.target]
                bind = targets[0].id if isinstance(targets[0], ast.Name) else None
                had = self.exprs(s.value, bind) if s.value is not None else False
                mutated = [self.mutation(t, s, first_new) for t in targets]
                if not had and not any(mutated):
                    self.pure(s)
            case _:                                       # Expr and the rest; Match omitted
                if not self.exprs(s):
                    self.pure(s)

    def mutation(self, target: ast.AST, s: ast.stmt, first_new: int) -> bool:
        root = target
        while isinstance(root, (ast.Attribute, ast.Subscript)):
            root = root.value
        if not (isinstance(root, ast.Name) and root.id == "self" and root is not target):
            return False
        reuse = len(self.steps) > first_new and self.open_window is None
        step = self.steps[-1] if reuse else self.new("plain", ast.unparse(s), s)
        self.effect(step, "M", "self", dotted(target).removeprefix("self."))
        return True

    # ---- expressions -----------------------------------------------------------
    def exprs(self, node: ast.AST, bind: str | None = None) -> bool:
        events = list(eval_order(node))
        outer = events[-1] if events else None            # bind applies to the outermost event
        awaited = {id(e.value) for e in events if isinstance(e, ast.Await)}
        wrapped = {id(arg) for e in events if isinstance(e, ast.Call)
                   and (r := self.rules.match(dotted(e.func))) and r.get("async")
                   for arg in e.args if isinstance(arg, ast.Call)}
        for ev in events:
            b = bind if ev is outer else None
            if isinstance(ev, ast.Call) and (id(ev) in awaited or id(ev) in wrapped):
                continue                                  # folded into its await or async wrapper
            match ev:
                case ast.Await(value=ast.Call() as call):
                    step = self.call(call, b, kind="await")
                    self.suspend(step, "event loop", f"{step.label} completes")
                case ast.Await(value=ast.Name(id=name)) if name in self.futures:
                    step = self.new("await", f"await {name}", ev)
                    window = self.futures.pop(name)
                    window["to"] = step.id
                    step.messages.append(Msg("resolve", window["lane"], name, window["id"]))
                    self.suspend(step, "event loop", f"{name} completes")
                case ast.Await():
                    step = self.new("await", ast.unparse(ev), ev)
                    self.suspend(step, "event loop", "awaitable completes")
                case ast.Yield() | ast.YieldFrom():
                    step = self.new("yield", ast.unparse(ev), ev)
                    self.suspend(step, "consumer", "next() / send()")
                case ast.Call():
                    payload = next((a for a in ev.args if id(a) in wrapped), None)
                    self.call(ev, b, payload=payload)
        return bool(events)

    def call(self, call: ast.Call, bind: str | None, kind: str | None = None,
             payload: ast.Call | None = None) -> Step:
        target = dotted(call.func)
        method = target.rsplit(".", 1)[-1]
        lane = self.receiver_lane(call.func)
        rule = self.rules.match(target)

        if rule is None and lane and lane.startswith("self") and method in MUTATING:
            step = self.new(kind or "plain", f"{target}()", call)     # self.items.append(x)
            self.effect(step, "M", "self", target.removeprefix("self.").rsplit(".", 1)[0])
            return step

        if rule is None:
            owned = method in self.owned and lane in (None, "self")
            step = self.new(kind or ("call" if owned else "internal"), f"{method}()", call)
            if owned:
                step.callee = {"symbol": method, "owned": True, "expandable": True}
            else:
                self.effect(step, "?", self.lane(lane) if lane else "?", None)
            return step

        if payload is not None:                            # create_task(self.gateway.charge(x))
            inner = self.rules.match(dotted(payload.func)) or {}
            inner_method = dotted(payload.func).rsplit(".", 1)[-1]
            lane_id = self.lane(inner.get("lane", self.receiver_lane(payload.func) or "?"),
                                inner.get("lane_kind", "object"))
            step = self.new("async_call", f"{method}({inner_method})", call)
            window = {"kind": "pending", "id": f"w{len(self.windows)}",
                      "lane": lane_id, "from": step.id, "to": None}
            self.windows.append(window)
            step.messages.append(Msg("call", lane_id, inner_method, window["id"]))
            for eff in inner.get("effects", []):
                step.effects.append({"kind": eff, "lane": lane_id, "target": inner.get("target"),
                                     "provenance": "static"})
            if bind:
                self.futures[bind] = window
            return step

        lane_id = self.lane(rule.get("lane", lane or target), rule.get("lane_kind", "object"))
        step = self.new(kind or rule.get("step", "call"), f"{method}()", call)
        if not rule.get("effects"):
            step.messages.append(Msg("call", lane_id, method))
        for eff in rule.get("effects", []):
            self.effect(step, eff, lane_id, rule.get("target"))
        if rule.get("creates") and bind:
            self.lane(bind)
            self.lanes[bind]["createdAt"] = step.id
            self.created[bind] = bind
            step.messages.append(Msg("create", bind, "new"))
        return step


def main() -> None:
    path, qualname, rules_path = sys.argv[1:4]
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    owned = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    with open(rules_path, encoding="utf-8") as f:
        rules = Rules(json.load(f))
    ir = Extractor(path, rules, owned).run(find(tree, qualname))
    json.dump(ir, sys.stdout, indent=2, default=str)


if __name__ == "__main__":
    main()
```

### 9.2 Example

```python
class OrderHandler:
    async def handle(self, cmd: PlaceOrder) -> Receipt:
        order = self.factory.create(cmd)
        for line in order.lines:
            line.price = self.pricing.price(line)
        charge = asyncio.create_task(self.gateway.charge(order.total))
        await self.inventory.reserve(order.lines)
        receipt = await charge
        async with self.db.transaction():
            await self.db.save(order)
        await self.bus.publish(OrderPlaced(order.id))
        self.processed += 1
        return receipt
```

With rules that mark `self.factory.create` as `creates`, `asyncio.create_task` as `async`, `self.gateway.charge`, `self.inventory.reserve` and `self.db.save` as `W` on resource lanes, and `self.bus.publish` as `E` on a queue lane, the extractor produces:

| Step | Kind | Label | Messages and effects | Windows and regions |
| --- | --- | --- | --- | --- |
| s0 | entry | `handle(cmd)` |  |  |
| s1 | call | `create()` | create → `order` |  |
| s2 | call | `price()` | call → `pricing` | loop r0 over `order.lines` |
| s3 | async\_call | `create_task(charge)` | call → `gateway`; W | pending w0 on `gateway` opens |
| s4 | await | `reserve()` | write → `inventory`; suspend | suspension w1 opens |
| s5 | await | `await charge` | resume; resolve w0; suspend | w1 closes, w0 closes, w2 opens |
| s6 | internal | `transaction()` | resume; `?` on `self.db` | w2 closes |
| s7 | await | `save()` | write → `db`; suspend | guard r1 over s7, suspension w3 |
| s8 | await | `publish()` | resume; emit → `bus`; suspend | w3 closes, w4 opens |
| s9 | plain | `self.processed += 1` | resume; mutate `self.processed` | w4 closes |
| s10 | return | `return receipt` |  |  |

The analyses then report three findings. The transaction guard r1 contains suspension w3, a held resource and a warning. `publish` (s8) runs after the transaction closes, a dual write. `self.processed += 1` is a read-modify-write on the state lane after a suspension, which is a hazard if the handler is `×N` on one event loop.

Two details are specific to Python and handled above. Calling an `async def` creates a coroutine without running it, so a call passed to `create_task` is folded into the `async_call` step instead of producing its own. And because every `await` is a suspension point, the steps after `s4` each start with a `resume` message.

### 9.3 Python specifics

- **Generators.** `yield` in a `def` makes a generator whose resumer is the consumer. `send(v)` values label the resume arrow. `yield from` / `await` on a sub-generator expands into a nested spine.
- **Async generators.** `yield` inside `async def`: the resumer is the `async for` consumer, and every inner `await` is a further window.
- **Task groups.** `async with asyncio.TaskGroup() as tg:` creates one pending bar per `tg.create_task`, all joined at the end of the `with` block. `asyncio.gather` joins at its await.
- **Thread hops.** `loop.run_in_executor` and `asyncio.to_thread` mark the callee's work as running on another context.
- **Context managers.** `threading.Lock`, `asyncio.Lock`, `Session.begin()` and `open()` are classified by the rules file as `lock`, `transaction` or a resource handle. The `with` block becomes the guard region.
- **Globals.** Statements declared `global` or `nonlocal` mutate the module or closure state lane. The reference extractor handles only `self`. Extending `mutation()` to names listed in `global` and `nonlocal` statements is straightforward.

## 10. C# binding

The C# extractor walks Roslyn's `IOperation` tree rather than the raw syntax tree. `IOperation` gives resolved symbols for every call (`TargetMethod`), receiver and assignment target, and represents iterators and async methods at source level rather than as the compiler-generated state machine. The walker mirrors the Python reference. `EsdBuilder` and `Rules` have the same responsibilities as `Extractor` and `Rules` in section 9.1, so only the language-specific part is shown.

| Concern | Tooling |
| --- | --- |
| Loading | `Microsoft.Build.Locator` + `MSBuildWorkspace`; for Unity, the `.csproj` files Unity generates (External Tools → Generate .csproj files) |
| Semantic model | `Compilation.GetSemanticModel`, `SemanticModel.GetOperation` |
| Walking | `OperationWalker` (post-order by calling `base` first) |
| CFG | `ControlFlowGraph.Create(IMethodBodyOperation)` for exception edges and reachability |
| Dynamic enrichment | `ActivitySource` + OpenTelemetry .NET, EF Core interceptors, a logging wrapper around Unity's coroutine runner |

### 10.1 Loading and entry point

```csharp
MSBuildLocator.RegisterDefaults();
using var workspace = MSBuildWorkspace.Create();
var project = await workspace.OpenProjectAsync("Game/Assembly-CSharp.csproj");
var compilation = (await project.GetCompilationAsync())!;
var focal = compilation.GetTypeByMetadataName("Game.EntityViewer")!
    .GetMembers("HitFlash").OfType<IMethodSymbol>().Single();
var ir = SpineWalker.Extract(compilation, focal, Rules.Load("esd.rules.yaml"));
```

### 10.2 Walker

```csharp
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Operations;

public sealed class SpineWalker : OperationWalker
{
    private readonly EsdBuilder _b;
    private readonly Rules _rules;
    private readonly IAssemblySymbol _owned;
    private readonly bool _unity;

    private SpineWalker(EsdBuilder b, Rules rules, Compilation c, IMethodSymbol focal)
    {
        (_b, _rules, _owned) = (b, rules, c.Assembly);
        _unity = DerivesFrom(focal.ContainingType, "UnityEngine.MonoBehaviour");
    }

    public static EsdDocument Extract(Compilation c, IMethodSymbol focal, Rules rules)
    {
        var syntax = (MethodDeclarationSyntax)focal.DeclaringSyntaxReferences[0].GetSyntax();
        var body = (IMethodBodyOperation)c.GetSemanticModel(syntax.SyntaxTree).GetOperation(syntax)!;
        var b = new EsdBuilder(focal, syntax.GetLocation());
        new SpineWalker(b, rules, c, focal).Visit(body);
        return b.Build();
    }

    // ---- calls ---------------------------------------------------------------
    public override void VisitInvocation(IInvocationOperation op)
    {
        base.VisitInvocation(op);              // receiver and arguments first: evaluation order
        if (IsAwaited(op)) return;             // VisitAwait owns it
        Call(op, kind: null);
    }

    private Step Call(IInvocationOperation op, string? kind)
    {
        var m = op.TargetMethod;
        var target = $"{m.ContainingType.ToDisplayString()}.{m.Name}";
        var lane = LaneOf(op.Instance) ?? m.ContainingType.Name;
        if (_rules.Match(target) is { } rule)
            return _b.RuleCall(op.Syntax, rule, lane, kind, bind: BoundLocal(op));
        if (SymbolEqualityComparer.Default.Equals(m.ContainingAssembly, _owned))
            return _b.OwnedCall(op.Syntax, m, kind);
        bool task = m.ReturnType.Name is "Task" or "ValueTask";
        return _b.Unknown(op.Syntax, lane, kind ?? (task ? "async_call" : "internal"), BoundLocal(op));
    }

    // ---- await -----------------------------------------------------------------
    public override void VisitAwait(IAwaitOperation op)
    {
        base.VisitAwait(op);
        var awaited = Unwrap(op.Operation, out bool hop);
        var step = awaited switch
        {
            IInvocationOperation call => Call(call, kind: "await"),
            ILocalReferenceOperation t => _b.Resolve(op.Syntax, t.Local),  // var t = F(); ... await t;
            _ => _b.Step("await", op.Syntax),
        };
        _b.Suspend(step, hop ? "thread pool" : "captured context",
                   hop ? "completes, resumes on the thread pool" : "completes");
        if (hop) _b.SetContext("thread pool");
    }

    private static IOperation Unwrap(IOperation awaited, out bool hop)
    {
        hop = false;
        if (awaited is IInvocationOperation { TargetMethod.Name: "ConfigureAwait" } cfg)
        {
            hop = cfg.Arguments[0].Value.ConstantValue is { HasValue: true, Value: false };
            return cfg.Instance!;
        }
        return awaited;
    }

    private static bool IsAwaited(IOperation op) =>
        op.Parent is IAwaitOperation ||
        op.Parent is IInvocationOperation { TargetMethod.Name: "ConfigureAwait", Parent: IAwaitOperation } ||
        op is IInvocationOperation { TargetMethod.Name: "ConfigureAwait", Parent: IAwaitOperation };

    // ---- iterators and coroutines ----------------------------------------------
    public override void VisitReturn(IReturnOperation op)
    {
        base.VisitReturn(op);
        switch (op.Kind)
        {
            case OperationKind.YieldReturn:
                var (resumer, condition) = _unity ? UnityResume(op.ReturnedValue) : ("consumer", "MoveNext()");
                _b.Suspend(_b.Step("yield", op.Syntax), resumer, condition);
                break;
            case OperationKind.YieldBreak:
            case OperationKind.Return:
                _b.Step("return", op.Syntax);
                break;
        }
    }

    private static (string, string) UnityResume(IOperation? value) =>
        (value is IConversionOperation c ? c.Operand : value) switch
        {
            null or ILiteralOperation { ConstantValue.Value: null } => ("unity runner", "next frame, after Update"),
            IObjectCreationOperation { Type.Name: "WaitForSeconds" } w => ("unity runner", $"≥ {w.Arguments[0].Syntax} s scaled"),
            IObjectCreationOperation { Type.Name: "WaitForSecondsRealtime" } w => ("unity runner", $"≥ {w.Arguments[0].Syntax} s real"),
            IObjectCreationOperation { Type.Name: "WaitForFixedUpdate" } => ("unity runner", "after the physics step"),
            IObjectCreationOperation { Type.Name: "WaitForEndOfFrame" } => ("unity runner", "after rendering"),
            IObjectCreationOperation { Type.Name: "WaitUntil" or "WaitWhile" } w => ("unity runner", $"when {w.Arguments[0].Syntax}"),
            IInvocationOperation { Type.Name: "IEnumerator" } n => ("unity runner", $"{n.TargetMethod.Name} completes"),
            _ => ("unity runner", "custom yield instruction"),
        };

    // ---- control flow: visit children explicitly to get region boundaries right ----
    public override void VisitForEachLoop(IForEachLoopOperation op)
    {
        Visit(op.Collection);                                  // evaluated once, before the loop
        int start = _b.Count;
        Visit(op.Body);
        _b.Region("loop", start, over: op.Collection.Syntax.ToString());
    }

    public override void VisitForLoop(IForLoopOperation op)
    {
        foreach (var before in op.Before) Visit(before);
        int start = _b.Count;
        Visit(op.Condition);
        Visit(op.Body);
        foreach (var after in op.AtLoopBottom) Visit(after);
        _b.Region("loop", start, over: op.Condition?.Syntax.ToString() ?? "∞");
    }

    public override void VisitWhileLoop(IWhileLoopOperation op)
    {
        int start = _b.Count;
        Visit(op.Condition);
        Visit(op.Body);
        _b.Region("loop", start, over: op.Condition?.Syntax.ToString() ?? "∞");
    }

    public override void VisitConditional(IConditionalOperation op)
    {
        Visit(op.Condition);
        var then = Arm(op.WhenTrue);
        var @else = op.WhenFalse is null ? null : Arm(op.WhenFalse);
        _b.Branch(op.Condition.Syntax.ToString(), ("then", then), ("else", @else));
    }

    private (int First, int Last)? Arm(IOperation arm)
    {
        int start = _b.Count;
        Visit(arm);
        return _b.Count > start ? (start, _b.Count - 1) : null;
    }

    public override void VisitLock(ILockOperation op)
    {
        Visit(op.LockedValue);
        int start = _b.Count;
        Visit(op.Body);
        _b.Region("guard", start, guard: "lock", lane: LaneOf(op.LockedValue) ?? "lock");
    }

    public override void VisitUsing(IUsingOperation op)
    {
        Visit(op.Resources);
        int start = _b.Count;
        Visit(op.Body);
        _b.Region("guard", start, guard: "using", lane: LaneOf(op.Resources) ?? "?");
    }

    public override void VisitThrow(IThrowOperation op)
    {
        base.VisitThrow(op);
        _b.Step("raise", op.Syntax);
    }

    // ---- mutations of the state lane --------------------------------------------
    public override void VisitSimpleAssignment(ISimpleAssignmentOperation op)
    { base.VisitSimpleAssignment(op); Mutation(op.Target, op.Syntax); }

    public override void VisitCompoundAssignment(ICompoundAssignmentOperation op)
    { base.VisitCompoundAssignment(op); Mutation(op.Target, op.Syntax); }

    public override void VisitIncrementOrDecrement(IIncrementOrDecrementOperation op)
    { base.VisitIncrementOrDecrement(op); Mutation(op.Target, op.Syntax); }

    private void Mutation(IOperation target, SyntaxNode syntax)
    {
        if (StateRoot(target) is ({ } lane, var path)) _b.Mutate(syntax, lane, path);
    }

    // this.a.b[i] -> ("self", "a.b[]"); Foo.s -> ("static", "Foo.s"); locals -> null
    private static (string Lane, string Path)? StateRoot(IOperation target)
    {
        var path = new Stack<string>();
        for (var t = target; ;)
        {
            switch (t)
            {
                case IMemberReferenceOperation { Member.IsStatic: true } s:
                    path.Push($"{s.Member.ContainingType.Name}.{s.Member.Name}");
                    return ("static", string.Join(".", path));
                case IMemberReferenceOperation m:
                    path.Push(m.Member.Name);
                    t = m.Instance!;
                    break;
                case IArrayElementReferenceOperation a:
                    path.Push("[]");
                    t = a.ArrayReference;
                    break;
                case IInstanceReferenceOperation:
                    return ("self", string.Join(".", path));
                default:
                    return null;
            }
        }
    }

    private static string? LaneOf(IOperation? receiver) => receiver switch
    {
        IInstanceReferenceOperation => "self",
        IMemberReferenceOperation { Instance: IInstanceReferenceOperation } m => $"self.{m.Member.Name}",
        IMemberReferenceOperation { Member.IsStatic: true } s => s.Member.ContainingType.Name,
        IParameterReferenceOperation p => p.Parameter.Name,
        ILocalReferenceOperation l => l.Local.Name,
        _ => null,
    };

    private static ILocalSymbol? BoundLocal(IOperation op) => op.Parent switch
    {
        IVariableInitializerOperation { Parent: IVariableDeclaratorOperation d } => d.Symbol,
        ISimpleAssignmentOperation { Target: ILocalReferenceOperation l } => l.Local,
        _ => null,
    };

    private static bool DerivesFrom(INamedTypeSymbol? type, string name)
    {
        for (var t = type; t is not null; t = t.BaseType)
            if (t.ToDisplayString() == name) return true;
        return false;
    }
}
```

### 10.3 Example: a Unity coroutine

```csharp
public sealed class EntityViewer : MonoBehaviour
{
    [SerializeField] private Renderer _renderer;
    private EntityId _id;
    private static readonly int FlashId = Shader.PropertyToID("_Flash");

    public IEnumerator HitFlash()
    {
        if (!SceneManager.Instance.TryGetEntity(_id, out Entity e)) yield break;
        _renderer.material.SetFloat(FlashId, 1f);
        yield return new WaitForSeconds(0.1f);
        _renderer.material.SetFloat(FlashId, e.IsInvulnerable ? 0.5f : 0f);
    }
}
```

With rules that mark `SceneManager.TryGetEntity` as `R` on lane `entities` and `UnityEngine.Material.SetFloat` as `M` on lane `material`:

| Step | Kind | Label | Messages and effects | Windows, regions, hazards |
| --- | --- | --- | --- | --- |
| s0 | entry | `HitFlash()` |  | multiplicity `×N` (one per viewer) |
| s1 | call | `TryGetEntity()` | read ← `entities[_id]`; defines `e` | branch r0 |
| s2 | return | `yield break` |  | arm `then` of r0 |
| s3 | call | `SetFloat()` | mutate → `material` |  |
| s4 | yield | `WaitForSeconds(0.1f)` | emit → `unity runner` | suspension w0, resume `≥ 0.1f s scaled`, abandon not guaranteed |
| s5 | call | `SetFloat()` | resume; mutate → `material`; uses `e` | held-value hazard s1 → s5 across w0 |

The hazard is an error because the effect index (section 13.1) finds `SceneManager.AdvanceFrame` writing `entities` from a ghost lane. The fix is a second `TryGetEntity(_id, out e)` after the yield. Because `EntityId` carries a generation, that re-read is a valid revalidation (section 5.6) and the held-value line turns neutral.

### 10.4 C# specifics

- **`await foreach`** over `IAsyncEnumerable<T>`: each iteration suspends at `MoveNextAsync`, so the loop region contains a suspension window per iteration, drawn once with `×N`.
- **`lock`.** The compiler rejects `await` inside `lock`. `SemaphoreSlim.WaitAsync` / `Release` pairs are matched by the rules file (`acquire`/`release`) and produce a guard region. A suspension inside it is a held-resource hazard.
- **`using var` declarations** (`IUsingDeclarationOperation`) guard until the end of the enclosing block.
- **Atomic operations.** `Interlocked.*`, `ConcurrentDictionary.AddOrUpdate` / `GetOrAdd` and `Volatile.Write` are atomic ticks.
- **Events.** `Handler?.Invoke(...)` is an `E` to a lane named after the event, whose subscribers are found in the effect index.
- **Structs.** Writing a field of an array element (`_entities[i].Position = p`) mutates the array in place, so it is `M` on `self._entities[]`. Writing to a struct copied into a local mutates nothing the diagram cares about.
- **Unity yield instruction types** (`WaitForSeconds` and the rest) are excluded from `create` messages by a rule, so yielding them does not create lanes.

## 11. TypeScript binding

The TypeScript extractor uses the compiler API: `ts.createProgram` for the AST and `TypeChecker` for symbols and types. Promise-typed calls are recognised from the checker's types, so an unawaited call that returns a promise becomes an `async_call` with a pending window even when no rule mentions it. The builder is shared with the other bindings, as in section 10.

| Concern | Tooling |
| --- | --- |
| Loading | `ts.getParsedCommandLineOfConfigFile` + `ts.createProgram` |
| Semantic model | `program.getTypeChecker()`: `getResolvedSignature`, `getTypeAtLocation`, `getSymbolAtLocation` |
| Ownership | A declaration is owned when `!program.isSourceFileFromExternalLibrary(sf) && !sf.isDeclarationFile` |
| Dynamic enrichment | OpenTelemetry JS, `AsyncLocalStorage`, `diagnostics_channel` |

### 11.1 Extractor

```typescript
// esd-ts — TypeScript extractor core (IR 0.1). Mirrors the Python reference (section 9.1).
import ts from "typescript";
import { EsdBuilder, Rules, Step } from "./esd-core";

export function load(tsconfig: string): ts.Program {
  const host = { ...ts.sys, onUnRecoverableConfigFileDiagnostic: (d: ts.Diagnostic) => {
    throw new Error(ts.flattenDiagnosticMessageText(d.messageText, "\n"));
  } };
  const config = ts.getParsedCommandLineOfConfigFile(tsconfig, {}, host)!;
  return ts.createProgram(config.fileNames, config.options);
}

export function extract(program: ts.Program, file: string, qualname: string, rules: Rules) {
  const checker = program.getTypeChecker();
  const source = program.getSourceFile(file)!;
  const focal = findFunction(source, qualname);
  const b = new EsdBuilder(qualname, loc(focal));

  const visit = (node: ts.Node): void => {
    if (node !== focal && (ts.isFunctionLike(node) || ts.isClassLike(node))) return; // deferred (8.2)

    // ---- control flow -----------------------------------------------------
    if (ts.isForOfStatement(node) || ts.isForInStatement(node)) {
      visit(node.expression);                                   // evaluated once
      const start = b.count;
      visit(node.statement);
      const awaitEach = ts.isForOfStatement(node) && !!node.awaitModifier;
      b.region("loop", start, { over: node.expression.getText(), suspendsEachIteration: awaitEach });
      return;
    }
    if (ts.isForStatement(node)) {
      if (node.initializer) visit(node.initializer);
      const start = b.count;
      if (node.condition) visit(node.condition);
      visit(node.statement);
      if (node.incrementor) visit(node.incrementor);
      b.region("loop", start, { over: node.condition?.getText() ?? "∞" });
      return;
    }
    if (ts.isWhileStatement(node) || ts.isDoStatement(node)) {
      const start = b.count;
      visit(node.expression);
      visit(node.statement);
      b.region("loop", start, { over: node.expression.getText() });
      return;
    }
    if (ts.isIfStatement(node)) {
      visit(node.expression);
      const then = arm(node.thenStatement);
      const otherwise = node.elseStatement ? arm(node.elseStatement) : undefined;
      b.branch(node.expression.getText(), [["then", then], ["else", otherwise]]);
      return;
    }
    if (ts.isThrowStatement(node)) {
      visit(node.expression);
      b.step("raise", loc(node), node.getText());
      return;
    }
    if (ts.isReturnStatement(node)) {
      if (node.expression) visit(node.expression);
      b.step("return", loc(node), node.getText());
      return;
    }

    // ---- suspension points ----------------------------------------------------
    if (ts.isAwaitExpression(node)) {
      const inner = ts.skipOuterExpressions(node.expression);
      let step: Step;
      if (ts.isCallExpression(inner)) {
        const opened = b.openPendingCount;
        ts.forEachChild(inner, visit);                          // receiver, arguments
        step = call(inner, "await");
        if (rules.match(target(inner))?.join) b.resolvePendingSince(opened, step); // Promise.all
      } else if (ts.isIdentifier(inner) && b.hasFuture(inner.text)) {
        step = b.resolve(loc(node), inner.text);               // const p = f(); ... await p
      } else {
        visit(inner);
        step = b.step("await", loc(node), node.getText());
      }
      b.suspend(step, "event loop", "settles (microtask)");
      return;
    }
    if (ts.isYieldExpression(node)) {
      if (node.expression) visit(node.expression);
      const step = b.step("yield", loc(node), node.getText());
      if (node.asteriskToken) b.suspend(step, "delegate", "delegated generator completes");
      else b.suspend(step, "consumer", "next(v)");
      return;
    }

    // ---- mutations ----------------------------------------------------------------
    if (ts.isBinaryExpression(node) && isAssignment(node.operatorToken.kind)) {
      visit(node.right);
      const root = stateRoot(node.left);
      if (root) b.mutate(loc(node), root.lane, root.path);
      return;
    }
    if ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) &&
        (node.operator === ts.SyntaxKind.PlusPlusToken || node.operator === ts.SyntaxKind.MinusMinusToken)) {
      const root = stateRoot(node.operand);
      if (root) b.mutate(loc(node), root.lane, root.path);
      return;
    }

    // ---- statements: merge pure runs ---------------------------------------------------
    if (ts.isExpressionStatement(node) || ts.isVariableStatement(node)) {
      const before = b.count;
      ts.forEachChild(node, visit);
      if (b.count === before) b.pure(loc(node), node.getText().split("\n")[0]);
      return;
    }

    // ---- calls and constructions: children first (evaluation order) --------------------
    ts.forEachChild(node, visit);
    if (ts.isCallExpression(node)) call(node);
    else if (ts.isNewExpression(node)) b.construct(loc(node), node.expression.getText(), rules, boundName(node));
  };

  const arm = (s: ts.Statement): [number, number] | undefined => {
    const start = b.count;
    visit(s);
    return b.count > start ? [start, b.count - 1] : undefined;
  };

  // "Pool.query" for methods on typed receivers, the fully qualified symbol otherwise
  const target = (node: ts.CallExpression): string => {
    if (ts.isPropertyAccessExpression(node.expression)) {
      const receiver = checker.getTypeAtLocation(node.expression.expression);
      const typeName = receiver.getSymbol()?.getName() ?? checker.typeToString(receiver);
      return `${typeName}.${node.expression.name.text}`;
    }
    const symbol = checker.getSymbolAtLocation(node.expression);
    return symbol ? checker.getFullyQualifiedName(symbol) : node.expression.getText();
  };

  const call = (node: ts.CallExpression, kind?: string): Step => {
    const t = target(node);
    const lane = laneOf(node.expression);
    const rule = rules.match(t);
    if (rule) return b.ruleCall(loc(node), rule, lane, kind, boundName(node), node.arguments);
    const decl = checker.getResolvedSignature(node)?.getDeclaration();
    const sf = decl?.getSourceFile();
    if (sf && !sf.isDeclarationFile && !program.isSourceFileFromExternalLibrary(sf)) {
      return b.ownedCall(loc(node), t, kind);
    }
    const promise = isPromise(checker.getTypeAtLocation(node));
    return b.unknown(loc(node), lane, kind ?? (promise ? "async_call" : "internal"), boundName(node));
  };

  // this.a.b -> self · a top-level `let` -> module · an outer local -> closure · param.x -> param
  const stateRoot = (target: ts.Expression): { lane: string; path: string } | undefined => {
    const path: string[] = [];
    let t: ts.Expression = target;
    while (ts.isPropertyAccessExpression(t) || ts.isElementAccessExpression(t)) {
      path.unshift(ts.isPropertyAccessExpression(t) ? t.name.text : "[]");
      t = t.expression;
    }
    if (t.kind === ts.SyntaxKind.ThisKeyword && path.length) return { lane: "self", path: path.join(".") };
    if (!ts.isIdentifier(t)) return undefined;
    const decl = checker.getSymbolAtLocation(t)?.valueDeclaration;
    if (!decl) return undefined;
    if (ts.isParameter(decl) && decl.parent === focal) {
      return path.length ? { lane: t.text, path: path.join(".") } : undefined;
    }
    if (isInside(decl, focal)) return undefined;              // a local of the focal function
    const lane = decl.getSourceFile() === source && isTopLevel(decl) ? "module" : "closure";
    return { lane, path: [t.text, ...path].join(".") };
  };

  const laneOf = (callee: ts.Expression): string | undefined => {
    if (!ts.isPropertyAccessExpression(callee)) return undefined;
    const r = callee.expression;
    if (r.kind === ts.SyntaxKind.ThisKeyword) return "self";
    if (ts.isPropertyAccessExpression(r) && r.expression.kind === ts.SyntaxKind.ThisKeyword) return `self.${r.name.text}`;
    if (ts.isIdentifier(r)) return b.createdLane(r.text) ?? r.text;
    return undefined;
  };

  const isPromise = (type: ts.Type): boolean =>
    type.isUnion() ? type.types.some(isPromise) : ["Promise", "PromiseLike"].includes(type.getSymbol()?.getName() ?? "");

  b.entry(focal);
  if (focal.body) visit(focal.body);
  return b.build();
}

const loc = (n: ts.Node) => {
  const sf = n.getSourceFile();
  const { line, character } = sf.getLineAndCharacterOfPosition(n.getStart());
  return { file: sf.fileName, line: line + 1, col: character + 1 };
};

const isAssignment = (k: ts.SyntaxKind) =>
  k >= ts.SyntaxKind.FirstAssignment && k <= ts.SyntaxKind.LastAssignment;

const isInside = (n: ts.Node, container: ts.Node) => n.pos >= container.pos && n.end <= container.end &&
  n.getSourceFile() === container.getSourceFile();

const isTopLevel = (decl: ts.Node) => {
  let p = decl.parent;
  while (p && !ts.isSourceFile(p)) {
    if (ts.isFunctionLike(p) || ts.isClassLike(p) || ts.isBlock(p)) return false;
    p = p.parent;
  }
  return true;
};

const boundName = (n: ts.Node): string | undefined => {
  const p = ts.walkUpParenthesizedExpressions(n.parent);
  if (ts.isVariableDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
  if (ts.isBinaryExpression(p) && p.operatorToken.kind === ts.SyntaxKind.EqualsToken && ts.isIdentifier(p.left)) return p.left.text;
  return undefined;
};

function findFunction(source: ts.SourceFile, qualname: string): ts.FunctionLikeDeclaration {
  const [owner, name] = qualname.includes(".") ? qualname.split(".") : [undefined, qualname];
  let found: ts.FunctionLikeDeclaration | undefined;
  const walk = (n: ts.Node): void => {
    if (found) return;
    if (owner && ts.isClassDeclaration(n) && n.name?.text === owner) {
      found = n.members.find((m): m is ts.MethodDeclaration => ts.isMethodDeclaration(m) && m.name.getText() === name);
    } else if (!owner && ts.isFunctionDeclaration(n) && n.name?.text === name) {
      found = n;
    } else if (!owner && ts.isVariableDeclaration(n) && n.name.getText() === name &&
               n.initializer && (ts.isArrowFunction(n.initializer) || ts.isFunctionExpression(n.initializer))) {
      found = n.initializer;                                   // const f = async () => { ... }
    }
    ts.forEachChild(n, walk);
  };
  walk(source);
  if (!found) throw new Error(`${qualname} not found in ${source.fileName}`);
  return found;
}
```

### 11.2 Example: a lost update behind an await

```typescript
export class WalletService {
  constructor(private readonly db: Pool, private readonly bus: EventBus) {}

  async debit(walletId: string, amount: number): Promise<void> {
    const { rows } = await this.db.query("SELECT balance FROM wallets WHERE id = $1", [walletId]);
    const balance = Number(rows[0].balance);
    if (balance < amount) throw new InsufficientFunds(walletId);
    await this.db.query("UPDATE wallets SET balance = $1 WHERE id = $2", [balance - amount, walletId]);
    void this.bus.publish({ type: "WalletDebited", walletId, amount });
  }
}
```

The rules mark `Pool.query` with `sql: true`: the first keyword of a literal first argument decides R or W, and the table name becomes the target. `Number` is listed as pure. `EventBus.publish` is `E` on a queue lane. Exception classes are folded into their `raise` step. The function is an HTTP handler, so its multiplicity is `×N`.

| Step | Kind | Label | Messages and effects | Windows, regions, hazards |
| --- | --- | --- | --- | --- |
| s0 | entry | `debit(walletId, amount)` |  | `×N` |
| s1 | await | `query()` | read ← `wallets[$1]` | suspension w0; exposure x0 opens on `wallets` |
| s2 | plain | `const balance = Number(…)` | resume | w0 closes |
| s3 | raise | `throw new InsufficientFunds(…)` |  | arm `then` of branch r0 |
| s4 | await | `query()` | write → `wallets[$2]` | suspension w1; x0 closes: lost update |
| s5 | async\_call | `publish()` | resume; emit → `bus` | pending w2, never awaited |

There are three findings:

- **Lost update (error).** The UPDATE writes a value computed from the SELECT across two awaits, in a `×N` handler with guarantee `READ COMMITTED`. The fix is one atomic statement, `UPDATE wallets SET balance = balance - $1 WHERE id = $2 AND balance >= $1`, checking `rowCount`. That turns x0 into an atomic tick and removes s1.
- **Unobserved future (warning).** The rejection of `publish` at s5 is lost.
- **Dual write (warning).** s4 and s5 write to two lanes with no shared atomic scope.

### 11.3 TypeScript specifics

- **`.then` chains.** A chain that is awaited or returned is normalised to `await` plus the callback body inlined after the window (section 8.2). A chain that is neither is an `async_call` whose callback is a separate focal function, linked from the pending bar.
- **Combinators.** `Promise.all` and `Promise.allSettled` join all pending bars opened inside their arguments (rule `join: true`). `Promise.race` and `Promise.any` resolve only the first, as in section 5.2.
- **Scheduling.** `setTimeout`, `setImmediate`, `queueMicrotask` and `process.nextTick` are `E` to a scheduler lane. Their callbacks are separate focal functions.
- **Async generators.** `async function*` with `for await` suspends at both `yield` and every `await`.
- **Event emitters.** `emitter.emit(...)` is an `E` whose subscribers come from the effect index. Handlers registered with `.on` are deferred code.
- **Workers.** `worker_threads` and `SharedArrayBuffer` introduce real parallelism: workers are ghost lanes, and `Atomics.*` operations are atomic ticks.
- **Cancellation.** An `AbortSignal` passed into the focal function is drawn as a ghost lane that can end any window with an abandon path.

## 12. Rules file

The rules file turns library and framework calls into lanes and effects. It is the only place where knowledge about third-party code lives, and it is where coverage grows: every `?` badge in a diagram is a missing rule. One file, `esd.rules.yaml`, sits at the repository root. Teams extend it with per-package files that are merged in order.

### 12.1 Matching

A rule's key is a glob matched against the call target string the binding produces:

| Language | Target format | Example pattern |
| --- | --- | --- |
| Python | Qualified name when a semantic model is present, else receiver path | `sqlalchemy.orm.Session.commit`, `self.db.save` |
| C# | `ContainingType.ToDisplayString()` + `.` + method | `System.Collections.Generic.List<*>.Add` |
| TypeScript | Receiver type name + `.` + method, or the fully qualified symbol | `Pool.query`, `PromiseConstructor.all` |

When several patterns match, the most specific wins: fewest wildcards, then longest pattern. Precedence across sources is: annotation in code, then rule, then inference from owned code, then unknown (`?`).

### 12.2 Fields

| Field | Type | Meaning |
| --- | --- | --- |
| `lane` | string | Lane id; `{receiver}` and `{arg0}` templates allowed |
| `lane_kind` | enum | `object`, `resource`, `queue`, `resumer` |
| `effects` | list | Any of `R`, `W`, `M`, `E`, `N` |
| `target` | string | Effect target template, such as `orders[{arg0}]` |
| `step` | enum | Override the step kind: `call`, `internal`, `async_call` |
| `async` | bool | Returns a future without awaiting it; wraps a call passed as an argument |
| `join` | bool | Resolves every pending window opened inside its arguments |
| `creates` | bool | The result is a new lane, created at this step |
| `pure` | bool | No effects, no lane, no message; the step merges into a pure run |
| `ignore` | bool | Drop entirely, such as Unity yield-instruction constructors |
| `mutates_receiver` | bool | `M` on the receiver's lane, such as `List.Add` on a field |
| `sql` | bool | Classify R or W from the first keyword of a literal SQL argument; the target is the table |
| `guard` | enum | `lock`, `transaction`, `semaphore`; with `role: acquire` or `role: release` for paired calls |
| `strength` | string | For guards: an isolation level or lock mode |
| `atomic` | bool | The write is a single atomic operation (atomic tick) |
| `cas` | bool | The write is conditional on a version (CAS marker) |
| `idempotent` | bool | Safe to repeat under retry |
| `validator` | string | The call revalidates the named lane (section 5.6) |
| `resume` | string | Resume condition label for calls that suspend |
| `context` | string | Execution context after the call (`thread pool`, `main thread`) |

### 12.3 Example

```yaml
# esd.rules.yaml
python:
  "asyncio.create_task":          { async: true, lane: event loop, lane_kind: resumer, effects: [E] }
  "asyncio.gather":               { join: true }
  "asyncio.to_thread":            { context: thread pool }
  "datetime.datetime.now":        { effects: [N] }
  "sqlalchemy.orm.Session.begin": { guard: transaction, strength: READ COMMITTED, lane: db }
  "sqlalchemy.orm.Session.add":   { effects: [W], lane: db, target: "{arg0}" }
  "aiokafka.AIOKafkaProducer.send": { effects: [E], lane: kafka, lane_kind: queue, target: "{arg0}" }
  "self.factory.create":          { creates: true }

csharp:
  "Game.SceneManager.TryGetEntity": { effects: [R], lane: entities, target: "entities[{arg0}]", validator: entities }
  "Game.SceneManager.CreateEntity": { effects: [M], lane: entities, target: "entities[*]" }
  "UnityEngine.Material.SetFloat":  { effects: [M], lane: material }
  "UnityEngine.WaitFor*":           { ignore: true }
  "UnityEngine.Random.*":           { effects: [N] }
  "System.Threading.Interlocked.*": { atomic: true, effects: [M] }
  "System.Threading.SemaphoreSlim.WaitAsync": { guard: semaphore, role: acquire }
  "System.Threading.SemaphoreSlim.Release":   { guard: semaphore, role: release }
  "System.Collections.Generic.List<*>.Add":   { mutates_receiver: true }
  "Microsoft.EntityFrameworkCore.DbContext.SaveChangesAsync": { effects: [W], lane: db, lane_kind: resource }

typescript:
  "Pool.query":            { sql: true, lane: db, lane_kind: resource }
  "PromiseConstructor.all": { join: true }
  "EventBus.publish":      { effects: [E], lane: bus, lane_kind: queue }
  "Math.random":           { effects: [N] }
  "Date.now":              { effects: [N] }
  "NumberConstructor.*":   { pure: true }
  "Number":                { pure: true }

resources:                 # lane guarantees and sharing, read by the exposure analysis
  db:       { shared: true, guarantee: READ COMMITTED }
  entities: { shared: true, guarantee: none, writers: [Game.SceneManager.AdvanceFrame] }
  wallets:  { shared: true, guarantee: READ COMMITTED }

multiplicity:              # focal functions whose concurrency is set outside the code
  "WalletService.debit": N
  "Game.EntityViewer.HitFlash": N
```

### 12.4 Annotations in code

Annotations override rules for code you own, and are the way to declare intent that analysis cannot see:

| Purpose | Python | C# | TypeScript |
| --- | --- | --- | --- |
| Effects | `@esd.effects(writes="orders[*]")` | `[Effects(Writes = "orders[*]")]` | `/** @esd-effects W orders[*] */` |
| Multiplicity | `@esd.multiplicity("N")` | `[Multiplicity("N")]` | `/** @esd-multiplicity N */` |
| Phase | `@esd.phase("build")` or `# esd:phase build` | `[Phase("build")]` or `// esd:phase build` | `// esd:phase build` |
| Accepted hazard | `# esd:accept held_value -- reason` | `// esd:accept held_value -- reason` | `// esd:accept held_value -- reason` |

An annotation is a claim. The dynamic pass (section 14) checks every annotated effect against observed behaviour and reports contradictions.

In cdec, the library rules live in `.cdec/effects.yaml`. The effect, multiplicity, phase and invariant annotations are tags in the existing shims, and follow the shim rule: a tag counts only when the shim is in scope. Accepted hazards are not annotations. They are keyed exceptions in `.cdec/rules.yaml`, recorded with `cdec exceptions allow E-… --reason …`, so every acceptance is reviewed as a diff in one place.

## 13. Analyses

The analyses run on IR documents, so they are written once and shared by every language binding. They need two inputs beyond a single focal IR: the IRs of owned callees, extracted on demand and cached by content hash, and a whole-program effect index. They also need two kinds of per-step data that the bindings record alongside badges:

- `defines` and `uses`: the locals a step defines and uses.
- `reads`: reads of the state lane, which carry no badge but matter for held values.

### 13.1 Effect inference and the effect index

Transitive effects are a fixed point over the call graph of owned code. The effect lattice is the powerset of (kind, lane, target cut to depth k), which is finite, so iteration terminates on recursive code too. Strongly connected components are processed callees first, which makes most components converge in one pass.

```python
def infer_effects(graph: CallGraph, direct: dict[Fn, set[Effect]], k: int = 3) -> dict[Fn, set[Effect]]:
    effects = {f: set(direct[f]) for f in graph.functions}
    for scc in reversed(tarjan_scc(graph)):                 # callees before callers
        changed = True
        while changed:
            changed = False
            for f in scc:
                for site in graph.call_sites(f):
                    incoming: set[Effect] = set()
                    for callee in site.targets:              # CHA: every override in the workspace
                        incoming |= {remap(e, site, k) for e in effects[callee]}
                    if site.has_external_target:             # interface with implementations outside
                        incoming.add(Effect("?", site.receiver_lane))
                    if not incoming <= effects[f]:
                        effects[f] |= incoming
                        changed = True
    return effects


def remap(e: Effect, site: CallSite, k: int) -> Effect:
    """Express a callee's effect in the caller's lanes."""
    if e.lane == "self":                                     # callee's self = caller's receiver
        lane, prefix = site.receiver_root, site.receiver_path
        return Effect(e.kind, lane, cut(join(prefix, e.target), k))
    if e.lane in site.callee_params:                         # callee's parameter = caller's argument
        arg = site.argument_lane(e.lane)
        return Effect(e.kind, arg.root, cut(join(arg.path, e.target), k))
    return e                                                 # resources, queues, module state
```

Lane ids are canonicalised globally before indexing. State lanes become `Type.field` (`Game.SceneManager._entities`), resource and queue lanes take their rule name, and module state becomes `module.name`. The **effect index** is the inverse map: for each canonical lane, every function that writes, mutates or emits to it, with its multiplicity. A ghost lane for focal function F on lane L is drawn for each indexed writer of L that is not in F's own transitive callees. F itself is added when its multiplicity is `N`.

### 13.2 Held values

A held value is a local whose definition reads a lane, whose use comes after a suspension window, and where the lane can change during the window.

```python
def held_values(ir: Esd, index: EffectIndex) -> list[Hazard]:
    cfg, rd = ir.cfg(), reaching_definitions(ir)
    hazards = []
    for w in ir.windows_of("suspension"):
        for var, d in rd.at(w.from_step):                    # definitions live across the window
            sources = ir.lanes_read_by(d)                    # R effects + state-lane reads
            if not sources:
                continue
            for u in cfg.uses_reachable(var, start=w.to_step, without_redef=True):
                for lane in sources:
                    writers = index.writers(lane, during=w, focal=ir.focal)
                    if not writers:
                        continue
                    if ir.revalidation_dominates(lane, after=w.to_step, before=u):
                        continue
                    hazards.append(Hazard("held_value", window=w.id, from_=d, to=u, lane=lane,
                                          evidence=writers.strongest_evidence(),
                                          severity="error" if writers.observed else "warning"))
    return hazards
```

`index.writers(lane, during=w)` returns ghost writers from the effect index, the focal function itself when it is `×N` and writes the lane, writers observed in traces during that window, and a synthetic unknown writer when the lane is shared but not indexed. A revalidation step must dominate the use: every path from the resume step to the use passes through it.

### 13.3 Exposure

Exposure needs a backward slice of each write: the reads that the written value, its key, or the condition guarding the write depend on.

```python
def exposures(ir: Esd, resources: ResourceTable) -> list[Window]:
    found = []
    for lane in ir.lanes_of("resource", "state"):
        spec = resources.get(lane)
        if not (spec.shared or ir.focal.multiplicity != "1"):
            continue
        for w in ir.steps_writing(lane):                     # W or M on this lane
            if w.message(lane).atomic and not ir.slice(w).reads(lane):
                continue                                     # atomic tick, no dependency
            for v in ir.slice(w).steps_reading(lane):        # data + control dependences
                if not overlaps(v.target(lane), w.target(lane)):
                    continue
                anomaly = classify(ir, v, w, lane)           # table in section 6.3
                guard = ir.guard_covering(lane, v, w)
                if guard and anomaly in spec.prevents(guard.strength):
                    continue
                found.append(Window("exposure", lane=lane, from_=v.id, to=w.id,
                                    anomaly=anomaly, guardedBy=guard and guard.id))
    return found + dual_writes(ir)
```

Which anomalies an isolation level prevents depends on the database engine. A row in `resources` therefore lists `prevents` per strength (for example, PostgreSQL's `REPEATABLE READ` aborts lost updates with a serialization error, while other engines differ). The analysis never hard-codes engine semantics. A CAS write (`cas: true`) keeps the exposure but marks it detected, and turns its bar amber.

`dual_writes` finds pairs of W or E steps on different lanes where no single guard covers both and neither lane is an outbox table written in the same transaction.

### 13.4 Other findings

| Finding | Rule |
| --- | --- |
| Held resource | A guard region (lock, semaphore, transaction, `using`) contains the start of a suspension window |
| Unobserved future | A pending window with no `to` |
| Effect outside transaction | A W on a lane that has a transaction guard elsewhere in the function, outside that guard |
| Non-idempotent retry | A W or E inside a retry region whose rule lacks `idempotent: true` |
| Cross-context state | The same state-lane target is accessed by steps with different `context` values |
| Lock across iterations | A guard acquired and released in different iterations of the same loop |
| Unguaranteed abandon | A suspension window whose abandon path is `guaranteed: false` while a guard or held resource spans it |

## 14. Dynamic enrichment

Static extraction gives the shape of what can happen. Traces add what did happen: loop counts, branch frequencies, concrete types behind `?`, window durations and the writes that actually landed inside windows. Enrichment never adds steps. It annotates existing IR elements and changes their provenance from `static` to `observed`.

### 14.1 Sources

| Language | Control flow | Effects on resources | Suspension timing |
| --- | --- | --- | --- |
| Python | `sys.monitoring` (3.12+): `CALL`, `PY_RETURN`, `PY_YIELD`, `PY_RESUME`, `BRANCH` | OpenTelemetry instrumentations for SQLAlchemy, psycopg, httpx, aiokafka, redis | `PY_YIELD` / `PY_RESUME` timestamps per frame |
| C# | `ActivitySource` spans around focal functions; EnC-free probes via a source generator | OpenTelemetry .NET, EF Core `DbCommandInterceptor`, `HttpClient` instrumentation | A wrapper `IEnumerator` that logs `MoveNext()` calls and their times; `TaskScheduler` hooks for async |
| TypeScript | OpenTelemetry JS, `AsyncLocalStorage` for context | OpenTelemetry instrumentations for `pg`, `mysql2`, `kafkajs`, `ioredis`, `fetch` | `async_hooks` (`before`/`after`) or `diagnostics_channel` |

### 14.2 Matching events to steps

Each event is matched to a step by code location: `code.filepath` and `code.lineno` span attributes, or the frame's file and line. Several steps on one line are disambiguated by column, or by the order of calls on the line. Unmatched events are reported, never discarded. They usually mean the extractor merged something it should not have, or that the code changed since extraction.

Resource events are matched to lanes through the rules file. A span with `db.system = postgresql` and `db.sql.table = wallets` lands on lane `wallets`. Events from other actors are attributed to ghost lanes by the span's service, thread or task identity, and placed inside a window when their timestamp falls between the window's suspend and resume times for the same trace.

### 14.3 What enrichment adds

| IR element | Field | Rendered as |
| --- | --- | --- |
| Loop region | `iterations: {p50, max}` | `×12 (max 40)` beside the loop arrow |
| Branch region | `frequencies` | Arm widths or percentages on the split |
| Call step with `?` | Observed concrete callee | The `?` badge is replaced by the callee's effects, marked observed |
| Suspension window | Duration distribution | `p50 16 ms` in the band |
| Ghost message | `observedCount` | Solid instead of hollow, with a count |
| Hazard | `evidence: observed` | Severity raised (section 6.6) |

### 14.4 Disagreements

The comparison of static and dynamic results is itself an output:

- **Observed but not predicted.** An effect or callee observed but absent from the static IR means a rule is missing or an annotation is wrong. This is an error in CI.
- **Predicted but never observed.** An effect predicted but never seen across a test suite is reported as a coverage note, not an error, since the suite may simply not exercise it.

### 14.5 Provoking interleavings

To turn a possible hazard into a demonstrated one, the trace harness can inject delays at the start of an exposure bar or inside a suspension window, using the step's location as the injection point. It then runs the focal function concurrently and checks whether the predicted anomaly happens. A hazard confirmed this way gets `evidence: observed` and a link to the reproducing test.

## 15. Layout and rendering

Layout is a pure function from IR plus overlay to coordinates. It uses no randomness and no force simulation, so the same input always gives the same SVG and diagrams can be snapshot-tested and diffed. Because the spine fixes the vertical order, layout is essentially one-dimensional: assign rows, then assign columns, then place bars and gutter elements.

### 15.1 Columns, left to right

1. **Left gutter.** Phase labels, loop arrows, held-value lines and transaction brackets. Its width is `40 + 12 × (max loop depth + held-value lines + transaction brackets)`.
2. **Spine.** One column, split into sub-columns inside branch regions, one per arm.
3. **State lane**, when the function touches state.
4. **Collaborator lanes**, ordered by the row of first use, with ties broken by kind: object, resource, queue.
5. **Resumer lanes.**
6. **Ghost lanes**, ordered by the row of their first message.

Lane pitch is fixed (default 96 px). Labels longer than the pitch are truncated with the full text in a tooltip.

Types (section 3.5) shape the geometry in two ways:

- **Steps have two lines.** The first is the call with argument types. The second, in the secondary text style, holds `→` the bound local and its type, with the effect badges right-aligned on the same line. The spine column is sized to the widest first line, up to a cap (default 240 px). Longer lines collapse generic arguments, then argument names.
- **Lane headers have up to three lines:** the name, the declared type (with `→ runtime type` when known), and the guarantee or multiplicity. When a header is wider than the lane pitch, headers stagger into two rows, alternating by lane. A lifeline then passes through the gap between the headers of the other row, and the pitch does not have to grow.

### 15.2 Rows

```typescript
function assignRows(ir: EsdDocument, theme: Theme): Map<string, Row> {
  const rows = new Map<string, Row>();
  let y = theme.headerHeight;
  for (const step of ir.steps) {
    if (opensWindow(ir, step)) y += theme.windowGap;              // room for the zigzag band
    if (startsArm(ir, step)) y = armStartY(ir, step, rows);         // arms of a branch share a top
    const msgs = step.messages.length;
    const height = Math.max(theme.stepHeight, theme.msgPitch * (msgs + 1));
    rows.set(step.id, { top: y, height, msgY: (i: number) => y + theme.msgPitch * (i + 1) });
    y += height + theme.stepGap;
    if (endsBranch(ir, step)) y = maxArmBottom(ir, step, rows) + theme.stepGap;  // merge bar
  }
  return rows;
}
```

Each message in a step gets its own y position inside the step box, in evaluation order. Two arrows therefore never share a line, and a step with many effects grows taller instead of overlapping.

### 15.3 Bars and gutter elements

- **Pending bars** run on their lane from the call message's y to the resolve message's y. Bars that overlap on one lane are offset side by side in 6 px sub-columns.
- **Exposure bars** share the same sub-column allocator. They are drawn after pending bars, so red sits on top.
- **Suspension bands** span the full width, from the bottom of the suspending step to the top of the resuming step. The spine's zigzag is drawn in that gap.
- **Loop arrows** sit at `gutterRight − 12 × (depth + 1)`, so nested loops are offset further left. They run from the left edge of the last step to the left edge of the first.
- **Held-value lines** are allocated after loop arrows, further left, one track each, so they never cross a loop arrow vertically.
- **Labels** sit above their arrow, centred between the source and the first lifeline the arrow crosses. A label that would overlap another moves up one message pitch; if it still overlaps, it becomes a numbered footnote.

### 15.4 Rendering

The reference renderer is a TypeScript module that turns laid-out IR into SVG. Every element carries data attributes for interaction and tooling: `data-step`, `data-lane`, `data-window`, `data-hazard`, and `data-loc` (`file:line`). The renderer SHOULD support:

- Click-through from any element to its source location (`vscode://file/...` or the IDE's protocol).
- Expanding and collapsing call steps in place. Expanding an owned call inlines the callee's IR as a nested spine with its own gutter.
- Layer toggles: effects, windows, hazards, observed data and ghost lanes, each independently.
- Lane filtering, which hides a lane and collapses messages to it into badges.
- Theming through CSS variables, so the colour roles in section 3 map to light and dark themes.
- Export to SVG, PNG and PDF.

### 15.5 Scale

Above about 60 steps, a diagram stops reading at a glance. The renderer then applies these steps in order until the diagram fits:

1. Collapse owned calls.
2. Fold loop bodies to a single summary step showing the union of their badges.
3. Split the diagram by phase, with one diagram per phase linked in sequence.

An ESD that still exceeds the budget usually points to a focal function that should be split in the code itself.

## 16. Worked example: rollback netcode

The rollback engine's frame step is a good test of the notation: it is deterministic and single-threaded by design, yet one unguarded lane breaks that guarantee. The ESD of `AdvanceFrame` finds it from the code and the rules file alone.

```csharp
public sealed class SceneManager
{
    private readonly EntitySlot[] _entities = new EntitySlot[MaxEntities];
    private readonly Snapshot[] _ring = new Snapshot[600];
    private readonly InputBuffer _inputs;      // also written by the network receive thread
    private readonly ViewerRegistry _viewers;
    private int _frame;

    public void AdvanceFrame()
    {
        int confirmed = _inputs.LatestConfirmed();
        Input remote = _inputs.Remote(confirmed);
        if (!remote.Equals(_inputs.Predicted(confirmed)))
        {
            _inputs.MarkConfirmed(confirmed, remote);
            Restore(_ring[confirmed % _ring.Length]);
            for (int f = confirmed; f < _frame; f++)
                Tick(f, _inputs.For(f));
        }
        Tick(_frame, _inputs.For(_frame));
        _frame++;
        _viewers.Reconcile(_entities);
    }
}
```

The rules declare `InputBuffer` reads as `R` and `MarkConfirmed` as `W` on lane `inputs`. The resource table marks `inputs` as shared with guarantee `none` and writer `Net.Receiver.OnPacket` (`×1`). `Restore` and `Tick` are owned code, so their badges come from effect inference: `Tick` mutates `entities` and the spawn queue, and writes the snapshot `ring`.

&#91;embedded content: AdvanceFrame execution spine · exposure on the inputs lane\]

The exposure bar runs from `Remote()` to `MarkConfirmed()`, because the written value is the one read at `Remote()`. If no input differs, the spine skips the rollback phase and goes straight to `Tick(frame)`.

| Finding | Steps | Severity | Fix |
| --- | --- | --- | --- |
| Lost update on `inputs`: a packet written by the network thread between `Remote()` and `MarkConfirmed()` is overwritten, so the simulation uses one input while the buffer records another, and peers desync | s2 → s5 | Error | The network thread enqueues into a `ConcurrentQueue<Packet>`; `AdvanceFrame` drains it in a first step into a buffer it owns. `inputs` becomes `single-writer (sim)` and the bar disappears |
| Effect signature check: `Tick` mutates the spawn queue, which is not in the snapshot | s7, s8 | Warning until proven | Assert in `Tick` that the queue is empty at the end of the frame, or include it in the snapshot |
| Viewers are written once per call, outside the re-simulation loop | s10 | Info | Confirms the design rule that viewers are never rolled back |

The same effect index links this diagram to `EntityViewer.HitFlash` in section 10.3. `AdvanceFrame` mutates `entities` through `Restore` and `Tick`, so it appears as the ghost writer inside `HitFlash`'s suspension window. That link is why the held value `e` is an error there. In general, ESDs of different functions connect through the lanes they share, and the effect index is that connection made explicit.

## 17. Conformance and open questions

An implementation states which conformance level it reaches per language. Each level includes the ones below it, so tools can be built and adopted incrementally.

| Level | Name | Requires |
| --- | --- | --- |
| L1 | Notation | Renders any valid IR per sections 3 and 15; validates the invariants in 7.1 |
| L2 | Structure | Extracts the spine, lanes, calls, creation, loops, branches, guards, async calls, awaits and yields, with types (section 3.5) |
| L3 | Effects | Direct and transitive effects, badges, the state lane with field tracks, rules and annotations, the effect signature |
| L4 | Hazards | Windows, held values, exposures, dual writes, escapes and re-entrancy (section 18), and every finding in 13.4, using the effect index |
| L5 | Observed | Trace enrichment, disagreement reports and interleaving injection (section 14) |
| L6 | System | Component views (section 19), constraints, effect-signature diffs, and the CLI, CI and editor surfaces (section 20) |

The levels describe capability, not delivery order. The cdec proposal delivers them in a different order, effects first, because effects fix existing tags before any new diagram ships:

| cdec phase | Levels reached |
| --- | --- |
| 1. Effect summaries | L3 without the canvas |
| 2. Execution spine | L1 and L2 |
| 3. Owner state and escapes | L4, escape and re-entrancy part |
| 4. Component view | L6, component part |
| 5. Hazards | L4 complete |
| 6. Solution architecture | L6 complete |
| 7. Traces | L5 |

### 17.1 Validation checklist

An implementation's test suite SHOULD include:

- **Golden IR tests.** Every example in sections 9–11 and 16, compared field by field with the documented step tables.
- **Golden SVG snapshots** for the same examples, proving deterministic layout.
- **Invariant fuzzing.** Random programs from a grammar-based generator must always produce IR that passes section 7.1.
- **Round-trip overlay tests.** Small edits to the source keep overlay entries attached. Large edits report detached entries.
- **Hazard recall tests.** A corpus of known races and stale reads, each with a reproducing test from section 14.5, must be flagged. A corpus of correct code (atomic updates, revalidated holds) must not be.

### 17.2 Open questions

- **Aliasing.** Two references to one object are merged into one lane only when the semantic model proves it. A points-to analysis would merge more lanes and find more hazards, at a cost in speed and predictability. Whether it should be opt-in per lane is undecided.
- **Callbacks as spines.** Deferred code is linked, not drawn (section 8.2). Event-driven code with many small handlers may need a view that stitches handlers into one spine along a message flow.
- **Reactive streams.** RxJS, Rx.NET and async iterators with operators do not map cleanly to steps. One candidate is to treat each operator as a lane, and each subscription as a separate focal function.
- **Cross-service spines.** A focal function that calls another service over HTTP or a queue could expand into that service's ESD when trace context links them. Lane identity across repositories is unresolved.
- **Phase inference.** Without annotations there are no bands. Clustering steps by the lanes they touch is a candidate heuristic, but it has not been validated against human-chosen phases.
- **Engine semantics.** `prevents` tables per database engine and isolation level need a shared, tested source rather than per-team configuration.

## 18. Owner state, escapes and re-entrancy

The object that owns the focal function is the one participant every collaborator can reach. Its state therefore gets its own lane, its fields get one track each, and every reference to it that leaves the function is tracked as an escape. With these three mechanisms an ESD records every change to the owner, whether the spine makes it or a collaborator makes it through a reference the spine handed out.

### 18.1 Field tracks

The state lane (teal, section 3.2) is split into one narrow track per field the function reads or writes, ordered by first access. Nested paths get their own track up to depth k (`cart.items`). Static fields and module globals get a separate teal lane labelled with their owner (`static Planner`, `module orders`).

- **Writes** land on the field's track as a filled square, labelled with the symbolic value: `count ← len(commands)`, `_frame ← _frame + 1`.
- **Container mutations** (`append`, `Add`, `push`, `clear`, and anything the rules mark `mutates_receiver`) are writes labelled with the method: `commands.append(Command)`.
- **Reads** of a field are hollow squares. They carry no badge, but are recorded in `reads` (section 7) because held-value analysis needs them.

### 18.2 State footer

Under the diagram, the state footer summarises each field's change across the whole function, from its writes in program order:

- `commands: cleared → +n append (via systems)`
- `count: ← len(commands)`
- `_frame: ← _frame + 1`

A write that happens only on some paths is marked `?`. Each field also gets a role:

- **input:** read, never written
- **output:** written, never read before the write
- **in-out:** read, then written
- **scratch:** written, then read, then reset in the same call

The roles make a method's real contract with its owner visible, which its signature never states.

### 18.3 Escapes

An escape is any point where `self`, a field, or an object reachable from them leaves the focal function. The message that carries it gets a ◆ handle labelled with what escaped (`◆self`, `◆self.commands`).

| Escape | Source construct | Lifetime of the handle |
| --- | --- | --- |
| Argument | `s.collect(self)`, `Register(this)` | The call, unless the callee retains it |
| Retained | The callee stores the parameter in a field, static, global or long-lived collection, or captures it in a stored closure | Unbounded: until the holder drops it |
| Returned | `return self.commands` | The caller's |
| Captured | A lambda or closure that uses `self`/`this`, passed out or stored | The closure's |
| Published | `self` or a field sent to a queue, an event or another thread | Unbounded, and in another context |

**Effects through an escaped handle.** Callee summaries already record what a callee does to its parameters (section 13.1). Those effects are remapped onto the owner's tracks and drawn as coral arrows *from the collaborator's lane* into the track, at the row of the call that handed out the handle. In the IR they are `mutate` messages with `via` set to the collaborator's lane. A state change is therefore always attributed to the component that made it.

**Retention.** When the handle is retained, a retention bar starts on the holder's lane at the escape row and runs to the bottom of the diagram. The effect index registers the holder as a writer of every owner field its summary can write. From then on, it is a ghost writer in every ESD that reads those fields: a read held across a suspension becomes a held-value hazard, and a holder in another execution context becomes an exposure.

### 18.4 Re-entrancy

A re-entrant call happens when a collaborator calls back into a method of the owner through an escaped handle. It is drawn as a small activation box beside the spine at the row of the outgoing call, with its own badges and a link to the re-entered method's ESD, as UML does for self-calls.

Re-entrancy has its own hazard, `reentrant_partial_state`. It is raised when the owner writes some fields before handing out the handle and writes related fields after, and the re-entered method or the collaborator reads either group. The collaborator then sees a half-updated owner. Fields are related when they are written together on every path, or when an invariant declared with `@esd.invariant("count == len(commands)")` (or `[Invariant]`, or `/** @esd-invariant */`) names both.

### 18.5 Order-dependent effects

Effects that arrive through a loop over a collection with unspecified iteration order are order-dependent. This covers C# `HashSet` and `Dictionary`, Python `set`, and anything the rules mark `unordered`. The loop's step gets an `N` badge, and `order_dependent_effects` is reported. For a deterministic simulation that hazard is a desync waiting to happen, so section 20 lets you forbid it outright.

### 18.6 IR additions

```typescript
export interface FieldTrack {
  path: string;                      // "commands", "cart.items"
  type: TypeRef;
  role?: "input" | "output" | "inout" | "scratch";
  footer?: string;                   // "cleared → +n append (via systems)"
}

// Lane, for state lanes only
fields?: FieldTrack[];

// Message
via?: string;                        // lane that performed the effect through an escaped handle
handle?: { root: string; path?: string;
           escape: "argument" | "retained" | "returned" | "captured" | "published" };
value?: string;                      // symbolic value written: "len(commands)"

// Step
reentrant?: { method: string; from: string; esd?: string };

// Hazard kinds added
//   "reentrant_partial_state" | "order_dependent_effects" | "retained_escape" | "overwritten_effect"
```

`overwritten_effect` is raised when the spine writes a field after a collaborator wrote it through an escaped handle, with no read in between. Either the collaborator's write was pointless, or the owner is discarding information it should have kept.

### 18.7 Extraction

Escape analysis runs on the same walk as effect detection:

| Construct | C# | Python | TypeScript |
| --- | --- | --- | --- |
| Owner reference | `IInstanceReferenceOperation` | `Name` with id `self` (first parameter) | `ThisKeyword` |
| As argument | `IArgumentOperation.Value` rooted at the owner | `Call.args`/`keywords` rooted at `self` | `CallExpression.arguments` rooted at `this` |
| Captured | `IAnonymousFunctionOperation` or local function that references `this` | `Lambda` or nested `def` that references `self` | Arrow function referencing `this`; function using a `self` alias |
| Stored elsewhere | Assignment whose target is rooted at something other than the owner | Same | Same |
| Returned, yielded | `IReturnOperation` with an owner-rooted value | `Return`, `Yield` | `ReturnStatement`, `YieldExpression` |
| Published | Rules with `publishes: true` (`Channel.Writer.TryWrite`, `bus.Publish`) | Same | Same |

Retention is a property of the callee's summary. A parameter is retained when the callee stores it outside its own frame, or passes it to another callee that retains it. That is a transitive fact, computed in the same fixed point as effects.

For dynamic enrichment, writes are observed through instrumentation in test builds, because none of the three languages emits field-write events:

- **Python:** a `__setattr__` hook on the owner class, and wrapped containers.
- **C#:** source-generated properties or IL weaving.
- **TypeScript:** a `Proxy` around the owner.

Each recorded write carries the writer's stack, so it lands on the correct lane.

### 18.8 Example: a collector that passes `self` around

```python
class Planner:
    def __init__(self, systems: list[System]):
        self.systems = systems
        self.commands: list[Command] = []
        self.count = 0

    def plan(self, frame: int) -> list[Command]:
        self.commands.clear()
        for s in self.systems:
            s.collect(self, frame)
        self.count = len(self.commands)
        return self.commands


class SpawnSystem(System):
    def collect(self, planner: Planner, frame: int) -> None:
        for spawn in self.due(frame):
            planner.commands.append(Spawn(spawn))


class AuditSystem(System):
    def __init__(self) -> None:
        self.last_planner: Planner | None = None

    def collect(self, planner: Planner, frame: int) -> None:
        self.last_planner = planner        # retains the handle
        planner.count += 1                 # writes a field the owner overwrites later
```

&#91;embedded content: Planner.plan · field tracks, writes through an escaped self, a retained handle\]

The teal column is the owner's state. Teal squares are writes by `plan` itself, and coral arrows are writes that `SpawnSystem` and `AuditSystem` make through the `◆self` handle. The bar on `AuditSystem`'s lane marks the retained handle, and the red ring marks the overwritten write.

| Finding | Evidence | Severity | Fix |
| --- | --- | --- | --- |
| `retained_escape`: `AuditSystem` keeps `self` after `collect` returns, so it is now a writer of `Planner.count` everywhere | `AuditSystem.collect`, `self.last_planner = planner` | Warning | Keep the frame number, not the planner; or pass a read-only view |
| `overwritten_effect`: `AuditSystem`'s `count += 1` is overwritten by `count ← len(commands)` with no read between | s3 → s4 on track `count` | Warning | Remove one of the writes; the two components disagree about who owns `count` |
| Design: systems only ever append to `commands`, yet receive write access to every field | Footer: only `commands` and `count` change | Info | Pass a `CommandSink` with one `append` method; the ◆ handle shrinks from `self` to one track |

`systems` is a `list`, so iteration order is defined and there is no order-dependence finding. Declaring it as `set[System]` would add an `N` badge to the loop step.

## 19. Component view

The component view is the structural companion to ESDs: one picture of which components exist, which execution context each runs in, and how they read, write, call and hold each other. It is never drawn by hand. It is an aggregation of every ESD's messages through the effect index, so each edge can be traced back to the steps that produce it. ESDs and component views are two zoom levels of one model: click an edge to list the ESD steps behind it, and click a lane in an ESD to see its component in context.

### 19.1 Notation

| Element | Drawn as | Derived from |
| --- | --- | --- |
| Component | Rounded box with the component's name and type | A canonical lane (section 13.1): an owning type plus field (`SceneManager._entities`), a resource, a queue, or the owning type of a focal function |
| Owner state | Teal box, as in ESDs | State lanes |
| Interface | Lollipop on the providing component, socket on the requiring one, labelled with the interface type | Lanes whose declared type is an interface (section 3.5); the providers are the implementations found in the workspace |
| Execution context | Dashed container labelled with the thread, loop or process and its multiplicity | Rules `context`, thread-hop steps, entry-point registration (thread start, `Task.Run`, Unity callbacks on the main thread, request handlers), traces |
| Subsystem | Solid outer container | Namespace, module, package or assembly |
| Edge | Arrow from the actor to the target, labelled with effect kinds and a step count | Aggregated ESD messages |

### 19.2 Edge kinds

| Kind | Label | Style | Meaning |
| --- | --- | --- | --- |
| Calls | `calls` | Thin grey | Invokes a method without other effects |
| Reads | `R` | Grey | Reads state or a resource |
| Writes, mutates | `W`, `M` | Grey, thicker | Changes state or a resource |
| Emits | `E` | Grey, open arrowhead | Sends a message, event or command |
| Creates | `new` | Dashed | Constructs the target |
| Holds | `◆ holds` | Teal dotted, with a diamond at the holder | Retains a reference to the target (section 18.3) |
| Resumes | `resumes` | Amber dotted | Scheduler or runner that resumes the source's coroutines |

Three overlays turn edges into findings:

- **Red:** a W or M edge that crosses an execution-context boundary into a lane whose guarantee does not cover it.
- **Amber:** an R edge whose value is held across a suspension, with writers in the window.
- **Teal diamond on a red or amber edge:** the access goes through a retained handle.

### 19.3 Derivation

```python
def component_graph(index: EffectIndex, esds: Iterable[Esd], contexts: ContextMap, scope: Scope) -> Graph:
    g = Graph()
    for esd in esds:
        actor = canonical(esd.focal.owner)                     # e.g. Game.SceneManager
        for step in esd.steps:
            for msg in step.messages:
                target = canonical_lane(esd, msg.lane)
                source = canonical_lane(esd, msg.via) if msg.via else actor
                if not scope.includes(source, target):
                    continue
                e = g.edge(source, target, kind_of(msg))
                e.evidence.append((esd.id, step.id, msg.provenance))
                e.cross_context |= contexts.of(source, step) != contexts.of(target)
        for h in esd.handles(escape="retained"):
            g.edge(canonical_lane(esd, h.holder), canonical(h.root), "holds").evidence.append((esd.id, h.step, "static"))
    for e in g.edges:
        e.overlay = classify(e, index.guarantee(e.target), index.held_reads(e))
    return g.collapse(scope)                                    # fold out-of-scope components into interfaces
```

The execution context of a step is the focal function's entry context, changed by any thread hop before the step (section 5.3). Contexts are therefore per step, not per class: a method that hops to the thread pool has edges from two contexts.

### 19.4 Scopes

A whole-system graph is unreadable, so a view is always scoped:

- `neighbourhood:<focal>[:depth]`: the focal function's lanes, every writer of those lanes, and every holder of the owner, to a given depth. This is the default for code review.
- `subsystem:<namespace>`: every component in a namespace, module or assembly. Components outside it are folded into the interfaces they are reached through.
- `context:<name>`: everything that runs in one execution context, plus every edge that crosses into or out of it.
- `lane:<id>`: one component with all its readers, writers and holders, for "who touches this?".

Options for reducing clutter: hide same-context reads, bundle parallel edges, and show only overlays.

### 19.5 IR

```typescript
export interface ComponentGraph {
  version: "0.1";
  scope: string;                                   // "neighbourhood:Game.SceneManager.AdvanceFrame:1"
  contexts: { id: string; label: string; multiplicity: "1" | "N" | "?"; parent?: string }[];
  components: {
    id: string;                                    // canonical lane id
    label: string;
    type?: TypeRef;
    kind: "owner" | "state" | "object" | "resource" | "queue" | "service";
    context?: string;
    subsystem?: string;
    provides?: TypeRef[];                          // interfaces implemented
    requires?: TypeRef[];                          // interfaces depended on
  }[];
  edges: {
    from: string;
    to: string;
    kinds: ("calls" | "R" | "W" | "M" | "E" | "new" | "holds" | "resumes")[];
    crossContext: boolean;
    overlay?: "unguarded_write" | "held_read" | "retained_access";
    evidence: { esd: string; step: string; provenance: Provenance }[];
  }[];
}
```

### 19.6 Example: rollback engine

&#91;embedded content: Rollback engine · component view by execution context\]

`esd components --scope subsystem:Game` produces this view, with no input other than the code, the rules file and the constraints file's context map.

| Edge | Kinds | Contexts | Evidence | Overlay |
| --- | --- | --- | --- | --- |
| `Net.Receiver` → `SceneManager._inputs` | W | network → simulation | `Receiver.OnPacket` s4 | Red: unguarded write |
| `SceneManager` → `_inputs` | R, W | simulation | `AdvanceFrame` s1–s3, s5 | (none) |
| `SceneManager` → `_entities` | M | simulation | `AdvanceFrame` s6–s8 (via `Restore`, `Tick`) | (none) |
| `SceneManager` → `_ring` | R, W | simulation | `AdvanceFrame` s6, s8 | (none) |
| `EntityViewer` → `_entities` | R | view → simulation | `HitFlash` s1, used at s5 | Amber: held across `yield` |
| `ViewerRegistry` → `_entities` | R | view → simulation | `Reconcile` s2 | (none) |

View and simulation both run on Unity's main thread, so the view-to-simulation edges are separate contexts in time, not in threads. The reads are only dangerous across a suspension, which is why one is amber and the other is not. The red edge is the lost update from section 16, found here without opening any ESD.

### 19.7 Example: the collector's neighbourhood

`neighbourhood:Planner.plan:1` for section 18.8 gives:

| Edge | Kinds | Evidence | Overlay |
| --- | --- | --- | --- |
| `Planner` → `ISystem` (`SpawnSystem`, `AuditSystem`) | calls | `plan` s3 | (none) |
| `SpawnSystem` → `Planner.commands` | M | `plan` s3, via `SpawnSystem.collect` | (none) |
| `AuditSystem` → `Planner.count` | M | `plan` s3, via `AuditSystem.collect` | (none) |
| `AuditSystem` → `Planner` | ◆ holds | `AuditSystem.collect` | Teal: retained |
| `Planner` → `Planner.commands`, `.count` | M | `plan` s2, s4 | (none) |

Two components plus the owner itself write `Planner`'s fields. That fan-in, invisible in any single file, is the design smell from section 18.8.

### 19.8 Example: an order service with two writers

A FastAPI service with an `OrderService.place` request handler (`×N` on the event loop) and a `PaymentsConsumer.on_message` Kafka consumer (`×1`, its own task), both writing the `orders` table:

| Edge | Kinds | Contexts | Overlay |
| --- | --- | --- | --- |
| `OrderService` → `db.orders` | R, W | request handlers ×N | Red: `place` reads `status`, then writes it across an `await`, at `READ COMMITTED` |
| `PaymentsConsumer` → `db.orders` | W | consumer ×1 | Red: writes `status` with no version check |
| `OrderService` → `kafka.orders` | E | request handlers ×N | (none); a dual-write finding is attached to the edge from section 13.3 |
| `PaymentsConsumer` → `kafka.payments` | R | consumer ×1 | (none) |

The view shows `orders.status` with two independent writers in different contexts and no shared guard. The fix (an optimistic `version` column, so both writes become CAS) changes both edges from red to amber, and the constraint in section 20.4 then keeps them that way.

## 20. Serving diagrams from code and enforcing constraints

Every diagram in this specification is a build output: regenerated from the code on every change, never drawn or maintained by hand. The index that produces them also answers queries ("who writes this field?") and enforces architecture rules in CI. A diagram therefore cannot drift from the code, and a rule cannot be broken without the build saying where and why.

### 20.1 Architecture

&#91;embedded content: Pipeline · extractors, index, engine and the surfaces that read it\]

1. **Extractors**, one per language (sections 9–11), turn each function into an ESD IR. They run as workers over the files that changed.
2. **The index** stores ESD IRs, callee summaries, the effect index and the context map, addressed by content hash. Trace enrichment (section 14) writes into the same store.
3. **The engine** runs the analyses (section 13), builds component graphs (section 19), and evaluates constraints (section 20.4). It is a pure function of the index, so its results are cacheable and reproducible.
4. **Surfaces** read from the engine:
   - the CLI
   - an editor extension speaking LSP
   - a pull-request bot
   - a static documentation site
   - the CI gate

   None of them computes anything itself.

### 20.2 Incremental indexing

Each function's IR is keyed by the hash of its body together with the summary hashes of its callees, which makes the summaries a Merkle structure. A change to a function's body re-extracts that function. If its effect summary changes, the change propagates up the reverse call graph, but only to callers whose own summaries change as a result. Most edits change a body without changing its effects, so they stop after one function. Watch mode keeps the index current on save. The CI cache (`--cache`) persists it between runs.

### 20.3 CLI

```text
esd index [--watch] [--cache DIR]               build or update the index
esd show <function> [--detail compact|full] [--focus STEP] [-o FILE]
                                                 render one ESD (svg, png, json)
esd components --scope <scope> [-o FILE]        render a component view (section 19.4)
esd who-writes <lane> | who-holds <type>        query the effect index
esd explain <hazard-id>                          print the evidence chain for a finding
esd check [--format text|sarif|json]            evaluate constraints; non-zero exit on error
esd diff <base>...<head> [--render changed]     effect-signature, hazard and edge changes
esd export --site DIR                            static site: every ESD and scoped view, cross-linked
```

### 20.4 Constraints

Constraints live in `esd.constraints.yaml`. Each rule selects part of the model and states what must or must not be true there. The engine evaluates rules against the index, so a rule costs nothing beyond the analyses that already run.

| Selector | Matches |
| --- | --- |
| `Game.SceneManager.*` | Functions by qualified-name glob |
| `lane:Game.SceneManager._entities` | One canonical lane |
| `context:simulation` | Everything that runs in an execution context |
| `subsystem:Game.View` | A namespace, module, package or assembly |

| Rule | Fails when |
| --- | --- |
| `forbid_effects: [kinds]` | A selected function has any listed effect, directly or transitively |
| `forbid_hazards: [kinds]` | Any listed hazard is reported in a selected function |
| `forbid_edges: {from, to, kinds}` | The component graph has a matching edge |
| `forbid_overlays: [kinds]` | Any edge has a listed overlay (`unguarded_write`, `held_read`, `retained_access`) |
| `writers_only: [selectors]` | A lane has a writer outside the list |
| `max_writers: n` | A lane has more than n distinct writer components |
| `forbid_escapes: {of, escape}` | A handle of the given type escapes in the listed ways |
| `require_guard: {lane, guard, strength}` | A write to the lane falls outside such a guard |
| `effect_signature: locked` | A selected function's effect signature differs from the committed snapshot |
| `max_steps: n` | A selected function's spine has more than n steps |

Every rule has an `id`, an optional `message` and a `severity` (`error` by default). Exceptions are explicit and reviewable:

- an `esd:accept <rule-id> -- <reason>` annotation at the location, or
- `esd.baseline.json`, which records existing violations when adopting the tool on legacy code, so that only new violations fail the build.

```yaml
# esd.constraints.yaml
version: 0.1
contexts:
  simulation: { match: ["Game.SceneManager.*", "Game.Systems.*"] }
  view:       { match: ["Game.View.*"] }
  network:    { match: ["Net.*"], multiplicity: "1" }

rules:
  - id: sim-is-deterministic
    in: context:simulation
    forbid_effects: [N]
    forbid_hazards: [order_dependent_effects]
    message: Simulation code must not read clocks, randomness or unordered collections.

  - id: view-never-writes-sim
    forbid_edges: { from: context:view, to: context:simulation, kinds: [W, M] }

  - id: entities-single-owner
    lane: Game.SceneManager._entities
    writers_only: ["Game.SceneManager.*", "Game.Systems.*"]

  - id: no-unguarded-cross-context-writes
    forbid_overlays: [unguarded_write]

  - id: viewers-revalidate
    in: "Game.View.*"
    forbid_hazards: [held_value]

  - id: planner-not-retained
    forbid_escapes: { of: Game.Planner, escape: [retained, published] }

  - id: tick-signature
    function: Game.SceneManager.Tick
    effect_signature: locked

  - id: handlers-safe
    in: "Shop.Handlers.*"
    forbid_hazards: [exposure, dual_write, unobserved_future, non_idempotent_retry]

  - id: readable-functions
    in: "**"
    max_steps: 60
    severity: warning
```

### 20.5 Violation reports

Every violation names the rule, the location, the model element that broke it, and the command that shows it in a diagram:

```text
error[view-never-writes-sim]: View writes simulation state
  --> Game/View/DamageNumbers.cs:42:13
   |
42 |             _scene.Entities[_id].Health -= shown;
   |             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ M on Game.SceneManager._entities[EntityId]
   |
   = edge: Game.View.DamageNumbers -> Game.SceneManager._entities (M), context view -> simulation
   = see:  esd show Game.View.DamageNumbers.Show --focus s4
   = rule: esd.constraints.yaml:15
```

`esd check --format sarif` emits the same findings as SARIF, so code hosts show them inline on the pull request.

### 20.6 Effect-signature diffs

`esd diff` compares two revisions at the level that matters for review: effects, hazards and component edges rather than lines.

```text
Shop.Handlers.OrderService.place
  effects  + E  kafka.orders (OrderPlaced)              s9    new
           ~ W  db.orders[OrderId] now outside the tx     s8
  hazards  + dual_write  db.orders -> kafka.orders        warning
           + effect_outside_tx  db.orders                 error
  edges    + OrderService -> kafka.orders  E
```

With `--render changed`, the bot attaches the before and after ESDs of every function whose signature changed. Reviewers see how behaviour changed, not just which lines did. Functions under `effect_signature: locked` fail until the snapshot in `esd.signatures.json` is updated in the same pull request, which makes behaviour changes an explicit, reviewable decision.

### 20.7 CI and editor integration

```yaml
# .github/workflows/esd.yml
name: esd
on: [pull_request]
jobs:
  esd:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: actions/cache@v4
        with: { path: .esd-cache, key: "esd-${{ hashFiles('**/*.cs', '**/*.py', '**/*.ts') }}", restore-keys: esd- }
      - run: pipx install esd-cli               # the tool this blueprint describes
      - run: esd index --cache .esd-cache
      - run: esd check --format sarif -o esd.sarif
      - run: esd diff origin/${{ github.base_ref }}...HEAD --render changed --comment
      - uses: github/codeql-action/upload-sarif@v3
        if: always()
        with: { sarif_file: esd.sarif }
```

The editor extension serves the same index over LSP:

- A CodeLens above each function: `ESD · W E · 1 hazard`.
- Hover on a field: its writers, readers and holders.
- A side panel that renders the ESD of the function under the cursor and highlights the step for the current line, through `data-loc` (section 15.4).
- A command to open the component neighbourhood.

While the panel is open it updates on save, so the diagram is always the code as it stands.

### 20.8 Examples of rules catching code

**C#: randomness in the simulation.**

```csharp
public static Entity Step(Entity e, Input input)
{
    if (UnityEngine.Random.value < e.CritChance) e.Damage *= 2;   // N
    return e;
}
```

`sim-is-deterministic` fails: `Step` is in `context:simulation`, and the rules mark `UnityEngine.Random.*` as `N`. The fix is to draw from a seeded generator stored in the snapshot, whose rule is `M` on `SceneManager._rng` rather than `N`. The effect signature then also shows that the RNG is state that must be rolled back.

**Python: the planner retained.** `AuditSystem.collect` from section 18.8 fails `planner-not-retained`, at the assignment `self.last_planner = planner`. The report links to the component neighbourhood where the teal `◆ holds` edge appears.

**TypeScript: lost update in a handler.** `WalletService.debit` from section 11.2, placed under `Shop.Handlers`, fails `handlers-safe` with `exposure (lost_update)` on `wallets`, and `unobserved_future` on `publish`. After the atomic `UPDATE` fix, the exposure disappears. The `effect_signature` diff then shows one `R` fewer, which is the intended change.

**C#: a new writer of entities.** A `DebugConsole` command that sets `_scene.Entities[id].Position` fails `entities-single-owner` even though it runs on the main thread. The rule is about ownership, not threads. It also fails `view-never-writes-sim` if `DebugConsole` is matched by `context:view`.

### 20.9 The same constraints in cdec

In cdec, every constraint in section 20.4 becomes a rule type in `.cdec/rules.yaml`, run by `cdec check` and reported with one exit code. The rule types use cdec's existing schema: `id`, `type`, `severity`, an optional `scope` and `ignore`, selectors with `match_any_glob` semantics, and a `message` template. Findings come from a new `effects` engine and get `E-` keys, so they flow through `cdec exceptions`, the ratchet, the web app and the MCP server like the existing V-, F-, L- and R- keys.

| Section 20.4 | cdec `type:` | Main options | Waivable |
| --- | --- | --- | --- |
| `forbid_effects` | `forbidden-effects` | `in`, `effects`, `min_resolution` | Yes |
| `forbid_hazards` | `forbidden-hazards` | `in`, `hazards` | Yes |
| `forbid_edges` | `forbidden-interactions` | `from`, `to`, `kinds` | Yes |
| `forbid_overlays` | `context-boundaries` | `forbid_overlays`, `contexts` | Yes |
| `writers_only` | `writers-only` | `lane`, `allow` | Yes |
| `max_writers` | `max-writers` | `lane`, `max` | Yes |
| `forbid_escapes` | `no-retained-escape` | `of`, `escape` | Yes |
| `require_guard` | `require-guard` | `lane`, `guard`, `strength` | Yes |
| `effect_signature: locked` | `effect-signature-lock` | `targets` | No: re-baselined like `implementation-locks` |
| `max_steps` | `max-spine-steps` | `in`, `max` | Yes |

Execution contexts are declared in a `contexts:` block in the settings part of `rules.yaml`, or with `@context` tags. Tags win where both apply.

```yaml
# .cdec/rules.yaml (settings and rules, above the marker line)
contexts:
  simulation: ["Game.SceneManager.**", "Game.Systems.**"]
  view:       ["Game.View.**"]
  network:    { match: ["Net.**"], multiplicity: "1" }

rules:
  - id: sim-is-deterministic
    type: forbidden-effects
    severity: error
    in: ["context:simulation"]
    effects: [N]
    message: Simulation code must not read clocks, randomness or unordered collections.

  - id: view-never-writes-sim
    type: forbidden-interactions
    severity: error
    from: ["context:view"]
    to:   ["context:simulation"]
    kinds: [W, M]

  - id: entities-single-owner
    type: writers-only
    severity: error
    lane: Game.SceneManager._entities
    allow: ["Game.SceneManager.**", "Game.Systems.**"]

  - id: no-unguarded-cross-context-writes
    type: context-boundaries
    severity: error
    forbid_overlays: [unguarded_write]

  - id: tick-behaviour-frozen
    type: effect-signature-lock
    severity: error
    targets: ["Game.SceneManager.Tick"]
```

The report uses cdec's format, with a pointer to the diagram that explains the finding:

```text
[view-never-writes-sim] (error)
  - [E-7C1F09A2] Game.View.DamageNumbers.Show — Game/View/DamageNumbers.cs:42: writes
    Game.SceneManager._entities (M) across view → simulation. Diagram: cdec esd
    Game.View.DamageNumbers.Show --focus s4

Summary: 1 error(s), 0 warning(s).
```

The standalone CLI of section 20.3 maps onto cdec commands:

| Section 20.3 | cdec |
| --- | --- |
| `esd index` | Implicit: `cdec check` and `cdec ui` build and reuse the cache |
| `esd show` | `cdec esd <qualified-name> [-o file.svg]`, and the Diagrams page |
| `esd components` | `cdec components --scope <scope> [-o file.svg]` |
| `esd who-writes`, `who-holds` | `cdec effects who-writes <lane>`, `cdec effects who-holds <type>` |
| `esd explain` | `cdec explain <key>` |
| `esd check` | `cdec check` (`--format json`, `--json-out`) |
| `esd diff` | `cdec check --base-ref <ref>`: effect-signature and interaction changes appear as findings of the diff-scope rules |
| `esd export --site` | Saved views in the web app; a static export is an open question for the maintainers |

CI needs no new step: the existing `cdec check --base-ref origin/<base>` job runs the effects engine with the others.

## 21. Solution architecture view

The solution architecture view is the top of the zoom stack: containers (deployable units), data stores, topics and external systems, and the relations between them. Most of it is derived from code, configuration and deployment files. Only the decisions are declared: which relations are allowed, who owns which data, and how things are named and grouped. A committed baseline of the derived view turns every architectural change into a reviewed diff, the same way `effect-signature-lock` does for one function.

### 21.1 Levels

| Level | Shows | Source |
| --- | --- | --- |
| System context | Systems, users, external services | Declared, plus external systems derived from SDK clients and outbound hosts |
| Containers | Services, apps, jobs, databases, topics, with technology and multiplicity | Derived from build and deployment files, checked against the declared layer |
| Components | Section 19 | Derived from the effect index |
| Code | ESDs | Derived from the AST |

The container level is where the declared and derived models meet. A derived relation that is not declared is drift in the code. A declared relation that is never derived or observed is drift in the documentation.

### 21.2 What is derived, and from where

| Element | Derived from |
| --- | --- |
| Container | Each executable entry point: an ASP.NET or generic host `Program.cs`, an ASGI or WSGI app, a Node `main`, a Unity build target, a scheduled job; enriched by Dockerfiles, Helm charts, Kubernetes manifests, compose files and Terraform |
| Multiplicity | Replica counts, autoscaling bounds, worker and consumer counts in deployment files; it feeds `×N` into the analyses of section 6 |
| Data store | Infrastructure code (a Postgres resource, a Redis cache) joined to resource lanes through connection configuration |
| Topic or queue | Broker resources and the topic names in producer and consumer rules |
| Asynchronous relation | A producer's `E` on `kafka.orders` matched to a consumer's `R` on the same topic in another container |
| Synchronous relation | An HTTP or gRPC client call matched to a server route: routes from framework registrations (FastAPI decorators, ASP.NET attribute routing, Express routers) or OpenAPI and protobuf files; base URLs from config, environment files or Kubernetes service names |
| External system | SDK clients and outbound hosts (the Stripe SDK, `api.stripe.com`) |
| Edge detail | Effect kinds, sync or async, guarantees, and the hazards of section 13 rolled up from the component view |

Traces (section 14) fill what static analysis cannot resolve: URLs assembled at run time, service discovery, feature-flagged paths. They also confirm which derived relations carry traffic.

### 21.3 What stays declared

- **Intent:** which relations are allowed, as opposed to merely present.
- **Grouping and names:** bounded contexts, business capabilities, system names.
- **Ownership:** owning teams, and data ownership ("only Payments writes `payments`").
- **Rationale and lifecycle:** why a relation exists, links to decision records, and what is planned or deprecated.
- **Actors:** users and partner organisations, beyond what ingress and authentication config imply.

The declared layer is small, and it compiles into constraints. Every declared relation is an allowed container edge, everything else between containers is forbidden by default, and data ownership generates `writers-only` rules.

### 21.4 Workflow: derive, pin, diff

1. **Derive.** Generate the full context and container model from code, configuration, infrastructure and, optionally, traces.
2. **Pin.** Review it once, add the declared layer, and commit the result as the architecture baseline. In cdec this is part of the reference model.
3. **Diff.** Every pull request re-derives the view and compares it with the baseline. A new service-to-service relation, a new writer of a data store or a new external dependency appears as an architecture finding (an R-key in cdec). Approving it updates the baseline in the same pull request; otherwise the code is fixed.

Nobody maintains the diagram, only the decisions. The diagram is always generated, and an architectural change cannot land without a reviewed decision.

### 21.5 IR

```typescript
export interface ArchitectureModel {
  version: "0.1";
  systems: { id: string; label: string; external: boolean; owner?: string }[];
  containers: {
    id: string; label: string; system: string;
    technology?: string;                 // "FastAPI", "ASP.NET Core", "PostgreSQL 16"
    kind: "service" | "app" | "job" | "store" | "topic" | "external";
    multiplicity?: "1" | "N" | "?";
    sources: Loc[];                      // entry points, manifests, infrastructure files
    components?: string[];               // canonical component ids (section 19.5)
  }[];
  relations: {
    from: string; to: string;
    style: "sync" | "async" | "data";
    kinds: ("R" | "W" | "E" | "calls")[];
    via?: string;                        // route, topic or table
    declared: boolean;
    derived: boolean;
    observed?: boolean;
    evidence: { esd: string; step: string; provenance: Provenance }[];
    hazards?: string[];                  // rolled up from section 13
  }[];
}
```

### 21.6 Example: an order platform

The system has three services, Postgres and Kafka. `Orders` (FastAPI, 4 replicas) writes `orders` and emits `OrderPlaced`. `Payments` (ASP.NET Core, 2 replicas) consumes `OrderPlaced`, calls Stripe, and writes `payments`. `Notifications` (Node, 1 replica) is declared as a consumer of the `payments` topic.

| Relation | Style | Declared | Derived | Finding |
| --- | --- | --- | --- | --- |
| Orders → `orders` table | data, W | Yes | Yes | (none) |
| Orders → Kafka `orders` | async, E | Yes | Yes | Dual write rolled up from `OrderService.place` (section 13.3) |
| Payments → Kafka `orders` | async, R | Yes | Yes | (none) |
| Payments → Stripe | sync | Yes | Yes | (none) |
| Payments → `payments` table | data, W | Yes | Yes | (none) |
| Payments → `orders` table | data, W | No | Yes | Undeclared relation; also breaks the declared ownership "only Orders writes `orders`" |
| Notifications → Kafka `payments` | async, R | Yes | No | Stale: declared but not derived; the consumer was removed in a previous release |

One pull request in which `PaymentsConsumer` started updating `orders.status` directly produces the undeclared relation. The author either reverts it, or proposes a declared change with an owner's approval. In both cases the change is visible in the pull request that introduced it.
