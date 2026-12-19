"""On-disk cache of the walkers' facts (proposal 4.4).

Lives in `.cdec/cache/behaviour/`, which `cdec init` gitignores. The key
covers everything the facts depend on: the walker version, the library rules,
the structural model (tier-1 resolution reads it) and every source file's
bytes. The summaries are recomputed from cached facts — the fixed point is cheap
next to parsing — so a hit is always exactly what a fresh run would produce.

The cache is an optimisation only: any error reading or writing it falls back
to a fresh walk. Set `CDEC_BEHAVIOUR_CACHE=0` to turn it off (the test suite
does, so case folders never grow a cache directory).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from code_constraints.core.sources import Source, SourceTree
from code_constraints.effects.model import (
    CallSite,
    Construction,
    DirectEffect,
    EscapeFact,
    FunctionFacts,
    Loc,
    Ref,
    StateRead,
    Unresolved,
)

if TYPE_CHECKING:
    from code_constraints.core.model import Project
    from code_constraints.effects.effects_file import EffectsConfig

CACHE_VERSION = 2
_SUFFIXES = {"python": (".py",), "csharp": (".cs",),
             "typescript": (".ts", ".tsx", ".mts", ".cts")}
_SKIP = {"__pycache__", ".venv", "venv", ".tox", "build", "dist", ".git", "bin", "obj",
         "node_modules", ".cdec_cache"}


def cache_dir(config_dir: Path | None) -> Path | None:
    if config_dir is None or os.environ.get("CDEC_BEHAVIOUR_CACHE", "1") in ("0", "false", "off"):
        return None
    # `.cdec/cache/` is gitignored by `cdec init` (scaffold.py).
    return Path(config_dir).resolve() / "cache" / "behaviour"


def cache_key(source: Source, language: str, library: EffectsConfig, project: Project) -> str:
    from code_constraints.csharp.effects import WALKER_VERSION as CS_VERSION
    from code_constraints.python.effects import WALKER_VERSION as PY_VERSION
    from code_constraints.typescript.effects import WALKER_VERSION as TS_VERSION

    h = hashlib.sha256()
    h.update(f"{CACHE_VERSION}|{language}|{PY_VERSION}|{CS_VERSION}|{TS_VERSION}|{library.digest}".encode())
    h.update(_analyzer_digest())
    for cls in sorted(project.iter_classes(), key=lambda c: c.qualified_name):
        h.update(cls.qualified_name.encode())
        h.update(repr((cls.kind, cls.bases, [(a.name, a.type, a.default) for a in cls.attributes],
                       [(o.name, o.return_type, o.is_abstract,
                         [(p.name, p.type) for p in o.parameters]) for o in cls.operations])
                      ).encode())
    for path, rel, module in SourceTree.of(source).files(*_SUFFIXES.get(language, ())):
        if not path.is_file() or any(part in _SKIP for part in module.parts):
            continue
        h.update(rel.as_posix().encode())
        if module != rel:
            h.update(module.as_posix().encode())  # it gives the package name
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()[:32]


_ANALYZER_DIGEST: bytes | None = None


def _analyzer_digest() -> bytes:
    """The analyzer's own source, so an upgrade (or an edit in a development
    checkout) never serves facts that the current walkers would not produce,
    even if nobody bumped `WALKER_VERSION`."""
    global _ANALYZER_DIGEST
    if _ANALYZER_DIGEST is None:
        import code_constraints

        pkg = Path(code_constraints.__file__).parent
        h = hashlib.sha256()
        files = [*sorted((pkg / "effects").glob("*.py")),
                 pkg / "python" / "effects.py", pkg / "csharp" / "effects.py",
                 pkg / "typescript" / "effects.py"]
        for f in files:
            try:
                h.update(f.read_bytes())
            except OSError:
                continue
        _ANALYZER_DIGEST = h.digest()
    return _ANALYZER_DIGEST


def load(
    config_dir: Path | None, key: str
) -> tuple[dict[str, FunctionFacts], list[Unresolved], dict[str, Any]] | None:
    folder = cache_dir(config_dir)
    if folder is None:
        return None
    path = folder / f"{key}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        facts = {qn: _facts_from(d) for qn, d in raw["facts"].items()}
        unresolved = [Unresolved(**u) for u in raw["unresolved"]]
        env_state = {"functions": dict(raw.get("functions") or {}),
                     "field_hints": dict(raw.get("field_hints") or {})}
        return facts, unresolved, env_state
    except (OSError, ValueError, KeyError, TypeError):
        return None


def store(
    config_dir: Path | None,
    key: str,
    facts: dict[str, FunctionFacts],
    unresolved: list[Unresolved],
    functions: dict[str, str],
    field_hints: dict[str, dict[str, str]] | None = None,
) -> None:
    folder = cache_dir(config_dir)
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.json"):
            old.unlink()  # one entry per tree: keep the folder from growing
        payload = {
            "version": CACHE_VERSION,
            "facts": {qn: _facts_to(f) for qn, f in facts.items()},
            "unresolved": [asdict(u) for u in unresolved],
            "functions": functions,
            "field_hints": field_hints or {},
        }
        (folder / f"{key}.json").write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        return


def _facts_to(f: FunctionFacts) -> dict[str, Any]:
    d = asdict(f)
    d["retains"] = sorted(f.retains)
    return d


def _ref(d: dict[str, Any]) -> Ref:
    return Ref(**d)


def _loc(d: dict[str, Any] | None) -> Loc | None:
    return Loc(**d) if d else None


def _facts_from(d: dict[str, Any]) -> FunctionFacts:
    f = FunctionFacts(
        qn=d["qn"], name=d["name"], owner=d["owner"], file=d["file"], line=d["line"],
        language=d["language"],
        params=[tuple(p) for p in d["params"]],
        returns_type=d["returns_type"], is_static=d["is_static"],
        is_constructor=d["is_constructor"], flavor=d["flavor"],
        tags=d["tags"], tag_args=d["tag_args"],
    )
    f.direct = [DirectEffect(**{**e, "loc": _loc(e["loc"])}) for e in d["direct"]]
    f.calls = [
        CallSite(**{**c, "receiver": _ref(c["receiver"]),
                    "args": [_ref(a) for a in c["args"]],
                    "kwargs": {k: _ref(v) for k, v in c["kwargs"].items()}})
        for c in d["calls"]
    ]
    f.constructions = [Construction(**c) for c in d["constructions"]]
    f.escapes = [EscapeFact(**e) for e in d["escapes"]]
    f.reads = [StateRead(**r) for r in d["reads"]]
    f.returns = [_ref(r) for r in d["returns"]]
    f.retains = set(d["retains"])
    f.passes = [tuple(p) for p in d["passes"]]
    return f
