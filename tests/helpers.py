"""Shared helpers for the bong-skills test suite.

Importing this module puts the bong scripts directory on sys.path, so test files
import helpers before they import the scripts.
"""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "setup-bong-skills" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class CliResult(NamedTuple):
    exit_code: int
    stdout: str
    stderr: str


def run_cli(module: ModuleType, argv: list[str]) -> CliResult:
    """Run module.main(argv) with stdout and stderr captured; a SystemExit becomes the exit code."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(argv)
    except SystemExit as exc:
        code = exc.code
        if code is not None and not isinstance(code, int):
            err.write(f"{code}\n")
            code = 1
    return CliResult(0 if code is None else code, out.getvalue(), err.getvalue())
