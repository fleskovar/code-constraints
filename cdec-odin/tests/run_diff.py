"""Differential test: the Odin port against the Python cdec, on every demo.

Usage (from cdec-odin/):  ../.venv/Scripts/python.exe tests/run_diff.py [LANG ...]

For each demo tree it runs tests/oracle.py (Python) and `bin/cdec-dev dump`
(Odin) and compares model.xmi, locks.json, findings.json and abstractions.json
byte for byte.
Exit code 1 when anything differs.
"""

from __future__ import annotations

import difflib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = HERE.parent
REPO = PORT.parent
DEV = PORT / "bin" / ("cdec-dev.exe" if sys.platform == "win32" else "cdec-dev")

CASES = [
    ("python", "examples/python_demo"),
    ("python", "tests/fixtures/python_demo"),
    ("python", "tests/fixtures/python_rules"),
    ("csharp", "examples/csharp_demo"),
    ("csharp", "examples/csharp_mvc_demo"),
    ("csharp", "tests/fixtures/csharp_demo"),
    ("csharp", "tests/fixtures/csharp_rules"),
    ("typescript", "examples/typescript_demo"),
    ("typescript", "tests/fixtures/typescript_demo"),
    ("svelte", "examples/svelte_demo"),
    ("svelte", "tests/fixtures/svelte_demo"),
    ("odin", "examples/odin_demo"),
    ("odin", "tests/fixtures/odin_demo"),
    ("lua", "examples/lua_demo"),
    ("lua", "tests/fixtures/lua_demo"),
    ("julia", "examples/julia_demo"),
    ("julia", "tests/fixtures/julia_demo"),
    ("python", "tests/fixtures/loops/python"),
    ("csharp", "tests/fixtures/loops/csharp"),
    # The cases of the abstraction engine.
    *((lang, f"tests/fixtures/abstraction/{lang}") for lang in ("python", "csharp", "typescript", "svelte", "odin", "lua", "julia")),
]

# The cases with several source folders: `source:` as a list.
FOLDERS = {
    f"tests/fixtures/folders/{lang}": ["app", "tools/src", "app/vendor/lib"]
    for lang in ("python", "csharp", "svelte", "odin", "lua", "julia")
}
CASES += [(rel.rsplit("/", 1)[1], rel) for rel in FOLDERS]

FILES = ("model.xmi", "locks.json", "findings.json", "abstractions.json")


def _without_digest(raw: bytes) -> bytes:
    rows = json.loads(raw)
    for row in rows:
        row.pop("digest", None)
        row.pop("algo", None)
    return (json.dumps(rows, indent=2) + chr(10)).encode("utf-8")


def main() -> int:
    only = set(sys.argv[1:])
    failed = 0
    with tempfile.TemporaryDirectory(prefix="cdec-diff-") as tmp:
        for lang, rel in CASES:
            if only and lang not in only:
                continue
            src = REPO / rel
            if not src.is_dir():
                continue
            py_out = Path(tmp) / "py" / rel
            od_out = Path(tmp) / "odin" / rel
            folders = [str(src / f) for f in FOLDERS.get(rel, [])]
            od_out.mkdir(parents=True, exist_ok=True)
            subprocess.run([sys.executable, str(HERE / "oracle.py"), str(src), lang, str(py_out), *folders], check=True, timeout=60)
            subprocess.run([str(DEV), "dump", str(src), lang, str(od_out), *folders], check=True, timeout=60)
            for name in FILES:
                a = (py_out / name).read_bytes()
                b = (od_out / name).read_bytes()
                if lang == "python" and name == "locks.json":
                    # The Odin port digests tree-sitter trees (py-ts/1), the
                    # Python tool CPython's AST (py-ast/1): compare the rest.
                    a, b = _without_digest(a), _without_digest(b)
                if a == b:
                    print(f"ok    {lang:10} {rel} {name}")
                    continue
                failed += 1
                print(f"DIFF  {lang:10} {rel} {name}")
                diff = difflib.unified_diff(
                    a.decode("utf-8").splitlines(), b.decode("utf-8").splitlines(),
                    "python", "odin", lineterm="", n=1,
                )
                for line in list(diff)[:40]:
                    print("      " + line)
    print(f"{failed} difference(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
