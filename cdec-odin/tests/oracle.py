"""Dump what the Python cdec computes for one source tree, for the differential test.

Usage: python oracle.py SOURCE LANG OUT_DIR [FOLDER ...]

Writes OUT_DIR/model.xmi (the parse, without provenance), OUT_DIR/locks.json
(every lockable element with its digest), OUT_DIR/findings.json (the
tag-conformance findings) and OUT_DIR/abstractions.json (the abstraction
candidates, with no token minimum). `run_diff.py` compares them with `cdec-dev`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from code_constraints.abstraction import find_candidates
from code_constraints.core.sources import SourceTree
from code_constraints.core.xmi_writer import write_project
from code_constraints.enforce import enforce
from code_constraints.lint.pipeline import parse_source
from code_constraints.lock import LockOptions, UnsupportedLockLanguage, collect_targets


def main() -> int:
    source, lang, out = SourceTree.of(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    if sys.argv[4:]:
        source = SourceTree.at(map(Path, sys.argv[4:]), source.root)
    out.mkdir(parents=True, exist_ok=True)
    project = parse_source(source, lang)
    project.root_path = ""
    write_project(project, out / "model.xmi")
    try:
        targets = collect_targets(source, lang, LockOptions())
    except UnsupportedLockLanguage:
        targets = []
    locks = [
        {"target": t.target, "kind": t.kind, "digest": t.digest, "algo": t.algo,
         "file": t.file, "line": t.line, "declared": t.declared}
        for t in targets
    ]
    (out / "locks.json").write_text(json.dumps(locks, indent=2) + "\n", encoding="utf-8")
    try:
        found = enforce(source, lang)
    except ValueError:
        found = []
    findings = [
        {"rule": f.rule, "qualified_name": f.qualified_name, "message": f.message,
         "file": f.file, "line": f.line, "detail": f.detail}
        for f in found
    ]
    (out / "findings.json").write_text(json.dumps(findings, indent=2) + "\n", encoding="utf-8")
    rows = find_candidates(source, lang, 0.8, 0)
    (out / "abstractions.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
