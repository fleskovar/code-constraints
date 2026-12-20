"""Dispatcher for the implementation-conformance engine (Engine B).

This re-parses the current source independently and inspects method bodies. It
never consults the reference model or the diff metadata (that is Engine A).
Findings are filtered against the exceptions ledger by the *caller* (the
`tag-conformance` rule), so the engine itself stays a pure function of the
source.

Per-language body analysis (`no-instantiation`, `factory`, `immutable`) lives in
the language packages' `conformance` modules. The `sealed` check is structural
and cross-file, so it's evaluated here against the parsed `Project` model.
"""

from __future__ import annotations

from pathlib import Path

from code_constraints.core.associations import base_name
from code_constraints.core.model import Project
from code_constraints.core.sources import Source, SourceTree
from code_constraints.enforce.model import Finding

SEALED_RULE = "sealed"


#: `tag-conformance` `analysis:` values. `heuristic` is today's behaviour;
#: `effects` delegates four tags to the effects engine (proposal 4.5).
ANALYSES = ("heuristic", "effects")


def enforce(
    root: str | Source,
    lang: str,
    *,
    analysis: str = "heuristic",
    config_dir: Path | None = None,
) -> list[Finding]:
    """Run the conformance analyzers.

    With `analysis="effects"` and a language that has an effects walker, the
    `immutable`, `no-side-effects`, `factory` and `no-instantiation` tags are
    checked through effect summaries instead of the name-based heuristics. The
    `pure` and `effects` tags exist only there, so they are checked through
    effect summaries whenever they are used, whatever the analysis mode.
    """
    if analysis not in ANALYSES:
        raise ValueError(f"analysis must be one of {', '.join(ANALYSES)}; got {analysis!r}")
    from code_constraints import backend

    if backend.uses_odin(root):
        return _enforce_heuristic(root, lang)
    from code_constraints.core.traits import views

    tree = SourceTree.of(root)
    project = _parse(tree, lang, config_dir)
    # A trait that the code and rules.yaml declare differently is checked both
    # ways (one view each), so a conflict never lets anything through.
    found: list[Finding] = []
    for view in views(project):
        found.extend(_enforce_project(tree, lang, view, analysis, config_dir))
    return _unique(found)


def _unique(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str]] = set()
    out: list[Finding] = []
    for f in findings:
        key = (f.rule, f.qualified_name, f.detail)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def _enforce_project(
    root_path: SourceTree, lang: str, project: Project, analysis: str, config_dir: Path | None
) -> list[Finding]:
    findings = _heuristic_findings(root_path, lang, project)
    from code_constraints.effects import EFFECT_LANGUAGES

    if lang not in EFFECT_LANGUAGES:
        return findings
    from code_constraints.effects.conformance import DELEGATED, has_effect_tags, tag_findings

    delegated = analysis == "effects"
    from code_constraints.core.traits import declares_function_traits
    from code_constraints.effects.conformance import EFFECT_TAGS

    if (
        not delegated
        and not has_effect_tags(project)
        and not _free_function_tags(root_path, lang)
        and not declares_function_traits(project, set(EFFECT_TAGS))
    ):
        return findings
    from code_constraints.effects import build_behaviour

    model = build_behaviour(root_path, lang, project, config_dir)
    if delegated:
        findings = [f for f in findings if f.rule not in DELEGATED]
        findings = [f for f in findings if f.rule != "stateless"]
        findings.extend(_check_stateless(root_path, lang, project, model=model))
    findings.extend(tag_findings(model, project, delegated=delegated))
    return findings


def _free_function_tags(root: SourceTree, lang: str) -> bool:
    """TypeScript free functions are not in the UML model, so a tag on one
    (`//@cdec spine`) is found by a cheap scan of the sources."""
    if lang != "typescript":
        return False
    from code_constraints.effects.conformance import EFFECT_TAGS

    marks = tuple(f"@cdec {t}" for t in EFFECT_TAGS)
    for path, _, _ in root.files(".ts"):
        if "node_modules" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(m in text for m in marks):
            return True
    return False


def _enforce_heuristic(root: str | Source, lang: str) -> list[Finding]:
    from code_constraints import backend

    if backend.uses_odin(root):
        # `backend: odin` in rules.yaml: the compiled port analyzes the bodies.
        try:
            found: list[Finding] = backend.odin_findings(root, lang)
        except backend.EngineError as exc:
            raise ValueError(str(exc)) from exc
        return found
    tree = SourceTree.of(root)
    return _heuristic_findings(tree, lang, _parse(tree, lang))


def _heuristic_findings(root_path: SourceTree, lang: str, project: Project) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_check_sealed(project))
    findings.extend(_analyze_bodies(root_path, lang, project))
    findings.extend(_check_stateless(root_path, lang, project))
    return findings


def _check_stateless(
    root: SourceTree, lang: str, project: Project, *, model: object | None = None
) -> list[Finding]:
    """`@stateless`: the attributes, the bodies and (deep) the held types. With
    a behaviour model, the writes come from effect summaries."""
    from code_constraints.enforce import stateless

    targets, findings = stateless.tagged_targets(project)
    findings.extend(
        stateless.check(
            root,
            lang,
            project,
            targets,
            analysis="effects" if model is not None else "heuristic",
            model=model,  # type: ignore[arg-type]
        )
    )
    return findings


def _check_sealed(project: Project) -> list[Finding]:
    """A `@sealed` class may not be subclassed.

    Tree-sitter / ast give us textual base names (not resolved qnames), so match
    a sealed class by short name against every other class's base list.
    """
    sealed_names: dict[str, object] = {
        cls.name: cls
        for cls in project.iter_classes()
        if any(r.name == SEALED_RULE for r in cls.rules)
    }
    if not sealed_names:
        return []
    findings: list[Finding] = []
    for cls in project.iter_classes():
        for base in cls.bases:
            short = base_name(base).rsplit(".", 1)[-1]  # `Base<T>` subclasses `Base`
            if short in sealed_names and short != cls.name:
                loc = cls.location
                findings.append(
                    Finding(
                        rule=SEALED_RULE,
                        qualified_name=cls.qualified_name,
                        message=(
                            f"'{cls.qualified_name}' subclasses sealed class "
                            f"'{short}'; sealed types may not be subclassed."
                        ),
                        detail=f"base:{short}",
                        file=loc.file if loc else "",
                        line=loc.start_line if loc else 0,
                    )
                )
    return findings


def _analyze_bodies(root: SourceTree, lang: str, project: Project) -> list[Finding]:
    if lang == "python":
        from code_constraints.python.conformance import analyze

        return analyze(root, project)
    if lang == "csharp":
        from code_constraints.csharp.conformance import analyze

        return analyze(root, project)
    if lang == "odin":
        from code_constraints.odin.conformance import analyze

        return analyze(root, project)
    if lang == "lua":
        from code_constraints.lua.conformance import analyze

        return analyze(root, project)
    if lang == "julia":
        from code_constraints.julia.conformance import analyze

        return analyze(root, project)
    # Other languages have no body analyzer yet.
    return []


def _parse(root: SourceTree, lang: str, config_dir: Path | None = None) -> Project:
    """The model of `root`, with the traits of its `rules.yaml` added."""
    from code_constraints.core.traits import overlay_source

    return overlay_source(_parse_code(root, lang), root, lang, config_dir)


def _parse_code(root: SourceTree, lang: str) -> Project:
    if lang == "python":
        from code_constraints.python import parse_project

        return parse_project(root)
    if lang == "csharp":
        from code_constraints.csharp import parse_project

        return parse_project(root)
    if lang == "typescript":
        from code_constraints.typescript import parse_project

        return parse_project(root)
    if lang == "svelte":
        from code_constraints.svelte import parse_project

        return parse_project(root)
    if lang == "odin":
        from code_constraints.odin import parse_project

        return parse_project(root)
    if lang == "lua":
        from code_constraints.lua import parse_project

        return parse_project(root)
    if lang == "julia":
        from code_constraints.julia import parse_project

        return parse_project(root)
    raise ValueError(f"unsupported language: {lang}")
