"""Structural review of a cdec model: the candidates for a refactor.

Usage:
    cdec parse <source> --lang <language> --out .cdec_cache/review.json
    python review_model.py .cdec_cache/review.json [--top 10] > review.md

The script reads the editor JSON that `cdec parse` writes. It uses the standard
library only, and it writes a Markdown report. Each section is a list of
candidates for a person to judge, not a list of violations: the gate is
`cdec check`. The rules that `cdec check` already has (cycles, fan-out, dead
classes) are not repeated here.
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
from collections import Counter, defaultdict
from typing import Any

Json = dict[str, Any]  # one object of the editor JSON

_IDENT = re.compile(r"[A-Za-z_][\w.]*")
# Members that most classes have. They say nothing about overlap.
_COMMON = {
    "__init__",
    "__repr__",
    "__str__",
    "__eq__",
    "__hash__",
    "init",
    "new",
    "ToString",
    "Equals",
    "GetHashCode",
    "Dispose",
    "constructor",
    "__slots__",
}


def classes_of(model: Json) -> list[Json]:
    out: list[Json] = []
    stack = list(model.get("packages") or [])
    while stack:
        pkg = stack.pop()
        out.extend(pkg.get("classes") or [])
        stack.extend(pkg.get("sub_packages") or [])
    return sorted(out, key=lambda c: c["qualified_name"])


def _package(qn: str) -> str:
    return qn.rpartition(".")[0]


class Index:
    def __init__(self, classes: list[Json]) -> None:
        self.by_qn = {c["qualified_name"]: c for c in classes}
        self.by_short: dict[str, list[str]] = defaultdict(list)
        for c in classes:
            self.by_short[c["name"]].append(c["qualified_name"])

    def resolve(self, text: str | None) -> set[str]:
        """The project classes that a type text names.

        ponytail: a token scan, not the wrapper rules of cdec. `dict[str, B]`
        finds B. A short name that two packages define resolves to neither.
        """
        found: set[str] = set()
        for token in _IDENT.findall(text or ""):
            if token in self.by_qn:
                found.add(token)
            else:
                hits = self.by_short.get(token.rsplit(".", 1)[-1], [])
                if len(hits) == 1:
                    found.add(hits[0])
        return found

    def bases(self, c: Json) -> set[str]:
        found = {qn for b in c.get("bases") or [] for qn in self.resolve(b)}
        return found - {c["qualified_name"]}

    def refs(self, c: Json) -> set[str]:
        texts = [a.get("type") for a in c.get("attributes") or []]
        for op in c.get("operations") or []:
            texts.append(op.get("return_type"))
            texts.extend(p.get("type") for p in op.get("parameters") or [])
        texts.extend(c.get("dependencies") or [])
        texts.extend(c.get("bases") or [])
        return {qn for t in texts for qn in self.resolve(t)} - {c["qualified_name"]}

    def ancestors(self, qn: str) -> set[str]:
        seen: set[str] = set()
        todo = list(self.bases(self.by_qn[qn]))
        while todo:
            b = todo.pop()
            if b not in seen and b in self.by_qn:
                seen.add(b)
                todo.extend(self.bases(self.by_qn[b]))
        return seen


def members(c: Json) -> set[str]:
    names = {a["name"] for a in c.get("attributes") or []}
    names |= {o["name"] for o in c.get("operations") or []}
    return names - _COMMON


def layer_of(c: Json) -> str | None:
    for r in c.get("rules") or []:
        if r.get("name") == "layer" and r.get("args"):
            return str(r["args"][0]).strip("'\"")
    return None


def review(
    model: Json,
    top: int = 10,
    min_shared: int = 3,
    min_overlap: float = 0.5,
    max_params: int = 4,
    max_depth: int = 3,
) -> str:
    classes = classes_of(model)
    ix = Index(classes)
    refs = {c["qualified_name"]: ix.refs(c) for c in classes}
    fan_in: Counter[str] = Counter(t for ts in refs.values() for t in ts)
    children: dict[str, list[str]] = defaultdict(list)
    for c in classes:
        for b in ix.bases(c):
            children[b].append(c["qualified_name"])
    ancestors = {qn: ix.ancestors(qn) for qn in ix.by_qn}
    # A member that an ancestor declares is an override, not an overlap.
    own = {
        qn: members(c) - set().union(*(members(ix.by_qn[a]) for a in ancestors[qn]))
        for qn, c in ix.by_qn.items()
    }

    n_packages = len({_package(c["qualified_name"]) for c in classes})
    lines = [f"# Structural review: {len(classes)} classes, {n_packages} packages", ""]

    def section(title: str, hint: str, rows: list[str]) -> None:
        lines.extend([f"## {title} ({len(rows)})", "", hint, ""])
        lines.extend(rows[:top] if rows else ["None."])
        if len(rows) > top:
            lines.append(f"- … and {len(rows) - top} more (use --top).")
        lines.append("")

    kinds = Counter(c.get("kind") or "class" for c in classes)
    lines += ["Kinds: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())), ""]

    layers = Counter(layer_of(c) for c in classes)
    untagged = layers.pop(None, 0)
    if layers:
        lines += [
            "Layers: "
            + ", ".join(f"`{k}` {n}" for k, n in sorted(layers.items()))
            + f", no tag {untagged}. A layer with one or two classes is often a typo.",
            "",
        ]

    places: dict[str, list[str]] = defaultdict(list)
    for c in classes:
        file = (c.get("location") or {}).get("file")
        places[c["name"]].append(f"`{c['qualified_name']}`" + (f" ({file})" if file else ""))
    section(
        "Same name in more than one place",
        "One concept with two owners, or two concepts with one name. Merge, or rename one.",
        [f"- `{name}`: " + ", ".join(ps) for name, ps in sorted(places.items()) if len(ps) > 1],
    )

    overlaps = []
    for a, b in itertools.combinations(sorted(own), 2):
        if a in ancestors[b] or b in ancestors[a]:
            continue
        shared = own[a] & own[b]
        if len(shared) < min_shared:
            continue
        ratio = len(shared) / len(own[a] | own[b])
        if ratio >= min_overlap:
            sib = (
                " (siblings: pull the shared members up)"
                if ix.bases(ix.by_qn[a]) & ix.bases(ix.by_qn[b])
                else ""
            )
            names = ", ".join(sorted(shared)[:6])
            row = f"- `{a}` and `{b}`: {ratio:.0%} of their own members, {names}{sib}"
            overlaps.append((ratio, row))
    section(
        "Overlapping classes",
        "The same members in two classes that no common base explains. Duplicated "
        "responsibility, or a missing abstraction.",
        [row for _, row in sorted(overlaps, key=lambda t: -t[0])],
    )

    def size(c: Json) -> tuple[int, int]:
        return len(c.get("attributes") or []), len(c.get("operations") or [])

    big = sorted(classes, key=lambda c: -sum(size(c)))
    section(
        "Largest classes",
        "God class candidates. Read the descriptions: a class with two responsibilities is two classes.",
        [
            f"- `{c['qualified_name']}`: {size(c)[0]} attributes, {size(c)[1]} operations, "
            f"fan-out {len(refs[c['qualified_name']])}"
            for c in big
            if sum(size(c)) >= 15
        ],
    )

    section(
        "Hubs",
        "Many classes use it, and it uses many classes. A change here breaks both sides.",
        [
            f"- `{qn}`: fan-in {fan_in[qn]}, fan-out {len(refs[qn])}"
            for qn in sorted(refs, key=lambda q: -fan_in[q] * len(refs[q]))
            if fan_in[qn] >= 3 and len(refs[qn]) >= 5
        ],
    )

    section(
        "Mutual references",
        "Two classes that know each other. Remove one direction, or merge them.",
        [
            f"- `{a}` <-> `{b}`"
            for a in sorted(refs)
            for b in sorted(refs[a])
            if a < b and a in refs.get(b, set())
        ],
    )

    depth = {
        qn: 1 + len(ancestors[qn]) for qn in ix.by_qn
    }  # ponytail: counts each ancestor, also across two bases
    section(
        "Deep hierarchies",
        f"More than {max_depth} levels of project classes. Prefer composition to a deep chain.",
        [
            f"- `{qn}`: depth {depth[qn]}"
            for qn in sorted(ix.by_qn, key=lambda q: -depth[q])
            if depth[qn] > max_depth
        ],
    )

    section(
        "Abstractions with one implementation",
        "An interface or abstract class with one subclass. Keep it only at a layer boundary "
        "or for a test double. Else it is speculative generality.",
        [
            f"- `{qn}` ({ix.by_qn[qn].get('kind')}): only `{children[qn][0]}`"
            for qn in sorted(ix.by_qn)
            if ix.by_qn[qn].get("kind") in ("interface", "abstract") and len(children[qn]) == 1
        ],
    )

    section(
        "Abstractions with no implementation",
        "Dead, or implemented outside the parsed source.",
        [
            f"- `{qn}`"
            for qn in sorted(ix.by_qn)
            if ix.by_qn[qn].get("kind") in ("interface", "abstract") and not children[qn]
        ],
    )

    section(
        "Data classes",
        "A class with attributes and no behaviour (records and structs are left out). Fine for "
        "a DTO. In the domain, move the behaviour that uses these fields into the class.",
        [
            f"- `{c['qualified_name']}`: {size(c)[0]} attributes"
            for c in classes
            if size(c)[0] >= 3
            and c.get("kind") not in ("enum", "interface", "record", "struct")
            and not {o["name"] for o in c.get("operations") or []} - _COMMON
        ],
    )

    section(
        "Long parameter lists",
        f"More than {max_params} parameters. Introduce a parameter object or split the operation.",
        [
            f"- `{c['qualified_name']}.{o['name']}`: {len(o.get('parameters') or [])} parameters"
            for c in classes
            for o in c.get("operations") or []
            if len(o.get("parameters") or []) > max_params
        ],
    )

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model", help="the JSON model that `cdec parse --out X.json` writes")
    ap.add_argument("--top", type=int, default=10, help="rows for each section")
    ap.add_argument("--min-shared", type=int, default=3, help="shared members for an overlap")
    ap.add_argument("--min-overlap", type=float, default=0.5, help="shared / all own members")
    ap.add_argument("--max-params", type=int, default=4)
    ap.add_argument("--max-depth", type=int, default=3)
    a = ap.parse_args(argv)
    with open(a.model, encoding="utf-8") as fh:
        model = json.load(fh)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(review(model, a.top, a.min_shared, a.min_overlap, a.max_params, a.max_depth))
    return 0


if __name__ == "__main__":
    sys.exit(main())
