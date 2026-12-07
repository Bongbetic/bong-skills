#!/usr/bin/env python3
"""Shared helpers for bong-skills scripts (config, state, remotes, path matching)."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_CONFIG_PATH = ".bong/config.json"
DEFAULT_STATE_PATH = ".bong/state.json"

EXCLUSIVE_GROUPS: dict[str, tuple[str, ...]] = {
    "js-manifest": ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"),
    "py-manifest": ("pyproject.toml", "poetry.lock", "uv.lock", "setup.py", "setup.cfg"),
    "rust-manifest": ("Cargo.toml", "Cargo.lock"),
    "go-manifest": ("go.mod", "go.sum"),
    "ruby-manifest": ("Gemfile", "Gemfile.lock"),
    "php-manifest": ("composer.json", "composer.lock"),
    "bong-config": (".bong/config.json",),
}

EXCLUSIVE_PREFIXES = (
    "migrations/",
    "prisma/migrations/",
    "alembic/versions/",
    "db/migrate/",
)


def find_repo_root(start: Path | None = None) -> Path:
    """Return the nearest ancestor containing .git, or current working directory."""
    cur = (start or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return cur


def resolve_repo_path(path_value: str | Path, repo_root: Path | None = None) -> Path:
    """Resolve relative paths against repo_root."""
    p = Path(path_value)
    if p.is_absolute():
        return p
    root = repo_root or find_repo_root()
    return (root / p).resolve()


def load_json(path: Path, default: Any = None) -> Any:
    """Load JSON file or return default when absent."""
    if not path.exists():
        if default is not None:
            return default
        raise FileNotFoundError(f"Missing required JSON file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_json_atomic(path: Path, data: Any) -> None:
    """Write JSON atomically using a temporary sibling file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def load_config(config_path: str | Path = DEFAULT_CONFIG_PATH, repo_root: Path | None = None) -> dict[str, Any]:
    """Load and validate presence of .bong/config.json."""
    resolved = resolve_repo_path(config_path, repo_root)
    if not resolved.exists():
        raise FileNotFoundError(
            f"Config not found at {resolved}. Run setup-bong-skills first to create .bong/config.json."
        )
    data = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid config format in {resolved}: expected JSON object")
    return data


def load_state(state_path: str | Path = DEFAULT_STATE_PATH, repo_root: Path | None = None) -> dict[str, Any]:
    """Load ephemeral runtime state (.bong/state.json) with defaults."""
    resolved = resolve_repo_path(state_path, repo_root)
    default = {"panes": {}, "tickets": {}}
    data = load_json(resolved, default=default)
    if not isinstance(data, dict):
        return default
    data.setdefault("panes", {})
    data.setdefault("tickets", {})
    return data


def save_state(state: dict[str, Any], state_path: str | Path = DEFAULT_STATE_PATH, repo_root: Path | None = None) -> None:
    """Persist ephemeral runtime state atomically."""
    resolved = resolve_repo_path(state_path, repo_root)
    save_json_atomic(resolved, state)


def run_cmd(
    cmd: list[str],
    cwd: Path | str | None = None,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess capturing UTF-8 text output."""
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        joined = " ".join(cmd)
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Command failed ({proc.returncode}): {joined}\n{detail}")
    return proc


def normalize_remote_url(url: str) -> str:
    """Normalize git remote URLs (HTTPS, SSH, scp-like) to 'host/owner/repo'."""
    raw = url.strip()
    if not raw:
        return ""
    raw = raw.rstrip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]

    scp_match = re.match(r"^(?:[^@]+@)?([^:/]+):(.+)$", raw)
    if "://" not in raw and scp_match:
        host = scp_match.group(1).lower()
        path = scp_match.group(2).strip("/")
        return f"{host}/{path.lower()}"

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    path = parsed.path.strip("/").lower()
    if host and path:
        return f"{host}/{path}"
    return raw.lower()


def normalize_pattern(pattern: str) -> str:
    """Normalize a file path or glob pattern to clean POSIX form."""
    cleaned = pattern.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")
    if cleaned.endswith("/") and not cleaned.endswith("**/"):
        cleaned = cleaned + "**"
    return cleaned


def _split_segments(pattern: str) -> tuple[str, ...]:
    norm = normalize_pattern(pattern)
    if not norm:
        return ()
    parts = [p for p in norm.split("/") if p and p != "."]
    collapsed: list[str] = []
    for part in parts:
        if part == "**" and collapsed and collapsed[-1] == "**":
            continue
        collapsed.append(part)
    return tuple(collapsed)


def _segments_intersect_single(seg_a: str, seg_b: str) -> bool:
    """Check whether two single path segments (no '/') can match a common string."""
    if seg_a == seg_b:
        return True
    if "*" not in seg_a and "?" not in seg_a and "[" not in seg_a:
        return fnmatch.fnmatchcase(seg_a, seg_b)
    if "*" not in seg_b and "?" not in seg_b and "[" not in seg_b:
        return fnmatch.fnmatchcase(seg_b, seg_a)

    # Both contain wildcards: conservatively check fixed prefix/suffix literals and extension.
    if "." in seg_a and "." in seg_b:
        ext_a = seg_a.rsplit(".", 1)[-1]
        ext_b = seg_b.rsplit(".", 1)[-1]
        if (
            "*" not in ext_a
            and "?" not in ext_a
            and "*" not in ext_b
            and "?" not in ext_b
            and ext_a != ext_b
        ):
            return False
    return True


def _segments_overlap(segs_a: tuple[str, ...], segs_b: tuple[str, ...]) -> bool:
    """Return True if two normalized segment tuples can match at least one common path."""

    @lru_cache(maxsize=None)
    def _dp(i: int, j: int) -> bool:
        if i == len(segs_a) and j == len(segs_b):
            return True
        if i < len(segs_a) and segs_a[i] == "**":
            if _dp(i + 1, j):
                return True
            if j < len(segs_b) and _dp(i, j + 1):
                return True
            return False
        if j < len(segs_b) and segs_b[j] == "**":
            if _dp(i, j + 1):
                return True
            if i < len(segs_a) and _dp(i + 1, j):
                return True
            return False
        if i == len(segs_a) or j == len(segs_b):
            return False
        if _segments_intersect_single(segs_a[i], segs_b[j]):
            return _dp(i + 1, j + 1)
        return False

    return _dp(0, 0)


def _expand_dir_variants(pattern: str) -> list[tuple[str, ...]]:
    norm = normalize_pattern(pattern)
    if not norm:
        return [("**",)]
    segs = _split_segments(norm)
    variants = [segs]
    # A bare directory name without extension or wildcards may represent dir/**.
    if segs and segs[-1] != "**" and "*" not in segs[-1] and "?" not in segs[-1] and "." not in segs[-1]:
        variants.append(segs + ("**",))
    return variants


def pattern_matches_file(pattern: str, filepath: str) -> bool:
    """Return True if filepath is covered by pattern (supports **, *, and directory prefixes)."""
    file_segs = _split_segments(filepath)
    if not file_segs:
        return False
    for pat_segs in _expand_dir_variants(pattern):
        if _segments_overlap(pat_segs, file_segs):
            return True
    return False


def patterns_overlap(pat_a: str, pat_b: str) -> bool:
    """Return True if two Touches patterns can intersect on any path."""
    vars_a = _expand_dir_variants(pat_a)
    vars_b = _expand_dir_variants(pat_b)
    for sa in vars_a:
        for sb in vars_b:
            if _segments_overlap(sa, sb):
                return True
    return False


def exclusive_group(pattern: str) -> str | None:
    """Return exclusive lock group if pattern targets a manifest or migration chain."""
    norm = normalize_pattern(pattern)
    for group, paths in EXCLUSIVE_GROUPS.items():
        if any(patterns_overlap(norm, p) for p in paths):
            return group
    for prefix in EXCLUSIVE_PREFIXES:
        if patterns_overlap(norm, prefix + "**"):
            return f"migrations:{prefix}"
    return None


def paths_conflict(touches_a: list[str] | tuple[str, ...], touches_b: list[str] | tuple[str, ...]) -> bool:
    """Return True if two ticket Touches lists can conflict during parallel execution."""
    list_a = [normalize_pattern(p) for p in touches_a if normalize_pattern(p)]
    list_b = [normalize_pattern(p) for p in touches_b if normalize_pattern(p)]

    if not list_a or not list_b:
        return True

    for pat_a in list_a:
        group_a = exclusive_group(pat_a)
        for pat_b in list_b:
            if patterns_overlap(pat_a, pat_b):
                return True
            if group_a is not None and group_a == exclusive_group(pat_b):
                return True

    return False
