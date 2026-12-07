"""Shared helpers for the bong-skills test suite.

Importing this module puts the bong scripts directory on sys.path, so test files
import helpers before they import the scripts.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "setup-bong-skills" / "scripts"
CONFIG_TEMPLATE = REPO_ROOT / "skills" / "setup-bong-skills" / "templates" / "config.example.json"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class CliResult(NamedTuple):
    exit_code: int
    stdout: str
    stderr: str


def run_cli(module: ModuleType, argv: list[str]) -> CliResult:
    """Run module.main(argv) with stdout and stderr captured.

    argparse exits with SystemExit (for example on --help); that exit is caught
    and its status becomes exit_code. A None return or SystemExit(None) is exit 0.
    A string SystemExit message is written to stderr and gives exit 1.
    """
    out = io.StringIO()
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(argv)
    except SystemExit as exc:
        code = exc.code
        if code is not None and not isinstance(code, int):
            err.write(f"{code}\n")
            code = 1
    return CliResult(0 if code is None else code, out.getvalue(), err.getvalue())


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def make_repo() -> Path:
    """Create a temporary git repository on branch main and return its path.

    The repository has one commit that holds .bong/config.json, a copy of
    templates/config.example.json, so the working tree starts clean. The commit
    identity is passed with -c and is not stored in the repository config.
    The directory is not removed here: the caller registers the cleanup, for
    example self.addCleanup(shutil.rmtree, repo, ignore_errors=True).
    """
    repo = Path(tempfile.mkdtemp(prefix="bong-test-"))
    _git(repo, "init", "-b", "main")
    (repo / ".bong").mkdir()
    shutil.copyfile(CONFIG_TEMPLATE, repo / ".bong" / "config.json")
    _git(repo, "add", ".bong/config.json")
    _git(
        repo,
        "-c", "user.name=Test",
        "-c", "user.email=test@example.com",
        "-c", "commit.gpgsign=false",
        "commit", "-m", "init",
    )
    return repo
