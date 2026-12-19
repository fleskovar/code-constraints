# code-constraints Rule & Constraint Catalogue

Every constraint the tool can enforce, in one place. This is the reference a developer
reaches for when writing `.cdec/rules.yaml`, and the menu an architect reads when deciding
which laws are worth encoding.

For the guided, step-by-step introduction see the **[Tutorial](TUTORIAL.md)**; for command
flags and file formats see the **[CLI reference](CLI_REFERENCE.md)**. This document is the
catalogue only — what each constraint means, how to configure it, and what passing and
failing code look like.

> **Paths.** A project has one folder for each codebase: `.cdec/<name>/`. This document writes
> `.cdec/rules.yaml` for the `rules.yaml` of the codebase, and the same for each other file of
> `.cdec/`. A project with one codebase and no `.cdec/project.yaml` has these files directly in
> `.cdec/`. See [Codebases](CLI_REFERENCE.md#30-codebases).

---

## Contents

| § | Section | Configured in |
|---|---|---|
| [1](#1--configured-rules-cdecrulesyaml) | **Configured rules** — the `type:` values for `rules.yaml` | `.cdec/rules.yaml` |
| [1.1](#11-structural-drift) | Structural drift — `no-new-classes`, `new-class-constraints`, `no-removed-classes`, `frozen-members`, `frozen-rules` | |
| [1.2](#12-dependency--layering) | Dependency & layering — `forbidden-references`, `forbidden-package-references`, `no-cyclic-package-dependencies`, `layer-dependencies` | |
| [1.3](#13-shape--complexity) | Shape & complexity — `dangling-classes`, `subclass-naming`, `max-class-fanout` | |
| [2](#2--source-level-constraint-tags) | **Constraint tags** — decorators/attributes written in the code | source |
| [2.T](#traits-in-rulesyaml) | **Traits in rules.yaml** — the same tags given by glob, their origins, and conflicts (`T-`) | `.cdec/rules.yaml` |
| [3](#3--the-reference-gate) | **The reference gate** — `reference-architecture`: freeze the whole public shape | `.cdec/rules.yaml` + `reference.xmi` |
| [4](#4--implementation-locks) | **Implementation locks** — `implementation-locks`: freeze a body byte-for-meaning | `.cdec/rules.yaml` |
| [5](#5--escape-hatches--suppression) | Escape hatches & suppression | |
| [6](#6--choosing-the-right-mechanism) | Choosing the right mechanism | |
| [7](#7--abstraction-candidates) | **Abstraction candidates** — `abstraction-candidates`: code that does the same job | `.cdec/rules.yaml` |
| [8](#8--behavioural-rules-the-effects-engine) | **Behavioural rules** — what code *does*: `forbidden-effects`, `effect-signature-lock`, hazards (`forbidden-hazards`, `require-guard`, `max-spine-steps`), the component view (`forbidden-interactions`, `max-writers`, `context-boundaries`), owner state (`writers-only`, `no-retained-escape`, `@owns`, `@invariant`), traces (`trace-agreement`, `cdec traces`), `analysis: effects`, `cdec esd`, `cdec components`, `cdec explain`, `.cdec/effects.yaml` | `.cdec/rules.yaml` + `.cdec/effects.yaml` |
| [9](#9--solution-architecture) | **Solution architecture** — `architecture`: containers, stores, topics and external systems derived from the repository, against the declared layer and a baseline; `cdec architecture` | `.cdec/rules.yaml` + `.cdec/architecture.yaml` |

---

## The enforcement mechanisms

Constraints are enforced by five **decoupled** engines. They share the tag *catalogue* and
nothing else — knowing which engine owns a constraint tells you what it can and cannot see.

Every one of them is reached the same way: a `type:` in `.cdec/rules.yaml`, run by
`cdec check`. The engines stay separate underneath; the rule types are thin adapters over
them, so one command gives one report without coupling four different analyses.

| Engine | `type:` | Question it answers | Reads method bodies? | Needs a baseline? | Key |
|---|---|---|---|---|---|
| **A — drift & shape** | the twelve model rules | "Did the architecture drift, and does it obey the laws we wrote down?" | No (model only) | For `scope: diff` rules | `V-` |
| **B — conformance** | `tag-conformance` | "Does the code actually obey its tags right now?" | Yes | No | `F-` |
| **C — freeze** | `implementation-locks` | "Did this specific implementation change at all?" | Yes (digests them) | The `locks:` ledger | `L-` |
| **D — reference gate** | `reference-architecture` | "Did *anything* about the public shape change?" | No (model only) | `reference.xmi` | `R-` |
| **E — behaviour** | `forbidden-effects`, `effect-signature-lock`, `forbidden-hazards`, `require-guard`, `max-spine-steps`, `forbidden-interactions`, `max-writers`, `context-boundaries`, `writers-only`, `no-retained-escape`, `trace-agreement` (§8) | "What does this code *do* — which state, resources and messages does it touch, directly or through any callee?" | Yes (infers effect summaries) | No | `E-` |

`architecture` (§9) gates the solution architecture the way D gates the public shape: it
derives the view through E's effect summaries, pins it in `architecture.json`, and keys
its issues as `R-`.

A trait that the code and `.cdec/rules.yaml` declare with different options is reported
under its own prefix, `T-`, and cannot be excepted: see
[Traits in rules.yaml](#traits-in-rulesyaml).

A fifth engine is advisory: `abstraction-candidates` (§7) reads the bodies and reports code
that does the same job. Its issues key as `V-`, from the two qualified names.

The key prefix names the engine, not the command, so an exception recorded before the CLI
was unified still resolves.

---

## Master index

| Constraint | Kind | Engine | Section |
|---|---|---|---|
| `no-new-classes` | rules.yaml | A | [1.1](#no-new-classes) |
| `new-class-constraints` | rules.yaml | A | [1.1](#new-class-constraints) |
| `no-removed-classes` | rules.yaml | A | [1.1](#no-removed-classes) |
| `frozen-members` | rules.yaml | A | [1.1](#frozen-members) |
| `frozen-rules` | rules.yaml | A | [1.1](#frozen-rules) |
| `forbidden-references` | rules.yaml | A | [1.2](#forbidden-references) |
| `forbidden-package-references` | rules.yaml | A | [1.2](#forbidden-package-references) |
| `no-cyclic-package-dependencies` | rules.yaml | A | [1.2](#no-cyclic-package-dependencies) |
| `layer-dependencies` | rules.yaml | A (reads `@layer`) | [1.2](#layer-dependencies) |
| `dangling-classes` | rules.yaml | A | [1.3](#dangling-classes) |
| `subclass-naming` | rules.yaml | A | [1.3](#subclass-naming) |
| `max-class-fanout` | rules.yaml | A | [1.3](#max-class-fanout) |
| `@layer` / `[Layer]` | tag | A | [2.1](#layer) |
| `@sealed` / `[Sealed]` | tag | B (structural) | [2.2](#sealed) |
| `@immutable` / `[Immutable]` | tag | B (body) | [2.3](#immutable) |
| `@stateless` / `[Stateless]` | tag | B (structure and body) | [2.4](#stateless) |
| `stateless-classes` | rules.yaml | B (structure and body) | [2.4](#stateless-classes) |
| `@factory` / `[Factory]` | tag | B (body) | [2.5](#factory) |
| `@no_instantiation` / `[NoInstantiation]` | tag | B (body) | [2.6](#no-instantiation) |
| `@no_side_effects` / `[NoSideEffects]` | tag | B with `analysis: effects`; drift only otherwise | [2.7](#no-side-effects) |
| `@locked` / `[Locked]` | tag | C | [2.8](#locked) |
| `tag-conformance` | rules.yaml | B | [2](#2--source-level-constraint-tags) |
| `reference-architecture` | rules.yaml | D | [3](#3--the-reference-gate) |
| `implementation-locks` | rules.yaml | C | [4](#4--implementation-locks) |
| `targets:` globs | rules.yaml | C | [4](#4--implementation-locks) |
| `abstraction-candidates` | rules.yaml | abstraction engine | [7](#7--abstraction-candidates) |
| `forbidden-effects` | rules.yaml | E | [8](#forbidden-effects) |
| `effect-signature-lock` | rules.yaml (+ `effect_locks:` ledger) | E | [8](#effect-signature-lock) |
| `forbidden-hazards` | rules.yaml | E | [8](#forbidden-hazards) |
| `require-guard` | rules.yaml | E | [8](#require-guard) |
| `max-spine-steps` | rules.yaml | E | [8](#max-spine-steps) |
| `forbidden-interactions` | rules.yaml | E | [8](#forbidden-interactions) |
| `max-writers` | rules.yaml | E | [8](#max-writers) |
| `context-boundaries` | rules.yaml | E | [8](#context-boundaries) |
| `writers-only` | rules.yaml | E | [8](#writers-only) |
| `no-retained-escape` | rules.yaml | E | [8](#no-retained-escape) |
| `trace-agreement` | rules.yaml (+ OTLP/JSON traces) | E | [8](#trace-agreement) |
| `tag-conformance` `analysis: effects` | rules.yaml option | B, via E's summaries | [8](#analysis-effects-tag-conformance-on-effect-summaries) |
| `@pure` / `[Pure]` | tag | B (effects) | [8](#pure) |
| `@effects` / `[Effects]` | tag | B (effects) | [8](#effects) |
| `@spine` / `[Spine]` | tag | B (effects); with `locked`, E | [8](#spine) |
| `spine-lock` | rules.yaml (+ `spine_locks:` ledger) | E | [8](#spine-lock) |
| `@context`, `@multiplicity` | tag | captured; read by behavioural rules | [8](#context-multiplicity-owns-invariant) |
| `@owns`, `@invariant` | tag | B (effects) | [8](#context-multiplicity-owns-invariant) |
| `architecture` | rules.yaml (+ `architecture.yaml`) | D (derived through E) | [9](#architecture) |

---

## Test coverage — the human-readable case folders

Every constraint below is pinned by at least one **human-readable case folder** under
[`tests/cases/`](../tests/cases/README.md): a real source tree, an expected-findings file,
and a `README.md` whose walkthrough derives the second from the first by hand. Each ✓ links
to that walkthrough — the fastest way to see exactly what a rule does to real code and why.

The matrix is **capability-targeted**, not a full cross-product. The twelve model rules run
on the language-agnostic `Project` model, so their logic is proven once (Python + C#) and the
five other parsers are covered on the rules that actually stress their reference graph —
`forbidden-package-references`, `dangling-classes`, `subclass-naming`, and (for the tag
languages) `layer-dependencies` and `frozen-rules`. The tag engines (B and C) are covered on
every language that has tags; the reference gate (D) on all seven. A `—` therefore means
"this rule's behaviour is proven in another language and this parser is exercised elsewhere",
not "untested".

A case id is its folder path, `engine/constraint/language` — e.g.
`check/subclass-naming/python`. That triple is unique, so single-case constraints need no
further segment; `lock/locked` is the one constraint with several cases per language and
keeps a short variant named after the violation kind it proves
(`changed`, `reformat`, `unlocked`, `missing`, `removed`, `glob`). The Python and C# cases
of `immutable`, `factory` and `no-instantiation` have two variants, `heuristic` and
`effects`, one per `tag-conformance` analysis. The `stateless` cases carry one variant per
mode (`strict`, `constants`, `init`), plus `deep` and `effects`. The behavioural engine's cases live under
`effects/`.

Run them with `make test-cases`, one with
`make test-case CASE=<id>`, or under a debugger with `make debug-case CASE=<id>` (or the
"Debug one case folder" VS Code launch configuration). Adding a case is adding a folder —
`tests/test_case_folders.py` discovers them from disk.

| Constraint | Engine | Py | C# | Odin | Lua | Jul | TS | Svelte |
|---|---|---|---|---|---|---|---|---|
| [`no-new-classes`](#no-new-classes) | A | [✓](../tests/cases/check/no-new-classes/python/README.md) | [✓](../tests/cases/check/no-new-classes/csharp/README.md) | — | — | — | — | — |
| [`new-class-constraints`](#new-class-constraints) | A | [✓](../tests/cases/check/new-class-constraints/python/README.md) | [✓](../tests/cases/check/new-class-constraints/csharp/README.md) | — | — | — | — | — |
| [`no-removed-classes`](#no-removed-classes) | A | [✓](../tests/cases/check/no-removed-classes/python/README.md) | [✓](../tests/cases/check/no-removed-classes/csharp/README.md) | — | — | — | — | — |
| [`frozen-members`](#frozen-members) | A | [✓](../tests/cases/check/frozen-members/python/README.md) | [✓](../tests/cases/check/frozen-members/csharp/README.md) | — | — | — | — | — |
| [`frozen-rules`](#frozen-rules) | A | [✓](../tests/cases/check/frozen-rules/python/README.md) | [✓](../tests/cases/check/frozen-rules/csharp/README.md) | [✓](../tests/cases/check/frozen-rules/odin/README.md) | [✓](../tests/cases/check/frozen-rules/lua/README.md) | [✓](../tests/cases/check/frozen-rules/julia/README.md) | — | — |
| [`forbidden-references`](#forbidden-references) | A | [✓](../tests/cases/check/forbidden-references/python/README.md) | [✓](../tests/cases/check/forbidden-references/csharp/README.md) | — | — | — | — | — |
| [`forbidden-package-references`](#forbidden-package-references) | A | [✓](../tests/cases/check/forbidden-package-references/python/README.md) | [✓](../tests/cases/check/forbidden-package-references/csharp/README.md) | [✓](../tests/cases/check/forbidden-package-references/odin/README.md) | [✓](../tests/cases/check/forbidden-package-references/lua/README.md) | [✓](../tests/cases/check/forbidden-package-references/julia/README.md) | [✓](../tests/cases/check/forbidden-package-references/typescript/README.md) | [✓](../tests/cases/check/forbidden-package-references/svelte/README.md) |
| [`no-cyclic-package-dependencies`](#no-cyclic-package-dependencies) | A | [✓](../tests/cases/check/no-cyclic-package-dependencies/python/README.md) | [✓](../tests/cases/check/no-cyclic-package-dependencies/csharp/README.md) | — | — | — | — | — |
| [`layer-dependencies`](#layer-dependencies) | A | [✓](../tests/cases/check/layer-dependencies/python/README.md) [✓ sub-layers](../tests/cases/check/layer-dependencies/python-sub-layers/README.md) | [✓](../tests/cases/check/layer-dependencies/csharp/README.md) | [✓](../tests/cases/check/layer-dependencies/odin/README.md) | [✓](../tests/cases/check/layer-dependencies/lua/README.md) | [✓](../tests/cases/check/layer-dependencies/julia/README.md) | — | — |
| [`dangling-classes`](#dangling-classes) | A | [✓](../tests/cases/check/dangling-classes/python/README.md) | [✓](../tests/cases/check/dangling-classes/csharp/README.md) | [✓](../tests/cases/check/dangling-classes/odin/README.md) | [✓](../tests/cases/check/dangling-classes/lua/README.md) | [✓](../tests/cases/check/dangling-classes/julia/README.md) | [✓](../tests/cases/check/dangling-classes/typescript/README.md) | [✓](../tests/cases/check/dangling-classes/svelte/README.md) |
| [`subclass-naming`](#subclass-naming) | A | [✓](../tests/cases/check/subclass-naming/python/README.md) | [✓](../tests/cases/check/subclass-naming/csharp/README.md) | [✓](../tests/cases/check/subclass-naming/odin/README.md) | [✓](../tests/cases/check/subclass-naming/lua/README.md) | [✓](../tests/cases/check/subclass-naming/julia/README.md) | [✓](../tests/cases/check/subclass-naming/typescript/README.md) | [✓](../tests/cases/check/subclass-naming/svelte/README.md) |
| [`max-class-fanout`](#max-class-fanout) | A | [✓](../tests/cases/check/max-class-fanout/python/README.md) | [✓](../tests/cases/check/max-class-fanout/csharp/README.md) | — | — | — | — | — |
| [`sealed`](#sealed) | B | [✓](../tests/cases/enforce/sealed/python/README.md) | [✓](../tests/cases/enforce/sealed/csharp/README.md) | [✓](../tests/cases/enforce/sealed/odin/README.md) | [✓](../tests/cases/enforce/sealed/lua/README.md) | [✓](../tests/cases/enforce/sealed/julia/README.md) | — | — |
| [`immutable`](#immutable) | B | [✓ heuristic](../tests/cases/enforce/immutable/python/heuristic/README.md) [✓ effects](../tests/cases/enforce/immutable/python/effects/README.md) | [✓ heuristic](../tests/cases/enforce/immutable/csharp/heuristic/README.md) [✓ effects](../tests/cases/enforce/immutable/csharp/effects/README.md) | [✓](../tests/cases/enforce/immutable/odin/README.md) | [✓](../tests/cases/enforce/immutable/lua/README.md) | [✓](../tests/cases/enforce/immutable/julia/README.md) | — | — |
| [`stateless`](#stateless) | B | [✓ strict](../tests/cases/enforce/stateless/python/strict/README.md) [✓ constants](../tests/cases/enforce/stateless/python/constants/README.md) [✓ init](../tests/cases/enforce/stateless/python/init/README.md) [✓ deep](../tests/cases/enforce/stateless/python/deep/README.md) [✓ effects](../tests/cases/enforce/stateless/python/effects/README.md) | [✓ strict](../tests/cases/enforce/stateless/csharp/strict/README.md) [✓ constants](../tests/cases/enforce/stateless/csharp/constants/README.md) [✓ init](../tests/cases/enforce/stateless/csharp/init/README.md) [✓ deep](../tests/cases/enforce/stateless/csharp/deep/README.md) [✓ effects](../tests/cases/enforce/stateless/csharp/effects/README.md) | [✓ strict](../tests/cases/enforce/stateless/odin/strict/README.md) [✓ init](../tests/cases/enforce/stateless/odin/init/README.md) [✓ deep](../tests/cases/enforce/stateless/odin/deep/README.md) | [✓ strict](../tests/cases/enforce/stateless/lua/strict/README.md) [✓ init](../tests/cases/enforce/stateless/lua/init/README.md) [✓ deep](../tests/cases/enforce/stateless/lua/deep/README.md) | [✓ strict](../tests/cases/enforce/stateless/julia/strict/README.md) [✓ init](../tests/cases/enforce/stateless/julia/init/README.md) [✓ deep](../tests/cases/enforce/stateless/julia/deep/README.md) | [✓ strict](../tests/cases/enforce/stateless/typescript/strict/README.md) [✓ constants](../tests/cases/enforce/stateless/typescript/constants/README.md) [✓ deep](../tests/cases/enforce/stateless/typescript/deep/README.md) [✓ effects](../tests/cases/enforce/stateless/typescript/effects/README.md) | — |
| [`stateless-classes`](#stateless-classes) | B | [✓](../tests/cases/check/stateless-classes/python/README.md) | [✓](../tests/cases/check/stateless-classes/csharp/README.md) | — | — | — | — | — |
| [`factory`](#factory) | B | [✓ heuristic](../tests/cases/enforce/factory/python/heuristic/README.md) [✓ effects](../tests/cases/enforce/factory/python/effects/README.md) | [✓ heuristic](../tests/cases/enforce/factory/csharp/heuristic/README.md) [✓ effects](../tests/cases/enforce/factory/csharp/effects/README.md) | [✓](../tests/cases/enforce/factory/odin/README.md) | [✓](../tests/cases/enforce/factory/lua/README.md) | [✓](../tests/cases/enforce/factory/julia/README.md) | — | — |
| [`no-instantiation`](#no-instantiation) | B | [✓ heuristic](../tests/cases/enforce/no-instantiation/python/heuristic/README.md) [✓ effects](../tests/cases/enforce/no-instantiation/python/effects/README.md) | [✓ heuristic](../tests/cases/enforce/no-instantiation/csharp/heuristic/README.md) [✓ effects](../tests/cases/enforce/no-instantiation/csharp/effects/README.md) | [✓](../tests/cases/enforce/no-instantiation/odin/README.md) | [✓](../tests/cases/enforce/no-instantiation/lua/README.md) | [✓](../tests/cases/enforce/no-instantiation/julia/README.md) | — | — |
| [`no-side-effects`](#no-side-effects) | B (effects) | [✓](../tests/cases/enforce/no-side-effects/python/effects/README.md) | [✓](../tests/cases/enforce/no-side-effects/csharp/effects/README.md) | — | — | — | — | — |
| [`pure`](#pure) | B (effects) | [✓](../tests/cases/enforce/pure/python/effects/README.md) | — | — | — | — | — | — |
| [`effects`](#effects) | B (effects) | [✓](../tests/cases/enforce/effects/python/effects/README.md) | — | — | — | — | — | — |
| [`forbidden-effects`](#forbidden-effects) | E | [✓](../tests/cases/effects/forbidden-effects/python/README.md) | [✓](../tests/cases/effects/forbidden-effects/csharp/README.md) | — | — | — | — | — |
| [`effect-signature-lock`](#effect-signature-lock) | E | [✓](../tests/test_esd.py) | ✓ | — | — | — | — | — |
| [`forbidden-hazards`](#forbidden-hazards) | E | [✓ collector](../tests/cases/effects/forbidden-hazards/python/collector/README.md) [✓ wallet](../tests/cases/effects/forbidden-hazards/python/wallet/README.md) | [✓ collector](../tests/cases/effects/forbidden-hazards/csharp/collector/README.md) [✓ rollback](../tests/cases/effects/forbidden-hazards/csharp/rollback/README.md) [✓ fixed](../tests/cases/effects/forbidden-hazards/csharp/rollback-fixed/README.md) | — | — | — | — | — |
| [`require-guard`](#require-guard) | E | [✓](../tests/cases/effects/require-guard/python/README.md) | — | — | — | — | — | — |
| [`max-spine-steps`](#max-spine-steps) | E | [✓](../tests/cases/effects/max-spine-steps/python/README.md) | — | — | — | — | — | — |
| [`forbidden-interactions`](#forbidden-interactions) | E | [✓](../tests/cases/effects/forbidden-interactions/python/README.md) | — | — | — | — | — | — |
| [`max-writers`](#max-writers) | E | [✓](../tests/cases/effects/max-writers/python/README.md) | — | — | — | — | — | — |
| [`context-boundaries`](#context-boundaries) | E | — | [✓](../tests/cases/effects/context-boundaries/csharp/README.md) | — | — | — | — | — |
| [`writers-only`](#writers-only) | E | — | [✓](../tests/cases/effects/writers-only/csharp/README.md) | — | — | — | — | — |
| [`no-retained-escape`](#no-retained-escape) | E | [✓](../tests/cases/effects/no-retained-escape/python/README.md) | — | — | — | — | — | — |
| [`trace-agreement`](#trace-agreement) | E | [✓ wallet-traced](../tests/cases/effects/trace-agreement/python/wallet-traced/README.md) | — | — | — | — | — | — |
| [`owns` / `invariant`](#context-multiplicity-owns-invariant) | B (effects) | [✓](../tests/test_behaviour_views.py) | — | — | — | — | — | — |
| [`locked`](#locked) | C | [✓](../tests/cases/lock/locked/python/changed/README.md) [✓](../tests/cases/lock/locked/python/glob/README.md) [✓](../tests/cases/lock/locked/python/missing/README.md) [✓](../tests/cases/lock/locked/python/reformat/README.md) [✓](../tests/cases/lock/locked/python/removed/README.md) [✓](../tests/cases/lock/locked/python/unlocked/README.md) | [✓](../tests/cases/lock/locked/csharp/changed/README.md) [✓](../tests/cases/lock/locked/csharp/reformat/README.md) [✓](../tests/cases/lock/locked/csharp/unlocked/README.md) | [✓](../tests/cases/lock/locked/odin/changed/README.md) [✓](../tests/cases/lock/locked/odin/reformat/README.md) | [✓](../tests/cases/lock/locked/lua/changed/README.md) [✓](../tests/cases/lock/locked/lua/reformat/README.md) | [✓](../tests/cases/lock/locked/julia/changed/README.md) [✓](../tests/cases/lock/locked/julia/reformat/README.md) | — | — |
| [`reference-gate`](#3--the-reference-gate) | D | [✓](../tests/cases/reference/gate/python/README.md) | [✓](../tests/cases/reference/gate/csharp/README.md) | [✓](../tests/cases/reference/gate/odin/README.md) | [✓](../tests/cases/reference/gate/lua/README.md) | [✓](../tests/cases/reference/gate/julia/README.md) | [✓](../tests/cases/reference/gate/typescript/README.md) | [✓](../tests/cases/reference/gate/svelte/README.md) |
| [`architecture`](#architecture) | D (through E) | [✓ order-platform, polyglot: Python, C# and TypeScript](../tests/cases/architecture/architecture/polyglot/order-platform/README.md) | ✓ | — | — | — | ✓ | — |

> **Legend.** Engine A = the model rules, B = `tag-conformance`, C = `implementation-locks`,
> D = `reference-architecture`. All four run in `cdec check`. The `locked` row carries
> several cases per language because the five lock *violation kinds* (`changed`, `missing`,
> `removed`, `unlocked`, `algo-mismatch`) and the "reformatting is invisible" guarantee each
> need their own proof.

---

# 1 · Configured rules (`.cdec/rules.yaml`)

## 1.0 Anatomy of a rule entry

Every entry in `rules.yaml` accepts the same six common fields; anything else on the entry
is passed through as a rule-specific option.

```yaml
rules:
  - id: catalog-is-a-leaf-package          # unique, stable — groups the report
    type: forbidden-package-references     # which rule implementation to run
    severity: error                        # error | warning | off
    scope: snapshot                        # diff | snapshot (each type has a default)
    message: |                             # supports {placeholders} + block scalars
      Layering violation: '{source}' must not depend on '{target}'.
    ignore:                                # qualified-name globs exempted from this rule
      - "catalog.legacy.**"
    from: ["catalog"]                      # ← rule-specific options from here down
    to:   ["orders", "users"]
```

| Field | Meaning |
|---|---|
| `id` | Unique and stable. Violations are recorded in the `exceptions:` list under this id, so renaming an id discards its grandfathered suppressions. |
| `type` | The rule implementation. An unknown `type` is a hard config error listing the known ones. |
| `severity` | `error` fails the run at the default `--fail-on error`; `warning` reports without failing; `off` skips the entry entirely (it is never loaded). |
| `scope` | `diff` rules compare against a baseline and are **skipped with a note** — never silently passed — when no baseline is resolvable. `snapshot` rules evaluate the current model alone. |
| `message` | Free text printed when the rule fires, with `{placeholders}` substituted. Each rule's placeholders are listed in its entry below. A malformed placeholder falls back to the raw template rather than crashing. |
| `ignore` | Qualified-name globs. `*` matches anything including dots. `orders.**` matches `orders` itself and every descendant of it, so one glob covers a package and its sub-packages. |

> **YAML gotcha.** YAML 1.1 parses bare `off` as the boolean `false`. The loader coerces it
> back, so `severity: off` works — but quoting it (`severity: "off"`) is clearer.

### What counts as a "reference"

Six of these rules operate on the class-reference graph. A class **A references B** when any
of the following resolve to B:

- an **attribute type** on A (collection wrappers are unwrapped: `List<B>`, `B[]`,
  `dict[str, B]`, `Optional[B]` all resolve to B, and so do `B | None`, a quoted Python
  forward reference `'B'` and nested forms such as `Optional[list['B']]`; a union of two
  project classes, `B | C`, resolves to none);
- an **operation parameter or return type** on A;
- a **body-level dependency** recorded by the parser on A;
- a **base class** of A (matched by qualified name, falling back to short name).

Package-level edges are **derived** by aggregating class edges to their containing packages;
there is no separate import graph. Self-references and intra-package edges are dropped.

---

## 1.1 Structural drift

These five answer "did the shape change since we agreed on it?". All default to
`scope: diff` and need a baseline (`.cdec/reference.xmi`, `--reference`, or `--base-ref`).

---

### `no-new-classes`

**Fires when** a class exists in the current model but not in the baseline.

Use it on a frozen subsystem, a generated-code package, or a curated fixture set where every
new type should go through design review first. On most codebases it belongs at
`severity: warning` — it is a *signal*, not a law.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `ignore` | list of globs | `[]` | Qualified names exempt from the rule. |

**Placeholders:** `{qualified_name}`

```yaml
  - id: no-new-classes
    type: no-new-classes
    severity: warning
    scope: diff
    ignore:
      - "tests.**"
      - "**.conftest"
    message: |
      New class '{qualified_name}' appeared. New top-level types in this
      subsystem must be agreed in the design doc first — add it to
      target.json and run `cdec propose` before writing the code.
```

**✅ Passes** — adding a method to a class that already exists in the baseline:

```python
# orders/order.py
class Order:
    def total(self) -> float: ...
    def apply_discount(self, pct: float) -> None:   # new method, not a new class
        ...
```

**❌ Violates** — a new type appears:

```python
# orders/express.py
class ExpressOrder(Order):      # not present in .cdec/reference.xmi
    ...
```

```
[no-new-classes] (warning)
  - orders.ExpressOrder — orders/express.py:1: New class 'orders.ExpressOrder' appeared. New top-level types in this
      subsystem must be agreed in the design doc first — add it to
      target.json and run `cdec propose` before writing the code.

Summary: 0 error(s), 1 warning(s).
```

---

### `new-class-constraints`

**Fires when** a class that is not in the baseline does not extend an approved base, or does
not have the agreed modifiers.

`no-new-classes` stops each new type. This rule permits a new type that uses the building
blocks of the design. Use it when developers add features as subclasses of a known set of
classes, and each different kind of class needs a decision from the architect.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `bases` | glob or list of globs | — | The class must derive from a class that matches one glob. An indirect base through project classes counts. |
| `require_modifiers` | list of globs | `[]` | Each glob must match one modifier that the class declares. |
| `forbid_modifiers` | list of globs | `[]` | No glob may match a modifier that the class declares. |
| `ignore` | list of globs | `[]` | Qualified names exempt from the rule. |

Set one option or more. An entry with none of them is skipped with a note.

**Placeholders:** `{qualified_name}`, `{name}`, `{reason}` (the constraint that the class
breaks, for example `does not have the required modifier 'sealed'`)

**How `bases` matches.** A glob is matched against the base as the source writes it, its
short name, and the qualified name of the project class it resolves to. Thus `Notifier` and
`notifications.Notifier` find the same class. The walk follows project classes only: it
stops at a base from a framework or a library.

**What a modifier is.** A modifier is declaration text that the parser records on the class:

| Language | Modifiers | Examples |
|---|---|---|
| C# | The modifier keywords of the type declaration. | `public`, `internal`, `sealed`, `static`, `abstract`, `partial` |
| Python | The keywords of the class statement, as `name=value`. | `metaclass=ABCMeta`, `metaclass=abc.ABCMeta` |
| Odin, Lua, Julia, TypeScript, Svelte | None. | An entry with a modifier option is skipped with a note. |

The Python modifier is the declared keyword. A class that inherits its metaclass from a base
does not have a `metaclass=` modifier.

Each broken constraint is one violation with its own key, so an exception accepts one
deviation of one class.

```yaml
  - id: new-classes-use-the-building-blocks
    type: new-class-constraints
    severity: error
    scope: diff
    bases: ["Notifier", "notifications.Channel"]
    require_modifiers: ["sealed"]            # C#
    forbid_modifiers: ["partial"]
    ignore:
      - "Tests.**"
    message: |
      Class '{qualified_name}' {reason}. A new class in this subsystem
      extends Notifier or Channel and is sealed. Speak to the architect
      before you add a different building block.
```

For Python, constrain the metaclass with the same two options:

```yaml
    forbid_modifiers: ["metaclass=*"]            # a new class sets no metaclass
    require_modifiers: ["metaclass=*ABCMeta"]    # or: a new class is an ABC
```

**✅ Passes** — a new class that extends an approved base, directly or through a project
class, with the required modifier:

```csharp
public sealed class SmsNotifier : Notifier { }
public sealed class HtmlEmailNotifier : EmailNotifier { }   // EmailNotifier : Notifier
```

**❌ Violates** — a new class with no approved base, or without the modifier:

```csharp
public sealed class RetryPolicy { }              // extends nothing
public class PushNotifier : Notifier { }         // not sealed
```

```
[new-classes-use-the-building-blocks] (error)
  - Notifications.PushNotifier — Notifications/Push.cs:4: Class 'Notifications.PushNotifier' does not have the required modifier 'sealed'. A new class in this subsystem
      extends Notifier or Channel and is sealed. Speak to the architect
      before you add a different building block.
  - Notifications.RetryPolicy — Notifications/Retry.cs:4: Class 'Notifications.RetryPolicy' does not inherit from an approved base (Notifier, notifications.Channel). A new class in this subsystem
      extends Notifier or Channel and is sealed. Speak to the architect
      before you add a different building block.

Summary: 2 error(s), 0 warning(s).
```

A class of the baseline is not checked, so the rule can start on a codebase that does not
obey it. With `scope: snapshot` the rule checks each class and needs no baseline. Then put
the approved bases themselves in `ignore`.

---

### `no-removed-classes`

**Fires when** a class present in the baseline is gone from the current model. The mirror of
the rule above, and the practical way to protect API stability for downstream consumers.

Note this also fires on a **rename**, because matching is by qualified name — a rename is a
remove plus an add. That is usually what you want: renaming a published type *is* a breaking
change.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `ignore` | list of globs | `[]` | Qualified names exempt from the rule. |

**Placeholders:** `{qualified_name}`

```yaml
  - id: no-removed-classes
    type: no-removed-classes
    severity: error
    scope: diff
    message: |
      Class '{qualified_name}' was removed — a breaking change for anything
      importing it. Deprecate it for one release instead, or, if the removal
      is agreed, run `cdec check --automatic-exceptions reference` in this PR.
```

**✅ Passes** — the class stays, its internals change freely:

```python
class SmsNotifier(Notification):
    def send(self, message: str) -> None:
        self._gateway.publish(message)      # rewritten internals, same class
```

**❌ Violates** — the class is deleted or renamed:

```python
# notifications/sms.py — SmsNotifier renamed to TwilioNotifier
class TwilioNotifier(Notification):
    ...
```

```
[no-removed-classes] (error)
  - notifications.SmsNotifier: Class 'notifications.SmsNotifier' was removed — a breaking change for
      anything importing it. Deprecate it for one release instead, or, if the
      removal is agreed, run `cdec check --automatic-exceptions reference` in this PR.

Summary: 1 error(s), 0 warning(s).
```

(No file/line: a removed class exists only in the baseline, so there is no
current source location to point at.)

---

### `frozen-members`

**Fires when** an attribute or operation on a matched class is **added, removed, or
changed** relative to the baseline. This is how you protect a published contract: an
interface every downstream implementation must satisfy, a DTO other systems deserialise, an
abstract base class.

Members are matched by **signature** (`name:type` for attributes, `name(p:T,q:U):ret` for
operations). A parameter-list change therefore reports as a **removed + added pair**, not a
single "changed" — the old signature disappeared and a new one arrived.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `classes` | list of globs | `["*"]` | Which classes are frozen. |
| `members` | list of globs | `["*"]` | Which members, matched against **either** the bare name or the full signature. |
| `kinds` | list | `[attribute, operation]` | Restrict to one member kind. |
| `ignore` | list of globs | `[]` | Classes exempt from the rule. |

**Placeholders:** `{qualified_name}`, `{member}` (signature), `{kind}`, `{action}` (`added` | `removed` | `changed`)

```yaml
  # Variant A — freeze the whole public API surface.
  - id: freeze-public-api
    type: frozen-members
    severity: error
    scope: diff
    classes: ["myapp.api.**"]
    message: >
      Member '{member}' on '{qualified_name}' was {action}. The public API is
      frozen; bump the major version and update the design doc to change it.

  # Variant B — freeze only the methods of a named contract, letting fields churn.
  - id: lock-notification-abc
    type: frozen-members
    severity: error
    scope: diff
    classes: ["notifications.Notification"]
    kinds: [operation]
    members: ["send*"]
    message: |
      The {kind} '{member}' on '{qualified_name}' was {action}.
      Notification is a public contract — every concrete notifier must keep
      its signature stable. If downstream implementations were updated in
      lockstep, run `cdec check --automatic-exceptions reference` to accept the new baseline.
```

**✅ Passes** — a private helper attribute is added; `kinds: [operation]` does not match it,
and `members: ["send*"]` would not either:

```python
class Notification:
    _retries: int = 3                       # attribute — not covered by kinds
    def send(self, message: str) -> None: ...
```

**❌ Violates** — the contract method gains a parameter:

```python
class Notification:
    def send(self, message: str, urgent: bool) -> None: ...   # was send(message: str)
```

```
[lock-notification-abc] (error)
  - notifications.Notification — notifications/base.py:8: The operation 'send(message:str):None' on 'notifications.Notification' was removed.
      Notification is a public contract — every concrete notifier must keep
      its signature stable. …
  - notifications.Notification — notifications/base.py:8: The operation 'send(message:str,urgent:bool):None' on 'notifications.Notification' was added.
      Notification is a public contract — every concrete notifier must keep
      its signature stable. …

Summary: 2 error(s), 0 warning(s).
```

> **Blind spot.** `frozen-members` will *not* catch a `public` → `private` flip, a
> `static`/`abstract` modifier change, or a class-kind change — the diff engine matches on
> signature and does not compare modifiers. Use the [reference gate](#3--the-reference-gate)
> when you need those covered.

---

### `frozen-rules`

**Fires when** an architectural-rule **tag** recorded in the baseline is removed from, or
changed on, the same element in the current model.

This is the rule that closes the obvious loophole: without it, anyone whose change trips
`@immutable` or `@sealed` can just delete the tag and go green. `frozen-rules` makes
deleting the tag itself the violation.

A tag is satisfied only when an **identical** tag — same name, same positional args, same
keyword args — still exists on the element. Any parameter difference is reported as
`weakened`, including a *tightening*; the intent is that changing a constraint's parameters
is always a reviewable event.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `classes` | list of globs | `["*"]` | Which classes' tags are frozen (covers class-level and operation-level tags). |
| `ignore` | list of globs | `[]` | Classes exempt from the rule. |

**Scope must be `diff`** — it reads the tag set from the baseline model, which the diff
annotation alone does not carry.

**Placeholders:** `{qualified_name}`, `{rule}` (tag name), `{member}` (element the tag sits on), `{action}` (`removed` | `weakened`)

```yaml
  - id: freeze-architectural-tags
    type: frozen-rules
    severity: error
    scope: diff
    classes: ["orders.**"]
    message: |
      Architectural tag drift: '{rule}' on '{member}' of '{qualified_name}'
      was {action}. These tags encode deliberate design constraints
      (factory-only construction, immutability, sealing). Re-add the tag —
      or, if the constraint is genuinely being retired, run
      `cdec check --automatic-exceptions reference` so the decision is reviewable.
```

**✅ Passes** — the tags stay, the implementation changes:

```python
@immutable
@sealed
@layer("orders")
class Receipt:
    def __init__(self, total: float, lines: int) -> None:
        self.total = round(total, 2)      # changed behaviour, tags intact
        self.lines = lines
```

**❌ Violates** — `@sealed` deleted, and `@no_instantiation`'s allow-list edited:

```python
@immutable                                  # @sealed removed
@layer("orders")
class Receipt: ...

@no_instantiation(allow=["AuditEntry", "Receipt"])   # was allow=["AuditEntry"]
class CheckoutService: ...
```

```
[freeze-architectural-tags] (error)
  - orders.Receipt — orders/billing.py:31: Architectural tag drift: 'sealed' on 'orders.Receipt' of
      'orders.Receipt' was removed. These tags encode deliberate design
      constraints (factory-only construction, immutability, sealing). …
  - orders.CheckoutService — orders/billing.py:74: Architectural tag drift: 'no-instantiation' on 'orders.CheckoutService'
      of 'orders.CheckoutService' was weakened. …

Summary: 2 error(s), 0 warning(s).
```

---

## 1.2 Dependency & layering

The rules that keep the dependency graph pointing the way you designed it. All default to
`scope: snapshot` — they evaluate the current model and need no baseline.

---

### `forbidden-references`

**Fires when** a class matching `from` references a class matching `to`.

The precision instrument of the dependency rules: use it when the forbidden edge is between
specific *types* rather than whole packages — "nothing in the domain may touch the concrete
HTTP client", "the catalogue must never learn about customers".

| Option | Type | Default | Meaning |
|---|---|---|---|
| `from` | list of globs | — | Source classes. **Required** — the rule is a no-op if empty. |
| `to` | list of globs | — | Forbidden target classes. **Required.** |
| `ignore` | list of globs | `[]` | Applied to **both** ends: an ignored source or target suppresses the edge. |

Set `scope: diff` to only check classes that were added or changed — useful when
grandfathering a legacy area without a baseline file.

**Placeholders:** `{qualified_name}`, `{source}`, `{target}`

```yaml
  - id: catalog-does-not-reference-customer
    type: forbidden-references
    severity: error
    scope: snapshot
    from: ["catalog.**"]
    to:   ["users.Customer"]
    message: |
      '{source}' references '{target}'. Books and authors must remain ignorant
      of who is buying them — purchase workflows belong in orders/users. If you
      need a customer-specific view of the catalogue, build it in `orders`
      (e.g. a `CustomerCatalogView`) rather than poisoning `catalog`.
```

**✅ Passes** — the catalogue models only catalogue types:

```python
# catalog/book.py
class Book:
    def __init__(self, author: Author, isbn: str) -> None:
        self.author = author
        self.isbn = isbn
```

**❌ Violates** — a customer field, a customer parameter, or a customer base class all count:

```python
# catalog/book.py
from users import Customer

class Book:
    def __init__(self, author: Author, reserved_by: Customer) -> None:   # ← reference
        ...
```

```
[catalog-does-not-reference-customer] (error)
  - catalog.Book — catalog/book.py:4: 'catalog.Book' references 'users.Customer'. Books and authors must remain
      ignorant of who is buying them — purchase workflows belong in
      orders/users. …

Summary: 1 error(s), 0 warning(s).
```

---

### `forbidden-package-references`

**Fires when** any class in a package matching `from` references any class in a package
matching `to`. Package edges are derived by aggregating the class graph, so one forbidden
class edge is enough to fire.

This is the workhorse rule for layering when you do not want to tag every class with
`@layer`. Two or three of these entries express most real layering policies.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `from` | list of globs | — | Source packages. **Required.** |
| `to` | list of globs | — | Forbidden target packages. **Required.** |
| `ignore` | list of globs | `[]` | Applied to both ends (package qualified names). |

Self-edges (`from` package to itself) are always allowed.

**Placeholders:** `{qualified_name}` (= source package), `{source}`, `{target}`

```yaml
  - id: catalog-is-a-leaf-package
    type: forbidden-package-references
    severity: error
    scope: snapshot
    from: ["catalog"]
    to:   ["orders", "users", "notifications"]
    message: |
      Layering violation: '{source}' must not depend on '{target}'.
      `catalog` describes books and authors — pure domain data. It must stay at
      the bottom of the dependency graph so any caller can use it without
      dragging in orders/users/notifications. Move the offending reference to
      whichever package owns the workflow (likely `orders`).
```

**✅ Passes** — the dependency points upward, from `orders` into `catalog`:

```python
# orders/order.py
from catalog import Book

class Order:
    def __init__(self, book: Book) -> None:
        self.book = book
```

**❌ Violates** — the same edge, inverted:

```python
# catalog/book.py
from orders import Order

class Book:
    def __init__(self) -> None:
        self.orders: list[Order] = []
```

```
[catalog-is-a-leaf-package] (error)
  - catalog: Layering violation: 'catalog' must not depend on 'orders'.
      `catalog` describes books and authors — pure domain data. It must stay at
      the bottom of the dependency graph …

Summary: 1 error(s), 0 warning(s).
```

(Package rules report against the package qualified name and carry no file
location — the offending edge may come from any class in the package.)

---

### `no-cyclic-package-dependencies`

**Fires when** the derived package graph contains a cycle. Every elementary cycle is
reported once, attributed to the alphabetically-first package in it, with the full chain in
the message.

Package cycles are the single most reliable predictor of a codebase that cannot be tested,
released, or extracted in pieces. This rule takes no options — it is either on or off — and
is a strong default for any project of more than a handful of packages.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `ignore` | list of globs | `[]` | Matched against the *head* package of the canonicalised cycle. |

**Placeholders:** `{cycle}` — the chain, e.g. `orders -> users -> orders`

```yaml
  - id: no-cyclic-package-dependencies
    type: no-cyclic-package-dependencies
    severity: error
    scope: snapshot
    message: |
      Cyclic package dependency: {cycle}. Package cycles make modules
      impossible to test or ship independently. Resolve by (a) moving the
      shared types into a leaf package both sides can depend on, or
      (b) inverting one direction with an interface — define the protocol in
      the lower package, implement it in the upper one.
```

**✅ Passes** — the cycle is broken by an abstraction owned by the lower package:

```python
# users/customer.py — users defines the protocol it needs
class OrderSummary(Protocol):
    def total(self) -> float: ...

class Customer:
    def __init__(self, latest: OrderSummary) -> None: ...

# orders/order.py — orders implements it; the edge only goes orders → users
class Order:
    def __init__(self, customer: Customer) -> None: ...
    def total(self) -> float: ...
```

**❌ Violates** — both packages name each other's concrete types:

```python
# users/customer.py
from orders import Order
class Customer:
    def __init__(self, latest: Order) -> None: ...

# orders/order.py
from users import Customer
class Order:
    def __init__(self, customer: Customer) -> None: ...
```

```
[no-cyclic-package-dependencies] (error)
  - orders: Cyclic package dependency: orders -> users -> orders. Package cycles make
      modules impossible to test or ship independently. Resolve by (a) moving
      the shared types into a leaf package both sides can depend on, or
      (b) inverting one direction with an interface …

Summary: 1 error(s), 0 warning(s).
```

---

### `layer-dependencies`

**Fires when** a class in layer *A* references a class in layer *B* and *B* is not in *A*'s
allow-list. Layers come from the [`@layer("name")` tag](#layer) in the source, so this rule
is the one place where a `rules.yaml` entry and a source tag work together.

Prefer this over `forbidden-package-references` when your layers do **not** line up with your
directory structure — a common situation in codebases organised by feature rather than by
tier. It expresses the whole policy as one allow-matrix instead of N pairwise prohibitions.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `allow` | mapping `layer -> [layers]` | `{}` | The permitted directions. Empty mapping ⇒ the rule is a no-op. |
| `ignore` | list of globs | `[]` | Applied to both ends (class qualified names). |

Semantics worth internalising:

- **Same-layer references are always allowed**, whatever the matrix says.
- A class whose layer is **not a key** in `allow` is left entirely unconstrained. Add the
  key with an empty list (`domain: []`) to say "this layer may depend on nothing else".
- A reference **to** an untagged class is ignored — the rule can only reason about tagged
  targets. Tag every class in a layered subsystem, or the matrix has holes.

**Sub-layers.** A dot in a layer name makes a sub-layer: `domain.billing.tax` is in
`domain.billing`, which is in `domain`. The depth has no limit. A class is in its own layer
and in each layer above it. The rules above then read:

- The **most specific key governs** a class: its own layer, or the nearest layer above it
  that is a key. A sub-layer with no key follows the key of its layer.
- A reference **inside the layer of that key** is always allowed. For a flat layer this is
  the "same layer" rule.
- A **listed layer allows its sub-layers**: `[domain]` allows `domain.billing`. List
  `domain.shared` to allow only that sub-layer.
- `{source_layer}` and `{target_layer}` are the full names, so a flat project keeps its
  exception keys.

Use a key for a sub-layer when one part of a layer needs a stricter rule than the rest:

```yaml
    allow:
      application:    [domain]
      domain:         []              # the sub-layers of domain may use each other…
      domain.billing: [domain.shared] # …but billing may use only the shared kernel
      domain.shared:  []
      infrastructure: [domain]        # covers domain.billing, domain.shared, …
```

**Placeholders:** `{qualified_name}`, `{source}`, `{target}`, `{source_layer}`, `{target_layer}`,
`{rule_layer}` (the key that governs the source)

```yaml
  - id: layering
    type: layer-dependencies
    severity: error
    scope: snapshot
    allow:
      presentation:   [application, domain]
      application:    [domain]
      domain:         []                    # depends on nothing
      infrastructure: [domain]
    message: |
      Layering violation: '{source}' ({source_layer}) references '{target}'
      ({target_layer}). Check this rule's `allow:` matrix for what
      {source_layer} may depend on. Usually the fix is to invert the
      dependency: define the interface you need in the lower layer and
      implement it in the higher one.
```

**✅ Passes** — dependency inversion; the domain owns the interface:

```python
from cdec_rules import layer

@layer("domain")
class OrderRepository(Protocol):            # the port lives in the domain
    def save(self, order: "Order") -> None: ...

@layer("infrastructure")
class SqlOrderRepository(OrderRepository):  # infrastructure → domain: allowed
    def save(self, order: "Order") -> None: ...
```

**❌ Violates** — the domain names a concrete infrastructure type:

```python
@layer("infrastructure")
class SqlConnection: ...

@layer("domain")
class Order:
    def __init__(self, conn: SqlConnection) -> None:    # domain → infrastructure
        self.conn = conn
```

```
[layering] (error)
  - domain.Order — domain/order.py:6: Layering violation: 'domain.Order' (domain) references
      'infrastructure.SqlConnection' (infrastructure). Check this rule's
      `allow:` matrix for what domain may depend on. …

Summary: 1 error(s), 0 warning(s).
```

---

## 1.3 Shape & complexity

Rules about the *quality* of the structure rather than its dependencies. Default
`scope: snapshot`; all three also honour `scope: diff`, in which case they only evaluate
classes marked added or changed — the practical way to adopt them on a codebase that would
otherwise light up.

---

### `dangling-classes`

**Fires when** no other class in the project references a class — no attribute type, no
parameter or return type, no body-level usage, no base class. Self-references do not count.

It finds dead code. Its weakness is that it cannot distinguish dead code from a class the
*framework* instantiates — a controller, a DI-registered service, a `main` entry point — so
it needs help. Two options provide it, and a sensible default list of framework base classes
is built in.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `entry_points` | list of globs | `[]` | Exempt classes, matched against **both** the qualified name and the bare class name. |
| `framework_bases` | list of names | `MonoBehaviour`, `ScriptableObject`, `NetworkBehaviour`, `StateMachineBehaviour`, `Editor`, `EditorWindow`, `PropertyDrawer`, `ScriptableWizard` | Base classes whose subclasses are exempt. Inheritance is followed **transitively** through project ancestors. Setting this **replaces** the default list. |
| `ignore` | list of globs | `[]` | Classes exempt from the rule. |

> The check is on **incoming** references only. A class that references plenty of others but
> is referenced by nobody is exactly what this rule is designed to find.

**Placeholders:** `{qualified_name}`

```yaml
  - id: no-dangling-classes
    type: dangling-classes
    severity: warning
    scope: snapshot
    entry_points:
      - "orders.CheckoutService"      # wired by the DI container
      - "*Controller"                 # bare-name glob: every controller
      - "app.main.**"
    framework_bases: ["MonoBehaviour", "BaseCommand"]
    message: |
      Class '{qualified_name}' has no incoming references inside this project.
      If application bootstrap code (a DI container, a `main` entry point)
      wires it up, add its qualified name to this rule's `entry_points:` list.
      Otherwise it is dead code — delete it.
```

**✅ Passes** — referenced by another class, exempted by name, or framework-derived:

```python
class Cart: ...
class CheckoutService:              # listed in entry_points
    def __init__(self, cart: Cart) -> None:    # ← gives Cart an incoming reference
        self.cart = cart

class OrderController(BaseCommand): ...        # framework base → exempt
```

**❌ Violates** — nothing in the project mentions it:

```python
# orders/legacy_pricing.py
class LegacyPriceTable:             # no attribute, parameter, base, or body
    def lookup(self, sku: str) -> float:       # references it anywhere
        ...
```

```
[no-dangling-classes] (warning)
  - orders.LegacyPriceTable — orders/legacy_pricing.py:2: Class 'orders.LegacyPriceTable' has no incoming references inside this
      project. If application bootstrap code (a DI container, a `main`
      entry point) wires it up, add its qualified name to this rule's
      `entry_points:` list. Otherwise it is dead code — delete it.

Summary: 0 error(s), 1 warning(s).
```

---

### `subclass-naming`

**Fires when** a class inherits from a base matching `base` but its own name does not match
the `name_pattern` regex.

Naming conventions are the cheapest form of documentation: `EmailNotifier`, `SmsNotifier`,
`WhatsAppNotifier` tell a reader the role at every call site. This rule is how the convention
survives contact with a new contributor or an agent.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `base` | glob **or list of globs** | — | Matched against each entry in the class's base list — both the literal base text and its short name, so `IFactory` and `myapp.factories.IFactory` both work. **Required.** |
| `name_pattern` | regex | — | Applied to the **class name** (not the qualified name) with `fullmatch`. **Required.** |
| `ignore` | list of globs | `[]` | Classes exempt from the rule. |

Inheritance is matched **one level at a time** against the declared bases; a grandchild whose
parent already satisfies the pattern is only checked if it names the base directly.

**Placeholders:** `{qualified_name}`, `{name}`, `{base}`, `{pattern}`

```yaml
  - id: notifier-implementations-must-end-in-Notifier
    type: subclass-naming
    severity: error
    scope: snapshot
    base: "Notification"
    name_pattern: ".*Notifier$"
    message: |
      Class '{qualified_name}' inherits from `{base}` but its name ({name})
      does not match /{pattern}/. Concrete notifiers must end in `Notifier` so
      the role is obvious at every call site (e.g. `EmailNotifier`,
      `SmsNotifier`). Rename the class, or inherit from a different base.
```

**✅ Passes:**

```python
class EmailNotifier(Notification): ...
class SmsNotifier(Notification): ...
```

**❌ Violates:**

```python
class SlackHook(Notification):      # does not match /.*Notifier$/
    ...
```

```
[notifier-implementations-must-end-in-Notifier] (error)
  - notifications.SlackHook — notifications/slack.py:5: Class 'notifications.SlackHook' inherits from `Notification` but its name
      (SlackHook) does not match /.*Notifier$/. Concrete notifiers must end in
      `Notifier` so the role is obvious at every call site …

Summary: 1 error(s), 0 warning(s).
```

---

### `max-class-fanout`

**Fires when** a class references more than `limit` **distinct** other project classes.

High fanout marks a hub: the class every change ripples through, the one nobody dares
refactor. As a `warning` it is an excellent early-warning metric; as an `error` on a mature
codebase it usually needs a the `exceptions:` list first.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `limit` | int | `10` | Maximum distinct outgoing references. A non-integer value is a hard config error. |
| `ignore` | list of globs | `[]` | Classes exempt — the right home for a deliberate composition root or facade. |

**Placeholders:** `{qualified_name}`, `{fanout}`, `{limit}`

```yaml
  - id: bounded-class-fanout
    type: max-class-fanout
    severity: warning
    scope: snapshot
    limit: 6
    ignore:
      - "app.CompositionRoot"       # wiring everything is its whole job
    message: |
      Class '{qualified_name}' references {fanout} other classes directly
      (limit: {limit}). High fanout signals a hub: every change around it
      ripples outward. Consider splitting responsibilities, introducing a
      facade, or depending on protocols/ABCs instead of concrete types.
```

**✅ Passes** — with `limit: 6`, five distinct references:

```python
class CheckoutService:
    def __init__(self, cart: Cart, receipts: ReceiptFactory,
                 payments: PaymentGateway, audit: AuditLog,
                 notifier: Notification) -> None:      # 5 distinct → under the limit
        ...
```

**❌ Violates** — eight:

```python
class CheckoutService:
    def __init__(self, cart: Cart, receipts: ReceiptFactory,
                 payments: PaymentGateway, audit: AuditLog,
                 notifier: Notification, inventory: Inventory,
                 pricing: PriceTable, shipping: ShippingCalculator) -> None:
        ...
```

```
[bounded-class-fanout] (warning)
  - orders.CheckoutService — orders/checkout.py:1: Class 'orders.CheckoutService' references 8 other classes directly
      (limit: 6). High fanout signals a hub: every change around it ripples
      outward. Consider splitting responsibilities, introducing a facade, or
      depending on protocols/ABCs instead of concrete types.

Summary: 0 error(s), 1 warning(s).
```

---

# 2 · Source-level constraint tags

Tags are **Python decorators**, **C# attributes**, **Julia macros**, or **`@cdec` annotation
comments** (Lua and Odin) that carry a design constraint on the declaration itself. They are
captured on the model, round-trip through XMI, render as badges in the web viewer,
participate in the diff, and are enforced by the `tag-conformance` and
`implementation-locks` rules.

### Installing the shims

The tags are shipped as **no-op** decorators/attributes/macros so tagged code still imports
and compiles with no runtime dependency:

```bash
cdec update-assets       # drops the right shim for your language into the project
```

```python
from cdec_rules import factory, immutable, layer, locked, no_instantiation, no_side_effects, sealed
```

```csharp
using CodeConstraints.Rules;
```

```julia
using CdecRules
```

```ts
import { spine, pure } from "./cdec-rules";       // or: import * as cdec from "./cdec-rules"
```

TypeScript decorators only exist on classes and their members. A free function or an arrow
function held in a `const` takes the comment form, on the line above it:

```ts
//@cdec spine(name = "Boot", forbid = ["exposure"])
export function main(): void { /* … */ }
```

> **A tag is only recognised when it comes from the shim namespace** — `from cdec_rules
> import …` in Python, `using CodeConstraints.Rules;` in C#, `using CdecRules` in Julia, an
> import of a module ending in `cdec-rules` in TypeScript.
> Your own decorator called `sealed` will never be mistaken for the architectural one, and a
> file that forgets the import silently has no tags at all. If a tag is not showing up,
> check the import first.

**Lua and Odin have no import to check**, because they have no construct to hang a no-op on:
Lua has no declaration modifiers at all, and the Odin compiler *rejects unknown `@(...)`
attributes*, so a no-op `@(cdec_sealed)` would not build. Both carry the tag in a namespaced
comment placed where a decorator would go, and the `@cdec` prefix is the namespace:

```lua
---@cdec sealed
---@cdec layer("orders")
local Receipt = {}
```

```odin
//@cdec sealed
//@cdec layer("orders")
Receipt :: struct { total: f64 }
```

Their shims (`cdec_rules.lua`, `cdec_rules.odin`) are still copied into the project as the
in-repo reference for the vocabulary, plus runtime no-ops. ⚠️ **Line adjacency is required** —
a blank line between the comment block and the declaration detaches the tag.

### The tags at a glance

| Tag | Python | C# | Applies to | Enforced by |
|---|---|---|---|---|
| [`layer`](#layer) | `@layer("name")` | `[Layer("name")]` | class | `check` → `layer-dependencies` |
| [`sealed`](#sealed) | `@sealed` | `[Sealed]` | class | `enforce` (structural) |
| [`immutable`](#immutable) | `@immutable` | `[Immutable]` | class | `enforce` (body) |
| [`stateless`](#stateless) | `@stateless(mode=…, deep=…, allow=[…])` | `[Stateless(Mode = …, Deep = …, Allow = new[]{…})]` | class | `enforce` (structure and body) |
| [`factory`](#factory) | `@factory(creates=[…])` | `[Factory(Creates = new[]{…})]` | class, method | `enforce` (body) |
| [`no-instantiation`](#no-instantiation) | `@no_instantiation(allow=[…])` | `[NoInstantiation(Allow = new[]{…})]` | class, method | `enforce` (body) |
| [`no-side-effects`](#no-side-effects) | `@no_side_effects(allow=[…])` | `[NoSideEffects(Allow = new[]{…})]` | method | `enforce` (body) with `analysis: effects`; drift only under the heuristic |
| [`pure`](#pure) | `@pure` | `[Pure]` | method | `enforce` (effect summary) |
| [`effects`](#effects) | `@effects(reads=[…], writes=[…], emits=[…])` | `[Effects(Reads = …, Writes = …, Emits = …)]` | method | `enforce` (effect summary) |
| [`spine`](#spine) | `@spine(name=…, allow=[…], forbid=[…], locked=True)` | `[Spine(Name = …, Allow = new[]{…}, Forbid = new[]{…}, Locked = true)]` | method, function | watched: a UML sequence, the Behaviour page, snapshots; `allow`/`forbid` by `enforce`; `locked` by `spine-lock` |
| [`context`](#context-multiplicity-owns-invariant) | `@context("name")` | `[Context("name")]` | class, method | read by every behavioural rule's `in: context:…` and by `cdec components` |
| [`multiplicity`](#context-multiplicity-owns-invariant) | `@multiplicity("N")` | `[Multiplicity("N")]` | class, method | read by the hazard analysis (`×N` is its own concurrent writer) |
| [`owns`](#context-multiplicity-owns-invariant) | `@owns("lane")` | `[Owns("lane")]` | class | checked through effect summaries: only the class writes the lane |
| [`invariant`](#context-multiplicity-owns-invariant) | `@invariant("expr")` | `[Invariant("expr")]` | class | checked through effect summaries; read by `reentrant_partial_state` |
| [`locked`](#locked) | `@locked(reason=…, owner=…)` | `[Locked(Reason = …, Owner = …)]` | class, method, function | `lock check` |

The original seven tags in the other three languages (the behavioural tags are spelled the
same way — `@pure`, `---@cdec pure`, `//@cdec pure` — and are captured and drift-frozen there,
but effect inference covers Python, C# and TypeScript only). One catalogue entry defines every
spelling, so the vocabulary can never drift between languages:

| Tag | Julia | Lua | Odin |
|---|---|---|---|
| `layer` | `@layer "name"` | `---@cdec layer("name")` | `//@cdec layer("name")` |
| `sealed` | `@sealed` | `---@cdec sealed` | `//@cdec sealed` |
| `immutable` | `@immutable` | `---@cdec immutable` | `//@cdec immutable` |
| `stateless` | `@stateless mode="init" deep=true` | `---@cdec stateless(mode = "init")` | `//@cdec stateless(mode = "init")` |
| `factory` | `@factory creates=["R"]` | `---@cdec factory(creates = {"R"})` | `//@cdec factory(creates = ["R"])` |
| `no-instantiation` | `@no_instantiation allow=["A"]` | `---@cdec no_instantiation(allow = {"A"})` | `//@cdec no_instantiation(allow = ["A"])` |
| `no-side-effects` | `@no_side_effects` | `---@cdec no_side_effects` | `//@cdec no_side_effects` |
| `locked` | `@locked reason="…"` | `---@cdec locked(reason = "…")` | `//@cdec locked(reason = "…")` |

⚠️ **Julia arguments are space-separated, not parenthesised.** `@layer "orders"` is correct;
`@layer("orders")` is a Julia *syntax error*. Lua list arguments use table braces (`{"A"}`)
where Odin and Julia use brackets (`["A"]`); both are read correctly.

Tags are available in **Python, C#, Odin, Lua and Julia**. TypeScript has the behavioural
tags (`pure`, `effects`, `spine`, `owns`, `invariant`) and `stateless`, from the
`cdec-rules.ts` shim, which `tag-conformance` checks through effect summaries (and, for
`stateless`, against the declared fields). Svelte parses into the model and supports
every `rules.yaml` rule, but has no tags. The `implementation-locks` rule refuses both by name.

> **Per-language detail** — how each language recovers classes from code that may not have
> them, what `tag-conformance` can and cannot see there, and its parser gotchas — lives in the
> **[per-language guides](languages/README.md)**.

Freeze the *presence* of these tags over time with [`frozen-rules`](#frozen-rules) —
otherwise a failing constraint can be silenced by deleting its tag. Or give them in
`.cdec/rules.yaml` instead: see [Traits in rules.yaml](#traits-in-rulesyaml).

---

### `layer`

**Declares** which architectural layer a class belongs to. Consumed by the
[`layer-dependencies`](#layer-dependencies) rule; on its own the tag enforces nothing.

| Parameter | Type | Meaning |
|---|---|---|
| positional | string | The layer name. Quotes are stripped, so `@layer("domain")` and `[Layer("domain")]` agree. A dot makes a sub-layer: `@layer("domain.billing")` is in `domain`. |

**In the web app:** open the class diagram. In the **Visibility** card, set **Groups** to
**Layers**, and **Draw as** to **Node** or **Area**. Each layer is then a box or a frame around
its classes. A sub-layer is a frame inside the frame of its layer, at any depth. A class
with no `@layer` tag is not in a group. The **Layers** list of the side panel is a tree of the
layers and sub-layers. It shows and hides one layer with its sub-layers, and **+ uses** adds
the layers that it references.

```python
from cdec_rules import layer

@layer("domain")
class Order: ...
```

```csharp
using CodeConstraints.Rules;

[Layer("domain")]
public class Order { }
```

**✅ Passes** — with the matrix `application: [domain]`:

```python
@layer("application")
class CheckoutHandler:
    def __init__(self, order: Order) -> None:   # application → domain: allowed
        self.order = order
```

**❌ Violates** — with `domain: []`:

```python
@layer("domain")
class Order:
    def __init__(self, mailer: SmtpMailer) -> None:   # SmtpMailer is @layer("infrastructure")
        self.mailer = mailer
```

```
[layering] (error)
  - domain.Order — domain/order.py:2: layer 'domain' may not depend on layer 'infrastructure' ('domain.Order' -> 'infrastructure.SmtpMailer').

Summary: 1 error(s), 0 warning(s).
```

(That is the built-in message — the text printed when the rule entry has no
`message:` of its own.)

---

### `sealed`

**Fires when** any class in the project subclasses a `@sealed` class. Structural, cross-file,
and evaluated against the parsed model rather than method bodies.

Say it when a type's invariants cannot survive being extended: a value object, a class whose
`__eq__`/`GetHashCode` assumes a closed set of shapes, a type you would rather people compose
than inherit.

Matching is by **short name** — parsers give textual base names, not resolved qualified names
— so a sealed `Receipt` protects against any base spelled `Receipt` or `x.y.Receipt`.

```python
from cdec_rules import sealed

@sealed
class Receipt: ...
```

```csharp
[Sealed]
public class Receipt { }
```

**✅ Passes** — composition instead of inheritance:

```python
@sealed
class Receipt: ...

class AnnotatedReceipt:                 # holds one, does not extend it
    def __init__(self, receipt: Receipt, note: str) -> None:
        self.receipt = receipt
        self.note = note
```

**❌ Violates:**

```python
@sealed
class Receipt: ...

class DiscountedReceipt(Receipt):       # sealed types may not be subclassed
    ...
```

```
[tags-must-be-honoured] (error) — 1 finding(s):
  - [sealed] orders/billing.py:61: 'orders.DiscountedReceipt' subclasses sealed
    class 'Receipt'; sealed types may not be subclassed.
```

---

### `immutable`

**Fires when** a method other than the constructor assigns to one of the class's own fields.

- **Python** — any assignment to `self.<field>` (including `+=` and annotated assignment) in
  a method whose name is not `__init__`.
- **C#** — assignment to `this.<field>` or a bare assignment to a known field name, in any
  method that is not a constructor.

The tag documents a value object; the check keeps it one. Combine with
[`sealed`](#sealed) for the classic immutable-value-type pair.

**With `analysis: effects`** (Python and C#, §8) the check reads effect summaries instead of
assignment statements, and becomes "no mutation of the class's fields outside construction,
**by anyone**": `self.items.append(x)` (container mutation) and `receipt.total = 0` written by
another class both fail. Details stay `method.field` for the class's own methods, so existing
exceptions keep matching; a foreign writer is `Writer.qualified.name.field`.

```python
from cdec_rules import immutable

@immutable
class Receipt:
    def __init__(self, total: float, lines: int) -> None:
        self.total = total          # constructor assignment: fine
        self.lines = lines
```

```csharp
[Immutable]
public class Receipt
{
    public decimal Total { get; }
    public Receipt(decimal total) { Total = total; }
}
```

**✅ Passes** — a "modification" returns a new instance:

```python
@immutable
class Receipt:
    def __init__(self, total: float, lines: int) -> None:
        self.total = total
        self.lines = lines

    def with_discount(self, pct: float) -> "Receipt":
        return Receipt(self.total * (1 - pct), self.lines)   # new object, no mutation
```

**❌ Violates:**

```python
@immutable
class Receipt:
    def __init__(self, total: float, lines: int) -> None:
        self.total = total
        self.lines = lines

    def apply_discount(self, pct: float) -> None:
        self.total *= (1 - pct)          # reassigns a field after construction
```

```
[tags-must-be-honoured] (error) — 1 finding(s):
  - [immutable] orders/billing.py:38: 'orders.Receipt' is @immutable but
    'apply_discount' reassigns field 'self.total' outside __init__.
```

---

### `stateless`

**Fires when** a class that must not carry state from one call to the next holds some. Use it
on services, strategies, policies and handlers: a field that changes lets one call leave
data behind that changes the result of the next, a bug that is hard to find.

The tag takes three options:

| Option | Values | Default | Meaning |
|---|---|---|---|
| `mode` | `"strict"`, `"constants"`, `"init"` | `"strict"` | What the class may hold (below). |
| `deep` | `True` / `False` | `False` | Also require every held field's type to be free of changing state. No effect in `strict` mode. |
| `allow` | list of type names | `[]` | Types deep mode trusts without proof. |

**The modes:**

| | `strict` | `constants` | `init` |
|---|---|---|---|
| Instance fields | no | no | yes, set during construction only |
| Class-level / static values | no | constants only | constants only |
| A write to a field after construction | no | no | no |
| An in-place change of a field (`self.items.append(x)`) | — | no | no |
| A cache (`functools.cached_property`, `@cache`, `@lru_cache`, C# `Lazy<T>`) | no | no | no |
| Fields inherited from a project base class | the same limits apply | the same | the same |

`init` is for configured objects: the constructor sets the starting values, and the object
never changes after. To get a different one, build a new one.

**A constant**, per language:

| Language | Constant |
|---|---|
| Python | a class-level name in UPPER_CASE, or annotated `Final` / `ClassVar[Final[…]]` |
| C# | a `const` field, a `static readonly` field, or a static property with a getter only |
| TypeScript | a `static readonly` field |
| Lua | an UPPER_CASE field set in the table constructor or by a top-level `Class.NAME = …` |
| Julia, Odin | none: these languages have no constants scoped to a type, so `constants` works like `strict` |

Names the language needs for the class to work are never state: Python dunders
(`__slots__`, `__match_args__`), Lua metamethods (`__index`), and C# computed properties with
no backing field (`int X => …`). A Python dataclass field, and a bare class-body annotation
(`limit: int`), are instance fields.

**Construction**, per language: Python `__init__`, `__new__`, `__post_init__`; C# the
constructors; TypeScript `constructor`; Lua `new`, `create`, `init`; Julia a function named
after the struct; Odin a procedure named `init`, `make`, `new`, `create`, or starting with one
of them and `_`. A base class's constructor counts for its subclass.

**What counts as a change** after construction: an assignment, augmented assignment, `del`,
`++`/`--` whose target starts at the receiver (`self.x`, `self.x[k]`, `self.x.y`), and a call
to a method that changes a collection in place on such an expression (`append`, `update`,
`Add`, `push!`, `table.insert`, `append(&p.x, …)`, …). A write through the class's own name
(`cls.X`, `Klass.X`) is a change in every method, constructors included.

**Deep mode** checks the type of every field the mode allows. A type is proven safe when it
is a built-in immutable value type (`int`, `str`, `Decimal`, `string`, `Guid`, `Float64`, …),
a safe wrapper of safe types (`tuple[…]`, `frozenset[…]`, `Optional[…]`,
`ImmutableArray<…>`, `ReadonlyArray<…>`, `Tuple{…}`), an enum of the project, a project type
that is itself stateless in strict mode or with `deep=True`, a C# `readonly struct` or a
Julia non-mutable struct whose fields are safe, or a name in `allow`. Anything else fails:
a mutable collection, an untagged project class, a third-party type, and a field with no type
(`->?`). An `@immutable` class does not count, because its default check allows in-place
changes; list it in `allow` if you trust it. In Python the type of a field is its annotation,
or the annotation of the constructor parameter assigned to it directly; a constant without
one takes the type of its literal value.

**Details:**

| Finding | Detail |
|---|---|
| An attribute the mode forbids | `attr:<name>` |
| One inherited from a project base class | `attr:<Base>.<name>` |
| A change after construction | `<method>.<field>` (`<Base>.<method>.<field>` for an inherited method) |
| A cache | `cache:<member>` |
| A type deep mode cannot prove | `deep:<field>-><Type>`, or `deep:<field>->?` |
| An option value that is not valid | `option:<name>` (the default is used until it is fixed) |

**With `analysis: effects`** (Python, C#, TypeScript) the changes come from effect summaries:
a write from another class (`<Writer.qn>.<field>`) and a change through an alias are caught
too, and the class's own changes keep the same details. TypeScript has no heuristic body
analysis: without `analysis: effects`, `init` mode requires every instance field to be
`readonly`, and in-place changes are not seen.

**Limits.** Fields of base classes outside the project are not visible. Module-level state
is out of scope. The compiled Odin backend (`backend: odin`) does not implement `stateless`
or `stateless-classes` yet: use the Python backend.

```python
from cdec_rules import stateless

@stateless(mode="init", deep=True, allow=["Clock"])
class Pricer:
    def __init__(self, rate: Decimal, clock: Clock) -> None:
        self.rate = rate            # construction: fine
        self.clock = clock          # Clock is trusted through allow

    def price(self, amount: Decimal) -> Decimal:
        return amount * self.rate   # reads are free

    def with_rate(self, rate: Decimal) -> "Pricer":
        return Pricer(rate, self.clock)   # a changed copy, not a change
```

```csharp
[Stateless(Mode = "constants")]
public class Formatter
{
    public const string Prefix = "#";
    public string Render(int n) => Prefix + n;
}
```

**❌ Violates:**

```python
@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate
        self.history: list[float] = []

    def remember(self, x: float) -> None:
        self.history.append(x)        # changes a field after construction
```

```
[tags-must-be-honoured] (error) — 1 finding(s):
  - [stateless] pricing/pricer.py:9: 'pricing.Pricer' is @stateless(mode="init") but
    'remember' changes (append) field 'self.history' after construction.
```

### `stateless-classes`

The `rules.yaml` side of [`stateless`](#stateless): the same checks, on classes chosen by
glob instead of by a tag. The requirement then lives in the reviewed `.cdec/` folder, so
nobody can delete it from the code by accident, and one entry covers a whole package.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `classes` | list of globs | — (required) | Qualified class names to check. A glob that matches no class is not an error: a class added later is covered from day one. |
| `mode` | `strict` \| `constants` \| `init` | `strict` | As on the tag. |
| `deep` | bool | `false` | As on the tag. |
| `allow` | list of type names | `[]` | As on the tag. |
| `analysis` | `heuristic` \| `effects` | `heuristic` | As on `tag-conformance`: `effects` takes the writes from effect summaries (Python, C#, TypeScript), so the rule reports what the tag reports under the same setting. Other languages fall back to `heuristic`. |
| `ignore` | list of globs | `[]` | Qualified names exempt from the rule. |

Snapshot scope by default: every matching class is checked. With `scope: diff`, only new
classes. Violations are keyed under the entry (`V-` keys). When a class is covered by the
rule and by a tag, each reports on its own: the rule is the guarantee outside the code, and
it holds even if the tag is looser or missing. Svelte is skipped by name.

The matching classes carry the `stateless` trait with the origin `rule:<id>`, so the diagrams
draw the badge (with the `⚙` mark). `tag-conformance` leaves a trait that only the rule gives
to the rule. See [Traits in rules.yaml](#traits-in-rulesyaml).

**Placeholders:** `{qualified_name}`, `{detail}`, `{message}`

```yaml
  - id: services-are-stateless
    type: stateless-classes
    severity: error
    classes: ["myapp.services.*"]
    mode: init
    deep: true
    allow: ["Clock"]
    ignore: ["myapp.services.Legacy*"]
```

---

### `factory`

**Fires when** a type listed in `creates` is constructed anywhere outside its designated
factory class.

This is how you enforce "there is exactly one way to build this". Useful when construction
carries invariants — validation, registration, ID allocation — that a bare constructor call
would skip.

| Parameter | Type | Meaning |
|---|---|---|
| `creates` | list of **type names** (short names, not qualified) | The types this class/method is the designated constructor for. |

The tag may sit on the **class** or on a **method**; either way the *owning class* becomes
the designated factory, and construction is permitted anywhere inside it.

```python
@factory(creates=["Receipt"])
class ReceiptFactory: ...
```

```csharp
[Factory(Creates = new[] { "Receipt" })]
public class ReceiptFactory { }
```

**✅ Passes** — everyone else goes through the factory:

```python
@factory(creates=["Receipt"])
class ReceiptFactory:
    def for_cart(self, cart: Cart) -> Receipt:
        return Receipt(cart.total(), len(cart.items))    # allowed: this IS the factory

class CheckoutService:
    def __init__(self, receipts: ReceiptFactory) -> None:
        self.receipts = receipts

    def checkout(self, cart: Cart) -> Receipt:
        return self.receipts.for_cart(cart)              # delegates construction
```

**❌ Violates** — a shortcut around the factory:

```python
class CheckoutService:
    def quick_receipt(self, cart: Cart) -> Receipt:
        return Receipt(cart.total(), 1)                  # constructs it directly
```

```
[tags-must-be-honoured] (error) — 1 finding(s):
  - [factory] orders/billing.py:97: 'orders.CheckoutService.quick_receipt'
    constructs 'Receipt' outside its designated factory (ReceiptFactory).
```

---

### `no-instantiation`

**Fires when** the tagged class or method constructs an object whose type is not in `allow`.

The constraint behind "this orchestrator wires collaborators together; it does not build
them". Applied to a class it covers every method; applied to a method it overrides the
class-level setting for that method only.

| Parameter | Type | Meaning |
|---|---|---|
| `allow` | list of type names | Types that may still be constructed. Omit for "nothing at all". |

**Detection differs by language, and this matters:**

- **C# — precise.** Keyed off `object_creation_expression` / `array_creation_expression`
  nodes, so `new Foo()` is unambiguous and nothing else is flagged.
- **Python — heuristic.** There is no type resolution at parse time, so a "construction" is
  *a call whose callee is a known project class, or whose name is Capitalised*. That means
  `Decimal("1.00")`, `Path(p)`, and any Capitalised factory function will be flagged.
  `allow=[…]` is the documented escape hatch and you will need it.

```python
@no_instantiation(allow=["AuditEntry"])
class CheckoutService: ...
```

```csharp
[NoInstantiation(Allow = new[] { "AuditEntry" })]
public class CheckoutService { }
```

**✅ Passes** — collaborators are injected; only the allowed type is built:

```python
@no_instantiation(allow=["AuditEntry", "Decimal"])
class CheckoutService:
    def __init__(self, receipts: ReceiptFactory, audit: AuditLog) -> None:
        self.receipts = receipts
        self.audit = audit

    def checkout(self, cart: Cart) -> Receipt:
        self.audit.record(AuditEntry("checkout"))        # allowed
        return self.receipts.for_cart(cart)              # delegated, not constructed
```

**❌ Violates:**

```python
@no_instantiation(allow=["AuditEntry"])
class CheckoutService:
    def quick_receipt(self, cart: Cart) -> Receipt:
        return Receipt(cart.total(), 1)                  # Receipt is not in allow
```

```
[tags-must-be-honoured] (error) — 1 finding(s):
  - [no-instantiation] orders/billing.py:97: 'orders.CheckoutService.quick_receipt'
    is tagged @no_instantiation but constructs 'Receipt'.
```

> All five tagged demos (`examples/python_demo`, `csharp_demo`, `odin_demo`, `lua_demo`,
> `julia_demo`) ship exactly this seeded violation — it trips both `factory` and `no-instantiation`, producing two
> independent findings from one line. Route the call through the factory and the run goes
> green.

---

### `no-side-effects`

**Declares** an operation free of side effects: no R, W, E or N, and no M except on objects
the operation built itself.

**Checked with `analysis: effects`** (Python and C#). `tag-conformance` compares the tag with
the operation's **transitive** effect summary (§8): a database call two layers down, through
an injected interface, fails it. Under the default `analysis: heuristic` and in the other
languages the body is not analysed — the tag is captured on the model, round-trips through
XMI, renders as a badge, and is frozen against removal by [`frozen-rules`](#frozen-rules).

| Parameter | Type | Meaning |
|---|---|---|
| `allow` | list of lane globs | Lanes that stay permitted, e.g. `["log"]`. |

Unresolved calls (`?`) do not fail `@no_side_effects` — an unknown is never a violation by
default. Use [`@pure`](#pure) when you want proof.

```python
from cdec_rules import no_side_effects

class Pricing:
    @no_side_effects
    def quote(self, prices: list[float]) -> float:
        taxed = []
        for p in prices:
            taxed.append(p * 1.2)        # M on a fresh local: fine
        return sum(taxed)
```

**❌ Violates** (with `analysis: effects`):

```python
class Pricing:
    def __init__(self, store: QuoteStore) -> None:
        self.store = store

    @no_side_effects
    def quote_and_keep(self, prices: list[float]) -> float:
        total = self.quote(prices)
        self.store.save(total)           # SqlQuoteStore.save -> session.commit()
        return total
```

```
  - [no-side-effects] shop/pricing.py:28: 'shop.Pricing.quote_and_keep' is tagged
    @no_side_effects but has effect W on 'db': SqlQuoteStore.save (line 28) ->
    self.session.commit() (shop/store.py:21). Diagram: cdec esd shop.Pricing.quote_and_keep
```

The finding's detail is `operation:kind:lane` (`quote_and_keep:W:db`).

---

### `locked`

**Declares** that an implementation is frozen. The element's normalised AST is digested into
the `locks:` section of `.cdec/rules.yaml` by `cdec check --automatic-exceptions locks`, and `cdec check` fails on any later semantic
change — see [§4](#4--implementation-locks) for the ledger, violation kinds, and the
privilege boundary.

| Parameter | Type | Meaning |
|---|---|---|
| `reason` | string | Why it is frozen. Recorded in the ledger and echoed in violations. |
| `owner` | string | Who to ask for approval. |

Reach for it on code where correctness was hard-won: a settlement calculation finance signed
off on, a security check, a tax rule, a serialisation format other systems parse.

```python
from cdec_rules import locked

class Receipt:
    @locked(reason="receipt wording is contractual; finance signed off on it")
    def formatted(self) -> str:
        return f"{self.lines} line(s) — total {self.total:.2f}"
```

```csharp
[Locked(Reason = "receipt wording is contractual; finance signed off on it")]
public string Formatted() => $"{Lines} line(s) — {Total}";
```

**✅ Passes** — a lock is an **AST identity, not a line range**. Moving the method,
reformatting it, editing comments, and (by default) rewriting docstrings all leave the digest
untouched:

```python
class Receipt:
    """Now with a much better class docstring."""

    def unrelated_new_method(self) -> None:      # inserted ABOVE the locked method
        ...

    @locked(reason="receipt wording is contractual; finance signed off on it")
    def formatted(
        self,
    ) -> str:                                    # reformatted signature
        # a new explanatory comment
        return f"{self.lines} line(s) — total {self.total:.2f}"
```

**❌ Violates** — any semantic change, however small:

```python
    @locked(reason="receipt wording is contractual; finance signed off on it")
    def formatted(self) -> str:
        return f"{self.lines} item(s) — total {self.total:.2f}"   # "line" → "item"
```

```
cdec lock: 1 lock violation(s):
[changed] frozen implementation changed
  - orders.Receipt.formatted — orders/billing.py:43
      'orders.Receipt.formatted' is a frozen method and its implementation changed.
      Lock reason: receipt wording is contractual; finance signed off on it
      Locked by: Fran on 2026-08-02T21:00:38+00:00
      Revert the change, or ask a lead to approve a re-baseline with `cdec check --automatic-exceptions locks --force`.

A locked implementation may only change with a lead's approval:
  cdec check --automatic-exceptions locks --force
To ship without re-baselining (audited, discouraged):
  cdec check --bypass-locks --bypass-reason "<why>"
```

---

## Traits in rules.yaml

Every tag above can also be given in `.cdec/rules.yaml`, without touching the code. A
`traits:` entry picks classes or methods by glob and names the traits they carry:

```yaml
traits:
  - classes: ["orders.domain.*"]        # qualified class names
    ignore: ["orders.domain.Legacy*"]   # optional
    immutable: true                     # a trait with no options
    layer: domain                       # a trait with one value
    stateless: {mode: init, deep: true} # a trait with options
  - methods: ["orders.Pricer.price"]    # <class>.<method>, or <package>.<module>.<function>
    pure: true
    locked: true
```

- Give exactly one of `classes` or `methods`. A class-only trait (`sealed`, `immutable`,
  `stateless`, `owns`, `invariant`, `layer`) cannot be given to a method.
- The option names and values are those of the tag; an unknown trait, an unknown option or
  `false` stops the run with the entry's index (`traits[2]`) in the message.
- A glob that matches nothing is not an error: a class added later is covered from day one.
- In Python, a free function is named `<package>.<module>.<function>`, as the effects engine
  names it.

**A trait from rules.yaml is the same trait as the tag.** It is added to the model after the
code is parsed, so every consumer sees it: `tag-conformance` checks it (`F-` keys), the
effects engine checks `pure`, `effects` and `spine`, `implementation-locks` freezes a
`locked` element, `frozen-rules` and the diff see it, and the diagrams draw it.

Two rules give traits too:

- [`stateless-classes`](#stateless-classes) gives `stateless` to its classes. The rule checks
  them, under its own `V-` keys; `tag-conformance` does not check them a second time.
- [`implementation-locks`](#4--implementation-locks) `targets:` gives `locked` to what they match.

**Where each trait comes from.** Every trait remembers its origins: `code`,
`rules.yaml#traits[i]` or `rule:<id>`. In the web app, a badge from rules.yaml has a `⚙` mark,
a badge declared in both places `⚙+`, and the tooltip names each origin. The same badges are
on the class diagram, the editor, sequence lifelines, the Behaviour page's function lists, and
the components and architecture details.

**Conflicts (`T-` keys).** The code and rules.yaml may agree (the same trait with the same
options, in any spelling: `@stateless(mode="init")` and `stateless: {mode: init}`); then the
element has the trait once, with both origins. When they disagree — the same trait with
different options, from the code and rules.yaml or from two entries — `cdec check` reports
an error under the `traits` engine:

```
[T-3F09A1C2] [error] [trait-conflict] pricing.Pricer: 'pricing.Pricer' declares trait 'stateless'
2 times with different options: in code (pricing/pricer.py:5) @stateless(mode='init') and in
.cdec/rules.yaml:6 (traits[0]) stateless: {mode: strict}. cdec will not choose. Change the tag
in the code, change the entry in .cdec/rules.yaml, or delete one of them.
```

- A conflict **cannot be excepted**: `cdec exceptions allow` refuses a `T-` key. Fix one side.
- cdec does not choose. Until it is fixed, the checks run once with each declaration, so
  neither side's violations are hidden.
- In the class diagram the conflicting badges are red; a click lists the declarations side
  by side, with file and line, and the three choices. Nothing on that page changes the code.

---

# 3 · The reference gate

`cdec check` is a scalpel — it enforces exactly the rules you listed. `cdec check`
is a wall: **any** structural deviation from the committed `.cdec/reference.xmi` fails, with
no per-rule configuration at all.

```bash
cdec check examples/python_demo --lang python \
     --reference examples/python_demo/.cdec/reference.xmi
```

It runs a **dedicated field-by-field comparator**, not the diff engine, which is why it
catches things `frozen-members` structurally cannot.

### Deviation categories

| Category | Fires when |
|---|---|
| `class-added` | A class exists in the code but not the reference. |
| `class-removed` | A class exists in the reference but not the code. |
| `class-kind-changed` | `class` ⇄ `abstract` ⇄ `interface` ⇄ `enum` ⇄ `struct`. |
| `class-bases-changed` | The base-class list differs. |
| `attribute-added` / `attribute-removed` | An attribute appeared or disappeared. |
| `attribute-changed` | Same attribute, different **type**, **access level**, **static**, **readonly**, or **default value**. |
| `operation-added` / `operation-removed` | A method appeared or disappeared (grouped by name, so overloads are compared as a set). |
| `operation-signature-changed` | The parameter list differs. |
| `operation-return-type-changed` | The return type differs. |
| `operation-modifier-changed` | Same signature, different **access level**, **static**, or **abstract**. |

**✅ Passes** — implementation rewritten, public shape identical:

```python
class Author:
    name: str
    def books(self) -> list[Book]:
        return sorted(self._index.values(), key=lambda b: b.title)   # new internals
```

**❌ Violates** — three changes the reference gate catches that **`cdec check` is
structurally blind to**, even with `frozen-members` enabled, because the diff engine matches
members by signature and never compares modifiers or class kind:

```csharp
public abstract class Book { }              // was a concrete class

public class Author
{
    private List<Book> Books() => …;        // was public
    public static string Format() => …;     // was an instance method
}
```

```
cdec check: 3 deviation(s) from the reference:

  catalog.Author
    - [operation-modifier-changed] Method 'Books' on 'catalog.Author' modifiers changed: access level public -> private.
    - [operation-modifier-changed] Method 'Format' on 'catalog.Author' modifiers changed: static False -> True.

  catalog.Book
    - [class-kind-changed] Class 'catalog.Book' kind changed from class to abstract.
```

A plain added attribute reads the same way:

```
cdec check: 1 deviation(s) from the reference:

  catalog.Author
    - [attribute-added] Property 'test_var:float' was added to 'catalog.Author'.
```

### Accepting a deviation

```
gate fails → reviewer agrees the change is intended
           → author runs `cdec check --automatic-exceptions reference`
           → commits the new reference.xmi in the same PR
           → gate passes
```

| Command | Meaning |
|---|---|
| `cdec check --automatic-exceptions reference` | "Snapshot **what the code is**." — accept a change. |
| `cdec reference set MODEL` | "Declare **what the code should become**." — accept a design. |

> **Direction.** `cdec reference show` puts the later state on the new side. For a goal, elements
> that only the goal has render as **green additions** ("still to build"). For a snapshot,
> elements that the code gained render as green additions.

---

# 4 · Implementation locks

`implementation-locks` answers a narrower question than the rest of the catalogue: not
"did intent drift" or "does the code obey the tag", but **did this body change at all**.

Turn it on with a rule entry, then declare what is frozen — the [`@locked` tag](#locked) in
the source, or `targets:` globs for code you would rather not (or cannot) annotate:

```yaml
# .cdec/rules.yaml
rules:
  - id: frozen-implementations
    type: implementation-locks
    severity: error
    include_docstrings: false     # do docstring edits count as implementation changes?
    targets:
      - "orders.pricing.**"       # freeze an entire module subtree, tag-free
```

Either way the **approved digest** lives in the `locks:` section of the same file, which is
the audit trail and belongs in version control:

```yaml
locks:
- target: orders.Receipt.formatted
  kind: method                  # class | method | function
  algo: py-ast/1                # py-ast/1 (Python) | cs-ts/1 (C#)
  digest: def9d237e48b6d2aae2cc46251c3b670d563130c551bf3116d394a097fe35863
  file: orders/billing.py
  locked_at: '2026-08-02T21:00:38+00:00'
  locked_by: Fran
  reason: receipt wording is contractual; finance signed off on it
```

### Violation kinds

| Kind | Headline | Meaning |
|---|---|---|
| `changed` | frozen implementation changed | The body's digest no longer matches the ledger. |
| `missing` | declared `@locked` but not baselined | Tagged in source but never recorded — run `cdec check --automatic-exceptions locks`. |
| `removed` | frozen element no longer exists | The locked element was deleted or renamed. |
| `unlocked` | `@locked` tag was removed | The tag is gone but the ledger entry remains. **You cannot escape a lock by deleting the tag** — the ledger is the authority. (Glob-locked entries are exempt from this check.) |
| `algo-mismatch` | digest algorithm changed | The ledger predates a fingerprinter change — review and re-baseline. |

### What does and does not trip a lock

| Change | Trips? |
|---|---|
| Reformatting, whitespace, line moves | No |
| Comment edits | No |
| Docstring edits | No, unless `include_docstrings: true` |
| Applying or removing the `@locked` tag itself | No — the tag is stripped recursively before digesting |
| Renaming a **local** variable | Yes |
| Renaming a **parameter**, reordering arguments, changing a literal | Yes |
| Adding an overload / a `@property` setter to a locked name | Yes — same-named siblings are grouped into one target |

### The privilege boundary

```bash
cdec locks --all      # what is lockable and what is locked
cdec check           # the CI gate — exit 1 if anything changed

cdec check --automatic-exceptions locks             # SAFE: only ADDS locks for newly tagged code.
                          # Anyone can run it; it can never erase evidence.

cdec check --automatic-exceptions locks --force
                          # PRIVILEGED: re-baselines a drifted digest, or prunes
                          # an entry whose tag was deleted.

cdec check --automatic-exceptions locks --target orders.Receipt.formatted --force
                          # PRIVILEGED, and narrow: only the elements that match
                          # the glob. One approval accepts one change.
```

Only `--force` re-baselines, and it produces a **reviewable diff on the `locks:` section of `.cdec/rules.yaml`**. Put
that file behind CODEOWNERS and re-baselining becomes a lead-only action that always leaves a
trail:

```
# CODEOWNERS
/.cdec/rules.yaml    @your-org/tech-leads
```

That is the whole design: a junior developer or an agent *can* change locked code — they just
cannot make CI green without a lead approving a visible ledger change.

---

# 5 · Escape hatches & suppression

Every constraint has a deliberate way out. Knowing which one to reach for is most of the
skill of adopting the tool without the team turning it off.

| Hatch | Applies to | Effect | Use when |
|---|---|---|---|
| `severity: warning` | any `rules.yaml` rule | Reported, does not fail | Introducing a rule; tighten later with `--fail-on warning`. |
| `severity: off` | any `rules.yaml` rule | Entry is never loaded | Temporarily parking a rule without deleting its config. |
| `ignore: [globs]` | any `rules.yaml` rule | Named elements exempt | A known, permanent exception — a composition root, generated code, a legacy package. |
| the `exceptions:` section of `.cdec/rules.yaml` | any `rules.yaml` rule | Today's violations grandfathered; **new** ones still fail | Adopting a rule on a codebase that already breaks it. This is the ratchet — write it with `cdec check --automatic-exceptions rules` and let it shrink over time. |
| `entry_points`, `framework_bases` | `dangling-classes` | Class treated as reachable | Framework-instantiated types the model cannot see wired up. |
| `allow=[…]` | `@no_instantiation` | Listed types may be built | Heuristic false positives in Python; genuinely fine constructions (collections, value types). |
| `--base-ref REF` | `scope: diff` rules | Baseline is a live git ref, not `reference.xmi` | PR pipelines — compare against the target branch instead of a committed snapshot. |
| `cdec exceptions allow KEY` | A, B, D | One named issue accepted, with a reason | A specific violation the team agreed is fine. Recorded in `exceptions:`, reviewable in the diff, revocable. |
| `cdec check --automatic-exceptions reference` | A and D | Re-snapshot the agreed architecture | A reviewer approved a deliberate architectural change; commit the new `reference.xmi` in the same pull request. |
| `cdec check --automatic-exceptions locks --force` | C | Re-baseline a frozen implementation | A lead approved a change to locked code. Leaves a reviewable ledger diff. Add `--target GLOB` so that the approval covers the named elements only. |
| `--bypass-locks` / `CDEC_LOCK_BYPASS` | C | Violations collected but not fatal; audit banner printed; `summary.bypassed` set in JSON | A genuine emergency. Have CI **reject bypassed runs** on protected branches. |
| `--fail-on none` | whole run | Report only, never fail | Week 1 of adoption: collect data before turning anything on. |

Two things are deliberately **not** escape hatches:

- **A missing baseline.** `scope: diff` rules with nothing to compare against are listed
  under "skipped" in the report rather than silently passing. The same is true of any rule
  that cannot run — a `tag-conformance` rule on TypeScript, say.
- **An exception for a lock.** `cdec exceptions allow` refuses an `L-` key, and
  `--automatic-exceptions rules` will not grandfather one. There is exactly one way to
  accept a change to frozen code, and it rewrites the `locks:` section.

---

# 6 · Choosing the right mechanism

### By what you want to say

| You want to say | Reach for |
|---|---|
| "Nothing about the public shape changes without review" | [`reference-architecture`](#3--the-reference-gate) |
| "This package sits at the bottom of the graph" | [`forbidden-package-references`](#forbidden-package-references) |
| "Our layers only depend downward" (layers ≠ directories) | [`@layer`](#layer) + [`layer-dependencies`](#layer-dependencies) |
| "Packages must stay independently shippable" | [`no-cyclic-package-dependencies`](#no-cyclic-package-dependencies) |
| "This interface is a published contract" | [`frozen-members`](#frozen-members) |
| "Nobody quietly deletes a constraint to make their change compile" | [`frozen-rules`](#frozen-rules) |
| "There is one way to construct this type" | [`@factory`](#factory) + [`@no_instantiation`](#no-instantiation) |
| "This is a value object" | [`@immutable`](#immutable) + [`@sealed`](#sealed) |
| "This service keeps no state between calls" | [`@stateless`](#stateless), or [`stateless-classes`](#stateless-classes) for a whole package |
| "*This function* is settled — nobody touches it" | [`@locked`](#locked) ([§4](#4--implementation-locks)) |
| "Naming tells you the role" | [`subclass-naming`](#subclass-naming) |
| "New code uses the building blocks we already have" | [`new-class-constraints`](#new-class-constraints) |
| "No class becomes a god object" | [`max-class-fanout`](#max-class-fanout) |
| "Delete the dead code" | [`dangling-classes`](#dangling-classes) |

### By language

| Capability | Python | C# | Odin | Lua | Julia | TypeScript | Svelte |
|---|---|---|---|---|---|---|---|
| Parse to model, diagrams, diff | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Model rules (Engine A) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Constraint tags | ✅ decorators | ✅ attributes | ✅ `//@cdec` | ✅ `---@cdec` | ✅ macros | ❌ | ❌ |
| `tag-conformance` (B) | ✅ heuristic | ✅ precise | ✅ precise | ✅ idiom-based | ✅ name-based | ❌ | ❌ |
| `implementation-locks` (C) | ✅ `py-ast/1` | ✅ `cs-ts/1` | ✅ `odin-ts/1` | ✅ `lua-ts/1` | ✅ `jl-ts/1` | ❌ | ❌ |
| `reference-architecture` (D) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Activity / sequence tags | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |

**"Precise" vs "heuristic"** describes how `tag-conformance` recognises a construction, which is the
only place the languages differ materially in what they can catch:

- **precise** (C#, Odin) — the grammar distinguishes construction outright, so false
  positives are essentially impossible and you rarely need `allow`.
- **heuristic** (Python) — no type resolution, so a call to a Capitalised callee counts;
  `allow=[…]` is the intended escape hatch.
- **name-based** (Julia) — a call counts only when its callee is a type this parse saw. No
  false positives, but constructions of types outside the parse are missed.
- **idiom-based** (Lua) — `T.new(…)` and `setmetatable(t, T)` are recognised; a bare `T(…)`
  is `__call`, not a constructor. Under-reports on unusual constructor conventions.

`implementation-locks` and `tag-conformance` refuse an unsupported language **by name**:
`cdec check` lists the rule as *skipped* with the reason, so "unsupported" and "nothing
tagged" are never confused with "clean".

> **Per-language guides.** Each language has a complete walk-through — how it maps onto the
> UML model, how its tags are spelled, what each engine sees, and its parser gotchas:
> **[Python](languages/PYTHON.md)** · **[C#](languages/CSHARP.md)** ·
> **[Odin](languages/ODIN.md)** · **[Lua](languages/LUA.md)** ·
> **[Julia](languages/JULIA.md)** · **[TypeScript & Svelte](languages/TYPESCRIPT-SVELTE.md)**

### A sane adoption sequence

Turning everything on at once on a mature codebase produces a wall of red and a team that
disables the tool.

1. **Observe** — `cdec check --fail-on none`. Nothing fails; you collect data.
2. **Ratchet** — add rules, run `cdec check --automatic-exceptions rules`, commit the baseline. Existing
   problems are grandfathered; new ones fail.
3. **Tag the crown jewels** — `@sealed` / `@immutable` / `@factory` where the design
   genuinely matters, then add a `tag-conformance` rule. Its `rules:` option lets you adopt
   one tag at a time.
4. **Lock the untouchables** — `@locked` on the handful of bodies that must not change, an
   `implementation-locks` rule, and `.cdec/rules.yaml` behind CODEOWNERS.
5. **Consider `reference-architecture`** — once the architecture is stable enough that
   every structural change *should* be deliberate.

Then work the exceptions down over time. A shrinking `exceptions:` list is a good team
metric, and `cdec exceptions prune` keeps it honest.

### Make the messages teach

The `message:` field is the highest-leverage thing in `rules.yaml`. Compare:

> `forbidden-package-references: catalog -> orders`

with:

> Layering violation: `catalog` must not depend on `orders`. `catalog` describes books and
> authors — pure domain data. It must stay at the bottom of the dependency graph so any
> caller can use it without dragging in orders/users/notifications. Move the offending
> reference to whichever package owns the workflow (likely `orders`).

The second turns a failed build into onboarding — for a person or an agent. The bundled
demo's `rules.yaml` is written this way throughout; copy its style.

---

# 7 · Abstraction candidates

`abstraction-candidates` reports functions, methods and classes that are candidates for
one shared abstraction: near-duplicates, a copy with an extra guard, a copy with an extra
side effect. It reads the bodies of every supported language. It is a review aid, so start
it at `severity: warning`.

| Option | Default | Meaning |
|---|---|---|
| `threshold` | `0.8` | The minimum verdict score, from 0 to 1. |
| `min_tokens` | `40` | Ignore units with fewer AST tokens (stubs, accessors). |
| `verdicts` | all | `equivalent`, `guard-extension`, `parameterizable`, `effect-mismatch`, `different`, `structural`. |
| `units` | all | `function`, `method`, `class`. |
| `ignore` | `[]` | A pair is ignored when either qualified name matches. |

Placeholders: `{a}`, `{b}`, `{verdict}`, `{score}`, `{reason}`, `{notes}`, `{hint}`.

```yaml
- id: duplicated-logic
  type: abstraction-candidates
  severity: warning
  verdicts: [equivalent, guard-extension, parameterizable]
```

```python
# FAILS — the second function is the first plus a guard (verdict: guard-extension)
def total_price(items: list[float]) -> float:
    total = 0.0
    for price in items:
        total += price * 1.21
    return round(total, 2)

def checked_total_price(items: list[float]) -> float:
    if not items:
        return 0.0
    total = 0.0
    for price in items:
        total += price * 1.21
    return round(total, 2)
```

```python
# PASSES — one function, and the guard where it is needed
def checked_total_price(items: list[float]) -> float:
    return total_price(items) if items else 0.0
```

The key of an issue names the pair (the two qualified names, sorted), not the verdict or the
score. `cdec exceptions allow KEY` accepts one pair; `cdec check -A rules` accepts every pair
of today, so the gate fails only on new duplication. `cdec abstractions` prints the same pairs
without a rule. The method, the verdicts and the limits are in
[ABSTRACTION_CANDIDATES.md](ABSTRACTION_CANDIDATES.md).

# 8 · Behavioural rules (the effects engine)

The model rules see *what code mentions*; the behavioural rules see *what code does*. For
Python, C# and TypeScript, cdec infers an **effect summary** for every function — which state, resources
and messages it touches, directly or through any callee — and the rules below check those
summaries. No compiler or runtime is needed: the walkers read the source with the same
parsers as the rest of cdec, resolve calls through imports and the class model, and fall
back to `?` (unknown) when they cannot. **An unknown is never treated as pure, and never a
violation unless a rule asks** (`unknown: true`, or `@pure`).

### Effect kinds and lanes

| Kind | Meaning | Example |
|---|---|---|
| `R` | reads a resource | `requests.get`, `File.ReadAllText`, `SELECT …` |
| `W` | writes a resource | `session.commit()`, `File.WriteAllText`, `log.info` |
| `M` | mutates program state | `self.total = 0`, `self.items.append(x)` |
| `E` | emits a message | `bus.publish("orders.placed", …)` |
| `N` | non-determinism | `time.time()`, `DateTime.UtcNow`, `random.random()` |
| `?` | unresolved call | `callback()` |

Every effect lands on a **lane**: a field as `Type.field`, with the qualified name of the
declared type of the receiver (`orders.Receipt.total`), a parameter as `param:name`, a module global as
`global:module.name`, a resource by name (`db`, `http`, `files`, `log`, `stdout`, or one a
library rule names, like `topic:orders.placed`), and `N` on `ambient`. Effects on objects a
function has just built are construction, not side effects, and are dropped.

Summaries are **transitive**: a call takes on its callee's effects, with the callee's
`self` and parameters remapped to the caller's receiver and arguments. A call on an abstract
type or interface takes the effects of every override in the project (class-hierarchy
analysis). Each finding carries its **evidence chain**, e.g.
`SqlQuoteStore.save (line 28) -> self.session.commit() (shop/store.py:21)`.

### TypeScript

The TypeScript walker needs no Node and no compiler. Like the C# walker, it reads the source
with tree-sitter and takes types from the class model, so it only sees declared types.
`this.db.query(...)` matches the rule `Pool.query` because the class model says `db: Pool`.
That type can come from a field, a constructor parameter property
(`private readonly db: Pool`) or `this.db = db` in the constructor. It cannot type an
unannotated local that holds a library call's result; when a call matters, annotate the
local or add a `returns:` rule. Functions are named like this:

- **Methods:** `pkg.Class.method`, where `pkg` is the directory path, as in the class model.
- **Constructors:** `pkg.Class.constructor`.
- **Arrow-function fields:** a field such as `onClick = () => {…}` is a method.
- **Module functions:** `pkg.module.f`, for `function f()` and for `const f = () => …` at
  the top level.

Imports resolve as follows:

- named, aliased, default and `* as ns` imports from relative paths, including `./x.js`,
  resolve to project modules;
- other imports are libraries, matched as `spec.name` (for example `pg.Pool`) or by the
  receiver type.

`.d.ts` files and `node_modules` are skipped.

A call that returns a promise (an `async` function, a declared `Promise<…>` return, or a
rule with `returns: Promise<…>`) is a **future** when nothing awaits or returns it. In
`void this.bus.publish(e)`, the future's failure is lost; the spine shows an `async_call`
with a pending window, and `forbidden-hazards` reports `unobserved_future`. These cases do
not report it:

- `await p` or `Promise.all([...])` (and `allSettled`, `race`, `any`) resolve the window;
- `.catch(...)`, or a `.then` with two callbacks, handles the failure.

Callbacks (`.then`, `setTimeout`, event handlers) are deferred code: they are not part of
the enclosing function's effects. An arrow function that uses `this` counts as a `captured`
escape. Packs `typescript-stdlib` and `node-postgres` are on by default.

### `.cdec/effects.yaml` — what libraries do

Library calls are described by rules, keyed by language. Starter packs (`python-stdlib`,
`sqlalchemy`, `requests`, `httpx`, `redis`, `aiokafka`, `dotnet-bcl`, `efcore`,
`typescript-stdlib`, `node-postgres`, …) are on by
default (opt-in: `unity`, `confluent-kafka`, `stripe-dotnet`, …); `.cdec/effects.yaml` adds the project's own and overrides theirs — the most
specific pattern wins, and a project entry beats a pack.

```yaml
# .cdec/effects.yaml
packs: [unity]              # opt-in packs, on top of the defaults
# defaults: false           # turn the default packs off
python:
  orders.Bus.publish:       # a project stub: a rule on a project function replaces its body
    effects: [E]
    lane: "topic:{arg0}"    # {arg0}: the call's first literal argument, `*` otherwise
  mylib.cache.Cache.get:
    effects: [R]
    lane: cache
  mylib.clock.now:
    effects: [N]
  mylib.text.slug:
    pure: true
  mylib.db.Session:          # what a call returns, for typing the receiver of later calls
    returns: mylib.db.Session
csharp:
  "Acme.Bus.IBus.Publish*":
    effects: [E]
    lane: bus
typescript:                 # Svelte shares these rules
  EventBus.publish:         # receiver type + method, or `module.name` for an import
    effects: [E]
    lane: bus
    lane_kind: queue
```

Fields: `effects`, `lane`, `target` (a finer address within the lane, same templates),
`pure`, `ignore`, `mutates_receiver`, `returns`, `sql` (classify a literal SQL argument as
`R` or `W` and take the table as target), and the structural fields used by diagrams
(`step`, `async`, `join`, `guard`, `context`, …). Unknown fields are an error.

### `forbidden-effects`

**Fails when** a selected function has one of the listed effect kinds, directly or through
any callee.

| Option | Type | Meaning |
|---|---|---|
| `in` | list of globs | Function or class qualified names, or `context:<name>`. Default: every function. |
| `effects` | list of `R W M E N` | The kinds that must not occur. Required. |
| `allow` | list of lane globs | Lanes that stay permitted (e.g. `["log"]`). |
| `allow_self` | bool | Allow `M` on the owner's own fields. Default `false`. |
| `transitive` | bool | Count callees' effects. Default `true`. |
| `min_resolution` | `0`–`2` | Ignore evidence weaker than this tier. Default `0`. |
| `unknown` | bool | Also fail on unresolved calls. Default `false`. |

```yaml
contexts:                         # optional: name where code runs
  ui: ["shop.ui.**"]

rules:
  - id: domain-is-pure
    type: forbidden-effects
    in: ["shop.domain.**"]
    effects: [R, W, E, N]
    allow: ["log"]
  - id: ui-does-not-write
    type: forbidden-effects
    in: ["context:ui"]
    effects: [W]
    unknown: true
```

```
[domain-is-pure] (error) — 1 issue(s):
  - E-2417CABA shop/domain/pricing.py:19: 'shop.domain.Pricing.current' has R on 'http':
      PriceFeed.latest (line 19) -> requests.get() (shop/infra/repo.py:8).
      Diagram: cdec esd shop.domain.Pricing.current
```

One finding per `(function, kind, lane)`; the detail is `kind:lane`, so the `E-` key does not
move when lines do. Findings are exceptable like every rule finding.

### `effect-signature-lock`

**Fails when** a target's effect signature differs from the one recorded in the
`effect_locks:` section of `rules.yaml`. `implementation-locks` freezes a body; this rule
freezes a **behaviour**. Extracting helpers, reordering statements and renaming locals
pass, as long as the function still touches the same lanes with the same kinds of
effect. A new write, emit, clock read or unresolved call fails.

| Option | Type | Meaning |
|---|---|---|
| `targets` | list of globs | Function qualified names whose signature is frozen. Required. |

```yaml
rules:
  - id: checkout-behaviour
    type: effect-signature-lock
    targets: ["shop.Checkout.place"]
```

```bash
cdec check --automatic-exceptions effects            # record new targets (safe)
cdec check --automatic-exceptions effects     --target shop.Checkout.place --force             # accept a changed behaviour (a lead's call)
```

```python
# PASSES — the save moved into a helper; the signature is still `db: W`
def place(self, order):
    total = self._sum(order)
    self.db.save(total)
    return total

# FAILS — a new emit: `+ E bus (was db: W; now bus: E · db: W)`
def place(self, order):
    total = self._sum(order)
    self.db.save(total)
    self.bus.publish(total)
    return total
```

The detail is `unrecorded`, `changed` or `missing` (a recorded function that no longer
exists). Like lock violations, these are **not acceptable as exceptions**: the change is
accepted by rewriting the ledger, which a reviewer sees as a readable diff
(`db: W` → `bus: E · db: W`). Every `changed` message ends with the `cdec esd` command
that draws the function.

### `spine-lock`

**Fails when** the shape of a watched spine differs from the one recorded in the
`spine_locks:` section of `rules.yaml`. `effect-signature-lock` freezes *which lanes* a
function touches; this rule freezes *what it does, in which order*: the steps (calls,
awaits, loops, guards, writes) with their effects, the lanes and the hazards. Line numbers
and step ids are not part of the shape, so moving code or adding blank lines passes; a new
call, a reordered step or a new hazard fails.

| Option | Type | Meaning |
|---|---|---|
| `targets` | list of globs | Functions whose spine is frozen. Optional: every `@spine(locked=True)` function is frozen anyway. |

```yaml
rules:
  - id: locked-spines
    type: spine-lock
    severity: error
```

```bash
cdec check -A spines                                           # record new spines (safe)
cdec check -A spines --target game.Game.tick --force           # accept a changed spine (a lead's call)
```

The ledger is readable, so the review of a change is the diff of its steps:

```yaml
spine_locks:
- target: game.Game.tick
  steps:
  - 'entry: tick(dt)'
  - 'call: poll()  M self(input)'
  - 'call: step()  M self(world.entities)'
  - 'call: draw()  M self(renderer.frames)'     # the line a change adds
  hazards: []
  digest: 4f0c…
```

The detail is `unrecorded`, `changed` or `missing`. Like the other locks, these are **not
acceptable as exceptions**. A `changed` message lists the steps added (`+`) and removed (`-`)
and ends with the `cdec esd` command that draws the function.

### Execution spine diagrams — `cdec esd`

`cdec esd FUNCTION` draws one function as a spine of steps in program order. It shows the
lanes the function touches, its loops, guards and branches, the windows in which it is
suspended or waits on a pending task, and its effect signature in the footer. The output
is `text`, `json` (the diagram document) or a deterministic `svg`. See
[CLI reference §2.9](CLI_REFERENCE.md#29-the-behaviour-model-cdec-esd-cdec-effects).

### `resources:` and `multiplicity:` — what the code cannot say

Two more sections of `.cdec/effects.yaml` feed the hazard and component analyses:

```yaml
resources:                       # per canonical lane: who else writes it, and what protects it
  db:                        { shared: true, guarantee: READ COMMITTED }
  Game.SceneManager._inputs: { shared: true, guarantee: none, writers: [Net.Receiver.OnPacket] }
multiplicity:                    # how many instances of a function run at once
  shop.handlers.WalletService.debit: N
```

`guarantee` decides whether a read-then-write can lose an update. `serializable`,
`repeatable read`, `snapshot` and `single-writer` prevent it; `none` and `read committed`
do not. `writers` adds writers that are not in the source, such as another service. A
function at multiplicity `N` is its own concurrent writer. `@multiplicity("N")` on the
function says the same in code.

### Hazards — what a spine shows

Each `cdec esd` document ends with the **hazards** its spine exposes. They are computed
once, for both languages, from the steps, windows and regions of the diagram plus the
effect index (who else writes each lane):

| Hazard | Severity | Raised when |
|---|---|---|
| `held_value` | error (warning if only `×N`) | a local read from a lane is used after a suspension, and something else can write that lane meanwhile |
| `exposure` | error | a write to a shared lane depends on an earlier read of it, with no strong enough guard or guarantee between: a **lost update** |
| `dual_write` | warning | two different resources or queues are written with no guard spanning both |
| `unobserved_future` | warning | a task is started and never awaited, so its failure is lost |
| `held_resource` | warning | a lock or transaction is held across a suspension |
| `effect_outside_tx` | error | a lane the function opens a transaction on is written outside it |
| `unguaranteed_abandon` | warning | a suspension that may never resume while a guard is held |
| `order_dependent_effects` | warning | effects inside a loop over an unordered collection (`set`, `HashSet`, `Dictionary`) |
| `retained_escape` | warning | a collaborator keeps `self` after the call that received it returns |
| `overwritten_effect` | warning | the owner overwrites a field a collaborator wrote through `self`, with no read between |
| `wide_handle` | info | `self` is handed out whole, but the receivers change only a few fields |
| `reentrant_partial_state` | warning | `self` is handed out between writes to fields an `@invariant` ties together |

The analysis orders steps linearly: loops are not unrolled. Assigning the held local again
after the resume counts as revalidation. The result of an `await` arrives when the
suspension ends, so it is never "held" across it.

### `forbidden-hazards`

**Fails when** a selected function's spine shows a listed hazard.

| Option | Type | Meaning |
|---|---|---|
| `in` | list of globs | Function or class names, or `context:<name>`. Default: every function. |
| `hazards` | list | Hazard kinds from the table above. Required. |
| `traces` | list | OpenTelemetry trace files, globs or folders. A hazard they demonstrate is reported as observed, and a warning becomes an error. See [Traces](#traces--observed-vs-possible). |
| `evidence` | `any` \| `observed` | `observed`: report only the hazards the traces demonstrate. Default: `any`. |

```yaml
rules:
  - id: handlers-safe
    type: forbidden-hazards
    in: ["shop.handlers.**"]
    hazards: [exposure, unobserved_future, dual_write]
```

```python
# FAILS — exposure (lost_update) on db, s1 → s4; unobserved_future; dual_write
async def debit(self, wallet_id: str, amount: int) -> None:
    row = await self.db.fetchval("SELECT balance FROM wallets WHERE id = $1", wallet_id)
    balance = int(row)
    if balance < amount:
        raise InsufficientFunds(wallet_id)
    await self.db.execute("UPDATE wallets SET balance = $1 WHERE id = $2",
                          balance - amount, wallet_id)
    asyncio.create_task(self.bus.publish({"type": "WalletDebited", "id": wallet_id}))

# PASSES — one atomic UPDATE, and the event goes to an outbox in the same transaction
async def debit(self, wallet_id: str, amount: int) -> None:
    async with self.db.transaction():
        status = await self.db.execute(
            "UPDATE wallets SET balance = balance - $1 WHERE id = $2 AND balance >= $1",
            amount, wallet_id)
        if status == "UPDATE 0":
            raise InsufficientFunds(wallet_id)
        await self.db.execute("INSERT INTO outbox (type, wallet_id) VALUES ($1, $2)",
                              "WalletDebited", wallet_id)
```

The detail is `hazard:lane:target`, for example `exposure:db:lost_update` or
`held_value:Game.SceneManager._entities`. The message carries the steps, the other writers
and the fix, and `cdec explain <key>` prints them in full.

### `require-guard`

**Fails when** a write to a selected lane is outside a guard of that lane (a lock, a
transaction, a semaphore).

| Option | Type | Meaning |
|---|---|---|
| `lane` | glob(s) | Diagram lanes whose writes need a guard, e.g. `db`. Required. |
| `guard` | string | Guard kind: `lock`, `transaction`, `semaphore`, `using`. Default: any. |
| `strength` | string | Required strength, e.g. `SERIALIZABLE`. Default: any. |
| `in` | list of globs | As for `forbidden-hazards`. |

Guards come from `with`/`async with`/`lock`/`using` blocks and from `guard:` library rules
(`sqlalchemy.orm.Session.begin`, `*.Database.BeginTransaction*`). The detail is
`lane:step label`; the first unguarded write is reported once per function.

### `max-spine-steps`

**Fails when** a selected function's spine has more than `max` steps, entry included.
Steps are what `cdec esd` draws, so the bound follows suspensions, raises and branches, not
lines.

| Option | Type | Meaning |
|---|---|---|
| `max` | int | The most steps allowed. Required. |
| `in` | list of globs | As for `forbidden-hazards`. |

### The component view — `cdec components`

The component view aggregates every function's effects into one graph:

- **components:** classes, lanes and resources;
- **edges:** `calls`, `new`, `holds`, `R`, `W`, `M` and `E`;
- **contexts:** components grouped by execution context, from `contexts:` in `rules.yaml`
  and `@context` tags.

Each edge lists the functions and lines behind it. Edges come from each function's direct
effects, so the function that performs a write is the writer. Constructors initialising
their own fields are not interaction.

Three **overlays** turn edges into findings:

| Overlay | On | Meaning |
|---|---|---|
| `unguarded_write` | `W`/`M` edge | it crosses from one context into another's lane, and the lane's guarantee does not cover it |
| `held_read` | `R` edge | the value is held across a suspension while others can write the lane |
| `retained_access` | `holds` edge | a component keeps a reference to another |

Scopes: `all`, `subsystem:<namespace>`, `context:<name>`, `lane:<glob>`,
`neighbourhood:<function>[:depth]`, and `component:<A,B,…>[:depth]` (the classes or lanes
named, and the components within `depth` edges of them, 1 by default). Rules select components with globs over component ids
(a class, or a lane such as `Game.SceneManager._entities`), `context:<name>` and
`subsystem:<namespace>`. See
[CLI reference §2.9](CLI_REFERENCE.md#29-the-behaviour-model-cdec-esd-cdec-effects).

### `forbidden-interactions`

**Fails when** a component in `from` has an edge of a listed kind to a component in `to`,
directly or through a call. When the UI calls `cart.add(...)`, it writes the cart just as
surely as `cart.total = 0` does.

| Option | Type | Meaning |
|---|---|---|
| `from` | selectors | The acting side. Required. |
| `to` | selectors | The side acted on. Required. |
| `kinds` | list | `calls R W M E new holds`. Default: all. |

```yaml
  - id: ui-reads-domain-only
    type: forbidden-interactions
    from: ["shop.ui.**"]
    to: ["shop.domain.**"]
    kinds: [W, M, E]
```

```python
class CartView:                      # PASSES — reads only
    def render(self) -> str:
        return f"{self.cart.count()} items, {self.cart.total}"

class AddButton:                     # FAILS — M on Cart.items and Cart.total, through add()
    def on_click(self, item: str) -> None:
        self.cart.add(item, 10)
```

The detail is `source->target:kinds`. A component's own state, reached through its own
helpers, does not count.

### `max-writers`

**Fails when** a lane is written by more than `max` distinct components. This catches the
fan-in that no single file shows.

| Option | Type | Meaning |
|---|---|---|
| `lane` | glob(s) | Canonical lanes. Default: every lane. |
| `max` | int | Required. |

The element is the lane, and the detail is `writers:N`.

### `context-boundaries`

**Fails when** an edge carries a listed overlay.

| Option | Type | Meaning |
|---|---|---|
| `forbid_overlays` | list | `unguarded_write`, `held_read`, `retained_access`. Default `[unguarded_write]`. |
| `contexts` | list | Only edges into or out of these contexts. Default: all. |

```yaml
contexts:
  simulation: ["Game.SceneManager", "Game.SceneManager.**"]
  view:       ["Game.View.**"]
  network:    { match: ["Net.**"], multiplicity: "1" }
rules:
  - id: no-unguarded-cross-context-writes
    type: context-boundaries
```

```
[no-unguarded-cross-context-writes] (error)
  - [E-A5878979] Net.Receiver — Net/Receiver.cs:15: unguarded_write: 'Net.Receiver' →
      'Game.SceneManager._inputs' (W), context network → simulation: Net.Receiver.OnPacket line 15.
```

The detail is `overlay:source->target`.

### `writers-only`

**Fails when** a function that is not allowed writes a lane. The lane can be a field
(`Game.SceneManager._entities`) or a resource (`db`). Only the direct writer is named; its
callers are not.

| Option | Type | Meaning |
|---|---|---|
| `lane` | glob(s) | Canonical lanes. Required. |
| `allow` | globs | Function or class names that may write. Required. |
| `kinds` | list | Effect kinds that count as writing. Default `[W, M, E]`. |

The detail is `kind:lane`.

### `no-retained-escape`

**Fails when** a handle of a listed type outlives the call that received it.

| Option | Type | Meaning |
|---|---|---|
| `of` | type globs | e.g. `["game.Planner"]`. Required. |
| `escape` | list | `retained` (stored in a field), `published` (queue, thread), `captured` (closure), `returned`, `argument`. Default `[retained, published]`. |

```python
class AuditSystem(System):
    def collect(self, planner: Planner, frame: int) -> None:
        self.last_planner = planner        # FAILS planner-not-retained
```

The detail is `escape:type:what`.

### Traces — observed vs possible

What the analysis says is **possible**; an OpenTelemetry trace shows what **did** happen.
`cdec esd --traces`, `cdec traces`, the `trace-agreement` rule, and the `traces:` option
of `forbidden-hazards` and `architecture` read OTLP/JSON files (the collector's file
exporter, one export per file or per line).

Each span is matched to a step:

| Span | Matched by |
|---|---|
| `code.filepath` + `code.lineno` in an analysed file | the step at that line of the function containing it (the suffix of the path is enough: `/srv/app/shop/x.py` matches `shop/x.py`) |
| under a function span (`code.namespace` + `code.function`) of an analysed function | that function's step that made the call: by the callee's name when a function span is in between, else by location, else by the order of compatible steps |
| under a function span the model does not know (a plugin, a framework) | passed through; the function becomes the step's observed callee |

Resource spans become effects by the semantic conventions: `db.system` with
`db.operation` or the statement (R for `SELECT`, `GET`, `find`, … and W otherwise; the
table from `db.sql.table` or the statement), `messaging.system` (E for publish, R for
receive), and HTTP client spans (R for GET, HEAD and OPTIONS, W otherwise). They land on a
lane by its name, by its category (`db` takes SQL and document stores, `cache` Redis), or by
`system:` on the lane in `.cdec/effects.yaml`:

```yaml
resources:
  bus: {system: kafka}       # spans with messaging.system = kafka land on lane `bus`
```

Enrichment **never adds steps**. It:

- marks observed steps (`◉×n`, the number of invocations) and changes the provenance of
  the effects and messages they confirm from `static` to `observed`;
- replaces a `?` with the effects observed under it, and records the observed callee;
- promotes a hazard the traces **demonstrate** to `evidence: observed`, with a warning
  raised to an error:
  - `exposure`, `held_value`: another actor's write to the same lane and table lands
    between the read and the write of one traced invocation;
  - `dual_write`: the first write lands and the second fails.

A hazard that is only possible keeps `evidence: static`.

### `trace-agreement`

**Fails when** the traces and the static analysis disagree (spec 14.4).

| Category | Detail | Meaning |
|---|---|---|
| `unpredicted` | `unpredicted:call:kind:lane:target` | a span shows an effect that a resolved step does not have: a rule in `.cdec/effects.yaml` is missing or wrong |
| `unmatched` | `unmatched:kind:system:target` | a span in analysed code that no step accounts for: the code changed since the trace was recorded |
| `filled` | `filled:call:kind:lane:target` | a `?` the traces resolve: a rule would make it static |
| `unobserved` | `unobserved:call:kind:lane:target` | an observed function's effect on a resource or queue that no trace shows: a coverage note |

| Option | Type | Meaning |
|---|---|---|
| `traces` | list | Trace files, globs or folders, relative to the project root. Default: `.cdec/traces/`. |
| `checks` | list | Categories to report. Default: `unpredicted`, `unmatched`. |
| `in` | list of globs | Function or class names, or `context:<name>`. Default: every function. |

```yaml
rules:
  - id: traces-agree
    type: trace-agreement
    traces: [.cdec/traces]
  - id: demonstrated-hazards
    type: forbidden-hazards
    hazards: [exposure, held_value, dual_write]
    traces: [.cdec/traces]
    evidence: observed          # only what a traced run demonstrates
```

```text
$ cdec esd shop.handlers.WalletService.debit --traces .cdec/traces
    s5 await      record()  [W]  — …; write → db (audit_log) ◉  ◉×2 (plugins.audit.SqlAudit.record)
hazard [error, observed] exposure: Lost update on db (wallets): … Observed: in trace a1a1a1a1,
  another run of shop.handlers.WalletService.debit writes db (wallets) (trace b2b2b2b2)
  inside the 34 ms window s1 → s4.
```

See [the traced wallet case](../tests/cases/effects/trace-agreement/python/wallet-traced/README.md).

### `cdec explain <key>`

`cdec explain E-…` prints the evidence behind one finding:

- its rule, location and message;
- the call chain behind each effect;
- for a hazard: its steps, the other writers and the fix;
- how to accept it, or the rebaseline command when it cannot be accepted.

`--diagram` appends the function's spine. It works for every engine's keys; the behaviour
evidence is added for `E-` keys.

### `analysis: effects` — tag conformance on effect summaries

`tag-conformance` takes an `analysis` option, `heuristic` (the default) or `effects`:

```yaml
  - id: tags-must-be-honoured
    type: tag-conformance
    analysis: effects
```

With `effects`, for Python and C# (and TypeScript for `@stateless`):

| Tag | Checked as | Detail |
|---|---|---|
| `@immutable` | no `M` on the class's fields outside its constructors, from any function | `method.field`, or `Writer.qn.field` |
| `@stateless` | the same, also on fields inherited from project bases and below a field (`p.box.value = 1`); the attribute, cache and deep checks do not change | `method.field`, or `Writer.qn.field` |
| `@no_side_effects` | no `R W E N`, no `M` except on fresh objects; `allow` honoured; `?` silent | `operation:kind:lane` |
| `@factory` / `@no_instantiation` | over **resolved** constructions (import aliases, `module.Class(...)`, C# target-typed `new()`) | `method->Type` |

`@pure` and `@effects` are checked whenever they are present, under either analysis. Other
languages keep the heuristics. Details of findings that both analyses produce are the same,
so switching analysis keeps existing exceptions valid; `cdec check -A rules` accepts the new
findings in one reviewable diff.

### `pure`

**Fails when** the operation's transitive summary is not empty — including any unresolved
call. `allow` is honoured. Detail `operation:kind:lane` (`apply:?:?` for an unknown).

```python
@pure
def norm(xs: list[float]) -> float:
    return sum(x * x for x in xs) ** 0.5      # passes

@pure
def apply(fn, x: float) -> float:
    return fn(x)                              # fails: unresolved call
```

### `effects`

**Declares** the operation's effect signature; the inferred one must match **both ways**:

- an inferred effect the tag does not list is `operation:undeclared:kind:lane`;
- a listed glob no inferred effect matches is `operation:stale:kind:glob`.

| Parameter | Meaning |
|---|---|
| `reads` | lane globs for `R` |
| `writes` | lane globs for `W` and `M` |
| `emits` | lane globs for `E` |
| `nondeterministic` | `True` permits `N` |

```python
@effects(emits=["topic:orders.*"])
def place(self, order_id: str) -> None:
    self.bus.publish("orders.placed", {"id": order_id})
```

### `spine`

**Watches** a function: the main loop of a game, the handler of a request, the step of a
simulation. It is the function a team wants to follow from one version to the next.

- It is listed first on the **Behaviour** page of `cdec ui`, under *Watched spines*, and by
  `cdec spines`.
- In Python and C#, the parser draws it as a **UML sequence** (named after `name`, or
  `Class.method`), so it is on the **Diagrams** page, in the XMI, and in `cdec diff` and
  proposals. TypeScript functions get the execution spine, not a UML sequence.
- A `spine` entry of `traits:` in `rules.yaml` gives the same sequence as the tag. When one
  entry selects several functions, the first gets `name` and each other one gets
  `Class.method`. When the code has the tag too, the tag gives the name.
- Every snapshot records its execution spine (`<id>.diagrams.json`), so a snapshot can be
  compared with the code of now.

| Parameter | Meaning |
|---|---|
| `name` | The title of the diagram. |
| `allow` | Lane globs. A static effect on a lane outside them fails: `fn:outside:kind:lane`. |
| `forbid` | Hazard kinds (`exposure`, `dual_write`, `unobserved_future`, …). The spine showing one fails: `fn:hazard:kind:lane`. |
| `locked` | `True`: the [`spine-lock`](#spine-lock) rule freezes the shape of the spine. |

```python
from cdec_rules import spine

class Game:
    @spine(name="Game loop", allow=["self", "Game.World.*"], forbid=["exposure"], locked=True)
    def tick(self, dt: float) -> None:
        self.input.poll()
        self.world.step(dt)
        self.renderer.draw(self.world)    # fails `allow` if Renderer state is not listed
```

```csharp
[Spine(Name = "Game loop", Allow = new[] { "Game.World.*" }, Locked = true)]
public void Tick(float dt) { _world.Step(dt); _renderer.Draw(_world); }
```

`allow` and `forbid` are checked by `tag-conformance` in every language of the behaviour
model; an unknown effect (`?`) is never inside `allow`.

### `context`, `multiplicity`, `owns`, `invariant`

Captured on the model (badges, XMI, diff, `frozen-rules`) and read by the behavioural rules:

- `@context("simulation")` — names the execution context of a class or operation; the
  `contexts:` map in `rules.yaml` does the same by glob (tags win).
  `forbidden-effects` selects with `in: ["context:simulation"]`.
- `@multiplicity("1" | "N" | "?")` — how many instances run at once.
- `@owns("lane")` — declared data ownership: only the class and its subclasses write the
  lane. A bare field name means the class's own field (`@owns("count")`), anything else is a
  canonical lane glob (`db`, `Game.SceneManager._entities`). Checked by `tag-conformance`
  through effect summaries; the detail is `Writer.qn->lane`.
- `@invariant("expr")` — fields that must change together (`count == len(commands)`). A
  method of the class that changes some of the named fields but not the others fails, with
  detail `method:expr`. The hazard `reentrant_partial_state` reads the same tag.

```python
@owns("count")
@invariant("count == len(commands)")
class Planner:
    def add(self, c: Command) -> None:     # passes: both change
        self.commands.append(c)
        self.count = len(self.commands)

    def reset(self) -> None:               # fails the invariant: commands without count
        self.commands.clear()

class AuditSystem:
    def collect(self, planner: Planner) -> None:
        planner.count += 1                 # fails @owns: game.AuditSystem.collect->game.Planner.count
```

---

# 9 · Solution architecture

`cdec architecture` draws the system one level above classes: **containers** (services,
apps, jobs), **data stores**, **topics and queues**, and **external systems**, with the
**relations** between them. Nothing is drawn by hand. The view is derived from:

| Element | Derived from |
|---|---|
| a service or app | its entry point: a `.csproj` (`Microsoft.NET.Sdk.Web` → ASP.NET Core service, `Sdk.Worker`, `OutputType Exe` → app; libraries are skipped), a `package.json` (server or app dependencies), a Python app (`FastAPI()`, `Flask(__name__)`, Starlette, Quart, Sanic, Django's `manage.py`) |
| how many run (`×1`, `×N`) | `docker-compose` `deploy.replicas`/`scale` (default 1), Kubernetes `replicas` and `HorizontalPodAutoscaler.maxReplicas`, Helm `replicaCount`/`autoscaling` |
| a store or broker | an image-only compose service or Kubernetes workload (`postgres:16` → PostgreSQL 16, `bitnami/kafka` → Kafka, `redis` → Redis, …), or a Terraform resource (`aws_db_instance`, `aws_sqs_queue`, …) |
| a job | a Kubernetes `CronJob` or `Job` |
| a relation | each container's **direct effects** (§8): a write on lane `db` lands on the store that serves `db`, an emit on `kafka` with target `orders` on the broker, via topic `orders`; an HTTP call lands on the container whose host it names (compose service, Kubernetes `Service`, environment URL), or on an external system |
| an external system | an SDK lane (`stripe`), an outbound host (`hooks.slack.com`), or `externals:` |

Each container is analysed in its own language (`python`, `csharp`, `typescript`), with the
same `.cdec/effects.yaml`. A container that runs as `×N` analyses with multiplicity `N`,
so its hazards account for replicas.

A relation is keyed `from → to (via)`: the table, topic or route is part of its identity, so
a new table write never hides behind an allowed one. Its **style** is `sync` (calls), `async`
(topics) or `data` (stores); its **kinds** are `R`, `W`, `E` and `calls`; its **evidence**
is the functions and lines behind it. What static analysis cannot place — a URL built at
run time, a `db` lane with two candidate stores — is listed as **unresolved** with the
reason, never guessed.

### `.cdec/architecture.yaml` — the declared layer

Only the decisions are written down. `cdec architecture --derive` writes a first one that
declares every derived relation; review it and delete what should not exist.

```yaml
root: .                     # the repository, relative to the folder holding .cdec/
systems:
  shop: {label: Order platform, owner: team-platform}
containers:                 # optional: name, group or describe a container
  orders: {system: shop, owner: team-orders, label: Orders}
  legacy: {path: services/legacy, language: python, kind: service}   # declare one
stores:                     # which lanes land on which store or broker
  postgres: {lanes: [db]}
externals:                  # SDK lanes and outbound hosts
  stripe: {label: Stripe, lanes: [stripe], hosts: [api.stripe.com]}
relations:                  # the allowed relations; every other one is undeclared
  - {from: orders, to: postgres, via: orders, kinds: [W], why: "ADR-12"}
  - {from: payments, to: stripe}                   # no via: any route
ownership:                  # who may write a table or topic
  postgres/orders: orders
```

### `architecture`

**Fails when** the derived view disagrees with the declared layer or the pinned baseline.
Its issues key as `R-`, like the reference gate.

| Category | Detail | Fails when |
|---|---|---|
| `undeclared` | `undeclared:from->to:via` | the code has a relation no declared relation allows |
| `undeclared-kind` | `undeclared-kind:from->to:via:kind` | a declared relation is used with a kind it does not list |
| `stale` | `stale:from->to:via` | a declared relation that no code derives |
| `ownership` | `ownership:store/via` | a container writes data `ownership:` gives to another |
| `hazard` | `hazard:kind:from->to:via` | a hazard listed in `hazards:` is on a relation's evidence |
| `new-container`, `removed-container` | `new-container:id` | the containers changed since the baseline |
| `new-relation`, `removed-relation` | `new-relation:from->to:via` | the relations changed since the baseline |
| `unpredicted` | `unpredicted:from->to:via` | with `traces:`, a relation that ran but that no code derives |

```yaml
- id: platform-architecture
  type: architecture
  hazards: [dual_write]         # hazards to report on relations (default: none)
  # checks: [undeclared, stale] # default: every category the inputs make possible
  # baseline: .cdec/architecture.json
  # traces: [.cdec/traces]     # mark the relations that ran; fill URLs built at run time
```

The baseline (`.cdec/architecture.json`) is pinned with `cdec architecture --pin`, or with
`cdec check --automatic-exceptions reference`, so approving an architectural change is part
of its pull request. Without a declared layer, a baseline or `hazards:`, the rule is skipped.

A hazard rolls up onto a relation when it is on the relation's lane and at the step of its
evidence: the dual write of `OrderService.place` (write `db`, then emit `kafka`) is reported
on `orders → kafka (orders)`. Run `cdec esd` on the function to see the spine.

```text
relation                           style  kinds  declared  derived  finding
orders → kafka (orders)            async  E      yes       yes      dual_write@app.OrderService.place
payments → postgres (orders)       data   W      no        yes      undeclared
notifications → kafka (payments)   async  R      yes       no       stale
```

Opt-in effect packs for services: `confluent-kafka` (C# producers and consumers, the topic
as target) and `stripe-dotnet` (Stripe services as lane `stripe`). See
[the order-platform case](../tests/cases/architecture/architecture/polyglot/order-platform/README.md)
and [CLI reference](CLI_REFERENCE.md).

---

## Where to go next

- **[Tutorial](TUTORIAL.md)** — the guided path from "I have a codebase" to "CI rejects
  architectural violations".
- **[CLI reference](CLI_REFERENCE.md)** — every command, flag, and config file.
- **[Per-language guides](languages/README.md)** — the same workflow in each language's own
  idiom, with its parser gotchas and a runnable demo.
- **[Examples](../examples/README.md)** — `python_demo`, `csharp_demo`, `odin_demo`,
  `lua_demo` and `julia_demo` each ship a fully-commented `rules.yaml`, tagged classes, a
  committed lock, and one intentional seeded violation.

```bash
make demo      # runs all the engines against both demos
```
