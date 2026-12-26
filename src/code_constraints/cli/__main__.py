"""`cdec` command-line entry point."""

from __future__ import annotations

import functools
import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, cast
from urllib.parse import quote

import typer
import yaml
from git import Repo
from typer.core import TyperGroup

from code_constraints.cli.detect import detect_language
from code_constraints.core import codebases
from code_constraints.core.codebases import project_root
from code_constraints.core.diff import diff_projects
from code_constraints.core.model import SUPPORTED_LANGUAGES, SourceLanguage
from code_constraints.core.model_io import UnsupportedModelFormat, load_model, save_model
from code_constraints.core.sources import Source, SourceTree
from code_constraints.core.xmi_writer import write_project
from code_constraints.lint.baseline import write_baseline
from code_constraints.lint.config import (
    REFERENCE_FILENAME,
    RULES_FILENAME,
    ConfigError,
    load_project_config,
    load_rules,
)
from code_constraints.lint.rules.base import Severity

if TYPE_CHECKING:
    # Annotation-only: the review machinery and the engine internals are
    # imported lazily inside the commands that use them, so `cdec parse`
    # doesn't pay for any of it.
    from collections.abc import Callable

    from code_constraints.core.model import Project
    from code_constraints.lint.config import LoadedRules, ProjectConfig
    from code_constraints.lint.engine import SourceContext
    from code_constraints.lint.report import Report
    from code_constraints.lint.rules.base import RuleContext
    from code_constraints.waivers import ApplyResult, Collected, Issue, WaiverStore
    from code_constraints.web.app import ProjectRegistration

_LANG_HELP = "python | csharp | typescript | svelte | odin | lua | julia"
_CODEBASE = "cdec.codebase"


class _CodebaseGroup(TyperGroup):
    """Takes `--codebase NAME` at each place of the command line, so each command
    has the option and no command declares it."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        end = args.index("--") if "--" in args else len(args)
        moved: list[str] = []
        rest: list[str] = []
        i = 0
        while i < end:
            if args[i] == "--codebase":
                moved += args[i : min(i + 2, end)]
                i += 2
                continue
            (moved if args[i].startswith("--codebase=") else rest).append(args[i])
            i += 1
        if moved[-1:] == ["--codebase"]:
            rest = []  # no name: let the parser report it
        return super().parse_args(ctx, [*moved, *rest, *args[end:]])


def _one_codebase(ctx: typer.Context, value: Path) -> Path:
    """The `--config` value as the folder of one codebase (`core.codebases`)."""
    if ctx.resilient_parsing:
        return value
    try:
        return codebases.resolve(value, ctx.meta.get(_CODEBASE))
    except codebases.CodebaseError as exc:
        raise typer.BadParameter(str(exc)) from exc


_CONFIG_HELP = "`.cdec/` folder. With several codebases, name one with --codebase."
_CONFIG_OPTION = typer.Option(
    Path(".cdec"), "--config", help=_CONFIG_HELP, callback=_one_codebase
)

app = typer.Typer(
    cls=_CodebaseGroup,
    help=(
        "code-constraints (cdec) — enforce architectural and implementation "
        "constraints on a codebase. "
        "Model it with parse / convert / diff. Gate it with `cdec check`, which "
        "runs every rule in .cdec/rules.yaml — architectural rules, source-tag "
        "conformance, implementation locks and the reference-architecture gate "
        "alike. Keep it moving with `cdec exceptions`, which records the "
        "violations you accept and why."
    )
)


@app.callback(invoke_without_command=True)
def _default(
    ctx: typer.Context,
    codebase: str | None = typer.Option(
        None, "--codebase", metavar="NAME",
        help="The codebase that the command is about, for a project with several "
             "(.cdec/project.yaml). It can go after the command too.",
    ),
) -> None:
    """Launch the interactive session when `cdec` is run with no subcommand."""
    ctx.meta[_CODEBASE] = codebase
    if ctx.invoked_subcommand is not None:
        return
    from code_constraints.cli.interactive import run_interactive

    run_interactive(Path.cwd())
    raise typer.Exit()


@app.command("set")
def set_settings(
    backend: str | None = typer.Option(
        None, "--backend", help="python | odin: the engine that parses and analyzes the code."
    ),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Choose the analysis backend of the project, or show it.

    `--backend odin` runs the compiled Odin port of the engines: `cdec`, the web
    app and the MCP tools then parse and check the code with it. The setting is
    `backend:` in `.cdec/rules.yaml`; `CDEC_BACKEND` overrides it for one shell.
    """
    from code_constraints import backend as backends

    rules_file = config_dir / RULES_FILENAME
    if backend is not None:
        if not rules_file.is_file():
            typer.echo(f"no {rules_file}. Run `cdec init` first.", err=True)
            raise typer.Exit(code=2)
        try:
            backends.set_backend(rules_file, backend.strip().lower())
        except (ValueError, backends.BackendError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
        typer.echo(f"backend: {backend.strip().lower()} (wrote {rules_file})")
    current = backends.configured(rules_file=rules_file)
    where = (
        f"${backends.ENV}" if os.environ.get(backends.ENV, "").strip().lower() in backends.BACKENDS
        else str(rules_file) if rules_file.is_file() else "default"
    )
    if backend is None:
        typer.echo(f"backend: {current} (from {where})")
    elif where.startswith("$"):
        typer.echo(f"note: ${backends.ENV} is set and overrides the file: backend is {current}.")
    try:
        typer.echo(f"odin binary: {backends.binary()}")
    except backends.BackendError as exc:
        typer.echo(f"odin binary: not available ({exc})")


@app.command()
def parse(
    path: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    lang: str = typer.Option(..., "--lang", help="python | csharp | typescript | svelte | odin | lua | julia"),
    out: Path = typer.Option(..., "--out", help="Destination model file (.xmi or .json)"),
) -> None:
    """Parse a source tree and write a model file (XMI 2.1 or editor JSON).

    The file is a snapshot: it records the git commit and branch of the tree,
    and whether the tree had uncommitted changes (`cdec info FILE`).
    """
    from code_constraints.core.provenance import stamp_snapshot

    project = stamp_snapshot(_parse_project(path, lang))
    _save_model_cli(project, out)
    typer.echo(f"wrote {out}")


@app.command()
def convert(
    src: Path = typer.Argument(..., exists=True, dir_okay=False, help="Model file to read (.xmi or .json)"),
    dest: Path = typer.Argument(..., help="Destination model file (.xmi or .json)"),
) -> None:
    """Convert a model file between XMI 2.1 and editor JSON.

    The JSON shape is the same one the web editor and the proposal endpoint
    use, so `cdec convert model.xmi model.json` gives you a hand-editable /
    agent-editable version of any parsed architecture — and converting back
    produces standard XMI again.
    """
    project = _load_model_cli(src)
    _save_model_cli(project, dest)
    typer.echo(f"wrote {dest}")


_MODEL_NAME_HELP = (
    "code (parse the source now) | reference (.cdec/reference.xmi) | "
    "history:<entry id> | snapshot:<snapshot id> | proposal:<plan name> | "
    "a model file (.json or .xmi)"
)


@app.command()
def design(
    out: Path = typer.Argument(..., help="The design file to write (.json or .xmi)."),
    start: str = typer.Option("code", "--from", help=f"The starting point: {_MODEL_NAME_HELP}."),
    title: str = typer.Option("", "--title", help="A short name for the design."),
    message: str = typer.Option("", "--message", "-m", help="Why the change is wanted."),
    source: Path | None = typer.Option(None, "--source", help="Override the source tree."),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Start a design: a copy of a model that records where it starts from.

    Edit the file into the target architecture, then show it with
    `cdec propose`. The file keeps `info.based_on` (the snapshot or the design
    it started from, with its git commit), `info.rationale` (why) and
    `info.notes` (why, per element), so the plan and its starting point travel
    together.
    """
    from code_constraints.core.provenance import start_design, summary

    project = _model_by_name(start, source, lang, config_dir)
    project.info = start_design(project.info, title=title, rationale=message)
    _save_model_cli(project, out)
    typer.echo(f"wrote {out}")
    typer.echo(f"  {summary(project.info)}")
    typer.echo(f"edit it, then review it with: cdec propose {out}")


@app.command()
def info(
    model: str = typer.Argument(..., help=_MODEL_NAME_HELP),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    source: Path | None = typer.Option(None, "--source", help="Override the source tree."),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Show what a model is: a snapshot or a design, its starting point, why.

    For a design, it also compares the code of today with it (class level):
    the classes still to build, to change, and in the code but not planned.
    This command writes nothing.
    """
    import json
    from dataclasses import asdict

    from code_constraints import journal
    from code_constraints.core.provenance import DESIGN, summary

    project = _model_by_name(model, source, lang, config_dir)
    meta = project.info
    distance: dict[str, int] | None = None
    if meta is not None and meta.kind == DESIGN and model != "code":
        try:
            code = _model_by_name("code", source, lang, config_dir)
            distance = journal.distance(code, project)
        except (typer.BadParameter, ValueError):
            distance = None  # No source tree resolves, or another language.
    if fmt == "json":
        typer.echo(json.dumps(
            {"info": asdict(meta) if meta else None, "summary": summary(meta),
             "classes": sum(1 for _ in project.iter_classes()), "distance": distance},
            indent=2,
        ))
        return
    typer.echo(summary(meta))
    if meta is None:
        return
    rows = [("kind", meta.kind), ("id", meta.id), ("title", meta.title),
            ("created", meta.created), ("author", meta.author), ("commit", meta.commit),
            ("branch", meta.branch), ("source", meta.source)]
    for label, value in rows:
        if value:
            typer.echo(f"  {label:<9} {value}")
    if meta.dirty:
        typer.echo("  dirty     yes: the parsed folder had uncommitted changes")
    if meta.based_on is not None:
        typer.echo(f"  from      {summary(meta.based_on)} [{meta.based_on.id}]")
    for line in meta.rationale.splitlines():
        typer.echo(f"  why       {line}")
    for element, note in meta.notes.items():
        typer.echo(f"  note      {element}: {note}")
    if distance is not None:
        typer.echo(f"  the code  {_distance_text(distance)}")


def _model_by_name(
    name: str, source: Path | None, lang: str | None, config_dir: Path
) -> Project:
    """The model that a model name names: the same names as the web app."""
    from code_constraints import journal
    from code_constraints.core.provenance import stamp_snapshot

    if name == "code":
        # A design starts from this model, so it reads the folder of proposals.
        source_path, chosen_lang, _ref = _resolve_reference_inputs(
            source, lang, None, config_dir, step="proposals"
        )
        return stamp_snapshot(_parse_project(source_path, chosen_lang))
    if name == "reference":
        try:
            path = load_project_config(config_dir).reference_path
        except ConfigError:
            path = config_dir / REFERENCE_FILENAME
    elif name.startswith("history:"):
        path = journal.model_path(config_dir, name.partition(":")[2])
    else:
        from code_constraints import timeline

        try:
            path = timeline.model_file(config_dir, name) or Path(name)
        except KeyError as exc:
            raise typer.BadParameter(str(exc.args[0])) from exc
    if not path.is_file():
        raise typer.BadParameter(f"no model at {path}")
    return _load_model_cli(path)


@app.command()
def diff(
    old_ref: str = typer.Argument(...),
    new_ref: str = typer.Argument(...),
    lang: str = typer.Option(..., "--lang"),
    out: Path = typer.Option(..., "--out"),
    repo: Path = typer.Option(Path("."), "--repo"),
    subpath: str = typer.Option(
        "", "--subpath", help="If set, only parse this directory of each revision."
    ),
) -> None:
    """Diff two git revisions and emit an annotated XMI."""
    from code_constraints.core.provenance import revision_info

    repo_path = repo.resolve()
    git_repo = Repo(str(repo_path))
    with tempfile.TemporaryDirectory(prefix="cdec-diff-") as tmp:
        old_dir = _checkout_revision(git_repo, old_ref, Path(tmp) / "old")
        new_dir = _checkout_revision(git_repo, new_ref, Path(tmp) / "new")
        target_old = old_dir / subpath if subpath else old_dir
        target_new = new_dir / subpath if subpath else new_dir
        old_proj = _parse_project(target_old, lang)
        new_proj = _parse_project(target_new, lang)
        new_proj.info = revision_info(git_repo, new_ref, subpath)
        annotated = diff_projects(old_proj, new_proj)
        _save_model_cli(annotated, out)
    typer.echo(f"wrote {out}")


@app.command("diff-vs-xmi")
def diff_vs_xmi(
    reference_xmi: Path = typer.Argument(
        ..., exists=True, dir_okay=False,
        help="Reference XMI (the OLDER side of the diff).",
    ),
    source_path: Path = typer.Argument(
        ..., exists=True, file_okay=False, dir_okay=True,
        help="Source tree to parse (the NEWER side of the diff).",
    ),
    lang: str = typer.Option(..., "--lang", help="python | csharp | typescript | svelte | odin | lua | julia"),
    out: Path = typer.Option(..., "--out", help="Destination annotated .xmi"),
) -> None:
    """Parse a source tree and diff it against a reference XMI snapshot.

    Useful when you've checkpointed an earlier version of the model as an XMI
    file and want to see what the current source code looks like relative to
    it. The reference XMI is treated as the OLD side; the freshly-parsed
    source is the NEW. Both must share the same `source_language`.
    """
    from code_constraints.core.provenance import stamp_snapshot

    old_proj = _load_model_cli(reference_xmi)
    new_proj = stamp_snapshot(_parse_project(source_path, lang))
    try:
        annotated = diff_projects(old_proj, new_proj)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    _save_model_cli(annotated, out)
    typer.echo(f"wrote {out}")


@app.command("diff-xmi")
def diff_xmi(
    old_xmi: Path = typer.Argument(..., exists=True, dir_okay=False, help="Older XMI"),
    new_xmi: Path = typer.Argument(..., exists=True, dir_okay=False, help="Newer XMI"),
    out: Path = typer.Option(..., "--out", help="Destination annotated .xmi"),
) -> None:
    """Diff two existing XMI files and emit an annotated XMI.

    Useful when you've already parsed two snapshots independently (e.g. CI
    artefacts from different branches) and just want the diff without re-
    parsing source. Both XMIs must declare the same `source_language`.
    """
    old_proj = _load_model_cli(old_xmi)
    new_proj = _load_model_cli(new_xmi)
    try:
        annotated = diff_projects(old_proj, new_proj)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    _save_model_cli(annotated, out)
    typer.echo(f"wrote {out}")


@app.command()
def init(
    config_dir: Path = typer.Option(
        Path(".cdec"), "--config", help="Directory to create (default: .cdec at cwd)."
    ),
    lang: str = typer.Option("python", "--lang", help="python | csharp | typescript | svelte | odin | lua | julia"),
    source: list[Path] = typer.Option(
        [Path(".")], "--source", help="Folder with the code. Repeat it for several folders."
    ),
    name: str = typer.Option(codebases.DEFAULT_NAME, "--name", help="Name of the codebase."),
    force: bool = typer.Option(False, "--force", help="Overwrite existing files."),
    migrate: bool = typer.Option(
        False, "--migrate",
        help="Fold an existing config.yaml / baseline.yaml / locks.yaml into "
             "rules.yaml and delete them, instead of scaffolding.",
    ),
) -> None:
    """Set up a project: `.cdec/project.yaml`, and `.cdec/<name>/` with the
    rules.yaml and a reference snapshot of its first codebase.

    rules.yaml holds the settings, the rules, the exceptions granted and the
    digests of frozen implementations, so there is one thing to commit and
    one diff to review. `cdec codebase add` adds the next codebase. `--migrate` converts a project that still has the old
    per-concern files.
    """
    from code_constraints.cli.scaffold import (
        SUPPORTED_LANGS,
        ScaffoldError,
        create_codebase,
        init_cdec_config,
        migrate_cdec_config,
    )

    if migrate:
        try:
            written, removed = migrate_cdec_config(config_dir)
        except ScaffoldError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        if not written and not removed:
            typer.echo(f"{config_dir}: nothing to migrate — already on rules.yaml.")
            return
        for path in written:
            typer.echo(f"wrote {path}")
        for path in removed:
            typer.echo(f"removed {path} (its content now lives in rules.yaml)")
        typer.echo("Review the diff, then commit .cdec/rules.yaml.")
        return

    if lang not in SUPPORTED_LANGS:
        raise typer.BadParameter(f"unsupported language: {lang}")
    for folder in source:
        if not folder.exists():
            typer.echo(f"source {folder} does not exist; skipping reference snapshot.", err=True)
    try:
        if (config_dir / RULES_FILENAME).is_file():
            # The layout with one codebase and no project.yaml: it stays.
            written = init_cdec_config(config_dir, lang, source, force=force)
        else:
            written = create_codebase(config_dir, name, lang, source, force=force)
    except ScaffoldError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    for path in written:
        typer.echo(f"wrote {path}")


codebase_app = typer.Typer(
    help="The codebases of the project: .cdec/project.yaml, and one folder for each."
)
app.add_typer(codebase_app, name="codebase")


@codebase_app.command("list")
def codebase_list(
    cdec_dir: Path = typer.Option(Path(".cdec"), "--config", help="`.cdec/` folder."),
) -> None:
    """Show each codebase with its language and its source folders."""
    found = _codebases(cdec_dir)
    for codebase in found:
        cfg = _load_config_cli(codebase.config_dir)
        folders = ", ".join(codebases.source_folders(codebase.config_dir))
        typer.echo(f"{codebase.name or '(no name)'}  {cfg.language}  {folders}")
    if not found:
        typer.echo("no codebase. Run `cdec init`, or `cdec ui`.")


@codebase_app.command("add")
def codebase_add(
    name: str = typer.Argument(..., help="Name of the new codebase, for example `frontend`."),
    lang: str = typer.Option(..., "--lang", help=_LANG_HELP),
    source: list[Path] = typer.Option(
        ..., "--source", help="Folder with the code. Repeat it for several folders."
    ),
    cdec_dir: Path = typer.Option(Path(".cdec"), "--config", help="`.cdec/` folder."),
    first: str = typer.Option(
        codebases.DEFAULT_NAME, "--first",
        help="Name for the codebase that the project has now, when it has no name yet.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask before files move."),
) -> None:
    """Add a codebase with its own language, folders, rules and reference.

    A project with `.cdec/rules.yaml` has one codebase with no name. It gets the
    name of `--first`, and its files move to `.cdec/<first>/`.
    """
    from code_constraints.cli.scaffold import SUPPORTED_LANGS, ScaffoldError, create_codebase

    if lang not in SUPPORTED_LANGS:
        raise typer.BadParameter(f"unsupported language: {lang}")
    for folder in source:
        if not folder.is_dir():
            raise typer.BadParameter(f"not a folder: {folder}", param_hint="--source")
    found = _codebases(cdec_dir)
    try:
        codebases.check_name(name)
        if [c.name for c in found] == [""]:
            if first.lower() == name.lower():
                raise codebases.CodebaseError("--first and the new name must differ")
            if not yes:
                typer.confirm(
                    f"The files in {cdec_dir} move to {cdec_dir / first}. Continue?", abort=True
                )
            typer.echo(f"moved {cdec_dir} to {codebases.name_the_first(cdec_dir, first)}")
        for path in create_codebase(cdec_dir, name, lang, source):
            typer.echo(f"wrote {path}")
    except (codebases.CodebaseError, ScaffoldError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc


def _codebases(cdec_dir: Path) -> list[codebases.Codebase]:
    try:
        return codebases.listing(cdec_dir)
    except codebases.CodebaseError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


@app.command(name="update-assets")
def update_assets(
    project_root: Path = typer.Option(
        Path("."), "--project-root", help="Project root (default: current directory)."
    ),
    no_agents: bool = typer.Option(False, "--no-agents", help="Skip updating Claude agent files."),
    no_shims: bool = typer.Option(False, "--no-shims", help="Skip updating language shims."),
    lang: str | None = typer.Option(
        None, "--lang", help="Language for shims (read from .cdec/rules.yaml if omitted)."
    ),
) -> None:
    """Update code-constraints assets (Claude agents, shims) to the version bundled with
    this installation. Run after upgrading code-constraints to pick up new agents or shim
    changes in existing projects."""
    from code_constraints.cli.scaffold import ScaffoldError, copy_agents, copy_shims, has_shim

    updated_any = False

    if not no_agents:
        try:
            dests = copy_agents(project_root, force=True)
            for dest in dests:
                typer.echo(f"updated {dest}")
            updated_any = True
        except ScaffoldError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc

    if not no_shims:
        languages = [lang] if lang else []
        if not lang:
            # The same loader `cdec check` uses: rules.yaml first, with the
            # legacy config.yaml filling gaps.
            try:
                languages = [
                    load_project_config(c.config_dir).language
                    for c in codebases.listing(project_root / ".cdec")
                ]
            except (ConfigError, codebases.CodebaseError):
                languages = []
        for language in dict.fromkeys(x for x in languages if has_shim(x)):
            try:
                dests = copy_shims(project_root, language, force=True)
                for dest in dests:
                    typer.echo(f"updated {dest}")
                updated_any = True
            except ScaffoldError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(code=1) from exc

    if not updated_any:
        typer.echo("nothing to update (use --lang to specify a language for shims)")


@app.command()
def update(
    branch: str | None = typer.Option(
        None, "--branch", help="Branch to update to (default: the currently checked-out branch)."
    ),
    no_frontend: bool = typer.Option(
        False, "--no-frontend", help="Skip rebuilding the web UI (faster; leaves dist stale)."
    ),
    force: bool = typer.Option(
        False, "--force", help="Reinstall everything even if dependencies are unchanged."
    ),
) -> None:
    """Update this installation in place — equivalent to re-running the installer.

    Pulls the latest code from GitHub, re-syncs Python dependencies (picking up
    any requirement changes), and rebuilds the web frontend. The refreshed code
    takes effect on the next `cdec` invocation.

    Install steps whose inputs are unchanged since the last run are skipped; use
    --force to reinstall regardless.
    """
    from code_constraints.cli.update import UpdateError, run_update

    try:
        repo_root = run_update(
            branch=branch, frontend=not no_frontend, force=force, echo=typer.echo
        )
    except UpdateError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"\ncode-constraints updated at {repo_root}")


AUTO_ACCEPT_CHOICES = ("rules", "locks", "effects", "spines", "reference", "all")


@app.command()
def check(
    ctx: typer.Context,
    config_dir: Path = typer.Option(
        Path(".cdec"), "--config",
        help="`.cdec/` folder. With several codebases, all of them run; --codebase runs one.",
    ),
    source: Path | None = typer.Option(
        None, "--source", help="Override the source tree from rules.yaml."
    ),
    lang: str | None = typer.Option(
        None, "--lang", help="Override the language from rules.yaml."
    ),
    rules_file: list[str] = typer.Option(
        [], "--rules-file", "-R", metavar="NAME",
        help=(
            "Run only the rules in these files from `.cdec/rules/` (name, with "
            "or without the .yaml). Default: rules.yaml plus every file in "
            "`.cdec/rules/`. Repeatable or comma-separated."
        ),
    ),
    base_ref: str | None = typer.Option(
        None, "--base-ref", help="Git ref to use as the diff baseline (parsed live)."
    ),
    reference: Path | None = typer.Option(
        None, "--reference", help="Override the reference model (default: .cdec/reference.xmi)."
    ),
    repo: Path = typer.Option(Path("."), "--repo", help="Git repo root (only used with --base-ref)."),
    format: str = typer.Option("human", "--format", help="human | json"),
    json_out: Path | None = typer.Option(None, "--json-out", help="Also write a JSON report."),
    log_out: Path | None = typer.Option(None, "--log-out", help="Also tee the human report to a file."),
    fail_on: str = typer.Option("error", "--fail-on", help="error | warning | none"),
    automatic_exceptions: list[str] = typer.Option(
        [], "--automatic-exceptions", "-A", metavar="WHAT",
        help=(
            "Accept the code as it stands now instead of failing on it. "
            "rules = grandfather every current violation into `exceptions:`; "
            "locks = record digests for newly @locked code; "
            "effects = record effect signatures for new `effect-signature-lock` targets; "
            "spines = record the shapes of new locked spines (`spine-lock`); "
            "reference = re-snapshot reference.xmi; "
            "all = every one of those. Repeatable or comma-separated."
        ),
    ),
    force: bool = typer.Option(
        False, "--force",
        help="With `--automatic-exceptions locks` (or `effects`, `spines`), also re-baseline "
             "implementations (effect signatures, spine shapes) that have CHANGED and drop released "
             "entries. This is the privileged operation: it accepts a change to frozen "
             "code or frozen behaviour.",
    ),
    target: list[str] = typer.Option(
        [], "--target", metavar="GLOB",
        help="With `--automatic-exceptions locks` or `effects`, limit the operation to "
             "the locked elements matching these qualified-name globs, so `--force` "
             "re-baselines the one change that was approved rather than every "
             "lock that drifted. Repeatable or comma-separated.",
    ),
    bypass_locks: bool = typer.Option(
        False, "--bypass-locks",
        help="Report lock violations but do not fail on them. Prints an audit banner "
             "and sets summary.bypassed in the JSON report.",
    ),
    bypass_reason: str = typer.Option(
        "", "--bypass-reason", help="Why locks are being bypassed (recorded in the output)."
    ),
    message: str = typer.Option(
        "", "--message", "-m",
        help="With `--automatic-exceptions reference`, the note for the checkpoint "
             "that the project history records.",
    ),
) -> None:
    """Check the project against every rule in `.cdec/rules.yaml`.

    Rules may also be split across `.cdec/rules/*.yaml`; all of them run by
    default, and `--rules-file` narrows the run to the files you name.

    This is the whole gate. Configured architectural rules, source-tag
    conformance, implementation locks and the reference-architecture gate are
    all rule types in that one file, so there is one command to run, one report
    to read, one exit code for CI, and one place to record an exception.

    With several codebases (`.cdec/project.yaml`), each one is checked against
    its own rules, and the exit code is the worst one.
    """
    if format not in ("human", "json"):
        raise typer.BadParameter(f"unknown format: {format}")
    name = ctx.meta.get(_CODEBASE)
    run_one = functools.partial(
        _check_codebase, source=source, lang=lang, rules_file=rules_file, base_ref=base_ref,
        reference=reference, repo=repo, format=format, json_out=json_out, log_out=log_out,
        fail_on=fail_on, automatic_exceptions=automatic_exceptions, force=force, target=target,
        bypass_locks=bypass_locks, bypass_reason=bypass_reason, message=message,
    )
    try:
        found = [] if name else codebases.listing(config_dir)
    except codebases.CodebaseError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if len(found) < 2:
        code, _ = run_one(_one_codebase(ctx, config_dir))
        if code:
            raise typer.Exit(code=code)
        return
    for option, given in (("--source", source), ("--lang", lang), ("--rules-file", rules_file),
                          ("--reference", reference), ("--json-out", json_out), ("--log-out", log_out)):
        if given:
            raise typer.BadParameter(
                f"{option} is for one codebase. Add --codebase NAME "
                f"({codebases.names(found)}).", param_hint=option
            )
    worst = 0
    reports: dict[str, Any] = {}
    for codebase in found:
        if format == "human":
            typer.echo(f"== {codebase.name} ==")
        try:
            code, report = run_one(codebase.config_dir, part=True)
        except typer.Exit as exc:  # the fault is on stderr; check the others too
            typer.echo(f"the check of the codebase {codebase.name!r} did not run", err=True)
            code, report = exc.exit_code, None
        worst = max(worst, code)
        if report is not None:
            reports[codebase.name] = report.to_json()
        if format == "human":
            typer.echo("")
    if format == "json" and (reports or not automatic_exceptions):
        _echo_json({"codebases": reports})
    if worst:
        raise typer.Exit(code=worst)


def _echo_json(payload: dict[str, Any]) -> None:
    import json

    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


def _check_codebase(
    config_dir: Path,
    *,
    source: Path | None,
    lang: str | None,
    rules_file: list[str],
    base_ref: str | None,
    reference: Path | None,
    repo: Path,
    format: str,
    json_out: Path | None,
    log_out: Path | None,
    fail_on: str,
    automatic_exceptions: list[str],
    force: bool,
    target: list[str],
    bypass_locks: bool,
    bypass_reason: str,
    message: str,
    part: bool = False,
) -> tuple[int, Report | None]:
    """`cdec check` for one codebase: its exit code and its report. The report is
    None with `--automatic-exceptions`. With `part`, the caller prints the JSON
    report, so this function writes nothing else to stdout."""
    try:
        fail_on_sev = Severity(fail_on)
    except ValueError as exc:
        raise typer.BadParameter(f"--fail-on must be error|warning|none, got {fail_on!r}") from exc
    accept = _parse_auto_accept(automatic_exceptions)
    only = _split_csv(target)
    if only and not accept & {"locks", "effects", "spines"}:
        raise typer.BadParameter(
            "--target applies to `--automatic-exceptions locks`, `effects` or `spines`"
        )

    cfg = _load_config_cli(config_dir)
    source_path = cfg.source_for("check", source)
    snapshot_source = cfg.source_for("snapshots", source)
    language = lang or cfg.language
    if language not in SUPPORTED_LANGUAGES:
        raise typer.BadParameter(f"unsupported language: {language}")
    selected = _split_csv(rules_file)
    loaded = _load_rules_cli(config_dir, selected)
    _warn_about_legacy_files(config_dir)

    from code_constraints.lint.engine import SourceContext

    ctx_info = SourceContext(
        source=source_path,
        language=language,
        config_dir=config_dir,
        reference_path=reference or cfg.reference_path,
    )

    def run(*, filtered: bool) -> Report:
        """Parse, resolve the baseline, and run every rule. `filtered` applies
        the recorded exceptions; the grandfathering pass needs the raw set."""
        from code_constraints.lint.pipeline import PipelineError, run_check

        head_proj = _parse_project(source_path, language)
        try:
            return run_check(
                head_proj,
                loaded.rules,
                cfg,
                source=source_path,
                language=language,
                reference=reference,
                base_ref=base_ref,
                repo=repo,
                filtered=filtered,
                bypass_locks=bypass_locks,
                bypass_reason=bypass_reason,
            )
        except PipelineError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc

    if accept:
        _apply_automatic_exceptions(
            accept, loaded, ctx_info, config_dir, run,
            force=force, only=only, note=message, snapshot_source=snapshot_source,
        )
        return 0, None

    report = run(filtered=True)

    human_text = report.to_human()
    if format == "human":
        typer.echo(human_text, nl=False)
    elif not part:
        _echo_json(report.to_json())
    to_stderr = part and format == "json"

    json_target = json_out or cfg.json_out
    if json_target is not None:
        report.write_json(json_target)
        typer.echo(f"wrote {json_target}", err=to_stderr)

    # The human report is what `cdec exceptions patch` expects to be handed
    # back, marked up — so the log is that text verbatim, whatever --format said.
    log_target = log_out or cfg.log_out
    if log_target is not None:
        log_target.parent.mkdir(parents=True, exist_ok=True)
        log_target.write_text(human_text, encoding="utf-8")
        typer.echo(f"wrote {log_target}", err=to_stderr)

    return (1 if report.has_failures(fail_on_sev) else 0), report


def _parse_auto_accept(values: list[str]) -> set[str]:
    """Normalise `--automatic-exceptions` into the set of things to accept."""
    out: set[str] = set()
    for raw in values:
        for part in str(raw).split(","):
            item = part.strip().lower()
            if not item:
                continue
            if item not in AUTO_ACCEPT_CHOICES:
                raise typer.BadParameter(
                    f"--automatic-exceptions must be one of "
                    f"{', '.join(AUTO_ACCEPT_CHOICES)}; got {item!r}"
                )
            out.add(item)
    if "all" in out:
        out = {"rules", "locks", "effects", "spines", "reference"}
    return out


def _apply_automatic_exceptions(
    accept: set[str],
    loaded: LoadedRules,
    ctx_info: SourceContext,
    config_dir: Path,
    run: Callable[..., Report],
    *,
    force: bool,
    only: list[str],
    note: str = "",
    snapshot_source: Source | None = None,
) -> None:
    """Record the current state as approved, instead of failing on it.

    Order matters. The rules that carry a baseline of their own (the reference
    snapshot, the lock ledger) are settled first, then the checks are re-run,
    and only what is *still* reported gets grandfathered into `exceptions:`. Do
    it the other way round and you would write exceptions for issues the
    re-snapshot was about to erase.
    """
    from dataclasses import replace

    from code_constraints.lint.rules.base import RuleSkipped

    ordered = (
        ("reference", "reference-architecture"),
        ("reference", "architecture"),
        ("locks", "implementation-locks"),
        ("effects", "effect-signature-lock"),
        ("spines", "spine-lock"),
    )
    for what, type_name in ordered:
        if what not in accept:
            continue
        rules = loaded.of_type(type_name)
        # A reference is a snapshot, so it reads the folder of the snapshots.
        step_info = (
            replace(ctx_info, source=snapshot_source)
            if type_name == "reference-architecture" and snapshot_source is not None
            else ctx_info
        )
        if not rules and type_name == "architecture":
            continue  # pinned only when an `architecture` rule asks for it
        if not rules and what == "reference":
            # The reference is also the baseline of every `scope: diff` rule,
            # so it is re-snapshotted without a `reference-architecture` rule.
            _snapshot_project_reference(step_info, config_dir, note)
            continue
        if not rules:
            typer.echo(
                f"--automatic-exceptions {what}: no `{type_name}` rule in rules.yaml, "
                f"nothing to record."
            )
            continue
        for rule in rules:
            typer.echo(f"[{rule.rule_id}] recording the current state:")
            try:
                lines = rule.accept_current_state(
                    _auto_accept_context(step_info),
                    force=force,
                    # `--target` names locked elements. The reference is one
                    # snapshot, so it has nothing to narrow.
                    only=only if what in ("locks", "effects", "spines") else (),
                )
            except RuleSkipped as exc:
                typer.echo(f"  skipped: {exc}")
                continue
            for line in lines:
                typer.echo(line)
            if what == "reference":
                _record_history(
                    config_dir,
                    "checkpoint",
                    "Architecture baseline pinned" if type_name == "architecture"
                    else "Reference re-snapshotted",
                    rule.reference_path(_auto_accept_context(step_info)),  # type: ignore[attr-defined]
                    note,
                )

    if "rules" in accept:
        report = run(filtered=False)
        grandfathered = [v for v in report.violations if v.waivable]
        path = write_baseline(config_dir, grandfathered)
        typer.echo(
            f"--automatic-exceptions rules: recorded {len(grandfathered)} exception(s) "
            f"in {path}"
        )
        refused = [v for v in report.violations if not v.waivable and v.key_engine != "traits"]
        if refused:
            typer.echo(
                f"  {len(refused)} lock violation(s) were NOT grandfathered — a frozen "
                f"implementation is accepted with "
                f"`--automatic-exceptions locks --force`, a frozen effect signature with "
                f"`--automatic-exceptions effects --force`, never as an exception:"
            )
            for v in refused:
                typer.echo(f"    - [{v.key()}] {v.qualified_name}")
        conflicted = [v for v in report.violations if not v.waivable and v.key_engine == "traits"]
        if conflicted:
            typer.echo(
                f"  {len(conflicted)} trait conflict(s) were NOT grandfathered — the code "
                f"and .cdec/rules.yaml disagree, and cdec will not choose. Fix one side:"
            )
            for v in conflicted:
                typer.echo(f"    - [{v.key()}] {v.qualified_name} ({v.signature})")


def _snapshot_project_reference(
    ctx_info: SourceContext, config_dir: Path, note: str
) -> None:
    from code_constraints.lint.pipeline import snapshot_reference

    path = ctx_info.reference_path or (config_dir / REFERENCE_FILENAME)
    if ctx_info.source is None or not ctx_info.language:
        typer.echo("--automatic-exceptions reference: no source tree resolved.")
        return
    project = snapshot_reference(ctx_info.source, ctx_info.language, path)
    n_classes = sum(1 for _ in project.iter_classes())
    typer.echo(f"wrote {path} ({n_classes} class(es) snapshotted from {ctx_info.source})")
    _record_history(config_dir, "checkpoint", "Reference re-snapshotted", path, note)


def _record_history(
    config_dir: Path, kind: str, title: str, reference_path: Path, note: str
) -> None:
    """Add the model that became the reference to the project history."""
    from code_constraints import journal

    entry = journal.record_reference(config_dir, kind, title, reference_path, note=note)
    if entry is not None:
        typer.echo(f"history: recorded {entry.kind} {entry.id}")


def _auto_accept_context(source_context: SourceContext) -> RuleContext:
    """A minimal `RuleContext` for `accept_current_state`.

    The baselining hooks re-read the source themselves and never look at the
    model, so there is no reason to parse one just to hand it over.
    """
    from code_constraints.core.model import Project
    from code_constraints.lint.rules.base import RuleContext

    language = cast(SourceLanguage, source_context.language or "python")
    return RuleContext(
        project=Project(source_language=language),
        has_diff=False,
        source=source_context.source,
        language=source_context.language,
        config_dir=source_context.config_dir,
        reference_path=source_context.reference_path,
    )


def _warn_about_legacy_files(config_dir: Path) -> None:
    """Point out per-concern files that `rules.yaml` has superseded."""
    from code_constraints.lint.config import legacy_files

    stale = legacy_files(config_dir)
    if not stale:
        return
    names = ", ".join(p.name for p in stale)
    typer.echo(
        f"note: {names} in {config_dir} are the old per-concern files. They are still "
        f"read, but everything now lives in rules.yaml — fold them in with "
        f"`cdec init --migrate`.",
        err=True,
    )


# ---------------------------------------------------------------------------
# Retired commands.
#
# `enforce`, `lock` and `reference test` were three more gates with three more
# reports and three more exit codes. They are rule types in `rules.yaml` now and
# run inside `cdec check`. Typer would answer an old invocation with "No such
# command", which tells a user nothing, so each one survives as a hidden stub
# that says where the behaviour went.
# ---------------------------------------------------------------------------

_RETIRED = {
    "enforce": (
        "`cdec enforce` is now the `tag-conformance` rule type, checked by "
        "`cdec check`.\n"
        "Add this to .cdec/rules.yaml:\n"
        "    - id: tags-must-be-honoured\n"
        "      type: tag-conformance\n"
        "      severity: error\n"
        "then run `cdec check`."
    ),
    "lock": (
        "`cdec lock` is now the `implementation-locks` rule type, checked by "
        "`cdec check`.\n"
        "Add this to .cdec/rules.yaml:\n"
        "    - id: frozen-implementations\n"
        "      type: implementation-locks\n"
        "      severity: error\n"
        "then:\n"
        "    cdec check                                       # verify (was: lock check)\n"
        "    cdec check --automatic-exceptions locks          # baseline (was: lock set)\n"
        "    cdec check --automatic-exceptions locks --force  # re-baseline (was: --force)\n"
        "The ledger lives in the `locks:` section of rules.yaml; "
        "`cdec init --migrate` folds an existing .cdec/locks.yaml in."
    ),
}


def _retired(name: str) -> None:
    typer.echo(_RETIRED[name], err=True)
    raise typer.Exit(code=2)


_PASSTHROUGH = {"ignore_unknown_options": True, "allow_extra_args": True}


@app.command(hidden=True, context_settings=_PASSTHROUGH)
def enforce(ctx: typer.Context) -> None:
    """Retired — see `cdec check` and the `tag-conformance` rule type."""
    _retired("enforce")


@app.command(hidden=True, context_settings=_PASSTHROUGH)
def lock(ctx: typer.Context) -> None:
    """Retired — see `cdec check` and the `implementation-locks` rule type."""
    _retired("lock")


# The text of each `state` of `lock_overview`.
_LOCK_STATES = {
    "ok": "locked",
    "missing": "TAGGED, NOT RECORDED",
    "changed": "CHANGED",
    "unlocked": "recorded, tag gone",
    "algo-mismatch": "recorded with another digest algorithm",
}


@app.command()
def locks(
    source: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Source tree to scan (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    show_all: bool = typer.Option(False, "--all", help="Also list every element that you can lock."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Show what is frozen, and whether each lock still matches the code.

    Read-only, and the exit code is 0 also for a changed lock. `cdec check` is the
    gate, and `cdec check --automatic-exceptions locks` records the new locks.
    """
    from code_constraints.lint.rules.base import RuleSkipped
    from code_constraints.lint.rules.implementation_locks import lock_overview
    from code_constraints.lock import LockfileError, UnsupportedLockLanguage

    source_path, chosen_lang, _ = _resolve_reference_inputs(source, lang, None, config_dir)
    try:
        overview = lock_overview(source_path, chosen_lang, config_dir)
    except (ConfigError, LockfileError, RuleSkipped, UnsupportedLockLanguage) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if not show_all:
        overview["targets"] = [r for r in overview["targets"] if r["state"] != "lockable"]
    if as_json:
        import json

        typer.echo(json.dumps(overview, indent=2))
        return
    for row in overview["targets"]:
        state = _LOCK_STATES.get(row["state"], row["state"])
        digest = f"  {row['digest'][:12]}" if row["digest"] else ""
        typer.echo(f"  {row['kind']:<8} {row['target']} — {row['file']}:{row['line']}  [{state}]{digest}")
    for name in overview["stale_entries"]:
        typer.echo(f"  STALE    {name} — in the ledger, no longer in the source")
    counts = overview["summary"]
    typer.echo(
        f"{counts['lockable']} lockable, {counts['tagged']} tagged, "
        f"{counts['baselined']} recorded, {counts['stale']} stale."
    )


@app.command()
def abstractions(
    source: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Source tree to scan (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    threshold: float = typer.Option(0.8, "--threshold", min=0.0, max=1.0, help="The minimum verdict score."),
    min_tokens: int = typer.Option(40, "--min-tokens", min=0, help="Ignore units with fewer AST tokens."),
    kind: list[str] = typer.Option([], "--kind", help="Report only function | method | class pairs."),
    verdict: list[str] = typer.Option([], "--verdict", help="Report only these verdicts."),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Report the functions, methods and classes that are candidates for one shared
    abstraction. Read-only: to gate on them, add an `abstraction-candidates` rule.

    Each pair has a score, a verdict (what blocks a plain merge), the reason why the
    pair was compared, one note for each difference and a refactor hint.
    """
    from code_constraints.abstraction import KINDS, VERDICTS, find_candidates, format_text

    for value, allowed, name in ((kind, KINDS, "--kind"), (verdict, VERDICTS, "--verdict")):
        if unknown := sorted(set(value) - set(allowed)):
            raise typer.BadParameter(f"{', '.join(unknown)}; use one of {', '.join(allowed)}", param_hint=name)
    if fmt not in ("text", "json"):
        raise typer.BadParameter("use text or json", param_hint="--format")
    source_path, chosen_lang, _ = _resolve_reference_inputs(source, lang, None, config_dir)
    try:
        rows = find_candidates(source_path, chosen_lang, threshold, min_tokens)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    rows = [r for r in rows if (not kind or r["a"]["kind"] in kind) and (not verdict or r["verdict"] in verdict)]
    if fmt == "json":
        import json

        typer.echo(json.dumps(rows, indent=2))
        return
    if rows:
        typer.echo(format_text(rows))
    typer.echo(f"{len(rows)} candidate pairs at threshold {threshold} in {source_path}", err=True)


# ---------------------------------------------------------------------------
# The behaviour model: `cdec esd` and `cdec effects` (read-only).
# ---------------------------------------------------------------------------


def _behaviour_cli(source: Path | None, lang: str | None, config_dir: Path):  # type: ignore[no-untyped-def]
    from code_constraints.effects import UnsupportedEffectsLanguage, build_behaviour
    from code_constraints.effects.effects_file import EffectsFileError

    source_path, chosen_lang, _ = _resolve_reference_inputs(source, lang, None, config_dir)
    try:
        return build_behaviour(source_path, chosen_lang, None,
                               config_dir if config_dir.is_dir() else None)
    except (UnsupportedEffectsLanguage, EffectsFileError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _against(spec: str, kind: str, target: str, doc: dict[str, Any] | None,
             source: Path | None, lang: str | None, config_dir: Path) -> dict[str, Any]:
    """`--against`: the older version of a diagram and what changed."""
    from code_constraints.diagrams import DiagramError, compare

    source_path, chosen_lang, _ = _resolve_reference_inputs(source, lang, None, config_dir)
    try:
        return compare(spec, kind, target, now=doc,
                       cfg=config_dir if config_dir.is_dir() else None,
                       source=source_path, language=chosen_lang, project_root=Path.cwd())
    except DiagramError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _print_against(spec: str, kind: str, target: str, doc: dict[str, Any] | None,
                   source: Path | None, lang: str | None, config_dir: Path,
                   fmt: str, out: Path | None) -> None:
    import json

    from code_constraints.diagrams import render
    from code_constraints.effects.spine import diff_text

    result = _against(spec, kind, target, doc, source, lang, config_dir)
    if fmt == "json":
        payload = json.dumps({"doc": doc, "against": spec, "label": result["label"],
                              "diff": result["diff"]}, indent=2, ensure_ascii=False) + "\n"
    elif fmt == "svg":
        payload = render(kind, doc) if doc is not None else ""
    else:
        payload = diff_text(result["diff"], title=f"{kind} {target} against {result['label']}".replace(
            "  ", " ")) + "\n"
    if out is not None:
        out.write_text(payload, encoding="utf-8")
        typer.echo(f"wrote {out}", err=True)
    else:
        typer.echo(payload, nl=False)


@app.command()
def spines(
    source: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Source tree (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    config_dir: Path = _CONFIG_OPTION,
    against: str | None = typer.Option(
        None, "--against",
        help="Compare every watched spine with an older version: rev:<git ref>, "
             "snapshot:<id> or view:<name>.",
    ),
    fail_on_change: bool = typer.Option(
        False, "--fail-on-change", help="With --against: exit 1 when a spine changed."),
) -> None:
    """List the watched spines: the functions tagged `@spine` (C# `[Spine]`),
    with their title and constraints (`allow`, `forbid`, `locked`).

    With `--against`, each is compared with an older version, so a pull
    request shows how its main loops and handlers changed. Draw one with
    `cdec esd <function>`; the Diagrams page of `cdec ui` lists them first.
    """
    import json

    from code_constraints.effects.spine import diff_text, tagged

    if fmt not in ("text", "json"):
        raise typer.BadParameter("use text or json", param_hint="--format")
    model = _behaviour_cli(source, lang, config_dir)
    watched = tagged(model)
    rows: list[dict[str, Any]] = []
    changed = 0
    for qn, tag in watched.items():
        row: dict[str, Any] = {"function": qn, **vars(tag)}
        if against:
            from code_constraints.effects.components import esd_cached

            result = _against(against, "spine", qn, esd_cached(model, qn), source, lang, config_dir)
            row["label"], row["diff"] = result["label"], result["diff"]
            changed += not result["diff"]["same"]
        rows.append(row)
    if fmt == "json":
        typer.echo(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        for row in rows:
            opts = [f"allow={row['allow']}" if row["allow"] else "",
                    f"forbid={row['forbid']}" if row["forbid"] else "",
                    "locked" if row["locked"] else ""]
            title = f'  "{row["name"]}"' if row["name"] else ""
            typer.echo(f"{row['function']}{title}  {' '.join(o for o in opts if o)}".rstrip())
            if "diff" in row:
                for line in diff_text(row["diff"], title=f"  against {row['label']}").splitlines():
                    typer.echo(f"  {line}" if not line.startswith("  ") else line)
        if not rows:
            typer.echo("no function is tagged @spine")
    typer.echo(f"{len(rows)} watched spine(s)" + (f", {changed} changed" if against else ""),
               err=True)
    if fail_on_change and changed:
        raise typer.Exit(code=1)


@app.command()
def esd(
    function: str = typer.Argument(..., help="Qualified name of the focal function, e.g. shop.Orders.place."),
    source: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Source tree (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    fmt: str | None = typer.Option(None, "--format", help="text | json | svg (default: from -o, else text)."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Write to this file instead of stdout."),
    config_dir: Path = _CONFIG_OPTION,
    traces: list[str] | None = typer.Option(
        None, "--traces",
        help="OpenTelemetry traces (OTLP/JSON files, globs or folders) to lay over the "
             "diagram. Repeatable.",
    ),
    against: str | None = typer.Option(
        None, "--against",
        help="Compare with an older version and print what changed: rev:<git ref>, "
             "snapshot:<id>, view:<name> (a shared view of .cdec/views/) or a .json file "
             "written with --format json.",
    ),
) -> None:
    """Draw the execution spine diagram of one function: its steps in program
    order, the lanes it touches (owner state, collaborators, resources, queues),
    suspension windows, and its effect signature.

    Python, C# and TypeScript. The diagram is computed from the same effect summaries the
    behavioural rules check, and its SVG is deterministic.

    With `--traces`, what the traces observed is marked (◉), a `?` is filled
    with what was observed under it, a hazard the traces demonstrate is
    promoted to observed, and the disagreements are listed.

    With `--against`, the spine is compared with an older version: steps
    added (+), removed (-) and changed (~), and lanes, hazards and effects that
    came or went. `--format json` gives `{doc, against, label, diff}`.
    """
    import json

    from code_constraints.effects.esd import EsdError, build_esd, validate
    from code_constraints.effects.esd_render import render_svg, render_text

    if fmt is None:
        suffix = out.suffix.lower() if out is not None else ""
        fmt = {".svg": "svg", ".json": "json"}.get(suffix, "text")
    if fmt not in ("text", "json", "svg"):
        raise typer.BadParameter("use text, json or svg", param_hint="--format")
    model = _behaviour_cli(source, lang, config_dir)
    try:
        doc = build_esd(model, function)
    except EsdError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if traces:
        from code_constraints.effects.traces import TraceFileError, trace_index

        try:
            idx = trace_index(model, list(traces), Path.cwd())
        except (TraceFileError, OSError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
        enriched, _found = idx.enrich(function)
        if enriched is not None:
            doc = enriched
        if function not in idx.by_fn:
            typer.echo(f"note: no span of the traces matches {function}", err=True)
    problems = validate(doc)
    for p in problems:
        typer.echo(f"warning: ESD invariant {p}", err=True)
    if against:
        _print_against(against, "spine", function, doc, source, lang, config_dir, fmt, out)
        return
    if fmt == "json":
        payload = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    elif fmt == "svg":
        payload = render_svg(doc)
    else:
        payload = render_text(doc)
    if out is not None:
        out.write_text(payload, encoding="utf-8")
        typer.echo(f"wrote {out}", err=True)
    else:
        typer.echo(payload, nl=False)


@app.command("traces")
def traces_cmd(
    files: list[str] = typer.Argument(
        None, help="OpenTelemetry traces: OTLP/JSON files, globs or folders "
                   "(default: .cdec/traces/).",
    ),
    source: Path | None = typer.Option(
        None, "--source", exists=True, file_okay=False, dir_okay=True,
        help="Source tree (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    coverage: bool = typer.Option(
        False, "--coverage", help="Also list predicted effects no trace shows."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Compare what the code can do with what traces show it did (spec 14.4).

    Every span is matched to a step of the behaviour model by code location
    and function spans. The report lists: `unpredicted` (an effect a resolved
    step does not have statically), `unmatched` (a span in analysed code no
    step accounts for), `filled` (a `?` the traces resolve), `unobserved`
    (with --coverage) and the hazards the traces demonstrate. Exits 1 when
    there is an unpredicted or unmatched span.
    """
    import json

    from code_constraints.effects.traces import TraceFileError, trace_index

    if fmt not in ("text", "json"):
        raise typer.BadParameter("use text or json", param_hint="--format")
    model = _behaviour_cli(source, lang, config_dir)
    patterns = list(files or []) or [str(config_dir / "traces")]
    try:
        idx = trace_index(model, patterns, Path.cwd())
    except (TraceFileError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    docs, found = idx.report()
    if not coverage:
        found = [d for d in found if d.category != "unobserved"]
    observed = [{"function": qn, "kind": h["kind"], "severity": h["severity"],
                 "message": h["message"]}
                for qn, doc in sorted(docs.items()) for h in doc.get("hazards") or []
                if h.get("evidence") == "observed"]
    errors = [d for d in found if d.severity == "error"]
    if fmt == "json":
        typer.echo(json.dumps({
            "spans": len(idx.spans), "functions": sorted(docs),
            "foreign": len(idx.foreign),
            "disagreements": [d.to_json() for d in found],
            "observed_hazards": observed}, indent=2, ensure_ascii=False))
    else:
        typer.echo(f"{len(idx.spans)} span(s); {len(docs)} function(s) observed; "
                   f"{len(idx.foreign)} span(s) outside the analysed code")
        for qn in sorted(docs):
            n = docs[qn].get("observed", {}).get("invocations", 0)
            typer.echo(f"  {qn}  ◉×{n}")
        if observed:
            typer.echo("\nhazards the traces demonstrate:")
            for h in observed:
                typer.echo(f"  [{h['severity']}] {h['function']}: {h['kind']}: {h['message']}")
        if found:
            typer.echo("\ndisagreements:")
            for d in found:
                where = f" ({d.file}:{d.line})" if d.file else ""
                typer.echo(f"  [{d.category}] {d.element}{where}: {d.message}")
        else:
            typer.echo("\nno disagreements")
    if errors:
        raise typer.Exit(code=1)


effects_app = typer.Typer(
    help=(
        "Query the behaviour model: what a function does (`of`), who writes a lane "
        "(`who-writes`), who keeps a handle (`who-holds`), and the calls the "
        "analysis could not resolve (`unresolved`). Python, C# and TypeScript."
    )
)
app.add_typer(effects_app, name="effects")


@effects_app.command("of")
def effects_of_cmd(
    function: str = typer.Argument(..., help="Qualified name of the function."),
    source: Path | None = typer.Argument(None, exists=True, file_okay=False, dir_okay=True),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    direct: bool = typer.Option(False, "--direct", help="Only the function's own effects."),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """The effect signature of one function, with the evidence chain per effect."""
    import json

    model = _behaviour_cli(source, lang, config_dir)
    if function not in model.summaries:
        from code_constraints.effects.esd import _not_found

        typer.echo(_not_found(model, function), err=True)
        raise typer.Exit(code=2)
    rows = [
        {"kind": key.kind, "lane": lane, "evidence": ev.chain(), "resolution": ev.resolution}
        for key, lane, ev in model.effects_of(function, transitive=not direct)
    ]
    if fmt == "json":
        typer.echo(json.dumps({"function": function, "signature": model.signature(function),
                               "effects": rows}, indent=2))
        return
    typer.echo(f"{function}: {model.signature_text(function)}")
    for r in rows:
        typer.echo(f"  {r['kind']} {r['lane']}: {r['evidence']}")


@effects_app.command("who-writes")
def effects_who_writes(
    lane: str = typer.Argument(..., help="Lane glob, e.g. 'shop.Cart.items' or 'db' or '*.Receipt.*'."),
    source: Path | None = typer.Argument(None, exists=True, file_okay=False, dir_okay=True),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    fmt: str = typer.Option("text", "--format", help="text | json"),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Every function that writes, mutates or emits on a lane, at the direct site."""
    import json

    model = _behaviour_cli(source, lang, config_dir)
    rows = [{"function": fn, "effect": what, "evidence": ev.chain()}
            for fn, what, ev in model.who_writes(lane)]
    if fmt == "json":
        typer.echo(json.dumps(rows, indent=2))
        return
    for r in rows:
        typer.echo(f"{r['function']}: {r['effect']}  ({r['evidence']})")
    typer.echo(f"{len(rows)} writer(s) of {lane}", err=True)


@effects_app.command("who-holds")
def effects_who_holds(
    type_glob: str = typer.Argument(..., help="Type glob, e.g. 'shop.Planner' or '*Session'."),
    source: Path | None = typer.Argument(None, exists=True, file_okay=False, dir_okay=True),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Functions that keep a handle of a type beyond the call (retained escapes)."""
    model = _behaviour_cli(source, lang, config_dir)
    rows = model.who_holds(type_glob)
    for fn, what, holder in rows:
        typer.echo(f"{fn}: retains {what} in {holder}")
    typer.echo(f"{len(rows)} holder(s) of {type_glob}", err=True)


@effects_app.command("unresolved")
def effects_unresolved(
    source: Path | None = typer.Argument(None, exists=True, file_okay=False, dir_okay=True),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Calls the analysis could not resolve, most frequent first. Each is a `?`
    in some function's summary; a rule in .cdec/effects.yaml resolves it."""
    from collections import Counter

    model = _behaviour_cli(source, lang, config_dir)
    counts = Counter(u.text for u in model.unresolved)
    for text, n in counts.most_common():
        typer.echo(f"{n:>5}  {text}")
    typer.echo(f"{sum(counts.values())} unresolved call(s), {len(counts)} distinct", err=True)


@app.command()
def components(
    scope: str = typer.Option(
        "all", "--scope",
        help="neighbourhood:<function>[:depth] | component:<id>[,<id>...][:depth] | "
             "subsystem:<namespace> | context:<name> | lane:<glob> | all",
    ),
    focus: str = typer.Option(
        "", "--focus", metavar="A,B",
        help="Show these boxes only: a class, a field, a store, or a package as one box. What is "
             "inside a box is folded into it. Not with --against.",
    ),
    source: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Source tree (default: `source:` of .cdec/rules.yaml).",
    ),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    fmt: str | None = typer.Option(None, "--format", help="text | json | svg (default: from -o, else text)."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Write to this file instead of stdout."),
    config_dir: Path = _CONFIG_OPTION,
    against: str | None = typer.Option(
        None, "--against",
        help="Compare with an older version and print what changed: rev:<git ref>, "
             "snapshot:<id>, view:<name> (a shared view of .cdec/views/) or a .json file "
             "written with --format json.",
    ),
) -> None:
    """Draw the component view: which components read, write, call, create and
    hold which, grouped by execution context (`contexts:` in rules.yaml and
    `@context` tags). Each edge lists the functions and lines behind it.

    Overlays mark the edges the behaviour rules care about: `unguarded_write`
    (a write across contexts into an unguarded lane), `held_read` (a read held
    across a suspension) and `retained_access` (a kept reference).
    """
    from code_constraints.effects.components import (
        ScopeError,
        boxes_of,
        component_graph,
        focused,
        render_json,
        render_svg,
        render_text,
    )
    from code_constraints.effects.contexts import load_contexts

    if fmt is None:
        suffix = out.suffix.lower() if out is not None else ""
        fmt = {".svg": "svg", ".json": "json"}.get(suffix, "text")
    if fmt not in ("text", "json", "svg"):
        raise typer.BadParameter("use text, json or svg", param_hint="--format")
    names = [n.strip() for n in focus.split(",") if n.strip()]
    if names and against:
        raise typer.BadParameter("it does not work with --against", param_hint="--focus")
    model = _behaviour_cli(source, lang, config_dir)
    cmap = load_contexts(config_dir if config_dir.is_dir() else None, model.env.project)
    try:
        doc = component_graph(model, cmap, scope).to_json()
    except ScopeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if names:
        boxes, missing = boxes_of(doc, names)
        if missing:
            typer.echo(f"no single box for: {', '.join(missing)}. Give the full name.", err=True)
            raise typer.Exit(code=2)
        doc = focused(doc, boxes)
    if against:
        _print_against(against, "components", scope, doc, source, lang, config_dir, fmt, out)
        return
    payload = {"json": render_json, "svg": render_svg}.get(fmt, render_text)(doc)
    if out is not None:
        out.write_text(payload, encoding="utf-8")
        typer.echo(f"wrote {out}", err=True)
    else:
        typer.echo(payload, nl=False)


@app.command()
def architecture(
    root: Path | None = typer.Argument(
        None, exists=True, file_okay=False, dir_okay=True,
        help="Repository root (default: `root:` of .cdec/architecture.yaml, else the folder "
             "holding .cdec/).",
    ),
    derive: bool = typer.Option(
        False, "--derive",
        help="Write a first .cdec/architecture.yaml that declares every derived relation.",
    ),
    pin: bool = typer.Option(
        False, "--pin", help="Pin the derived view as the baseline (.cdec/architecture.json).",
    ),
    force: bool = typer.Option(False, "--force", help="With --derive, overwrite the file."),
    fmt: str | None = typer.Option(None, "--format", help="text | json | svg (default: from -o, else text)."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Write to this file instead of stdout."),
    config_dir: Path = _CONFIG_OPTION,
    traces: list[str] | None = typer.Option(
        None, "--traces",
        help="OpenTelemetry traces (OTLP/JSON files, globs or folders): mark the relations "
             "that ran and fill unresolved URLs. Repeatable.",
    ),
) -> None:
    """Draw the solution architecture: containers, data stores, topics and
    external systems, derived from entry points, compose, Kubernetes, Helm and
    Terraform files and each container's effects.

    Each relation says whether it is declared (`.cdec/architecture.yaml`),
    derived from the code, or both. A relation that is only derived is
    undeclared; one that is only declared is stale. Findings against the
    declared layer and the pinned baseline are listed at the end; the
    `architecture` rule type turns them into `cdec check` issues.

    With `--traces`, relations that ran are marked observed, URLs built at
    run time are filled in from the spans, and a relation that ran but that
    no code derives is reported as `unpredicted`.
    """
    from code_constraints.effects.architecture import (
        ARCHITECTURE_FILE,
        ArchitectureFileError,
        baseline_path,
        compare,
        derive_architecture,
        load_baseline,
        render_declared,
        write_baseline,
    )
    from code_constraints.effects.architecture.render import (
        render_json,
        render_svg,
        render_text,
    )

    if fmt is None:
        suffix = out.suffix.lower() if out is not None else ""
        fmt = {".svg": "svg", ".json": "json"}.get(suffix, "text")
    if fmt not in ("text", "json", "svg"):
        raise typer.BadParameter("use text, json or svg", param_hint="--format")
    cfg = config_dir if config_dir.is_dir() else None
    spans = None
    if traces:
        from code_constraints.effects.traces import TraceFileError, expand, load_spans

        files = expand(list(traces), Path.cwd())
        try:
            if not files:
                raise TraceFileError(f"no trace files match {', '.join(traces)}")
            spans = load_spans(files)
        except (TraceFileError, OSError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
    try:
        model, declared = derive_architecture(cfg, None, root, spans=spans)
    except ArchitectureFileError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    doc = model.to_json()
    if derive:
        target = config_dir / ARCHITECTURE_FILE
        if target.exists() and not force:
            typer.echo(f"{target} exists; pass --force to overwrite it.", err=True)
            raise typer.Exit(code=1)
        base = project_root(config_dir.resolve())
        try:
            rel_root = model.root.relative_to(base).as_posix()
        except ValueError:
            rel_root = model.root.as_posix()
        config_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(render_declared(doc, "" if rel_root == "." else rel_root),
                          encoding="utf-8")
        typer.echo(f"wrote {target}", err=True)
    if pin:
        write_baseline(model, baseline_path(config_dir))
        typer.echo(f"wrote {baseline_path(config_dir)}", err=True)
    if derive or pin:
        return
    findings = compare(model, declared, load_baseline(baseline_path(config_dir)))
    if fmt == "svg":
        payload = render_svg(doc)
    elif fmt == "json":
        payload = render_json(doc, findings)
    else:
        payload = render_text(doc, findings)
    if out is not None:
        out.write_text(payload, encoding="utf-8")
        typer.echo(f"wrote {out}", err=True)
    else:
        typer.echo(payload, nl=False)


@app.command()
def explain(
    key: str = typer.Argument(..., help="An issue key from `cdec check`, e.g. E-2417CABA."),
    config_dir: Path = _CONFIG_OPTION,
    source: Path | None = typer.Option(None, "--source", help="Override source tree."),
    diagram: bool = typer.Option(False, "--diagram", help="Also print the function's spine."),
) -> None:
    """The evidence behind one finding: where it is, which rule reported it, the
    chain of calls that produces each effect, and how to accept or fix it."""
    from code_constraints.cli.explain import explain_issue

    collected = _collect_issues_cli(config_dir, source=source)
    wanted = key.strip().upper()
    issue = next((i for i in collected.issues if i.key.upper() == wanted), None)
    if issue is None:
        typer.echo(f"no issue with key {key} is reported right now (run `cdec check`; "
                   f"a key from an old report may have been fixed).", err=True)
        raise typer.Exit(code=2)
    typer.echo(explain_issue(issue, collected, config_dir, diagram=diagram, source=source),
               nl=False)


# ---------------------------------------------------------------------------
# `cdec exceptions` — the review loop.
#
# Enforcement that can only say "no" gets switched off. These commands are the
# other half: read the report, decide which issues are acceptable, record the
# decision (with a reason) in the `exceptions:` section of `.cdec/rules.yaml`,
# and keep moving. Every issue prints a stable key, so a decision can be quoted
# by a human editing a text file or by an agent passing a key on the command
# line — the two paths resolve to exactly the same operation.
# ---------------------------------------------------------------------------

exceptions_app = typer.Typer(
    help=(
        "Accept known violations, with a reason. `review` writes an editable "
        "report, `patch` applies the lines you marked [ALLOW], `allow`/`remove` "
        "take keys directly, `prune` drops the ones that no longer apply."
    )
)
app.add_typer(exceptions_app, name="exceptions")
# `baseline` was the old name for this group, back when the decisions lived in
# their own file. Kept as a hidden alias so existing scripts and muscle memory
# keep working.
app.add_typer(exceptions_app, name="baseline", hidden=True)


@exceptions_app.command("review")
def exceptions_review(
    config_dir: Path = _CONFIG_OPTION,
    out: Path | None = typer.Option(
        None, "--out", "-o", help="Write the review file here (default: stdout)."
    ),
    source: Path | None = typer.Option(None, "--source", help="Override source tree."),
    reference: Path | None = typer.Option(None, "--reference", help="Override the reference model."),
    base_ref: str | None = typer.Option(None, "--base-ref", help="Git ref to use as baseline."),
    repo: Path = typer.Option(Path("."), "--repo", help="Git repo root (only used with --base-ref)."),
    include_waived: bool = typer.Option(
        False, "--all", help="Include already-accepted issues (mark them [REMOVE] to withdraw)."
    ),
    format: str = typer.Option("text", "--format", help="text | json"),
) -> None:
    """Write every current issue as one markable line per issue.

    Mark the ones you accept with `[ALLOW]` (optionally `[ALLOW: reason]`) and
    feed the file back through `cdec exceptions patch`.
    """
    if format not in ("text", "json"):
        raise typer.BadParameter(f"unknown format: {format}")
    collected = _collect_issues_cli(
        config_dir, source=source, reference=reference, base_ref=base_ref, repo=repo
    )
    if format == "json":
        import json as _json

        payload = _json.dumps(
            {
                "issues": [_issue_to_json(i) for i in collected.issues
                           if include_waived or not i.waived],
                "skipped": [{"rule": r, "reason": reason} for r, reason in collected.skipped],
            },
            indent=2,
            sort_keys=True,
        )
        _write_or_echo(payload + "\n", out)
        return

    from code_constraints.waivers import render_review

    text = render_review(collected.issues, include_waived=include_waived)
    for rule_id, reason in collected.skipped:
        text += f"# skipped: {rule_id}: {reason}\n"
    _write_or_echo(text, out)


@exceptions_app.command("patch")
def exceptions_patch(
    file: Path = typer.Option(
        ..., "--file", "-f",
        help="Reviewed report. Use '-' to read from stdin.",
    ),
    config_dir: Path = _CONFIG_OPTION,
    reason: str = typer.Option(
        "", "--reason", help="Reason applied to lines that don't carry [ALLOW: …]."
    ),
    source: Path | None = typer.Option(None, "--source", help="Override source tree."),
    reference: Path | None = typer.Option(None, "--reference", help="Override the reference model."),
    base_ref: str | None = typer.Option(None, "--base-ref", help="Git ref to use as baseline."),
    repo: Path = typer.Option(Path("."), "--repo", help="Git repo root (only used with --base-ref)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would change; write nothing."),
    ignore_unknown: bool = typer.Option(
        False, "--ignore-unknown",
        help="Don't fail on keys that match no current issue (e.g. a stale report).",
    ),
) -> None:
    """Apply the `[ALLOW]` / `[REMOVE]` marks in a reviewed report.

    Any text file works — the output of `cdec exceptions review`, of
    `cdec check --log-out`, or a hand-written list — because the parser only
    looks for a marker and an issue key on the same line.
    """
    text = _read_review_text(file)

    from code_constraints.waivers import apply_decisions, parse_review, save_waivers

    decisions = parse_review(text)
    if decisions.empty and not decisions.problems:
        typer.echo(
            "no [ALLOW] or [REMOVE] marks found — nothing to apply.\n"
            "Mark a line by adding [ALLOW] anywhere on it."
        )
        return

    collected = _collect_issues_cli(
        config_dir, source=source, reference=reference, base_ref=base_ref, repo=repo
    )
    result = apply_decisions(
        collected.store, collected, decisions, default_reason=reason
    )
    _report_apply(result, collected.ledger_path, dry_run=dry_run)
    if result.changed and not dry_run:
        save_waivers(config_dir, collected.store)
    _exit_on_apply_failure(result, ignore_unknown=ignore_unknown)


@exceptions_app.command("allow")
def exceptions_allow(
    keys: list[str] = typer.Argument(..., help="Issue keys, e.g. V-1A2B3C4D."),
    config_dir: Path = _CONFIG_OPTION,
    reason: str = typer.Option("", "--reason", help="Why this issue is acceptable."),
    source: Path | None = typer.Option(None, "--source", help="Override source tree."),
    reference: Path | None = typer.Option(None, "--reference", help="Override the reference model."),
    base_ref: str | None = typer.Option(None, "--base-ref", help="Git ref to use as baseline."),
    repo: Path = typer.Option(Path("."), "--repo", help="Git repo root (only used with --base-ref)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would change; write nothing."),
) -> None:
    """Accept issues by key — the path an agent or a one-liner takes.

    The keys must name issues that are reported right now; a key that matches
    nothing is an error, not a silent no-op, because it almost always means the
    report being quoted is stale.
    """
    from code_constraints.waivers import allow_keys, save_waivers

    collected = _collect_issues_cli(
        config_dir, source=source, reference=reference, base_ref=base_ref, repo=repo
    )
    result = allow_keys(collected.store, collected, keys, reason=reason)
    _report_apply(result, collected.ledger_path, dry_run=dry_run)
    if result.changed and not dry_run:
        save_waivers(config_dir, collected.store)
    _exit_on_apply_failure(result)


@exceptions_app.command("remove")
def exceptions_remove(
    keys: list[str] = typer.Argument(..., help="Issue keys to stop allowing."),
    config_dir: Path = _CONFIG_OPTION,
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would change; write nothing."),
) -> None:
    """Withdraw exceptions by key, so the issue blocks again.

    Needs no source parse: the ledger alone identifies what to drop, which
    means an exception can always be withdrawn even if the code no longer parses.
    """
    from code_constraints.waivers import remove_keys, save_waivers

    store = _load_waivers_cli(config_dir)
    result = remove_keys(store, keys)
    _report_apply(result, _ledger_path(config_dir), dry_run=dry_run)
    if result.changed and not dry_run:
        save_waivers(config_dir, store)
    if result.malformed or result.not_waived:
        raise typer.Exit(code=1)


@exceptions_app.command("list")
def exceptions_list(
    config_dir: Path = _CONFIG_OPTION,
    engine: str | None = typer.Option(
        None, "--engine", help="Only show one engine's exceptions: check | enforce | reference."
    ),
    format: str = typer.Option("human", "--format", help="human | json"),
) -> None:
    """Show what is currently accepted, and why."""
    if format not in ("human", "json"):
        raise typer.BadParameter(f"unknown format: {format}")
    ledger = _ledger_path(config_dir)
    store = _load_waivers_cli(config_dir)
    waivers = [w for w in store.waivers if engine is None or w.engine == engine]

    if format == "json":
        import json as _json

        typer.echo(
            _json.dumps(
                [
                    {
                        "key": w.key,
                        "engine": w.engine,
                        "rule": w.rule,
                        "qualifiedName": w.qualified_name,
                        "detail": w.detail,
                        "reason": w.reason,
                        "added": w.added,
                        "addedBy": w.added_by,
                    }
                    for w in waivers
                ],
                indent=2,
                sort_keys=True,
            )
        )
        return

    if not waivers:
        typer.echo(f"no exceptions recorded in {ledger}.")
        return
    typer.echo(f"{len(waivers)} exception(s) in {ledger}:")
    for w in sorted(waivers, key=lambda w: (w.engine, w.rule, w.qualified_name, w.detail)):
        detail = f" {w.detail}" if w.detail else ""
        typer.echo(f"  - [{w.key}] [{w.engine}/{w.rule}] {w.qualified_name}{detail}")
        meta = ", ".join(
            part for part in (
                f"reason: {w.reason}" if w.reason else "",
                f"added: {w.added}" if w.added else "",
                f"by: {w.added_by}" if w.added_by else "",
            ) if part
        )
        if meta:
            typer.echo(f"      {meta}")


@exceptions_app.command("prune")
def exceptions_prune(
    config_dir: Path = _CONFIG_OPTION,
    source: Path | None = typer.Option(None, "--source", help="Override source tree."),
    reference: Path | None = typer.Option(None, "--reference", help="Override the reference model."),
    base_ref: str | None = typer.Option(None, "--base-ref", help="Git ref to use as baseline."),
    repo: Path = typer.Option(Path("."), "--repo", help="Git repo root (only used with --base-ref)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would change; write nothing."),
) -> None:
    """Drop exceptions for issues that no longer occur.

    An exception outlives the code it was granted for, and a stale one silently
    pre-approves a future violation of the same rule on the same element. This
    only prunes engines that actually ran, so a skipped rule never looks like a
    clean one.
    """
    from code_constraints.waivers import prune as prune_waivers
    from code_constraints.waivers import save_waivers

    collected = _collect_issues_cli(
        config_dir, source=source, reference=reference, base_ref=base_ref, repo=repo
    )
    stale = prune_waivers(collected.store, collected)
    if not stale:
        typer.echo("no stale exceptions.")
        return
    verb = "would drop" if dry_run else "dropped"
    typer.echo(f"{verb} {len(stale)} stale exception(s):")
    for w in stale:
        detail = f" {w.detail}" if w.detail else ""
        typer.echo(f"  - [{w.key}] [{w.engine}/{w.rule}] {w.qualified_name}{detail}")
    if not dry_run:
        save_waivers(config_dir, collected.store)
        typer.echo(f"wrote {collected.ledger_path}")


ui_app = typer.Typer(
    invoke_without_command=True,
    help="Run the local web viewer (FastAPI + Svelte SPA) and open it in the browser.",
)
app.add_typer(ui_app, name="ui")
# `serve` was the first name of this command. It stays as a hidden alias so an
# existing script or agent instruction still starts the viewer.
app.add_typer(ui_app, name="serve", hidden=True)


@ui_app.callback()
def _ui_default(
    ctx: typer.Context,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Start the viewer and do not open the browser."
    ),
    until_sent: bool = typer.Option(
        False, "--until-sent",
        help="Stop when the user sends the answers of a review to the agent. The viewer that "
             "`cdec show` starts does this.",
    ),
) -> None:
    """Start the web viewer and open it. `cdec ui parse` parses the CWD and opens it."""
    # A subcommand (e.g. `parse`) was given — let it handle everything.
    if ctx.invoked_subcommand is not None:
        return
    url = _viewer_url(host, port)
    typer.echo(f"viewer at {url}")
    _run_server(host, port, open_url=None if no_browser else url, until_sent=until_sent)


@ui_app.command("parse")
def ui_parse(
    ctx: typer.Context,
    path: Path = typer.Argument(
        Path("."),
        exists=True,
        file_okay=False,
        dir_okay=True,
        help="Source tree to parse (defaults to the current directory).",
    ),
    lang: str | None = typer.Option(
        None,
        "--lang",
        help="python | csharp | typescript | svelte | odin | lua | julia. Auto-detected if omitted.",
    ),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port", help="Pass after `parse`, e.g. `ui parse --port 9000`."),
) -> None:
    """Start the viewer and open straight to the class diagram of a codebase.

    Shortcut for the parse-then-view flow: resolves the language (auto-detect
    when `--lang` is omitted, based on the file mix — any `.svelte` file wins,
    otherwise the most common of .py/.cs/.ts), then launches the server and
    opens the browser deep-linked to the rendered UML class diagram.
    """
    root = path.resolve()
    chosen = lang or detect_language(root)
    if chosen is None:
        raise typer.BadParameter(
            f"could not auto-detect a language under {root}; pass --lang explicitly"
        )
    if chosen not in SUPPORTED_LANGUAGES:
        raise typer.BadParameter(f"unsupported language: {chosen}")

    url = f"{_viewer_url(host, port)}?path={quote(str(root))}&lang={chosen}"
    if name := ctx.meta.get(_CODEBASE):
        url += f"&codebase={quote(name)}"
    typer.echo(f"serving {root} as {chosen}; opening the class diagram at {url}")
    _run_server(host, port, open_url=url)


@app.command()
def propose(
    model: Path = typer.Argument(
        ..., exists=True, dir_okay=False,
        help="Proposed target architecture (.json or .xmi), e.g. authored by an agent.",
    ),
    source: Path | None = typer.Option(
        None, "--source", exists=True, file_okay=False, dir_okay=True,
        help="Source tree the proposal is for (falls back to .cdec/config.yaml).",
    ),
    lang: str | None = typer.Option(
        None, "--lang", help="python | csharp | typescript | svelte | odin | lua | julia (auto-detected if omitted)."
    ),
    config_dir: Path = _CONFIG_OPTION,
    against: str = typer.Option(
        "source", "--against",
        help=(
            "Baseline for the diff: source (current code) | "
            "reference (.cdec/reference.xmi) | none."
        ),
    ),
    focus: str = typer.Option(
        "", "--focus",
        help="Comma-separated qualified class names; the viewer pre-filters to these.",
    ),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    no_browser: bool = typer.Option(
        False, "--no-browser",
        help="Don't open a browser tab and don't start a viewer. The proposal waits "
             "in .cdec/proposals/ for the next `cdec ui`.",
    ),
) -> None:
    """Put a proposed architecture up for review, diffed against a baseline.

    The review loop this enables: an agent writes/edits a model file (JSON is
    easiest), runs `cdec propose model.json --focus Billing,Invoice`, and the
    browser shows the proposal as a diff (green = still to build, red = to be
    removed). Re-running `propose` after editing the model refreshes any open
    viewer tab in place — no new tabs, no manual reload. Once agreed, lock it
    with `cdec reference set model.json`.

    The model is also saved in `.cdec/proposals/`. The project in `cdec ui`
    then shows that a proposal waits, also when no viewer runs at this moment.

    If a `cdec ui` instance is already running on the port it is reused. If
    none runs, a server is started (blocking) with the proposal pre-loaded;
    with `--no-browser` the command returns instead.
    """
    if against not in ("source", "reference", "none"):
        raise typer.BadParameter("--against must be source|reference|none")

    source_path, chosen_lang, ref_path = _resolve_reference_inputs(
        source, lang, None, config_dir, step="proposals"
    )
    if against == "reference" and not ref_path.is_file():
        typer.echo(f"reference XMI not found: {ref_path}", err=True)
        raise typer.Exit(code=2)
    proposal_proj = _load_model_cli(model)
    focus_q = quote(focus) if focus else ""
    focus_list = [f.strip() for f in focus.split(",") if f.strip()]

    from code_constraints import proposals
    from code_constraints.core.editor_io import project_to_json

    saved = proposals.save(
        proposals.home(config_dir, source_path.root), model, proposal_proj,
        against=against, focus=focus_list,
    )
    typer.echo(
        f"accepted already, so it waits for no review: {saved.path}" if saved.reviewed
        else f"saved for review: {saved.path}"
    )

    base_url = f"http://{host}:{port}"
    opened = _opened_as(config_dir, source, source_path, chosen_lang)

    # --- fast path: a server is already running; push over HTTP and let any
    # open viewer tab hot-swap via its proposal polling.
    from code_constraints.web import client

    if client.server_alive(base_url):
        payload = project_to_json(proposal_proj)
        try:
            proj_info = client.http_json(
                "POST", f"{base_url}/api/projects",
                opened.model_dump(),
            )
            push_url = (
                f"{base_url}/api/projects/{proj_info['id']}/proposal"
                f"?against={against}&focus={focus_q}"
            )
            result = client.http_json("POST", push_url, payload)
        except Exception as exc:
            typer.echo(f"pushing proposal to running server failed: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        view_url = (
            f"{base_url}/?xmi={result['id']}&project={result['project_id']}"
            f"&path={quote(f'proposal: {model}')}&lang={chosen_lang}&proposal=1"
            + (f"&focus={focus_q}" if focus_q else "")
        )
        typer.echo(
            f"pushed proposal #{result['seq']} for {source_path} (baseline: {against})"
        )
        if result["seq"] > 1:
            typer.echo("an open viewer tab will refresh automatically; URL:")
        typer.echo(view_url)
        if result["seq"] == 1 and not no_browser:
            import webbrowser

            webbrowser.open(view_url)
        if not saved.reviewed:
            typer.echo(f"when agreed, lock it with: cdec reference set {model}")
        return

    if no_browser:
        typer.echo("no viewer runs. Run `cdec ui` and open the project to review the proposal.")
        return

    # --- no server yet: compute the diff in-process, pre-register it, and
    # start the server with the browser deep-linked to the proposal.
    import uuid

    from code_constraints.core.provenance import as_design, stamp_snapshot

    if against == "source":
        baseline = stamp_snapshot(_parse_project(source_path, chosen_lang))
    elif against == "reference":
        baseline = _load_model_cli(ref_path)
    else:
        baseline = None
    # A proposal is a design. The server does the same for the fast path.
    proposal_proj.info = as_design(
        proposal_proj.info, base=baseline.info if baseline is not None else None
    )

    if baseline is not None:
        try:
            annotated = diff_projects(baseline, proposal_proj)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
    else:
        annotated = proposal_proj

    from code_constraints.web.app import XmiInfo, _project_cache, _registry, register_project

    project_id = register_project(opened).id
    xmi_id = uuid.uuid4().hex[:12]
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    _registry.register_xmi(XmiInfo(id=xmi_id, project_id=project_id))
    _registry.record_proposal(project_id, xmi_id, focus_list)

    view_url = (
        f"{base_url}/?xmi={xmi_id}&project={project_id}"
        f"&path={quote(f'proposal: {model}')}&lang={chosen_lang}&proposal=1"
        + (f"&focus={focus_q}" if focus_q else "")
    )
    typer.echo(f"proposal loaded (baseline: {against}); serving at {view_url}")
    typer.echo(f"iterate with: cdec propose {model}   (refreshes the open tab)")
    if not saved.reviewed:
        typer.echo(f"when agreed, lock it with: cdec reference set {model}")
    _run_server(host, port, open_url=None if no_browser else view_url)


@app.command()
def show(
    file: Path = typer.Argument(
        ..., exists=True, dir_okay=False, allow_dash=True,
        help="The review as YAML or JSON: `title` and `steps`. `-` reads stdin.",
    ),
    step: int = typer.Option(0, "--step", help="Move the user to this step (from 1)."),
    config_dir: Path = _CONFIG_OPTION,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    no_browser: bool = typer.Option(False, "--no-browser", help="Print the URL, open no tab."),
) -> None:
    """Open the browser on a walkthrough: a story with code and diagrams.

    An agent uses this to explain a design to the user. Each step has paragraphs
    and extracts of the code, in order, and a diagram next to them. The user goes
    on with Next, and can comment:

    \b
        title: Split billing
        steps:
          - diagram: class
            model: proposal:target.json
            focus:
              - billing.Invoice
              - billing.TaxPolicy
            highlight:
              - billing.TaxPolicy
            note:
              - "`Invoice.settle` knows the tax rate today:"
              - symbol: billing.Invoice.settle
                mark:
                  - amount * 1.21
              - "The rate changes by region, so `TaxPolicy` gets it."
          - highlight:
              - Invoice -> TaxPolicy
            note: "`TaxPolicy` does not know `Invoice`."
          - diagram: sequence
            model: proposal:target.json
            target: Checkout
          - diagram: spine
            target: billing.Invoice.settle

    `class`, `package`, `activity` and `sequence` show a model: code, reference,
    proposal:NAME, snapshot:ID or git:REF, and `against` names the older one.
    `spine`, `components` and `architecture` show what the code does. A step with
    no `diagram` stays on the diagram of the step before it.

    `components` is also the map of a design: `focus` names the boxes, and a
    package is one box. With `model: proposal:NAME`, or `lines: structure`, its
    lines are who holds, uses and inherits from whom.

    `highlight` takes the names on the diagram, CLASS.MEMBER, or "A -> B" for a
    line. `focus` shows only these classes, or only CLASS.MEMBER of a class: start
    small, and add names from step to step.

    `note` is a text, or a list of texts and extracts of the source: a `symbol`,
    or a `file` with `lines`. `mark` is the text to mark, and "text -> X" puts one
    number on it and on the extract X. `text` is planned code that does not exist
    yet. `diagram: code` has no diagram. A name in backticks has the same colour
    in the text, on the diagram and in the code.

    `see` names earlier decisions: the id of a saved walkthrough, ID#3 for its
    step 3, or history:ID. `replaces`, next to `title`, names the walkthrough
    whose decision this one changes. `cdec walkthrough save` keeps the result.

    A tab that is open goes to the review in place. The command starts a viewer in
    the background when none runs, so it always returns. A second `cdec show` with
    the same title refreshes the review and keeps the comments. On the last page the
    user approves or dismisses the proposal that the steps show. Read the comments
    and that decision with `cdec comments`. That viewer stops when the user sends the answers.
    """
    from code_constraints.web import client

    try:
        document = yaml.safe_load(
            sys.stdin.read() if str(file) == "-" else file.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise typer.BadParameter(f"cannot read {file}: {exc}") from exc
    if not isinstance(document, dict):
        raise typer.BadParameter("the review is a mapping with `title` and `steps`")
    if step:
        document["step"] = step
    document["browser"] = not no_browser
    try:
        registration = _viewer_project(config_dir)
        client.ensure_viewer(host, port, Path.cwd())
        result = client.show(f"http://{host}:{port}", registration, document)
    except RuntimeError as exc:
        typer.echo(f"nothing was shown: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    for warning in result["warnings"]:
        typer.echo(f"warning: {warning}", err=True)
    where = (
        "the open tab shows it" if result["tab_updated"]
        else "opened a browser tab" if result["tab_opened"] else "open the URL to see it"
    )
    typer.echo(f"showing {result['title']!r} ({result['steps']} steps): {where}")
    typer.echo(result["url"])
    _print_comments([c for c in result["comments"] if c["new"]])


@app.command()
def comments(
    wait: int = typer.Option(
        0, "--wait", min=0, metavar="SECONDS",
        help="Wait until the user sends the answers in the browser, at most this long.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
    config_dir: Path = _CONFIG_OPTION,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
) -> None:
    """Read the comments that the user wrote on the diagrams of `cdec show`."""
    from code_constraints.web import client

    try:
        registration = _viewer_project(config_dir)
        result = client.comments(f"http://{host}:{port}", registration, wait, Path.cwd())
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if as_json:
        import json

        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
        return
    if result.get("timed_out"):
        typer.echo("the user is not done yet")
        return
    if not result["comments"]:
        typer.echo("no comments")
    _print_comments(result["comments"])
    if result["sent"]:
        typer.echo("the user sent the answers")
    _print_decisions(result.get("decisions") or {})


walkthrough_app = typer.Typer(
    no_args_is_help=True,
    help=(
        "Keep the walkthroughs of `cdec show` in `.cdec/walkthroughs/`, and open "
        "them again. Each one keeps its text, its code and its diagrams, and names a commit."
    ),
)
app.add_typer(walkthrough_app, name="walkthrough")


@walkthrough_app.command("list")
def walkthrough_list(
    text: list[str] = typer.Argument(
        None, help="Only the ones with these words: a class, a file, a part of the text."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """List the saved walkthroughs, newest first. Read a file for its reasons."""
    from code_constraints import walkthroughs

    every = walkthroughs.listing(config_dir)
    later = {w.replaces: w.id for w in reversed(every) if w.replaces}
    found = walkthroughs.listing(config_dir, " ".join(text or []))
    if as_json:
        import json

        typer.echo(json.dumps([{
            "id": w.id, "title": w.title, "created": w.created, "author": w.author,
            "commit": w.commit, "replaces": w.replaces, "replaced_by": later.get(w.id, ""),
            "file": str(walkthroughs.path_of(config_dir, w.id)),
        } for w in found], indent=2, ensure_ascii=False))
        return
    for w in found:
        note = f" (replaced by {later[w.id]})" if w.id in later else ""
        typer.echo(f"{w.id}  {w.title}{note}")
        typer.echo(f"    {w.author or 'unknown'}, commit {w.commit[:10]}, {len(w.steps)} steps: "
                   f"{walkthroughs.path_of(config_dir, w.id)}")
    if not found:
        typer.echo("no saved walkthrough" + (" has these words" if text and every else ""))


@walkthrough_app.command("save")
def walkthrough_save(
    config_dir: Path = _CONFIG_OPTION,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
) -> None:
    """Save the walkthrough that the viewer shows, with the answers of the user.

    It writes the text and the code as the user saw them, and the commit that git
    is on. A diagram is not copied: each step names a full model, the snapshot of
    the code or the plan, and what to show of it. A model with no snapshot gets
    one on the Timeline. A later change of the code does not change the document.
    """
    from code_constraints.web import client

    try:
        registration = _viewer_project(config_dir)
        started = client.ensure_viewer(host, port, Path.cwd())
        result = client.save(f"http://{host}:{port}", registration, started)
    except RuntimeError as exc:
        typer.echo(f"nothing was saved: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"saved {result['id']} on commit {result['commit'][:10]}")
    if result["differs"]:
        typer.echo(
            f"note: that commit has another version of {', '.join(result['differs'])}. "
            "To name the commit that has this code, commit the code and save again."
        )
    typer.echo("commit these files:")
    for file in result["files"]:
        typer.echo(f"  {file}")


@walkthrough_app.command("open")
def walkthrough_open(
    name: str = typer.Argument(..., help="The id, or its part after the time."),
    step: int = typer.Option(1, "--step", min=1, help="The step to start at."),
    config_dir: Path = _CONFIG_OPTION,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    no_browser: bool = typer.Option(False, "--no-browser", help="Print the URL, open no tab."),
) -> None:
    """Open a saved walkthrough in the browser, as it was when it was saved."""
    from code_constraints.web import client

    try:
        registration = _viewer_project(config_dir)
        client.ensure_viewer(host, port, Path.cwd())
        result = client.open_saved(f"http://{host}:{port}", registration, name, step, not no_browser)
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"showing {result['title']!r}, saved on commit {result['commit'][:10]}")
    typer.echo(result["url"])


def _print_comments(found: list[dict[str, Any]]) -> None:
    for c in found:
        about = f" ({', '.join(c['about'])})" if c["about"] else ""
        typer.echo(f"{'NEW ' if c['new'] else ''}[{c['step_title']}]{about} {c['text']}")


def _print_decisions(decisions: dict[str, str]) -> None:
    """What the user decided on the plans of the walkthrough, and what that did already."""
    for ref, decision in decisions.items():
        plan = ref.partition(":")[2]
        if decision == "accepted":
            typer.echo(f"APPROVED {plan}: it is the goal now. Do not run `cdec reference set` or `cdec plan accept`")
        else:
            typer.echo(f"DISMISSED {plan}: the user does not want this plan")


def _viewer_project(config_dir: Path) -> dict[str, Any]:
    source_path, lang, _ref = _resolve_reference_inputs(None, None, None, config_dir)
    registration: dict[str, Any] = _opened_as(config_dir, None, source_path, lang).model_dump()
    return registration


reference_app = typer.Typer(
    help=(
        "Work with the architecture reference model. Testing the code against "
        "it is the `reference-architecture` rule type, run by `cdec check`; "
        "these commands author and visualise it."
    )
)
app.add_typer(reference_app, name="reference")


@reference_app.command("set")
def reference_set(
    model: Path = typer.Argument(
        ..., exists=True, dir_okay=False,
        help="Model file to promote (.json or .xmi) — e.g. an agreed proposal.",
    ),
    reference: Path | None = typer.Option(
        None, "--reference", help="Destination reference file (default: .cdec/reference.xmi)."
    ),
    config_dir: Path = _CONFIG_OPTION,
    title: str = typer.Option(
        "", "--title", help="Name of this goal in the project history (default: the file name)."
    ),
    message: str = typer.Option(
        "", "--message", "-m", help="Why the team chose this target. The history records it."
    ),
) -> None:
    """Lock an authored model in as the target architecture.

    Takes a hand-written / agent-written model file (JSON or XMI) and writes it
    to the project's reference model, so a `reference-architecture` rule starts
    constraining development against it immediately. This is the "accept the
    proposal" step of the propose -> review -> lock workflow.

    The file becomes a design (`cdec info`). A design keeps its id and its
    starting point. A snapshot, or a file with no info, becomes a new design
    that starts from that snapshot, or from the code of today. `--title` and
    `-m` are the title and the rationale of the design, too.

    The other way to produce a reference is to snapshot the code as it stands:
    `cdec check --automatic-exceptions reference`. The distinction is the point.
    `set` declares what the code *should become*; the snapshot records what it
    *is*.
    """
    from code_constraints.core.provenance import declare_goal, summary

    proj = _load_model_cli(model)
    try:
        cfg = load_project_config(config_dir)
    except ConfigError:
        cfg = None
    ref_path = reference or (cfg.reference_path if cfg else config_dir / REFERENCE_FILENAME)
    proj.info = declare_goal(proj.info, cfg.source_for("proposals") if cfg else None, title, message)
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    _save_model_cli(proj, ref_path)
    n_classes = sum(1 for _ in proj.iter_classes())
    typer.echo(f"locked {model} as target architecture -> {ref_path} ({n_classes} classes)")
    typer.echo(f"  {summary(proj.info)}")
    if (config_dir / RULES_FILENAME).is_file():
        goal_title = proj.info.title or f"Goal: {model.stem}"
        _record_history(config_dir, "goal", goal_title, ref_path, message or proj.info.rationale)
    from code_constraints import proposals

    if proposals.settle(config_dir, model) is not None:
        typer.echo("the proposal of this file is reviewed: it waits no more")


@reference_app.command("show")
def reference_show(
    source: Path | None = typer.Argument(
        None,
        exists=True,
        file_okay=False,
        dir_okay=True,
        help="Source tree to compare (falls back to the `source` in rules.yaml).",
    ),
    reference: Path | None = typer.Option(
        None, "--reference", help="Reference model (default: .cdec/reference.xmi)."
    ),
    lang: str | None = typer.Option(
        None, "--lang", help="python | csharp | typescript | svelte | odin | lua | julia (auto-detected if omitted)."
    ),
    config_dir: Path = _CONFIG_OPTION,
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
) -> None:
    """Open the web viewer on a diff of the current code against the reference.

    A goal is the new side: green is what the code must still build. A snapshot
    is the old side: green is what the code gained since the snapshot.
    """
    import uuid

    from code_constraints import journal

    source_path, chosen_lang, ref_path = _resolve_reference_inputs(
        source, lang, reference, config_dir
    )
    if not ref_path.is_file():
        typer.echo(
            f"reference model not found: {ref_path}\n"
            f"Snapshot the current architecture with "
            f"`cdec check --automatic-exceptions reference`, or promote an authored "
            f"model with `cdec reference set <model>`.",
            err=True,
        )
        raise typer.Exit(code=2)

    reference_proj = _load_model_cli(ref_path)
    current = _parse_project(source_path, chosen_lang)
    target = journal.reference_is_target(config_dir, ref_path)
    old, new = (current, reference_proj) if target else (reference_proj, current)
    try:
        annotated = diff_projects(old, new)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc

    # Pre-register the annotated diff in the in-process web registry (uvicorn
    # imports `code_constraints.web.app` in this same process, so the module-level registry
    # is shared). The `u`-prefixed project id marks it synthetic in the UI.
    from code_constraints.web.app import ProjectInfo, XmiInfo, _project_cache, _registry

    project_id = "u" + uuid.uuid4().hex[:11]
    xmi_id = uuid.uuid4().hex[:12]
    label = f"reference diff: {source_path} -> {ref_path.name}"
    write_project(annotated, _project_cache(project_id) / f"{xmi_id}.xmi")
    # Register the *real* source directory as the project path so the views /
    # git / layer endpoints (which resolve `.cdec/` via `_cdec_dir(info)`)
    # work. The human-readable `label` is only for display and rides the URL.
    opened = _opened_as(config_dir, source, source_path, chosen_lang)
    _registry.register(ProjectInfo(id=project_id, **opened.model_dump()))
    _registry.register_xmi(XmiInfo(id=xmi_id, project_id=project_id))

    url = (
        f"http://{host}:{port}/?xmi={xmi_id}&project={project_id}"
        f"&path={quote(label)}&lang={chosen_lang}"
    )
    typer.echo(f"comparing {source_path} (current) against target {ref_path}; opening {url}")
    _run_server(host, port, open_url=url, own_state=True)


@reference_app.command("test", hidden=True, context_settings=_PASSTHROUGH)
def reference_test(ctx: typer.Context) -> None:
    """Retired — see `cdec check` and the `reference-architecture` rule type."""
    typer.echo(
        "`cdec reference test` is now the `reference-architecture` rule type, checked "
        "by `cdec check`.\n"
        "Add this to .cdec/rules.yaml:\n"
        "    - id: public-shape-is-frozen\n"
        "      type: reference-architecture\n"
        "      severity: error\n"
        "then run `cdec check`.",
        err=True,
    )
    raise typer.Exit(code=2)


@reference_app.command("update", hidden=True, context_settings=_PASSTHROUGH)
def reference_update(ctx: typer.Context) -> None:
    """Retired — see `cdec check --automatic-exceptions reference`."""
    typer.echo(
        "`cdec reference update` is now "
        "`cdec check --automatic-exceptions reference`, which re-snapshots "
        ".cdec/reference.xmi from the current source.",
        err=True,
    )
    raise typer.Exit(code=2)


# ---------------------------------------------------------------------------
# `cdec hcm` — the agent configuration that ships with the package.
#
# The skills, subagent, command and context section that teach a coding agent
# the architecture-first workflow live in an hcm bundle inside the package.
# These two commands hand that bundle to hcm; installing it into a harness is
# then hcm's job (`hcm install code-constraints -t <harness>`).
# ---------------------------------------------------------------------------

history_app = typer.Typer(
    help=(
        "The recorded journey of the architecture: where it started, each goal "
        "the team set, and each checkpoint of the code. Stored in `.cdec/history/`; "
        "`cdec ui` plays it."
    ),
    invoke_without_command=True,
)
app.add_typer(history_app, name="history")


@history_app.callback()
def history_list(
    ctx: typer.Context,
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """List the entries, oldest first."""
    if ctx.invoked_subcommand is not None:
        return
    from code_constraints import journal

    found = journal.entries(config_dir)
    if not found:
        typer.echo(f"no history in {journal.history_dir(config_dir)}. `cdec init` starts one.")
        return
    for entry in found:
        stats = entry.stats
        typer.echo(
            f"{entry.created[:10]}  {entry.kind:<10}  {entry.title}"
            f"  ({stats.get('classes', 0)} classes, {len(entry.rules)} rules, "
            f"{stats.get('exceptions', 0)} exceptions)"
        )
        if entry.distance:
            typer.echo(f"            to the goal: {_distance_text(entry.distance)}")
        for note_line in entry.note.splitlines():
            typer.echo(f"            {note_line}")


def _distance_text(d: dict[str, int]) -> str:
    return (
        f"{d.get('to_build', 0)} to build, {d.get('to_change', 0)} to change, "
        f"{d.get('unplanned', 0)} unplanned"
    )


@history_app.command("add")
def history_add(
    title: str = typer.Argument(..., help="A short name for this checkpoint."),
    message: str = typer.Option("", "--message", "-m", help="What changed, and why."),
    config_dir: Path = _CONFIG_OPTION,
    source: Path | None = typer.Option(
        None, "--source", help="Override the source tree from rules.yaml."
    ),
) -> None:
    """Record a checkpoint: the model of the code as it is now.

    A checkpoint does not change the reference model or any rule. While a goal
    is open, the checkpoint also records how far the code is from it.
    """
    from code_constraints import journal

    cfg = _load_config_cli(config_dir)
    project = _parse_project(
        cfg.source_for("snapshots", source), cfg.language
    )
    entry = journal.record(config_dir, "checkpoint", title, project, note=message)
    if entry is None:
        typer.echo("the history is off (`history: false` in rules.yaml); nothing recorded.")
        return
    typer.echo(f"history: recorded checkpoint {entry.id}")
    if entry.distance:
        typer.echo(f"to the goal: {_distance_text(entry.distance)}")


# ---------------------------------------------------------------------------
# The Timeline: `cdec snapshot`, `cdec timeline`, `cdec plan`, `cdec agent-hook`.
# Every edit is one call of `code_constraints.timeline`, like the Timeline page
# of the web app.
# ---------------------------------------------------------------------------



_T = TypeVar("_T")


def _timeline_cli(fn: Callable[[], _T]) -> _T:
    """Run an edit of `timeline.py`. An error is a message and exit code 2."""
    from code_constraints import timeline
    from code_constraints.lint.pipeline import PipelineError

    try:
        return fn()
    except KeyError as exc:
        typer.echo(str(exc.args[0]), err=True)
    except (timeline.Refused, ValueError, PipelineError) as exc:
        typer.echo(str(exc), err=True)
    raise typer.Exit(code=2)


def _goal_source(config_dir: Path) -> Source | None:
    """The folder that a goal starts from: `scopes.proposals`, then `source`."""
    try:
        return load_project_config(config_dir).source_for("proposals")
    except ConfigError:
        return None


def _parse_snapshot_source(
    source: Path | None, lang: str | None, config_dir: Path
) -> Project:
    source_path, chosen_lang, _ref = _resolve_reference_inputs(
        source, lang, None, config_dir, step="snapshots"
    )
    return _parse_project(source_path, chosen_lang)


snapshot_app = typer.Typer(
    help=(
        "The snapshot collection in `.cdec/snapshots/`: the models of the code that "
        "you keep. The Timeline shows them on its main line. A snapshot needs no "
        "rules.yaml."
    )
)
app.add_typer(snapshot_app, name="snapshot")


@snapshot_app.command("take")
def snapshot_take(
    name: str = typer.Argument("", help="A name for the snapshot (default: branch @ commit)."),
    source: Path | None = typer.Option(None, "--source", help="Override the source tree."),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Parse the code and add its model to the collection.

    Nothing is written when the newest snapshot has the same structure. When
    the code matches the locked plan, the plan ends at this snapshot and the
    rule `locked-plan` goes.
    """
    from code_constraints import timeline

    model = _parse_snapshot_source(source, lang, config_dir)
    snap, created, converged = _timeline_cli(lambda: timeline.take_snapshot(config_dir, model, name))
    if not created:
        typer.echo(f"no change since snapshot {snap.id} ({snap.name}); nothing written")
        return
    typer.echo(f"snapshot {snap.id}: {snap.name} ({snap.classes} classes)")
    if converged:
        typer.echo(f"the code reached the locked plan {converged}: the plan ends here, the lock is off")


@snapshot_app.command("rename")
def snapshot_rename(
    snapshot: str = typer.Argument(..., help="The snapshot id (`cdec timeline`)."),
    name: str = typer.Argument(..., help="The new name."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Give a snapshot a new name."""
    from code_constraints import timeline

    _timeline_cli(lambda: timeline.rename_snapshot(config_dir, snapshot, name))
    typer.echo(f"snapshot {snapshot}: {name.strip()}")


@snapshot_app.command("delete")
def snapshot_delete(
    snapshot: str = typer.Argument(..., help="The snapshot id (`cdec timeline`)."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Delete one snapshot. A plan that starts or ends in it falls back to the line."""
    from code_constraints import timeline

    _timeline_cli(lambda: timeline.delete_snapshot(config_dir, snapshot))
    typer.echo(f"deleted snapshot {snapshot}")


@snapshot_app.command("epoch")
def snapshot_epoch(
    snapshot: str = typer.Argument("", help="The snapshot id. Omit it to start at the oldest."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Start the Timeline at one snapshot. The older snapshots stay in the collection."""
    from code_constraints import timeline

    _timeline_cli(lambda: timeline.set_epoch(config_dir, snapshot))
    typer.echo(f"the timeline starts at {snapshot or 'the oldest snapshot'}")


timeline_app = typer.Typer(
    help=(
        "The Timeline: the snapshots on one line, oldest first, and each plan from "
        "the snapshot that it starts from to the snapshot where the code reached it."
    ),
    invoke_without_command=True,
)
app.add_typer(timeline_app, name="timeline")


@timeline_app.callback()
def timeline_show(
    ctx: typer.Context,
    fmt: str = typer.Option("text", "--format", help="text | json"),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """List the snapshots, the plans, the lock and the agent hook. Writes nothing."""
    if ctx.invoked_subcommand is not None:
        return
    import json

    from code_constraints import agent_hook, timeline

    state = timeline.state(config_dir)
    if fmt == "json":
        typer.echo(json.dumps(timeline.as_json(state), indent=2))
        return
    typer.echo("snapshots (oldest first, * = epoch):" if state.snapshots else "no snapshots. `cdec snapshot take` takes one.")
    for s in state.snapshots:
        typer.echo(f" {'*' if s.epoch else ' '} {s.id}  {s.name}  ({s.classes} classes)")
    if state.new_commit:
        typer.echo(f"   git has a new commit ({state.head[:7]}). `cdec snapshot take` puts it on the line.")
    if state.new_rules:
        typer.echo("   the rules or the locks changed. `cdec snapshot take` puts the change on the line.")
    typer.echo("plans:" if state.plans else "no plans. `cdec propose MODEL` adds one.")
    for p in state.plans:
        status = "LOCKED" if p.locked else (p.decision or "waits for a review")
        ends = "".join(f"  {k}={v}" for k, v in (("base", p.base), ("merged", p.merged)) if v)
        typer.echo(f"   {p.name}  [{status}]{ends}")
    typer.echo(f"agent hook: {'on' if state.hook else 'off'} ({agent_hook.SETTINGS.as_posix()})")


@timeline_app.command("rollback")
def timeline_rollback(
    snapshot: str = typer.Argument(..., help="The snapshot to go back to."),
    reference: bool = typer.Option(
        False, "--reference", help="Also make the snapshot the reference model."
    ),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Go back to a snapshot: delete the snapshots after it.

    A plan that started or ended in a deleted snapshot falls back to the line.
    The code does not change.
    """
    from code_constraints import timeline

    gone = _timeline_cli(lambda: timeline.rollback(config_dir, snapshot, reference=reference))
    typer.echo(f"deleted {len(gone)} snapshot(s) after {snapshot}")
    if reference:
        typer.echo(f"the reference is snapshot {snapshot}")


@timeline_app.command("restart")
def timeline_restart(
    keep_plans: bool = typer.Option(False, "--keep-plans", help="Keep every plan."),
    clear_log: bool = typer.Option(
        False, "--clear-log", help="Also delete the decision log (`.cdec/history/`)."
    ),
    source: Path | None = typer.Option(None, "--source", help="Override the source tree."),
    lang: str | None = typer.Option(None, "--lang", help=_LANG_HELP),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Start the tracking again: delete every snapshot and every plan.

    The code of today becomes the first snapshot. The reference and the rules stay.
    """
    from code_constraints import timeline

    model = _parse_snapshot_source(source, lang, config_dir)
    snap = _timeline_cli(
        lambda: timeline.restart(config_dir, model, plans=not keep_plans, log=clear_log)
    )
    typer.echo(f"the timeline starts again at snapshot {snap.id}")


plan_app = typer.Typer(
    help=(
        "The plans of the Timeline: the proposals in `.cdec/proposals/`. "
        "`cdec propose MODEL` adds a plan. A locked plan is the goal, and the rule "
        "`locked-plan` makes `cdec check` fail until the code matches it."
    )
)
app.add_typer(plan_app, name="plan")


@plan_app.command("lock")
def plan_lock(
    name: str = typer.Argument(..., help="The plan (`cdec timeline` lists the names)."),
    title: str = typer.Option("", "--title", help="The name of the goal (default: the plan title)."),
    message: str = typer.Option("", "--message", "-m", help="Why the plan is locked."),
    no_hook: bool = typer.Option(
        False, "--no-hook", help="Do not put the Stop hook of the coding agent in place."
    ),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Lock a plan: the plan becomes the goal, and `cdec check` fails until the code matches it.

    The lock adds the rule `locked-plan` to rules.yaml. A waiting plan is
    accepted. A plan that was locked before is unlocked. The Stop hook in
    `.claude/settings.local.json` makes Claude Code run `cdec check` before it
    ends a turn.
    """
    from code_constraints import agent_hook, timeline

    locked = _timeline_cli(lambda: timeline.lock_plan(
        config_dir, name, title=title, note=message, hook=not no_hook,
        code=_goal_source(config_dir),
    ))
    typer.echo(f"locked {locked.name}: it is the goal, rule {timeline.LOCK_RULE_ID} is on")
    if not no_hook:
        typer.echo(f"agent hook: on ({agent_hook.SETTINGS.as_posix()})")


@plan_app.command("unlock")
def plan_unlock(
    name: str = typer.Argument(..., help="The locked plan."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Unlock a plan. The rule `locked-plan` goes; the goal and the hook stay."""
    from code_constraints import timeline

    _timeline_cli(lambda: timeline.unlock_plan(config_dir, name))
    typer.echo(f"unlocked {name}: rule {timeline.LOCK_RULE_ID} is off")


@plan_app.command("set")
def plan_set(
    name: str = typer.Argument(..., help="The plan."),
    base: str | None = typer.Option(
        None, "--base", help="The snapshot that the plan starts from. \"\" removes it."
    ),
    merged: str | None = typer.Option(
        None, "--merged", help="The snapshot where the code reached the plan. \"\" removes it."
    ),
    title: str | None = typer.Option(None, "--title", help="A new name for the plan."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Move the start or the end of a plan to a snapshot, or rename the plan."""
    from code_constraints import timeline

    item = _timeline_cli(
        lambda: timeline.edit_plan(config_dir, name, base=base, merged=merged, title=title)
    )
    typer.echo(
        f"plan {item.name}: base={item.base or '-'} merged={item.merged or '-'}"
    )


@plan_app.command("accept")
def plan_accept(
    name: str = typer.Argument(..., help="A plan that waits for a review."),
    title: str = typer.Option("", "--title", help="The name of the goal."),
    message: str = typer.Option("", "--message", "-m", help="Why the team chose this plan."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Accept a waiting plan: it becomes the goal (`cdec reference set`), with no lock."""
    from code_constraints import timeline

    item = _timeline_cli(lambda: timeline.review(
        config_dir, name, "accepted", title=title, note=message, code=_goal_source(config_dir)
    ))
    typer.echo(f"accepted {item.name}: it is the goal")


@plan_app.command("dismiss")
def plan_dismiss(
    name: str = typer.Argument(..., help="A plan that waits for a review."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Dismiss a waiting plan. The file moves to `.cdec/proposals/reviewed/`."""
    from code_constraints import timeline

    item = _timeline_cli(lambda: timeline.review(config_dir, name, "dismissed"))
    typer.echo(f"dismissed {item.name}")


@plan_app.command("delete")
def plan_delete(
    name: str = typer.Argument(..., help="The plan."),
    config_dir: Path = _CONFIG_OPTION,
) -> None:
    """Delete a plan. The lock of a locked plan goes with it; the goal stays."""
    from code_constraints import timeline

    _timeline_cli(lambda: timeline.delete_plan(config_dir, name))
    typer.echo(f"deleted plan {name}")


@app.command("agent-hook")
def agent_hook_cmd(
    state: str | None = typer.Argument(None, help="on | off. Omit it to show the state."),
    config_dir: Path = typer.Option(Path(".cdec"), "--config", help="`.cdec/` folder."),
) -> None:
    """Show, add or remove the Stop hook that runs `cdec check` before Claude Code ends a turn.

    The hook is in `.claude/settings.local.json`, next to the `.cdec/` folder.
    The project has one hook, and it checks every codebase. Do not commit that file: the command names the Python of this install.
    """
    from code_constraints import agent_hook, timeline

    if state not in (None, "on", "off"):
        raise typer.BadParameter("give on or off")
    if state is not None:
        _timeline_cli(lambda: timeline.set_hook(config_dir, state == "on"))
    on = timeline.state(config_dir).hook
    typer.echo(f"agent hook: {'on' if on else 'off'} ({(project_root(config_dir) / agent_hook.SETTINGS).as_posix()})")


hcm_app = typer.Typer(
    help=(
        "Give the bundled agent configuration (skills, subagent, command, "
        "context) to hcm, the harness config manager. `install` puts the "
        "bundle of this environment into the current project; `init` registers "
        "it for the user; `update` refreshes a registered bundle."
    )
)


@hcm_app.command("install")
def hcm_install(
    target: list[str] = typer.Option(
        [], "-t", "--target",
        help="A harness, by full id (claude-code, copilot, …). Repeat for more. "
             "Optional when the bundle is installed already.",
    ),
) -> None:
    """Install the bundle of this code-constraints into the current project.

    The project follows the bundle folder of this environment, not the hcm
    registry, so each project gets the bundle of its own code-constraints
    version. Run it with the interpreter of the project, for example
    `.venv/Scripts/python -m code_constraints.cli hcm install -t claude-code`.
    After an upgrade of code-constraints, run `hcm update` in the project.
    """
    from code_constraints.cli import hcm as bridge

    try:
        bridge.install_here(target, echo=typer.echo)
    except bridge.HcmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc


@hcm_app.command("uninstall")
def hcm_uninstall() -> None:
    """Remove the bundle from every harness of the current project."""
    from code_constraints.cli import hcm as bridge

    try:
        bridge.uninstall_here()
    except bridge.HcmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc
app.add_typer(hcm_app, name="hcm")


apm_app = typer.Typer(
    help=(
        "Deploy the bundled agent configuration (skills, subagents, commands, "
        "context) with APM, the Agent Package Manager. The files come from this "
        "installation, so they match its version."
    )
)


@apm_app.command("install")
def apm_install(
    target: list[str] = typer.Option(
        [], "-t", "--target",
        help="An APM target (claude, copilot, cursor, …). Repeat for more. "
             "They are added to the targets in apm.yml. Optional when apm.yml or "
             "the project folders name the targets.",
    ),
) -> None:
    """Install the agent files of this code-constraints into the current project.

    It runs `apm install` on the package folder in this installation, and apm.yml
    records that path. The project gets no copy of the package. Run it again after
    each upgrade of code-constraints.
    """
    from code_constraints.cli import apm as bridge

    try:
        bridge.install_here(target, echo=typer.echo)
    except bridge.ApmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc


@apm_app.command("uninstall")
def apm_uninstall() -> None:
    """Remove the agent files and the APM dependency from the current project."""
    from code_constraints.cli import apm as bridge

    try:
        bridge.uninstall_here()
    except bridge.ApmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc
app.add_typer(apm_app, name="apm")


@hcm_app.command("init")
def hcm_init(
    dev: bool = typer.Option(
        False, "--dev",
        help="Register the working copy in place, so bundle edits apply on the "
             "next `hcm update` without re-registering. For developing the bundle.",
    ),
) -> None:
    """Register the code-constraints bundle in the hcm registry.

    Safe to run again at any time: the registry entry keeps its id. Afterwards,
    install the bundle into a project with `hcm install code-constraints -t
    <harness>`.
    """
    from code_constraints.cli import hcm as bridge

    try:
        bundle_dir = bridge.register(dev=dev, echo=typer.echo)
    except bridge.HcmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc
    if dev:
        typer.echo(
            f"Development mode: hcm reads {bundle_dir} in place. After each edit, "
            f"run `hcm update {bridge.BUNDLE_NAME}` in each test project."
        )
    else:
        typer.echo(f"Next: hcm install {bridge.BUNDLE_NAME} -t <harness>")


@hcm_app.command("update", context_settings=_PASSTHROUGH)
def hcm_update(ctx: typer.Context) -> None:
    """Refresh the registered bundle, then update it in the current project.

    Run this after upgrading code-constraints. It registers the bundle this
    installation ships, then runs `hcm update code-constraints` here. Extra
    arguments go to `hcm update` — e.g. `-t claude-code`, `-s user`,
    `--no-prompt`, `--dry-run`.
    """
    from code_constraints.cli import hcm as bridge

    try:
        bridge.update(ctx.args, echo=typer.echo)
    except bridge.HcmError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=exc.code) from exc


# ---------- helpers ----------

def _load_model_cli(path: Path) -> Project:
    """`load_model` with typer-friendly error reporting."""
    try:
        return load_model(path)
    except UnsupportedModelFormat as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    except Exception as exc:
        typer.echo(f"could not read model {path}: {exc}", err=True)
        raise typer.Exit(code=2) from exc


def _save_model_cli(project: Project, path: Path) -> None:
    try:
        save_model(project, path)
    except UnsupportedModelFormat as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


# ---------- config helpers ----------

def _load_config_cli(config_dir: Path) -> ProjectConfig:
    """`load_project_config` with typer-friendly error reporting."""
    try:
        return load_project_config(config_dir)
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _split_csv(values: list[str]) -> list[str]:
    """Flatten a repeatable, comma-separated option into a list of names."""
    return [part.strip() for raw in values for part in str(raw).split(",") if part.strip()]


def _load_rules_cli(config_dir: Path, only: list[str] | None = None) -> LoadedRules:
    """`load_rules` with typer-friendly error reporting."""
    try:
        return load_rules(config_dir, only)
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _ledger_path(config_dir: Path) -> Path:
    """The file exceptions are recorded in — `.cdec/rules.yaml`."""
    from code_constraints.waivers import ledger_paths

    return ledger_paths(config_dir)[0]


# ---------- review helpers ----------

def _collect_issues_cli(
    config_dir: Path,
    *,
    source: Path | None = None,
    reference: Path | None = None,
    base_ref: str | None = None,
    repo: Path = Path("."),
) -> Collected:
    """Run every rule and return the keyed issue list, with typer-friendly
    errors. The baseline-resolution options mirror `cdec check` exactly — the
    keys only line up if both commands look at the same diff."""
    from code_constraints.lint.pipeline import PipelineError
    from code_constraints.waivers import CollectOptions, collect_issues
    from code_constraints.waivers.store import WaiverFileError

    try:
        return collect_issues(
            config_dir,
            CollectOptions(
                source=source,
                reference=reference,
                base_ref=base_ref,
                repo=repo,
            ),
        )
    except (ConfigError, PipelineError, WaiverFileError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _load_waivers_cli(config_dir: Path) -> WaiverStore:
    from code_constraints.waivers import load_waivers
    from code_constraints.waivers.store import WaiverFileError

    try:
        return load_waivers(config_dir)
    except WaiverFileError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _read_review_text(file: Path) -> str:
    if str(file) == "-":
        import sys

        return sys.stdin.read()
    if not file.is_file():
        typer.echo(f"no such file: {file}", err=True)
        raise typer.Exit(code=2)
    return file.read_text(encoding="utf-8")


def _write_or_echo(text: str, out: Path | None) -> None:
    if out is None:
        typer.echo(text, nl=False)
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    typer.echo(f"wrote {out}")


def _issue_to_json(issue: Issue) -> dict[str, object]:
    return {
        "key": issue.key,
        "engine": issue.engine,
        "rule": issue.rule,
        "ruleId": issue.rule_id,
        "qualifiedName": issue.qualified_name,
        "detail": issue.detail,
        "message": issue.message,
        "severity": issue.severity,
        "file": issue.file,
        "line": issue.line,
        "waived": issue.waived,
        "waivable": issue.waivable,
    }


def _report_apply(result: ApplyResult, ledger_path: Path, *, dry_run: bool) -> None:
    """Print what an allow/patch/remove did — or would do."""
    would = "would " if dry_run else ""
    for issue in result.allowed:
        detail = f" {issue.detail}" if issue.detail else ""
        typer.echo(f"{would}allow [{issue.key}] {issue.rule} {issue.qualified_name}{detail}")
    for waiver in result.removed:
        typer.echo(f"{would}remove [{waiver.key}] {waiver.rule} {waiver.qualified_name}")
    for issue in result.already_waived:
        typer.echo(f"already allowed: [{issue.key}] {issue.qualified_name}")
    for key in result.not_waived:
        typer.echo(f"not currently allowed, nothing to remove: {key}", err=True)
    for key in result.malformed:
        typer.echo(f"not a valid issue key: {key!r} (expected e.g. V-1A2B3C4D)", err=True)
    for key in result.unknown:
        typer.echo(
            f"unknown key {key}: no issue with that key is being reported. "
            f"Re-run `cdec check` — the report may be out of date.",
            err=True,
        )
    for _key, message in result.refused:
        typer.echo(message, err=True)
    for problem in result.problems:
        typer.echo(problem, err=True)

    if not result.changed:
        typer.echo("no changes to the exceptions list.")
    elif dry_run:
        typer.echo(f"dry run — {ledger_path} not written.")
    else:
        typer.echo(f"wrote {ledger_path}")


def _exit_on_apply_failure(result: ApplyResult, *, ignore_unknown: bool = False) -> None:
    failed = bool(result.refused or result.malformed or result.problems)
    if result.unknown and not ignore_unknown:
        failed = True
    if failed:
        raise typer.Exit(code=1)


def _resolve_reference_inputs(
    source: Path | None,
    lang: str | None,
    reference: Path | None,
    config_dir: Path,
    step: str = "check",
) -> tuple[SourceTree, str, Path]:
    """Resolve (source_path, language, reference_path) from explicit args with a
    `.cdec/` fallback. Explicit args always win; `.cdec/rules.yaml` fills the gaps
    (`step` picks the folder of `scopes:`) and `.cdec/reference.xmi` is the
    conventional reference location."""
    cfg = None
    if source is None or lang is None or reference is None:
        try:
            cfg = load_project_config(config_dir)
        except ConfigError:
            cfg = None

    if cfg is not None:
        source_path = cfg.source_for(step, source)
    elif source is not None:
        source_path = SourceTree.of(source)
    else:
        raise typer.BadParameter(
            "no source given and none found in .cdec/rules.yaml; pass a SOURCE "
            "argument or run from a scaffolded project (cdec init)."
        )

    chosen_lang = lang or (cfg.language if cfg else None) or detect_language(source_path.root)
    if chosen_lang is None:
        raise typer.BadParameter(
            f"could not determine a language for {source_path}; pass --lang explicitly."
        )
    if chosen_lang not in SUPPORTED_LANGUAGES:
        raise typer.BadParameter(f"unsupported language: {chosen_lang}")

    if reference is not None:
        ref_path = reference
    elif cfg is not None:
        ref_path = cfg.reference_path
    else:
        ref_path = config_dir / REFERENCE_FILENAME

    return source_path, chosen_lang, ref_path


def _viewer_url(host: str, port: int) -> str:
    """The URL a browser on this machine uses to reach the viewer.

    A wildcard bind address is a listen address, not a destination: a browser
    cannot open `http://0.0.0.0:8765/`.
    """
    browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    return f"http://{browser_host}:{port}/"


def _opened_as(
    config_dir: Path, override: Path | None, source: SourceTree, lang: str
) -> ProjectRegistration:
    """The project as the web app opens it, so a push reaches the open tab."""
    from code_constraints.web.app import ProjectRegistration

    if override is not None or not (config_dir / RULES_FILENAME).is_file():
        return ProjectRegistration(path=str(source), lang=lang)
    name = config_dir.name if codebases.home(config_dir) != config_dir else ""
    return ProjectRegistration(
        path=codebases.opened_path(config_dir, source), lang=lang, codebase=name
    )


def _joins_viewer(host: str, port: int, open_url: str | None, own_state: bool) -> bool:
    """True when a viewer runs on this port and shows `open_url`. An agent starts a viewer
    with no terminal, so the user often does not know that one runs."""
    import webbrowser

    from code_constraints.web import client

    base_url = f"http://{host}:{port}"
    if not client.server_alive(base_url):
        return False
    viewer = client.viewer_state(base_url)
    if not viewer["outdated"] and not own_state:
        typer.echo(f"a viewer runs already at {base_url} (process {viewer['pid']}): using it")
        if open_url is not None:
            webbrowser.open(open_url)
        return True
    why = (
        "runs an older version of code-constraints, and still draws with it"
        if viewer["outdated"]
        else "is another process, and cannot show this comparison"
    )
    if viewer["pid"]:
        stop = f"kill {viewer['pid']}" if sys.platform != "win32" else f"taskkill /F /PID {viewer['pid']}"
    else:
        stop = (
            f"kill $(lsof -ti tcp:{port} -sTCP:LISTEN)" if sys.platform != "win32"
            else f"Stop-Process -Id (Get-NetTCPConnection -LocalPort {port} -State Listen).OwningProcess"
        )
    typer.secho(
        f"the viewer at {base_url} {why}.\n"
        f"Stop it, and run this command again:\n  {stop}\n"
        "Or use another port with --port.",
        fg="red", err=True,
    )
    raise typer.Exit(code=1)


def _run_server(
    host: str, port: int, open_url: str | None = None, own_state: bool = False,
    until_sent: bool = False,
) -> None:
    """Run uvicorn (blocking). If `open_url` is set, pop the browser once the
    server has had a moment to bind. `own_state`: the page needs what this process holds.
    `until_sent`: return when the user sends the answers of a review."""
    if _joins_viewer(host, port, open_url, own_state):
        return
    import uvicorn

    from code_constraints.web import app as web_app
    from code_constraints.web import workspace
    from code_constraints.web.app import CACHE_ROOT

    if web_app._frontend_dist is None:
        typer.secho(f"warning: {web_app.NO_UI_HELP}", fg="yellow", err=True)

    # The viewer keeps its recent paths and its views here. Create the folder
    # at start, so the first thing the user opens is remembered.
    workspace.ensure_cache(CACHE_ROOT)

    if open_url is not None:
        import threading
        import webbrowser

        threading.Timer(1.5, lambda: webbrowser.open(open_url)).start()

    if until_sent:
        from code_constraints.web import lifetime

        server = uvicorn.Server(uvicorn.Config(web_app.app, host=host, port=port))
        lifetime.stop_when_over(lambda: setattr(server, "should_exit", True))
        server.run()
        return
    uvicorn.run("code_constraints.web.app:app", host=host, port=port, reload=False)


def _parse_project(path: Source, lang: str) -> Project:
    from code_constraints.lint.pipeline import PipelineError, parse_source

    try:
        return parse_source(path, lang)
    except PipelineError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _checkout_revision(repo: Repo, ref: str, dest: Path) -> Path:
    """Copy the tree at `ref` into `dest` (avoids touching the working tree)."""
    from code_constraints.lint.pipeline import checkout_revision

    return checkout_revision(repo, ref, dest)


def _resolve_baseline_and_diff(
    *,
    head_proj: Project,
    cfg_language: str,
    config_dir: Path,
    explicit_reference: Path | None,
    explicit_base_ref: str | None,
    repo_path: Path,
    default_reference: Path | None,
) -> tuple[Project, bool, Project | None]:
    """Returns (project_for_rules, has_diff, baseline_project). When no baseline
    is available, returns the head project unchanged with has_diff=False and a
    None baseline (so diff-scope rules will be skipped by the engine).

    Delegates to `lint.pipeline` so `cdec baseline` resolves the baseline the
    same way — the review keys only line up if both see the same diff."""
    from code_constraints.lint.pipeline import PipelineError, resolve_baseline

    try:
        return resolve_baseline(
            head_proj=head_proj,
            lang=cfg_language,
            config_dir=config_dir,
            explicit_reference=explicit_reference,
            explicit_base_ref=explicit_base_ref,
            repo_path=repo_path,
            default_reference=default_reference,
        )
    except PipelineError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


if __name__ == "__main__":
    from code_constraints.cli.entry import main

    main()
