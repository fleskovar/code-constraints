# Codebases and source folders

A project is a collection of codebases. A codebase is code in one language, in one or more
folders, with its own rules, reference, exceptions, locks and Timeline.

```
.cdec/
  project.yaml        # codebases: [backend, frontend]
  backend/            # rules.yaml, reference.xmi, history/, snapshots/, proposals/, views/
  frontend/
```

`cdec codebase list` shows the name, the language and the folders of each codebase. The MCP
tool is `cdec_status`.

The skills write the paths in a short form. Read `.cdec/rules.yaml` as
`.cdec/<name>/rules.yaml`, and the same for each other file of `.cdec/`. A project with no
`project.yaml` has one codebase, and its files are directly in `.cdec/`. That layout stays
valid. Do not convert it without a reason.

## Choose: one codebase or several

| The code | Make |
| --- | --- |
| Two folders in one language that import from each other | One codebase with two folders |
| Two languages, for example a Python backend and a Svelte frontend | One codebase for each language |
| Services that share no code | One codebase for each service |
| Two folders that each have a package of the same name, for example `utils` | Two codebases. In one codebase the two packages become one package |
| Tests, tools or generated code that no rule must check | No codebase. Leave the folder out |

A rule sees the classes of its own codebase only. To control what two codebases say to each
other, use the `architecture` rule (`./behaviour-rules.md`). It reads the full repository, so
put that rule and `architecture.yaml` in one codebase only.

## Set it up

```bash
cdec init --name backend --lang python --source src/code --source Editor/src
cdec codebase add frontend --lang svelte --source frontend/src
```

If the project has one codebase with no name, the first `cdec codebase add` moves its files to
`.cdec/<first>/`. Give the name with `--first`. The rules, the exceptions and the locks stay
valid. The command changes the paths that a team commits, so ask before you run it. Use
`--yes` only after the approval, because the question of the command stops a shell with no
person.

## The source folders

`source:` in `rules.yaml` is one folder or a list. The paths are relative to the folder that
holds `.cdec/`:

```yaml
source:
  - src/code
  - Editor/src
```

- cdec reads the listed folders and nothing else. There is no exclude list. To leave out
  `Editor/misc`, list `Editor/src` and not `Editor`.
- Package names start at each listed folder. List the folder that the imports start from:
  with `src`, the file `src/shop/cart.py` is in the package `shop`.
- The folders are one model. A class in one folder can extend a class in another one.
- A change of the folders changes the qualified names. Then the globs of the rules, the
  exceptions and the reference can name classes that do not exist. Ask first. After the
  change, correct the globs and take the reference again
  (`cdec check --automatic-exceptions reference`, with approval).
- `scopes:` gives one step (`diagrams`, `snapshots`, `proposals` or `check`) its own folder or
  list.

## Commands in a project with several codebases

| Command | What it does |
| --- | --- |
| `cdec check` | Checks each codebase, with one section for each. The exit code is the worst one. |
| `cdec check --base-ref <ref>` | The same, against a git revision. |
| `cdec check --format json` | `{"codebases": {"<name>": <report>}}`. |
| `cdec check --log-out`, `--json-out`, `--reference`, `--rules-file`, `--source`, `--lang` | For one codebase. Add `--codebase <name>`. |
| `cdec init`, `cdec codebase`, `cdec update-assets`, `cdec agent-hook` | Work on the project. |
| `cdec parse`, `cdec convert`, `cdec diff`, `cdec diff-xmi` | Read what you name. They do not read `project.yaml`. |
| Each other command | Add `--codebase <name>`. Without it, the command stops and lists the names. |

- An issue key belongs to the codebase whose section reports it. Accept it there:
  `cdec exceptions allow <key> --reason "<why>" --codebase <name>`.
- With the MCP tools, give the name as `config_dir`, for example `config_dir: "backend"`.
  `cdec_status` and `cdec_check` with no `config_dir` cover the project.
- `cdec ui` opens the project of the folder that it starts in. With several codebases, it
  opens an overview with the check of each one. A list at the top changes the codebase.

## Export a model of the code

`cdec parse <source>` reads one folder. For a codebase with several folders, run this command.
It reads `source:` from `rules.yaml`:

```bash
cdec design <file>.json --from code --codebase <name>
```
