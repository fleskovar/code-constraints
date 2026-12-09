# Traits in `rules.yaml`: one source of truth for tags, from code or from YAML

## Intent

`cdec` has two ways to give a class or a method a trait: a tag in the code, through
the shim of its language (`@immutable`, `[Sealed]`, `---@cdec stateless`), and a
rule in `.cdec/rules.yaml`. Today only the code tags reach the model, and so
only they show in the diagrams. Only a few traits can be written in `rules.yaml`
at all, through `stateless-classes` and `implementation-locks.targets`.

Diagrams are the main thing users read, so they must show what the rules
require, whichever way it was declared. This design does three things:

1. `rules.yaml` can give any trait that a code tag can give, to the classes and
   methods it selects.
2. A trait is part of the model whatever its origin. It is checked the same way,
   and every diagram and the web app show it, with a mark that says where it was
   declared.
3. When the code and `rules.yaml` disagree about a trait, `cdec` reports a
   conflict and tells the user what their choices are. It does not fix the
   conflict.

## Goals

- **Parity.** Every tag in the catalog (`core/rules.py`, `RULE_CATALOG`) can be
  declared in `rules.yaml`, on the targets it allows (`class`, `operation`), and
  with the same options.
- **One model.** The `rules.yaml` traits are added to the parsed `Project` right
  after parsing. Every consumer reads the traits from the model: the body
  checks, the effects engine, the diagrams, the web app, the snapshots, the
  XMI, `frozen-rules`, `layer-dependencies` and `implementation-locks`.
- **Visible origin.** A badge that comes from `rules.yaml` has a small mark. Its
  tooltip names the entry. A reader then knows that deleting a tag from the code
  will not remove the trait.
- **Conflicts.** A trait declared twice on one element, with options that are
  not the same, is a conflict:
  - in the code and in `rules.yaml`;
  - in two `rules.yaml` entries.

  How a conflict is reported:
  - It is an error in `cdec check`, and it cannot be accepted as an exception.
  - The message names both declarations: the file and line of the tag, and the
    `rules.yaml` entry. It lists the choices: change the tag, change the entry,
    or delete one of them.
  - In the web app the badge is drawn in the error colour. A click shows both
    declarations side by side. There is no fix button.
  - Until the conflict is fixed, both declarations are checked, so nothing
    passes because of it.
- **Iterative.** The first version knows one kind of conflict: the same trait
  with different options. A looser and a stricter declaration of one trait
  (`mode: init` against `mode: strict`) is a conflict of this kind. Other
  contradictions, between two different traits, are added later as they are
  found. The design keeps one place to add them: a table of contradicting
  pairs, empty at first.

## Non-goals

- Fixing a conflict, or writing tags into the code from `rules.yaml` (or the
  reverse).
- Editing the `traits:` section from the web app. The web app shows the traits
  and the conflicts. The user edits the YAML.
- A trait that the catalog has no tag for, such as the "frozen members" of
  `frozen-members`. Only catalog tags are traits.
- The compiled Odin backend (`backend: odin`). It does not implement this, as it
  did not implement `@stateless`, `@pure` or `@spine`.

## Anti-goals

These results make the feature a failure, even if it works technically:

- A trait that shows in a diagram but is not checked, or one that is checked
  but does not show.
- A trait that moves from the code to `rules.yaml` (or back) with the same
  options, which `frozen-rules` or the diff then reports as removed or changed,
  or which changes the key of an exception already granted.
- A conflict that the user can silence by accepting it as an exception.
- Two views of one class that show different traits.

## The `traits:` section

A top-level section of `.cdec/rules.yaml`, beside `exceptions:` and `locks:`.
It stays in `rules.yaml` with the folder layout (`.cdec/rules/*.yaml`) too, as
the settings do.

```yaml
traits:
  - classes: ["app.services.*"]
    stateless: {mode: init, deep: true}
    sealed: true
  - classes: ["app.domain.Money"]
    immutable: true
    layer: domain
  - classes: ["app.orders.ReceiptFactory"]
    factory: {creates: ["Receipt"]}
  - methods: ["app.game.Loop.tick"]
    spine: {name: "Game loop", locked: true}
  - methods: ["app.pricing.*.price"]
    pure: true
    ignore: ["app.pricing.Legacy.price"]
```

- Each entry has exactly one selector:
  - `classes`: globs on the qualified class name.
  - `methods`: globs on `<class qualified name>.<method name>`, and on the
    qualified name of a free function, where the language has them.
- `ignore` (optional) takes globs that exempt elements from the entry.
- Every other key is the id of a catalog tag. Its value is one of:
  - `true`: the tag with no options;
  - a scalar: the tag's single positional argument, such as the `layer` name or
    the `locked` reason;
  - a mapping: the tag's keyword options, named as in the catalog's `params`.
    Names are matched case-insensitively.
- Validation at load time fails with a clear error. An invalid section stops
  the run, as an invalid rule does. It fails on:
  - an unknown tag id;
  - a tag on a target it does not allow, such as `sealed` on a method;
  - an unknown option name;
  - an entry with no selector, or with two.
- A glob that matches nothing is not an error. A class added later under it is
  covered from the day it exists, as with `stateless-classes`.

## How it works

### The overlay

There is one function, `apply_traits(project, config_dir) -> TraitReport`, in a
new module, `core/traits.py`. It runs after every parse of the source that
`cdec` does for a check, a diagram, a snapshot or the web app.

- For each entry and each element it selects, it adds a `RuleAnnotation` to the
  element.
- `RuleAnnotation` gains a field `origins: tuple[str, ...]`, with every place
  that declares the trait:
  - `"code"` for a tag in the code;
  - `"rules.yaml#traits[<index>]"` for an entry of `traits:`;
  - `"rule:<id>"` for a rule that gives the trait (see below).

  An empty tuple, the default, means the code only. The parsers do not change.
- The `args` and `kwargs` are written as source text in the syntax that the
  consumers of that language already read, so the existing code that reads
  options keeps working.
- `origins` is not part of equality (`field(compare=False)`). A trait that moves
  between the code and YAML with the same options is the same trait to the
  diff, to `frozen-rules` and to the snapshots.
- The XMI writer and reader keep `origins` as an attribute of `<cdec:rule>`.
- `TraitReport` lists the conflicts, each with both declarations and their
  locations.

When nothing conflicts and a trait is declared both in the code and in YAML,
the element keeps one annotation, the code's, and its `origins` lists both. Its
badge then shows that both places declare it. When the two conflict, the
element keeps both annotations, one for each declaration, each with its own
`origins`.

### Comparing two declarations

Two declarations of one tag on one element agree when their options are equal
after normalisation:

- each value is parsed as a literal, accepting the boolean spellings of every
  language;
- option names are compared case-insensitively;
- lists are compared as sets;
- an option left out equals its default, where the catalog defines one.
  `RuleSpec` gains `defaults`, a mapping of option name to default value; for
  `stateless` it is mode `strict`, deep `false` and allow `[]`.

Otherwise the two conflict. A table of contradicting pairs of different tags
sits beside this rule. It is empty in this version.

### Checking

- The body checks of the five tag languages, and the effects engine, take their
  tags from the model instead of re-reading the decorators in the source.
  For elements the model does not carry, such as free functions in some
  languages, the checks look the traits up by qualified name in the overlay.
- On a conflict, every declaration is checked, and each finding's message names
  the declaration it comes from.
- **A finding's key does not depend on the origin.** A trait that moves between
  the code and YAML keeps the keys of its findings, so the exceptions already
  granted for it still hold.
- `tag-conformance` enforces the traits from YAML exactly as it enforces the
  tags in the code. It runs only where it is configured, as today.
- Conflicts are reported by a new built-in check that runs in `cdec check`
  whenever the overlay finds one, whether or not any rule is configured.
  - The findings have their own key prefix, `T-`.
  - They have `waivable=False`.
  - Their message names both declarations and the choices.
- The JSON report and the MCP `cdec_check` result carry the conflicts too.

### The existing rules that give traits

- **`stateless-classes` stays.** Its classes also get a `stateless` trait in the
  overlay, with the entry as origin. They get the badge, and conflicts with a
  tag or with `traits:` are reported. Its own checks still run under its `V-`
  keys.
- **`implementation-locks.targets`** works the same way: its elements get a
  `locked` trait with the rule as origin.

### Diagrams and the web app

- The graph payloads carry, for each trait:
  - its `origins`;
  - a `conflict` flag;
  - on a conflict, the declarations to show (the text of each and where it is)
    and the choices.

  The views render what the payload says and decide nothing. The frontend has
  no test setup, so all the logic stays in Python, where it can be tested.
  The payloads are `build_class_graph` and the sequence, component,
  architecture and spine payloads.
- **The class diagram and the model editor.** These are the existing badges.
  - A trait from YAML gets a small mark, and its tooltip names the entry.
  - A conflict is drawn in the error colour. A click opens a panel with both
    declarations and the choices.
- **Every other view that draws a class or a function** shows its traits as
  compact chips, with the same origin mark and the same conflict colour. This
  covers the sequence lifelines and the behaviour views (component,
  architecture, spine). The builder lists those views and covers each one.
- **The package diagram** does not list classes, so it shows no traits.
- **The diagram legend** explains the origin mark and the conflict colour.

## Approaches considered

1. **Add the YAML traits to the model after parsing, and make every consumer
   read the model.** This is the one chosen.
   - For: there is one source of truth. A future tag works from both sides, and
     no view can drift.
   - Against: it is the largest change up front. Every body check changes, and
     the tag record gains `origin`.
2. **Merge the YAML traits in at each consumer.**
   - For: the first change is smaller.
   - Against: there are two paths everywhere, and every future view must
     remember the merge. That is the drift this work exists to prevent.
3. **One rule type per trait**, like `stateless-classes`.
   - For: it follows an existing pattern.
   - Against: about fifteen rule types, each kept in step with its tag by hand,
     and a diagram mapping for each one.

The user chose 1.

## Decisions

The user decided these:

- Full parity: `rules.yaml` can give any trait a code tag can.
- Conflicts are reported, with the choices, and `cdec` never fixes them.
- The proposals on badges, conflicts and checking listed under Goals.
- A conflict is the same trait with different options, including a looser and a
  stricter version of it. Other contradictions come later.
- Approach 1.

These are my calls, for the user to check:

- `traits:` is a top-level section of `rules.yaml`, not a rule type. It enforces
  nothing on its own; `tag-conformance` does.
- The selectors are `classes` and `methods`. A free function is selected through
  `methods`.
- Conflicts use the key prefix `T-`, run whenever the overlay finds one, and can
  never be waived.
- `origins` is not part of equality, so moving a trait is not drift, and finding keys
  do not depend on it.
- `stateless-classes` and `implementation-locks.targets` stay, and they also add
  their traits to the overlay.
- Defaults count when two declarations are compared (`RuleSpec.defaults`).

## Left to the builder

- Which call sites go through the overlay. There are about 24 parse call sites
  today, in the CLI, the web app, the snapshots, the timeline, the MCP server,
  the waivers and the effects engine. A shared helper should replace them
  wherever the parse reads the current source. When a baseline revision is
  parsed, the overlay uses that revision's `rules.yaml`.
- The text that each language's consumers expect for `args` and `kwargs`.
- The exact look of the origin mark and of the chips.
- The order of the work. The model and the overlay come first, then the body
  checks, then the views.

## Testing

- **Unit tests:**
  - loading the section, including each validation error;
  - the overlay on each target kind;
  - the comparison: defaults, booleans, case, lists as sets;
  - each conflict pair: code against YAML, and YAML against YAML;
  - `origin` surviving the XMI round trip;
  - `frozen-rules` and the diff staying quiet when a trait moves.
- **Case folders under `tests/cases/`:**
  - for each tag language, a trait from YAML is enforced exactly as the same
    tag in the code would be, with the same findings and details;
  - a conflict is reported as `T-` and cannot be waived;
  - both sides of a conflict are checked.
- **Graph payload tests:** `origins`, `conflict` and the conflict declarations
  are present and correct in every payload that draws a class or a function.
- **Frontend:** there is no test setup. The views are checked by the frontend
  type check and build, and by opening the running app on a small project that
  has:
  - one trait from the code;
  - one from YAML;
  - one declared in both places;
  - one conflict.
