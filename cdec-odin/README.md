# cdec in Odin

A port of the `cdec` backend (the CLI and the MCP server) from Python to Odin.
The web UI is not part of the port.

The port reads and writes the same files as the Python tool: `.cdec/rules.yaml`,
`.cdec/reference.xmi`, and model files in XMI 2.1 or editor JSON. The issue keys
(`V-`, `F-`, `L-`, `R-`) are the same, so an exception that one tool records is
valid for the other.

## As the backend of the Python package

`cdec set --backend odin` makes the Python `cdec`, the web app and the MCP tools use this
port (see `docs/CLI_REFERENCE.md`, `cdec set`). `build.bat` copies `bin\cdec.exe` into the
package as `src/code_constraints/_bin/windows-amd64/cdec-odin.exe`, which the wheel ships.
Run `make odin` (or `build.bat`) after a change here, then commit the new binary.

## What the port does

| Area | Commands and tools |
| --- | --- |
| Parse a codebase | `cdec parse` for Python, C#, TypeScript, Svelte, Odin, Lua and Julia: class and package models, and the activity and sequence diagrams of tagged regions |
| Model files | `cdec convert`, `cdec diff-xmi`, `cdec diff-vs-xmi`, `cdec diff` (two git revisions), `cdec info`. `.xmi` and `.json` are accepted everywhere |
| The gate | `cdec init`, `cdec check` with every rule type of `rules.yaml`: the model rules, `tag-conformance`, `implementation-locks`, `reference-architecture` and `abstraction-candidates` |
| Accepting the current state | `cdec check -A rules\|locks\|reference\|all`, `--force`, `--target` |
| The review loop | `cdec exceptions review\|patch\|allow\|remove\|list\|prune` |
| The reference | `cdec reference set` |
| Locks | `cdec locks [--all]` |
| MCP server | `cdec-mcp` with 17 tools: `cdec_status`, `cdec_rules`, `cdec_rule_types`, `cdec_check`, `cdec_accept`, `cdec_locks`, `cdec_issues`, `cdec_allow`, `cdec_exceptions_list`, `cdec_exception_remove`, `cdec_exceptions_prune`, `cdec_parse`, `cdec_convert`, `cdec_diff`, `cdec_info`, `cdec_design`, `cdec_reference_set` |

## Build

You need Odin (a nightly from 2026-11 or later), git, and Visual Studio with the
C++ tools (for the tree-sitter C code). On Windows:

```bat
build_tree_sitter.bat   :: once: builds tree-sitter and the 7 grammars
build.bat               :: bin\cdec.exe, bin\cdec-mcp.exe, bin\cdec-dev.exe
```

`build_tree_sitter.bat` pins each grammar to the version that the Python tool
uses (for example `tree-sitter-julia v0.23.1`). Do not change these tags without
a reason: the lock digests hash the syntax trees, and another grammar version
gives other trees.

## Use

```bat
bin\cdec.exe parse src --lang python --out model.xmi
bin\cdec.exe convert model.xmi model.json
bin\cdec.exe init --lang csharp --source src
bin\cdec.exe check
bin\cdec.exe exceptions allow F-6EAFACB5 --reason "legacy, tracked in ARCH-42"
```

The options are the options of the Python CLI. `cdec COMMAND --help` lists them.

To register the MCP server with a harness, use the same entry as for the Python
server, with the Odin binary:

```json
{ "mcpServers": { "code-constraints": {
    "command": "C:/path/to/cdec-odin/bin/cdec-mcp.exe",
    "args": ["--project-root", "."] } } }
```

## Test

```bat
odin test tests\core -collection:cdec=src -collection:deps=vendor
..\.venv\Scripts\python.exe tests\run_diff.py
```

`tests/run_diff.py` is a differential test against the Python tool. For each of
the 24 demo trees in `examples/` and `tests/fixtures/`, it compares the model
(`model.xmi`), the lock digests, the conformance findings and the abstraction
candidates byte for byte. All 96 comparisons are equal. The test needs the Python environment of this
repository (`.venv`).

The `cdec check` reports, the JSON report, the review file, and the
`rules.yaml` that `-A rules`, `-A locks --force`, `exceptions allow|remove|patch|prune`
and `init` write were also compared with the Python tool on the demos. They are
equal, with the differences below.

## Differences from the Python tool

- **Python lock digests.** The Python tool digests the CPython AST (`py-ast/1`).
  This port digests the tree-sitter tree (`py-ts/1`). A Python lock recorded by
  the other tool reports `algo-mismatch`. Confirm that the body is unchanged,
  then run `cdec check -A locks --force`. The digests of C#, Odin, Lua and Julia
  (`cs-ts/1`, `odin-ts/1`, `lua-ts/1`, `jl-ts/1`) are the same in both tools.
- **Python syntax errors.** The Python tool skips a file that `ast.parse`
  refuses. This port reads what tree-sitter can parse of it.
- **Not ported:** the web UI (`cdec ui`, `propose`, `reference show`), the project
  history (`.cdec/history/`, `cdec history`), the timeline (`snapshot`,
  `timeline`, `plan`), `agent-hook`, `hcm`, `update`, `update-assets`,
  `init --migrate` and the `.cdec/README.md` that `init` writes. The legacy
  files (`config.yaml`, `baseline.yaml`, `locks.yaml`) are still read.
- **Line endings on stdout.** The Python tool writes `\r\n` to the console on
  Windows. This port writes `\n`. Files are the same: both write `\r\n` on
  Windows for `rules.yaml` and `.json`, and `\n` for `.xmi`.

## Layout

| Folder | Content |
| --- | --- |
| `src/core` | The model, the XMI / JSON / YAML / XML codecs, the diff, the rule catalog, the keys, `rules.yaml` writes, tree-sitter helpers |
| `src/langs/*` | One package per language: parser, tag reader, conformance analyzer, fingerprinter. `src/langs` dispatches |
| `src/lock` | Engine C: the lock ledger, check and update |
| `src/reference` | The structural comparator of `reference-architecture` |
| `src/abstraction` | The abstraction engine. It interprets `src/code_constraints/abstraction/profiles.json`, which it reads with `#load` at build time |
| `src/waivers` | The exceptions ledger, the review file, allow / remove / prune |
| `src/lint` | The rule types, `rules.yaml` loading, the report, the check pipeline, `init` |
| `src/cli`, `src/mcp` | The two front ends |
| `vendor` | odin-cli, odin-mcp and odin-tree-sitter (commits in `vendor/VERSIONS.txt`) |

`vendor/odin-tree-sitter/build` has one local change: a `-branch` option for
`install-parser`, so that a grammar can be pinned to a tag.

## Notes for maintainers

- In this Odin version, `fmt` reads `{` in a format string as a placeholder. Do
  not put a literal brace in a `fmt.*printf` format; use `strings.concatenate`.
- The Python walk (`src/langs/python/unparse.odin::ast_walk`) stops with a
  panic when it visits more entries than the tree has nodes. A bug in `ast_kids`
  once made it grow without end and exhaust the memory of the machine.
