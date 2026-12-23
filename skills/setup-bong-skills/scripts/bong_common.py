#!/usr/bin/env python3
"""Shared helpers: the Git common directory, path patterns, fenced text, shell syntax and review depth."""

from __future__ import annotations

import glob
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

_ID_PATTERN = re.compile(r"#?[0-9]+")


def _git_common_dir(cwd: Path) -> Path | None:
    """Absolute common git directory seen from cwd; None when git cannot say.

    --path-format needs git 2.31. An older git rejects the flag or echoes it, so the flagged answer counts
    only as one absolute line; otherwise the plain form is read and a relative answer is resolved against cwd.
    """
    for flags in (["--path-format=absolute"], []):
        try:
            proc = subprocess.run(
                ["git", "rev-parse", *flags, "--git-common-dir"], cwd=cwd, capture_output=True, text=True, check=False
            )
        except OSError:
            return None
        lines = proc.stdout.splitlines() if proc.returncode == 0 else []
        if len(lines) != 1 or not lines[0].strip():
            continue
        text = lines[0].strip()
        if flags and not Path(text).is_absolute():
            continue
        return (cwd / text).resolve()
    return None


def normalize_pattern(pattern: str) -> str:
    """Normalize a selector; ``literal:`` means every character is a filename character."""
    cleaned = pattern.strip()
    literal = cleaned.startswith("literal:")
    if literal:
        cleaned = cleaned[len("literal:"):]
    elif cleaned.startswith("glob:"):
        cleaned = cleaned[len("glob:"):]
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.endswith("/") and not cleaned.endswith("**/") and not literal:
        cleaned = cleaned + "**"
    return ("literal:" if literal else "") + cleaned


def _split_segments(pattern: str) -> tuple[str, ...]:
    norm = normalize_pattern(pattern)
    literal = norm.startswith("literal:")
    if literal:
        norm = norm[len("literal:"):]
    if not norm or norm.startswith("/"):
        return ()
    parts = [p for p in norm.split("/") if p and p != "."]
    if ".." in parts:
        return ()
    if literal:
        return tuple(glob.escape(part) for part in parts)
    collapsed: list[str] = []
    for part in parts:
        if part == "**" and collapsed and collapsed[-1] == "**":
            continue
        collapsed.append(part)
    return tuple(collapsed)


_FENCE_RE = re.compile(r"(`{3,}|~{3,})")


def fenced_lines(lines: list[str]) -> list[bool]:
    """For each line, whether it sits inside a fenced code block, fence lines included.

    A fence opens on a line that starts with three or more backticks or tildes, and closes on the next line that
    repeats that opening run exactly. A shorter or longer fence line inside it is content.
    """
    flags: list[bool] = []
    fence = ""
    for line in lines:
        stripped = line.strip()
        if not fence:
            m = _FENCE_RE.match(stripped)
            fence = m.group(1) if m else ""
            flags.append(m is not None)
            continue
        flags.append(True)
        if stripped == fence:
            fence = ""
    return flags


def masked_lines(lines: list[str]) -> list[str]:
    """The lines with every fenced line blanked, so headings and fields are read from prose only; indexes are kept."""
    return ["" if inside else line for line, inside in zip(lines, fenced_lines(lines))]


_SHELL_WRAPPERS = (
    ("sh", "-c"),
    ("bash", "-c"),
    ("/bin/sh", "-c"),
    ("/bin/bash", "-c"),
)
_SHELL_OPS = frozenset({"&&", "||", "|", ";", ">", ">>", "<", "<<"})


def has_unwrapped_shell_syntax(cmd: str) -> bool:
    """True when cmd is not wrapped in sh/bash -c and contains unquoted shell operators."""
    text = cmd.strip()
    if len(text) >= 2 and text[0] == text[-1] == "`":
        text = text[1:-1].strip()
    if not text:
        return False
    try:
        tokens = shlex.split(text)
    except ValueError:
        return False
    if tuple(tokens[:2]) in _SHELL_WRAPPERS or (
        len(tokens) >= 3 and tokens[0] == "env" and tuple(tokens[1:3]) in _SHELL_WRAPPERS
    ):
        return False
    lexer = shlex.shlex(text, posix=False, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return any(tok in _SHELL_OPS for tok in lexer)
    except ValueError:
        return False


def matches_no_path(pattern: str) -> bool:
    """True for a Touches entry that normalises to no path segment ('/', './', blank, '.'). Only '**' matches all."""
    return not _split_segments(pattern)


# Review depth. A ticket is reviewed at standard depth unless its issue body declares
# 'Review depth: deep (<lens>, ...)' or config review.deep_paths matches its Touches; deep adds specialist lenses.
REVIEW_LENSES = ("security", "data", "api", "money")
_REVIEW_DEPTH_RE = re.compile(r"^[ \t]*(?:-[ \t]*)?Review depth:[ \t]*(.*?)[ \t]*$", re.IGNORECASE | re.MULTILINE)
_DEEP_VALUE_RE = re.compile(r"deep[ \t]*\((.*)\)", re.IGNORECASE)
_DEPTH_FORMAT = f"'light', 'standard', or 'deep (<lens>, ...)' with lenses from {', '.join(REVIEW_LENSES)}"


def ordered_lenses(lenses: Any) -> list[str]:
    """The known lenses among lenses, once each, in REVIEW_LENSES order."""
    chosen = set(lenses)
    return [lens for lens in REVIEW_LENSES if lens in chosen]


# A review-<lens> label names a lens approved with the plan's 'Review depth:' line.
REVIEW_LENS_LABEL_PREFIX = "review-"


def lens_label(lens: str) -> str:
    """The tracker label that records an approved lens."""
    return f"{REVIEW_LENS_LABEL_PREFIX}{lens}"


def parse_review_depth_value(value: str) -> tuple[list[str], str]:
    """The lenses a 'Review depth:' value names and '', or [] and why the value cannot be read.

    'standard' names no lens. 'deep (security, data)' names those lenses; deep needs at least one known lens.
    """
    text = value.strip().strip("`").strip()
    if text.lower() in ("standard", "light"):
        return [], ""
    if text.lower() == "deep":
        return [], f"Review depth deep names no lens; write {_DEPTH_FORMAT}"
    match = _DEEP_VALUE_RE.fullmatch(text)
    if match is None:
        return [], f"Review depth {text!r} cannot be read; write {_DEPTH_FORMAT}"
    names = [item.strip().lower() for item in match.group(1).split(",") if item.strip()]
    if not names:
        return [], f"Review depth deep names no lens; write {_DEPTH_FORMAT}"
    unknown = [name for name in names if name not in REVIEW_LENSES]
    if unknown:
        return [], f"Review depth names unknown lens(es) {', '.join(unknown)}; use {', '.join(REVIEW_LENSES)}"
    return ordered_lenses(names), ""


def parse_review_depth(body: str) -> tuple[list[str], str]:
    """The lenses declared on a body's 'Review depth:' line outside fenced blocks, and '' or the reason it is bad.

    No line means standard: no lens and no error. More than one line is an error.
    """
    masked = "\n".join(masked_lines(body.splitlines()))
    found = list(_REVIEW_DEPTH_RE.finditer(masked))
    if not found:
        return [], ""
    if len(found) > 1:
        return [], "the ticket has more than one 'Review depth:' line; keep one"
    return parse_review_depth_value(found[0].group(1))


def validate_id(value: Any) -> str:
    """Return the digits of a ticket or issue id.

    Accepts an int or a string of ASCII digits with an optional leading '#' and surrounding
    whitespace. Anything else (paths, separators, signs, decimals, bools, empty) raises ValueError.
    """
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"invalid id {value!r}: expected digits with an optional leading '#'")
    text = str(int(value)) if isinstance(value, int) else value.strip()
    if not _ID_PATTERN.fullmatch(text):
        raise ValueError(f"invalid id {value!r}: expected digits with an optional leading '#'")
    return text.removeprefix("#")


def is_test_path(path: str) -> bool:
    """Shared test-path classifier across build, design, and planning checks."""
    clean = path.strip().removeprefix("literal:").removeprefix("glob:")
    while clean.startswith("./"):
        clean = clean[2:]
    parts = clean.split("/")
    name = parts[-1]
    return (name.startswith("test_") or name.endswith(("_test.py", "_test.go", "_spec.rb", "Test.java"))
            or ".test." in name or ".spec." in name or bool({"tests", "test", "spec", "__tests__"} & set(parts[:-1])))
