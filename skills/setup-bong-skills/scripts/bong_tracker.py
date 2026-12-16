#!/usr/bin/env python3
"""Issue-tracker bridge for bong-skills (GitHub gh, Gitea gt v2+, GitLab glab)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

SCRIPT_VERSION = 10
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))



sys.dont_write_bytecode = True

def _read_only_entrypoint(script: str, argv: list[str]) -> bool:
    """Recognize only documented read-only forms; every ambiguity is an effect."""
    args = list(argv)
    if args in (["--help"], ["-h"]):
        return True
    while args:
        if args[0] == "--pretty":
            args.pop(0)
        elif args[0] in {"--repo", "--config", "--state"} and len(args) >= 2:
            del args[:2]
        elif any(args[0].startswith(name + "=") for name in ("--repo", "--config", "--state")):
            args.pop(0)
        else:
            break
    if script == "bong_runtime.py":
        return args == ["authority", "status"] or args == ["host", "pairing"] or (
            len(args) == 4 and args[:3] == ["host", "pairing", "--snapshot"]
        )
    if script == "bong_flow.py":
        return len(args) == 3 and args[:2] == ["preflight", "--need"] and args[2].isdigit()
    if script == "bong_tracker.py":
        return (len(args) in (2, 3) and args[0] == "lint-plan" and not args[1].startswith("-")
                and (len(args) == 2 or args[2] == "--strict"))
    return script == "bong_worktree.py" and args == ["status"]


def _verify_entrypoint() -> None:
    """Check the complete project-pinned generation before importing pack modules."""
    import os
    import re

    script = Path(__file__).resolve(strict=True)
    generation = script.parents[3]
    runtime = generation.parent.parent
    if generation.parent.name != "generations" or runtime.name != "runtime" or runtime.parent.name != ".bong":
        raise ValueError("invoke the project's verified generation; recovery uses the trusted source package")
    project = runtime.parent.parent
    if not re.fullmatch(r"[0-9a-f]{64}", generation.name):
        raise ValueError("invalid generation identity")
    if any(path.is_symlink() for path in (project / ".bong", runtime, generation.parent, generation,
                                          runtime / "current.json", runtime / "journal.json",
                                          generation / ".generation-inventory.json")):
        raise ValueError("linked installation paths are not trusted")
    def object_from_bytes(contents):
        def unique_pairs(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate installation metadata field")
                result[key] = value
            return result

        def reject_constant(_value):
            raise ValueError("non-finite installation metadata value")

        try:
            value = json.loads(contents, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        except RecursionError as exc:
            raise ValueError("installation metadata is too deeply nested") from exc
        if not isinstance(value, dict):
            raise ValueError("installation metadata must be a JSON object")
        return value

    def file_bytes(path):
        if path.is_symlink() or not path.is_file():
            raise ValueError("installation metadata file is missing or unsafe")
        return path.read_bytes()

    def hash_id(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    def activation_id(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None

    def effects_valid(effects):
        return isinstance(effects, list) and all(
            isinstance(item, dict) and all(isinstance(item.get(key), str) and item[key].strip()
                                           for key in ("kind", "reference")) for item in effects
        )

    def check_generation_files(root, files):
        if not isinstance(files, dict):
            raise ValueError("generation inventory has no files")
        skills = ("setup-bong-skills", "bong-plan", "bong-prototype", "bong-triage", "bong-orchestrate", "bong-review")
        names = ("bong_common.py", "bong_runtime.py", "bong_flow.py", "bong_tracker.py", "bong_worktree.py",
                 "bong_decisions.py", "bong_hosts.py", "bong_authority.py", "bong_contract.py", "bong_acceptance.py",
                 "bong_migrate.py")
        required = {f"skills/{name}/SKILL.md" for name in skills} | {
            f"skills/setup-bong-skills/scripts/{name}" for name in names
        }
        required |= {f"skills/setup-bong-skills/references/{name}.md" for name in
                     ("protocol", "host-tools", "context7", "human-decisions", "interview")}
        required |= {f"skills/setup-bong-skills/templates/{name}" for name in
                     ("AGENTS.md", "config.example.json", "design.md", "context.md", "principles.md", "rules.md")}
        required |= {f"skills/bong-orchestrate/references/{name}.md" for name in
                     ("runtime", "escalation", "decisions", "learn")}
        required.add("skills/bong-review/references/depth.md")
        required.add("skills/bong-plan/references/interview.md")
        if not required.issubset(files):
            raise ValueError("generation inventory is incomplete")
        tree = root / "skills"
        if tree.is_symlink() or not tree.is_dir():
            raise ValueError("generation skill tree is missing or unsafe")
        def fail_walk(error):
            raise ValueError(f"cannot inspect generation directory: {error}") from error

        actual: set[str] = set()
        for directory, subdirs, names_in_dir in os.walk(tree, followlinks=False, onerror=fail_walk):
            for name in subdirs:
                path = Path(directory) / name
                if path.is_symlink() or name == "__pycache__" or path.suffix in {".pyc", ".pyo"}:
                    raise ValueError("generation contains unverified links or bytecode")
            for name in names_in_dir:
                path = Path(directory) / name
                if path.is_symlink() or name == "__pycache__" or path.suffix in {".pyc", ".pyo"} or not path.is_file():
                    raise ValueError("generation contains unverified links, bytecode or special files")
                rel = path.relative_to(root).as_posix()
                actual.add(rel)
                if files.get(rel) != hashlib.sha256(path.read_bytes()).hexdigest():
                    raise ValueError(f"generation content mismatch: {rel}")
        if actual != set(files):
            raise ValueError("generation inventory and installed files differ")

    def read_pair():
        pointer_contents = file_bytes(runtime / "current.json")
        journal_contents = file_bytes(runtime / "journal.json")
        pointer = object_from_bytes(pointer_contents)
        journal = object_from_bytes(journal_contents)
        if (type(pointer.get("schema")) is not int or pointer["schema"] != 1
                or type(journal.get("schema")) is not int or journal["schema"] != 1
                or pointer.get("generation") != generation.name or journal.get("generation") != generation.name
                or journal.get("phase") != "active"):
            raise ValueError("installation is not active; only recovery is permitted")
        required = {"activation_id", "backup", "preview", "baseline", "legacy", "effects", "previous",
                    "original_config_hash", "translated_config_hash", "previous_pointer_hash", "previous_journal_hash"}
        if not required.issubset(journal) or not activation_id(journal["activation_id"]):
            raise ValueError("installation journal is missing its activation binding")
        ident = journal["activation_id"]
        if journal["backup"] != ident or not hash_id(journal["preview"]) or not isinstance(journal["legacy"], bool):
            raise ValueError("installation journal has an invalid activation binding")
        baseline = journal["baseline"]
        original, translated = journal["original_config_hash"], journal["translated_config_hash"]
        if (not isinstance(baseline, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                  for k, v in baseline.items())
                or (original is not None and not hash_id(original))
                or (translated is not None and not hash_id(translated))
                or baseline.get(".bong/config.json") != original or not effects_valid(journal["effects"])):
            raise ValueError("installation journal has invalid backup or effect evidence")
        backup_root, backup = runtime / "backups", runtime / "backups" / ident
        if backup_root.is_symlink() or backup.is_symlink() or not backup.is_dir():
            raise ValueError("installation backup is missing or unsafe")
        config = backup / "config.json"
        if config.is_symlink() or (original is None and config.exists()):
            raise ValueError("installation configuration backup is inconsistent")
        if original is not None and hashlib.sha256(file_bytes(config)).hexdigest() != original:
            raise ValueError("installation configuration backup does not match")
        old_pointer, old_journal = backup / "previous-pointer.json", backup / "previous-journal.json"
        if old_pointer.is_symlink() or old_journal.is_symlink():
            raise ValueError("previous installation backup is unsafe")
        previous = journal["previous"]
        pointer_hash, journal_hash = journal["previous_pointer_hash"], journal["previous_journal_hash"]
        if previous is None:
            if pointer_hash is not None or journal_hash is not None or old_pointer.exists() or old_journal.exists():
                raise ValueError("previous installation backup is inconsistent")
        else:
            if (not isinstance(previous, dict) or type(previous.get("schema")) is not int
                    or previous["schema"] != 1 or not hash_id(previous.get("generation"))
                    or previous["generation"] == generation.name or not hash_id(pointer_hash) or not hash_id(journal_hash)):
                raise ValueError("previous installation binding is invalid")
            old_pointer_bytes, old_journal_bytes = file_bytes(old_pointer), file_bytes(old_journal)
            prior_pointer = object_from_bytes(old_pointer_bytes)
            if (hashlib.sha256(old_pointer_bytes).hexdigest() != pointer_hash
                    or hashlib.sha256(old_journal_bytes).hexdigest() != journal_hash
                    or type(prior_pointer.get("schema")) is not int or prior_pointer != previous):
                raise ValueError("previous installation backup does not match")
            prior = object_from_bytes(old_journal_bytes)
            if (type(prior.get("schema")) is not int or prior["schema"] != 1 or prior.get("phase") != "active"
                    or prior.get("generation") != previous["generation"]
                    or not activation_id(prior.get("activation_id")) or prior.get("backup") != prior["activation_id"]
                    or not effects_valid(prior.get("effects"))):
                raise ValueError("previous installation journal is invalid")
            prior_backup = backup_root / prior["activation_id"]
            prior_generation = runtime / "generations" / previous["generation"]
            if (prior_backup.is_symlink() or not prior_backup.is_dir()
                    or prior_generation.is_symlink() or not prior_generation.is_dir()):
                raise ValueError("previous installation generation or backup is unavailable")
            prior_manifest = object_from_bytes(file_bytes(prior_generation / ".generation-inventory.json"))
            prior_canonical = json.dumps(prior_manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            if (type(prior_manifest.get("schema")) is not int or prior_manifest["schema"] != 1
                    or type(prior_manifest.get("version")) is not int or prior_manifest["version"] != 10
                    or hashlib.sha256(prior_canonical).hexdigest() != previous["generation"]):
                raise ValueError("previous installation inventory is invalid")
            check_generation_files(prior_generation, prior_manifest.get("files"))
        return pointer, journal, pointer_contents, journal_contents

    pointer, journal, pointer_contents, journal_contents = read_pair()
    repositories = []
    for index, arg in enumerate(sys.argv[1:], 1):
        if arg == "--repo":
            repositories.append(sys.argv[index + 1])
        elif arg.startswith("--repo="):
            repositories.append(arg[len("--repo="):])
    if len(repositories) > 1:
        raise ValueError("only one project selection is allowed")
    if repositories:
        selected = Path(repositories[0]).resolve(strict=True)
        if selected != project:
            raise ValueError("entry point is not pinned to the selected project")
    elif not Path.cwd().resolve().is_relative_to(project):
        raise ValueError("entry point is not pinned to the current project")
    manifest_path = generation / ".generation-inventory.json"
    manifest_contents = file_bytes(manifest_path)
    manifest = object_from_bytes(manifest_contents)
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if (type(manifest.get("schema")) is not int or manifest["schema"] != 1
            or type(manifest.get("version")) is not int or manifest["version"] != 10
            or hashlib.sha256(canonical).hexdigest() != generation.name):
        raise ValueError("generation inventory does not match the active identity")
    files = manifest.get("files")
    check_generation_files(generation, files)
    if _read_only_entrypoint(script.name, sys.argv[1:]):
        sys.dont_write_bytecode = True
        return
    # Checkpoint every potentially consequential entry before a pack import.
    import fcntl
    import uuid

    descriptor = os.open(runtime / "migration.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        journal_path = runtime / "journal.json"
        locked_pointer, locked_journal, locked_pointer_contents, locked_journal_contents = read_pair()
        if (locked_pointer_contents != pointer_contents or locked_journal_contents != journal_contents
                or locked_pointer != pointer or locked_journal != journal):
            raise ValueError("installation changed during verification")
        locked_manifest_contents = file_bytes(manifest_path)
        if locked_manifest_contents != manifest_contents or object_from_bytes(locked_manifest_contents) != manifest:
            raise ValueError("generation inventory changed during verification")
        check_generation_files(generation, files)
        journal = locked_journal
        effects = journal["effects"]
        if not any(isinstance(item, dict) and item.get("kind") == "possible-invocation" for item in effects):
            effects.append({"kind": "possible-invocation", "reference": "normal-entry"})
            temporary = runtime / f".journal.{uuid.uuid4().hex}.tmp"
            try:
                with temporary.open("xb") as out:
                    out.write(json.dumps(journal, sort_keys=True, separators=(",", ":")).encode() + b"\n")
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temporary, journal_path)
                directory_fd = os.open(runtime, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            finally:
                temporary.unlink(missing_ok=True)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
    sys.dont_write_bytecode = True


if __name__ == "__main__":
    try:
        _source_help = sys.argv[1:] in (["--help"], ["-h"]) and ".bong" not in Path(__file__).resolve().parts
        if _source_help:
            sys.dont_write_bytecode = True
        else:
            _verify_entrypoint()
    except (ImportError, OSError, ValueError, KeyError, TypeError, IndexError) as _error:
        print(json.dumps({"status": "refused", "error": str(_error), "next_action": "recover installation"}))
        raise SystemExit(1) from _error

from bong_common import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_STATE_PATH,
    add_common_args,
    emit,
    error_detail,
    fenced_lines,
    find_repo_root,
    has_unwrapped_shell_syntax,
    lens_label,
    load_config,
    load_json,
    load_state,
    masked_lines,
    matches_no_path,
    normalize_remote_url,
    REVIEW_LENS_LABEL_PREFIX,
    REVIEW_LENSES,
    ordered_lenses,
    parse_review_depth,
    paths_conflict,
    review_floor_lenses,
    run_cmd,
    ticket_head_sha,
    validate_config,
    validate_id,
)
import bong_contract
from bong_authority import Authority

STANDARD_LABELS: list[tuple[str, str, str]] = [
    ("spec", "1d76db", "Parent specification issue"),
    ("ticket", "5319e7", "Child implementation ticket"),
    ("prototype", "d4c5f9", "UI prototype gate blocking production UI"),
    ("needs-triage", "fbca04", "New issue pending triage"),
    ("needs-grilling", "f9d0c4", "Ambiguous ticket needing user decisions"),
    ("needs-human", "d93f0b", "Human-in-the-loop step required"),
    ("ready-for-agent", "0e8a16", "Scoped, unblocked, and verified ready for Worker"),
    ("in-progress", "0052cc", "Currently assigned to a Worker"),
    ("in-review", "bfd4f2", "Pending independent bong-review"),
    ("blocked", "b60205", "Blocked on dependency or failure cap"),
    ("advisor-consulted", "c2e0c6", "Advisor consulted after >3 failures"),
    ("awaiting-merge", "c5def5", "Spec branch pushed; pull request waits for a person to merge"),
    # One per review lens. publish-plan sets them from the approved plan; start-ticket refuses a ticket whose issue
    # drops a labelled lens until the user approves the lowering.
    *(
        (lens_label(lens), "e99695", f"Review lens {lens} approved with the plan; lowering needs the user")
        for lens in REVIEW_LENSES
    ),
]
STANDARD_LABEL_NAMES = frozenset(name for name, _, _ in STANDARD_LABELS)
# The label publish_plan puts on every parent spec issue. The pack never puts it on a child ticket.
PARENT_SPEC_LABEL = "spec"
PARENT_SPEC_REFUSAL = "issue #{number} is a parent spec; a person closes it by merging the pull request"

# Ticket heading as parse_plan_markdown and the marker code read it; group 1 is the ticket id.
TICKET_HEADING_RE = re.compile(r"^###\s+Ticket\s+([A-Za-z0-9._-]+):\s+(.+?)\s*$")
# Plan title heading; group 1 is the title. Anchors the parent marker.
PARENT_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$")
# Looser than TICKET_HEADING_RE: a level-2 to level-6 heading that starts like a ticket. Group 1 or 2 holds
# the id when the heading names one. _near_miss_indexes decides which candidates are reported.
LOOSE_TICKET_HEADING_RE = re.compile(r"^\s*#{2,6}\s*(?:ticket\b(?:\s+(T\d+)\b)?|(T\d+)\b)", re.IGNORECASE)
# Field values that mean "no value" for Verification (Touches is already filtered by the parser).
EMPTY_FIELD_VALUES = frozenset({"", "none", "-", "n/a"})

WORKFLOW_STATE_LABELS = frozenset(
    {
        "spec",
        "ready-for-agent",
        "needs-human",
        "needs-grilling",
        "needs-triage",
        "in-progress",
        "in-review",
    }
)

# One ticket carries exactly one of these at a time; ticket-state swaps them.
TICKET_STATE_LABELS: tuple[str, ...] = (
    "ready-for-agent",
    "in-progress",
    "in-review",
    "blocked",
    "needs-human",
    "needs-grilling",
)

READY_STATE = "ready-for-agent"
# States of a ticket already cleared for a worker; the CLI moves a ticket into in-progress or in-review only from one.
IN_FLIGHT_STATES = frozenset({READY_STATE, "in-progress", "in-review"})

# An open issue carrying any of these is already in the workflow, so list-triage skips it.
TRIAGE_SKIP_LABELS = WORKFLOW_STATE_LABELS | frozenset(TICKET_STATE_LABELS)

GITHUB_ISSUE_LIMIT = 5000
GITEA_PAGE_SIZE = 200
GITEA_COMMENT_LIMIT = 1000
GITLAB_PAGE_SIZE = 100


def get_remote_spec(config: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return (platform, cli, repo, remote_url) from config."""
    remote = config.get("remote") or {}
    platform = str(remote.get("platform", "")).strip().lower()
    if platform not in {"github", "gitea", "gitlab"}:
        raise ValueError(f"Unsupported or missing remote.platform in config: {platform!r}")
    default_cli = {"github": "gh", "gitea": "gt", "gitlab": "glab"}[platform]
    cli = str(remote.get("cli") or default_cli).strip()
    repo = str(remote.get("repo", "")).strip()
    url = str(remote.get("url", "")).strip()
    return platform, cli, repo, url


def verify_remote_lock(config: dict[str, Any], repo_root: Path | None = None) -> dict[str, str]:
    """Ensure local git origin matches locked remote config."""
    root = repo_root or find_repo_root()
    platform, cli, repo, locked_url = get_remote_spec(config)
    proc = run_cmd(["git", "remote", "get-url", "origin"], cwd=root, check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError("Missing git 'origin' remote; cannot verify remote lock.")

    actual_url = proc.stdout.strip()
    actual_norm = normalize_remote_url(actual_url)
    expected_norm = normalize_remote_url(locked_url)

    if expected_norm:
        if actual_norm != expected_norm:
            raise RuntimeError(
                f"Remote lock mismatch: origin is '{actual_url}' ({actual_norm}), "
                f"expected '{locked_url}' ({expected_norm})."
            )
    elif not repo:
        raise RuntimeError("Config remote.url and remote.repo are both empty; cannot verify remote lock.")

    actual_path = actual_norm.partition("/")[2]
    repo_path = repo.lower().strip("/").removesuffix(".git")
    # Only a relative project path may omit the host. A URL must match the full remote identity.
    is_relative = bool(repo_path) and ":" not in repo_path and "/" in repo_path
    if platform in {"github", "gitea"} and repo_path.count("/") != 1:
        is_relative = False
    if is_relative:
        if expected_norm and platform in {"gitea", "gitlab"}:
            relative_path = actual_path == repo_path or actual_path.endswith(f"/{repo_path}")
        else:
            relative_path = actual_path == repo_path
    else:
        relative_path = False
    if repo and not (relative_path or actual_norm in (repo_path, normalize_remote_url(repo))):
        raise RuntimeError(
            f"Remote lock mismatch: origin '{actual_url}' does not target configured remote.repo '{repo}'."
        )

    return {
        "platform": platform,
        "cli": cli,
        "repo": repo,
        "origin": actual_url,
        "normalized_origin": actual_norm,
    }


def verify_tracker_auth(config: dict[str, Any], repo_root: Path | None = None) -> dict[str, Any]:
    """Verify locked remote AND tracker CLI authentication."""
    lock_info = verify_remote_lock(config, repo_root=repo_root)
    cli = lock_info["cli"]
    proc = run_cmd([cli, "auth", "status"], cwd=repo_root or find_repo_root(), check=False)
    if proc.returncode != 0:
        detail = error_detail(proc)
        raise RuntimeError(f"Tracker CLI '{cli} auth status' failed:\n{detail}")
    return {"status": "ok", **lock_info}


def build_label_create_cmd(platform: str, cli: str, repo: str, name: str, color: str, desc: str) -> list[str]:
    """Build idempotent label creation command for gh, gt, or glab."""
    if platform == "github":
        cmd = [cli, "label", "create", name, "--color", color, "--description", desc, "--force"]
        if repo:
            cmd.extend(["-R", repo])
        return cmd
    if platform == "gitea":
        cmd = [cli, "label", "create", name, "--no-input", "-c", color, "-d", desc, "-f"]
        if repo:
            cmd.extend(["-R", repo])
        return cmd
    if platform == "gitlab":
        cmd = [cli, "label", "create", "-n", name, "-c", f"#{color}", "-d", desc]
        if repo:
            cmd.extend(["-R", repo])
        return cmd
    raise ValueError(f"Unsupported platform: {platform}")


def _managed_inputs(authority: Authority | None, tracker: Any, repo_root: Path) -> Authority:
    if not isinstance(authority, Authority) or tracker is None:
        raise RuntimeError("a protected authority and trusted tracker adapter are required")
    if Path(repo_root).resolve() != authority.repo_root.resolve():
        raise ValueError("tracker authority belongs to a different checkout")
    return authority


def _current_issue(tracker: Any, ticket: int, parent: str, revision: str) -> dict[str, Any]:
    observed = tracker.current_issue(ticket)
    if not isinstance(observed, dict) or observed.get("complete") is not True or not isinstance(observed.get("issue"), dict):
        raise ValueError("fresh complete tracker detail is required")
    issue = observed["issue"]
    if _issue_num(issue) != ticket or _issue_state(issue) not in {"open", "closed"} or issue.get("revision") != revision:
        raise ValueError("tracker detail identity, state or revision changed")
    if parent.isdigit() and ticket != int(parent) and _extract_parent_from_issue(issue) != int(parent):
        raise ValueError("tracker issue moved to another parent")
    return issue


def ensure_labels(config: dict[str, Any], repo_root: Path | None = None, *, authority: Authority | None = None,
                  tracker: Any = None, parent: str = "labels", operations: dict[str, dict[str, str]] | None = None) -> list[str]:
    """Create each standard label under a separate grant and readback."""
    root = repo_root or find_repo_root()
    authority = _managed_inputs(authority, tracker, root)
    if not isinstance(operations, dict) or set(operations) != {item[0] for item in STANDARD_LABELS}:
        raise ValueError("each standard label requires its own operation and grant")
    ensured = []
    for name, color, description in STANDARD_LABELS:
        operation = operations[name]
        payload = {"name": name, "color": color, "description": description}
        _authorized_effect(authority, tracker, parent, operation["operation_id"], operation["grant_id"],
                           "create-label", payload, lambda obj, expected=payload: obj == expected)
        ensured.append(name)
    return ensured


def parse_csv_items(raw: str) -> list[str]:
    """Split comma-separated items, ignoring 'none' or '-'."""
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "n/a", "-"}:
        return []
    out: list[str] = []
    for part in re.split(r"[,\s]+", cleaned):
        item = part.strip().strip("`")
        if item and item.lower() not in {"none", "n/a", "-"}:
            out.append(item)
    return out


def _stable_dependencies(values: list[str]) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("dependency references must be nonempty strings")
    result = [f"#{int(value.lstrip('#'))}" if value.lstrip("#").isdigit() else value for value in values]
    if any(item == "#0" for item in result) or len(result) != len(set(result)):
        raise ValueError("duplicate or invalid dependency reference")
    return result


def approved_plan_intents(tickets: list[dict[str, Any]], spec_revision: str) -> dict[str, dict[str, Any]]:
    """Create immutable content to be approved before any tracker publication."""
    if not isinstance(spec_revision, str) or not re.fullmatch(r"[0-9a-f]{64}", spec_revision):
        raise ValueError("a full approved spec revision digest is required")
    if not tickets:
        raise ValueError("the approved plan must contain assignments")
    intents: dict[str, dict[str, Any]] = {}
    for ticket in tickets:
        ident = str(ticket["id"])
        if not re.fullmatch(r"[A-Za-z0-9._-]+", ident) or ident == "parent" or ident.isdigit():
            raise ValueError("invalid or reserved assignment ID")
        if ident in intents:
            raise ValueError(f"duplicate assignment {ident}")
        if "labels" in ticket:
            state = bong_contract.validate_labels(ticket["labels"])
        else:
            fields = bong_contract.parse_body(ticket["raw_body"])["fields"]
            state = bong_contract.validate_labels(parse_csv_items(fields.get("labels", "")))
        dependencies = _stable_dependencies(ticket.get("blocked_by", []))
        fields = bong_contract.parse_body(ticket["raw_body"])["fields"]
        if "labels" in fields and bong_contract.validate_labels(parse_csv_items(fields["labels"])) != state:
            raise ValueError(f"assignment {ident} has inconsistent workflow state")
        if _stable_dependencies(parse_csv_items(fields.get("blocked_by", ""))) != dependencies:
            raise ValueError(f"assignment {ident} has inconsistent dependency declarations")
        content = bong_contract.canonical_intent(f"[{ident}] {ticket['title']}", ticket["raw_body"], dependencies)
        content["initial_state"] = state
        content["spec_revision"] = spec_revision
        if state == "ready-for-agent" and (not content["touches"] or not content["criteria"]
                                            or content["verification"].lower() in EMPTY_FIELD_VALUES):
            raise ValueError(f"assignment {ident} needs selectors, identified conditions and verification")
        intents[ident] = {"fingerprint": bong_contract.fingerprint(content), "content": content}
    topological_sort_tickets(tickets)
    return intents


def prepare_approved_plan(authority: Authority, parent: str, tickets: list[dict[str, Any]],
                          approval_id: str, spec_revision: str) -> dict[str, Any]:
    """Persist the complete, approved graph before any publication effect."""
    if not isinstance(authority, Authority):
        raise ValueError("protected authority required")
    if not isinstance(parent, str) or not parent.strip():
        raise ValueError("publication identity required")
    intents = approved_plan_intents(tickets, spec_revision)
    generation = authority.owner_generation()
    return authority.save_intents(authority.project_id, parent, intents, generation, approval=approval_id)


def canonical_issue_intent(issue: dict[str, Any], lookup: Callable[[int], str | None],
                           expected_state: str | None = None) -> dict[str, Any]:
    """Read complete provider detail and resolve numeric blockers to stable local references."""
    state = bong_contract.validate_labels(_extract_labels(issue))
    if expected_state is not None and state != expected_state:
        raise ValueError(f"workflow state {state} is not {expected_state}")
    if issue.get("_bong_external_blockers") or issue.get("_bong_blocker_error"):
        raise ValueError("provider reports an unresolved blocker")
    if issue.get("_bong_blockers_complete") is not True or ("blockedBy" not in issue and "blocked_by" not in issue):
        raise ValueError("provider detail did not establish native blocker completeness")
    blockers = _extract_blockers_from_issue(issue)
    references = [lookup(number) or f"#{number}" for number in blockers]
    body = str(issue.get("body") or issue.get("description") or "")
    return bong_contract.canonical_intent(str(issue.get("title") or ""), body, references)


def compare_approved_intent(approved: dict[str, Any], issue: dict[str, Any],
                            lookup: Callable[[int], str | None], expected_state: str | None = None) -> dict[str, Any]:
    content = approved.get("content")
    if not isinstance(content, dict) or approved.get("fingerprint") != bong_contract.fingerprint(content):
        raise ValueError("approved intent is missing or corrupt")
    current = canonical_issue_intent(issue, lookup, expected_state)
    # The initial state is approved for publication. Later state transitions
    # have their own protected grants and are checked independently above.
    scope = {key: value for key, value in content.items() if key not in {"initial_state", "spec_revision"}}
    return bong_contract.intent_delta(scope, current)


def publication_request(parent: str, ticket: dict[str, Any], dependency_numbers: dict[str, int],
                        operation_id: str) -> dict[str, Any]:
    """Describe the exact tracker effect for a protected approval and grant."""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id):
        raise ValueError("invalid operation ID")
    parent = validate_id(parent)
    local_ref = str(ticket["id"])
    if not re.fullmatch(r"[A-Za-z0-9._-]+", local_ref):
        raise ValueError("invalid local assignment reference")
    state = bong_contract.validate_labels(ticket["labels"])
    if state not in {"ready-for-agent", "needs-human", "needs-grilling"}:
        raise ValueError("assignment has no publishable initial state")
    blockers: list[int] = []
    for reference in ticket.get("blocked_by", []):
        number = dependency_numbers.get(reference)
        if number is None and str(reference).lstrip("#").isdigit():
            number = int(str(reference).lstrip("#"))
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise ValueError(f"unresolved dependency {reference!r}")
        blockers.append(number)
    marker = f"<!-- bong-operation: {operation_id} -->"
    assignment_marker = f"<!-- bong-v10-assignment: {local_ref} -->"
    intent = bong_contract.canonical_intent(f"[{local_ref}] {ticket['title']}", ticket["raw_body"],
                                             _stable_dependencies(ticket.get("blocked_by", [])))
    visible = "\n".join(_masked_lines(ticket["raw_body"].splitlines()))
    if re.search(r"(?m)^<!-- bong-(?:operation|v10-assignment):", visible):
        raise ValueError("assignment body contains reserved operation metadata")
    supplied = ticket.get("touches")
    if supplied is not None and (not isinstance(supplied, list) or sorted(supplied) != intent["touches"]):
        raise ValueError("rendered selectors differ from approved intent")
    rendered = {**ticket, "touches": intent["touches"]}
    return {"title": f"[{local_ref}] {ticket['title']}", "parent": int(parent),
            "labels": list(ticket["labels"]), "blocked_by": blockers,
            "body": format_ticket_issue_body(rendered, parent, blockers) + "\n" + assignment_marker + "\n" + marker + "\n"}


def _authorized_effect(authority: Authority, tracker: Any, parent: str, operation_id: str, grant_id: str,
                       kind: str, payload: dict[str, Any], validate: Callable[[dict[str, Any]], bool],
                       before_submit: Callable[[], None] | None = None,
                       after_readback: Callable[[], None] | None = None) -> dict[str, Any]:
    """Submit once and settle only a complete, independently verified readback.

    The host supplies the protected authority and trusted adapter. On an
    exception after preparation, subsequent calls only reconcile; no second
    submission is attempted even if the remote object is not yet visible.
    """
    if not isinstance(authority, Authority) or tracker is None:
        raise RuntimeError("a protected authority and trusted tracker adapter are required")
    if not isinstance(parent, str) or not parent or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id or ""):
        raise ValueError("invalid operation or parent identity")
    project, generation = authority.project_id, authority.owner_generation()
    operation = authority.begin_operation(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
    status = operation.get("state")
    if status == "new":
        if before_submit is not None:
            before_submit()
        authority.require_effect(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
        tracker.submit(kind, payload, operation_id)
    elif status not in {"pending", "completed"}:
        raise RuntimeError("unexpected protected operation state")
    result = tracker.readback(kind, payload, operation_id)
    if not isinstance(result, dict) or result.get("complete") is not True or not isinstance(result.get("matches"), list):
        if status == "completed":
            raise RuntimeError("tracker readback incomplete for completed operation; reconciliation required")
        raise RuntimeError("tracker readback incomplete; operation remains pending")
    matches = result["matches"]
    if len(matches) != 1 or not isinstance(matches[0], dict) or not validate(matches[0]):
        if status == "completed":
            raise RuntimeError("tracker effect missing, duplicated or different for completed operation; reconciliation required")
        raise RuntimeError("tracker effect missing, duplicated or different; operation remains pending")
    def identity(obj: dict[str, Any]) -> Any:
        if kind == "create-label":
            return obj.get("name")
        if kind == "create-proposal":
            return obj.get("url")
        if kind == "comment":
            return obj.get("id")
        return obj.get("number", obj.get("iid"))
    if not identity(matches[0]):
        raise RuntimeError("tracker readback lacks a stable remote identity")
    if after_readback is not None:
        after_readback()
    if status == "completed":
        recorded = authority.load_operation(project, parent, operation_id)
        proof = recorded.get("proof") if isinstance(recorded, dict) else None
        if (not isinstance(recorded, dict) or recorded.get("outcome") != "completed"
                or not isinstance(proof, dict) or not isinstance(proof.get("object"), dict)
                or identity(proof["object"]) != identity(matches[0])):
            raise RuntimeError("reconciled readback conflicts with protected history")
        if kind == "close-issue" and (not isinstance(proof["object"].get("revision"), str)
                or not proof["object"]["revision"].strip()
                or proof["object"]["revision"] != matches[0].get("revision")):
            raise RuntimeError("closed issue revision differs from protected history; reconcile it")
        return matches[0]
    authority.require_effect(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
    proof = {"complete": True, "operation_id": operation_id, "kind": kind, "object": matches[0]}
    authority.finish_operation(project, parent, operation_id, "completed", generation, proof=proof)
    return matches[0]


def publish_approved_assignment(authority: Authority, tracker: Any, parent: str, ticket: dict[str, Any],
                                dependency_numbers: dict[str, int], approval_id: str, grant_id: str,
                                operation_id: str, spec_revision: str) -> dict[str, Any]:
    """Publish a member of an already-saved plan; bind only verified readback."""
    if not isinstance(authority, Authority):
        raise ValueError("a verified protected authority is required")
    parent = validate_id(parent)
    project, local_ref = authority.project_id, str(ticket["id"])
    approved = authority.load_intent_by_ref(project, parent, local_ref)
    if approved is None or approved.get("approval_id") != approval_id:
        raise ValueError("the current protected plan approval is missing")
    state = bong_contract.validate_labels(ticket["labels"])
    dependencies = _stable_dependencies(ticket.get("blocked_by", []))
    fields = bong_contract.parse_body(ticket["raw_body"])["fields"]
    if _stable_dependencies(parse_csv_items(fields.get("blocked_by", ""))) != dependencies:
        raise ValueError("assignment dependencies differ from the approved body")
    candidate = bong_contract.canonical_intent(f"[{local_ref}] {ticket['title']}", ticket["raw_body"], dependencies)
    candidate["initial_state"] = state
    candidate["spec_revision"] = spec_revision
    if approved["fingerprint"] != bong_contract.fingerprint(candidate) or approved["content"] != candidate:
        raise ValueError("assignment differs from the protected plan")
    expected_mapping: dict[str, int] = {}
    for reference in ticket.get("blocked_by", []):
        if str(reference).lstrip("#").isdigit():
            number = int(str(reference).lstrip("#"))
        else:
            bound = authority.lookup_ticket_id(project, parent, str(reference))
            if bound is None:
                raise ValueError(f"approved dependency {reference!r} is not bound")
            number = int(bound)
            expected_mapping[str(reference)] = number
        if number < 1:
            raise ValueError("invalid dependency number")
    if dependency_numbers != expected_mapping:
        raise ValueError("dependency mapping differs from protected bindings")
    request = publication_request(parent, ticket, expected_mapping, operation_id)
    marker = f"<!-- bong-operation: {operation_id} -->"
    def fresh() -> None:
        current = authority.load_intent_by_ref(project, parent, local_ref)
        revision = tracker.current_spec_revision(parent)
        if (not current or current.get("approval_id") != approval_id or current.get("fingerprint") != approved["fingerprint"]
                or not isinstance(revision, dict) or revision.get("complete") is not True
                or revision.get("revision") != spec_revision):
            raise ValueError("protected plan approval or trusted current spec revision changed")
    def matches(issue: dict[str, Any]) -> bool:
        try:
            def lookup(number: int) -> str | None:
                return authority.lookup_local_ref(project, parent, str(number))
            lines = _masked_issue_body(issue).splitlines()
            return ([line for line in lines if line.startswith("<!-- bong-operation:")] == [marker]
                    and [line for line in lines if line.startswith("<!-- bong-v10-assignment:")]
                    == [f"<!-- bong-v10-assignment: {local_ref} -->"]
                    and _extract_parent_from_issue(issue) == int(parent) and _issue_state(issue) == "open"
                    and not compare_approved_intent(approved, issue, lookup, expected_state=state))
        except (KeyError, TypeError, ValueError):
            return False
    issue = _authorized_effect(authority, tracker, parent, operation_id, grant_id, "create-assignment", request, matches, fresh, fresh)
    number = _issue_num(issue)
    authority.bind_ticket(project, parent, local_ref, str(number), approved["fingerprint"], authority.owner_generation())
    return {"status": "ok", "parent": parent, "ticket": number, "local_ref": local_ref,
            "fingerprint": approved["fingerprint"], "operation_id": operation_id}


def parent_publication_request(title: str, body: str, assignments: list[str], spec_revision: str,
                               operation_id: str) -> dict[str, Any]:
    if (not isinstance(title, str) or not title.strip() or not isinstance(body, str)
            or not re.fullmatch(r"[0-9a-f]{64}", spec_revision or "")
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id or "")
            or not isinstance(assignments, list) or not assignments
            or any(not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", ref) for ref in assignments)
            or len(set(assignments)) != len(assignments)):
        raise ValueError("parent publication requires title, revision, assignments and operation identity")
    if re.search(r"(?m)^<!-- bong-(?:operation|v10-intents|v10-spec-revision):", "\n".join(_masked_lines(body.splitlines()))):
        raise ValueError("parent body contains reserved publication metadata")
    manifest = json.dumps(sorted(assignments), separators=(",", ":"), ensure_ascii=True)
    suffix = (f"<!-- bong-v10-intents: {manifest} -->\n<!-- bong-v10-spec-revision: {spec_revision} -->\n"
              f"<!-- bong-operation: {operation_id} -->\n")
    return {"title": title, "body": body.rstrip() + "\n\n" + suffix, "assignments": sorted(assignments)}


def publish_approved_parent(authority: Authority, tracker: Any, publication_key: str, tickets: list[dict[str, Any]],
                            title: str, body: str, approval_id: str, grant_id: str,
                            operation_id: str, spec_revision: str) -> dict[str, Any]:
    """Create and bind a parent after all child intent has been approved."""
    if not isinstance(authority, Authority):
        raise ValueError("protected authority required")
    expected = approved_plan_intents(tickets, spec_revision)
    saved_set = authority.load_parent_intents(authority.project_id, publication_key)
    if set(saved_set) != set(expected):
        raise ValueError("parent manifest must name the complete approved plan")
    for ref, content in expected.items():
        saved = saved_set[ref]
        if not saved or saved["approval_id"] != approval_id or saved["fingerprint"] != content["fingerprint"]:
            raise ValueError("complete plan approval must precede parent publication")
    payload = parent_publication_request(title, body, list(expected), spec_revision, operation_id)
    def fresh() -> None:
        current = authority.load_parent_intents(authority.project_id, publication_key)
        revision = tracker.current_spec_revision(publication_key)
        if (set(current) != set(expected) or any(current[ref]["fingerprint"] != item["fingerprint"]
                or current[ref]["approval_id"] != approval_id for ref, item in expected.items())
                or not isinstance(revision, dict) or revision.get("complete") is not True
                or revision.get("revision") != spec_revision):
            raise ValueError("protected plan approval or trusted current spec revision changed")
    def matches(issue: dict[str, Any]) -> bool:
        try:
            return (_issue_num(issue) > 0 and _issue_state(issue) == "open" and issue.get("title") == title
                    and str(issue.get("body") or issue.get("description") or "") == payload["body"])
        except (KeyError, ValueError, TypeError):
            return False
    issue = _authorized_effect(authority, tracker, publication_key, operation_id, grant_id, "create-parent", payload, matches, fresh, fresh)
    number = str(_issue_num(issue))
    authority.bind_parent(authority.project_id, publication_key, number, authority.owner_generation())
    return {"status": "ok", "parent": number, "operation_id": operation_id}


_fenced_lines = fenced_lines
_masked_lines = masked_lines


def parse_plan_markdown(text: str) -> dict[str, Any]:
    """Parse structured spec plan markdown into parent metadata and ordered tickets.

    Headings, markers and field lines inside fenced code blocks are not read. A fenced block inside a ticket
    stays part of that ticket's body.
    """
    lines = text.splitlines()
    masked = _masked_lines(lines)
    title = ""
    parent_issue: int | None = None

    for line in masked:
        if not title and line.startswith("# "):
            title = line[2:].strip()
        m_parent = re.search(r"<!--\s*bong-parent:\s*#?(\d+)\s*-->", line)
        if m_parent:
            parent_issue = int(m_parent.group(1))

    if not title:
        raise ValueError("Plan markdown must start with a '# <Title>' heading.")

    ticket_indices: list[tuple[int, str, str]] = []
    for idx, line in enumerate(masked):
        m = TICKET_HEADING_RE.match(line)
        if m:
            ticket_indices.append((idx, m.group(1).strip(), m.group(2).strip()))

    if not ticket_indices:
        raise ValueError("No '### Ticket <ID>: <Title>' sections found in plan.")

    tickets: list[dict[str, Any]] = []
    first_ticket_line = ticket_indices[0][0]
    spec_body = "\n".join(lines[:first_ticket_line]).strip()

    for pos, (start_idx, tid, ttitle) in enumerate(ticket_indices):
        end_idx = ticket_indices[pos + 1][0] if pos + 1 < len(ticket_indices) else len(lines)
        block_lines = lines[start_idx + 1 : end_idx]
        block_masked = masked[start_idx + 1 : end_idx]
        block_text = "\n".join(block_lines).strip()
        contract_error = ""
        try:
            bong_contract.parse_body(block_text)
        except ValueError as exc:
            contract_error = str(exc)

        issue_num: int | None = None
        m_issue = re.search(r"<!--\s*bong-issue:\s*#?(\d+)\s*-->", "\n".join(block_masked))
        if m_issue:
            issue_num = int(m_issue.group(1))

        labels: list[str] = []
        blocked_by: list[str] = []
        touches: list[str] = []
        verification = ""
        field_lines: dict[str, int] = {}  # 1-based file line of each field that is present

        for lineno, bl in enumerate(block_masked, start=start_idx + 2):
            stripped = bl.strip()
            m_lbl = re.match(r"^(?:-\s*)?Labels:\s*(.+)$", stripped, re.IGNORECASE)
            if m_lbl:
                labels = parse_csv_items(m_lbl.group(1))
                field_lines["labels"] = lineno
                continue
            m_blk = re.match(r"^(?:-\s*)?Blocked\s*by:\s*(.+)$", stripped, re.IGNORECASE)
            if m_blk:
                blocked_by = parse_csv_items(m_blk.group(1))
                field_lines["blocked_by"] = lineno
                continue
            m_tch = re.match(r"^(?:-\s*)?Touches:\s*(.+)$", stripped, re.IGNORECASE)
            if m_tch:
                touches = [p.strip().strip("`") for p in m_tch.group(1).split(",") if p.strip() and p.strip().lower() not in {"none", "-"}]
                field_lines["touches"] = lineno
                continue
            m_ver = re.match(r"^(?:-\s*)?Verification:\s*(.+)$", stripped, re.IGNORECASE)
            if m_ver:
                verification = m_ver.group(1).strip()
                field_lines["verification"] = lineno
                continue
            if re.match(r"^(?:-\s*)?Review depth:", stripped, re.IGNORECASE):
                field_lines.setdefault("review_depth", lineno)

        explicit_labels = list(labels)
        if "ticket" not in labels:
            labels.append("ticket")

        tickets.append(
            {
                "id": tid,
                "title": ttitle,
                "header_line": start_idx,
                "issue_number": issue_num,
                "labels": labels,
                "explicit_labels": explicit_labels,
                "blocked_by": blocked_by,
                "touches": touches,
                "verification": verification,
                "field_lines": field_lines,
                "raw_body": block_text,
                "contract_error": contract_error,
            }
        )

    return {
        "title": title,
        "parent_issue": parent_issue,
        "spec_body": spec_body,
        "tickets": tickets,
    }


def _order_tickets(tickets: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Order tickets by their symbolic blockers. Return the ordered tickets and the ids left over.

    Blockers that name no ticket of this plan are ignored here; topological_sort_tickets rejects the unknown ones.
    The ids left over are the tickets of a cycle and the tickets that wait on one.
    """
    by_id = {t["id"]: t for t in tickets}
    order_index = {t["id"]: i for i, t in enumerate(tickets)}
    in_degree: dict[str, int] = {t["id"]: 0 for t in tickets}
    dependents: dict[str, list[str]] = defaultdict(list)

    for ticket in tickets:
        tid = ticket["id"]
        for dep in ticket.get("blocked_by", []):
            if dep in by_id:
                dependents[dep].append(tid)
                in_degree[tid] += 1

    ready = deque(sorted([tid for tid, deg in in_degree.items() if deg == 0], key=lambda x: order_index[x]))
    sorted_list: list[dict[str, Any]] = []
    while ready:
        cur = ready.popleft()
        sorted_list.append(by_id[cur])
        for nxt in dependents[cur]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                ready.append(nxt)
                ready = deque(sorted(ready, key=lambda x: order_index[x]))

    stuck = [tid for tid, deg in in_degree.items() if deg > 0]
    return sorted_list, stuck


def topological_sort_tickets(tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort tickets so symbolic blockers always precede dependents; detect cycles."""
    known = {t["id"] for t in tickets}
    for ticket in tickets:
        for dep in ticket.get("blocked_by", []):
            # An issue number is an existing issue outside this plan; any other name must be a ticket of it.
            if dep not in known and not dep.lstrip("#").isdigit():
                raise ValueError(f"Ticket '{ticket['id']}' declares unknown symbolic blocker '{dep}'.")

    sorted_list, stuck = _order_tickets(tickets)
    if len(sorted_list) != len(tickets):
        raise ValueError(f"Dependency cycle detected among tickets: {', '.join(stuck)}")
    return sorted_list


def _blocker_cycles(tickets: list[dict[str, Any]], stuck: list[str]) -> list[list[str]]:
    """One list per distinct cycle among the stuck tickets, each starting at its earliest ticket in the plan.

    Every stuck ticket waits on another stuck ticket, so following blockers from any of them must come back to a
    ticket already on the path. The ticket list from that repeat on is the cycle.
    """
    by_id = {t["id"]: t for t in tickets}
    order_index = {t["id"]: i for i, t in enumerate(tickets)}
    waiting = set(stuck)
    cycles: list[list[str]] = []
    seen: set[frozenset[str]] = set()
    for start in stuck:
        path = [start]
        while True:
            nxt = next(dep for dep in by_id[path[-1]].get("blocked_by", []) if dep in waiting)
            if nxt in path:
                break
            path.append(nxt)
        cycle = path[path.index(nxt):]
        if frozenset(cycle) in seen:
            continue
        seen.add(frozenset(cycle))
        first = cycle.index(min(cycle, key=order_index.__getitem__))
        cycles.append(cycle[first:] + cycle[:first])
    return cycles


def parse_created_issue_number(platform: str, stdout: str) -> int:
    """Extract created issue number from gh/gt/glab CLI output."""
    text = stdout.strip()
    if platform == "gitea":
        try:
            payload = json.loads(text)
            if isinstance(payload, dict) and "number" in payload:
                return int(payload["number"])
        except json.JSONDecodeError:
            pass
    m_url = re.search(r"/issues(?:/|-/)?(\d+)\b", text)
    if m_url:
        return int(m_url.group(1))
    m_hash = re.search(r"#(\d+)\b", text)
    if m_hash:
        return int(m_hash.group(1))
    m_num = re.search(r"\b(\d+)\b", text)
    if m_num:
        return int(m_num.group(1))
    raise ValueError(f"Unable to parse issue number from {platform} CLI output: {text!r}")


def build_create_issue_cmd(
    platform: str,
    cli: str,
    repo: str,
    title: str,
    labels: list[str],
    parent_num: int | str | None = None,
    blocked_by_nums: list[int | str] | None = None,
    body_text: str | None = None,
) -> tuple[list[str], str | None]:
    """Return (command, stdin_text) to create an issue on gh, gt, or glab.

    parent_num and blocked_by_nums take a placeholder such as "<parent>" or "<T1>" in dry-run output.
    """
    blockers = [str(n) for n in (blocked_by_nums or [])]
    if platform == "gitea":
        cmd = [cli, "issue", "create", "--no-input", "--title", title, "--body-file", "-", "--json", "number,url"]
        if repo:
            cmd.extend(["-R", repo])
        for lbl in labels:
            cmd.extend(["--label", lbl])
        if blockers:
            cmd.extend(["--blocked-by", ",".join(blockers)])
        return cmd, body_text or ""

    if platform == "github":
        cmd = [cli, "issue", "create", "--title", title, "--body-file", "-"]
        if repo:
            cmd.extend(["-R", repo])
        for lbl in labels:
            cmd.extend(["--label", lbl])
        if parent_num is not None:
            cmd.extend(["--parent", str(parent_num)])
        if blockers:
            cmd.extend(["--blocked-by", ",".join(blockers)])
        return cmd, body_text or ""

    if platform == "gitlab":
        cmd = [cli, "issue", "create", "--title", title, "--description", body_text or "", "--yes"]
        if repo:
            cmd.extend(["-R", repo])
        if labels:
            cmd.extend(["--label", ",".join(labels)])
        return cmd, None

    raise ValueError(f"Unsupported platform: {platform}")


def format_ticket_issue_body(
    ticket: dict[str, Any],
    parent_num: int | str,
    blocker_nums: Sequence[int | str],
) -> str:
    """Build canonical issue body preserving Parent, Blocked by, and Touches headers."""
    lines: list[str] = [f"Parent: #{parent_num}"]
    if blocker_nums:
        lines.append("Blocked by: " + ", ".join(f"#{n}" for n in blocker_nums))
    else:
        lines.append("Blocked by: none")
    if ticket.get("touches"):
        lines.append("Touches: " + ", ".join(ticket["touches"]))

    raw_lines = ticket["raw_body"].splitlines()
    # Strip duplicate metadata lines already rendered at top or marker comments. Lines in a fenced block are body text.
    cleaned_lines = []
    for line, inside_fence in zip(raw_lines, _fenced_lines(raw_lines)):
        s = line.strip()
        is_marker = re.match(r"^<!--\s*bong-issue:.*-->$", s)
        is_field = re.match(r"^(?:-\s*)?(?:Parent|Blocked\s*by|Touches|Labels):\s*", s, re.IGNORECASE)
        if not inside_fence and (is_marker or is_field):
            continue
        cleaned_lines.append(line)
    body_rest = "\n".join(cleaned_lines).strip()
    if body_rest:
        lines.append("")
        lines.append(body_rest)
    return "\n".join(lines).strip() + "\n"


def _finding(ticket_id: str | None, line: int | None, code: str, message: str) -> dict[str, Any]:
    return {"ticket": ticket_id, "line": line, "code": code, "message": message}


def _section(text: str, name: str) -> str:
    """Read a Markdown heading or bold section, ignoring fenced headings."""
    lines = text.splitlines()
    masked = _masked_lines(lines)
    heading = re.compile(r"^\s*(?:#{1,6}\s+|\*\*)" + re.escape(name) + r"\s*(?:\*\*)?\s*:?[ \t]*$", re.I)
    boundary = re.compile(r"^\s*(?:#{1,6}\s+|\*\*[^*]+\*\*\s*$)")
    for i, line in enumerate(masked):
        if heading.match(line):
            end = next((j for j in range(i + 1, len(lines)) if boundary.match(masked[j])), len(lines))
            return "\n".join(lines[i + 1:end]).strip()
    return ""


def plan_e2e_command(text: str) -> str:
    """Return the single command in the plan's end-to-end section."""
    section = _section(text, "End-to-End Verification")
    lines = [line.strip().removeprefix("- ").strip().strip('`') for line in section.splitlines()
             if line.strip() and not line.strip().startswith('```')]
    if len(lines) != 1:
        return ""
    command = lines[0]
    if command.lower() in EMPTY_FIELD_VALUES | {"...", "…"} or re.search(r"<[^<>]+>|(?<!\S)(?:\.\.\.|…)(?!\S)", command):
        return ""
    return command


def _plan_has_title(lines: list[str]) -> bool:
    """Same rule as parse_plan_markdown: the first '# ' line with text after it, outside fenced blocks."""
    return any(line.startswith("# ") and line[2:].strip() for line in _masked_lines(lines))


def _near_miss_indexes(lines: list[str]) -> list[int]:
    """0-based indexes of ticket-looking headings that TICKET_HEADING_RE rejects; fenced lines are skipped.

    A candidate is reported when it names a ticket id (anywhere), or when it sits at or after the first
    heading that parses, or when no heading parses. Above that point, an id-less heading such as
    '### Ticket state' is spec text, so it is not reported.
    """
    masked = _masked_lines(lines)
    first_ticket = next((idx for idx, line in enumerate(masked) if TICKET_HEADING_RE.match(line)), None)
    found: list[int] = []
    for idx, line in enumerate(masked):
        m = LOOSE_TICKET_HEADING_RE.match(line)
        if not m or TICKET_HEADING_RE.match(line):
            continue
        names_id = m.group(1) or m.group(2)
        if names_id or first_ticket is None or idx >= first_ticket:
            found.append(idx)
    return found


def _duplicate_id_errors(tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    first_line: dict[str, int] = {}
    out: list[dict[str, Any]] = []
    for ticket in tickets:
        tid = ticket["id"]
        line = ticket["header_line"] + 1
        if tid in first_line:
            out.append(
                _finding(tid, line, "duplicate-id", f"duplicate ticket id {tid}; first defined on line {first_line[tid]}")
            )
        else:
            first_line[tid] = line
    return out


def _ticket_errors(ticket: dict[str, Any], ids: set[str]) -> list[dict[str, Any]]:
    """Errors for one ticket. Blocker rule mirrors topological_sort_tickets, so a lint-clean plan cannot fail publish on it."""
    tid = ticket["id"]
    header = ticket["header_line"] + 1
    field_lines = ticket["field_lines"]
    out: list[dict[str, Any]] = []
    if ticket.get("contract_error"):
        out.append(_finding(tid, header, "invalid-contract", ticket["contract_error"]))
    try:
        bong_contract.validate_labels(set(ticket["labels"]))
        for selector in ticket["touches"]:
            bong_contract.validate_selector(selector)
    except ValueError as exc:
        out.append(_finding(tid, header, "invalid-contract", str(exc)))
    for label in ticket["labels"]:
        if label.startswith(REVIEW_LENS_LABEL_PREFIX) and label in STANDARD_LABEL_NAMES:
            out.append(
                _finding(
                    tid,
                    field_lines.get("labels", header),
                    "review-label",
                    f"label '{label}' records an approved review lens and is set by publish-plan from the "
                    "'Review depth:' line; remove it from Labels and declare the lens there",
                )
            )
        elif label not in STANDARD_LABEL_NAMES:
            out.append(
                _finding(tid, field_lines.get("labels", header), "unknown-label", f"unknown label '{label}'; not a standard label")
            )
    state_labels = [label for label in ticket["labels"] if label in TICKET_STATE_LABELS]
    if len(state_labels) > 1:
        out.append(
            _finding(
                tid,
                field_lines.get("labels", header),
                "multiple-state-labels",
                f"ticket has multiple workflow state labels ({', '.join(state_labels)}); keep only one",
            )
        )
    elif not state_labels and "needs-triage" not in ticket["labels"]:
        out.append(
            _finding(
                tid,
                field_lines.get("labels", header),
                "missing-state-label",
                "ticket has no workflow state label (e.g. ready-for-agent, needs-human, needs-grilling)",
            )
        )
    for ref in ticket["blocked_by"]:
        if ref in ids or ref.lstrip("#").isdigit():
            continue
        out.append(
            _finding(
                tid,
                field_lines.get("blocked_by", header),
                "unknown-blocker",
                f"blocked by '{ref}', which is not a ticket in this plan and not an issue number",
            )
        )
    for entry in ticket["touches"]:
        if re.search(r"\s", entry):
            out.append(
                _finding(
                    tid,
                    field_lines.get("touches", header),
                    "touches-spaces",
                    f"Touches entry '{entry}' contains spaces; separate Touches entries with commas",
                )
            )
        elif entry != "." and matches_no_path(entry):
            out.append(
                _finding(
                    tid,
                    field_lines.get("touches", header),
                    "invalid-touches",
                    f"Touches entry {entry!r} matches no path; name real paths or globs",
                )
            )
    _, depth_error = parse_review_depth(ticket["raw_body"])
    if depth_error:
        out.append(_finding(tid, field_lines.get("review_depth", header), "bad-review-depth", depth_error))
    if "ready-for-agent" not in ticket["labels"]:
        return out
    if "blocked_by" not in field_lines:
        out.append(_finding(tid, header, "missing-blockers", "ready-for-agent ticket must explicitly declare Blocked by (or none)"))
    for name, code in (("Scope", "missing-scope"), ("Out of Scope", "missing-out-of-scope")):
        section = _section(ticket["raw_body"], name)
        content = re.sub(r"(?m)^\s*[-*]\s*", "", section).strip()
        if content.lower() in EMPTY_FIELD_VALUES or content in {"...", "…"}:
            out.append(_finding(tid, header, code, f"ready-for-agent ticket needs a meaningful {name} section"))
    if not ticket["touches"]:
        out.append(
            _finding(tid, field_lines.get("touches", header), "missing-touches", "ready-for-agent ticket has no Touches entry")
        )
    masked_body = "\n".join(_masked_lines(_section(ticket["raw_body"], "Acceptance Criteria").splitlines()))
    criteria = re.findall(r"^[ \t]*-[ \t]*\[ \][ \t]*(.*)$", masked_body, re.MULTILINE)
    if not criteria or any(not criterion.strip() or criterion.strip() in {"...", "…"} for criterion in criteria):
        out.append(
            _finding(tid, header, "missing-acceptance", "ready-for-agent ticket has no '- [ ]' acceptance criterion")
        )
    if ticket["verification"].strip().lower() in EMPTY_FIELD_VALUES:
        out.append(
            _finding(tid, field_lines.get("verification", header), "missing-verification", "ready-for-agent ticket has no Verification command")
        )
    return out


def _ticket_warnings(ticket: dict[str, Any]) -> list[dict[str, Any]]:
    tid = ticket["id"]
    header = ticket["header_line"] + 1
    field_lines = ticket["field_lines"]
    out: list[dict[str, Any]] = []
    if ticket["explicit_labels"] and "ticket" not in ticket["explicit_labels"]:
        out.append(
            _finding(tid, field_lines.get("labels", header), "missing-ticket-label", "labels given without the 'ticket' label")
        )
    if any(entry in {"**", "."} for entry in ticket["touches"]):
        out.append(
            _finding(
                tid,
                field_lines.get("touches", header),
                "broad-touches",
                "Touches is '**' or '.', which covers the whole repository; name the paths",
            )
        )
    ver = ticket["verification"].strip()
    if ver.lower() not in EMPTY_FIELD_VALUES and has_unwrapped_shell_syntax(ver):
        out.append(
            _finding(
                tid,
                field_lines.get("verification", header),
                "shell-syntax-verification",
                "Verification contains shell operators without sh -c; wrap it in sh -c '...'",
            )
        )
    return out


def _cycle_errors(tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One blocker-cycle finding per cycle of Blocked by links, naming its tickets in the order they block each other."""
    by_id = {t["id"]: t for t in tickets}
    _, stuck = _order_tickets(tickets)
    out: list[dict[str, Any]] = []
    for cycle in _blocker_cycles(tickets, stuck):
        ticket = by_id[cycle[0]]
        links = [f"{tid} is blocked by {cycle[(i + 1) % len(cycle)]}" for i, tid in enumerate(cycle)]
        message = f"blocker cycle: {', '.join(links)}; the tickets cannot be ordered for publishing"
        line = ticket["field_lines"].get("blocked_by", ticket["header_line"] + 1)
        out.append(_finding(cycle[0], line, "blocker-cycle", message))
    return out


PLAN_DOMAINS = ("product", "scope", "stakeholders", "workflows", "invariants", "ux", "architecture", "data",
                "apis", "security", "privacy", "performance", "reliability", "infrastructure", "testing",
                "observability", "delivery", "operations", "constraints", "extensions")


def plan_revision(text: str) -> str:
    """Hash approved content; only publication bookkeeping outside code fences is excluded."""
    lines = text.splitlines(keepends=True)
    masked = _masked_lines(text.splitlines())
    marker = re.compile(r"^<!-- bong-(?:publication-id: [0-9a-f]{32}|parent: #?\d+|issue: #?\d+|pending: [A-Za-z0-9._-]+) -->$")
    content = "".join(line for line, visible in zip(lines, masked) if not marker.fullmatch(visible.strip()))
    return hashlib.sha256((content.rstrip("\n") + "\n").encode("utf-8")).hexdigest()


def _plan_placeholder(value: str) -> bool:
    return value.strip().lower() in {"", "...", "tbd", "todo", "none", "n/a"} or bool(re.fullmatch(r"<[^>]+>", value.strip()))


def _current_plan_errors(visible: str, domains: list[tuple[str, str, str]], tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate traceability and deferred gates using one criteria scan per ticket."""
    errors: list[dict[str, Any]] = []
    requirements = re.findall(r"(?m)^- Requirement (REQ-[0-9]+): (.+) \| Tickets: (.+)$", visible)
    if len(re.findall(r"(?m)^- Requirement .*$", visible)) != len(requirements):
        errors.append(_finding(None, None, "requirement-format", "malformed requirement row"))
    if not requirements:
        errors.append(_finding(None, None, "requirements", "add requirement IDs and their ticket mapping"))
    by_id = {ticket["id"]: ticket for ticket in tickets}
    mapped: dict[str, set[str]] = {tid: set() for tid in by_id}
    seen: set[str] = set()
    for req, detail, targets_text in requirements:
        targets = [part.strip() for part in targets_text.split(",")]
        if req in seen or _plan_placeholder(detail) or not targets or any(t not in by_id for t in targets):
            errors.append(_finding(None, None, "requirement-mapping", f"{req} needs a unique ID, description and existing ticket IDs"))
        seen.add(req)
        for tid in targets:
            if tid in mapped:
                mapped[tid].add(req)
    for tid, ticket in by_id.items():
        criteria = "\n".join(_masked_lines(_section(ticket["raw_body"], "Acceptance Criteria").splitlines()))
        checklist = re.findall(r"(?m)^- \[ \] (.*)$", criteria)
        refs = {req for line in checklist for req in re.findall(r"\bREQ-[0-9]+\b", line)}
        if not mapped[tid]:
            errors.append(_finding(tid, None, "unmapped-ticket", "ticket must map to a requirement"))
        for req in sorted(mapped[tid] - refs):
            errors.append(_finding(tid, None, "requirement-acceptance", f"acceptance criteria must reference {req}"))
        if refs - mapped[tid]:
            errors.append(_finding(tid, None, "unknown-requirement", f"criteria reference unmapped requirements: {', '.join(sorted(refs - mapped[tid]))}"))
        for line in checklist:
            outcome = re.sub(r"\bREQ-[0-9]+\b", "", line).strip(" :,-;| ")
            if _plan_placeholder(outcome):
                errors.append(_finding(tid, None, "acceptance-placeholder", "acceptance needs an observable outcome"))
        if _plan_placeholder(ticket["verification"]):
            errors.append(_finding(tid, None, "verification-placeholder", "verification must be an exact command"))
    for name, state, detail in domains:
        if state != "deferred":
            continue
        for field in ("owner", "gate", "impacts"):
            if len(re.findall(rf"\b{field}=\S+", detail)) != 1:
                errors.append(_finding(None, None, "domain-fields", f"deferred domain {name} needs exactly one {field}"))
        rationale = re.sub(r"\b(?:owner|gate|impacts)=\S+", "", detail).strip(" ;,|")
        if _plan_placeholder(rationale):
            errors.append(_finding(None, None, "domain-rationale", f"deferred domain {name} needs a decision or rationale"))
        gate = re.search(r"\bgate=(\S+)", detail)
        owner = re.search(r"\bowner=(\S+)", detail)
        if not owner or _plan_placeholder(owner.group(1)):
            errors.append(_finding(None, None, "domain-owner", f"deferred domain {name} needs a named owner"))
        gate_id = gate.group(1) if gate else ""
        gate_ticket = by_id.get(gate_id)
        if not gate_ticket or not ({"needs-human", "needs-grilling"} & set(gate_ticket["labels"])):
            errors.append(_finding(None, None, "domain-gate", f"deferred domain {name} needs a human or grilling gate ticket"))
        impacted = re.search(r"\bimpacts=(\S+)", detail)
        affected = impacted.group(1).split(",") if impacted else []
        def blocked_by_gate(tid: str) -> bool:
            visited: set[str] = set()
            pending = [tid]
            while pending:
                item = pending.pop()
                if item in visited or item not in by_id:
                    continue
                visited.add(item)
                dependencies = by_id[item]["blocked_by"]
                if gate_id in dependencies:
                    return True
                pending.extend(dependencies)
            return False
        if not affected or any(not blocked_by_gate(tid) for tid in affected):
            errors.append(_finding(None, None, "domain-impact", f"deferred domain {name} needs impacts= ticket IDs blocked by its gate"))
    return errors


def lint_plan(source: Path | str, strict: bool = False) -> dict[str, Any]:
    """Check a plan before publishing. A Path is read from disk; a str is the plan text.

    Returns {"status": "ok" | "fail", "tickets": count, "errors": [...], "warnings": [...]}.
    Each finding is {"ticket", "line", "code", "message"}; warnings never change the status.
    """
    text = source.read_text(encoding="utf-8") if isinstance(source, Path) else source
    lines = text.splitlines()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    masked_lines = _masked_lines(lines)
    first_ticket = next((i for i, line in enumerate(masked_lines) if TICKET_HEADING_RE.match(line)), len(lines))
    visible = "\n".join(masked_lines[:first_ticket])
    format_lines = re.findall(r"(?m)^Bong plan format: (\S+)\s*$", visible)
    format_headers = re.findall(r"(?m)^Bong plan format:.*$", visible)
    current = format_lines == ["2"]
    if strict or format_headers:
        if not current or len(format_headers) != 1:
            errors.append(_finding(None, None, "plan-format", "exactly one Bong plan format: 2 line is required"))
        if current:
            domains = re.findall(r"(?m)^- Domain ([a-z]+): (resolved|n/a|deferred) \| (.+)$", visible)
            raw_domains = re.findall(r"(?m)^- Domain .*$", visible)
            if len(raw_domains) != len(domains):
                errors.append(_finding(None, None, "domain-format", "malformed domain row"))
            for domain in PLAN_DOMAINS:
                rows = [(state, detail) for name, state, detail in domains if name == domain]
                if len(rows) != 1 or _plan_placeholder(rows[0][1]):
                    errors.append(_finding(None, None, "domain", f"domain {domain} needs exactly one disposition and rationale"))
                elif rows[0][0] == "deferred" and not re.search(r"owner=\S+.*gate=\S+", rows[0][1]):
                    errors.append(_finding(None, None, "domain-deferred", f"domain {domain} needs owner and gate"))
            extra = [name for name, _, _ in domains if name not in PLAN_DOMAINS]
            if extra:
                errors.append(_finding(None, None, "domain-unknown", f"unknown domains: {', '.join(extra)}"))

    has_title = _plan_has_title(lines)
    if not has_title:
        errors.append(_finding(None, None, "no-title", "plan has no '# <Title>' heading"))
    tickets: list[dict[str, Any]] = []
    if has_title and any(TICKET_HEADING_RE.match(line) for line in _masked_lines(lines)):
        parsed = parse_plan_markdown(text)
        tickets = parsed["tickets"]
        if not plan_e2e_command(parsed["spec_body"]):
            errors.append(_finding(None, None, "missing-e2e", "plan needs one End-to-End Verification command"))
        elif current and _plan_placeholder(plan_e2e_command(parsed["spec_body"])):
            errors.append(_finding(None, None, "e2e-placeholder", "End-to-End Verification must be an exact command"))
    elif has_title:
        errors.append(_finding(None, None, "no-tickets", "plan has no '### Ticket <ID>: <Title>' section"))

    duplicates = _duplicate_id_errors(tickets)
    errors.extend(duplicates)
    ids = {t["id"] for t in tickets}
    for ticket in tickets:
        errors.extend(_ticket_errors(ticket, ids))
        warnings.extend(_ticket_warnings(ticket))
    if current:
        errors.extend(_current_plan_errors(visible, domains, tickets))
    if not duplicates:
        # With a repeated id the blocker graph is ambiguous; the duplicate-id error is the one to fix first.
        errors.extend(_cycle_errors(tickets))
    for idx in _near_miss_indexes(lines):
        errors.append(
            _finding(
                None,
                idx + 1,
                "near-miss-heading",
                f"'{lines[idx].strip()}' looks like a ticket heading but does not parse as "
                "'### Ticket <ID>: <Title>', so the ticket would be skipped",
            )
        )
    out = {
        "status": "fail" if errors else "ok",
        "tickets": len(tickets),
        "errors": errors,
        "warnings": warnings,
    }
    if current or strict:
        out["revision"] = plan_revision(text)
    return out


class PlanLintError(ValueError):
    """publish_plan refused a plan with lint errors; result is the lint_plan object. Nothing was created."""

    def __init__(self, result: dict[str, Any]) -> None:
        super().__init__(f"plan lint failed with {len(result['errors'])} error(s)")
        self.result = result


def approved_lens_labels(ticket: dict[str, Any], config: dict[str, Any]) -> list[str]:
    """review-<lens> labels for the lenses a plan ticket is approved with: those its 'Review depth:' line declares and
    those config review.deep_paths adds for its Touches. A standard ticket gets none."""
    declared, error = parse_review_depth(ticket["raw_body"])
    lenses = ordered_lenses([*([] if error else declared), *review_floor_lenses(config, ticket["touches"])])
    return [lens_label(lens) for lens in lenses]


def publish_plan(
    plan_path: Path, config: dict[str, Any], repo_root: Path, dry_run: bool = False, lint: bool = True,
    approved_revision: str | None = None,
) -> dict[str, Any]:
    if dry_run:
        return _publish_plan(plan_path, config, repo_root, dry_run, lint, approved_revision)
    raise RuntimeError("publication requires a trusted authority and tracker adapter; use the managed publisher")


def _publish_plan(plan_path: Path, config: dict[str, Any], repo_root: Path, dry_run: bool = False,
                  lint: bool = True, approved_revision: str | None = None) -> dict[str, Any]:
    """Preview a plan using read-only inputs; publication uses protected effects."""
    if not dry_run:
        raise RuntimeError("publication requires a trusted authority and tracker adapter")
    plan_text = plan_path.read_text(encoding="utf-8")
    visible = "\n".join(_masked_lines(plan_text.splitlines()))
    current = bool(re.search(r"(?m)^Bong plan format:", visible))
    if lint or current or approved_revision is not None:
        result = lint_plan(plan_text, strict=current or approved_revision is not None)
        if result["status"] == "fail":
            raise PlanLintError(result)
        if approved_revision is not None and approved_revision != result["revision"]:
            raise ValueError("approved plan revision is stale")
    verify_remote_lock(config, repo_root)
    platform, cli, repo, _ = get_remote_spec(config)
    parsed = parse_plan_markdown(plan_text)
    ordered = topological_sort_tickets(parsed["tickets"])
    if any(item["id"] == "parent" for item in ordered):
        raise ValueError("parent is a reserved ticket ID")
    known = {item["id"]: item["issue_number"] for item in ordered if item.get("issue_number") is not None}
    ids = {item["id"] for item in ordered}
    parent = parsed["parent_issue"] if parsed["parent_issue"] is not None else "<parent>"
    output: dict[str, Any] = {"parent_issue": parent, "parent_created": False, "tickets": [], "warnings": []}
    if parent == "<parent>":
        output["parent_cmd"], _ = build_create_issue_cmd(platform, cli, repo, parsed["title"], [PARENT_SPEC_LABEL],
                                                          body_text=parsed["spec_body"])
    for ticket in ordered:
        tid = ticket["id"]
        if ticket.get("issue_number") is not None:
            output["tickets"].append({"id": tid, "issue_number": ticket["issue_number"], "status": "existing"})
            continue
        blockers: list[int | str] = []
        for dep in ticket.get("blocked_by", []):
            if dep in known:
                blockers.append(known[dep])
            elif dep in ids:
                blockers.append(f"<{dep}>")
            elif dep.lstrip("#").isdigit():
                blockers.append(int(dep.lstrip("#")))
        labels = [*ticket["labels"], *(label for label in approved_lens_labels(ticket, config)
                                           if label not in ticket["labels"])]
        body = format_ticket_issue_body(ticket, parent, blockers)
        cmd, _ = build_create_issue_cmd(platform, cli, repo, f"[{tid}] {ticket['title']}", labels,
                                        parent_num=parent, blocked_by_nums=blockers, body_text=body)
        output["tickets"].append({"id": tid, "cmd": cmd, "blocked_by": blockers, "status": "dry-run"})
    return output


def _extract_labels(issue: dict[str, Any]) -> set[str]:
    raw_labels = issue.get("labels") or []
    out: set[str] = set()
    for lbl in raw_labels:
        if isinstance(lbl, str):
            out.add(lbl.strip())
        elif isinstance(lbl, dict) and "name" in lbl:
            out.add(str(lbl["name"]).strip())
    return out


def _masked_issue_body(issue: dict[str, Any]) -> str:
    raw = str(issue.get("body") or issue.get("description") or "")
    return "\n".join(_masked_lines(raw.splitlines()))


def _extract_parent_from_issue(issue: dict[str, Any]) -> int | None:
    parent_obj = issue.get("parent")
    native = int(parent_obj["number"]) if isinstance(parent_obj, dict) and "number" in parent_obj else parent_obj
    native = native if isinstance(native, int) and not isinstance(native, bool) else None
    fields = bong_contract.parse_body(str(issue.get("body") or issue.get("description") or ""))["fields"]
    value = fields.get("parent")
    if value is not None and not re.fullmatch(r"#?\d+", value):
        raise ValueError("invalid Parent field")
    declared = int(value.lstrip("#")) if value else None
    if native is not None and declared is not None and native != declared:
        raise ValueError("provider and issue Parent disagree")
    return native if native is not None else declared


def _extract_blockers_from_issue(issue: dict[str, Any]) -> list[int]:
    blockers: list[int] = []
    for key in ("blockedBy", "blocked_by"):
        items = issue.get(key, [])
        if not isinstance(items, list):
            raise ValueError("native blockers are not a complete list")
        for item in items:
            number = item.get("number", item.get("iid")) if isinstance(item, dict) else item
            if isinstance(number, bool) or not str(number).isdigit() or int(number) < 1:
                raise ValueError("native blocker identity is invalid")
            if int(number) not in blockers:
                blockers.append(int(number))
    fields = bong_contract.parse_body(str(issue.get("body") or issue.get("description") or ""))["fields"]
    if "blocked_by" in fields:
        for tok in parse_csv_items(fields["blocked_by"]):
            num_str = tok.lstrip("#")
            if not num_str.isdigit():
                raise ValueError(f"unresolved blocker reference {tok!r}")
            val = int(num_str)
            if val not in blockers:
                blockers.append(val)
    return blockers


def _extract_touches_from_issue(issue: dict[str, Any]) -> list[str]:
    fields = bong_contract.parse_body(str(issue.get("body") or issue.get("description") or ""))["fields"]
    if "touches" not in fields:
        return []
    touches = [
        p.strip().strip("`")
        for p in fields["touches"].split(",")
        if p.strip() and p.strip().lower() not in {"none", "-"}
    ]
    for selector in touches:
        bong_contract.validate_selector(selector)
    return touches


def _issue_num(issue: dict[str, Any]) -> int:
    return int(issue.get("number") if issue.get("number") is not None else issue["iid"])


def _issue_state(issue: dict[str, Any]) -> str:
    state = str(issue.get("state") or "").strip().lower()
    if state == "opened":
        return "open"
    if state not in {"open", "closed"}:
        raise ValueError("issue state is missing or unknown")
    return state


BlockerLookup = Callable[[int], dict[str, Any] | None]


def _wave_entry(iss: dict[str, Any], full: bool) -> dict[str, Any]:
    """Return one ready-wave row. Brief rows carry blockers; full rows add blocked_by and body."""
    blockers = _extract_blockers_from_issue(iss)
    entry: dict[str, Any] = {
        "number": _issue_num(iss),
        "title": iss.get("title", ""),
        "labels": sorted(_extract_labels(iss)),
        "touches": _extract_touches_from_issue(iss),
        "blockers": blockers,
    }
    if full:
        entry["blocked_by"] = blockers
        entry["body"] = str(iss.get("body") or iss.get("description") or "")
    return entry


def _blocker_issue(
    b_num: int,
    by_num: dict[int, dict[str, Any] | None],
    lookup: BlockerLookup | None,
) -> dict[str, Any] | None:
    """Return a blocker from the fetched issues, else look it up once by number (None when not found)."""
    if b_num not in by_num:
        by_num[b_num] = lookup(b_num) if lookup is not None else None
    return by_num[b_num]


def _publication_problem(parent_issue: dict[str, Any] | None, children: list[dict[str, Any]]) -> str:
    """Reconcile a published parent's durable ticket identities; unmarked parents are legacy."""
    if parent_issue is None:
        return "The parent issue is missing; inspect the tracker before dispatch."
    body = _masked_issue_body(parent_issue)
    if not body.strip():
        return "Parent issue has an empty body; inspect and restore the approved spec before completion."
    if "<!-- bong-v10-" in body:
        manifests = re.findall(r"(?m)^<!-- bong-v10-intents: (.*?) -->$", body)
        revisions = re.findall(r"(?m)^<!-- bong-v10-spec-revision: ([0-9a-f]{64}) -->$", body)
        try:
            expected = json.loads(manifests[0]) if len(manifests) == 1 else None
        except ValueError:
            expected = None
        if (not isinstance(expected, list) or not expected
                or any(not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", ref) for ref in expected)
                or len(expected) != len(set(expected)) or len(revisions) != 1):
            return "The v10 parent manifest or revision is incomplete."
        found = []
        for child in children:
            markers = re.findall(r"(?m)^<!-- bong-v10-assignment: ([A-Za-z0-9._-]+) -->$", _masked_issue_body(child))
            if len(markers) != 1:
                return "A child has no unique v10 assignment identity."
            found.extend(markers)
        return "" if sorted(found) == sorted(expected) else "Children differ from the approved v10 manifest."
    identities = re.findall(r"(?m)^<!-- bong-publication: ([0-9a-f]{32}):parent -->$", body)
    manifests = re.findall(r"(?m)^<!-- bong-expected-tickets: (.*?) -->$", body)
    is_v2 = bool(re.search(r"(?m)^Bong plan format:\s*2\s*$", body) or "<!-- bong-approved-revision:" in body)
    revisions = re.findall(r"(?m)^<!-- bong-approved-revision: ([0-9a-f]{64}) -->$", body)
    if is_v2 and (len(revisions) != 1 or body.count("<!-- bong-approved-revision:") != 1):
        return "Invalid or missing approved revision on format 2 parent; restore managed metadata before dispatch."
    if not identities and not manifests and "<!-- bong-publication:" not in body and "<!-- bong-expected-tickets:" not in body:
        if not is_v2:
            return ""  # Existing unversioned parents may have marked children from a legacy resume.
    recovery = "Inspect the parent and tracker; restore its approved manifest and resume publish-plan with the original plan."
    if len(identities) != 1 or len(manifests) != 1:
        return f"Invalid or missing parent publication identity or ticket manifest. {recovery}"
    try:
        expected = json.loads(manifests[0])
    except ValueError:
        expected = None
    if (not isinstance(expected, list) or not expected or
            any(not isinstance(t, str) or t == "parent" or not re.fullmatch(r"[A-Za-z0-9._-]+", t) for t in expected) or
            len(set(expected)) != len(expected)):
        return f"Invalid or empty parent ticket manifest. {recovery}"
    key = identities[0]
    found = []
    for child in children:
        markers = re.findall(r"(?m)^<!-- bong-publication: ([0-9a-f]{32}):([A-Za-z0-9._-]+) -->$", _masked_issue_body(child))
        if not markers:
            continue  # Later corrective tickets still have to close, but do not satisfy the manifest.
        if len(markers) != 1 or markers[0][0] != key:
            return f"A child has a missing or mismatched publication identity. {recovery}"
        found.append(markers[0][1])
    if sorted(found) != sorted(expected):
        return f"Published children do not match the parent manifest (expected {expected}, found {found}). {recovery}"
    return ""


def active_reservations(
    issues: list[dict[str, Any]], claims: dict[str, Any], lookup: BlockerLookup | None = None,
) -> dict[str, dict[str, Any]]:
    """Project global path holds and worker use, retaining unreadable pending claims."""
    by_num = {_issue_num(issue): issue for issue in issues}
    active: dict[str, dict[str, Any]] = {}
    for number, issue in by_num.items():
        states = _extract_labels(issue).intersection(TICKET_STATE_LABELS)
        if _issue_state(issue) != "closed" and states.intersection({"in-progress", "in-review", "blocked"}):
            active[str(number)] = {"touches": _extract_touches_from_issue(issue), "working": "in-progress" in states}
    for key, claim in claims.items():
        issue = _blocker_issue(int(key), by_num, lookup)
        if issue is not None and _issue_state(issue) == "closed":
            continue
        states = _extract_labels(issue).intersection(TICKET_STATE_LABELS) if issue is not None else set()
        working = states not in ({"in-review"}, {"blocked"})
        item = active.setdefault(key, {"touches": [], "working": working})
        item["touches"] = list(set(item["touches"] + claim.get("touches", [])))
        item["working"] = item["working"] or working
    return active


def compute_ready_wave(
    all_issues: list[dict[str, Any]],
    parent_id: int,
    max_workers: int = 1,
    lookup: BlockerLookup | None = None,
    full: bool = False,
    claims: dict[str, Any] | None = None,
    complete: bool = False,
) -> dict[str, Any]:
    """Compute maximal conflict-free parallel wave for a parent spec issue.

    lookup fetches a blocker that is not among all_issues; a blocker it cannot find counts as open.
    """
    by_num: dict[int, dict[str, Any] | None] = {_issue_num(iss): iss for iss in all_issues}
    blocker_cache: dict[int, dict[str, Any] | None] = {}
    parent_issue = by_num.get(parent_id)
    project = parent_issue.get("project") if isinstance(parent_issue, dict) else None
    children = [iss for iss in all_issues if _extract_parent_from_issue(iss) == parent_id]
    publication_problem = _publication_problem(parent_issue, children)
    open_children = [iss for iss in children if _issue_state(iss) != "closed"]

    needs_human: list[dict[str, Any]] = []
    needs_grilling: list[dict[str, Any]] = []
    in_progress: list[dict[str, Any]] = []
    in_review: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    not_ready: list[dict[str, Any]] = []
    waiting_on_blockers: list[dict[str, Any]] = []
    ready_candidates: list[dict[str, Any]] = []
    unresolved: set[int] = set()
    incomplete_detail = False

    for listed in sorted(open_children, key=_issue_num):
        number = _issue_num(listed)
        try:
            iss = lookup(number) if lookup is not None else listed
            if (not isinstance(iss, dict) or _issue_num(iss) != number or _issue_state(iss) == "closed"
                    or _extract_parent_from_issue(iss) != parent_id):
                raise ValueError("issue detail is missing, closed or moved")
            if project is not None and iss.get("project") != project:
                raise ValueError("issue detail belongs to another project")
            if listed.get("revision") is not None and iss.get("revision") != listed["revision"]:
                raise ValueError("issue detail changed since the inventory")
            if iss.get("_bong_blockers_complete") is not True or ("blockedBy" not in iss and "blocked_by" not in iss):
                raise ValueError("provider detail did not establish native blocker completeness")
            if iss.get("_bong_external_blockers") or iss.get("_bong_blocker_error"):
                raise ValueError("external or unreadable native blockers")
            bong_contract.validate_labels(_extract_labels(iss))
            entry = _wave_entry(iss, full)
            by_num[number] = iss
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as exc:
            incomplete_detail = True
            not_ready.append({"number": number, "reason": f"detail unavailable or invalid: {exc}"})
            continue
        labels = _extract_labels(iss)

        states = labels.intersection(TICKET_STATE_LABELS)
        if "needs-grilling" in labels or "needs-triage" in labels:
            needs_grilling.append(entry)
            continue
        if len(states) != 1:
            not_ready.append(entry)
            continue
        if "in-progress" in labels:
            in_progress.append(entry)
            continue
        if "in-review" in labels:
            in_review.append(entry)
            continue
        if "blocked" in labels:
            blocked.append(entry)
            continue
        if not labels.intersection({"ready-for-agent", "needs-human"}):
            not_ready.append(entry)
            continue

        open_blockers = []
        human_blockers = []
        for b_num in entry["blockers"]:
            try:
                b_iss = _blocker_issue(b_num, blocker_cache, lookup)
                if b_iss is not None and (_issue_num(b_iss) != b_num or _issue_state(b_iss) not in {"open", "closed"}
                                          or (project is not None and b_iss.get("project") != project)):
                    b_iss = None
            except (ValueError, RuntimeError, OSError, KeyError, TypeError):
                b_iss = None
            if b_iss is None:
                unresolved.add(b_num)
            if b_iss is None or _issue_state(b_iss) != "closed":
                open_blockers.append(b_num)
                if b_iss is not None and "needs-human" in _extract_labels(b_iss):
                    human_blockers.append(b_num)

        external_blockers = iss.get("_bong_external_blockers") or []
        if open_blockers or external_blockers:
            entry["open_blockers"] = open_blockers
            if external_blockers:
                entry["external_blockers"] = external_blockers
            if human_blockers:
                entry["blocked_by_human"] = human_blockers
            waiting_on_blockers.append(entry)
            continue

        if "needs-human" in labels:
            needs_human.append(entry)
        else:
            ready_candidates.append(entry)

    if complete is not True or publication_problem or incomplete_detail:
        reason = (publication_problem or ("complete refreshed issue details are required" if incomplete_detail
                                         else "complete paginated issue inventory is required"))
        not_ready.extend({**item, "reason": reason}
                         for item in ready_candidates + needs_human)
        ready_candidates = []
        needs_human = []
    wave: list[dict[str, Any]] = []
    deferred_conflicts: list[dict[str, Any]] = []
    deferred_capacity: list[dict[str, Any]] = []

    # Tickets that are in progress, in review or blocked hold their Touches locks, so a new wave cannot collide with them.
    active = active_reservations(all_issues, claims or {}, lookup)
    active_touches = [item["touches"] for item in active.values()]
    active_workers = sum(item["working"] for item in active.values())
    max_workers = min(max_workers, 1)

    for cand in ready_candidates:
        conflicts_with_active = str(cand["number"]) in active or any(paths_conflict(cand["touches"], t) for t in active_touches)
        conflicts_with_wave = any(paths_conflict(cand["touches"], picked["touches"]) for picked in wave)
        if conflicts_with_active or conflicts_with_wave:
            deferred_conflicts.append(cand)
        elif active_workers + len(wave) >= max_workers:
            deferred_capacity.append(cand)
        else:
            wave.append(cand)

    stalled = bool(open_children) and not any((wave, in_progress, in_review, needs_human, needs_grilling, not_ready))

    return {
        "parent": parent_id,
        "all_children_closed": complete is True and len(children) > 0 and len(open_children) == 0 and not publication_problem,
        "publication_problem": publication_problem,
        "total_children": len(children),
        "open_children": len(open_children),
        "max_workers": max_workers,
        "stalled": stalled,
        "wave": wave,
        "deferred_conflicts": deferred_conflicts,
        "deferred_capacity": deferred_capacity,
        "waiting_on_blockers": waiting_on_blockers,
        "unresolved_blockers": sorted(unresolved),
        "needs_human": needs_human,
        "needs_grilling": needs_grilling,
        "in_progress": in_progress,
        "in_review": in_review,
        "blocked": blocked,
        "not_ready": not_ready,
    }


def collect_provider_snapshot(adapter: Any, *, expected_scope: tuple[str, str] | None = None) -> list[dict[str, Any]]:
    """Read every page and every blocker detail from a trusted provider adapter.

    The adapter must bind its scope to one canonical project and attest that
    both open and closed issues are included. Pages carry an explicit cursor
    and terminal completeness; omission, loops and failed details hold use.
    """
    scope = adapter.snapshot_scope()
    if (not isinstance(scope, dict) or not isinstance(scope.get("project"), str) or not scope["project"].strip()
            or scope.get("states") != "all"
            or scope.get("platform") not in {"github", "gitea", "gitlab"}):
        raise ValueError("canonical project and complete state scope required")
    if expected_scope is not None and (scope["platform"], scope["project"]) != expected_scope:
        raise ValueError("provider scope differs from the locked project")

    def pages(fetch: Callable[[Any], dict[str, Any]]) -> list[dict[str, Any]]:
        cursor: Any = None
        seen: set[str] = set()
        items: list[dict[str, Any]] = []
        while True:
            page = fetch(cursor)
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                raise ValueError("invalid provider page")
            if any(not isinstance(item, dict) for item in page["items"]):
                raise ValueError("invalid provider page item")
            items.extend(page["items"])
            following = page.get("next")
            if following is None:
                if page.get("complete") is not True:
                    raise ValueError("provider did not prove page completeness")
                return items
            if not isinstance(following, str) or not following or following in seen or page.get("complete") is True:
                raise ValueError("invalid or repeated provider cursor")
            seen.add(following)
            cursor = following

    listed = pages(adapter.issues_page)
    out = []
    numbers: set[int] = set()
    for item in listed:
        number = _issue_num(item)
        if number < 1 or number in numbers:
            raise ValueError("duplicate or invalid issue identity")
        numbers.add(number)
        issue = adapter.issue_detail(number)
        if (not isinstance(issue, dict) or _issue_num(issue) != number or issue.get("project") != scope["project"]
                or not isinstance(issue.get("revision"), str) or not issue["revision"].strip()
                or _issue_state(issue) not in {"open", "closed"} or "labels" not in issue
                or not isinstance(issue.get("title"), str)
                or not isinstance(issue.get("body", issue.get("description")), str)):
            raise ValueError("incomplete issue detail")
        if item.get("revision") is not None and item["revision"] != issue["revision"]:
            raise ValueError("provider detail changed since the issue inventory")
        blockers = pages(lambda cursor: adapter.blockers_page(number, cursor))
        issue = dict(issue)
        issue.pop("blockedBy", None)
        issue.pop("blocked_by", None)
        identities: set[tuple[str, int]] = set()
        local, external = [], []
        for blocker in blockers:
            project = blocker.get("project")
            if not isinstance(project, str) or not project:
                raise ValueError("blocker project identity is missing")
            identity = (project, _issue_num(blocker))
            if identity[1] < 1 or identity in identities:
                raise ValueError("invalid or duplicate blocker identity")
            identities.add(identity)
            (local if project == scope["project"] else external).append(blocker)
        issue["blocked_by"] = local
        issue["_bong_external_blockers"] = external
        issue["_bong_blockers_complete"] = True
        _extract_blockers_from_issue(issue)
        out.append(issue)
    return out


def _collect_issue_pages(
    fetch_page: Callable[[int], list[dict[str, Any]]],
    limit: int | None,
) -> list[dict[str, Any]]:
    """Fetch pages 1, 2, ... until a page adds no new issue or limit is reached; keep at most limit issues.

    A page shorter than the requested size does not stop the walk, because a server may cap the page size
    below the one asked for. The no-new-issue stop also covers a CLI whose --all flag returns every issue
    on each call.
    """
    seen: dict[int, dict[str, Any]] = {}
    page = 1
    while limit is None or len(seen) < limit:
        batch = fetch_page(page)
        if not isinstance(batch, list):
            raise ValueError("invalid provider page")
        if not batch:
            break
        if len({_issue_num(issue) for issue in batch}) != len(batch):
            raise RuntimeError("duplicate issue on a page; completeness is unverified")
        fresh = [iss for iss in batch if _issue_num(iss) not in seen]
        if len(fresh) != len(batch):
            raise RuntimeError("repeated page or issue; completeness is unverified")
        for iss in fresh:
            seen[_issue_num(iss)] = iss
        page += 1
    return list(seen.values())[:limit]


_GITHUB_BLOCKERS_QUERY = """query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    issue(number: $number) {
      number url
      blockedBy(first: 100, after: $cursor) {
        totalCount nodes { id number state url }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}"""


def _github_project(config: dict[str, Any], repo_root: Path) -> tuple[str, str, str, str]:
    """Require the configured repository and locked remote to identify one GitHub project."""
    _, cli, repo, remote_url = get_remote_spec(config)
    project = (normalize_remote_url(remote_url) if remote_url
               else verify_remote_lock(config, repo_root)["normalized_origin"])
    host, separator, path = project.partition("/")
    parts = path.split("/")
    if (not separator or not host or host.startswith("local:") or len(parts) != 2
            or any(not re.fullmatch(r"[a-z0-9_.-]+", part) for part in parts)):
        raise ValueError("GitHub locked repository identity is missing or invalid")
    if repo:
        configured = repo.strip("/").lower().removesuffix(".git")
        if configured not in {path, project} and normalize_remote_url(repo) != project:
            raise ValueError("GitHub configured repository differs from the locked remote")
    return cli, host, parts[0], parts[1]


def _github_issue_identity(url: Any, number: Any) -> tuple[str, int]:
    """Identify an issue by its canonical web URL and its matching number."""
    if (not isinstance(url, str) or not url or any(ord(c) < 33 for c in url)
            or isinstance(number, bool) or not isinstance(number, int) or number < 1):
        raise ValueError("GitHub issue identity is missing or invalid")
    parsed = urlsplit(url)
    segments = parsed.path.strip("/").split("/")
    if (parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment
            or len(segments) != 4 or segments[2] != "issues" or segments[3] != str(number)
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in segments[:2])):
        raise ValueError("GitHub issue URL and number do not agree")
    project = normalize_remote_url(f"{parsed.scheme}://{parsed.netloc}/{segments[0]}/{segments[1]}")
    return project, number


def _github_blocker_nodes(nodes: Any, host: str) -> dict[str, tuple[str, int, str]]:
    if not isinstance(nodes, list):
        raise ValueError("GitHub blocker nodes are incomplete")
    identities: dict[str, tuple[str, int, str]] = {}
    seen_issues: set[tuple[str, int]] = set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("GitHub blocker node is invalid")
        node_id, state = node.get("id"), node.get("state")
        if (not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 1024
                or not isinstance(state, str) or state.upper() not in {"OPEN", "CLOSED"}):
            raise ValueError("GitHub blocker ID or state is invalid")
        project, number = _github_issue_identity(node.get("url"), node.get("number"))
        if project.partition("/")[0] != host or node_id in identities or (project, number) in seen_issues:
            raise ValueError("GitHub blocker identity is duplicate or belongs to another host")
        identities[node_id] = (project, number, state.upper())
        seen_issues.add((project, number))
    return identities


def _github_paged_blockers(
    repo_root: Path, cli: str, host: str, owner: str, name: str, number: int,
    total: int, initial: dict[str, tuple[str, int, str]],
) -> dict[str, tuple[str, int, str]]:
    """Read a truncated connection from the start and verify every cursor and initial node."""
    cursor: str | None = None
    seen_cursors: set[str] = set()
    found: dict[str, tuple[str, int, str]] = {}
    found_issues: set[tuple[str, int]] = set()
    project = f"{host}/{owner}/{name}"
    while True:
        cmd = [cli, "api", "graphql", "--hostname", host, "-f", f"query={_GITHUB_BLOCKERS_QUERY}",
               "-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}"]
        if cursor is not None:
            cmd.extend(["-f", f"cursor={cursor}"])
        response = json.loads(run_cmd(cmd, cwd=repo_root).stdout or "{}")
        if not isinstance(response, dict) or response.get("errors"):
            raise ValueError("GitHub blocker page returned GraphQL errors")
        data = response.get("data")
        repository = data.get("repository") if isinstance(data, dict) else None
        issue = repository.get("issue") if isinstance(repository, dict) else None
        if (not isinstance(repository, dict) or str(repository.get("nameWithOwner", "")).lower() != f"{owner}/{name}"
                or not isinstance(issue, dict) or _github_issue_identity(issue.get("url"), issue.get("number")) != (project, number)):
            raise ValueError("GitHub blocker page changed repository or issue identity")
        connection = issue.get("blockedBy")
        if (not isinstance(connection, dict) or isinstance(connection.get("totalCount"), bool)
                or not isinstance(connection.get("totalCount"), int)
                or connection.get("totalCount") != total):
            raise ValueError("GitHub blocker total changed during pagination")
        page = _github_blocker_nodes(connection.get("nodes"), host)
        page_issues = {(value[0], value[1]) for value in page.values()}
        if set(page).intersection(found) or page_issues.intersection(found_issues):
            raise ValueError("GitHub blocker pages repeat an issue")
        found.update(page)
        found_issues.update(page_issues)
        info = connection.get("pageInfo")
        if (not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool)
                or len(found) > total):
            raise ValueError("GitHub blocker page is incomplete")
        if not info["hasNextPage"]:
            if len(found) != total or any(found.get(key) != value for key, value in initial.items()):
                raise ValueError("GitHub blockers changed or pagination ended early")
            return found
        following = info.get("endCursor")
        if (not page or len(found) >= total or not isinstance(following, str) or not following
                or following in seen_cursors):
            raise ValueError("GitHub blocker cursor is missing or repeated")
        seen_cursors.add(following)
        cursor = following


def _normalize_github_blockers(config: dict[str, Any], repo_root: Path, issue: dict[str, Any],
                               expected_number: int | None = None) -> dict[str, Any]:
    """Normalize gh's complete connection without treating old list output as proof of completeness."""
    if not isinstance(issue, dict):
        raise ValueError("GitHub issue detail is invalid")
    issue = dict(issue)
    issue.pop("_bong_blockers_complete", None)
    issue.pop("_bong_external_blockers", None)
    issue.pop("_bong_blocker_error", None)
    connection = issue.get("blockedBy")
    if "blockedBy" in issue and not isinstance(connection, (list, dict)):
        raise ValueError("GitHub blocker connection is invalid or contradictory")
    if isinstance(connection, dict) and "blocked_by" in issue:
        raise ValueError("GitHub blocker connection is invalid or contradictory")
    parent = issue.get("parent")
    if not isinstance(connection, dict) and parent is None:
        return issue
    cli, host, owner, name = _github_project(config, repo_root)
    project = f"{host}/{owner}/{name}"
    number = issue.get("number")
    if (type(number) is not int or _github_issue_identity(issue.get("url"), number) != (project, number)
            or expected_number is not None and number != expected_number):
        raise ValueError("GitHub issue does not match the configured repository or requested number")
    if parent is not None:
        if not isinstance(parent, dict):
            raise ValueError("GitHub native parent identity is incomplete")
        parent_number = parent.get("number")
        if (type(parent_number) is not int or parent_number == number
                or _github_issue_identity(parent.get("url"), parent_number) != (project, parent_number)):
            raise ValueError("GitHub native parent does not match the configured repository")
    if not isinstance(connection, dict):
        return issue
    total = connection.get("totalCount")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("GitHub blocker count is missing or invalid")
    nodes = _github_blocker_nodes(connection.get("nodes"), host)
    if len(nodes) > total:
        raise ValueError("GitHub blocker count contradicts the nodes")
    if "pageInfo" in connection:
        info = connection["pageInfo"]
        if (not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool)
                or info["hasNextPage"] != (len(nodes) < total)
                or info["hasNextPage"] and (not isinstance(info.get("endCursor"), str) or not info["endCursor"])):
            raise ValueError("GitHub blocker page info contradicts the nodes")
    if len(nodes) < total:
        nodes = _github_paged_blockers(repo_root, cli, host, owner, name, number, total, nodes)
    issue["blockedBy"] = [{"number": item[1]} for item in nodes.values() if item[0] == project]
    issue["_bong_external_blockers"] = [f"{item[0]}#{item[1]}" for item in nodes.values() if item[0] != project]
    issue["_bong_blockers_complete"] = True
    return issue


def list_issues(config: dict[str, Any], repo_root: Path, state: str = "all", limit: int | None = None) -> list[dict[str, Any]]:
    """Fetch every issue for the state from gh, gt, or glab; limit, when given, caps the count."""
    platform, cli, repo, _ = get_remote_spec(config)
    if platform == "github":
        fields = "number,title,body,state,labels,blockedBy,parent,url"
        cap = GITHUB_ISSUE_LIMIT if limit is None else limit
        cmd = [cli, "issue", "list", "--state", state, "--limit", str(cap), "--json", fields]
        if repo:
            cmd.extend(["-R", repo])
        proc = run_cmd(cmd, cwd=repo_root)
        issues = json.loads(proc.stdout or "[]")
        if not isinstance(issues, list):
            raise ValueError("GitHub issue listing is not a list")
        if limit is None and len(issues) >= cap:
            raise RuntimeError(f"gh issue list returned {cap} issues, the fetch limit; the result may be truncated.")
        return [_normalize_github_blockers(config, repo_root, issue) for issue in issues]

    if platform == "gitea":
        fields = "number,title,body,state,labels,url"

        def fetch_gitea(page: int) -> list[dict[str, Any]]:
            cmd = [
                cli, "issue", "list", "--no-input", "--state", state,
                "--limit", str(GITEA_PAGE_SIZE), "--page", str(page), "--json", fields,
            ]
            if repo:
                cmd.extend(["-R", repo])
            return json.loads(run_cmd(cmd, cwd=repo_root).stdout or "[]")

        return _collect_issue_pages(fetch_gitea, limit)

    if platform == "gitlab":

        def fetch_gitlab(page: int) -> list[dict[str, Any]]:
            cmd = [cli, "issue", "list", "--output", "json", "--per-page", str(GITLAB_PAGE_SIZE), "--page", str(page)]
            if state == "all":
                cmd.append("--all")
            elif state == "closed":
                cmd.append("--closed")
            if repo:
                cmd.extend(["-R", repo])
            return json.loads(run_cmd(cmd, cwd=repo_root).stdout or "[]")

        return _collect_issue_pages(fetch_gitlab, limit)

    raise ValueError(f"Unsupported platform: {platform}")


def list_triage_issues(all_issues: list[dict[str, Any]], parent: int | None = None) -> list[dict[str, Any]]:
    """Filter open issues needing triage or grilling."""
    out: list[dict[str, Any]] = []
    for iss in all_issues:
        if _issue_state(iss) == "closed" or (parent is not None and _extract_parent_from_issue(iss) != parent):
            continue
        labels = _extract_labels(iss)
        if "needs-triage" in labels or "needs-grilling" in labels or not (labels & TRIAGE_SKIP_LABELS):
            out.append(
                {
                    "number": _issue_num(iss),
                    "title": iss.get("title", ""),
                    "labels": sorted(labels),
                    "url": iss.get("url") or iss.get("web_url", ""),
                }
            )
    return sorted(out, key=lambda x: x["number"])


def ticket_view(config: dict[str, Any], repo_root: Path, ticket_id: str) -> dict[str, Any]:
    """Fetch single issue details JSON."""
    platform, cli, repo, _ = get_remote_spec(config)
    tid = ticket_id.lstrip("#")
    if platform == "github":
        cmd = [cli, "issue", "view", tid, "--json", "number,title,body,state,labels,blockedBy,parent,comments,url"]
    elif platform == "gitea":
        cmd = [cli, "issue", "view", tid, "--no-input", "--json", "number,title,body,state,labels,blocked_by,comments,url"]
    else:
        cmd = [cli, "issue", "view", tid, "--comments", "--output", "json"]
    if repo:
        cmd.extend(["-R", repo])
    proc = run_cmd(cmd, cwd=repo_root)
    issue = json.loads(proc.stdout or "{}")
    if platform == "github":
        return _normalize_github_blockers(config, repo_root, issue, int(validate_id(tid)))
    if platform == "gitlab":
        project = str(issue.get("project_id") or repo or normalize_remote_url(get_remote_spec(config)[3]).partition("/")[2])
        if not project:
            raise ValueError("Cannot identify GitLab project for native blockers")
        links: list[dict[str, Any]] = []
        seen: set[tuple[Any, ...]] = set()
        page = 1
        while True:
            endpoint = f"projects/{quote(project, safe='')}/issues/{tid}/links?per_page=100&page={page}"
            response = run_cmd([cli, "api", endpoint], cwd=repo_root)
            batch = json.loads(response.stdout or "[]")
            if not isinstance(batch, list):
                raise ValueError("GitLab issue links response is not a list")
            fresh = []
            for link in batch:
                if not isinstance(link, dict):
                    raise ValueError("Invalid GitLab issue link")
                key = (link.get("issue_link_id"), link.get("project_id"), link.get("iid"), link.get("link_type"))
                if key not in seen:
                    seen.add(key)
                    fresh.append(link)
            if not batch:
                break
            if len(fresh) != len(batch):
                raise ValueError("GitLab link pages repeated; blocker completeness is unverified")
            links.extend(fresh)
            page += 1
        local = []
        external = []
        for link in links:
            if not isinstance(link, dict) or link.get("link_type") != "is_blocked_by":
                continue
            project_id = issue.get("project_id")
            same_project = project_id is not None and link.get("project_id") == project_id
            if project_id is None:
                from urllib.parse import urlparse
                url_path = urlparse(str(link.get("web_url", ""))).path.strip("/")
                same_project = url_path.startswith(project.strip("/") + "/-/issues/")
            if same_project and str(link.get("iid", "")).isdigit():
                local.append(int(link["iid"]))
            elif str(link.get("state", "")).lower() != "closed":
                external.append(link.get("web_url") or f"project {link.get('project_id')} issue {link.get('iid')}")
        issue["blocked_by"] = list(issue.get("blocked_by") or []) + local
        issue["_bong_external_blockers"] = external
        issue["_bong_blockers_complete"] = True
    return issue


def ticket_comments(config: dict[str, Any], repo_root: Path, ticket_id: str) -> list[dict[str, Any]]:
    """Comments of one issue on Gitea, where `issue view --json comments` gives only a count."""
    _, cli, repo, _ = get_remote_spec(config)
    tid = ticket_id.lstrip("#")
    cmd = [
        cli, "issue", "comment", "list", tid, "--no-input",
        "--limit", str(GITEA_COMMENT_LIMIT), "--json", "author,body,created_at,url",
    ]
    if repo:
        cmd.extend(["-R", repo])
    proc = run_cmd(cmd, cwd=repo_root)
    comments = json.loads(proc.stdout or "[]")
    if not isinstance(comments, list):
        raise ValueError(f"comment list for issue #{tid} is not a JSON list")
    return comments


def _add_gitea_comments(config: dict[str, Any], repo_root: Path, tid: str, raw: dict[str, Any]) -> None:
    """Replace the view's comment count with the comment list; a failed listing keeps the view and says why."""
    try:
        raw["comments"] = ticket_comments(config, repo_root, tid)
    except (RuntimeError, ValueError) as exc:
        raw["comments_error"] = f"could not list the comments of issue #{tid}: {exc}"


def ticket_brief(issue: dict[str, Any]) -> dict[str, Any]:
    """Return the default ticket-view row: no body or comments."""
    brief: dict[str, Any] = {
        "number": _issue_num(issue),
        "title": issue.get("title", ""),
        "labels": sorted(_extract_labels(issue)),
        "touches": _extract_touches_from_issue(issue),
        "blockers": _extract_blockers_from_issue(issue),
    }
    if "state" in issue:
        brief["state"] = issue["state"]
    return brief


def issue_lookup(config: dict[str, Any], repo_root: Path) -> BlockerLookup:
    """Return a lookup that fetches one issue by number, or None when the tracker cannot find it."""

    def lookup(num: int) -> dict[str, Any] | None:
        try:
            return ticket_view(config, repo_root, str(num))
        except (RuntimeError, ValueError):
            return None

    return lookup


def build_label_edit_cmd(
    platform: str,
    cli: str,
    repo: str,
    tid: str,
    add_labels: list[str],
    remove_labels: list[str],
) -> list[str]:
    """Build the one-call label edit on an issue for gh, gt, or glab."""
    if platform == "github":
        cmd = [cli, "issue", "edit", tid]
        for lbl in add_labels:
            cmd.extend(["--add-label", lbl])
        for lbl in remove_labels:
            cmd.extend(["--remove-label", lbl])
    elif platform == "gitea":
        cmd = [cli, "issue", "edit", tid, "--no-input"]
        for lbl in add_labels:
            cmd.extend(["--add-label", lbl])
        for lbl in remove_labels:
            cmd.extend(["--remove-label", lbl])
    elif platform == "gitlab":
        cmd = [cli, "issue", "update", tid]
        if add_labels:
            cmd.extend(["--label", ",".join(add_labels)])
        if remove_labels:
            cmd.extend(["--unlabel", ",".join(remove_labels)])
    else:
        raise ValueError(f"Unsupported platform: {platform}")
    if repo:
        cmd.extend(["-R", repo])
    return cmd


def label_edit_request(ticket_id: str, add: list[str], remove: list[str], before_labels: list[str] | None,
                       expected_revision: str) -> dict[str, Any]:
    tid = int(validate_id(ticket_id))
    if (not isinstance(before_labels, list) or not all(isinstance(v, str) and v.strip() for v in before_labels)
            or not isinstance(expected_revision, str) or not expected_revision.strip()):
        raise ValueError("prior labels and revision are required")
    if (not add and not remove) or any(not isinstance(v, str) or not v.strip() for v in add + remove):
        raise ValueError("provide nonempty label changes")
    if len(set(before_labels)) != len(before_labels) or set(add) & set(remove):
        raise ValueError("duplicate or contradictory label changes")
    desired = (set(before_labels) | set(add)) - set(remove)
    bong_contract.validate_labels(desired)
    return {"ticket": tid, "add": sorted(set(add)), "remove": sorted(set(remove)),
            "before_labels": sorted(before_labels), "expected_revision": expected_revision}


def ticket_label(config: dict[str, Any], repo_root: Path, ticket_id: str, add: list[str], remove: list[str], *,
                 authority: Authority | None = None, tracker: Any = None, parent: str = "",
                 operation_id: str = "", grant_id: str = "", before_labels: list[str] | None = None,
                 expected_revision: str = "") -> dict[str, Any]:
    """Apply an exact, separately authorized label edit."""
    authority = _managed_inputs(authority, tracker, repo_root)
    payload = label_edit_request(ticket_id, add, remove, before_labels, expected_revision)
    desired = (set(payload["before_labels"]) | set(payload["add"])) - set(payload["remove"])
    def fresh() -> None:
        issue = _current_issue(tracker, payload["ticket"], parent, expected_revision)
        if _extract_labels(issue) != set(payload["before_labels"]):
            raise ValueError("issue labels changed since approval")
    def matches(obj: dict[str, Any]) -> bool:
        return _issue_num(obj) == payload["ticket"] and _extract_labels(obj) == desired
    _authorized_effect(authority, tracker, parent, operation_id, grant_id, "edit-labels", payload, matches, fresh)
    return {"ticket": payload["ticket"], "edited": True, "operation_id": operation_id}


def ticket_state(
    config: dict[str, Any],
    repo_root: Path,
    ticket_id: str,
    state: str,
    *,
    state_path: str = DEFAULT_STATE_PATH,
    approved: bool = False,
) -> dict[str, Any]:
    """Set one workflow state label and remove the other state labels and needs-triage in one edit call.

    ready-for-agent sends the issue text to a worker, so it needs the user's approved decision ready-<T> for the
    ticket as it reads now (require_ticket_decision). approved is for internal callers that already hold the
    user's approval, such as release-ticket; the CLI never passes it.
    """
    if state not in TICKET_STATE_LABELS:
        raise ValueError(f"Unknown ticket state {state!r}; expected one of {', '.join(TICKET_STATE_LABELS)}.")
    tid = validate_id(ticket_id)
    if state == READY_STATE and not approved:
        verify_remote_lock(config, repo_root)
        issue = ticket_view(config, repo_root, tid)
        question = (
            f"Mark ticket #{tid} ready-for-agent, so a worker gets its body as ticket-view {tid} --full shows it "
            "and its Verification command runs at the gate?"
        )
        require_ticket_decision(
            repo_root, state_path, tid, issue, READY_DECISION, question, "ticket-state ready-for-agent"
        )
    # A ticket that has a state has been triaged, so needs-triage goes in the same edit.
    others = [lbl for lbl in TICKET_STATE_LABELS if lbl != state] + ["needs-triage"]
    ticket_label(config, repo_root, tid, [state], others)
    return {"status": "ok", "issue": tid, "state": state}


def _read_text_arg(body: str | None, body_file: str | None) -> str:
    if body is not None:
        return body
    if body_file is not None:
        return Path(body_file).read_text(encoding="utf-8")
    return ""


def build_issue_edit_cmd(
    platform: str,
    cli: str,
    repo: str,
    tid: str,
    title: str | None = None,
    body_text: str | None = None,
) -> tuple[list[str], str | None]:
    """Return (command, stdin_text) to edit an issue's title and/or body on gh, gt, or glab."""
    if platform == "github":
        cmd = [cli, "issue", "edit", tid]
        stdin_text = body_text
        if title is not None:
            cmd.extend(["--title", title])
        if body_text is not None:
            cmd.extend(["--body-file", "-"])
    elif platform == "gitea":
        cmd = [cli, "issue", "edit", tid, "--no-input"]
        stdin_text = body_text
        if title is not None:
            cmd.extend(["--title", title])
        if body_text is not None:
            cmd.extend(["--body-file", "-"])
    elif platform == "gitlab":
        cmd = [cli, "issue", "update", tid]
        stdin_text = None
        if title is not None:
            cmd.extend(["--title", title])
        if body_text is not None:
            cmd.extend(["--description", body_text])
    else:
        raise ValueError(f"Unsupported platform: {platform}")
    if repo:
        cmd.extend(["-R", repo])
    return cmd, stdin_text


def issue_edit_request(ticket_id: str, title: str | None, body_text: str | None,
                       expected_revision: str) -> dict[str, Any]:
    tid = int(validate_id(ticket_id))
    if title is None and body_text is None:
        raise ValueError("provide a title or body")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError("title must not be empty")
    if body_text is not None and not isinstance(body_text, str):
        raise ValueError("body must be text")
    if not isinstance(expected_revision, str) or not expected_revision.strip():
        raise ValueError("current issue revision required")
    return {"ticket": tid, "title": title, "body": body_text, "expected_revision": expected_revision}


def ticket_edit(config: dict[str, Any], repo_root: Path, ticket_id: str, title: str | None = None,
                body_text: str | None = None, *, authority: Authority | None = None, tracker: Any = None,
                parent: str = "", operation_id: str = "", grant_id: str = "",
                expected_revision: str = "") -> dict[str, Any]:
    """Edit an issue only at the approved current revision."""
    authority = _managed_inputs(authority, tracker, repo_root)
    payload = issue_edit_request(ticket_id, title, body_text, expected_revision)
    def fresh() -> None:
        issue = _current_issue(tracker, payload["ticket"], parent, expected_revision)
        if body_text is not None:
            pattern = r"(?m)^<!-- bong-(?:operation|publication|expected-tickets|approved-revision|v10-assignment|v10-intents|v10-spec-revision): .*? -->$"
            old = re.findall(pattern, _masked_issue_body(issue))
            new = re.findall(pattern, "\n".join(_masked_lines(body_text.splitlines())))
            if old != new:
                raise ValueError("managed publication markers must be preserved")
    def matches(obj: dict[str, Any]) -> bool:
        return (_issue_num(obj) == payload["ticket"] and (title is None or obj.get("title") == title)
                and (body_text is None or obj.get("body", obj.get("description")) == body_text))
    _authorized_effect(authority, tracker, parent, operation_id, grant_id, "edit-issue", payload, matches, fresh)
    return {"ticket": payload["ticket"], "edited": True, "operation_id": operation_id}


def comment_request(ticket_id: str, body_text: str, operation_id: str) -> dict[str, Any]:
    if not isinstance(body_text, str) or not body_text.strip():
        raise ValueError("comment must not be empty")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id or ""):
        raise ValueError("invalid operation ID")
    if re.search(r"(?m)^<!-- bong-operation:", "\n".join(_masked_lines(body_text.splitlines()))):
        raise ValueError("comment contains reserved operation metadata")
    return {"ticket": int(validate_id(ticket_id)), "body": body_text.rstrip() + f"\n\n<!-- bong-operation: {operation_id} -->\n"}


def ticket_comment(config: dict[str, Any], repo_root: Path, ticket_id: str, body_text: str, *,
                   authority: Authority | None = None, tracker: Any = None, parent: str = "",
                   operation_id: str = "", grant_id: str = "") -> dict[str, Any]:
    """Post one comment with a stable operation marker and verified readback."""
    authority = _managed_inputs(authority, tracker, repo_root)
    payload = comment_request(ticket_id, body_text, operation_id)
    def matches(obj: dict[str, Any]) -> bool:
        return obj.get("ticket") == payload["ticket"] and obj.get("body") == payload["body"]
    _authorized_effect(authority, tracker, parent, operation_id, grant_id, "comment", payload, matches)
    return {"ticket": payload["ticket"], "commented": True, "operation_id": operation_id}


class EvidenceError(ValueError):
    """ticket_close refused: the ticket's evidence files or rule results do not pass at its head."""

    def __init__(self, ticket: str, problems: list[str]) -> None:
        super().__init__(f"Refusing to close ticket #{ticket}: " + "; ".join(problems))
        self.ticket = ticket
        self.problems = problems


class DecisionRequiredError(EvidenceError):
    """A command refused until the user approves decision (key, revision, question) under spec parent."""

    def __init__(self, ticket: str, problems: list[str], decision: dict[str, Any]) -> None:
        super().__init__(ticket, problems)
        self.decision = decision


# Decision keys and revision prefixes the tracker computes and enforces itself, per ticket.
CLOSE_DECISION = ("human", "close")
READY_DECISION = ("ready", "ready")


def ticket_revision(prefix: str, tid: str, issue: dict[str, Any]) -> str:
    """<prefix>-<12 hex>: a hash of the ticket number, title and raw body, so an edit voids an earlier approval."""
    body = str(issue.get("body") or issue.get("description") or "")
    inputs = [int(tid), str(issue.get("title") or ""), body]
    return f"{prefix}-{hashlib.sha256(json.dumps(inputs, ensure_ascii=True).encode('ascii')).hexdigest()[:12]}"


def require_ticket_decision(
    repo_root: Path,
    state_path: str,
    tid: str,
    issue: dict[str, Any],
    kind: tuple[str, str],
    question: str,
    command: str,
) -> None:
    """Raise DecisionRequiredError unless decision <key>-<tid> is approved for the live ticket's revision.

    The decision belongs to this ticket's parent, or the ticket's own number when it has none.
    """
    from bong_runtime import _approved

    key, revision = f"{kind[0]}-{tid}", ticket_revision(kind[1], tid, issue)
    parent = _extract_parent_from_issue(issue) or int(tid)
    if _approved(load_state(state_path, repo_root), key, revision, scope=str(parent)):
        return
    problem = (
        f"{command} needs the user's recorded approval for ticket #{tid} as it reads now. Open decision {key} "
        f"revision {revision} under spec #{parent} with decision-open, ask the user and record the answer; "
        f"approve lets {command} continue"
    )
    raise DecisionRequiredError(
        tid, [problem], {"parent": parent, "key": key, "revision": revision, "question": question}
    )


def _rule_evidence_problems(
    config: dict[str, Any], repo_root: Path, tid: str, head: str, issue: dict[str, Any] | None = None
) -> list[str]:
    """Problems that block closing a ticket at head: the rules file, the evidence files and the rule results.

    This is the check land-ticket and close-wave make (bong_flow), read from the main checkout's rules. Only the
    must rules the ticket's gate ran under bind the rule results. The issue, when read, gives the review depth of
    legacy evidence that recorded no brief.
    """
    # bong_flow imports this module when it loads, so it is imported here, when both are loaded.
    import bong_flow

    parsed = bong_flow.load_rules(repo_root)
    try:
        applied = bong_flow._ticket_applying_must(config, repo_root, int(tid), parsed)
    except (RuntimeError, ValueError, OSError) as exc:
        return [f"cannot read ticket #{tid} for its Touches: {bong_flow._one_line(exc)}"]
    live = bong_flow._issue_brief(issue, config) if issue is not None else None
    return bong_flow._historical_evidence_problems(repo_root, int(tid), head, parsed, applied, live)


def _in_spec_branch(repo_root: Path, head: str, branch: str | None = None) -> bool:
    """True when the commit is in branch (bong/spec-<N>) or, without one, in any local bong/spec-* branch."""
    pattern = branch or "bong/spec-*"
    return bool(run_cmd(["git", "branch", "--list", pattern, "--contains", head], cwd=repo_root).stdout.strip())


def _is_parent_spec(issue: dict[str, Any]) -> bool:
    return PARENT_SPEC_LABEL in _extract_labels(issue)


def _issue_or_error(config: dict[str, Any], repo_root: Path, tid: str) -> tuple[dict[str, Any] | None, str]:
    """The issue a close acts on, or None with the reason it could not be read."""
    try:
        return ticket_view(config, repo_root, tid), ""
    except (RuntimeError, ValueError, OSError) as exc:
        return None, str(exc)


def _landing_spec_branch(
    tid: str, parent: str | int | None, issue: dict[str, Any] | None, read_error: str
) -> str | None:
    """The bong/spec-<P> a ticket must be landed in to close: P from the caller, else from its issue; None if neither.

    Only close_wave passes a parent, after bong_flow._not_closable has checked that the issue names it. The CLI
    never does, so it reads the parent from the issue, which an unreadable issue refuses.
    """
    if parent is not None:
        return f"bong/spec-{validate_id(parent)}"
    if issue is None:
        raise EvidenceError(tid, [f"cannot read ticket #{tid} for its parent: {read_error}"])
    named = _extract_parent_from_issue(issue)
    return None if named is None else f"bong/spec-{named}"


def _check_ticket_evidence(
    config: dict[str, Any],
    repo_root: Path,
    tid: str,
    parent: str | int | None,
    issue: dict[str, Any] | None,
    read_error: str,
) -> str:
    """Return the head of bong/ticket-<tid> when its evidence, rule results and landing pass; raise EvidenceError."""
    branch = f"bong/ticket-{tid}"
    if not _ref_exists(repo_root, f"refs/heads/{branch}"):
        raise EvidenceError(
            tid,
            [f"ticket branch {branch} was not found; a ticket without code needs --no-evidence \"<reason>\""],
        )
    head = ticket_head_sha(repo_root, tid)
    problems = _rule_evidence_problems(config, repo_root, tid, head, issue)
    if problems:
        raise EvidenceError(tid, problems)
    spec = _landing_spec_branch(tid, parent, issue, read_error)
    if spec is None and not _in_spec_branch(repo_root, head):
        raise EvidenceError(tid, ["ticket branch is not merged into its spec branch; run land-ticket"])
    if spec is not None and not _in_spec_branch(repo_root, head, spec):
        raise EvidenceError(tid, [f"ticket branch bong/ticket-{tid} is not merged into {spec}; run land-ticket"])
    return head


def _open_prototype_dependents(
    issues: list[dict[str, Any]], ticket: int, parent: int | None,
) -> list[int]:
    """Find direct and indirect open dependents in the prototype's spec."""
    downstream: dict[int, list[int]] = defaultdict(list)
    for issue in issues:
        if _issue_state(issue) == "closed" or _extract_parent_from_issue(issue) != parent:
            continue
        number = _issue_num(issue)
        for blocker in _extract_blockers_from_issue(issue):
            downstream[blocker].append(number)
    affected = {ticket}
    pending = deque([ticket])
    while pending:
        for number in downstream.get(pending.popleft(), []):
            if number not in affected:
                affected.add(number)
                pending.append(number)
    return sorted(affected - {ticket})


def _design_blob(path: Path, checkout: Path) -> str:
    """Hash the file as Git would stage it at docs/design.md, including line-ending conversion."""
    result = run_cmd(
        ["git", "hash-object", "--path=docs/design.md", "--", str(path)],
        cwd=checkout,
    )
    return result.stdout.strip()


def _verify_prototype_design(
    config: dict[str, Any],
    repo_root: Path,
    tid: str,
    issue: dict[str, Any],
    approved_design: str | None,
    config_path: str,
) -> dict[str, Any]:
    """Check approved design against the committed UI base and already-existing dependent worktrees."""
    from bong_worktree import (
        _branch_exists,
        _checked_out_worktrees,
        _default_base_branch,
        _spec_branch,
        _spec_worktree,
        _ticket_branch,
        _ticket_worktree,
    )

    design_path = "docs/design.md"
    approved = repo_root / (approved_design if approved_design is not None else design_path)
    if not approved.is_file():
        raise EvidenceError(tid, [f"Approved design file {approved} is missing; supply it with --approved-design."])
    approved_bytes = approved.read_bytes()
    design = approved_bytes.decode("utf-8")
    header_lines: list[str] = []
    for line in _masked_lines(design.splitlines()):
        if re.match(r"\s*##\s+", line):
            break
        header_lines.append(line)
    status_lines = [line.strip() for line in header_lines if re.match(r"\s*Status\s*:", line, re.I)]
    if status_lines != ["Status: active"]:
        raise EvidenceError(tid, [f"Approved design {approved} must contain exactly one explicit Status: active line."])
    hashed = subprocess.run(
        ["git", "hash-object", "--path=docs/design.md", "--stdin"],
        cwd=repo_root,
        input=approved_bytes,
        capture_output=True,
    )
    if hashed.returncode != 0:
        raise EvidenceError(tid, [f"Cannot hash approved design {approved}: {hashed.stderr.decode(errors='replace').strip()}"])
    blob = hashed.stdout.decode("ascii").strip()

    parent = _extract_parent_from_issue(issue)
    spec_branch = _spec_branch(parent) if parent is not None else None
    active_spec = spec_branch is not None and _branch_exists(repo_root, spec_branch)
    base = f"refs/heads/{spec_branch}" if active_spec else _default_base_branch(repo_root, config_path)
    refs = [base]
    branches = {spec_branch} if active_spec else set()
    checkouts = _checked_out_worktrees(repo_root)
    problems = []
    if parent is not None:
        spec_path = _spec_worktree(repo_root, parent).resolve()
        if (spec_path.exists() or spec_path in checkouts) and (
            checkouts.get(spec_path) != spec_branch or not (spec_path / ".git").exists()
        ):
            problems.append(f"{spec_path} must check out {spec_branch}; restore that worktree before closing the prototype.")
    issues = list_issues(config, repo_root, state="open")
    if get_remote_spec(config)[0] in {"gitea", "gitlab"}:
        # List responses can omit native links, including a parent used to select candidates.
        hydrated = []
        for candidate in issues:
            number = _issue_num(candidate)
            if number == int(tid):
                hydrated.append(issue)
                continue
            candidate_parent = _extract_parent_from_issue(candidate)
            if candidate_parent is not None and candidate_parent != parent:
                continue
            try:
                full = ticket_view(config, repo_root, str(number))
            except (RuntimeError, ValueError, OSError) as exc:
                raise EvidenceError(tid, [f"Cannot inspect native dependencies for ticket #{number}: {exc}"]) from exc
            hydrated.append(full)
        issues = hydrated
    for dependent in _open_prototype_dependents(issues, int(tid), parent):
        branch = _ticket_branch(dependent)
        path = _ticket_worktree(repo_root, dependent).resolve()
        if _branch_exists(repo_root, branch):
            refs.append(f"refs/heads/{branch}")
            branches.add(branch)
        if (path.exists() or path in checkouts) and (
            checkouts.get(path) != branch or not (path / ".git").exists()
        ):
            problems.append(f"{path} must check out {branch}; restore that worktree before closing the prototype.")

    for ref in refs:
        source = f"{ref}:{design_path}"
        committed = run_cmd(["git", "rev-parse", "--verify", source], cwd=repo_root, check=False)
        if committed.returncode != 0:
            problems.append(f"{source} is missing; commit or integrate the approved design on {ref}.")
        elif committed.stdout.strip() != blob:
            problems.append(f"{source} differs from the approved design; integrate the approved design on {ref}.")

    worktrees = []
    for checkout, branch in sorted(checkouts.items()):
        if branch not in branches:
            continue
        path = checkout / design_path
        worktrees.append(str(checkout))
        if not path.is_file() or path.is_symlink():
            problems.append(f"{path} is missing or not a regular file; restore the approved design in this worktree.")
        elif _design_blob(path, checkout) != blob:
            problems.append(f"{path} differs from the approved design; update this worktree.")
    if problems:
        raise EvidenceError(tid, problems)
    return {"blob": blob, "refs": refs, "worktrees": worktrees}


def _require_prototype_approval(repo_root: Path, state_path: str, tid: str, issue: dict[str, Any],
                                approved_design: str | None, blob: str) -> None:
    """Bind a saved preview decision to the current preview, or explicitly approve a manual design snapshot."""
    from bong_flow import current_decision

    parent = _extract_parent_from_issue(issue) or int(tid)
    state = load_state(state_path, repo_root)
    current = current_decision(state, parent, f"prototype-{tid}")
    text = (repo_root / (approved_design or "docs/design.md")).read_text(encoding="utf-8")
    section = re.sub(r"<!--.*?-->", "", _section(text, "Approved Prototype"), flags=re.DOTALL)
    section = "\n".join(_masked_lines(section.splitlines()))
    paths = re.findall(r"(?:`|(?<![\w/]))(\.bong/prototypes/[^`\s)]+)", section)
    explicit = re.search(r"(?im)^\s*(?:-\s*)?Preview:\s*`?([^`\s]+)", section)
    if explicit:
        paths.insert(0, explicit.group(1))
    paths = list(dict.fromkeys(paths))
    if len(paths) > 1:
        raise EvidenceError(tid, ["Record exactly one preview entry point so its approval can be verified."])
    if current is not None or paths:
        if not paths:
            raise EvidenceError(tid, ["Record the approved preview path in the Approved Prototype section before closing."])
        preview = (repo_root / paths[0]).resolve()
        if not preview.is_file() or not preview.is_relative_to(repo_root.resolve()):
            raise EvidenceError(tid, [f"Approved preview {paths[0]} is missing or outside the repository; restore it before closing."])
        revision = run_cmd(["git", "hash-object", "--no-filters", "--", str(preview)], cwd=repo_root).stdout.strip()
        commit = re.search(r"(?im)^\s*(?:-\s*)?Preview commit:\s*`?([0-9a-f]{40,64})`?\s*$", section)
        if commit:
            revision = run_cmd(["git", "rev-parse", "--verify", f"{commit.group(1)}^{{commit}}"], cwd=repo_root).stdout.strip()
            # Verify the entry point itself, including ignored paths, and every tracked dependency.
            rel = str(preview.relative_to(repo_root.resolve()))
            entry = run_cmd(["git", "rev-parse", "--verify", f"{revision}:{rel}"], cwd=repo_root, check=False)
            if entry.returncode or entry.stdout.strip() != run_cmd(
                ["git", "hash-object", "--", str(preview)], cwd=repo_root
            ).stdout.strip():
                raise EvidenceError(tid, ["Preview entry point is absent from or differs from the approved commit."])
            excludes = [":(exclude)docs/design.md", ":(exclude)docs/context.md"]
            diff = run_cmd(["git", "diff", "--quiet", revision, "--", ".", *excludes],
                           cwd=repo_root, check=False)
            untracked = run_cmd(["git", "ls-files", "--others", "--exclude-standard", "--", ".", *excludes, ":(exclude).bong/**"],
                                cwd=repo_root, check=False)
            if diff.returncode != 0 or untracked.returncode != 0 or untracked.stdout.strip():
                raise EvidenceError(tid, ["Preview implementation or dependencies differ from the approved commit; approve a new revision."])

        if current is None or current["revision"] != revision or current["answer"] != "approve":
            raise EvidenceError(tid, [f"prototype-{tid} needs the user's approval of current preview revision {revision}; open or replace the decision and record approval."])
        return

    key, revision = f"prototype-manual-{tid}", f"design-{blob}"
    question = f"Approve the manual or dynamic prototype for ticket #{tid} and its locked docs/design.md blob {blob}?"
    decision = current_decision(state, parent, key)
    if decision is None or decision["revision"] != revision or decision["answer"] != "approve":
        raise DecisionRequiredError(tid, [f"Manual prototype approval requires decision {key} revision {revision}."],
                                    {"parent": parent, "key": key, "revision": revision, "question": question})


def _verified_build(authority: Authority, tracker: Any, parent: str, acceptance: dict[str, str],
                    verify_observation: Callable[[str, dict[str, Any]], bool], operation_id: str) -> dict[str, Any]:
    """Recheck a protected acceptance receipt against current scope and observations."""
    import bong_acceptance
    from bong_authority import intent_set_fingerprint

    if (not isinstance(acceptance, dict) or set(acceptance) != {"ticket", "attempt", "event_id"}
            or any(not isinstance(value, str) or not value.strip() for value in acceptance.values())):
        raise ValueError("protected acceptance receipt reference is required")
    project = authority.project_id
    generation = authority.owner_generation()
    authority.require_owner(generation)
    authority.require_no_pending_effects(project, generation, except_operation=(parent, operation_id))
    receipt = authority.load_event(project, parent, acceptance["ticket"], acceptance["attempt"], acceptance["event_id"])
    payload = receipt.get("payload") if isinstance(receipt, dict) else None
    if not isinstance(payload, dict) or payload.get("kind") != "build-acceptance" or payload.get("parent") != parent:
        raise ValueError("protected build acceptance receipt is missing")
    manifest = authority.load_parent_intents(project, parent)
    approved_set = {ref: {"content": item["content"], "fingerprint": item["fingerprint"]}
                    for ref, item in manifest.items()}
    conditions = sorted(condition["id"] for item in manifest.values() for condition in item["content"].get("criteria", []))
    if not conditions or len(conditions) != len(set(conditions)) or payload.get("conditions") != conditions:
        raise ValueError("acceptance conditions differ from the approved plan")
    bindings = payload.get("bindings")
    if (not isinstance(bindings, list) or not bindings or any(not isinstance(item, dict) for item in bindings)
            or len(bindings) != len(manifest)
            or {item.get("ticket") for item in bindings} != {item.get("ticket_id") for item in manifest.values()}):
        raise ValueError("acceptance does not cover every bound assignment")
    implementation = [item for item in bindings if "attempt" in item]
    if (not implementation or implementation[0].get("ticket") != acceptance["ticket"]
            or implementation[0].get("attempt") != acceptance["attempt"]):
        raise ValueError("acceptance anchor does not match the protected receipt")
    policy = authority.load_policy(project)
    if not isinstance(policy, dict):
        raise ValueError("current protected policy is required")
    reviewed = {}
    for binding in bindings:
        current_intent = authority.load_intent(project, parent, binding.get("ticket"))
        if not isinstance(current_intent, dict):
            raise ValueError("approved assignment is unavailable")
        bong_acceptance._check_tracker(authority, tracker, parent, binding["ticket"], current_intent,
                                       policy, verify_observation, allow_closed=True)
        if "human_operation" in binding:
            observed = bong_acceptance._human_observation(authority, parent, binding["ticket"],
                                                          binding["human_operation"], current_intent)
            if not callable(verify_observation) or verify_observation("human", observed) is not True:
                raise ValueError("human decision or its current observation is missing")
            continue
        ticket, attempt = binding.get("ticket"), binding.get("attempt")
        approved = authority.load_intent(project, parent, ticket)
        reservation = authority.get_reservation(project, parent, ticket, attempt)
        review = authority.load_event(project, parent, ticket, attempt, binding.get("review_event"))
        if (not approved or not reservation or reservation.get("state") not in {"settled", "released"}
                or reservation.get("phase") != "review" or reservation.get("fingerprint") != approved["fingerprint"]
                or not review or review.get("payload", {}).get("kind") != "independent-review"):
            raise ValueError("protected assignment or review is no longer current")
        record = review["payload"].get("record")
        current = payload.get("current")
        if (not isinstance(record, dict) or not isinstance(current, dict)
                or record.get("project") != project or record.get("parent") != parent
                or record.get("assignment") != ticket or record.get("attempt") != attempt
                or record.get("scope_fingerprint") != approved["fingerprint"]
                or record.get("verdict") != "pass" or record.get("independent") is not True
                or not record.get("reviewer") or record.get("reviewer") == record.get("implementer")
                or any(record.get(key) != current.get(key) for key in ("spec_revision", "policy_revision", "rules_fingerprint"))
                or record.get("head") in reviewed):
            raise ValueError("protected component review is stale or inconsistent")
        authority.require_delivery(project, parent, ticket, attempt, generation, record)
        reviewed[record["head"]] = record
    current = payload.get("current")
    observation = tracker.current_build_context(parent)
    if (not isinstance(current, dict) or current.get("project") != project or current.get("parent") != parent
            or current.get("scope_fingerprint") != intent_set_fingerprint(approved_set)
            or any(item["content"].get("spec_revision") != current.get("spec_revision") for item in manifest.values())
            or not isinstance(policy, dict) or policy.get("revision") != current.get("policy_revision")
            or policy.get("rules_fingerprint") != current.get("rules_fingerprint")
            or not isinstance(observation, dict) or observation.get("complete") is not True
            or observation.get("current") != current):
        raise ValueError("accepted build, approved scope or policy is stale")
    record = payload.get("record")
    if not isinstance(record, dict) or not bong_acceptance.evaluate(record, current, conditions)["eligible"]:
        raise ValueError("protected acceptance is no longer eligible")
    if set(current.get("component_heads", [])) != set(reviewed) or any(
            not isinstance(component, dict) or component.get("head") not in reviewed
            or component.get("reviewer") != reviewed[component["head"]].get("reviewer")
            or component.get("evidence") != reviewed[component["head"]].get("evidence")
            for component in record.get("component_reviews", [])):
        raise ValueError("accepted components differ from protected reviews")
    witness = {key: payload[key] for key in ("parent", "bindings", "record", "current", "conditions")}
    if not callable(verify_observation) or verify_observation("build", witness) is not True:
        raise ValueError("current independent build observation is required")
    return current


def close_request(ticket_id: str, expected_revision: str, acceptance: dict[str, str]) -> dict[str, Any]:
    if not isinstance(expected_revision, str) or not expected_revision.strip():
        raise ValueError("current issue revision required")
    return {"ticket": int(validate_id(ticket_id)), "expected_revision": expected_revision, "acceptance": dict(acceptance)}


def component_close_request(ticket_id: str, expected_revision: str, component: dict[str, str]) -> dict[str, Any]:
    """Describe a child close using one protected component or human decision."""
    if not isinstance(expected_revision, str) or not expected_revision.strip():
        raise ValueError("current issue revision required")
    if (not isinstance(component, dict)
            or set(component) not in ({"attempt", "review_event", "integration_operation"}, {"human_operation"})
            or any(not isinstance(value, str) or not value.strip() for value in component.values())):
        raise ValueError("one complete protected component or human observation reference is required")
    return {"ticket": int(validate_id(ticket_id)), "expected_revision": expected_revision, "component": dict(component)}


def _verified_child(authority: Authority, tracker: Any, parent: str, ticket: str, component: dict[str, str],
                    verify_observation: Any, operation_id: str, *, allow_closed: bool = False) -> None:
    """Verify only this child's approved outcome, without claiming final-build acceptance."""
    import bong_acceptance

    project, generation = authority.project_id, authority.owner_generation()
    authority.require_owner(generation)
    authority.require_no_pending_effects(project, generation, except_operation=(parent, operation_id))
    approved = authority.load_intent(project, parent, ticket)
    policy = authority.load_policy(project)
    if not isinstance(approved, dict) or not isinstance(policy, dict):
        raise ValueError("current approved assignment and policy are required")
    bong_acceptance._check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation,
                                   allow_closed=allow_closed)
    if "human_operation" in component:
        observed = bong_acceptance._human_observation(authority, parent, ticket, component["human_operation"], approved)
        if not callable(verify_observation) or verify_observation("human", observed) is not True:
            raise ValueError("current independent human decision observation is required")
        return

    attempt, review_event = component["attempt"], component["review_event"]
    reservation = authority.get_reservation(project, parent, ticket, attempt)
    event = authority.load_event(project, parent, ticket, attempt, review_event)
    payload = event.get("payload") if isinstance(event, dict) else None
    review = payload.get("record") if isinstance(payload, dict) and payload.get("kind") == "independent-review" else None
    if (approved["content"].get("initial_state") != "ready-for-agent"
            or not isinstance(reservation, dict) or reservation.get("state") not in {"settled", "released"}
            or reservation.get("phase") != "review" or reservation.get("fingerprint") != approved["fingerprint"]
            or not isinstance(review, dict) or review.get("project") != project or review.get("parent") != parent
            or review.get("assignment") != ticket or review.get("attempt") != attempt
            or review.get("scope_fingerprint") != approved["fingerprint"] or review.get("verdict") != "pass"
            or review.get("independent") is not True or not review.get("reviewer")
            or review.get("reviewer") == review.get("implementer") or not review.get("evidence")
            or review.get("spec_revision") != approved["content"].get("spec_revision")
            or review.get("policy_revision") != policy.get("revision")
            or review.get("rules_fingerprint") != policy.get("rules_fingerprint")):
        raise ValueError("current independent child review is missing or stale")
    authority.require_delivery(project, parent, ticket, attempt, generation, review)
    if not callable(verify_observation) or verify_observation("review", review) is not True:
        raise ValueError("current independent review observation is required")
    integration_id = component["integration_operation"]
    integration = authority.load_operation(project, parent, integration_id)
    expected = {"parent": parent, "ticket": ticket, "attempt": attempt, "head": review.get("head"),
                "base": review.get("integration_base"), "review_event": review_event}
    proof = integration.get("proof") if isinstance(integration, dict) else None
    merged_head = proof.get("merged_head") if isinstance(proof, dict) else None
    if (not isinstance(integration, dict) or integration.get("kind") != "integrate-ticket"
            or integration.get("state") != "completed" or integration.get("outcome") != "completed"
            or integration.get("payload") != expected or not isinstance(merged_head, str)
            or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", merged_head)
            or proof != {**expected, "merged_head": merged_head}):
        raise ValueError("completed integration of this exact reviewed component is required")
    witness = {"project": project, "parent": parent, "assignment": ticket, "attempt": attempt,
               "operation_id": integration_id, "head": expected["head"], "base": expected["base"],
               "merged_head": merged_head, "review_event": review_event, "target_branch": f"bong/spec-{parent}",
               "scope_fingerprint": approved["fingerprint"], "policy_revision": policy["revision"],
               "rules_fingerprint": policy["rules_fingerprint"]}
    if verify_observation("integration", witness) is not True:
        raise ValueError("current independent integration readback is required")


def _close_child_revision(tracker: Any, ticket: int, parent: str, revision: str, state: str) -> None:
    """Require matching complete provider detail and revision for the child."""
    issue = _current_issue(tracker, ticket, parent, revision)
    detail = tracker.read_issue(ticket)
    if (not isinstance(detail, dict) or detail.get("complete") is not True or not isinstance(detail.get("issue"), dict)
            or _issue_num(detail["issue"]) != ticket or detail["issue"].get("revision") != revision
            or _issue_state(detail["issue"]) != state or _issue_state(issue) != state
            or _is_parent_spec(issue) or ticket == int(parent)):
        raise ValueError("current child identity, state or revision is inconsistent")


def ticket_close(config: dict[str, Any], repo_root: Path, ticket_id: str, verified: bool,
                 comment_text: str = "", no_evidence: str | None = None, parent: str | int | None = None,
                 approved_design: str | None = None, config_path: str = DEFAULT_CONFIG_PATH,
                 state_path: str = DEFAULT_STATE_PATH, *, authority: Authority | None = None, tracker: Any = None,
                 operation_id: str = "", grant_id: str = "", expected_revision: str = "",
                 acceptance: dict[str, str] | None = None, component: dict[str, str] | None = None,
                 verify_observation: Any = None) -> dict[str, Any]:
    """Close a child using a protected component or exact-build acceptance and an effect grant.

    Comments and label changes are separate operations, never implicit effects.
    """
    authority = _managed_inputs(authority, tracker, repo_root)
    if not verified or comment_text or no_evidence is not None or approved_design is not None:
        raise ValueError("close needs verified acceptance; comments and exceptions require separate decisions")
    parent_id = validate_id(parent)
    if acceptance is not None and component is not None:
        raise ValueError("choose one child evidence route")
    if component is not None:
        payload = component_close_request(ticket_id, expected_revision, component)
        ticket = str(payload["ticket"])
        readback_revision = ""
        def component_fresh() -> None:
            _verified_child(authority, tracker, parent_id, ticket, payload["component"], verify_observation, operation_id)
            _close_child_revision(tracker, payload["ticket"], parent_id, expected_revision, "open")
        def component_matches(obj: dict[str, Any]) -> bool:
            nonlocal readback_revision
            if (_issue_num(obj) != payload["ticket"] or _issue_state(obj) != "closed"
                    or not isinstance(obj.get("revision"), str) or not obj["revision"].strip()):
                return False
            readback_revision = obj["revision"]
            return True
        def component_recheck() -> None:
            _verified_child(authority, tracker, parent_id, ticket, payload["component"], verify_observation,
                            operation_id, allow_closed=True)
            _close_child_revision(tracker, payload["ticket"], parent_id, readback_revision, "closed")
        _authorized_effect(authority, tracker, parent_id, operation_id, grant_id, "close-issue", payload,
                           component_matches, component_fresh, component_recheck)
        return {"ticket": payload["ticket"], "closed": True, "verified": True, "operation_id": operation_id}
    payload = close_request(ticket_id, expected_revision, acceptance or {})
    readback_revision = ""
    def fresh() -> None:
        _verified_build(authority, tracker, parent_id, payload["acceptance"], verify_observation, operation_id)
        issue = _current_issue(tracker, payload["ticket"], parent_id, expected_revision)
        if _issue_state(issue) != "open" or _is_parent_spec(issue) or payload["ticket"] == int(parent_id):
            raise ValueError("only an open child may be closed")
        if authority.load_intent(authority.project_id, parent_id, str(payload["ticket"])) is None:
            raise ValueError("child is not in the current approved plan")
    def matches(obj: dict[str, Any]) -> bool:
        nonlocal readback_revision
        if (_issue_num(obj) != payload["ticket"] or _issue_state(obj) != "closed"
                or not isinstance(obj.get("revision"), str) or not obj["revision"].strip()):
            return False
        readback_revision = obj["revision"]
        return True
    def recheck() -> None:
        _verified_build(authority, tracker, parent_id, payload["acceptance"], verify_observation, operation_id)
        for observed in (tracker.current_issue(payload["ticket"]), tracker.read_issue(payload["ticket"])):
            issue = observed.get("issue") if isinstance(observed, dict) and observed.get("complete") is True else None
            if (not isinstance(issue, dict) or _issue_num(issue) != payload["ticket"]
                    or _issue_state(issue) != "closed" or issue.get("revision") != readback_revision
                    or _extract_parent_from_issue(issue) != int(parent_id)):
                raise ValueError("current child readback is not closed under the approved parent")
    _authorized_effect(authority, tracker, parent_id, operation_id, grant_id, "close-issue", payload, matches, fresh, recheck)
    return {"ticket": payload["ticket"], "closed": True, "verified": True, "operation_id": operation_id}


def proposal_request(parent: str, proposal: dict[str, Any], acceptance: dict[str, str], operation_id: str) -> dict[str, Any]:
    if not isinstance(proposal, dict) or set(proposal) != {"head", "base", "destination", "title", "body", "draft"}:
        raise ValueError("complete proposal details are required")
    if (any(not isinstance(proposal[key], str) or not proposal[key].strip() for key in ("head", "base", "destination", "title", "body"))
            or type(proposal["draft"]) is not bool or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id or "")):
        raise ValueError("invalid proposal details or operation identity")
    if re.search(r"(?m)^<!-- bong-", "\n".join(_masked_lines(proposal["body"].splitlines()))):
        raise ValueError("proposal contains reserved operation metadata")
    return {"parent": int(validate_id(parent)), **proposal,
            "body": proposal["body"].rstrip() + f"\n\n<!-- bong-parent: {validate_id(parent)} -->\n<!-- bong-operation: {operation_id} -->\n",
            "acceptance": dict(acceptance)}


def github_creation_readback(repo: str, kind: str, payload: dict[str, Any], operation_id: str,
                             get_json: Callable[[str], Any]) -> dict[str, Any]:
    """Read all GitHub creation candidates, failing closed on incomplete evidence."""
    incomplete = {"complete": False, "matches": []}
    if not isinstance(repo, str) or not isinstance(payload, dict) or kind not in {"create-parent", "create-proposal"}:
        return incomplete
    match = re.fullmatch(r"(?:https://)?github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]+)", repo)
    if not match or match.group(2) in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", operation_id or ""):
        return incomplete
    name = "/".join(match.groups())
    root = "/repos/" + name
    endpoint = "issues" if kind == "create-parent" else "pulls"
    marker = f"<!-- bong-operation: {operation_id} -->"
    try:
        candidates = []
        for page in range(1, 1001):
            items = get_json(f"{root}/{endpoint}?state=all&sort=created&direction=asc&per_page=100&page={page}")
            if not isinstance(items, list) or len(items) > 100:
                return incomplete
            for item in items:
                if not isinstance(item, dict) or "body" not in item or not isinstance(item["body"], (str, type(None))):
                    return incomplete
                if endpoint == "issues" and "pull_request" in item:
                    continue
                if marker in (item.get("body") or "").splitlines():
                    candidates.append(item)
            if len(items) < 100:
                break
        else:
            return incomplete
        if not candidates:
            return incomplete
        if len(candidates) != 1:
            return {"complete": True, "matches": [{} for _ in candidates]}
        item = candidates[0]
        number, ident = item.get("number"), item.get("id")
        if type(number) is not int or number < 1 or type(ident) is not int or ident < 1:
            return incomplete
        detail = get_json(f"{root}/{endpoint}/{number}")
        if (not isinstance(detail, dict) or type(detail.get("id")) is not int or type(detail.get("number")) is not int
                or detail.get("id") != ident or detail.get("number") != number
                or detail.get("body") != item.get("body") or detail.get("title") != item.get("title")
                or detail.get("state") != item.get("state") or detail.get("state") != "open"
                or detail.get("title") != payload.get("title") or detail.get("body") != payload.get("body")
                or [line for line in (detail.get("body") or "").splitlines()
                    if line.startswith("<!-- bong-operation:")] != [marker]):
            return incomplete
        if kind == "create-parent":
            if "pull_request" in detail or detail.get("repository_url") != "https://api.github.com/repos/" + name:
                return incomplete
            return {"complete": True, "matches": [detail]}
        head, base = detail.get("head"), detail.get("base")
        if detail.get("draft") != item.get("draft"):
            return incomplete
        if not isinstance(head, dict) or not isinstance(base, dict):
            return incomplete
        for side, listed in ((head, item.get("head")), (base, item.get("base"))):
            if (not isinstance(listed, dict) or not isinstance(side.get("repo"), dict)
                    or not isinstance(listed.get("repo"), dict)
                    or type(side["repo"].get("id")) is not int or side["repo"]["id"] < 1
                    or type(listed["repo"].get("id")) is not int
                    or side["repo"]["id"] != listed["repo"]["id"]
                    or side["repo"].get("full_name") != name or listed["repo"].get("full_name") != name
                    or side.get("ref") != listed.get("ref") or side.get("sha") != listed.get("sha")):
                return incomplete
            ref, sha = side.get("ref"), side.get("sha")
            if (not isinstance(ref, str) or not ref or any(part in {"", ".", ".."} or part.startswith(".") or part.endswith(".") or part.endswith(".lock") for part in ref.split("/"))
                    or ".." in ref or "@{" in ref or re.search(r"[\x00-\x20\x7f~^:?*\[\\]", ref)
                    or not isinstance(sha, str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha)):
                return incomplete
            observed_ref = get_json(f"{root}/git/ref/heads/{quote(ref, safe='/')}")
            if (not isinstance(observed_ref, dict) or observed_ref.get("ref") != "refs/heads/" + ref
                    or not isinstance(observed_ref.get("object"), dict)
                    or observed_ref["object"].get("type") != "commit" or observed_ref["object"].get("sha") != sha):
                return incomplete
        parent = payload.get("parent")
        if (type(parent) is not int or parent < 1
                or [line for line in detail["body"].splitlines() if line.startswith("<!-- bong-")]
                != [f"<!-- bong-parent: {parent} -->", marker]
                or head.get("sha") != payload.get("head") or base.get("sha") != payload.get("base")
                or base.get("ref") != payload.get("destination") or type(detail.get("draft")) is not bool
                or detail.get("draft") != payload.get("draft")
                or detail.get("html_url") != f"https://github.com/{name}/pull/{number}"):
            return incomplete
        return {"complete": True, "matches": [{"parent": parent, "head": head["sha"], "base": base["sha"],
                "destination": base["ref"], "title": detail["title"], "body": detail["body"],
                "draft": detail["draft"], "url": detail["html_url"]}]}
    except Exception:
        # A provider or transport failure cannot establish a complete readback.
        return incomplete


def publish_accepted_proposal(authority: Authority, tracker: Any, parent: str, proposal: dict[str, Any],
                              acceptance: dict[str, str], verify_observation: Any,
                              operation_id: str, grant_id: str) -> dict[str, Any]:
    """Open one separately authorized proposal; never merge or retry an uncertain submission."""
    if not isinstance(authority, Authority) or tracker is None:
        raise RuntimeError("protected authority and trusted tracker adapter required")
    parent = validate_id(parent)
    payload = proposal_request(parent, proposal, acceptance, operation_id)
    def fresh() -> None:
        current = _verified_build(authority, tracker, parent, acceptance, verify_observation, operation_id)
        if any(payload[key] != current.get(key) for key in ("head", "base", "destination")):
            raise ValueError("proposal does not target the accepted exact build")
        ready = tracker.publication_readiness(parent)
        if (not isinstance(ready, dict) or ready.get("complete") is not True or ready.get("ready") is not True
                or ready.get("head") != payload["head"] or ready.get("base") != payload["base"]
                or ready.get("destination") != payload["destination"]):
            raise ValueError("current complete publication readiness is required")
    def matches(obj: dict[str, Any]) -> bool:
        return (all(obj.get(key) == payload[key] for key in ("parent", "head", "base", "destination", "title", "body", "draft"))
                and isinstance(obj.get("url"), str) and bool(obj["url"]))
    obj = _authorized_effect(authority, tracker, parent, operation_id, grant_id, "create-proposal", payload, matches, fresh, fresh)
    return {"status": "ok", "parent": parent, "url": obj["url"], "operation_id": operation_id}


def build_pr_create_cmd(
    platform: str,
    cli: str,
    repo: str,
    base: str,
    head: str,
    title: str,
    body_file: str,
    body_text: str,
    draft: bool,
) -> list[str]:
    """Build the command that opens a pull request (gh, gt) or merge request (glab) from head into base.

    gh and gt read the body from body_file. glab gets the text in --description, because no body-file
    flag is known for it.
    """
    if platform == "github":
        cmd = [cli, "pr", "create", "--base", base, "--head", head, "--title", title, "--body-file", body_file]
    elif platform == "gitea":
        cmd = [
            cli, "pr", "create", "--base", base, "--head", head, "--title", title,
            "--body-file", body_file, "--no-input",
        ]
    elif platform == "gitlab":
        # Unverified: glab is not installed on the machine these flags were written on. They follow the glab
        # documentation for `glab mr create`; check them against `glab mr create --help` before relying on them.
        cmd = [
            cli, "mr", "create", "--source-branch", head, "--target-branch", base, "--title", title,
            "--description", body_text, "--yes",
        ]
    else:
        raise ValueError(f"Unsupported platform: {platform}")
    if draft:
        cmd.append("--draft")
    if repo:
        cmd.extend(["-R", repo])
    return cmd


FINISH_SPEC_LABEL = "awaiting-merge"


def _remote_base(config: dict[str, Any]) -> str:
    base = str((config.get("remote") or {}).get("branch", "")).strip()
    if not base:
        raise ValueError("Config remote.branch is missing; finish-spec needs the base branch a spec merges into.")
    return base


def _ref_exists(repo_root: Path, ref: str) -> bool:
    return run_cmd(["git", "show-ref", "--verify", "--quiet", ref], cwd=repo_root, check=False).returncode == 0


def _base_ref(repo_root: Path, base: str) -> str:
    """origin/<base> when that remote-tracking ref exists, else the local branch <base>."""
    if _ref_exists(repo_root, f"refs/remotes/origin/{base}"):
        return f"origin/{base}"
    if _ref_exists(repo_root, f"refs/heads/{base}"):
        return base
    raise RuntimeError(f"Base branch {base!r} not found as origin/{base} or as a local branch.")


def _spec_children(config: dict[str, Any], repo_root: Path, parent: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (open, closed) child issues of the parent, from one listing of every issue."""
    children = [iss for iss in list_issues(config, repo_root, state="all") if _extract_parent_from_issue(iss) == parent]
    closed = [iss for iss in children if _issue_state(iss) == "closed"]
    still_open = [iss for iss in children if _issue_state(iss) != "closed"]
    return still_open, closed


def _pr_body(parent: int, closed_children: list[dict[str, Any]]) -> str:
    lines = [f"Closes #{parent}", ""]
    lines.extend(f"- #{_issue_num(iss)} {iss.get('title', '')}" for iss in sorted(closed_children, key=_issue_num))
    return "\n".join(lines).rstrip() + "\n"


def _pr_title(config: dict[str, Any], repo_root: Path, parent: str, title: str | None) -> str:
    if title is not None:
        if not title.strip():
            raise ValueError("--title must not be empty.")
        return title.strip()
    parent_title = str(ticket_view(config, repo_root, parent).get("title") or "").strip()
    if not parent_title:
        raise ValueError(f"Parent issue #{parent} has no title; pass --title.")
    return parent_title


def _last_url(stdout: str) -> str:
    urls = [line.strip() for line in stdout.splitlines() if line.strip().startswith("http")]
    return urls[-1] if urls else ""


def _finish_comment(branch: str, pr: str, url: str) -> str:
    if pr == "skipped":
        return f"Spec branch {branch} pushed; no pull request opened (--no-pr)."
    if url:
        return f"Spec branch {branch} pushed; pull request {url} waits for a person to merge."
    return f"Spec branch {branch} pushed; its pull request waits for a person to merge."


def _publish_approval(
    head: str, branch: str, base: str, lock: dict[str, str], no_pr: bool,
    draft: bool, title: str | None, body: str,
) -> dict[str, str]:
    destination = lock["normalized_origin"]
    operation = "push only" if no_pr else f"open a {'draft ' if draft else ''}pull request into {base}"
    question = f"Publish {branch} at {head} to {destination} ({operation})?"
    inputs = [head, branch, base, destination, lock["platform"], lock["repo"], no_pr, draft, title, body]
    revision = hashlib.sha256(json.dumps(inputs, ensure_ascii=True).encode("ascii")).hexdigest()
    return {"key": "publish", "head_sha": head, "revision": revision, "question": question}


def finish_spec(
    config: dict[str, Any],
    repo_root: Path,
    parent_id: str | int,
    no_pr: bool = False,
    dry_run: bool = False,
    title: str | None = None,
    draft: bool = False,
    approval: str | None = None,
    no_approval: bool = False,
    state_path: str = DEFAULT_STATE_PATH,
    config_path: str = DEFAULT_CONFIG_PATH,
) -> dict[str, Any]:
    """Preview final publication; live publication uses the protected proposal API."""
    if not dry_run:
        return {"status": "refused", "reason": "Publication requires protected exact-build acceptance and an authorized operation."}
    if approval is not None and no_approval:
        raise ValueError("Cannot combine --approval with --no-approval.")
    parent = validate_id(parent_id)
    base = _remote_base(config)
    lock = verify_remote_lock(config, repo_root)
    platform, cli, repo, _ = get_remote_spec(config)
    branch = f"bong/spec-{parent}"
    branch_ref = f"refs/heads/{branch}"
    head_result = run_cmd(["git", "rev-parse", "--verify", branch_ref], cwd=repo_root, check=False)
    if head_result.returncode != 0:
        raise RuntimeError(f"Local branch {branch} not found; run the spec's ticket merges first, then finish spec #{parent}.")
    head = head_result.stdout.strip()

    open_children, closed_children = _spec_children(config, repo_root, int(parent))
    parent_issue = ticket_view(config, repo_root, parent)
    problem = _publication_problem(parent_issue, open_children + closed_children)
    if problem:
        return {"status": "refused", "reason": problem}
    if not open_children and not closed_children:
        return {"status": "refused", "reason": "No child tickets found; inspect the tracker and resume publication before finishing."}
    if open_children:
        return {"status": "refused", "open_children": sorted(_issue_num(iss) for iss in open_children)}

    base_ref = _base_ref(repo_root, base)
    ahead = int(run_cmd(["git", "rev-list", "--count", f"{base_ref}..{head}"], cwd=repo_root).stdout.strip())
    if ahead == 0:
        return {"status": "refused", "reason": f"spec branch has no commits ahead of {base}"}
    from bong_worktree import _check_entries, _committed_check_entries

    e2e = plan_e2e_command(str(parent_issue.get("body") or parent_issue.get("description") or ""))
    evidence = load_json(repo_root / ".bong" / "handoffs" / f"spec-{parent}-checks.json", default={})
    try:
        required = {cmd for _, cmd in _check_entries(config) + _committed_check_entries(repo_root, head, config_path) if cmd}
    except ValueError as exc:
        return {"status": "refused", "reason": str(exc)}
    required.add(e2e)
    results = evidence.get("results", []) if isinstance(evidence, dict) else []
    passed = {r.get("cmd") for r in results if isinstance(r, dict) and isinstance(r.get("cmd"), str) and type(r.get("exit")) is int and r.get("exit") == 0} if isinstance(results, list) else set()
    if (not e2e or not isinstance(evidence, dict) or not isinstance(results, list) or evidence.get("kind") != "final"
            or evidence.get("status") != "pass" or evidence.get("head_sha") != head
            or evidence.get("dirty") is not False or not required <= passed
            or any(not isinstance(r, dict) or type(r.get("exit")) is not int or r.get("exit") != 0 for r in results)):
        return {"status": "refused", "reason": "Missing or stale passing final spec checks; run all configured checks and the parent End-to-End Verification command on the clean spec HEAD."}
    worktrees = run_cmd(["git", "worktree", "list", "--porcelain"], cwd=repo_root).stdout
    for entry in worktrees.split("\n\n"):
        if f"branch {branch_ref}" in entry.splitlines():
            path = next((line[9:] for line in entry.splitlines() if line.startswith("worktree ")), "")
            if not path or run_cmd(["git", "status", "--porcelain"], cwd=Path(path)).stdout.strip():
                return {"status": "refused", "reason": "Spec worktree has uncommitted changes; clean it and rerun final checks."}
    warnings: list[str] = []
    if _ref_exists(repo_root, f"refs/remotes/origin/{base}"):
        behind = int(
            run_cmd(["git", "rev-list", "--count", f"{head}..origin/{base}"], cwd=repo_root).stdout.strip()
        )
        if behind > 0:
            warnings.append(
                f"spec branch {branch} is {behind} commit(s) behind origin/{base}; "
                f"rebase or merge origin/{base} before merging the PR"
            )

    body = _pr_body(int(parent), closed_children)
    push_urls = run_cmd(["git", "remote", "get-url", "--push", "--all", "origin"], cwd=repo_root).stdout.splitlines()
    if not push_urls or any(normalize_remote_url(url) != lock["normalized_origin"] for url in push_urls):
        raise RuntimeError("Remote lock mismatch: origin push URLs must target the locked repository.")
    label_cmd = build_label_edit_cmd(platform, cli, repo, parent, [FINISH_SPEC_LABEL], [])
    pr_title = None if no_pr else _pr_title(config, repo_root, parent, title)
    approval_details = _publish_approval(head, branch, base, lock, no_pr, draft, pr_title, body)
    pinned_push = ["git", "push", "--no-follow-tags", "--recurse-submodules=no", "origin", f"{head}:{branch_ref}"]

    if dry_run:
        commands = [pinned_push]
        if not no_pr:
            commands.append(build_pr_create_cmd(platform, cli, repo, base, branch, pr_title, "<body-file>", body, draft))
        commands.append(label_cmd)
        dry_out: dict[str, Any] = {"status": "dry-run", "commands": commands, "body": body, "approval": approval_details}
        if warnings:
            dry_out["warnings"] = warnings
        return dry_out

def _max_workers_arg(text: str) -> int:
    """argparse type for --max-workers: an integer of at least 1."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected an integer >= 1, got {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"expected an integer >= 1, got {text!r}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="bong-skills issue tracker CLI (gh / gt / glab)")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to .bong/config.json")
    parser.add_argument("--state", default=DEFAULT_STATE_PATH, help="Path to .bong/state.json")
    add_common_args(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("verify", help="Verify git origin remote lock and tracker CLI authentication")
    sub.add_parser("ensure-labels", help="Standard labels require a protected host and per-label grants")

    p_pub = sub.add_parser("publish-plan", help="Preview a plan; publishing requires a protected host")
    p_pub.add_argument("plan_path", help="Path to docs/plans/YYYY-MM-DD-topic.md")
    p_pub.add_argument("--dry-run", action="store_true", help="Print commands without creating issues")
    p_pub.add_argument("--no-lint", action="store_true", help="Skip lint for a legacy-format preview")
    p_pub.add_argument("--approved-revision", help="Exact revision explicitly approved for a format 2 plan")

    p_lint = sub.add_parser("lint-plan", help="Check a spec plan markdown file for publish errors; runs no tracker command")
    p_lint.add_argument("plan_path", help="Path to docs/plans/YYYY-MM-DD-topic.md")
    p_lint.add_argument("--strict", action="store_true", help="Require the current plan format")

    p_wave = sub.add_parser("ready-wave", help="Inspect readiness; incomplete provider inventory holds dispatch")
    p_wave.add_argument("--parent", type=int, required=True, help="Parent spec issue number")
    p_wave.add_argument("--max-workers", type=_max_workers_arg, default=None, help="Override runtime.max_parallel_workers")
    p_wave.add_argument("--full", action="store_true", help="Add each ticket's blocked_by and body")

    p_triage = sub.add_parser("list-triage", help="List open issues needing triage or grilling")
    triage_scope = p_triage.add_mutually_exclusive_group()
    triage_scope.add_argument("--parent", help="Only list children of this spec issue")
    triage_scope.add_argument("--ticket", help="Only list this issue")

    p_view = sub.add_parser("ticket-view", help="View issue brief as JSON; --full adds body and comments")
    p_view.add_argument("ticket_id", help="Issue number")
    p_view.add_argument("--full", action="store_true", help="Output the full issue with body and comments")

    p_lbl = sub.add_parser("ticket-label", help="Label edits require a protected host and effect grant")
    p_lbl.add_argument("ticket_id", help="Issue number")
    p_lbl.add_argument("--add", nargs="*", default=[], help="Labels to add")
    p_lbl.add_argument("--remove", nargs="*", default=[], help="Labels to remove")

    p_state = sub.add_parser("ticket-state", help="Workflow state edits require a protected host and effect grant")
    p_state.add_argument("ticket_id", help="Issue number")
    # dest differs from the global --state (the state file path), which a positional "state" would overwrite.
    p_state.add_argument(
        "workflow_state", metavar="state", choices=TICKET_STATE_LABELS, help="Workflow state label to set"
    )

    p_cmt = sub.add_parser("ticket-comment", help="Comments require a protected host and effect grant")
    p_cmt.add_argument("ticket_id", help="Issue number")
    body_source = p_cmt.add_mutually_exclusive_group()
    body_source.add_argument("--body", default=None, help="Comment body text")
    body_source.add_argument("--body-file", default=None, help="File containing comment body")

    p_edt = sub.add_parser("ticket-edit", help="Issue edits require a protected host and effect grant")
    p_edt.add_argument("ticket_id", help="Issue number")
    p_edt.add_argument("--title", default=None, help="New issue title")
    edit_body = p_edt.add_mutually_exclusive_group()
    edit_body.add_argument("--body", default=None, help="New issue body text")
    edit_body.add_argument("--body-file", default=None, help="File containing new issue body")

    p_cls = sub.add_parser(
        "ticket-close",
        help="Close requires protected exact-build acceptance and an effect grant",
    )
    p_cls.add_argument("ticket_id", help="Issue number")
    p_cls.add_argument("--verified", action="store_true", help="Confirm checks and bong-review passed")
    comment_source = p_cls.add_mutually_exclusive_group()
    comment_source.add_argument("--comment", default=None, help="Legacy option; comments need separate grants")
    comment_source.add_argument("--comment-file", default=None, help="Legacy option; comments need separate grants")
    p_cls.add_argument(
        "--no-evidence",
        default=None,
        metavar="<reason>",
        help="Legacy option; no longer bypasses protected acceptance",
    )
    p_cls.add_argument(
        "--approved-design",
        metavar="FILE",
        help="Legacy option; prototype observations require protected acceptance",
    )

    p_fin = sub.add_parser(
        "finish-spec",
        help="Preview publication; a protected host must authorize any live proposal",
    )
    p_fin.add_argument("parent", help="Parent spec issue number")
    p_fin.add_argument("--no-pr", action="store_true", help="Preview a push without a pull request")
    p_fin.add_argument("--dry-run", action="store_true", help="Print the commands and the body without running them")
    approval_mode = p_fin.add_mutually_exclusive_group()
    approval_mode.add_argument("--approval", metavar="REVISION", help="Require the matching recorded publication approval")
    approval_mode.add_argument(
        "--no-approval",
        action="store_true",
        help="Legacy preview option; never bypasses protected approval",
    )
    p_fin.add_argument("--title", default=None, help="Pull request title; default is the parent issue title")
    p_fin.add_argument("--draft", action="store_true", help="Open the pull request as a draft")

    return parser


def _plan_file_arg(raw: str, repo_root: Path) -> Path:
    plan_file = Path(raw)
    return plan_file if plan_file.is_absolute() else (repo_root / plan_file).resolve()


def main(argv: list[str] | None = None, *, provider: Any = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = find_repo_root()
    try:
        if args.command == "lint-plan":
            # Local check only: no config and no tracker command are needed.
            result = lint_plan(_plan_file_arg(args.plan_path, repo_root), strict=args.strict)
            emit(result, pretty=args.pretty)
            return 0 if result["status"] == "ok" else 1
        config = load_config(args.config, repo_root=repo_root)
        validate_config(config)
        if args.command == "verify":
            out = verify_tracker_auth(config, repo_root)
        elif args.command == "ensure-labels":
            out = {"ensured_labels": ensure_labels(config, repo_root)}
        elif args.command == "publish-plan":
            try:
                out = publish_plan(
                    _plan_file_arg(args.plan_path, repo_root),
                    config,
                    repo_root,
                    dry_run=args.dry_run,
                    lint=not args.no_lint,
                    approved_revision=args.approved_revision,
                )
            except PlanLintError as exc:
                emit(exc.result, pretty=args.pretty)
                return 1
        elif args.command == "ready-wave":
            parent = int(validate_id(args.parent))
            lock = verify_remote_lock(config, repo_root)
            runtime_cfg = config.get("runtime") or {}
            max_workers = (
                args.max_workers if args.max_workers is not None else int(runtime_cfg.get("max_parallel_workers", 1))
            )
            if provider is not None:
                # The host injects the adapter; CLI input cannot attest provider completeness.
                # Re-read every page and detail, including human and closed issues. A change
                # during collection makes the projection unusable rather than guessing.
                expected = (lock["platform"], lock["normalized_origin"])
                first = collect_provider_snapshot(provider, expected_scope=expected)
                issues = collect_provider_snapshot(provider, expected_scope=expected)
                if ({_issue_num(row): row for row in first} !=
                        {_issue_num(row): row for row in issues}):
                    raise ValueError("provider snapshot changed during refresh")
                indexed = {_issue_num(row): row for row in issues}
                lookup = indexed.get
                complete = True
            else:
                issues = list_issues(config, repo_root, state="all")
                # Stock CLI responses do not attest pagination and native blockers.
                # Fetch details for diagnostics but leave completeness unproven.
                lookup = issue_lookup(config, repo_root)
                complete = False
            out = compute_ready_wave(
                issues,
                parent,
                max_workers=max_workers,
                lookup=lookup,
                full=args.full,
                complete=complete,
            )
            out["authority"] = "read-only projection; protected authority is required for dispatch"
        elif args.command == "list-triage":
            parent = int(validate_id(args.parent)) if args.parent is not None else None
            ticket = validate_id(args.ticket) if args.ticket is not None else None
            verify_remote_lock(config, repo_root)
            issues = [ticket_view(config, repo_root, ticket)] if ticket else list_issues(config, repo_root, state="open")
            out = {"triage": list_triage_issues(issues, parent)}
        elif args.command == "ticket-view":
            tid = validate_id(args.ticket_id)
            verify_remote_lock(config, repo_root)
            raw = ticket_view(config, repo_root, tid)
            if args.full and get_remote_spec(config)[0] == "gitea":
                _add_gitea_comments(config, repo_root, tid, raw)
            out = raw if args.full else ticket_brief(raw)
        elif args.command == "ticket-label":
            tid = validate_id(args.ticket_id)
            lens_labels = [label for label in args.remove if label in {lens_label(lens) for lens in REVIEW_LENSES}]
            if lens_labels:
                raise ValueError(
                    f"ticket-label does not remove {', '.join(lens_labels)}: a review-<lens> label records review "
                    "depth approved with the plan. Only the user lowers it: start-ticket refuses the lowered ticket "
                    f"with decision review-depth-{tid}, and removes the label itself once the user approves."
                )
            state_labels = [label for label in args.add if label in TICKET_STATE_LABELS]
            if state_labels:
                raise ValueError(
                    f"ticket-label does not add {', '.join(state_labels)}: a workflow state is set with "
                    f"ticket-state {tid} <state>, which keeps one state at a time and asks for the user's "
                    "approval where a state needs it."
                )
            out = ticket_label(config, repo_root, tid, args.add, args.remove)
        elif args.command == "ticket-state":
            tid = validate_id(args.ticket_id)
            if args.workflow_state in IN_FLIGHT_STATES - {READY_STATE}:
                # in-progress and in-review belong to tickets already cleared for a worker; anything else is
                # marked ready-for-agent first, which needs the user's approval.
                verify_remote_lock(config, repo_root)
                labels = _extract_labels(ticket_view(config, repo_root, tid))
                if not labels & IN_FLIGHT_STATES:
                    current = ", ".join(sorted(labels & set(TICKET_STATE_LABELS))) or "no state"
                    raise ValueError(
                        f"ticket #{tid} has {current}; ticket-state sets {args.workflow_state} only on a ticket "
                        f"that is ready-for-agent, in-progress or in-review. Mark it ready first: ticket-state "
                        f"{tid} ready-for-agent, which needs the user's approval."
                    )
            out = ticket_state(config, repo_root, tid, args.workflow_state, state_path=args.state)
        elif args.command == "ticket-comment":
            tid = validate_id(args.ticket_id)
            text = _read_text_arg(args.body, args.body_file)
            if not text.strip():
                raise ValueError("Provide --body or --body-file with non-empty text.")
            out = ticket_comment(config, repo_root, tid, text)
        elif args.command == "ticket-edit":
            tid = validate_id(args.ticket_id)
            body_text = (
                _read_text_arg(args.body, args.body_file)
                if args.body is not None or args.body_file is not None
                else None
            )
            out = ticket_edit(config, repo_root, tid, title=args.title, body_text=body_text)
        elif args.command == "ticket-close":
            tid = validate_id(args.ticket_id)
            text = _read_text_arg(args.comment, args.comment_file)
            out = ticket_close(
                config, repo_root, tid, args.verified, comment_text=text, no_evidence=args.no_evidence,
                approved_design=args.approved_design, config_path=args.config, state_path=args.state,
            )
        elif args.command == "finish-spec":
            result = finish_spec(
                config,
                repo_root,
                args.parent,
                no_pr=args.no_pr,
                dry_run=args.dry_run,
                title=args.title,
                draft=args.draft,
                approval=args.approval,
                no_approval=args.no_approval,
                state_path=args.state,
                config_path=args.config,
            )
            emit(result, pretty=args.pretty)
            return 0 if result["status"] in ("ok", "dry-run") else 1
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2

        emit(out, pretty=args.pretty)
        return 0
    except DecisionRequiredError as exc:
        refusal = {"status": "refused", "ticket": exc.ticket, "problems": exc.problems, "decision": exc.decision}
        emit(refusal, pretty=args.pretty)
        return 1
    except EvidenceError as exc:
        emit({"status": "refused", "ticket": exc.ticket, "problems": exc.problems}, pretty=args.pretty)
        return 1
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
