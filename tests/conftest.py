"""Suite-wide test setup."""

from __future__ import annotations

import os

# Typer forces Rich terminal output when GITHUB_ACTIONS, FORCE_COLOR or PY_COLORS
# is set, even with CliRunner. The CLI text then carries ANSI escape codes, and
# an assertion such as `" ui " in result.output` fails on CI only. A dumb
# terminal gets plain text everywhere.
os.environ["TERM"] = "dumb"

# The behaviour cache lives next to `.cdec/`; a test's config dir is often a
# committed case folder, which must not grow a `.cdec_cache/`.
os.environ["CDEC_BEHAVIOUR_CACHE"] = "0"
