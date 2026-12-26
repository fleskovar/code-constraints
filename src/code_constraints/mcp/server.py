"""The MCP tool surface over code-constraints.

Every tool calls the library in-process rather than shelling out to `cdec`, for
two reasons: results come back as structured JSON instead of human text, and the
issue keys (`V-`/`F-`/`L-`/`R-`) are derived by exactly the same code path the
CLI uses — so a key an agent reads from `cdec_check` is the same key
`cdec exceptions allow` accepts on the command line.

Path arguments are resolved against the server's project root (`--project-root`,
`$CDEC_PROJECT_ROOT`, else the process CWD), so an agent can pass repo-relative
paths without knowing where the harness launched the server.

**stdout is the MCP transport.** Nothing in this module may print — the engines
are all called as libraries (the CLI's `typer.echo` reporting is reimplemented
here as return values) and logging is pinned to stderr in `__main__`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast, get_args
from urllib.parse import quote

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from code_constraints import proposals, timeline
from code_constraints.core import codebases
from code_constraints.core.rulesdoc import RULES_FILENAME
from code_constraints.core.sources import Source, SourceTree
from code_constraints.lint.config import (
    REFERENCE_FILENAME,
    ConfigError,
    legacy_files,
    load_project_config,
    load_rules,
)
from code_constraints.web import client
from code_constraints.web.review import ReviewStep

if TYPE_CHECKING:
    # Annotation-only: the engines are imported lazily inside each tool so that
    # building the server (which every harness does at startup) stays cheap.
    from code_constraints.core.model import Project
    from code_constraints.lint.config import LoadedRules, ProjectConfig
    from code_constraints.waivers import ApplyResult, Collected, Issue

Language = Literal[
    "python", "csharp", "typescript", "svelte", "odin", "lua", "julia"
]

SERVER_INSTRUCTIONS = """\
code-constraints (`cdec`) enforces architectural and implementation constraints \
on a codebase. Everything lives in one committed file, `.cdec/rules.yaml`: the \
settings, the rules enforced, the exceptions granted, and the digests of frozen \
implementations.

`cdec_check` is the whole gate. Five kinds of finding run inside it, and each one
carries its own key prefix so you can tell them apart:

  * V- configured architectural rules — drift, dependencies, naming, shape
  * F- `tag-conformance` ............. does the code OBEY its @sealed /
                                       @immutable / @stateless / @factory /
                                       @no_instantiation tags, checked in the
                                       method bodies
  * L- `implementation-locks` ........ did an @locked body CHANGE at all
  * R- `reference-architecture` ...... any structural deviation from
                                       .cdec/reference.xmi
  * T- trait conflicts ............... the code and the `traits:` of rules.yaml
                                       declare one tag with different options;
                                       never exceptable

Typical flows:

  Gate a change      -> cdec_check. One call, one verdict.
  Triage everything  -> cdec_issues, one keyed list across every rule.
  Accept a violation -> cdec_allow(keys=["V-1A2B3C4D"], reason="why").
                        Locks are NOT acceptable this way; approve one with
                        cdec_accept(what=["locks"], force=True, target=[...]),
                        which leaves a reviewable diff on the `locks:` section
                        of rules.yaml. `target` names the approved element.
  Adopt on old code  -> cdec_accept(what=["rules"]) grandfathers today's
                        violations so only NEW ones fail.
  Agree a design     -> write a model .json, cdec_propose it (the browser shows
                        it diffed against the code), iterate, then
                        cdec_reference_set to lock it as the target.
  Show and discuss   -> cdec_show opens the browser on the diagrams that a
                        question is about: the class diagram of a proposal, its
                        sequence, the spine of a function, the components around
                        a class. Make it a walkthrough that tells the whole
                        story: what the code does today, the problem, then each
                        change, with the code between the paragraphs and the
                        exact names in backticks. cdec_comments reads what the
                        user answers. Use it
                        for each design discussion: do not describe a diagram
                        in the chat that the user can look at.
  Keep a decision    -> cdec_walkthrough_save keeps the walkthrough that the user
                        is happy with: the text, the code, the commit, and the
                        names of the full models that it shows. Read the
                        earlier ones with cdec_walkthroughs before you explain
                        or change a part, and name them in `see` or `replaces`.
  Follow the plan    -> cdec_timeline shows the snapshots, the plans and the
                        locked plan. While a plan is locked, the rule
                        `locked-plan` fails until the code matches it: build
                        the plan until cdec_check passes, then
                        cdec_snapshot_take records the step and ends the plan.
                        Lock and unlock (cdec_plan_lock / cdec_plan_unlock)
                        only when the user asks.

A project can have several codebases, each with its own language, rules and
reference (`cdec_status` lists them). Then name one in `config_dir`, for example
cdec_issues(config_dir="frontend"). cdec_check with no `config_dir` runs all.

Every issue carries a stable key derived from its identity, never from a file
offset: re-running over unchanged code returns the same keys, and inserting
lines above an element does not move them.
"""


# --------------------------------------------------------------------------
# root / path resolution
# --------------------------------------------------------------------------

@dataclass
class _Roots:
    """Where the server resolves relative paths from."""

    project_root: Path

    def path(self, value: str | None, default: Path | None = None) -> Path | None:
        """Resolve a caller-supplied path against the project root."""
        if value is None:
            return default
        p = Path(value).expanduser()
        return (p if p.is_absolute() else self.project_root / p).resolve()

    def config_dir(self, value: str | None) -> Path:
        """The folder of one codebase. `value` is the name of a codebase, or a
        path: `.cdec/` (the default) or the folder of a codebase in it."""
        cdec_dir = self.project_root / ".cdec"
        try:
            if value and value in (c.name for c in codebases.listing(cdec_dir)):
                return codebases.resolve(cdec_dir, value)
            resolved = self.path(value, cdec_dir)
            assert resolved is not None  # default is non-None
            return codebases.resolve(resolved)
        except codebases.CodebaseError as exc:
            raise ToolError(str(exc).replace("with --codebase", "in `config_dir`")) from exc

    def require_dir(self, value: str | None, *, what: str) -> Path:
        p = self.path(value)
        if p is None:
            raise ToolError(f"{what} is required")
        if not p.is_dir():
            raise ToolError(f"{what} is not a directory: {p}")
        return p

    def require_file(self, value: str | None, *, what: str) -> Path:
        p = self.path(value)
        if p is None:
            raise ToolError(f"{what} is required")
        if not p.is_file():
            raise ToolError(f"{what} not found: {p}")
        return p


def _several(roots: _Roots, config_dir: str | None) -> list[codebases.Codebase]:
    """The codebases of the project when it has several and the caller named none."""
    if config_dir is not None:
        return []
    try:
        found = codebases.listing(roots.project_root / ".cdec")
    except codebases.CodebaseError as exc:
        raise ToolError(str(exc)) from exc
    return found if len(found) > 1 else []


def _rel(roots: _Roots, path: Source) -> str:
    """Render a path relative to the project root when it lives inside it, so
    tool output reads like the repo the agent is working in."""
    if isinstance(path, SourceTree):
        return ", ".join(_rel(roots, folder) for folder in path.folders)
    try:
        return str(path.relative_to(roots.project_root)).replace("\\", "/")
    except ValueError:
        return str(path)


def _resolve_inputs(
    roots: _Roots,
    source: str | None,
    lang: str | None,
    reference: str | None,
    config_dir: str | None,
    step: str = "check",
) -> tuple[SourceTree, str, Path, Path]:
    """(source, language, reference_path, config_dir), with `.cdec/` filling gaps.

    Mirrors the CLI's `_resolve_reference_inputs` so a tool call and the
    equivalent `cdec` invocation see identical inputs.
    """
    from code_constraints.cli.detect import detect_language

    cfg_dir = roots.config_dir(config_dir)
    cfg = None
    try:
        cfg = load_project_config(cfg_dir)
    except ConfigError:
        cfg = None

    given = roots.path(source)
    if cfg is not None:
        source_path = cfg.source_for(step, given)
    elif given is not None:
        source_path = SourceTree.of(given)
    else:
        raise ToolError(
            f"no source given and none found in "
            f"{_rel(roots, cfg_dir / RULES_FILENAME)}; pass `source`, or scaffold "
            f"the project with `cdec init`."
        )
    try:
        source_path.require()
    except ValueError as exc:
        raise ToolError(f"source is {exc}") from exc

    chosen = lang or (cfg.language if cfg else None) or detect_language(source_path.root)
    if chosen is None:
        raise ToolError(
            f"could not determine a language for {_rel(roots, source_path)}; pass `lang`."
        )
    if chosen not in get_args(Language):
        raise ToolError(f"unsupported language: {chosen}")

    ref = roots.path(reference)
    if ref is None:
        ref = (cfg.reference if cfg and cfg.reference else cfg_dir / REFERENCE_FILENAME)
    return source_path, chosen, ref, cfg_dir


def _registration(
    cfg_dir: Path, source: SourceTree, lang: str, given: bool = False
) -> dict[str, Any]:
    """The project as the web app opens it, so a push reaches the open tab.
    `given`: the caller named the source folder, so the folder is the project."""
    known = not given and (cfg_dir / RULES_FILENAME).is_file()
    named = codebases.home(cfg_dir) != cfg_dir
    return {
        "path": codebases.opened_path(cfg_dir, source) if known else str(source),
        "lang": lang,
        "codebase": cfg_dir.name if known and named else "",
    }


def _ensure_viewer(roots: _Roots, host: str, port: int) -> bool:
    """Start the viewer when none runs. True when this call started it."""
    try:
        return client.ensure_viewer(host, port, roots.project_root)
    except RuntimeError as exc:
        raise ToolError(str(exc)) from exc


def _parse(source: Source, lang: str) -> Project:
    from code_constraints.lint.pipeline import PipelineError, parse_source

    try:
        return parse_source(source, lang)
    except PipelineError as exc:
        raise ToolError(str(exc)) from exc


def _load_model(path: Path) -> Project:
    from code_constraints.core.model_io import UnsupportedModelFormat, load_model

    try:
        return load_model(path)
    except UnsupportedModelFormat as exc:
        raise ToolError(str(exc)) from exc
    except Exception as exc:
        raise ToolError(f"could not read model {path}: {exc}") from exc


def _count_classes(project: Project) -> int:
    """How many classes a model holds — the one number worth echoing back after
    a write, so a caller can tell an empty parse from a real one.

    `iter_classes` is untyped, so count through a list rather than `sum` over a
    generator — mypy resolves the latter to the `Iterable[bool]` overload.
    """
    return len(list(project.iter_classes()))


def _save_model(project: Project, path: Path) -> None:
    from code_constraints.core.model_io import UnsupportedModelFormat, save_model

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        save_model(project, path)
    except UnsupportedModelFormat as exc:
        raise ToolError(str(exc)) from exc


def _project(roots: _Roots, config_dir: str | None) -> tuple[Path, ProjectConfig, LoadedRules]:
    """(config_dir, settings, rules) — everything read out of `.cdec/rules.yaml`."""
    cfg_dir = roots.config_dir(config_dir)
    try:
        return cfg_dir, load_project_config(cfg_dir), load_rules(cfg_dir)
    except ConfigError as exc:
        raise ToolError(str(exc)) from exc


def _source_context(roots: _Roots, cfg_dir: Path, cfg: ProjectConfig, source: Source,
                    reference: Path | None) -> Any:
    from code_constraints.lint.engine import SourceContext

    return SourceContext(
        source=source,
        language=cfg.language,
        config_dir=cfg_dir,
        reference_path=reference or cfg.reference_path,
    )


def _collect(
    roots: _Roots, config_dir: str | None, **opts: Any
) -> tuple[Path, Collected]:
    """Run every rule and return the keyed `Collected` issue list."""
    from code_constraints.lint.pipeline import PipelineError
    from code_constraints.waivers import CollectOptions, collect_issues
    from code_constraints.waivers.store import WaiverFileError

    cfg_dir = roots.config_dir(config_dir)
    try:
        return cfg_dir, collect_issues(
            cfg_dir,
            CollectOptions(
                source=roots.path(opts.get("source")),
                reference=roots.path(opts.get("reference")),
                base_ref=opts.get("base_ref"),
                repo=roots.path(opts.get("repo")) or roots.project_root,
            ),
        )
    except (ConfigError, PipelineError, WaiverFileError) as exc:
        raise ToolError(str(exc)) from exc


def _record_history(
    cfg_dir: Path, kind: str, title: str, reference_path: Path, note: str, out: dict[str, Any]
) -> None:
    """Add the model that became the reference to the project history."""
    from code_constraints import journal

    entry = journal.record_reference(cfg_dir, kind, title, reference_path, note=note)
    if entry is not None:
        out["history"] = entry.id


def _timeline_call(fn: Any) -> Any:
    """Run an edit of `timeline.py`, with its errors as tool errors."""
    from code_constraints.lint.pipeline import PipelineError

    try:
        return fn()
    except KeyError as exc:
        raise ToolError(str(exc.args[0])) from exc
    except (timeline.Refused, ValueError, PipelineError) as exc:
        raise ToolError(str(exc)) from exc


def _plan_json(item: proposals.Proposal) -> dict[str, Any]:
    return {"name": item.name, "reviewed": item.reviewed, "decision": item.decision,
            "base": item.base, "merged": item.merged, "locked": item.locked, "parent": item.parent}


def _issue_json(issue: Issue) -> dict[str, Any]:
    return {
        "key": issue.key,
        "engine": issue.engine,
        "rule": issue.rule,
        "rule_id": issue.rule_id,
        "qualified_name": issue.qualified_name,
        "detail": issue.detail,
        "message": issue.message,
        "severity": issue.severity,
        "file": issue.file,
        "line": issue.line,
        "waived": issue.waived,
        "waiver_reason": issue.waiver_reason,
        "waivable": issue.waivable,
    }


def _apply_result_json(result: ApplyResult) -> dict[str, Any]:
    return {
        "allowed": [_issue_json(i) for i in result.allowed],
        "already_waived": [i.key for i in result.already_waived],
        "removed": [w.key for w in result.removed],
        "unknown": list(result.unknown),
        "refused": [{"key": k, "reason": why} for k, why in result.refused],
        "not_waived": list(result.not_waived),
        "malformed": list(result.malformed),
        "problems": list(result.problems),
        "changed": result.changed,
        "failed": result.failed,
    }


# --------------------------------------------------------------------------
# server construction
# --------------------------------------------------------------------------

def build_server(project_root: Path | None = None) -> MCPServer:
    """Build the code-constraints MCP server.

    `project_root` anchors every relative path a tool receives. It defaults to
    `$CDEC_PROJECT_ROOT` and then to the process working directory, which is
    what most harnesses set to the open workspace.
    """
    root = (
        project_root
        or (Path(os.environ["CDEC_PROJECT_ROOT"]) if os.environ.get("CDEC_PROJECT_ROOT") else None)
        or Path.cwd()
    ).expanduser().resolve()
    roots = _Roots(project_root=root)

    mcp = MCPServer(
        name="code-constraints",
        title="code-constraints",
        version=_package_version(),
        instructions=SERVER_INSTRUCTIONS,
    )

    # ---------------------------------------------------------------- context

    @mcp.tool()
    def cdec_status(config_dir: str | None = None) -> dict[str, Any]:
        """Show how code-constraints is configured for this project.

        Start here when you don't know whether a repo uses cdec, which rules are
        active, or where its reference model lives. A project can have several
        codebases: then this lists them, and `config_dir="<name>"` shows one.
        """
        found = _several(roots, config_dir)
        if found:
            return {
                "project_root": str(roots.project_root),
                "configured": True,
                "codebases": [{"name": c.name, **cdec_status(c.name)} for c in found],
            }
        cfg_dir = roots.config_dir(config_dir)
        rules_file = cfg_dir / RULES_FILENAME
        out: dict[str, Any] = {
            "project_root": str(roots.project_root),
            "config_dir": _rel(roots, cfg_dir),
            "rules_file": _rel(roots, rules_file),
            "configured": False,
        }
        try:
            cfg = load_project_config(cfg_dir)
        except ConfigError as exc:
            out["error"] = str(exc)
            out["hint"] = "Run `cdec init` in the project to scaffold `.cdec/rules.yaml`."
            return out

        ref = cfg.reference_path
        rules: list[dict[str, Any]] = []
        rules_error = None
        try:
            for rule in load_rules(cfg_dir).rules:
                rules.append(
                    {"id": rule.rule_id, "type": rule.type_name,
                     "severity": rule.severity.value, "scope": rule.scope}
                )
        except ConfigError as exc:
            rules_error = str(exc)

        n_exceptions = 0
        try:
            from code_constraints.waivers import load_waivers

            n_exceptions = len(load_waivers(cfg_dir).waivers)
        except Exception as exc:  # noqa: BLE001 - reported, not fatal
            out["exceptions_error"] = str(exc)

        n_locks = 0
        try:
            from code_constraints.lock import load_locks

            n_locks = len(load_locks(cfg_dir))
        except Exception as exc:  # noqa: BLE001 - reported, not fatal
            out["locks_error"] = str(exc)

        stale = [_rel(roots, path) for path in legacy_files(cfg_dir)]
        out.update(
            {
                "configured": True,
                "language": cfg.language,
                "source": _rel(roots, cfg.source),
                "scopes": {step: _rel(roots, path) for step, path in cfg.scopes.items()},
                "proposals_to_review": [p.name for p in proposals.listing(cfg_dir)],
                "timeline": _timeline_summary(cfg_dir),
                "reference": {"path": _rel(roots, ref), "exists": ref.is_file()},
                "rules": rules,
                "rules_error": rules_error,
                "exceptions": n_exceptions,
                "locks": n_locks,
            }
        )
        if stale:
            out["legacy_files"] = stale
            out["legacy_hint"] = (
                "These per-concern files are superseded by rules.yaml. They are still "
                "read; fold them in with `cdec init --migrate`."
            )
        return out

    @mcp.tool()
    def cdec_rules() -> dict[str, Any]:
        """List the constraint tags that can be written on code.

        These are the decorators/attributes/macros (`@no_instantiation`,
        `[Sealed]`, `---@cdec layer(...)`, …) that the `tag-conformance`,
        `frozen-rules`, `layer-dependencies` and `implementation-locks` rules
        read. Use this before adding a tag so you use the real name, its legal
        targets, and its parameters.
        """
        from code_constraints.core.rules import (
            CSHARP_SHIM_NAMESPACE,
            PYTHON_SHIM_MODULES,
            RULE_CATALOG,
        )

        return {
            "shims": {
                "python_import": sorted(PYTHON_SHIM_MODULES),
                "csharp_using": CSHARP_SHIM_NAMESPACE,
                "note": (
                    "A tag is only recognised when imported from the shim namespace, "
                    "so unrelated decorators never false-match."
                ),
            },
            "rules": [
                {
                    "id": spec.id,
                    "python": f"@{spec.python_name}",
                    "csharp": f"[{spec.csharp_name}]",
                    "targets": sorted(spec.targets),
                    "params": list(spec.params),
                    "enforcement": spec.enforcement,
                    "summary": spec.summary,
                }
                for spec in RULE_CATALOG.values()
            ],
        }

    @mcp.tool()
    def cdec_rule_types() -> dict[str, Any]:
        """List the rule types that can appear in `.cdec/rules.yaml`.

        Use this before writing a rule so you use a `type:` that exists. Each
        entry says which key prefix its violations carry and whether it can
        record a baseline of its own.
        """
        from code_constraints.lint.rules import get_rule_class, known_rule_types

        out = []
        for name in known_rule_types():
            cls = get_rule_class(name)
            assert cls is not None
            out.append(
                {
                    "type": name,
                    "default_scope": cls.default_scope,
                    "reads_source": name in (
                        "tag-conformance", "implementation-locks", "reference-architecture"
                    ),
                    "baselines_itself": cls.supports_auto_accept,
                    "summary": (cls.__doc__ or "").strip().splitlines()[0] if cls.__doc__ else "",
                }
            )
        return {"rule_types": out}

    # ------------------------------------------------------------- the gate

    @mcp.tool()
    def cdec_check(
        config_dir: str | None = None,
        source: str | None = None,
        reference: str | None = None,
        base_ref: str | None = None,
        repo: str | None = None,
        fail_on: Literal["error", "warning", "none"] = "error",
        bypass_locks: bool = False,
        bypass_reason: str = "",
    ) -> dict[str, Any]:
        """Check the project against every rule in `.cdec/rules.yaml`.

        This is the whole gate — configured architectural rules, source-tag
        conformance, implementation locks and the reference-architecture check
        all run here, because they are all rule types in that one file.

        `base_ref` diffs against a git revision instead of the reference model;
        `scope: diff` rules are skipped (and named in `skipped`) when neither
        baseline is available, so a rule that could not run never looks like one
        that passed.

        `ok` is the pass/fail verdict. Every violation carries a `key` that
        `cdec_allow` accepts — except lock violations, which are not acceptable
        that way.

        With several codebases and no `config_dir`, all of them run: the reports
        are in `codebases`, by name, and `ok` is true when each one passes.
        `source` and `reference` then need a `config_dir`.
        """
        found = _several(roots, config_dir)
        if found:
            if source or reference:
                raise ToolError(
                    f"`source` and `reference` are for one codebase. Name it in `config_dir`: "
                    f"{codebases.names(found)}"
                )
            reports: dict[str, Any] = {}
            for c in found:
                try:
                    reports[c.name] = cdec_check(
                        c.name, None, None, base_ref, repo, fail_on, bypass_locks, bypass_reason
                    )
                except ToolError as exc:  # check the others too
                    reports[c.name] = {"ok": False, "error": str(exc)}
            return {"ok": all(r["ok"] for r in reports.values()), "codebases": reports}
        from code_constraints.lint.baseline import load_baseline
        from code_constraints.lint.engine import run_checks
        from code_constraints.lint.pipeline import PipelineError, resolve_baseline
        from code_constraints.lint.rules.base import Severity

        cfg_dir, cfg, loaded = _project(roots, config_dir)
        source_path = cfg.source_for("check", roots.path(source))
        ref_path = roots.path(reference)
        head = _parse(source_path, cfg.language)
        try:
            annotated, has_diff, base_proj = resolve_baseline(
                head_proj=head,
                lang=cfg.language,
                config_dir=cfg_dir,
                explicit_reference=ref_path,
                explicit_base_ref=base_ref,
                repo_path=roots.path(repo) or roots.project_root,
                default_reference=cfg.reference,
                source=source_path,
            )
        except PipelineError as exc:
            raise ToolError(str(exc)) from exc

        report = run_checks(
            annotated,
            loaded.rules,
            has_diff=has_diff,
            baseline=load_baseline(cfg_dir),
            baseline_project=base_proj,
            source_context=_source_context(roots, cfg_dir, cfg, source_path, ref_path),
            bypass_locks=bypass_locks,
            bypass_reason=bypass_reason,
        )
        payload = report.to_json()
        payload.update(
            {
                "ok": not report.has_failures(Severity(fail_on)),
                "source": _rel(roots, source_path),
                "language": cfg.language,
                "has_baseline": has_diff,
                "rules_file": _rel(roots, cfg_dir / RULES_FILENAME),
                "text": report.to_human(),
            }
        )
        return payload

    @mcp.tool()
    def cdec_accept(
        what: list[Literal["rules", "locks", "effects", "spines", "reference"]],
        config_dir: str | None = None,
        source: str | None = None,
        reference: str | None = None,
        base_ref: str | None = None,
        repo: str | None = None,
        force: bool = False,
        target: list[str] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Record the code as it stands now as approved, instead of failing on it.

        The counterpart of `cdec check --automatic-exceptions`. Ask the user
        before calling any of these — each one switches off detection the
        project asked for:

          "rules"     grandfather every current violation into `exceptions:`, so
                      only NEW ones fail. The adoption move on an existing
                      codebase.
          "locks"     record digests for newly @locked elements. Safe on its own:
                      without `force` it can only ADD locks, never erase evidence
                      that a frozen body changed. With `force=True` it ACCEPTS a
                      change to frozen code — only ever with explicit approval.
                      Pass `target` (qualified-name globs) with it, so only the
                      element that was approved is re-baselined, not every lock
                      that drifted.
          "effects"   record effect signatures for new `effect-signature-lock`
                      targets. Like "locks": safe without `force`; with
                      `force=True` (and `target`) it ACCEPTS a behaviour change —
                      a new write, emit or clock read — only with approval.
          "spines"    record the shapes of new locked spines (`spine-lock`,
                      `@spine(locked=True)`). Like "locks": safe without
                      `force`; with `force=True` (and `target`) it ACCEPTS a
                      changed spine — a step added, removed or reordered.
          "reference" re-snapshot .cdec/reference.xmi from the current source,
                      which erases the drift the reference existed to detect.
                      The project history records the snapshot as a checkpoint;
                      pass `note` to say what changed and why.

        Order is fixed: the reference and the locks settle first, then the checks
        re-run, and only what is still reported gets grandfathered — otherwise
        you would write exceptions for issues the re-snapshot was about to erase.
        """
        from code_constraints.core.model import Project
        from code_constraints.lint.baseline import write_baseline
        from code_constraints.lint.engine import run_checks
        from code_constraints.lint.pipeline import PipelineError, resolve_baseline
        from code_constraints.lint.rules.base import RuleContext, RuleSkipped

        accept = set(what)
        if not accept:
            raise ToolError("`what` must name at least one of: rules, locks, effects, spines, reference")
        only = list(target or [])
        if only and not accept & {"locks", "effects", "spines"}:
            raise ToolError("`target` applies to what=[\"locks\"], [\"effects\"] or [\"spines\"]")
        cfg_dir, cfg, loaded = _project(roots, config_dir)
        source_path = cfg.source_for("check", roots.path(source))
        # A reference is a snapshot, so it reads the folder of the snapshots.
        snapshot_source = cfg.source_for("snapshots", roots.path(source))
        ref_path = roots.path(reference)
        ctx_info = _source_context(roots, cfg_dir, cfg, source_path, ref_path)

        out: dict[str, Any] = {"ok": True, "recorded": {}, "skipped": []}
        auto_ctx = RuleContext(
            # `load_project_config` already validated the language against
            # SUPPORTED_LANGUAGES, so this narrows rather than re-checks.
            project=Project(source_language=cast(Language, cfg.language)),
            has_diff=False,
            source=ctx_info.source,
            language=ctx_info.language,
            config_dir=ctx_info.config_dir,
            reference_path=ctx_info.reference_path,
        )
        for name, type_name in (
            ("reference", "reference-architecture"),
            ("reference", "architecture"),
            ("locks", "implementation-locks"),
            ("effects", "effect-signature-lock"),
            ("spines", "spine-lock"),
        ):
            if name not in accept:
                continue
            rules = loaded.of_type(type_name)
            if not rules and type_name == "architecture":
                continue  # pinned only when an `architecture` rule asks for it
            if not rules and name == "reference":
                # The reference is also the baseline of every `scope: diff`
                # rule, so it is re-snapshotted without a reference rule.
                from code_constraints.lint.pipeline import snapshot_reference

                ref = ctx_info.reference_path or (cfg_dir / REFERENCE_FILENAME)
                snapshot_reference(snapshot_source, cfg.language, ref)
                out["recorded"][name] = [f"wrote {_rel(roots, ref)}"]
                _record_history(cfg_dir, "checkpoint", "Reference re-snapshotted", ref, note, out)
                continue
            if not rules:
                out["skipped"].append(
                    {"what": name, "reason": f"no `{type_name}` rule in rules.yaml"}
                )
                continue
            lines: list[str] = []
            step_ctx = (replace(auto_ctx, source=snapshot_source)
                        if type_name == "reference-architecture" else auto_ctx)
            for rule in rules:
                try:
                    lines.extend(
                        rule.accept_current_state(
                            step_ctx, force=force,
                            only=only if name in ("locks", "effects", "spines") else (),
                        )
                    )
                    if name == "reference":
                        _record_history(
                            cfg_dir, "checkpoint",
                            "Architecture baseline pinned" if type_name == "architecture"
                            else "Reference re-snapshotted",
                            rule.reference_path(step_ctx), note, out,  # type: ignore[attr-defined]
                        )
                except RuleSkipped as exc:
                    out["skipped"].append({"what": name, "reason": str(exc)})
            out["recorded"].setdefault(name, []).extend(lines)

        if "rules" in accept:
            head = _parse(source_path, cfg.language)
            try:
                annotated, has_diff, base_proj = resolve_baseline(
                    head_proj=head,
                    lang=cfg.language,
                    config_dir=cfg_dir,
                    explicit_reference=ref_path,
                    explicit_base_ref=base_ref,
                    repo_path=roots.path(repo) or roots.project_root,
                    default_reference=cfg.reference,
                    source=source_path,
                )
            except PipelineError as exc:
                raise ToolError(str(exc)) from exc
            report = run_checks(
                annotated,
                loaded.rules,
                has_diff=has_diff,
                baseline=None,
                baseline_project=base_proj,
                source_context=ctx_info,
            )
            grandfathered = [v for v in report.violations if v.waivable]
            write_baseline(cfg_dir, grandfathered)
            out["recorded"]["rules"] = [
                {"key": v.key(), "rule_id": v.rule_id, "qualified_name": v.qualified_name}
                for v in grandfathered
            ]
            refused = [v for v in report.violations if not v.waivable]
            if refused:
                out["not_grandfathered"] = [
                    {"key": v.key(), "qualified_name": v.qualified_name} for v in refused
                ]
                hints = []
                if any(v.key_engine != "traits" for v in refused):
                    hints.append(
                        "Lock violations are never grandfathered as exceptions. Accept one "
                        "with cdec_accept(what=['locks'], force=True, target=[...]), naming "
                        "the approved element, and only with the user's approval."
                    )
                if any(v.key_engine == "traits" for v in refused):
                    hints.append(
                        "Trait conflicts (T- keys) are never grandfathered: the code and "
                        ".cdec/rules.yaml declare a trait with different options, and cdec "
                        "will not choose. Ask the user which side to change, or whether to "
                        "delete one of them."
                    )
                out["hint"] = " ".join(hints)
        out["rules_file"] = _rel(roots, cfg_dir / RULES_FILENAME)
        return out

    @mcp.tool()
    def cdec_locks(
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """List which elements are lockable, which are tagged, and which are frozen.

        Use it to see what a `@locked` / `[Locked]` tag would cover before you
        write one, and to spot tags that have never been recorded in the ledger.
        Verifying the locks is `cdec_check`; recording them is
        `cdec_accept(what=["locks"])`.
        """
        from code_constraints.lint.rules.base import RuleSkipped
        from code_constraints.lint.rules.implementation_locks import lock_overview
        from code_constraints.lock import LockfileError, UnsupportedLockLanguage

        source_path, chosen, _ref, cfg_dir = _resolve_inputs(
            roots, source, lang, None, config_dir
        )
        try:
            overview = lock_overview(source_path, chosen, cfg_dir)
        except (ConfigError, LockfileError, RuleSkipped, UnsupportedLockLanguage) as exc:
            raise ToolError(str(exc)) from exc
        return {"rules_file": _rel(roots, cfg_dir / RULES_FILENAME), **overview}

    # ------------------------------------------------------- the review loop

    @mcp.tool()
    def cdec_issues(
        config_dir: str | None = None,
        source: str | None = None,
        reference: str | None = None,
        base_ref: str | None = None,
        repo: str | None = None,
        include_waived: bool = False,
        engine: Literal["check", "enforce", "lock", "reference", "effects"] | None = None,
        rule_id: str | None = None,
    ) -> dict[str, Any]:
        """Every issue `cdec check` reports right now, as one keyed list.

        The triage view: one flat list with a stable `key` per issue, so you can
        hand specific keys to `cdec_allow`. Filter by `engine` (the key prefix's
        family) or by `rule_id` (the `rules.yaml` entry). Already-accepted issues
        are excluded unless `include_waived=True` (needed to withdraw one).
        `skipped` names rules that could not run — a skipped rule looks exactly
        like a clean one otherwise.
        """
        _cfg_dir, collected = _collect(
            roots,
            config_dir,
            source=source,
            reference=reference,
            base_ref=base_ref,
            repo=repo,
        )
        issues = [
            i
            for i in collected.issues
            if (include_waived or not i.waived)
            and (engine is None or i.engine == engine)
            and (rule_id is None or i.rule_id == rule_id)
        ]
        return {
            "ok": not [i for i in issues if not i.waived],
            "rules_file": _rel(roots, collected.ledger_path),
            "rules_ran": sorted(collected.rules_ran),
            "engines_ran": sorted(collected.engines_ran),
            "skipped": [{"rule_id": r, "reason": why} for r, why in collected.skipped],
            "issues": [_issue_json(i) for i in issues],
            "summary": {
                "total": len(issues),
                "open": sum(1 for i in issues if not i.waived),
                "waived": sum(1 for i in issues if i.waived),
                "by_engine": {
                    name: sum(1 for i in issues if i.engine == name)
                    for name in ("check", "enforce", "lock", "reference", "effects")
                },
            },
        }

    @mcp.tool()
    def cdec_allow(
        keys: list[str],
        reason: str = "",
        config_dir: str | None = None,
        source: str | None = None,
        reference: str | None = None,
        base_ref: str | None = None,
        repo: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Accept issues by key, recording it in the `exceptions:` section of
        `.cdec/rules.yaml`.

        Ask the user before accepting anything — this switches off a rule they
        asked for. Always pass a `reason`; it is what makes the entry reviewable.
        Keys must name issues reported right now, so a stale key is an error
        rather than a silent no-op.

        Lock issues (`L-…`) are refused by design: use
        `cdec_accept(what=["locks"], force=True, target=[...])`.
        """
        from code_constraints.waivers import allow_keys, save_waivers

        _cfg_dir, collected = _collect(
            roots,
            config_dir,
            source=source,
            reference=reference,
            base_ref=base_ref,
            repo=repo,
        )
        result = allow_keys(collected.store, collected, keys, reason=reason)
        if result.changed and not dry_run:
            save_waivers(_cfg_dir, collected.store)

        payload = _apply_result_json(result)
        payload.update(
            {
                "ok": not result.failed,
                "rules_file": _rel(roots, collected.ledger_path),
                "written": result.changed and not dry_run,
                "dry_run": dry_run,
            }
        )
        return payload

    @mcp.tool()
    def cdec_exceptions_list(
        config_dir: str | None = None,
        engine: Literal["check", "enforce", "reference"] | None = None,
    ) -> dict[str, Any]:
        """Show what is currently accepted as an exception, and why.

        Needs no source parse, so it works even when the code doesn't parse.
        """
        from code_constraints.waivers import load_waivers
        from code_constraints.waivers.store import WaiverFileError

        cfg_dir = roots.config_dir(config_dir)
        try:
            store = load_waivers(cfg_dir)
        except WaiverFileError as exc:
            raise ToolError(str(exc)) from exc

        waivers = [w for w in store.waivers if engine is None or w.engine == engine]
        return {
            "rules_file": _rel(roots, cfg_dir / RULES_FILENAME),
            "exceptions": [
                {
                    "key": w.key,
                    "engine": w.engine,
                    "rule": w.rule,
                    "qualified_name": w.qualified_name,
                    "detail": w.detail,
                    "reason": w.reason,
                    "added": w.added,
                    "added_by": w.added_by,
                }
                for w in sorted(
                    waivers, key=lambda w: (w.engine, w.rule, w.qualified_name, w.detail)
                )
            ],
            "count": len(waivers),
        }

    @mcp.tool()
    def cdec_exception_remove(
        keys: list[str],
        config_dir: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Withdraw exceptions by key so those issues block again.

        Needs no source parse — the ledger alone identifies what to drop, so an
        exception can always be withdrawn even if the code no longer parses.
        """
        from code_constraints.waivers import remove_keys, save_waivers

        cfg_dir = roots.config_dir(config_dir)
        store = _load_store(cfg_dir)
        result = remove_keys(store, keys)
        if result.changed and not dry_run:
            save_waivers(cfg_dir, store)

        payload = _apply_result_json(result)
        payload.update(
            {
                "ok": not (result.malformed or result.not_waived),
                "rules_file": _rel(roots, cfg_dir / RULES_FILENAME),
                "written": result.changed and not dry_run,
                "dry_run": dry_run,
            }
        )
        return payload

    @mcp.tool()
    def cdec_exceptions_prune(
        config_dir: str | None = None,
        source: str | None = None,
        reference: str | None = None,
        base_ref: str | None = None,
        repo: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Drop exceptions for issues that no longer occur.

        A stale exception silently pre-approves a future violation of the same
        rule on the same element. Only prunes engines whose rules actually ran
        this time, so a skipped rule never looks like a clean one.
        """
        from code_constraints.waivers import prune as prune_waivers
        from code_constraints.waivers import save_waivers

        _cfg_dir, collected = _collect(
            roots,
            config_dir,
            source=source,
            reference=reference,
            base_ref=base_ref,
            repo=repo,
        )
        stale = prune_waivers(collected.store, collected)
        if stale and not dry_run:
            save_waivers(_cfg_dir, collected.store)
        return {
            "ok": True,
            "rules_file": _rel(roots, collected.ledger_path),
            "written": bool(stale) and not dry_run,
            "dry_run": dry_run,
            "pruned": [
                {
                    "key": w.key,
                    "engine": w.engine,
                    "rule": w.rule,
                    "qualified_name": w.qualified_name,
                    "detail": w.detail,
                }
                for w in stale
            ],
            "engines_ran": sorted(collected.engines_ran),
        }

    # -------------------------------------------------------- model pipeline

    @mcp.tool()
    def cdec_parse(
        out: str,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Parse a source tree into a model file (`.xmi` or `.json`).

        The extension of `out` picks the format: `.json` is the hand- and
        agent-editable editor shape, `.xmi` is the on-disk source of truth.
        """
        source_path, chosen, _ref, _cfg = _resolve_inputs(
            roots, source, lang, None, config_dir, step="snapshots"
        )
        from code_constraints.core.provenance import stamp_snapshot, summary

        out_path = roots.path(out)
        assert out_path is not None
        project = stamp_snapshot(_parse(source_path, chosen))
        _save_model(project, out_path)
        return {
            "ok": True,
            "wrote": _rel(roots, out_path),
            "source": _rel(roots, source_path),
            "language": chosen,
            "classes": _count_classes(project),
            "info": summary(project.info),
        }

    def _behaviour(source: str | None, lang: str | None, config_dir: str | None) -> Any:
        from code_constraints.effects import UnsupportedEffectsLanguage, build_behaviour
        from code_constraints.effects.effects_file import EffectsFileError

        source_path, chosen, _ref, cfg_dir = _resolve_inputs(roots, source, lang, None, config_dir)
        try:
            return build_behaviour(source_path, chosen, None,
                                   cfg_dir if cfg_dir.is_dir() else None)
        except (UnsupportedEffectsLanguage, EffectsFileError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool()
    def cdec_esd(
        function: str,
        format: Literal["json", "text", "svg"] = "text",
        out: str | None = None,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
        traces: list[str] | None = None,
    ) -> dict[str, Any]:
        """The execution spine diagram of one function (Python, C# and TypeScript).

        `function` is a qualified name such as `shop.Orders.place`. `text` is a
        compact step list for reading; `json` is the full ESD document (steps,
        lanes, messages, suspension windows, regions, effect signature); `svg`
        is the deterministic drawing. With `out`, the payload is written to that
        file and only a summary is returned.

        `traces` (OTLP/JSON files, globs or folders) lays OpenTelemetry traces
        over the diagram: observed steps and effects are marked, a `?` is
        filled with what ran under it, and hazards the traces demonstrate get
        `evidence: observed`.
        """
        from code_constraints.effects.esd import EsdError, build_esd, validate
        from code_constraints.effects.esd_render import render_svg, render_text

        model = _behaviour(source, lang, config_dir)
        try:
            doc = build_esd(model, function)
        except EsdError as exc:
            raise ToolError(str(exc)) from exc
        if traces:
            from code_constraints.effects.traces import TraceFileError, trace_index

            try:
                idx = trace_index(model, list(traces), roots.project_root)
            except (TraceFileError, OSError) as exc:
                raise ToolError(str(exc)) from exc
            enriched, _found = idx.enrich(function)
            doc = enriched or doc
        if format == "json":
            payload: Any = doc
            text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        elif format == "svg":
            payload = text = render_svg(doc)
        else:
            payload = text = render_text(doc)
        result: dict[str, Any] = {
            "ok": True,
            "function": function,
            "effectSignature": doc.get("effectSignature"),
            "steps": len(doc.get("steps", [])),
            "warnings": validate(doc),
        }
        if traces:
            result["observed"] = doc.get("observed")
            result["disagreements"] = doc.get("disagreements", [])
        if out:
            out_path = roots.path(out)
            assert out_path is not None
            out_path.write_text(text, encoding="utf-8")
            result["wrote"] = _rel(roots, out_path)
        else:
            result["diagram"] = payload
        return result

    @mcp.tool()
    def cdec_effects_of(
        function: str,
        direct: bool = False,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """The effect signature of one function, with the evidence chain per
        effect (`R` read, `W` write, `M` mutate, `E` emit, `N` nondeterminism,
        `?` unresolved). `direct=True` lists only the function's own effects,
        not the ones it inherits from its callees."""
        from code_constraints.effects.esd import _not_found

        model = _behaviour(source, lang, config_dir)
        if function not in model.summaries:
            raise ToolError(_not_found(model, function))
        return {
            "function": function,
            "signature": model.signature(function),
            "signatureText": model.signature_text(function),
            "effects": [
                {"kind": key.kind, "lane": lane, "evidence": ev.chain(),
                 "resolution": ev.resolution}
                for key, lane, ev in model.effects_of(function, transitive=not direct)
            ],
        }

    @mcp.tool()
    def cdec_who_writes(
        lane: str,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Every function that writes, mutates or emits on a lane (a glob such
        as `shop.Cart.items`, `db` or `*.Receipt.*`), at the direct site."""
        model = _behaviour(source, lang, config_dir)
        rows = [{"function": fn, "effect": what, "evidence": ev.chain()}
                for fn, what, ev in model.who_writes(lane)]
        return {"lane": lane, "writers": rows, "count": len(rows)}

    @mcp.tool()
    def cdec_interactions(
        scope: str = "all",
        format: Literal["json", "text", "svg"] = "json",
        out: str | None = None,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """The component view: which components call, create, hold, read (`R`),
        write (`W`), mutate (`M`) or emit on (`E`) which, grouped by execution
        context (`contexts:` in rules.yaml, `@context` tags).

        `scope` is `all`, `subsystem:<namespace>`, `context:<name>`,
        `lane:<glob>` or `neighbourhood:<function>[:depth]`. Each edge carries
        the functions and lines behind it, and an `overlay` when a behaviour
        rule would care: `unguarded_write` (a write across contexts into a lane
        with no guarantee), `held_read` (a read held across a suspension while
        others can write) or `retained_access` (a kept reference).
        """
        from code_constraints.effects.components import (
            ScopeError,
            component_graph,
            render_svg,
            render_text,
        )
        from code_constraints.effects.contexts import load_contexts

        model = _behaviour(source, lang, config_dir)
        cfg_dir = roots.config_dir(config_dir)
        cmap = load_contexts(cfg_dir if cfg_dir.is_dir() else None, model.env.project)
        try:
            doc = component_graph(model, cmap, scope).to_json()
        except ScopeError as exc:
            raise ToolError(str(exc)) from exc
        if format == "json":
            payload: Any = doc
            text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        elif format == "svg":
            payload = text = render_svg(doc)
        else:
            payload = text = render_text(doc)
        result: dict[str, Any] = {
            "ok": True,
            "scope": scope,
            "components": len(doc.get("components", [])),
            "edges": len(doc.get("edges", [])),
            "overlays": sorted({e["overlay"] for e in doc.get("edges", []) if e.get("overlay")}),
        }
        if out:
            out_path = roots.path(out)
            assert out_path is not None
            out_path.write_text(text, encoding="utf-8")
            result["wrote"] = _rel(roots, out_path)
        else:
            result["graph"] = payload
        return result

    @mcp.tool()
    def cdec_architecture(
        format: Literal["json", "text", "svg"] = "json",
        out: str | None = None,
        root: str | None = None,
        config_dir: str | None = None,
        traces: list[str] | None = None,
    ) -> dict[str, Any]:
        """The solution architecture: containers (services, apps, jobs), data
        stores, topics and external systems, and the relations between them,
        derived from entry points, compose/Kubernetes/Helm/Terraform files and
        each container's effects.

        Every relation says whether it is `declared` (.cdec/architecture.yaml),
        `derived` from the code, or both: derived only is an undeclared relation
        (drift in the code), declared only is stale (drift in the docs).
        `findings` lists those, ownership breaches, and changes against the
        pinned baseline (.cdec/architecture.json). Use it before adding a call,
        a table write or a topic between services. `traces` (OTLP/JSON files)
        marks the relations that ran as `observed` and fills URLs built at run
        time; a relation that ran but is not derived is `unpredicted`.
        """
        from code_constraints.effects.architecture import (
            ArchitectureFileError,
            baseline_path,
            compare,
            derive_architecture,
            load_baseline,
        )
        from code_constraints.effects.architecture.render import (
            render_json,
            render_svg,
            render_text,
        )

        cfg_dir = roots.config_dir(config_dir)
        cfg = cfg_dir if cfg_dir.is_dir() else None
        spans = None
        if traces:
            from code_constraints.effects.traces import TraceFileError, expand, load_spans

            try:
                files = expand(list(traces), roots.project_root)
                if not files:
                    raise TraceFileError(f"no trace files match {', '.join(traces)}")
                spans = load_spans(files)
            except (TraceFileError, OSError) as exc:
                raise ToolError(str(exc)) from exc
        try:
            model, declared = derive_architecture(cfg, roots.project_root, roots.path(root),
                                                  spans=spans)
        except ArchitectureFileError as exc:
            raise ToolError(str(exc)) from exc
        doc = model.to_json()
        findings = compare(model, declared, load_baseline(baseline_path(cfg_dir)))
        if format == "json":
            payload: Any = json.loads(render_json(doc, findings))
            text = render_json(doc, findings)
        elif format == "svg":
            payload = text = render_svg(doc)
        else:
            payload = text = render_text(doc, findings)
        result: dict[str, Any] = {
            "ok": True,
            "containers": len(doc["containers"]),
            "relations": len(doc["relations"]),
            "declared_layer": declared.exists,
            "findings": [{"category": f.category, "element": f.element, "message": f.message}
                         for f in findings],
        }
        if out:
            out_path = roots.path(out)
            assert out_path is not None
            out_path.write_text(text, encoding="utf-8")
            result["wrote"] = _rel(roots, out_path)
        else:
            result["architecture"] = payload
        return result

    @mcp.tool()
    def cdec_traces(
        traces: list[str] | None = None,
        coverage: bool = False,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Compare what the code can do with what OpenTelemetry traces show it
        did (OTLP/JSON files, globs or folders; default `.cdec/traces/`).

        `disagreements` lists `unpredicted` (an effect a resolved step does not
        have statically: a missing or wrong rule, an error), `unmatched` (a
        span in analysed code that no step accounts for), `filled` (a `?` the
        traces resolve) and, with `coverage=True`, `unobserved` (predicted on a
        resource, never seen). `observed_hazards` are the hazards a traced run
        demonstrates.
        """
        from code_constraints.effects.traces import TraceFileError, trace_index

        model = _behaviour(source, lang, config_dir)
        patterns = list(traces or []) or [str(roots.config_dir(config_dir) / "traces")]
        try:
            idx = trace_index(model, patterns, roots.project_root)
        except (TraceFileError, OSError) as exc:
            raise ToolError(str(exc)) from exc
        docs, found = idx.report()
        if not coverage:
            found = [d for d in found if d.category != "unobserved"]
        return {
            "ok": not any(d.severity == "error" for d in found),
            "spans": len(idx.spans),
            "functions": {qn: d.get("observed", {}) for qn, d in sorted(docs.items())},
            "outside_analysed_code": len(idx.foreign),
            "disagreements": [d.to_json() for d in found],
            "observed_hazards": [
                {"function": qn, "kind": h["kind"], "severity": h["severity"],
                 "message": h["message"]}
                for qn, d in sorted(docs.items()) for h in d.get("hazards") or []
                if h.get("evidence") == "observed"],
        }

    @mcp.tool()
    def cdec_explain(
        key: str,
        diagram: bool = False,
        config_dir: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        """The evidence behind one issue key from `cdec_check`/`cdec_issues`:
        its location and rule, the call chain behind each effect, the hazard
        with the steps it spans and its fix, and how to accept it. With
        `diagram=True` the function's execution spine is appended."""
        from code_constraints.cli.explain import explain_issue

        cfg_dir, collected = _collect(roots, config_dir, source=source)
        wanted = key.strip().upper()
        issue = next((i for i in collected.issues if i.key.upper() == wanted), None)
        if issue is None:
            raise ToolError(f"no issue with key {key} is reported right now; run cdec_issues "
                            f"(a key from an old report may have been fixed)")
        return {
            "issue": _issue_json(issue),
            "explanation": explain_issue(issue, collected, cfg_dir, diagram=diagram,
                                         source=roots.path(source)),
        }

    def _model_named(name: str, source: str | None, lang: str | None,
                     config_dir: str | None) -> Project:
        """The model that a model name names, as `cdec design --from`."""
        from code_constraints import journal
        from code_constraints.core.provenance import stamp_snapshot

        if name == "code":
            # A design starts from this model, so it reads the folder of proposals.
            source_path, chosen, _ref, _cfg = _resolve_inputs(
                roots, source, lang, None, config_dir, step="proposals"
            )
            return stamp_snapshot(_parse(source_path, chosen))
        cfg_dir = roots.config_dir(config_dir)
        if name == "reference":
            try:
                path = load_project_config(cfg_dir).reference_path
            except ConfigError:
                path = cfg_dir / REFERENCE_FILENAME
        elif name.startswith("history:"):
            path = journal.model_path(cfg_dir, name.partition(":")[2])
        elif name.startswith(("snapshot:", "proposal:")):
            path = _timeline_call(lambda: timeline.model_file(cfg_dir, name))
        else:
            path = roots.require_file(name, what="model file")
        if not path.is_file():
            raise ToolError(f"no model at {_rel(roots, path)}")
        return _load_model(path)

    @mcp.tool()
    def cdec_design(
        out: str,
        start: str = "code",
        title: str = "",
        why: str = "",
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Start a design file: a copy of a model that records its starting point.

        `start` is `code` (the code of today), `reference`, `history:<entry id>`,
        `snapshot:<snapshot id>`, `proposal:<plan name>` or a model file. The design keeps `info.based_on` (that model, with its
        git commit), `info.rationale` (`why`) and `info.notes` (the reason per
        qualified name). Edit the file, then call `cdec_propose`.
        """
        from code_constraints.core.provenance import start_design, summary

        out_path = roots.path(out)
        assert out_path is not None
        project = _model_named(start, source, lang, config_dir)
        project.info = start_design(project.info, title=title, rationale=why)
        _save_model(project, out_path)
        return {"ok": True, "wrote": _rel(roots, out_path), "info": summary(project.info),
                "classes": _count_classes(project)}

    @mcp.tool()
    def cdec_info(
        model: str,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """What a model is: a snapshot or a design, its starting point and why.

        `model` takes the names of `cdec_design`. For a design, `distance` is how
        far the code of today is from it: classes to build, to change, and in the
        code but not planned. Writes nothing.
        """
        from dataclasses import asdict

        from code_constraints import journal
        from code_constraints.core.provenance import DESIGN, summary

        project = _model_named(model, source, lang, config_dir)
        meta = project.info
        distance = None
        if meta is not None and meta.kind == DESIGN and model != "code":
            try:
                distance = journal.distance(_model_named("code", source, lang, config_dir), project)
            except (ToolError, ValueError):
                distance = None  # No source tree resolves, or another language.
        return {"info": asdict(meta) if meta else None, "summary": summary(meta),
                "classes": _count_classes(project), "distance": distance}

    @mcp.tool()
    def cdec_convert(src: str, dest: str) -> dict[str, Any]:
        """Convert a model file between XMI 2.1 and editor JSON.

        `cdec_convert("model.xmi", "model.json")` gives you an editable version
        of a parsed architecture; converting back produces standard XMI again.
        """
        src_path = roots.require_file(src, what="source model")
        dest_path = roots.path(dest)
        assert dest_path is not None
        project = _load_model(src_path)
        _save_model(project, dest_path)
        return {
            "ok": True,
            "wrote": _rel(roots, dest_path),
            "classes": _count_classes(project),
        }

    @mcp.tool()
    def cdec_reference_set(
        model: str,
        reference: str | None = None,
        config_dir: str | None = None,
        title: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        """Promote an authored model file to be the project's target architecture.

        This is the "accept the proposal" step: after the user agrees to a design
        you proposed with `cdec_propose`, this writes it to the reference model,
        so `cdec_check` starts constraining development against it. Confirm with
        the user first — it changes what the whole project is gated on.

        This declares what the code *should become*. To record what it *is*
        instead, use `cdec_accept(what=["reference"])`.

        The project history records the model as a goal. Pass `title` (a short
        name for the goal) and `note` (why the user chose it), so the history
        tells the story of the decision. The reference becomes a design: a
        design file keeps its id and starting point, and `title` and `note`
        replace its title and rationale.
        """
        model_path = roots.require_file(model, what="model file")
        cfg_dir = roots.config_dir(config_dir)
        ref_path = roots.path(reference)
        if ref_path is None:
            try:
                ref_path = load_project_config(cfg_dir).reference_path
            except ConfigError:
                ref_path = cfg_dir / REFERENCE_FILENAME

        from code_constraints.core.provenance import declare_goal, summary

        project = _load_model(model_path)
        try:
            code: Source | None = load_project_config(cfg_dir).source_for("proposals")
        except ConfigError:
            code = None
        project.info = declare_goal(project.info, code, title, note)
        _save_model(project, ref_path)
        out: dict[str, Any] = {
            "ok": True,
            "reference": _rel(roots, ref_path),
            "from": _rel(roots, model_path),
            "classes": _count_classes(project),
            "info": summary(project.info),
        }
        if (cfg_dir / RULES_FILENAME).is_file():
            goal_title = project.info.title or f"Goal: {model_path.stem}"
            _record_history(
                cfg_dir, "goal", goal_title, ref_path, note or project.info.rationale, out
            )
        settled = proposals.settle(cfg_dir, model_path)
        if settled is not None:
            out["proposal_reviewed"] = settled.name
        return out

    @mcp.tool()
    def cdec_propose(
        model: str,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
        against: Literal["source", "reference", "none"] = "source",
        focus: list[str] | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        start_viewer: bool = True,
    ) -> dict[str, Any]:
        """Put a proposed architecture up for review, diffed against the code.

        The design-review loop: write a model `.json`, propose it, and the user
        sees green for "still to build" and red for "to be removed". Re-proposing
        after an edit refreshes the already-open tab in place — no new tabs — so
        iterate by calling this repeatedly with the same `model`. `focus` pre-
        filters the diagram to the given qualified class names.

        The model is saved in `.cdec/proposals/`, and the project in `cdec ui`
        shows that it waits for a review. With `start_viewer=False` and no
        viewer, the tool stops there and returns no URL.

        Returns the viewer URL when a viewer runs; give it to the user so they
        can look at it. To open the browser on the proposal and ask for comments,
        call `cdec_show` next, with `model="proposal:<plan>"` in its steps
        (`plan` is in the result). When the design is agreed, lock it with
        `cdec_reference_set`.
        """
        from code_constraints.core.editor_io import project_to_json

        model_path = roots.require_file(model, what="model file")
        source_path, chosen, ref_path, cfg_dir = _resolve_inputs(
            roots, source, lang, None, config_dir, step="proposals"
        )
        if against == "reference" and not ref_path.is_file():
            raise ToolError(f"reference model not found: {_rel(roots, ref_path)}")
        proposal = _load_model(model_path)
        base_url = f"http://{host}:{port}"
        focus_list = [f.strip() for f in (focus or []) if f.strip()]
        focus_q = quote(",".join(focus_list)) if focus_list else ""
        saved = proposals.save(
            proposals.home(cfg_dir, source_path.root), model_path, proposal,
            against=against, focus=focus_list,
        )

        started = False
        if not client.server_alive(base_url):
            if not start_viewer:
                return {
                    "ok": True,
                    "url": None,
                    "saved": _rel(roots, saved.path),
                    "plan": saved.name,
                    "against": against,
                    "focus": focus_list,
                    "viewer_started": False,
                    "note": "No viewer runs. The project shows this proposal for review "
                            "when the user opens it in `cdec ui`. To show it now, call "
                            f"cdec_show with a step that has model='proposal:{saved.name}'.",
                }
            started = _ensure_viewer(roots, host, port)

        try:
            info = client.http_json(
                "POST", f"{base_url}/api/projects",
                _registration(cfg_dir, source_path, chosen, source is not None),
            )
            result = client.http_json(
                "POST",
                f"{base_url}/api/projects/{info['id']}/proposal"
                f"?against={against}&focus={focus_q}",
                project_to_json(proposal),
            )
        except RuntimeError as exc:
            raise ToolError(f"pushing the proposal failed: {exc}") from exc

        url = (
            f"{base_url}/?xmi={result['id']}&project={result['project_id']}"
            f"&path={quote(f'proposal: {model_path.name}')}&lang={chosen}&proposal=1"
            + (f"&focus={focus_q}" if focus_q else "")
        )
        return {
            "ok": True,
            "url": url,
            "saved": _rel(roots, saved.path),
            "plan": saved.name,
            "seq": result["seq"],
            "against": against,
            "focus": focus_list,
            "viewer_started": started,
            "note": (
                "Share this URL with the user. Re-proposing the same model refreshes "
                "an open tab in place. When agreed, call cdec_reference_set."
                if result["seq"] == 1
                else "An open viewer tab refreshed automatically."
            ),
        }

    # ------------------------------------------------------------- the review

    def _viewer_project(config_dir: str | None) -> dict[str, Any]:
        source_path, chosen, _, cfg_dir = _resolve_inputs(roots, None, None, None, config_dir)
        return _registration(cfg_dir, source_path, chosen)

    @mcp.tool()
    def cdec_show(
        title: str,
        steps: list[ReviewStep],
        step: int = 0,
        replaces: str = "",
        config_dir: str | None = None,
        open_browser: bool = True,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> dict[str, Any]:
        """Walk the user through a design in the browser, as one story in steps.

        Use it when you talk with the user about a design, a refactor or how the
        code works. The page shows one step at a time: the story on the left, the
        diagram on the right. `note` is the story: a text, or a list of texts and
        extracts of the source in the order that the user reads them.

        Write for a person who does not know this code:
        - Context first: what the code does today, with its code, then the problem,
          then the changes part by part, then one real case through the new parts,
          then the cost and what is open.
        - The exact name of each class, method and field, in backticks:
          `ChaseHandler`, never "the chase handler". A name that is also in
          `highlight` or in a `mark` has one colour in all three places.
        - For each thing that goes away: what it did, why it goes, and what does its
          work now. For each new one: what it is for, and who uses it.
        - Grow the diagram: start with a small `focus`, and add the classes (or only
          `pkg.Class.member`) when the text gets to them. One step is one part of
          the story, not one class and not all the changes.
        - As many steps as the story needs. Short paragraphs, sentences of 20 words.
        The user answers the whole and not each step: do not ask to agree with a step.
        On the last page the user also approves or dismisses the proposal that the
        steps show. `cdec_comments` returns it in `decisions`.

        For a redesign, save the proposal first with `cdec_propose(model=...,
        start_viewer=False)`, then show it here:

          steps=[
            {"diagram": "class", "model": "proposal:target.json",
             "focus": ["billing.Invoice.settle", "billing.TaxPolicy"],
             "highlight": ["billing.TaxPolicy", "billing.Invoice.settle"],
             "title": "The rate gets an owner",
             "note": [
               "`Invoice.settle` computes the amount to pay. It knows the tax rate:",
               {"symbol": "billing.Invoice.settle", "mark": ["amount * 1.21"]},
               "The rate in `amount * 1.21` changes by region, and the invoice does "
               "not. `TaxPolicy` is new, and it holds the rate. The plan is:",
               # Planned code: `text`, with the `file` that will hold it.
               {"symbol": "billing.Invoice.settle", "file": "src/billing.py",
                "text": "return amount * self.tax.rate(region)",
                "mark": ["self.tax.rate(region)"]},
               "`self.tax.rate(region)` takes the place of the number."]},
            # No `diagram`: stay on the one before.
            {"highlight": ["Invoice -> TaxPolicy"], "title": "Invoice asks",
             "note": "`TaxPolicy` does not know `Invoice`, so a test needs no invoice."},
            {"diagram": "sequence", "model": "proposal:target.json",
             "target": "Checkout", "note": "The planned order of the calls."},
            {"diagram": "spine", "target": "billing.Invoice.settle",
             "note": "What `settle` does today."},
            # The map of the design: a package in `focus` is one box.
            {"diagram": "components", "model": "proposal:target.json",
             "focus": ["billing.Invoice", "billing.TaxPolicy", "shop", "reports"],
             "highlight": ["Invoice -> TaxPolicy", "shop"],
             "title": "Only billing knows the rate",
             "note": "`shop` still talks to `Invoice` only. `TaxPolicy` stays in billing."},
            # No diagram at all: the story has the full width.
            {"diagram": "code", "note": ["The call goes to one place.",
              {"symbol": "billing.Shop.pay", "mark": ["invoice.settle(x) -> Invoice.settle"]},
              {"symbol": "billing.Invoice.settle"}]},
          ]

        A proposal compares with the code unless you set `against`: green is
        still to build, red is to be removed.

        Show how the design fits in the system with `components`: near the start for
        today (`model: code`, `lines: structure`), and again for the proposal. In
        `focus`, name the classes that change and the packages around them. 5 to 12
        boxes are easy to read. `highlight` the boxes and lines that the note is about.

        To go on with the same discussion, call again with the same `title`: the
        open tab refreshes in place, the user stays on their step, and the
        comments stay with their steps (by the `title` of the step).
        `step` (from 1) moves the user to that step. A new `title` starts a new
        review. Call again after you change code that a step shows.

        Read the earlier decisions about the subject first (`cdec_walkthroughs`).
        `see` in a step names the ones that the note builds on, and `replaces`
        names the saved walkthrough whose decision this one changes. When the user
        is happy with the result, keep it with `cdec_walkthrough_save`.

        Each step is checked. One fault refuses the call and names what exists, so
        the user never sees a diagram that is not there. Correct the `warnings` and
        call again: they name what a reader cannot follow. One warning is advice
        only: a class step with mostly "uses" lines can be clearer as a sequence, a
        spine or a components diagram. Keep the class diagram when the reader needs
        the classes themselves. Also returns the `url`,
        `tab_opened` / `tab_updated`, and the comments that the user wrote so far.
        """
        registration = _viewer_project(config_dir)
        _ensure_viewer(roots, host, port)
        try:
            result = client.show(
                f"http://{host}:{port}", registration,
                {
                    # What the agent did not give: a step with no diagram stays on the last one.
                    "title": title, "steps": [s.model_dump(exclude_unset=True) for s in steps],
                    "step": step, "browser": open_browser, "replaces": replaces,
                },
            )
        except RuntimeError as exc:
            raise ToolError(f"nothing was shown: {exc}") from exc
        seen = result["tab_opened"] or result["tab_updated"]
        result["note"] = (
            "The user sees the review in the browser. Ask for their view, then end your turn, "
            "or wait with cdec_comments(wait_seconds=...)."
            if seen else "No browser tab shows it. Give the URL to the user."
        )
        return result

    @mcp.tool()
    def cdec_comments(
        wait_seconds: int = 0,
        config_dir: str | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> dict[str, Any]:
        """Read the comments that the user wrote on the diagrams of `cdec_show`.

        Call it when the user says that they commented, and before you change a
        proposal that is in review. Each comment has its step, the classes and the
        lines of code (`file:12-14`) that the user selected (`about`) and `new`: true when you did not read it yet.
        Step 0 is the whole walkthrough.

        With `wait_seconds` (at most 600) the call returns when the user selects
        "Send to the agent", or with `timed_out` after that time. Keep it below the tool
        timeout of your harness; 50 is safe everywhere. Do not loop on it: after
        one time-out, end your turn and let the user answer in the chat.

        `sent` is true when the user sent the answers. That ends a round of the
        discussion. It is not an approval. `decisions` has the approval: the plan
        (`proposal:<plan>`) with "accepted" or "dismissed". It is recorded already:
        an accepted plan is the goal, so do not call cdec_reference_set or
        cdec_plan_review for it. With no entry, the plan still waits. When the user
        approves it later in the chat, call cdec_plan_review(decision="accepted"):
        else the project shows for ever that it waits for a review.
        The viewer that `cdec_show` started stops then, and this tool still reads the
        comments. The next `cdec_show` starts a new one.
        """
        registration = _viewer_project(config_dir)
        try:
            return client.comments(
                f"http://{host}:{port}", registration, max(0, min(wait_seconds, 600)),
                roots.project_root,
            )
        except RuntimeError as exc:
            raise ToolError(f"could not read the comments: {exc}") from exc

    @mcp.tool()
    def cdec_walkthroughs(
        text: str = "", id: str = "", config_dir: str | None = None
    ) -> dict[str, Any]:
        """The saved walkthroughs of the project: why it is the way it is.

        Each one is an explanation that the user validated: the reasons, the
        rejected alternatives, the code at that time, what the user answered, and the
        commit that it belongs to. Read them before you explain or change a part of the code, and do
        not propose again what a decision rejected.

        `text` keeps the ones with all these words, for example a class or a file.
        `id` returns one in full. `replaced_by` names a later walkthrough that
        changed the decision: the older one is history then. The code in it is the code
        of `commit`, and the code of today can be different. Reads the files only.
        """
        from dataclasses import asdict

        from code_constraints import walkthroughs

        cfg_dir = roots.config_dir(config_dir)
        every = walkthroughs.listing(cfg_dir)
        later = {w.replaces: w.id for w in reversed(every) if w.replaces}
        if id:
            item = walkthroughs.find(cfg_dir, id)
            if item is None:
                raise ToolError(f"no walkthrough {id!r}. Saved: {', '.join(w.id for w in every) or 'none'}")
            return {**asdict(item), "replaced_by": later.get(item.id, "")}
        return {"walkthroughs": [
            {"id": w.id, "title": w.title, "created": w.created, "author": w.author,
             "commit": w.commit, "steps": [s.get("title", "") for s in w.steps],
             "replaces": w.replaces, "replaced_by": later.get(w.id, ""),
             "file": str(walkthroughs.path_of(cfg_dir, w.id))}
            for w in walkthroughs.listing(cfg_dir, text)
        ]}

    @mcp.tool()
    def cdec_walkthrough_save(
        config_dir: str | None = None, host: str = "127.0.0.1", port: int = 8765
    ) -> dict[str, Any]:
        """Save the walkthrough that the viewer shows as documentation.

        Call it when the user is happy with the explanation and wants to keep it.
        It writes one file to `.cdec/walkthroughs/`: the text, the answers of the user
        and the code as the user saw it. A diagram is not copied: each step names a
        full model (a snapshot of the code, or a plan) and what to show of it. Code with
        no snapshot gets one on the Timeline. A later change of the code does not
        change the document. Commit the `files`: the walkthrough and its models.

        `commit` is the one that git is on: the version of the project that the
        document belongs to. `differs` names the files that have other code in that
        commit. Then ask the user to commit the code first, and call again. A second
        save of the same discussion replaces the file.
        """
        registration = _viewer_project(config_dir)
        started = _ensure_viewer(roots, host, port)
        try:
            result = client.save(f"http://{host}:{port}", registration, started)
        except RuntimeError as exc:
            raise ToolError(f"nothing was saved: {exc}") from exc
        result.pop("review")
        return result

    @mcp.tool()
    def cdec_walkthrough_open(
        id: str,
        step: int = 1,
        config_dir: str | None = None,
        open_browser: bool = True,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> dict[str, Any]:
        """Open a saved walkthrough for the user, in a new browser tab.

        It shows the text, the code and the diagrams of the time of the save. The
        review of today stays. Use it when the user asks why something is the way it
        is, or wants to see a decision again.
        """
        registration = _viewer_project(config_dir)
        _ensure_viewer(roots, host, port)
        try:
            result = client.open_saved(
                f"http://{host}:{port}", registration, id, max(1, step), open_browser
            )
        except RuntimeError as exc:
            raise ToolError(f"nothing was opened: {exc}") from exc
        return result

    # ----------------------------------------------------------- the timeline

    def _goal_source(cfg_dir: Path) -> Source | None:
        try:
            return load_project_config(cfg_dir).source_for("proposals")
        except ConfigError:
            return None

    @mcp.tool()
    def cdec_timeline(config_dir: str | None = None) -> dict[str, Any]:
        """The Timeline: the snapshots (oldest first), the plans, the lock and the hook.

        A snapshot is a model of the code that the project kept, in
        `.cdec/snapshots/`. A plan is a proposal: `base` is the snapshot that it
        starts from, `merged` the snapshot where the code reached it. The
        `locked_plan` is the goal that the rule `locked-plan` holds the code to.
        Writes nothing.
        """
        cfg_dir = roots.config_dir(config_dir)
        out = timeline.as_json(timeline.state(cfg_dir))
        out["locked_plan"] = next((p["name"] for p in out["plans"] if p["locked"]), None)
        return out

    @mcp.tool()
    def cdec_snapshot_take(
        name: str = "",
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Parse the code and add its model to the snapshot collection.

        Take one when a step of the work is complete. Nothing is written when the
        newest snapshot has the same structure. When the code matches the locked
        plan, the plan ends at this snapshot (`converged`) and the rule
        `locked-plan` goes.
        """
        from dataclasses import asdict

        source_path, chosen, _ref, cfg_dir = _resolve_inputs(
            roots, source, lang, None, config_dir, step="snapshots"
        )
        model = _parse(source_path, chosen)
        snap, created, converged = _timeline_call(lambda: timeline.take_snapshot(cfg_dir, model, name))
        return {"ok": True, "snapshot": asdict(snap), "created": created,
                "converged": converged or None}

    @mcp.tool()
    def cdec_snapshot_edit(
        action: Literal["rename", "delete", "epoch"],
        snapshot: str = "",
        name: str = "",
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Rename or delete a snapshot, or start the Timeline at it.

          "rename" gives `snapshot` the new `name`.
          "delete" deletes `snapshot`. A plan that starts or ends in it falls
                   back to the line. Ask the user first.
          "epoch"  starts the Timeline at `snapshot`; "" starts it at the oldest.
                   The older snapshots stay in the collection.
        """
        cfg_dir = roots.config_dir(config_dir)
        if action != "epoch" and not snapshot:
            raise ToolError(f"`snapshot` is required for {action}")
        if action == "rename":
            _timeline_call(lambda: timeline.rename_snapshot(cfg_dir, snapshot, name))
        elif action == "delete":
            _timeline_call(lambda: timeline.delete_snapshot(cfg_dir, snapshot))
        else:
            _timeline_call(lambda: timeline.set_epoch(cfg_dir, snapshot))
        return {"ok": True, "action": action, "snapshot": snapshot}

    @mcp.tool()
    def cdec_timeline_rollback(
        snapshot: str, reference: bool = False, config_dir: str | None = None
    ) -> dict[str, Any]:
        """Go back to a snapshot: delete every snapshot after it.

        Ask the user first: the deleted snapshots do not come back. The code does
        not change. With `reference=True` the snapshot also becomes the
        reference model.
        """
        cfg_dir = roots.config_dir(config_dir)
        gone = _timeline_call(lambda: timeline.rollback(cfg_dir, snapshot, reference=reference))
        return {"ok": True, "deleted": gone, "reference": reference}

    @mcp.tool()
    def cdec_timeline_restart(
        keep_plans: bool = False,
        clear_log: bool = False,
        source: str | None = None,
        lang: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Start the tracking again: delete every snapshot, and every plan unless
        `keep_plans`. `clear_log` also deletes the decision log (`.cdec/history/`).

        Ask the user first. The code of today becomes the first snapshot. The
        reference and the rules stay.
        """
        from dataclasses import asdict

        source_path, chosen, _ref, cfg_dir = _resolve_inputs(
            roots, source, lang, None, config_dir, step="snapshots"
        )
        model = _parse(source_path, chosen)
        snap = _timeline_call(
            lambda: timeline.restart(cfg_dir, model, plans=not keep_plans, log=clear_log)
        )
        return {"ok": True, "snapshot": asdict(snap)}

    @mcp.tool()
    def cdec_plan_edit(
        plan: str,
        base: str | None = None,
        merged: str | None = None,
        title: str | None = None,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Move the start (`base`) or the end (`merged`) of a plan to a snapshot id,
        or rename the plan (`title`). "" removes `base` or `merged`; None keeps it.

        `plan` is a name from `cdec_timeline` (or the `plan` that `cdec_propose`
        returns).
        """
        cfg_dir = roots.config_dir(config_dir)
        item = _timeline_call(
            lambda: timeline.edit_plan(cfg_dir, plan, base=base, merged=merged, title=title)
        )
        return {"ok": True, "plan": _plan_json(item)}

    @mcp.tool()
    def cdec_plan_review(
        plan: str,
        decision: Literal["accepted", "dismissed"],
        title: str = "",
        note: str = "",
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Decide on a plan that waits for a review. Only with the user's decision.

        "accepted" makes the plan the goal, as `cdec_reference_set` does, with no
        lock. "dismissed" only files it. Both move the plan to
        `.cdec/proposals/reviewed/`, so its name gets the `reviewed/` prefix.
        """
        cfg_dir = roots.config_dir(config_dir)
        item = _timeline_call(lambda: timeline.review(
            cfg_dir, plan, decision, title=title, note=note, code=_goal_source(cfg_dir)
        ))
        return {"ok": True, "plan": _plan_json(item)}

    @mcp.tool()
    def cdec_plan_delete(plan: str, config_dir: str | None = None) -> dict[str, Any]:
        """Delete a plan. The lock of a locked plan goes with it; the goal stays.
        Ask the user first."""
        cfg_dir = roots.config_dir(config_dir)
        item = _timeline_call(lambda: timeline.delete_plan(cfg_dir, plan))
        return {"ok": True, "deleted": item.name, "was_locked": item.locked}

    @mcp.tool()
    def cdec_plan_lock(
        plan: str,
        title: str = "",
        note: str = "",
        hook: bool = True,
        config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Lock a plan, so that `cdec_check` fails until the code matches it.

        Only when the user asks: it changes what the whole project is gated on.
        The plan becomes the goal in the reference model, the rule `locked-plan`
        joins rules.yaml, a waiting plan is accepted, and a plan that was locked
        before is unlocked. With `hook`, a Stop hook in
        `.claude/settings.local.json` makes Claude Code run `cdec check` before
        it ends a turn. The plan decides every class, its kind, its bases and
        its members; the code may add members.
        """
        cfg_dir = roots.config_dir(config_dir)
        item = _timeline_call(lambda: timeline.lock_plan(
            cfg_dir, plan, title=title, note=note, hook=hook, code=_goal_source(cfg_dir)
        ))
        return {"ok": True, "plan": _plan_json(item), "rule": timeline.LOCK_RULE_ID,
                "hook": timeline.state(cfg_dir).hook}

    @mcp.tool()
    def cdec_plan_unlock(plan: str, config_dir: str | None = None) -> dict[str, Any]:
        """Unlock a plan. Only when the user asks. The rule `locked-plan` goes;
        the plan stays the goal and the Stop hook stays."""
        cfg_dir = roots.config_dir(config_dir)
        item = _timeline_call(lambda: timeline.unlock_plan(cfg_dir, plan))
        return {"ok": True, "plan": _plan_json(item)}

    @mcp.tool()
    def cdec_agent_hook(on: bool, config_dir: str | None = None) -> dict[str, Any]:
        """Add (`on=True`) or remove the Stop hook that runs `cdec check` before
        Claude Code ends a turn. Only when the user asks.

        The hook is in `.claude/settings.local.json` next to `.cdec/`. Do not
        commit that file: the command names the Python of this install.
        """
        from code_constraints import agent_hook

        # One hook for the project: it checks every codebase.
        cfg_dir = roots.config_dir(config_dir) if config_dir else roots.project_root / ".cdec"
        _timeline_call(lambda: timeline.set_hook(cfg_dir, on))
        return {"ok": True, "hook": timeline.state(cfg_dir).hook,
                "settings": _rel(roots, codebases.project_root(cfg_dir) / agent_hook.SETTINGS)}

    return mcp


def _timeline_summary(cfg_dir: Path) -> dict[str, Any]:
    """The Timeline in three facts, for `cdec_status`."""
    state = timeline.state(cfg_dir)
    return {
        "snapshots": len(state.snapshots),
        "plans": len(state.plans),
        "locked_plan": next((p.name for p in state.plans if p.locked), None),
        "hook": state.hook,
    }


# --------------------------------------------------------------------------
# small stdlib helpers (kept module-level so they're unit-testable)
# --------------------------------------------------------------------------

def _package_version() -> str:
    """The installed distribution version, reported in the MCP handshake."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("code-constraints")
    except PackageNotFoundError:  # running from a source tree, not installed
        return "0+unknown"


def _load_store(config_dir: Path) -> Any:
    from code_constraints.waivers import load_waivers
    from code_constraints.waivers.store import WaiverFileError

    try:
        return load_waivers(config_dir)
    except WaiverFileError as exc:
        raise ToolError(str(exc)) from exc
