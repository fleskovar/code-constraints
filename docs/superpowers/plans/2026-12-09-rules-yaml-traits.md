# Traits in rules.yaml Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `rules.yaml` can give any catalog tag to classes and methods. Every check, diagram and web view treats a trait the same whatever its origin, and a disagreement between the code and YAML is reported as a non-waivable conflict.

**Architecture:** A new module `core/traits.py` loads a `traits:` section, plus the traits implied by `stateless-classes` and `implementation-locks.targets`. Right after every parse it adds them to the model as `RuleAnnotation`s with an `origins` field that equality ignores. Conflicts are read from the model: one element with two annotations of the same tag. The body checks merge the YAML-only annotations over the tags they read from the source. When there is a conflict, the engine runs once per "view" (code wins, YAML wins) and keeps the union of the findings. Graph payloads carry the origins and the conflicts, and the Svelte views only render them.

**Tech Stack:** Python 3.12, PyYAML, lxml (XMI), tree-sitter, FastAPI, Svelte 5 + SvelteFlow.

**Spec:** `docs/superpowers/specs/2026-12-09-rules-yaml-traits-design.md`

## Global Constraints

- The traits are the catalog tags (`core/rules.py` `RULE_CATALOG`). Targets: `classes` selects `"class"`, `methods` selects `"operation"` and free functions.
- Origins:
  - `"code"`;
  - `"rules.yaml#traits[<index>]"`;
  - `"rule:<id>"` for `stateless-classes` and `implementation-locks.targets`.
- An empty `origins` tuple means the code only.
- `origins` is never part of equality, of a diff, of `frozen-rules`, or of a finding key.
- A conflict is the same tag on one element with options that differ after normalisation:
  - literals are parsed, and the boolean spelling of every language is accepted;
  - option names are compared case-insensitively;
  - lists are compared as sets;
  - an option left out equals its catalog default.
- A table of contradicting pairs exists and is empty: `CONTRADICTIONS: frozenset[frozenset[str]] = frozenset()`.
- Conflict findings: rule id `trait-conflict`, key engine `traits`, prefix `T`, `waivable=False`, signature = the tag id.
- Conflict message wording: `'<qn>' declares trait '<tag>' <n> times with different options: <decl> and <decl>. cdec will not choose. Change the tag in the code, change the entry in .cdec/rules.yaml, or delete one of them.`
  - A code declaration reads `in code (<file>:<line>) <tag text>`.
  - A YAML declaration reads `in .cdec/rules.yaml:<line> (traits[<i>]) <tag text>`.
  - A rule declaration reads `in rule '<id>' <tag text>`.
- An invalid `traits:` section stops the run.
  - `TraitsError` (a `ValueError`) names the entry index and the key.
  - `parse_source` re-raises it as `PipelineError`.
- `traits:` lives in `.cdec/rules.yaml`, also with the folder layout. It is not a managed section.
- The compiled Odin backend (`backend: odin`) is out of scope.
- The frontend has no test setup. All logic lives in Python payloads, and the views render them.

## Review Focus

1. **The same options in different spellings must not conflict:** `@stateless(Mode="init", Deep=true)` in C# against `stateless: {mode: init, deep: true}`, and `allow` lists in a different order. [Task 3: `test_same_options_in_other_spelling_do_not_conflict`]
2. **An older baseline XMI with no `origins` attribute** must read as code-only, and `frozen-rules` must stay quiet when a trait moves from the code to YAML. [Task 1: `test_xmi_without_origins_reads_as_code`; Task 3: `test_frozen_rules_quiet_when_trait_moves_to_yaml`]
3. **A project with the folder layout (`.cdec/rules/*.yaml`)** must still read `traits:` from `.cdec/rules.yaml`, and the rule-implied traits from every rules file. [Task 2: `test_traits_read_with_folder_layout`]
4. **A conflict must not hide either side:** the code side and the YAML side are both checked. [Task 5: `test_both_sides_of_a_conflict_are_checked`]
5. **A `stateless-classes` class must not be reported twice** (once under `F-` from the overlay, once under `V-`). [Task 8: `test_rule_implied_stateless_is_not_checked_twice`]

---

### Task 1: The model carries origins

**Files:**
- Modify:
  - `src/code_constraints/core/model.py:63-71` (`RuleAnnotation`)
  - `src/code_constraints/core/xmi_writer.py:365-380` (`_write_rules`)
  - the matching reader in `src/code_constraints/core/xmi_reader.py`
  - `src/code_constraints/core/rules.py` (`RuleSpec.defaults`)
  - `src/code_constraints/core/keys.py` (`ENGINE_PREFIX["traits"] = "T"`, `KEY_RE`)
- Test: `tests/test_traits.py` (new)

**Interfaces:**
- Produces:
  - `RuleAnnotation.origins: tuple[str, ...] = field(default=(), compare=False)`
  - `RuleSpec.defaults: Mapping[str, object] = MappingProxyType({})`. `stateless` gets `{"mode": "strict", "deep": False, "allow": []}`.
  - The key prefix `T`.

- [ ] **Step 1: Write the failing tests**

```python
def test_origins_do_not_take_part_in_equality():
    assert RuleAnnotation("sealed") == RuleAnnotation("sealed", origins=("rules.yaml#traits[0]",))

def test_xmi_round_trips_origins(tmp_path): ...       # write_project/read_project, origins equal ("code", "rules.yaml#traits[2]")

def test_xmi_without_origins_reads_as_code(tmp_path): ...   # Review Focus 2: an XMI written before this change -> origins == ()

def test_stateless_defaults_in_catalog():
    assert dict(by_id("stateless").defaults) == {"mode": "strict", "deep": False, "allow": []}

def test_trait_conflict_key_has_t_prefix():
    v = Violation(rule_id="trait-conflict", severity="error", qualified_name="a.B", message="m",
                  signature="sealed", key_engine="traits", waivable=False)
    assert v.key().startswith("T-") and KEY_RE.search(v.key())
```

- [ ] **Step 2: Run the tests.** Run: `.venv/Scripts/python -m pytest tests/test_traits.py -q -p no:cacheprovider`. Expected: FAIL (`origins` unknown).
- [ ] **Step 3: Implement.**
  - Add the field.
  - The XMI writer emits `origins="a b"` (space-joined) only when the tuple is non-empty. The reader splits it, and a missing attribute gives `()`.
  - Add `defaults` to `RuleSpec`.
  - Add `"traits": "T"` to `ENGINE_PREFIX`, and `T` to the `KEY_RE` character class.
- [ ] **Step 4: Run the tests, then the full suite.** Expected: PASS. Existing XMI golden files are unchanged, because the attribute is absent when origins are empty.
- [ ] **Step 5: Commit** `git commit -m "Record where a tag was declared"`

### Task 2: Load the `traits:` section

**Files:**
- Create: `src/code_constraints/core/traits.py`
- Test: `tests/test_traits.py`

**Interfaces:**
- Consumes: `RULE_CATALOG`, `by_id`, `lint.config.rule_files`, `core.rulesdoc.RULES_FILENAME`.
- Produces:
  - `class TraitsError(ValueError)`
  - `@dataclass(frozen=True) class TraitEntry`, with fields:
    - `origin: str`
    - `selector: Literal["classes", "methods"]`
    - `globs: tuple[str, ...]`
    - `ignore: tuple[str, ...]`
    - `tags: tuple[tuple[str, tuple[object, ...], tuple[tuple[str, object], ...]], ...]` (tag id, positional values, keyword values; all are Python values)
    - `line: int`
  - `load_traits(config_dir: Path | None) -> list[TraitEntry]`. It returns:
    - the `traits:` entries of `rules.yaml`, with `line` from `yaml.compose` marks (1-based);
    - one entry per `stateless-classes` rule (`origin="rule:<id>"`, selector `classes`, tag `stateless` with its mode/deep/allow);
    - one entry per `implementation-locks` rule with `targets` (two entries, `classes` and `methods`, tag `locked`).
  - `render(value: object) -> str` gives the source text for a kwarg value:
    - a string is JSON-quoted;
    - a bool is `true`/`false`;
    - a number is `str()`;
    - a list is a JSON list.

- [ ] **Step 1: Write the failing tests:**
  - `test_load_reads_entries_with_origin_and_line`: two entries; asserts the origins `rules.yaml#traits[0]` and `[1]`, the lines, and the tags.
  - `test_true_scalar_and_mapping_values`:
    - `sealed: true` gives no args or kwargs;
    - `layer: domain` gives args `("domain",)`;
    - `stateless: {Mode: init}` gives kwargs `(("mode", "init"),)`, with lower-cased names.
  - `test_invalid_entries_raise` (parametrized):
    - an unknown tag, where the message has `traits[0]` and `unknown trait 'imutable'`;
    - `sealed` under `methods`;
    - an unknown option;
    - no selector;
    - two selectors;
    - `traits` that is not a list.
  - `test_traits_read_with_folder_layout` (Review Focus 3): `traits:` in `rules.yaml` and a `stateless-classes` rule in `.cdec/rules/a.yaml` give both entries.
  - `test_rule_implied_entries`: `stateless-classes` and `implementation-locks.targets` give `rule:<id>` entries.
  - `test_missing_config_gives_no_traits`: `load_traits(None) == []`, and the same for a folder with no `rules.yaml`.
- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `load_traits`, the validation and `render` in `core/traits.py`. Read the YAML with `yaml.compose` and then construct, so each entry keeps its line.
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Load traits from rules.yaml"`

### Task 3: The overlay, the comparison and the views

**Files:**
- Modify:
  - `src/code_constraints/core/traits.py`
  - `src/code_constraints/lint/pipeline.py:34` (`parse_source`)
  - `src/code_constraints/enforce/engine.py:189` (`_parse`)
- Test: `tests/test_traits.py`

**Interfaces:**
- Consumes: Task 2.
- Produces:
  - `apply_traits(project: Project, entries: list[TraitEntry], language: str) -> Project`. It mutates and returns the project.
    - For each matching element it adds a `RuleAnnotation` whose kwargs and args are rendered with `render` and whose `origins=(entry.origin,)`.
    - It matches `classes` globs against `Class.qualified_name`, and `methods` globs against `f"{cls.qualified_name}.{op.name}"`.
    - On an existing annotation of the same tag that `same_options` accepts, it does not add a new one. It extends the existing one's origins, adding `"code"` first when the existing one had `()`.
  - `same_options(tag: str, a: RuleAnnotation, b: RuleAnnotation) -> bool`. It normalises as the Global Constraints say, using `RuleSpec.defaults`.
  - `@dataclass(frozen=True) class Declaration`, with fields:
    - `origin: str` (`"code"` for a code annotation)
    - `text: str` (the tag as written, e.g. `@stateless(mode="init")`)
    - `file: str`
    - `line: int`
  - `@dataclass(frozen=True) class Conflict`, with fields:
    - `qualified_name: str` (the class qn, or `Class.method`)
    - `tag: str`
    - `declarations: tuple[Declaration, ...]`
  - `conflicts(project: Project, entries: list[TraitEntry] | None = None) -> list[Conflict]`.
    - Elements with two or more annotations of one tag that `same_options` rejects, or with a pair of tags in `CONTRADICTIONS`.
    - `entries` gives YAML declarations their line.
    - Elements whose status is `REMOVED` are skipped.
  - `views(project: Project) -> list[Project]`.
    - With no conflict, it returns `[project]`.
    - Otherwise it returns two deep copies, in this order:
      - the code view: conflicting annotations that do not have the code origin are removed;
      - the YAML view: conflicting annotations from code are removed.
  - `is_code(rule: RuleAnnotation) -> bool`: `not rule.origins or "code" in rule.origins`.
  - `overlay_source(project: Project, source: Path, language: str) -> Project` calls `apply_traits(project, load_traits(find_config_dir(source)), language)`.
  - `parse_source` and `enforce.engine._parse` call `overlay_source` on their result. `parse_source` wraps `TraitsError` in `PipelineError`.

- [ ] **Step 1: Write the failing tests:**
  - `test_overlay_adds_trait_with_origin`: a Python project with `.cdec/rules.yaml` `traits: [{classes: ["app.*"], immutable: true}]`. After `parse_source`, `app.A` has `immutable` with origins `("rules.yaml#traits[0]",)`.
  - `test_overlay_method_selector`: `methods: ["app.A.run"]`, `pure: true`. The op `run` gets the tag; `A` does not.
  - `test_agreeing_duplicate_is_one_annotation`: `@sealed` in the code and `sealed: true` in YAML give one `sealed` with origins `("code", "rules.yaml#traits[0]")`, and `conflicts == []`.
  - `test_same_options_in_other_spelling_do_not_conflict` (Review Focus 1): a C# `[Stateless(Mode = "init", Deep = true, Allow = new[] { "B", "A" })]` against YAML `{mode: init, deep: true, allow: [A, B]}`, and a Python `@stateless` against `{mode: strict}`.
  - `test_code_and_yaml_conflict`:
    - `@stateless(mode="strict")` against `mode: init` gives one `Conflict`, with two declarations whose origins are `code` and `rules.yaml#traits[0]`, and whose file and line are correct;
    - the YAML line is the entry's line in `rules.yaml`.
  - `test_yaml_and_yaml_conflict`: two entries with `layer: a` and `layer: b` on one class.
  - `test_views_split_a_conflict`:
    - `views()` returns two projects;
    - the first has only the code `stateless`, the second only the YAML one;
    - the input project is unchanged.
  - `test_glob_matching_nothing_is_silent`
  - `test_invalid_traits_stop_parse_source`: raises `PipelineError` naming `traits[0]`.
  - `test_frozen_rules_quiet_when_trait_moves_to_yaml` (Review Focus 2): baseline with `@immutable` in the code; head without the tag but with `immutable: true` in YAML; `run_checks` with `frozen-rules` gives no violation.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces above. For a code annotation, `Declaration.text` is rendered as `@<python_name>(k=v, …)` in the project's language spelling of the catalog name. The location is the class's or the operation's location (the class's when the op has none).
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Add traits from rules.yaml to the model after parsing"`

### Task 4: Conflicts fail `cdec check`

**Files:**
- Modify:
  - `src/code_constraints/lint/engine.py` (`run_checks`)
  - the JSON report, if it filters by engine (`src/code_constraints/lint/report.py`)
  - `src/code_constraints/mcp/server.py` (the docstring lists `T-`)
- Test: `tests/test_traits.py`

**Interfaces:**
- Consumes: `conflicts`, `Conflict`.
- Produces: `conflict_violations(project: Project, source: Path | None) -> list[Violation]` in `core/traits.py`. `run_checks` appends these before applying exceptions, whatever rules are configured.

- [ ] **Step 1: Write the failing tests:**
  - `test_conflict_is_a_t_violation`:
    - a key starting with `T-`;
    - the message contains both declarations, and `Change the tag in the code, change the entry in .cdec/rules.yaml, or delete one of them`;
    - `report.passed is False`.
  - `test_conflict_cannot_be_waived`: an exception with that key in `rules.yaml` still fails.
  - `test_no_conflict_no_violation`
  - `test_cli_check_reports_conflict`: `cdec check` through `CliRunner` exits non-zero and prints `T-`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Report trait conflicts as errors that cannot be waived"`

### Task 5: Python and C# body checks honour YAML traits; conflicts check both sides

**Files:**
- Modify:
  - `src/code_constraints/python/conformance.py` (`_analyze_class`, `_analyze_module` free functions)
  - `src/code_constraints/csharp/conformance.py` (`_analyze_class`)
  - `src/code_constraints/enforce/engine.py` (`enforce`, `_enforce_heuristic`)
  - `src/code_constraints/enforce/stateless.py` (`tagged_targets`)
- Create: case folders under `tests/cases/enforce/traits/`:
  - `python/yaml-immutable`
  - `python/yaml-no-instantiation`
  - `python/conflict`
  - `csharp/yaml-immutable`
  - `csharp/yaml-factory`
  - `csharp/conflict`
- Test: `tests/test_traits.py`

**Interfaces:**
- Consumes: `is_code`, `views`, `load_traits`.
- Produces:
  - `yaml_rules(rules: list[RuleAnnotation]) -> dict[str, RuleAnnotation]` in `core/traits.py`: the annotations that are not code, keyed by tag.
  - `TraitIndex.for_function(qn: str) -> list[RuleAnnotation]`, from `load_traits` `methods` entries, for free functions that the model does not carry. Built by `TraitIndex.load(root: Path, language: str)`.
- Rules for the checks:
  - Each analyzer merges `yaml_rules(...)` of the model class or operation over its source rule map (the YAML wins).
  - `enforce` runs `_enforce_heuristic` and the effects step once per view of `views(project)`, and de-duplicates findings by `(rule, qualified_name, detail)`.
  - `tagged_targets` skips annotations whose every origin starts with `rule:`. The `stateless-classes` rule checks those itself.

- [ ] **Step 1: Write the failing tests:**
  - `test_yaml_trait_gives_same_findings_as_code_tag` (parametrized over python and csharp, and over `immutable`, `no-instantiation`, `factory` and `stateless`): two trees, one with the code tag and one with the YAML trait. The `enforce()` details and keys are equal.
  - `test_both_sides_of_a_conflict_are_checked` (Review Focus 4): code `@stateless(mode="init")` and YAML `stateless: {mode: strict}`, on a class with an instance field written only in `__init__`. The result has the strict finding `attr:x`.
  - `test_yaml_trait_on_free_function`: Python `methods: ["app.svc.build"]`, `no-instantiation: true`. The construction in `build` is flagged.
  - The case folders above, run by the case runner, with baselines generated using `UPDATE_BASELINES=1`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Check traits from rules.yaml in Python and C# bodies"`

### Task 6: Julia, Lua and Odin function tags honour YAML traits

**Files:**
- Modify: `src/code_constraints/{julia,lua,odin}/conformance.py` (the function-level tag maps)
- Create: case folders `tests/cases/enforce/traits/{julia,lua,odin}/yaml-immutable` and `.../yaml-no-instantiation`
- Test: `tests/test_traits.py`

**Interfaces:**
- Consumes: `yaml_rules`, `TraitIndex`.

- [ ] **Step 1: Write the failing tests.** Extend `test_yaml_trait_gives_same_findings_as_code_tag` to julia, lua and odin for `immutable` (class) and `no-instantiation` (function, method).
- [ ] **Step 2: Run them.** Expected: FAIL on the function-level rows. The class rows may already pass, because these languages read class tags from the model.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Check traits from rules.yaml in Julia, Lua and Odin bodies"`

### Task 7: The effects engine honours YAML traits

**Files:**
- Modify:
  - `src/code_constraints/effects/__init__.py` (`build_behaviour`)
  - `src/code_constraints/enforce/engine.py` (the effects step per view)
- Create: case folders `tests/cases/enforce/traits/python/yaml-pure`, `typescript/yaml-pure`
- Test: `tests/test_traits.py`

**Interfaces:**
- Produces: `overlay_function_tags(facts: dict[str, FunctionFacts], project: Project, index: TraitIndex) -> dict[str, FunctionFacts]`.
  - It returns copies (`dataclasses.replace`) whose `tags` have the YAML-only tags merged in, as kwarg dicts of rendered text.
  - It is called in `build_behaviour` after the cache load and `_collect`, before `infer_summaries`.
  - It never mutates cached objects.

- [ ] **Step 1: Write the failing tests:**
  - `test_yaml_pure_matches_code_pure` (python, typescript): equal findings for `@pure` in the code and `pure: true` in YAML on the method.
  - `test_yaml_spine_is_a_spine`: `spine: {name: Loop}` in YAML makes the method appear in `cdec spines` output and in `diagrams.watched`.
  - `test_cached_facts_not_mutated`: building twice, with and without traits, gives different tags and leaves the cache entry clean.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Feed traits from rules.yaml to the effects engine"`

### Task 8: Traits implied by rules

**Files:**
- Modify:
  - `src/code_constraints/lint/rules/implementation_locks.py` (the YAML-locked elements become targets)
  - `src/code_constraints/web/app.py` (the lock page uses the same targets)
- Test: `tests/test_traits.py`

**Interfaces:**
- Produces: `locked_targets(project: Project) -> list[str]` in `core/traits.py`: the qualified names whose `locked` annotation is not from code. `ImplementationLocks` adds them to its patterns as exact names.

- [ ] **Step 1: Write the failing tests:**
  - `test_rule_implied_stateless_is_not_checked_twice` (Review Focus 5): a `stateless-classes` rule over `app.*`, plus `tag-conformance`. Each finding appears once, under `V-`, and the class carries `stateless` with origin `rule:<id>`.
  - `test_yaml_locked_is_frozen`: `traits: [{methods: ["app.A.run"], locked: true}]`. Changing the body of `run` gives an `L-` violation after the lock is baselined.
  - `test_rule_targets_locked_shows_as_trait`: `implementation-locks.targets: ["app.A"]`, so `A` carries `locked` with origin `rule:<id>`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Treat stateless-classes and lock targets as traits"`

### Task 9: Graph payloads carry origins and conflicts

**Files:**
- Modify:
  - `src/code_constraints/core/graph_model.py` (`_rule`, `build_class_graph`, `build_sequence_graph`)
  - `src/code_constraints/web/behaviour.py` (the index, components, architecture and spines payloads)
- Test: `tests/test_traits.py`

**Interfaces:**
- Produces:
  - `trait_payload(rule: RuleAnnotation, conflict: bool) -> dict`, with:
    - `name`, `args`, `kwargs` (as today);
    - `origins: list[str]`;
    - `source`: one of `"code"`, `"yaml"`, `"both"`;
    - `conflict: bool`.
  - Each class node gains `conflicts`, a list of objects:
    - `tag`;
    - `declarations: [{origin, text, file, line}]`;
    - `choices`: the three choice sentences.
  - Each sequence lifeline gains `traits` (the `trait_payload` of the class it represents, if any).
  - Each behaviour function and component that maps to a class or function gains `traits`.
  - `traits_for(project: Project, qn: str) -> list[dict]` lives in `core/traits.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_class_graph_rule_has_origin_and_conflict`
  - `test_class_graph_lists_conflicts_with_choices`
  - `test_sequence_lifeline_carries_traits`
  - `test_behaviour_payloads_carry_traits`: drives the FastAPI app with `TestClient` over a registered project, as the existing web tests do, and checks the index, components and architecture.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full suite.** Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Send trait origins and conflicts to the views"`

### Task 10: The views show origin and conflicts

**Files:**
- Modify:
  - `frontend/src/lib/rules.ts` (the type and the tooltip text)
  - `frontend/src/components/diagram/ClassNode.svelte`
  - `frontend/src/components/editor/EditableClassNode.svelte`
  - `frontend/src/components/diagram/LifelineNode.svelte`
  - `frontend/src/components/diagram/DiagramLegend.svelte`
  - the behaviour views that list functions or components (`ComponentView`, `ArchitectureView`, `SpineView`, `BehaviourPage`)
- Create:
  - `frontend/src/components/diagram/TraitConflictModal.svelte`
  - `frontend/src/components/diagram/TraitChips.svelte`
- Verify: `npm run build` (and `npm run check` if the script exists) in `frontend/`; the rebuilt `frontend/dist`, committed as the repo does today.

**Interfaces:**
- Consumes: the Task 9 payloads.

- [ ] **Step 1: Mark the origin.**
  - A YAML trait badge gets a small `⚙` mark; a badge declared in both places gets `⚙+`.
  - The tooltip adds `declared in .cdec/rules.yaml (traits[i])` or `declared by rule '<id>'`.
- [ ] **Step 2: Mark conflicts.**
  - A conflicting badge uses the error colour (the existing `--err` or the red used for violations).
  - A click opens `TraitConflictModal`, which lists the declarations side by side with their file and line, and the three choices. It has no buttons that change anything.
- [ ] **Step 3: Add chips.** `TraitChips` renders `traits` in the lifelines and the behaviour views.
- [ ] **Step 4: Update the legend.** It explains the mark and the colour.
- [ ] **Step 5: Verify.**
  - Run `npm run build` in `frontend/` (Expected: success, no type errors).
  - Run the app (`cdec ui`) on `tests/cases/enforce/traits/python/conflict/inputs` and look at the class diagram, a sequence diagram and the behaviour page.
- [ ] **Step 6: Commit** `git commit -m "Show trait origins and conflicts in the diagrams"`

### Task 11: Docs

**Files:**
- Modify:
  - `docs/RULES_CATALOGUE.md`: a new section on `traits:` (syntax, origins, conflicts, the `T-` key), and links from the `stateless-classes` and tag sections
  - `docs/CLI_REFERENCE.md`: key prefixes, `traits:`
  - `docs/USER_MANUAL.md`: badges, the mark and conflicts
  - `README.md`: the feature table
  - `src/code_constraints/core/keys.py` docstring
  - `src/code_constraints/cli/scaffold.py`: a commented `traits:` example
  - the hcm bundle `tags.md` and `rules.md`
- Test: the full suite (scaffold and bundle tests).

- [ ] **Step 1: Write the docs.**
- [ ] **Step 2: Run the full suite.** Run: `.venv/Scripts/python -m pytest -q -p no:cacheprovider`. Expected: PASS.
- [ ] **Step 3: Commit** `git commit -m "Document traits in rules.yaml"`
