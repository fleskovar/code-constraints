# Stateless Classes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `@stateless(mode=…, deep=…, allow=[…])` constraint tag and a `stateless-classes` rule type in `rules.yaml`. Both fail `cdec check` when a selected class holds state.

**Architecture:** The new module `enforce/stateless.py` holds one shared checker.

- **Structural part**, the same in every language. It reads `Project` class attributes and walks project base classes.
- **Body part**, one per language. Each language's `conformance.py` gets a `stateless_body()`.
- **Deep part**: `enforce/stateless_types.py` decides whether a field's type is safe.

The tag path is called from `enforce/engine.py`, so its findings are `F-` keys through `tag-conformance`. The rule `lint/rules/stateless_classes.py` calls the same checker with targets chosen by glob, so its findings are `V-` keys.

**Tech Stack:** Python 3.11+, `ast` for Python, and tree-sitter (`tree_sitter_*`) for C#, TypeScript, Lua, Odin and Julia. Tests use pytest and the case folders under `tests/cases/`.

**Spec:** `docs/superpowers/specs/2026-12-08-stateless-rule-design.md`

## Global Constraints

- Rule catalog id `stateless`. Names: Python `stateless`, C# `Stateless`, Julia `stateless`, annotation `stateless`. Targets: `{"class"}`. Params: `("mode", "deep", "allow")`. Enforcement: `"implementation"`.
- `mode` takes `"strict"` (the default), `"constants"` or `"init"`. `deep` defaults to `False`. `deep` has no effect in `strict` mode.
- Tagged languages: python, csharp, typescript, julia, lua, odin. Svelte: `RuleSkipped`.
- Finding `rule` is always `"stateless"`. `detail` formats, verbatim from the spec:
  - `attr:<name>`;
  - `attr:<Base>.<name>`;
  - `<func>.<field>`;
  - `cache:<member>`;
  - `deep:<field>-><Type or ?>`;
  - `option:<name>`.
- The message names the mode, e.g. `'Pricing' is @stateless(mode="constants") but declares instance attribute 'rate'.`
- `stateless-classes` options:
  - `classes` (required, list of globs);
  - `mode`;
  - `deep`;
  - `allow`;
  - `ignore`;
  - `default_scope = "snapshot"`.

  A bad option raises `ValueError` at load time.
- A glob in `classes` that matches no class is not an error.
- When a tag and the rule cover the same class, each reports its own findings, with no merging.
- **Out of scope:** the compiled Odin backend (`backend: odin`). It follows the precedent of `@pure`, `@effects` and `@spine`, which were also not ported. The docs say that `@stateless` and `stateless-classes` need the Python backend.

## Review Focus

These inputs are not covered by the per-task tests and are the most likely to cause trouble. Each has a test added to the task named in brackets.

1. **A tagged class whose base class is in another file and is not tagged.** The fields of the base must still count. [Task 2: `test_inherited_attribute_from_other_file_counts`]
2. **A wrong option value**, such as `mode="inti"` or `deep="yes"`. It must fail visibly with a finding. It must not fall back to `strict` silently. [Task 1: `test_invalid_mode_is_an_option_finding`]
3. **A Python dataclass tagged `@stateless(mode="init")`.** The fields are annotations in the class body, and `__post_init__` is construction. The fields must count as instance fields, not as constants. [Task 3: `test_dataclass_fields_are_instance_fields_in_init_mode`]
4. **A deep field typed `tuple[Clock, ...]` or `Optional[Config]`.** The checker must recurse into the type arguments. It must not pass the type because the outer type is safe. [Task 6: `test_deep_recurses_into_type_arguments`]
5. **`@stateless` together with `analysis: effects`.** Switching the analysis must not change the key of a write finding. [Task 7: `test_write_key_is_identical_across_analyses`]

---

### Task 1: Catalog entry, shims, option parsing

**Files:**
- Modify: `src/code_constraints/core/rules.py`: add a `RuleSpec` after `immutable`.
- Modify: the six shims:
  - `shims/python/cdec_rules.py`
  - `shims/csharp/CodeConstraintsRules.cs`
  - `shims/typescript/cdec-rules.ts`
  - `shims/julia/CdecRules.jl` (with the export)
  - `shims/lua/cdec_rules.lua`
  - `shims/odin/cdec_rules.odin`
- Create: `src/code_constraints/enforce/stateless.py`
- Test: `tests/test_stateless.py`

**Interfaces:**
- Produces:
  - `StatelessSpec(mode: Literal["strict","constants","init"], deep: bool, allow: frozenset[str])`, a frozen dataclass.
  - `MODES: tuple[str, ...] = ("strict", "constants", "init")`.
  - `parse_spec(rule: RuleAnnotation) -> tuple[StatelessSpec, list[str]]`. It returns the spec, with defaults where an option was invalid, and the names of the invalid options. Kwarg names are matched case-insensitively (C# `Mode`, `Deep`, `Allow`). Values go through `ast.literal_eval`, so `true`/`false` (C#, TS, Julia, Lua) are mapped before evaluation. `allow` goes through `core.annotations.literal_set`.
  - `spec_from_options(options: Mapping[str, Any]) -> StatelessSpec`. It reads already-typed YAML values and raises `ValueError` on bad values.
  - `tagged_targets(project: Project) -> tuple[dict[str, StatelessSpec], list[Finding]]`. It returns a qualified name → spec map and one `option:<name>` finding for each invalid option.
  - `check(root: Path, lang: str, project: Project, targets: dict[str, StatelessSpec], *, analysis: str = "heuristic", model: BehaviourModel | None = None) -> list[Finding]`. In this task it is a stub that returns `[]`. Later tasks fill it in.

- [ ] **Step 1: Write the failing tests**

In `tests/test_stateless.py`. Parse small sources with each language's parser. Follow the pattern in `tests/test_rule_tags.py`.

```python
def test_stateless_is_in_the_catalog():
    spec = by_id("stateless")
    assert spec.python_name == "stateless" and spec.csharp_name == "Stateless"
    assert spec.targets == frozenset({"class"}) and spec.params == ("mode", "deep", "allow")

@pytest.mark.parametrize("lang,src", TAG_SOURCES)  # one bare + one parameterized tag per language
def test_tag_is_recognised_in_every_tagged_language(lang, src, tmp_path): ...
    # assert the class carries RuleAnnotation(name="stateless") and the parsed spec is
    # StatelessSpec("init", True, frozenset({"Clock"})) for the parameterized form

def test_bare_tag_defaults_to_strict_shallow():
    assert parse_spec(RuleAnnotation("stateless")) == (StatelessSpec("strict", False, frozenset()), [])

def test_csharp_kwarg_names_are_case_insensitive():
    spec, bad = parse_spec(RuleAnnotation("stateless", kwargs={"Mode": '"init"', "Deep": "true"}))
    assert spec.mode == "init" and spec.deep is True and bad == []

def test_invalid_mode_is_an_option_finding(tmp_path):      # Review Focus 2
    # @stateless(mode="inti") and @stateless(deep="yes") on two Python classes
    targets, findings = tagged_targets(project)
    assert sorted(f.detail for f in findings) == ["option:deep", "option:mode"]

def test_spec_from_options_rejects_bad_values():
    with pytest.raises(ValueError): spec_from_options({"mode": "inti"})
    with pytest.raises(ValueError): spec_from_options({"deep": "yes"})
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py -v`

Expected: FAIL, with `ImportError` for `code_constraints.enforce.stateless` and `by_id("stateless")` returning `None`.

- [ ] **Step 3: Add the `RuleSpec`, the six shim entries and `parse_spec`/`spec_from_options`/`tagged_targets` in `enforce/stateless.py`**

The `RuleSpec` summary is `"Holds no state: strict (no attributes), constants (constants only) or init (set at construction, then never changed); deep=True also checks the held objects."`

Each shim gets a no-op in the form that its file already uses for a parameterized tag:

- Python: the bare/called pattern of `locked`.
- C#: `StatelessAttribute` with `string Mode`, `bool Deep` and `string[] Allow` properties.
- TypeScript: `export const stateless: (options?: { mode?: "strict" | "constants" | "init"; deep?: boolean; allow?: string[] }) => any = tag;`.
- Julia: a `macro stateless(args...)`.
- Lua: `function cdec.stateless(subject, _opts)`.
- Odin: `stateless :: proc(subject: rawptr = nil) {}`.

- [ ] **Step 4: Run the tests and check that they pass**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py tests/test_rule_tags.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/code_constraints/core/rules.py shims src/code_constraints/enforce/stateless.py tests/test_stateless.py
git commit -m "Add the stateless tag to the catalog and the shims"
```

---

### Task 2: Structural check (every language) and the engine hook

**Files:**
- Modify: `src/code_constraints/enforce/stateless.py`
- Modify: `src/code_constraints/enforce/engine.py:_enforce_heuristic`. After `_check_sealed`, call `tagged_targets` and `stateless.check(root_path, lang, project, targets)`, and add the option findings.
- Create the case folders, in the README format of `tests/cases/enforce/immutable/python/heuristic/`:
  - `tests/cases/enforce/stateless/{python,csharp,typescript}/strict/`
  - `tests/cases/enforce/stateless/{python,csharp,typescript}/constants/`
- Test: `tests/test_stateless.py`

**Interfaces:**
- Consumes: `StatelessSpec`, `tagged_targets` (Task 1).
- Produces:
  - `is_constant(attr: Attribute, lang: str) -> bool`.
  - `_structural(project: Project, targets: dict[str, StatelessSpec], lang: str) -> list[Finding]`. `check()` calls it.

**A constant** (from the spec): `is_static` and one of the following:

- Python: UPPER_CASE name, or `Final` in `attr.type`;
- C#: `is_readonly` (a `const` or a `static readonly` field), or a static property with a getter only;
- TypeScript: `is_readonly`;
- Lua: UPPER_CASE name.

Julia and Odin have no constants, so `constants` behaves like `strict`. Dunder names (`__x__`) are never attributes.

**Findings by mode:**

- `strict`: every attribute is a finding, `attr:<name>`.
- `constants`: every attribute that is not a constant is a finding.
- `init`: every static attribute that is not a constant is a finding. In TypeScript, every instance field that is not `readonly` is also a finding.
- Inherited attributes: resolve each base by short name against project classes, as `_check_sealed` does, recursively and with protection against cycles. Their findings use the detail `attr:<Base>.<name>` and are attributed to the tagged class.

- [ ] **Step 1: Write the failing tests**

```python
def test_strict_flags_every_attribute_python(tmp_path):
    # class A with X = 1 (class level) and self.y = 0 in __init__, tagged @stateless
    assert details(findings) == ["attr:X", "attr:y"]

def test_constants_allows_upper_case_and_final_python(tmp_path):
    # MAX = 3, LIMIT: Final = 2, self.y = 0 under @stateless(mode="constants")
    assert details(findings) == ["attr:y"]

def test_dunder_names_are_not_attributes(tmp_path):
    # __slots__ = () under @stateless
    assert findings == []

def test_inherited_attribute_from_other_file_counts(tmp_path):   # Review Focus 1
    # base.py: class Base: def __init__(self): self.cache = {}
    # svc.py:  @stateless class Svc(Base): pass
    assert details(findings) == ["attr:Base.cache"]

def test_typescript_init_requires_readonly(tmp_path):
    # @stateless({ mode: "init" }) class C { readonly a: number; b: number; constructor(...) }
    assert details(findings) == ["attr:b"]
```

Each case folder has one silent class and one class for each kind of violation:

- **python/strict:** expected rows `attr:LIMIT` and `attr:count` on `svc.Counter`.
- **python/constants:** expected row `attr:count` only.
- **csharp/strict:** expected rows `attr:Max` (a const) and `attr:_count`.
- **csharp/constants:** expected row `attr:_count` only.
- **typescript/strict:** expected rows `attr:MAX` (static readonly) and `attr:count`.
- **typescript/constants:** expected row `attr:count` only.

Each `case.yaml` is `engine: enforce`, the language, and `analysis: heuristic`.

- [ ] **Step 2: Run the tests and check that they fail**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py tests/test_case_folders.py -k stateless -v`

Expected: FAIL. The structural tests return `[]`. The case folders say that the baseline is missing.

- [ ] **Step 3: Implement `is_constant`, `_structural` and the hook in `_enforce_heuristic`**

- [ ] **Step 4: Run the tests and check that they pass**

Write the baselines with `UPDATE_BASELINES=1 .venv/Scripts/python -m pytest tests/test_case_folders.py -k stateless`. Check that each `outputs/findings.json` equals the rows listed above. Then run the command of Step 2 without the variable.

Expected: PASS.

- [ ] **Step 5: Run the existing enforce suite**

Run: `.venv/Scripts/python -m pytest tests/test_enforce.py tests/test_case_folders.py -q`

Expected: PASS. A class without the tag produces no new finding.

- [ ] **Step 6: Commit**

`git commit -m "Check the declared attributes of stateless classes"`

---

### Task 3: Python body part

**Files:**
- Modify: `src/code_constraints/python/conformance.py`
- Modify: `src/code_constraints/enforce/stateless.py`: `check()` dispatches to the body part of the language.
- Create the case folders `tests/cases/enforce/stateless/python/init/` and `tests/cases/enforce/stateless/python/heuristic-writes/`.
- Test: `tests/test_stateless.py`

**Interfaces:**
- Produces:
  - `stateless_body(root: Path, project: Project, targets: dict[str, StatelessSpec]) -> list[Finding]` in `python/conformance.py`. The other languages use the same signature in Tasks 4 and 5.
  - `MUTATING_METHODS["python"]`, a module constant in `stateless.py`. It holds the Python list from the spec.

**What to flag in each method of a target class, outside construction** (`__init__`, `__new__`, `__post_init__`, and the constructors of project base classes):

- assignments, augmented assignments and `del` whose target is rooted at `self` (`self.x`, `self.x[k]`, `self.x.y`). Detail: `<func>.<x>`.
- calls `self.x.<m>(…)` where `m` is in `MUTATING_METHODS["python"]`. Detail: `<func>.<x>`.
- in every method, including construction: writes to `cls.X` or `<ClassName>.X`. Detail: `<func>.<X>`.
- in every mode: a member decorated with `functools.cached_property`, `functools.cache` or `functools.lru_cache`. Resolve the decorator through `build_import_map`. Detail: `cache:<member>`.

A dataclass field (an annotated name in the class body of a class decorated with `dataclasses.dataclass`) is an instance attribute. It is not a static attribute. Task 2's `is_constant` must see `is_static=False` for it. The parser sets `is_static=True` today, so override this in `_structural` for Python dataclass classes. Detect a dataclass by the decorator name, resolved through the imports.

- [ ] **Step 1: Write the failing tests**

```python
def test_write_outside_init_is_flagged_in_every_mode(tmp_path):
    # def reset(self): self.total = 0  under strict / constants / init
    for mode in MODES: assert "reset.total" in details(run(mode))

def test_in_place_mutation_is_flagged(tmp_path):
    # def add(self, x): self.items.append(x)  under mode="init"
    assert details(findings) == ["add.items"]

def test_class_level_write_is_flagged(tmp_path):
    # def bump(cls): cls.COUNT += 1  under mode="constants"
    assert details(findings) == ["bump.COUNT"]

def test_cached_property_is_state_in_every_mode(tmp_path):
    assert details(run("init")) == ["cache:total"]

def test_dataclass_fields_are_instance_fields_in_init_mode(tmp_path):   # Review Focus 3
    # @stateless(mode="init") @dataclass(frozen=True) class Cfg: rate: float; def __post_init__(self): self.rate ...
    assert findings == []
```

**The `python/init` case folder** has these elements:

- `Pricer.__init__`, which sets `rate`: silent;
- `Pricer.quote`, which reads only: silent;
- `Pricer.retune`, which sets `self.rate`: the row `retune.rate`;
- `Pricer.remember`, which calls `self.history.append`: the row `remember.history`.

- [ ] **Step 2: Run the tests and check that they fail**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py -k "write or mutation or class_level or cached or dataclass" -v`

Expected: FAIL.

- [ ] **Step 3: Implement `stateless_body` for Python and the dispatch in `check()`**

Reuse `_self_assignments` and `extract_rules`/`build_import_map`.

- [ ] **Step 4: Run the tests and check that they pass, then regenerate and review the case baseline**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py tests/test_case_folders.py -k stateless -v`

Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "Check the method bodies of stateless Python classes"`

---

### Task 4: C# body part

**Files:**
- Modify: `src/code_constraints/csharp/conformance.py`
- Create the case folder `tests/cases/enforce/stateless/csharp/init/`.
- Test: `tests/test_stateless.py`

**Interfaces:**
- Produces: `stateless_body(...)` with the signature of Task 3. `MUTATING_METHODS["csharp"]` holds the C# list from the spec.

**What to flag, outside constructors:**

- assignments to own fields, with or without `this.`. Reuse `_field_assignments`/`_assign_target_field`/`_field_names`.
- compound assignments and `++`/`--` on own fields.
- invocations `<field>.<M>(…)` and `this.<field>.<M>(…)` where `M` is in the list.
- `Lazy<T>` fields need no extra code. They are already flagged as `attr:` by Task 2, except in `init` mode, where they get the detail `cache:<field>`.

- [ ] **Step 1: Write the failing tests:** `test_csharp_field_write_outside_ctor`, `test_csharp_collection_add_is_flagged`, `test_csharp_lazy_field_is_cache_in_init_mode`. Each asserts the exact `details(...)` list, as in Task 3.
- [ ] **Step 2: Run `-k csharp` and check that they fail.**
- [ ] **Step 3: Implement `stateless_body` for C#.**
- [ ] **Step 4: Run the tests and check that they pass. Then write and review the `csharp/init` baseline.** It holds one row for a write, `Retune._rate`, and one for an `Add` call, `Remember._history`.
- [ ] **Step 5: Commit:** `git commit -m "Check the method bodies of stateless C# classes"`

---

### Task 5: Julia, Lua and Odin body parts

**Files:**
- Modify: `src/code_constraints/julia/conformance.py`, `src/code_constraints/lua/conformance.py`, `src/code_constraints/odin/conformance.py`
- Create: `tests/cases/enforce/stateless/{julia,lua,odin}/init/` and `tests/cases/enforce/stateless/{julia,lua,odin}/strict/`
- Test: `tests/test_stateless.py`

**Interfaces:**
- Produces: `stateless_body(...)` in each module, with the signature of Task 3, and `MUTATING_METHODS` entries for `julia`, `lua` and `odin` with the spec's lists.

For writes, reuse each module's `_receiver_assignments` and its existing idea of a constructor. Add the mutating-call matching:

- Julia: `f!(recv.x, …)` for any name ending in `!`.
- Lua: `table.insert(self.x, …)`, `table.remove(self.x, …)` and `self.x[k] = …`.
- Lua constants: UPPER_CASE fields that are set in the table constructor or by a top-level `Class.NAME = …` in the declaring file. A write to them anywhere else is a finding, `<func>.<NAME>`.
- Odin: the listed procedures called with `&recv.x` or `recv.x`.

- [ ] **Step 1: Write the failing tests:** one test per language for a write and one for a mutating call:
  - `test_julia_push_bang_on_field`
  - `test_lua_table_insert_on_field`
  - `test_lua_upper_case_constant_write`
  - `test_odin_append_on_field`

  Each asserts the exact details.
- [ ] **Step 2: Run them and check that they fail.**
- [ ] **Step 3: Implement the three `stateless_body` functions.**
- [ ] **Step 4: Run the tests and check that they pass. Then write and review the six baselines.**
  - Each `strict` case: one `attr:` row.
  - Each `init` case: one write row and one mutation row.
- [ ] **Step 5: Commit:** `git commit -m "Check stateless classes in Julia, Lua and Odin"`

---

### Task 6: Deep mode

**Files:**
- Create: `src/code_constraints/enforce/stateless_types.py`
- Modify: `src/code_constraints/enforce/stateless.py`. Deep checks run in `check()` when `spec.deep` is true and the mode is not `strict`.
- Modify: `src/code_constraints/python/conformance.py`: add `field_types(...)`.
- Create the case folders:
  - `tests/cases/enforce/stateless/{python,csharp}/deep/`
  - `tests/cases/enforce/stateless/{typescript,julia,odin,lua}/deep/`
- Test: `tests/test_stateless.py`

**Interfaces:**
- Produces:
  - `SAFE_TYPES: dict[str, frozenset[str]]`, per language, with the exact lists from the spec's "Deep mode" section.
  - `SAFE_GENERICS: dict[str, frozenset[str]]`: the generic wrappers that are safe when all of their type arguments are safe. Python: `tuple`, `frozenset`, `Optional`, `Union`, `Final`, `ClassVar`. C#: `ImmutableArray`, `ImmutableList`, `ImmutableDictionary`, `ImmutableHashSet`, `Nullable`. TypeScript: `ReadonlyArray`, `readonly T[]`.
  - `unsafe_types(type_text: str, lang: str, *, trusted: frozenset[str], deep_ok: frozenset[str], enums: frozenset[str]) -> list[str]`. It returns the type names that are not proven safe, or `["?"]` for an empty `type_text`.
  - `deep_ok`: the short names of the classes that are `@stateless` in `strict` mode or with `deep=True`, or that a rule target marks the same way.
  - `field_types(root: Path, project: Project, qn: str) -> dict[str, str]` in `python/conformance.py`. It takes the annotation of the attribute first. Failing that, it takes the annotation of the `__init__` parameter that is assigned directly (`self.x = x`).

**Fields to check:**

- `init` mode: each instance attribute.
- `constants` mode: each constant.

For each unsafe name, the finding detail is `deep:<field>-><Type>`. When no type is known, it is `deep:<field>->?`. `@immutable` classes are not in `deep_ok`.

- [ ] **Step 1: Write the failing tests**

```python
def test_deep_accepts_value_types_and_deep_stateless_collaborators(...): assert findings == []
def test_deep_rejects_untagged_project_class(...): assert details == ["deep:repo->Repo"]
def test_deep_rejects_immutable_tagged_class(...): assert details == ["deep:cfg->Settings"]
def test_deep_allow_trusts_a_type(...):  # allow=["Clock"]
    assert findings == []
def test_deep_untyped_field_cannot_be_proven(...): assert details == ["deep:x->?"]
def test_deep_recurses_into_type_arguments(...):          # Review Focus 4
    # clocks: tuple[Clock, ...]; cfg: Optional[Config]   (Clock, Config untagged)
    assert details == ["deep:cfg->Config", "deep:clocks->Clock"]
def test_deep_takes_python_type_from_init_parameter(...):  # self.repo = repo, repo: Repo
    assert details == ["deep:repo->Repo"]
def test_deep_constants_mode_rejects_mutable_constant(...):  # ITEMS: Final = [] -> annotated list
    assert details == ["deep:ITEMS->list"]
```

**Deep case folders:**

- **python/deep and csharp/deep**: each has one safe class (value types, a strict-stateless collaborator, an `allow`ed type) and three violations. The expected rows are an untagged collaborator, a `list`, and an untyped field (or, in C#, an `@immutable` class).
- **The other four languages**: each has one row for an untagged collaborator. In Lua, the row is `->?`, because Lua fields have no type.

- [ ] **Step 2: Run `-k deep` and check that they fail.**
- [ ] **Step 3: Implement `stateless_types.py`, `field_types` and the deep pass.**

For the other languages, field types come from `Attribute.type`. Type arguments are split with a small bracket-aware tokenizer over `[]` and `<>`.
- [ ] **Step 4: Run the tests and check that they pass. Then write and review the six deep baselines.**
- [ ] **Step 5: Commit:** `git commit -m "Add deep mode to the stateless check"`

---

### Task 7: The effects analysis

**Files:**
- Modify: `src/code_constraints/effects/conformance.py`. Extract the loop of `_immutable` into `field_mutations(model: BehaviourModel, owners: set[str]) -> list[tuple[str, str, FunctionFacts, Any, bool]]`. It yields `(owner_cls, field, facts, evidence, own)` for each direct `M` effect outside construction. Then rebuild `_immutable` on top of it, with its output unchanged.
- Modify: `src/code_constraints/enforce/stateless.py`. When `analysis == "effects"` and the language is in `EFFECT_LANGUAGES`:
  - drop the heuristic write and mutation findings, meaning those whose detail does not start with `attr:`, `cache:`, `deep:` or `option:`;
  - add one finding from `field_mutations` for each item.
  - The detail is `<func>.<field>` for writes by the class itself and `<qn>.<field>` for writes by other classes, the same formats as `@immutable`.
- Modify: `src/code_constraints/enforce/engine.py`. Pass `analysis` and the behaviour model to `stateless.check`. Build the model when a `@stateless` tag exists and the analysis is `effects`. Do **not** add `"stateless"` to `DELEGATED`: that would also drop the structural findings. This is a deliberate change from the spec's "Where it hooks in"; the end result is the same.
- Create the case folders `tests/cases/enforce/stateless/{python,csharp,typescript}/effects/`, each with `analysis: effects`.
- Test: `tests/test_stateless.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_effects_catches_a_write_from_another_class(tmp_path):
    # class Other: def poke(self, p: Pricer): p.rate = 0   ; Pricer @stateless(mode="init")
    assert "orders.Other.poke.rate" in details(enforce(src, "python", analysis="effects"))
def test_write_key_is_identical_across_analyses(tmp_path):   # Review Focus 5
    h = keys(enforce(src, "python", analysis="heuristic")); e = keys(enforce(src, "python", analysis="effects"))
    assert h == e   # source has an own-method write only
def test_immutable_findings_unchanged_after_refactor():  # existing immutable case folders stay green
```

- [ ] **Step 2: Run them and check that they fail.**
- [ ] **Step 3: Implement `field_mutations`, the refactor of `_immutable` and the effects branch.**
- [ ] **Step 4: Run the full enforce and effects suites.**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py tests/test_effects.py tests/test_typescript_effects.py tests/test_case_folders.py -q`

Expected: PASS. Every existing `immutable/*/effects` baseline stays unchanged.

- [ ] **Step 5: Write and review the three `effects` baselines. Each holds a write from another class.**
- [ ] **Step 6: Commit:** `git commit -m "Check stateless classes through effect summaries"`

---

### Task 8: The `stateless-classes` rule type

**Files:**
- Create: `src/code_constraints/lint/rules/stateless_classes.py`, registered as `stateless-classes`.
- Modify: `src/code_constraints/lint/rules/__init__.py`, to import it.
- Modify: `tests/case_runner.py:_run_check`. Pass `source_context=SourceContext(source=case.src, language=case.language, config_dir=case.inputs)`, so that check cases can use rules that need the source. Existing cases must not change.
- Create: `tests/cases/check/stateless-classes/python/` and `tests/cases/check/stateless-classes/csharp/`
- Test: `tests/test_stateless.py`

**Interfaces:**
- Consumes: `spec_from_options` and `check` (Tasks 1–7), and `match_any_glob` from `lint/rules/base.py`.
- Produces: the class `StatelessClasses(Rule)`.
  - `default_scope = "snapshot"`.
  - In `__init__`, it validates the options through `spec_from_options` and requires a non-empty list in `classes`.
  - `check(ctx)` raises `RuleSkipped` when `ctx.source` is missing or when the language is not in `TAGGED_LANGUAGES`.
  - It selects the classes whose qualified names match `classes` and are not `is_ignored`. With `scope: diff`, it keeps only classes with `DiffStatus.ADDED`.
  - It calls `stateless.check(ctx.source, ctx.language, ctx.project, targets)`.
  - It yields `Violation(rule_id=self.rule_id, severity=self.severity, qualified_name=f.qualified_name, message=self.message_for(...) or f.message, location=…, signature=f.detail)`. The rule keeps its own `V-` key: no `key_engine` override.

- [ ] **Step 1: Write the failing tests**

```python
def test_rule_requires_classes():
    with pytest.raises(ConfigError): build_rule({"id": "s", "type": "stateless-classes"})
def test_rule_rejects_bad_mode():
    with pytest.raises(ConfigError): build_rule({"id": "s", "type": "stateless-classes", "classes": ["a.*"], "mode": "inti"})
def test_rule_glob_matching_no_class_is_silent(project): assert report.violations == []
def test_rule_and_looser_tag_both_report(project):
    # class tagged @stateless(mode="init"), rule says mode: strict -> the tag is silent, the rule reports attr:rate
    assert [(v.rule_id, v.signature) for v in report.violations] == [("services-stateless", "attr:rate")]
def test_rule_skips_svelte(...): assert report.skipped
```

Check case folders, with the exact rows recorded in the README:

- **check/stateless-classes/python:**
  - `classes: ["app.services.*"]`, `mode: init`, `ignore: ["app.services.Legacy*"]`;
  - one silent class, one class with a write after construction, and one ignored class with state;
  - one class outside the glob that has state, which shows the glob is respected.
- **csharp:** the same scenario with `mode: constants`.

- [ ] **Step 2: Run them and check that they fail.**
- [ ] **Step 3: Implement the rule, register it, and change `_run_check`.**
- [ ] **Step 4: Run the tests and check that they pass. Then run every case folder, to prove the runner change leaves the existing baselines alone.**

Run: `.venv/Scripts/python -m pytest tests/test_stateless.py tests/test_case_folders.py tests/test_lint_engine.py -q`

Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Add the stateless-classes rule type"`

---

### Task 9: Docs, starters, scaffold and the agent bundle

**Files:**
- Modify: `docs/RULES_CATALOGUE.md`.
  - Rows in the index tables (§ list at lines ~68–80 and ~157, ~1203, ~1225).
  - A new section 2.x `stateless` after `immutable`, with each mode, deep, a table of constants by language, and the limits from the spec: TypeScript heuristic, Julia/Odin constants, Lua deep, base classes outside the project, no Odin backend.
  - A new section 1.x `stateless-classes`.
  - Coverage table cells that link to the new case folders.
- Modify: `docs/USER_MANUAL.md`, `docs/TUTORIAL.md` (only where tags are listed), and `docs/languages/*.md` (the tag tables).
- Modify: `src/code_constraints/lint/starters.py` (a `stateless-classes` starter entry), `src/code_constraints/cli/scaffold.py` (the comment catalogue near lines 463–491), and `src/code_constraints/mcp/server.py:65` (the tag list in the docstring).
- Modify: `src/code_constraints/cli/_assets/hcm_bundle/skills/cdec-guardrails/tags.md` and `.../rules.md`. The generated APM package is on `feature/apm-package`. After both branches merge, regenerate it with `make apm`. Note this in the PR description.
- Test: the existing docs and starter tests.

- [ ] **Step 1: Find every tag list to update**

Run: `grep -rn "immutable" docs src/code_constraints/lint/starters.py src/code_constraints/cli/scaffold.py src/code_constraints/mcp/server.py src/code_constraints/cli/_assets`

Expected: every listing that names `@immutable` beside other tags gets `@stateless` too.
- [ ] **Step 2: Write the docs and the starter entry.**
- [ ] **Step 3: Run the full suite**

Run: `.venv/Scripts/python -m pytest -q`

Expected: PASS. This includes the hcm bundle and scaffold tests.
- [ ] **Step 4: Commit:** `git commit -m "Document the stateless tag and rule"`
