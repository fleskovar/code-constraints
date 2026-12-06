"""`.cdec/effects.yaml` — the library effect rules (spec 12, proposal 4.4).

The only place knowledge about third-party code lives. Every `?` badge in a
diagram is a missing entry here. Shape::

    version: 1
    packs: [sqlalchemy, httpx]        # starter packs to include (effects/starters.py)
    defaults: true                    # include the standard-library packs (default)
    python:
      "myapp.infra.Mailer.send": { effects: [E], lane: mail, lane_kind: queue }
    csharp:
      "Game.SceneManager.TryGetEntity": { effects: [R], lane: entities, target: "entities[{arg0}]" }
    resources:
      db: { shared: true, guarantee: READ COMMITTED }
    multiplicity:
      "WalletService.debit": N

Entries in the file win over packs; among matching patterns the most specific
wins: fewest wildcards, then the longest pattern (spec 12.1).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from code_constraints.effects.starters import DEFAULT_PACKS, PACKS

EFFECTS_FILENAME = "effects.yaml"

#: Fields a rule may carry (spec 12.2, plus `publishes` from 18.7).
RULE_FIELDS = frozenset({
    "lane", "lane_kind", "effects", "target", "step", "async", "join", "creates",
    "pure", "ignore", "mutates_receiver", "sql", "guard", "role", "strength",
    "atomic", "cas", "idempotent", "validator", "resume", "context", "publishes",
    "unordered", "returns",
})
_KINDS = frozenset({"R", "W", "M", "E", "N"})


class EffectsFileError(ValueError):
    """`.cdec/effects.yaml` exists but can't be interpreted."""


@dataclass(frozen=True)
class LibraryRule:
    pattern: str
    spec: dict[str, Any]
    source: str  # "effects.yaml" or the pack name

    @property
    def effects(self) -> list[str]:
        return [str(e) for e in self.spec.get("effects") or []]

    @property
    def lane(self) -> str:
        return str(self.spec.get("lane") or "")

    @property
    def lane_kind(self) -> str:
        return str(self.spec.get("lane_kind") or "resource")

    def flag(self, name: str) -> bool:
        return bool(self.spec.get(name))


@dataclass
class EffectsConfig:
    """The resolved library rules for one language, plus resources and multiplicity."""

    language: str
    rules: list[LibraryRule] = field(default_factory=list)
    resources: dict[str, dict[str, Any]] = field(default_factory=dict)
    multiplicity: dict[str, str] = field(default_factory=dict)
    packs: list[str] = field(default_factory=list)
    digest: str = ""

    def match(self, *targets: str) -> LibraryRule | None:
        """The most specific rule matching any of `targets` (spec 12.1).

        Precedence: entries of the project file before packs; then fewest
        wildcards; then the longest pattern."""
        best: tuple[tuple[int, int, int], LibraryRule] | None = None
        for target in targets:
            if not target:
                continue
            for rule in self.rules:
                if not fnmatch.fnmatchcase(target, rule.pattern):
                    continue
                rank = (
                    0 if rule.source == EFFECTS_FILENAME else 1,
                    rule.pattern.count("*") + rule.pattern.count("?"),
                    -len(rule.pattern),
                )
                if best is None or rank < best[0]:
                    best = (rank, rule)
        return best[1] if best else None

    def multiplicity_of(self, qn: str) -> str:
        for pattern, value in self.multiplicity.items():
            if qn == pattern or qn.endswith("." + pattern) or fnmatch.fnmatchcase(qn, pattern):
                return value
        return ""


def load_effects_config(config_dir: Path | None, language: str) -> EffectsConfig:
    """Read `.cdec/effects.yaml` (optional) and merge the packs for `language`."""
    raw: dict[str, Any] = {}
    if config_dir is not None:
        path = config_dir / EFFECTS_FILENAME
        if path.is_file():
            try:
                loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError as exc:
                raise EffectsFileError(f"{path}: not valid YAML ({exc})") from exc
            if not isinstance(loaded, dict):
                raise EffectsFileError(f"{path}: top-level must be a mapping")
            raw = loaded
    return build_effects_config(raw, language)


def build_effects_config(raw: dict[str, Any], language: str) -> EffectsConfig:
    packs: list[str] = []
    if raw.get("defaults", True):
        packs.extend(DEFAULT_PACKS)
    requested = raw.get("packs") or []
    if not isinstance(requested, list):
        raise EffectsFileError(f"{EFFECTS_FILENAME}: 'packs' must be a list")
    for name in requested:
        if str(name) not in PACKS:
            raise EffectsFileError(
                f"{EFFECTS_FILENAME}: unknown pack {name!r}. Known packs: "
                f"{', '.join(sorted(PACKS))}"
            )
        if str(name) not in packs:
            packs.append(str(name))

    cfg = EffectsConfig(language=language, packs=packs)
    own = raw.get(_language_key(language)) or {}
    if not isinstance(own, dict):
        raise EffectsFileError(f"{EFFECTS_FILENAME}: '{language}' must be a mapping")
    for pattern, spec in own.items():
        cfg.rules.append(LibraryRule(str(pattern), _validate(pattern, spec), EFFECTS_FILENAME))
    for name in packs:
        pack_lang, rules = PACKS[name]
        if pack_lang != _language_key(language):
            continue
        for pattern, spec in rules.items():
            cfg.rules.append(LibraryRule(pattern, dict(spec), name))

    resources = raw.get("resources") or {}
    if not isinstance(resources, dict):
        raise EffectsFileError(f"{EFFECTS_FILENAME}: 'resources' must be a mapping")
    cfg.resources = {str(k): dict(v or {}) for k, v in resources.items()}
    mult = raw.get("multiplicity") or {}
    if not isinstance(mult, dict):
        raise EffectsFileError(f"{EFFECTS_FILENAME}: 'multiplicity' must be a mapping")
    cfg.multiplicity = {str(k): str(v) for k, v in mult.items()}
    cfg.digest = hashlib.sha256(
        json.dumps(
            {"lang": language, "raw": raw, "packs": packs}, sort_keys=True, default=str
        ).encode("utf-8")
    ).hexdigest()[:16]
    return cfg


def _language_key(language: str) -> str:
    # Svelte components script in TypeScript; they share its library rules.
    return "typescript" if language == "svelte" else language


def _validate(pattern: Any, spec: Any) -> dict[str, Any]:
    if spec is None:
        return {}
    if not isinstance(spec, dict):
        raise EffectsFileError(f"{EFFECTS_FILENAME}: rule {pattern!r} must be a mapping")
    unknown = set(spec) - RULE_FIELDS
    if unknown:
        raise EffectsFileError(
            f"{EFFECTS_FILENAME}: rule {pattern!r} has unknown field(s) "
            f"{', '.join(sorted(map(str, unknown)))}"
        )
    kinds = spec.get("effects") or []
    if not isinstance(kinds, list) or any(str(k) not in _KINDS for k in kinds):
        raise EffectsFileError(
            f"{EFFECTS_FILENAME}: rule {pattern!r}: 'effects' must be a list of R, W, M, E, N"
        )
    return dict(spec)


def render_target(template: str, args: list[str]) -> str:
    """`orders[{arg0}]` with the literal first argument -> `orders[...]`.
    A template argument that is not a literal becomes `*` (spec 4.1)."""
    out = template
    for i in range(4):
        placeholder = f"{{arg{i}}}"
        if placeholder in out:
            out = out.replace(placeholder, args[i] if i < len(args) and args[i] else "*")
    return out.replace("{receiver}", "*")


def sql_kind(literal: str) -> tuple[str, str]:
    """Classify a literal SQL string (`sql: true`, spec 12.2): (kind, table)."""
    words = literal.strip().replace("\n", " ").split()
    if not words:
        return "?", ""
    head = words[0].upper()
    upper = [w.upper() for w in words]
    table = ""
    for marker in ("FROM", "INTO", "UPDATE", "JOIN"):
        if marker in upper:
            idx = upper.index(marker)
            if marker == "UPDATE":
                idx = upper.index("UPDATE")
            if idx + 1 < len(words):
                table = words[idx + 1].split("(", 1)[0].strip("`\"();,")
                break
    if head == "WITH":
        # A data-modifying CTE (`WITH d AS (UPDATE wallets ...) INSERT INTO outbox ...`)
        # writes: the first modified table is the target.
        for i, w in enumerate(upper):
            verb = w.lstrip("(")
            if verb in ("UPDATE", "INSERT", "DELETE", "MERGE") and i + 1 < len(words):
                nxt = i + 2 if upper[i + 1] in ("INTO", "FROM") else i + 1
                if nxt < len(words):
                    return "W", words[nxt].split("(", 1)[0].strip("`\"();,")
        return "R", table
    if head in ("SELECT", "SHOW"):
        return "R", table
    if head in ("INSERT", "UPDATE", "DELETE", "MERGE", "UPSERT", "REPLACE", "CREATE",
                "DROP", "ALTER", "TRUNCATE"):
        return "W", table
    return "?", table
