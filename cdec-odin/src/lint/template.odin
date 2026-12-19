// The `rules.yaml` that `cdec init` writes (`cli/scaffold.py::_RULES_TEMPLATE`).
// `{lang}` and `{source}` are replaced; `{{` and `}}` are literal braces.
package lint

RULES_TEMPLATE :: `# ============================================================================
# .cdec/rules.yaml — everything ` + "`" + `cdec check` + "`" + ` needs, in one committed file.
#
#   settings     what to check and where           (below)
#   rules:       the laws that are enforced        (below)
#   exceptions:  violations you accepted, and why  (written by the tool)
#   locks:       digests of frozen implementations (written by the tool)
#
# The last two live in a marked section at the end of the file. The tool
# rewrites only that section, so every comment and message you write up here
# survives untouched.
#
# One command runs all of it:
#
#   cdec check                                   verify everything
#   cdec check --automatic-exceptions reference  snapshot .cdec/reference.xmi
#   cdec check --automatic-exceptions rules      grandfather today's violations
#   cdec check --automatic-exceptions locks      record digests for @locked code
#   cdec exceptions allow V-1A2B3C4D --reason .. accept one issue, with a reason
# ============================================================================

language: {lang}    # python | csharp | typescript | svelte | odin | lua | julia
source: {source}    # the code that every step reads: a folder, or a list [src, tools/src]

# Optional: one folder, or a list, for one step. A step with no entry reads ` + "`" + `source` + "`" + `.
# The class names come from the folder, so two steps that compare their models
# (check and snapshots, a proposal and the code) need matching folders.
# scopes:
#   diagrams: src/app     # the code on the Diagrams page
#   snapshots: src/app    # the reference snapshot and the checkpoints
#   proposals: src/app    # the code that a proposal is compared with
#   check: src/app        # ` + "`" + `cdec check` + "`" + `, the issues and the locks

# The baseline every ` + "`" + `scope: diff` + "`" + ` rule compares against, and the model the
# ` + "`" + `reference-architecture` + "`" + ` rule gates on. ` + "`" + `cdec init` + "`" + ` snapshots it for you;
# re-snapshot with ` + "`" + `cdec check --automatic-exceptions reference` + "`" + `.
reference: .cdec/reference.xmi

# ` + "`" + `.cdec/history/` + "`" + ` records the reference model each time it changes, with the
# reason: the start, each goal, each checkpoint. ` + "`" + `cdec history` + "`" + ` lists the
# entries and ` + "`" + `cdec ui` + "`" + ` plays them. Uncomment the next line to turn it off.
# history: false

output:
  json: null       # optional default for --json-out
  log: null        # optional default for --log-out

# ---------------------------------------------------------------------------
# Rules. Every entry takes:
#   id        — stable identifier, and the heading violations are grouped under
#   type      — which rule to run (list below)
#   severity  — error | warning | off
#   scope     — diff | snapshot (defaults per rule type)
#   message   — what to print when it fires. Supports {{placeholders}} and YAML
#               block scalars (` + "`" + `message: |` + "`" + `). USE IT: a rule that explains why
#               it exists teaches; one that just says "violation" breeds
#               resentment.
#   ignore    — list of qualified-name globs to exempt. ` + "`" + `*` + "`" + ` matches across
#               dots, and ` + "`" + `pkg.**` + "`" + ` covers ` + "`" + `pkg` + "`" + ` itself and everything under it
#
# The rules can live here, or in ` + "`" + `.cdec/rules/*.yaml` + "`" + ` (one ` + "`" + `rules:` + "`" + ` list per
# file), but not in both — a project with laws in two places fails the run.
# With the folder, ` + "`" + `cdec check` + "`" + ` runs every file in it and
# ` + "`" + `cdec check --rules-file NAME` + "`" + ` runs a subset.
#
# ` + "`" + `cdec check` + "`" + ` is opt-in — an empty list enforces nothing. Add laws one at a
# time, as the team agrees on them.
#
# --- model rules (read the parsed architecture) ---
#   no-new-classes, no-removed-classes ....... structural drift  (scope: diff)
#   new-class-constraints .................... a new class extends an approved
#                                              base and obeys its ` + "`" + `csharp:` + "`" + ` or
#                                              ` + "`" + `python:` + "`" + ` block (diff)
#   frozen-members ........................... a class's public shape (diff)
#   frozen-rules ............................. the constraint tags themselves (diff)
#   forbidden-references ..................... class A may not reference class B
#   forbidden-package-references ............. package A may not reference package B
#   no-cyclic-package-dependencies ........... no dependency cycles
#   layer-dependencies ....................... @layer tags + an allowed-direction matrix
#   subclass-naming .......................... subclasses of X must be named Y
#   dangling-classes ......................... nothing references this class
#   max-class-fanout ......................... a class references too many others
#
# --- source rules (re-read the code itself) ---
#   tag-conformance .......................... the implementation obeys its
#                                              @sealed / @immutable / @factory /
#                                              @no_instantiation tags
#   implementation-locks ..................... an @locked body may not change
#   reference-architecture ................... no structural deviation from
#                                              reference.xmi at all
#   abstraction-candidates ................... functions and classes that do
#                                              the same job (cdec abstractions)
#
# Placeholders available in ` + "`" + `message` + "`" + `, by type:
#   no-new-classes / no-removed-classes / dangling-classes:
#     {{qualified_name}}                (max-class-fanout adds {{fanout}}, {{limit}})
#   new-class-constraints:     {{qualified_name}}, {{name}}, {{reason}}
#   frozen-members:            {{qualified_name}}, {{member}}, {{kind}}, {{action}}
#   forbidden-*-references:    {{qualified_name}}, {{source}}, {{target}}
#   subclass-naming:           {{qualified_name}}, {{name}}, {{base}}, {{pattern}}
#   no-cyclic-package-dependencies: {{cycle}}
#   frozen-rules:              {{qualified_name}}, {{rule}}, {{member}}, {{action}}
#   layer-dependencies:        {{qualified_name}}, {{source}}, {{target}},
#                              {{source_layer}}, {{target_layer}}
#   tag-conformance:           {{qualified_name}}, {{rule}}, {{detail}}, {{message}}
#   implementation-locks:      {{qualified_name}}, {{kind}}, {{message}}
#   reference-architecture:    {{qualified_name}}, {{category}}, {{member}}, {{message}}
#   abstraction-candidates:    {{a}}, {{b}}, {{verdict}}, {{score}}, {{reason}},
#                              {{notes}}, {{hint}}
#
# Every rule and every source tag is documented with options and worked
# pass/fail examples in docs/RULES_CATALOGUE.md.
# ---------------------------------------------------------------------------

rules: []

# Examples — uncomment and adapt:
#
# - id: domain-must-not-depend-on-ui
#   type: forbidden-package-references
#   severity: error
#   from: ["myapp.domain.**"]
#   to:   ["myapp.ui.**"]
#   message: |
#     Layering violation: '{{source}}' must not depend on '{{target}}'.
#     The domain is pure business rules; move the reference to whichever
#     package owns the workflow.
#
# - id: no-new-classes
#   type: no-new-classes
#   severity: error
#   ignore: ["tests.**"]
#
# - id: layering
#   type: layer-dependencies
#   severity: error
#   allow:
#     ui:     [domain]
#     domain: [data]
#     data:   []
#
# - id: tags-must-be-honoured
#   type: tag-conformance
#   severity: error
#
# - id: frozen-implementations
#   type: implementation-locks
#   severity: error
#
# - id: public-shape-is-frozen
#   type: reference-architecture
#   severity: error
#
# - id: duplicated-logic
#   type: abstraction-candidates
#   severity: warning
#   verdicts: [equivalent, guard-extension, parameterizable]
`
