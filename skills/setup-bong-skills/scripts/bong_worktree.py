#!/usr/bin/env python3
"""Git worktree manager for conflict-free parallel wave execution."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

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
    except (ImportError, OSError, ValueError, KeyError, TypeError, IndexError) as _entry_error:
        print(json.dumps({"status": "refused", "error": str(_entry_error), "next_action": "recover installation"}))
        raise SystemExit(1) from _entry_error

import bong_contract
from bong_authority import Authority

from bong_common import (
    DEFAULT_CONFIG_PATH,
    add_common_args,
    emit,
    error_detail,
    find_repo_root,
    load_config,
    run_cmd,
    save_json_atomic,
    validate_config,
    validate_id,
)

# Files only the user changes. A ticket may change one only when Touches names its exact path.
PROTECTED_FILES = ("docs/rules.md", "docs/principles.md", "AGENTS.md", "CLAUDE.md", ".bong/config.json")
# Directories that hold the gate and its rules; a changed path under one is protected like a protected file.
PROTECTED_PREFIXES = (".bong/scripts/", ".bong/refs/")
# A check that runs longer than this is a failed check (exit 124) unless runtime.check_timeout_s says otherwise.
DEFAULT_CHECK_TIMEOUT_S = 1800
CHECK_TAIL_LINES = 20
_FULL_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _validated_delivery_context(authority: Authority | None, repo_root: Path, operation_id: str | None,
                                grant_id: str | None, verify_observation: Any) -> tuple[Authority, str, str, str, int]:
    if (not isinstance(authority, Authority) or repo_root.resolve() != authority.repo_root
            or not isinstance(operation_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", operation_id)
            or not isinstance(grant_id, str) or not grant_id.strip() or not callable(verify_observation)):
        raise WorktreeError("protected authority, exact effect grant and trusted observer are required",
                            status="authority_required")
    generation = authority.owner_generation()
    authority.require_owner(generation)
    return authority, operation_id, grant_id, authority.project_id, generation


def _delivery_context(authority: Authority | None, repo_root: Path, operation_id: str | None,
                      grant_id: str | None, verify_observation: Any) -> tuple[str, int]:
    _, _, _, project, generation = _validated_delivery_context(authority, repo_root, operation_id, grant_id,
                                                                verify_observation)
    return project, generation


@contextlib.contextmanager
def _delivery_lock(authority: Authority):
    """Serialize Git effects across all parents bound to the protected store."""
    path = authority.authority_path.with_name(authority.authority_path.name + ".delivery.lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise WorktreeError("delivery lock is not owner protected", status="authority_required")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _trusted_delivery(verify_observation: Any, kind: str, payload: dict[str, Any], stage: str) -> None:
    if verify_observation(kind, payload, stage) is not True:
        raise WorktreeError("current delivery facts or independent readback are unverified", status="unverified")


def _safe_checkout(repo_root: Path, path: Path) -> None:
    try:
        relative = path.relative_to(repo_root).as_posix()
    except ValueError as exc:
        raise WorktreeError("checkout path escapes the project", status="checkout_changed") from exc
    if (any(part.is_symlink() for part in (repo_root / ".bong", repo_root / ".bong" / "worktrees", path))
            or not bong_contract.contained_path(repo_root, relative)):
        raise WorktreeError("checkout path is linked or escapes the project", status="checkout_changed")


class WorktreeError(RuntimeError):
    """A refused operation: a message, a machine-readable status and extra fields for the JSON error."""

    def __init__(self, message: str, status: str, **fields: Any) -> None:
        super().__init__(message)
        self.status = status
        self.fields = fields


def _spec_branch(parent_id: str | int) -> str:
    return f"bong/spec-{validate_id(parent_id)}"


def _ticket_branch(ticket_id: str | int) -> str:
    return f"bong/ticket-{validate_id(ticket_id)}"


def _ticket_worktree(repo_root: Path, ticket_id: str | int) -> Path:
    return repo_root / ".bong" / "worktrees" / f"ticket-{validate_id(ticket_id)}"


def _spec_worktree(repo_root: Path, parent_id: str | int) -> Path:
    return repo_root / ".bong" / "worktrees" / f"spec-{validate_id(parent_id)}"


def _branch_exists(repo_root: Path, branch: str) -> bool:
    proc = run_cmd(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=repo_root, check=False)
    return proc.returncode == 0


def _default_base_branch(repo_root: Path, config_path: str) -> str:
    try:
        cfg = load_config(config_path, repo_root=repo_root)
        branch = str((cfg.get("remote") or {}).get("branch", "")).strip()
    except FileNotFoundError:
        branch = ""
    if branch:
        if _branch_exists(repo_root, branch):
            return f"refs/heads/{branch}"
        tracking_ref = f"refs/remotes/origin/{branch}"
        proc = run_cmd(["git", "show-ref", "--verify", "--quiet", tracking_ref], cwd=repo_root, check=False)
        if proc.returncode == 0:
            return tracking_ref
        raise RuntimeError(f"Configured base {branch!r} is missing locally and at origin/{branch}; fetch origin or pass --base.")
    proc = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, check=False)
    cur = proc.stdout.strip() if proc.returncode == 0 else "HEAD"
    return cur or "HEAD"


def preparation_payload(parent_id: str, repo_root: Path, expected_base: str | None, *, ticket_id: str | None = None,
                        scope_fingerprint: str | None = None) -> dict[str, Any]:
    """Return the exact request a human authorizes before checkout creation."""
    pid = validate_id(parent_id)
    if not isinstance(expected_base, str) or not _FULL_SHA.fullmatch(expected_base):
        raise ValueError("a full approved base revision is required")
    if ticket_id is None:
        return {"parent": pid, "base": expected_base, "branch": _spec_branch(pid),
                "worktree": str(_spec_worktree(repo_root, pid).absolute())}
    tid = validate_id(ticket_id)
    if not isinstance(scope_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", scope_fingerprint):
        raise ValueError("approved assignment fingerprint is required")
    return {"parent": pid, "ticket": tid, "base": expected_base, "branch": _ticket_branch(tid),
            "worktree": str(_ticket_worktree(repo_root, tid).absolute()), "scope_fingerprint": scope_fingerprint}


def _prepare_checkout(authority: Authority, repo_root: Path, payload: dict[str, Any], kind: str,
                      operation_id: str, grant_id: str, verify_observation: Any) -> dict[str, Any]:
    project, generation = _delivery_context(authority, repo_root, operation_id, grant_id, verify_observation)
    parent, branch, base = payload["parent"], payload["branch"], payload["base"]
    path = Path(payload["worktree"])
    _safe_checkout(repo_root, path)
    with _delivery_lock(authority):
        authority.require_no_pending_effects(project, generation, except_operation=(parent, operation_id))
        _trusted_delivery(verify_observation, kind, payload, "before")
        if kind == "create-ticket-worktree":
            approved = authority.load_intent(project, parent, payload["ticket"])
            if not approved or approved["fingerprint"] != payload["scope_fingerprint"]:
                raise WorktreeError("approved assignment changed", status="scope_changed")
            if run_cmd(["git", "rev-parse", _spec_branch(parent)], cwd=repo_root).stdout.strip() != base:
                raise WorktreeError("integration base changed", status="head_moved")
        operation = authority.begin_operation(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
        state = operation["state"]
        if state == "new":
            if path.exists() or _branch_exists(repo_root, branch):
                raise WorktreeError("branch or checkout already exists; reconcile before reuse", status="reconcile")
            resolved = run_cmd(["git", "rev-parse", "--verify", base + "^{commit}"], cwd=repo_root).stdout.strip()
            if resolved != base:
                raise WorktreeError("approved base is unavailable", status="head_moved")
            authority.require_effect(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
            authority.require_no_pending_effects(project, generation, except_operation=(parent, operation_id))
            _safe_checkout(repo_root, path)
            _trusted_delivery(verify_observation, kind, payload, "effect")
            path.parent.mkdir(parents=True, exist_ok=True)
            run_cmd(["git", "worktree", "add", "-b", branch, str(path), base], cwd=repo_root)
        elif state not in {"pending", "completed"}:
            raise WorktreeError("checkout creation requires reconciliation", status="reconcile")
        if (not path.is_dir() or not _checked_out_on(_checked_out_worktrees(repo_root), path, branch)
                or run_cmd(["git", "rev-parse", "HEAD"], cwd=path).stdout.strip() != base
                or run_cmd(["git", "status", "--porcelain", "-uall"], cwd=path).stdout.strip()):
            raise WorktreeError("checkout creation is incomplete or changed; reconcile it", status="reconcile")
        _check_expected_head(repo_root, branch, base)
        if kind == "create-ticket-worktree":
            approved = authority.load_intent(project, parent, payload["ticket"])
            if not approved or approved["fingerprint"] != payload["scope_fingerprint"]:
                raise WorktreeError("approved assignment changed after checkout creation", status="scope_changed")
        _trusted_delivery(verify_observation, kind, payload, "readback")
        proof = {"parent": parent, "branch": branch, "base": base, "worktree": str(path), "clean": True}
        if state != "completed":
            authority.require_effect(project, parent, operation_id, kind, payload, generation, grant_id=grant_id)
        authority.finish_operation(project, parent, operation_id, "completed", generation, proof=proof)
        return {**payload, "status": "created", "operation_id": operation_id}


def prepare_spec(parent_id: str, base_branch: str | None, config_path: str, repo_root: Path, *,
                 authority: Authority | None = None, expected_base: str | None = None,
                 operation_id: str | None = None, grant_id: str | None = None,
                 verify_observation: Any = None) -> dict[str, Any]:
    """Create a protected integration checkout at one approved immutable base."""
    authority, operation_id, grant_id, _, _ = _validated_delivery_context(
        authority, repo_root, operation_id, grant_id, verify_observation)
    if base_branch is not None and base_branch != expected_base:
        raise ValueError("base must be the exact authorized commit")
    payload = preparation_payload(parent_id, repo_root, expected_base)
    return _prepare_checkout(authority, repo_root, payload, "prepare-spec", operation_id, grant_id, verify_observation)


def create_ticket_worktree(parent_id: str, ticket_id: str, repo_root: Path, *, authority: Authority | None = None,
                           expected_base: str | None = None, operation_id: str | None = None,
                           grant_id: str | None = None, verify_observation: Any = None) -> dict[str, Any]:
    """Create the assignment checkout only from its approved scope and exact base."""
    authority, operation_id, grant_id, project, _ = _validated_delivery_context(
        authority, repo_root, operation_id, grant_id, verify_observation)
    pid, tid = validate_id(parent_id), validate_id(ticket_id)
    approved = authority.load_intent(project, pid, tid)
    if approved is None:
        raise WorktreeError("approved assignment is missing", status="scope_changed")
    payload = preparation_payload(pid, repo_root, expected_base, ticket_id=tid, scope_fingerprint=approved["fingerprint"])
    return _prepare_checkout(authority, repo_root, payload, "create-ticket-worktree", operation_id, grant_id,
                             verify_observation)


def _porcelain_paths(output: str) -> list[str]:
    """Paths named by `git status --porcelain -z`; a rename or copy record is followed by its source path."""
    fields = output.split("\0")
    paths: list[str] = []
    pos = 0
    while pos < len(fields):
        record = fields[pos]
        pos += 1
        if len(record) <= 3:
            continue
        paths.append(record[3:])
        if set(record[:2]) & {"R", "C"} and pos < len(fields):
            paths.append(fields[pos])
            pos += 1
    return paths


def _touched_paths(spec_br: str, t_br: str, wt_path: Path, repo_root: Path) -> list[str]:
    """Every path changed on the ticket: committed against the spec branch, plus uncommitted and untracked."""
    committed = run_cmd(
        ["git", "diff", "--name-only", "-z", "--no-renames", f"{spec_br}...{t_br}"], cwd=repo_root
    ).stdout
    paths = [p for p in committed.split("\0") if p]
    if wt_path.exists():
        paths.extend(_porcelain_paths(run_cmd(["git", "status", "--porcelain", "-z", "-uall"], cwd=wt_path).stdout))
    return list(dict.fromkeys(paths))


def _is_protected(path: str) -> bool:
    return path in PROTECTED_FILES or path.startswith(PROTECTED_PREFIXES)


def verify_touches(
    parent_id: str,
    ticket_id: str,
    touches: list[str],
    repo_root: Path,
) -> dict[str, Any]:
    """Verify all committed + uncommitted changes in ticket branch/worktree match Touches."""
    if not touches:
        raise ValueError("Provide at least one --touches pattern to verify.")

    tid = validate_id(ticket_id)
    spec_br = _spec_branch(parent_id)
    t_br = _ticket_branch(tid)
    wt_path = _ticket_worktree(repo_root, tid)

    changed_files = _touched_paths(spec_br, t_br, wt_path, repo_root)
    for selector in touches:
        bong_contract.validate_selector(selector)
    violations = [f for f in changed_files if not bong_contract.contained_path(wt_path, f)
                  or not any(bong_contract.selector_matches(pat, f) for pat in touches)]
    literal_entries = {pat.removeprefix("literal:") for pat in touches if pat.startswith("literal:")}
    protected = [f for f in changed_files if _is_protected(f) and f not in literal_entries]

    if violations or protected:
        parts = []
        if violations:
            parts.append(f"outside declared Touches ({', '.join(touches)}): {', '.join(violations)}")
        if protected:
            parts.append(f"protected files not named literally in Touches: {', '.join(protected)}")
        raise WorktreeError(
            f"Ticket #{tid} changed " + "; ".join(parts),
            status="fail",
            violations=violations,
            protected_violations=protected,
        )

    return {
        "ticket_id": tid,
        "touches": touches,
        "changed_files": changed_files,
        "violations": [],
        "protected_violations": [],
        "status": "ok",
    }


def _checked_out_worktrees(repo_root: Path) -> dict[Path, str]:
    """Map each worktree path (resolved) to its checked-out branch name; empty when detached."""
    proc = run_cmd(["git", "worktree", "list", "--porcelain"], cwd=repo_root)
    checkouts: dict[Path, str] = {}
    current: Path | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            current = Path(line[len("worktree "):]).resolve()
            checkouts[current] = ""
        elif line.startswith("branch refs/heads/") and current is not None:
            checkouts[current] = line[len("branch refs/heads/"):]
    return checkouts


def _checked_out_on(checkouts: dict[Path, str], wt_path: Path, branch: str) -> bool:
    """True when wt_path is a worktree of this repository with branch checked out."""
    return checkouts.get(wt_path.resolve()) == branch


def _existing_ticket_problem(repo_root: Path, wt_path: Path, t_br: str) -> str:
    """Why an existing ticket path is not a worktree on t_br; '' when it is one.

    git keeps listing a worktree whose directory was deleted, so the .git file must exist as well.
    """
    checkouts = _checked_out_worktrees(repo_root)
    if _checked_out_on(checkouts, wt_path, t_br) and (wt_path / ".git").exists():
        return ""
    branch = checkouts.get(wt_path.resolve())
    if branch is None:
        what = "is not a git worktree of this repository"
    elif branch == t_br:
        what = "is a leftover of a removed worktree (no .git file)"
    elif branch:
        what = f"is a worktree on branch {branch}"
    else:
        what = "is a worktree with a detached HEAD"
    return f"Ticket worktree {wt_path} {what}, but it must be a worktree on {t_br}: remove it, then retry."


def _ensure_spec_worktree(repo_root: Path, parent_id: str, config_path: str) -> Path:
    """Return .bong/worktrees/spec-<parent>, creating the spec branch and worktree when missing."""
    pid = validate_id(parent_id)
    spec_br = _spec_branch(pid)
    spec_wt = _spec_worktree(repo_root, pid)
    if not _branch_exists(repo_root, spec_br):
        prepare_spec(pid, None, config_path, repo_root)

    checkouts = _checked_out_worktrees(repo_root)
    if spec_wt.exists():
        if not _checked_out_on(checkouts, spec_wt, spec_br):
            raise WorktreeError(
                f"{spec_wt} exists but is not a worktree on {spec_br}; move it aside, then retry.",
                status="spec_worktree_invalid",
            )
        return spec_wt

    holder = next((path for path, branch in checkouts.items() if branch == spec_br), None)
    if holder is not None:
        where = "the main checkout" if holder == repo_root.resolve() else str(holder)
        raise WorktreeError(
            f"Spec branch {spec_br} is checked out in {where}; git cannot add a worktree for it. "
            "Switch that checkout to another branch by hand, then retry.",
            status="spec_branch_checked_out",
        )
    raise WorktreeError("worktree creation requires a protected authorized operation", status="authority_required")


def _merge_failure(
    spec_wt: Path, t_br: str, spec_br: str, merge_proc: subprocess.CompletedProcess[str]
) -> WorktreeError:
    """Classify a failed merge: a conflict (aborted here) or a refusal that git reported without conflicts."""
    conflict_files = [
        p
        for p in run_cmd(["git", "diff", "--name-only", "-z", "--diff-filter=U"], cwd=spec_wt).stdout.split("\0")
        if p
    ]
    detail = error_detail(merge_proc) or (
        f"git merge exited with status {merge_proc.returncode}"
    )
    if not conflict_files:
        return WorktreeError(f"Merge of {t_br} into {spec_br} failed: {detail}", status="merge_failed")
    run_cmd(["git", "merge", "--abort"], cwd=spec_wt, check=False)
    return WorktreeError(
        f"Merge conflict merging {t_br} into {spec_br}. Conflicting files: {', '.join(conflict_files)}\n{detail}",
        status="conflict",
        conflict_files=conflict_files,
    )


def _check_expected_head(repo_root: Path, t_br: str, expected_head: str) -> None:
    """Raise head_moved when the ticket branch no longer points at the commit the caller checked."""
    branch_head = run_cmd(["git", "rev-parse", t_br], cwd=repo_root).stdout.strip()
    if branch_head != expected_head:
        raise WorktreeError(
            f"Ticket branch {t_br} moved from {expected_head[:12]} to {branch_head[:12]} after its "
            "evidence was checked; rerun gate-ticket",
            status="head_moved",
            expected_head=expected_head,
            branch_head=branch_head,
        )


def merge_ticket(
    parent_id: str,
    ticket_id: str,
    repo_root: Path,
    config_path: str = DEFAULT_CONFIG_PATH,
    expected_head: str | None = None,
    *, authority: Authority | None = None, attempt_key: str | None = None,
    expected_base: str | None = None, review_event: str | None = None,
    operation_id: str | None = None, grant_id: str | None = None, verify_observation: Any = None,
) -> dict[str, Any]:
    """Integrate a settled, independently reviewed candidate against its exact base."""
    authority, operation_id, grant_id, project, generation = _validated_delivery_context(
        authority, repo_root, operation_id, grant_id, verify_observation)
    pid, tid = validate_id(parent_id), validate_id(ticket_id)
    if (not isinstance(attempt_key, str) or not attempt_key or not isinstance(review_event, str) or not review_event
            or not isinstance(expected_head, str) or not _FULL_SHA.fullmatch(expected_head)
            or not isinstance(expected_base, str) or not _FULL_SHA.fullmatch(expected_base)):
        raise WorktreeError("exact candidate, base, attempt and review are required", status="authority_required")
    payload = merge_payload(pid, tid, attempt_key, expected_head, expected_base, review_event)
    spec_wt, ticket_wt = _spec_worktree(repo_root, pid), _ticket_worktree(repo_root, tid)
    _safe_checkout(repo_root, spec_wt)
    _safe_checkout(repo_root, ticket_wt)
    with _delivery_lock(authority):
        authority.require_no_pending_effects(project, generation, except_operation=(pid, operation_id))
        approved = authority.load_intent(project, pid, tid)
        attempt = authority.get_reservation(project, pid, tid, attempt_key)
        stored = authority.load_event(project, pid, tid, attempt_key, review_event)
        event = stored.get("payload") if isinstance(stored, dict) else None
        review = event.get("record") if isinstance(event, dict) and event.get("kind") == "independent-review" else None
        policy = _verified_policy(authority, repo_root)
        if (not isinstance(approved, dict) or not isinstance(attempt, dict) or attempt.get("state") != "settled"
                or attempt.get("phase") != "review" or attempt.get("fingerprint") != approved.get("fingerprint")
                or attempt.get("checkout") != str(ticket_wt.resolve()) or not isinstance(review, dict)
                or review.get("project") != project or review.get("parent") != pid or review.get("assignment") != tid
                or review.get("attempt") != attempt_key or review.get("scope_fingerprint") != approved["fingerprint"]
                or review.get("baseline") != attempt.get("base") or review.get("head") != expected_head
                or review.get("integration_base") != expected_base or review.get("verdict") != "pass"
                or review.get("independent") is not True or not review.get("reviewer")
                or review.get("reviewer") == review.get("implementer")
                or review.get("policy_revision") != policy["revision"]
                or review.get("rules_fingerprint") != policy["rules_fingerprint"]):
            raise WorktreeError("current protected independent review is missing or stale", status="review_required")
        authority.require_delivery(project, pid, tid, attempt_key, generation, review)
        operation = authority.begin_operation(project, pid, operation_id, "integrate-ticket", payload, generation,
                                              grant_id=grant_id)
        state = operation["state"]
        if state == "new":
            checkouts = _checked_out_worktrees(repo_root)
            if (not _checked_out_on(checkouts, spec_wt, _spec_branch(pid))
                    or not _checked_out_on(checkouts, ticket_wt, _ticket_branch(tid))
                    or any(run_cmd(["git", "status", "--porcelain", "-uall"], cwd=path).stdout.strip()
                           for path in (spec_wt, ticket_wt))):
                raise WorktreeError("clean protected integration and ticket checkouts are required", status="checkout_changed")
            _check_expected_head(repo_root, _spec_branch(pid), expected_base)
            _check_expected_head(repo_root, _ticket_branch(tid), expected_head)
            verify_touches(pid, tid, approved["content"]["touches"], repo_root)
            _trusted_delivery(verify_observation, "integrate-ticket", payload, "effect")
            authority.require_effect(project, pid, operation_id, "integrate-ticket", payload, generation,
                                     grant_id=grant_id)
            authority.require_no_pending_effects(project, generation, except_operation=(pid, operation_id))
            authority.require_delivery(project, pid, tid, attempt_key, generation, review)
            _check_expected_head(repo_root, _spec_branch(pid), expected_base)
            _check_expected_head(repo_root, _ticket_branch(tid), expected_head)
            proc = run_cmd(["git", "merge", "--no-ff", "--no-edit", expected_head, "-m",
                            f"Bong operation {operation_id}"], cwd=spec_wt, check=False)
            if proc.returncode:
                raise WorktreeError("integration may have changed the checkout; reconcile it", status="reconcile")
        elif state not in {"pending", "completed"}:
            raise WorktreeError("integration requires reconciliation", status="reconcile")
        merged_head = run_cmd(["git", "rev-parse", "HEAD"], cwd=spec_wt).stdout.strip()
        commit = run_cmd(["git", "show", "-s", "--format=%P%n%B", merged_head], cwd=spec_wt).stdout.splitlines()
        if (not _FULL_SHA.fullmatch(merged_head) or len(commit) < 2
                or commit[0].split() != [expected_base, expected_head]
                or commit[1].strip() != f"Bong operation {operation_id}"
                or run_cmd(["git", "status", "--porcelain", "-uall"], cwd=spec_wt).stdout.strip()):
            raise WorktreeError("integration readback is incomplete or differs; reconcile it", status="reconcile")
        _check_expected_head(repo_root, _spec_branch(pid), merged_head)
        _check_expected_head(repo_root, _ticket_branch(tid), expected_head)
        if authority.load_intent(project, pid, tid) != approved or _verified_policy(authority, repo_root) != policy:
            raise WorktreeError("scope or policy changed during integration", status="reconcile")
        _trusted_delivery(verify_observation, "integrate-ticket", {**payload, "merged_head": merged_head}, "readback")
        proof = {"parent": pid, "ticket": tid, "attempt": attempt_key, "base": expected_base,
                 "head": expected_head, "merged_head": merged_head, "review_event": review_event}
        if state != "completed":
            authority.require_effect(project, pid, operation_id, "integrate-ticket", payload, generation,
                                     grant_id=grant_id)
        authority.finish_operation(project, pid, operation_id, "completed", generation, proof=proof)
        return {**proof, "status": "merged", "operation_id": operation_id}


def merge_payload(parent_id: str, ticket_id: str, attempt_key: str, head: str, base: str,
                  review_event: str) -> dict[str, str]:
    """Return the exact integration request for the protected effect grant."""
    return {"parent": validate_id(parent_id), "ticket": validate_id(ticket_id), "attempt": attempt_key,
            "head": head, "base": base, "review_event": review_event}


def _is_branch_merged(repo_root: Path, branch: str, parent_id: str | None = None) -> bool:
    """Return True if branch is an ancestor of HEAD, bong/spec-<parent>, or any bong/spec-* branch."""
    targets = ["HEAD"]
    if parent_id is not None:
        targets.append(_spec_branch(parent_id))
    else:
        refs = run_cmd(
            ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads/bong/spec-*"],
            cwd=repo_root,
            check=False,
        )
        for line in refs.stdout.splitlines():
            if line.strip():
                targets.append(line.strip())

    for target in targets:
        if not _branch_exists(repo_root, target) and target != "HEAD":
            continue
        proc = run_cmd(["git", "merge-base", "--is-ancestor", branch, target], cwd=repo_root, check=False)
        if proc.returncode == 0:
            return True
    return False


def cleanup_ticket(
    ticket_id: str,
    repo_root: Path,
    parent_id: str | None = None,
    force: bool = False,
    *, authority: Authority | None = None, attempt_key: str | None = None,
    expected_head: str | None = None, operation_id: str | None = None, grant_id: str | None = None,
    verify_observation: Any = None,
) -> dict[str, Any]:
    """Serialize protected cleanup with creation and integration."""
    authority, operation_id, grant_id, _, _ = _validated_delivery_context(
        authority, repo_root, operation_id, grant_id, verify_observation)
    with _delivery_lock(authority):
        return _cleanup_ticket_protected(ticket_id, repo_root, parent_id, force, authority=authority,
                                         attempt_key=attempt_key, expected_head=expected_head,
                                         operation_id=operation_id, grant_id=grant_id,
                                         verify_observation=verify_observation)


def _cleanup_ticket_protected(
    ticket_id: str, repo_root: Path, parent_id: str | None, force: bool, *, authority: Authority,
    attempt_key: str | None, expected_head: str | None, operation_id: str | None,
    grant_id: str | None, verify_observation: Any,
) -> dict[str, Any]:
    """Remove only a settled, clean, exact-head checkout merged into its named parent."""
    if (force or not isinstance(authority, Authority) or parent_id is None or not attempt_key
            or not expected_head or not _FULL_SHA.fullmatch(expected_head) or not operation_id or not grant_id):
        raise WorktreeError("cleanup needs a protected grant, settled attempt, parent and full expected head",
                            status="authority_required")
    tid = validate_id(ticket_id)
    pid = validate_id(parent_id)
    wt_path = _ticket_worktree(repo_root, tid)
    t_br = _ticket_branch(tid)
    if (any(path.is_symlink() for path in (repo_root / ".bong", repo_root / ".bong" / "worktrees", wt_path))
            or not bong_contract.contained_path(repo_root, f".bong/worktrees/ticket-{tid}")):
        raise WorktreeError("checkout path is linked or escapes the project; kept it", status="checkout_changed")
    project, generation = authority.project_id, authority.owner_generation()
    attempt = authority.get_reservation(project, pid, tid, attempt_key)
    if (not isinstance(attempt, dict) or attempt.get("state") != "settled"
            or attempt.get("checkout") != str(wt_path.resolve())):
        raise WorktreeError("settled ownership of this checkout is unproved", status="unsettled")
    payload = {"ticket": tid, "parent": pid, "attempt": attempt_key, "head": expected_head,
               "worktree": str(wt_path.resolve()), "branch": t_br}
    authority.require_no_pending_effects(project, generation, except_operation=(pid, operation_id))
    operation = authority.begin_operation(project, pid, operation_id, "cleanup-ticket", payload, generation,
                                          grant_id=grant_id)
    state = operation.get("state") if isinstance(operation, dict) else None
    if state == "new":
        if not wt_path.is_dir() or not _checked_out_on(_checked_out_worktrees(repo_root), wt_path, t_br):
            raise WorktreeError("checkout is missing, moved or reused; kept it", status="checkout_changed")
        if run_cmd(["git", "status", "--porcelain", "-uall"], cwd=wt_path).stdout.strip():
            raise WorktreeError("checkout is dirty; kept it", status="ticket_dirty")
        if run_cmd(["git", "rev-parse", "HEAD"], cwd=wt_path).stdout.strip() != expected_head:
            raise WorktreeError("checkout head changed; kept it", status="head_moved")
        _check_expected_head(repo_root, t_br, expected_head)
        merged = run_cmd(["git", "merge-base", "--is-ancestor", expected_head, _spec_branch(pid)], cwd=repo_root,
                         check=False)
        if merged.returncode != 0:
            raise WorktreeError("ticket is not merged into the intended parent; kept it", status="not_merged")
        _trusted_delivery(verify_observation, "cleanup-ticket", payload, "effect")
        authority.require_effect(project, pid, operation_id, "cleanup-ticket", payload, generation, grant_id=grant_id)
        authority.require_no_pending_effects(project, generation, except_operation=(pid, operation_id))
        if not _checked_out_on(_checked_out_worktrees(repo_root), wt_path, t_br):
            raise WorktreeError("checkout changed before deletion; kept it", status="checkout_changed")
        _check_expected_head(repo_root, t_br, expected_head)
        run_cmd(["git", "worktree", "remove", str(wt_path)], cwd=repo_root)
        authority.require_effect(project, pid, operation_id, "cleanup-ticket", payload, generation, grant_id=grant_id)
        _trusted_delivery(verify_observation, "cleanup-ticket", payload, "between")
        _check_expected_head(repo_root, t_br, expected_head)
        run_cmd(["git", "update-ref", "-d", f"refs/heads/{t_br}", expected_head], cwd=repo_root)
    elif state not in {"pending", "completed"}:
        raise WorktreeError("unknown cleanup operation state", status="reconcile")
    if wt_path.exists() or _branch_exists(repo_root, t_br):
        raise WorktreeError("cleanup may be incomplete; reconcile before retrying", status="reconcile")
    proof = {"ticket": tid, "parent": pid, "head": expected_head, "worktree_absent": True, "branch_absent": True}
    _trusted_delivery(verify_observation, "cleanup-ticket", payload, "readback")
    if state != "completed":
        authority.require_effect(project, pid, operation_id, "cleanup-ticket", payload, generation, grant_id=grant_id)
    authority.finish_operation(project, pid, operation_id, "completed", generation, proof=proof)
    return {"ticket_id": tid, "worktree_removed": True, "branch_deleted": True, "operation_id": operation_id}


def cleanup_spec(
    parent_id: str, repo_root: Path, force: bool = False, expected_head: str | None = None,
) -> dict[str, Any]:
    """Spec cleanup remains held until protected publication settlement is available."""
    raise WorktreeError("spec cleanup requires protected publication settlement", status="authority_required")


def list_worktree_status(repo_root: Path) -> dict[str, Any]:
    """Parse git worktree list --porcelain filtered to .bong/worktrees."""
    proc = run_cmd(["git", "worktree", "list", "--porcelain"], cwd=repo_root)
    entries: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            if cur:
                entries.append(cur)
                cur = {}
            continue
        key, _, val = line.partition(" ")
        cur[key] = val.strip()
    if cur:
        entries.append(cur)

    wt_dir = (repo_root / ".bong" / "worktrees").resolve()
    bong_worktrees = [
        e for e in entries if wt_dir in Path(e.get("worktree", "")).resolve().parents
    ]
    return {"worktrees": bong_worktrees, "all_worktree_count": len(entries)}


def _check_entries(config: dict[str, Any]) -> list[tuple[str, str]]:
    """Each checks.* entry in config order as (name, command); an empty or 'none' value gives an empty command."""
    checks = config.get("checks")
    if checks is None:
        return []
    if not isinstance(checks, dict):
        raise ValueError("checks must be an object mapping check names to command strings")
    entries: list[tuple[str, str]] = []
    for name, value in checks.items():
        if value is None:
            entries.append((name, ""))
        elif isinstance(value, str):
            cmd = value.strip()
            entries.append((name, "" if cmd.lower() == "none" else cmd))
        else:
            raise ValueError(f"checks.{name} must be a command string or 'none' (got {value!r})")
    return entries


def _committed_check_entries(repo_root: Path, head: str, config_path: str) -> list[tuple[str, str]]:
    """Read checks from the selected config at the exact commit being verified."""
    path = Path(config_path)
    paths = [Path(DEFAULT_CONFIG_PATH)]
    try:
        relative = (path if path.is_absolute() else repo_root / path).resolve().relative_to(repo_root.resolve())
        if relative not in paths:
            paths.append(relative)
    except ValueError:
        pass  # An external override has no committed counterpart.
    entries: list[tuple[str, str]] = []
    for relative in paths:
        result = run_cmd(["git", "show", f"{head}:{relative.as_posix()}"], cwd=repo_root, check=False)
        if result.returncode:
            if relative == Path(DEFAULT_CONFIG_PATH):
                history = run_cmd(["git", "log", "--all", "--format=%H", "-1", "--", relative.as_posix()], cwd=repo_root, check=False)
                if history.returncode or history.stdout.strip():
                    raise ValueError(f"Previously tracked config {relative} is missing from spec commit {head}; restore and commit it, then rerun final checks.")
            continue  # A local-only override still contributes its local commands.
        try:
            config = json.loads(result.stdout)
            if not isinstance(config, dict):
                raise ValueError("expected a JSON object")
            entries.extend(_check_entries(config))
        except ValueError as exc:
            raise ValueError(f"Invalid config {relative} in spec commit {head}: {exc}; fix and commit it, then rerun final checks.") from exc
    return entries


def _check_timeout_s(config: dict[str, Any]) -> int:
    """runtime.check_timeout_s when it is a positive int (not a bool), else DEFAULT_CHECK_TIMEOUT_S."""
    runtime = config.get("runtime")
    value = runtime.get("check_timeout_s") if isinstance(runtime, dict) else None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return DEFAULT_CHECK_TIMEOUT_S


def _select_checks(
    entries: list[tuple[str, str]], only: list[str] | None, exclude: list[str] | None = None
) -> list[tuple[str, str]]:
    """Configured checks that have a command, limited to the --only names when given, minus the exclude names."""
    if only:
        valid = [name for name, _ in entries]
        unknown = [name for name in only if name not in valid]
        if unknown:
            raise ValueError(
                f"unknown check name(s) for --only: {', '.join(unknown)}; "
                f"valid names: {', '.join(valid) or '(none configured)'}"
            )
    skipped = set(exclude or [])
    return [
        (name, cmd)
        for name, cmd in entries
        if cmd and (not only or name in only) and name not in skipped
    ]


def _failed_check(name: str, cmd: str, exit_code: int, reason: str) -> dict[str, Any]:
    return {"name": name, "cmd": cmd, "exit": exit_code, "tail": [reason]}


def _verified_policy(authority: Authority, repo_root: Path) -> dict[str, Any]:
    policy = authority.load_policy(authority.project_id)
    if not isinstance(policy, dict) or policy.get("rules_status") not in {"present", "none_approved"}:
        raise RuntimeError("current protected policy and rules decision are required")
    rules = repo_root / "docs" / "rules.md"
    if policy["rules_status"] == "present":
        if not rules.is_file():
            raise RuntimeError("approved rules are missing")
        contents = rules.read_bytes()
        from bong_flow import parse_rules
        if parse_rules(contents.decode("utf-8"))["errors"]:
            raise RuntimeError("approved rules file is malformed")
    else:
        if rules.exists():
            raise RuntimeError("rules changed after approval of no rules")
        contents = b""
    if hashlib.sha256(contents).hexdigest() != policy.get("rules_fingerprint"):
        raise RuntimeError("current rules differ from protected policy")
    return policy


def _run_one(name: str, cmd: str, cwd: Path, timeout: int, *, authority: Authority | None = None,
             repo_root: Path | None = None, parent: str | None = None, assignment: str | None = None,
             runner: Any = None) -> dict[str, Any]:
    """Authorize exact argv and cwd; a host-controlled runner observes the effect."""
    if not isinstance(authority, Authority) or repo_root is None or not parent or not assignment or not callable(runner):
        raise RuntimeError("a protected authority and independently controlled check runner are required")
    try:
        args = shlex.split(cmd)
    except ValueError as exc:
        return _failed_check(name, cmd, 127, f"cannot split command: {exc}")
    if not args:
        return _failed_check(name, cmd, 127, "empty command")
    policy = _verified_policy(authority, repo_root)
    generation = authority.owner_generation()
    directory = str(cwd.resolve(strict=True))
    try:
        Path(directory).relative_to(repo_root.resolve(strict=True))
    except ValueError as exc:
        raise RuntimeError("check directory escapes the authorized project checkout") from exc
    project = authority.project_id
    grant = authority.load_command_grant(project, parent, assignment, args, directory, policy["revision"], generation)
    if grant is None:
        raise RuntimeError(f"no current exact command grant for {name}")
    receipt = authority.require_command(project, parent, assignment, args, directory, policy["revision"], grant, generation)
    if not isinstance(receipt, dict) or receipt.get("state") != "new" or not receipt.get("operation_id"):
        raise RuntimeError("command operation was not prepared")
    observation = runner(args, Path(directory), timeout)
    if (not isinstance(observation, dict) or type(observation.get("exit")) is not int
            or not isinstance(observation.get("tail"), list) or not observation.get("evidence")):
        raise RuntimeError("runner did not return a complete observation; reconcile the pending command")
    if _verified_policy(authority, repo_root) != policy:
        raise RuntimeError("policy changed during the check; reconcile the pending command")
    authority.finish_operation(project, parent, receipt["operation_id"], "completed", generation, proof=observation)
    return {**observation, "name": name, "cmd": cmd}


def _extra_check_name(index: int) -> str:
    return "ticket" if index == 0 else f"ticket-{index + 1}"


def _existing_ticket_worktree(repo_root: Path, ticket_id: str) -> Path:
    wt_path = _ticket_worktree(repo_root, ticket_id)
    if not wt_path.is_dir():
        raise WorktreeError(
            f"Ticket worktree {wt_path} does not exist; create it with create-ticket first.",
            status="ticket_worktree_missing",
        )
    return wt_path


def _checks_record(
    label: str, head_sha: str, results: list[dict[str, Any]], dirty: bool, gate: bool = False
) -> dict[str, Any]:
    """The evidence object: pass only when something ran and every exit code is 0."""
    passed = bool(results) and all(
        type(result.get("exit")) is int and result["exit"] == 0
        and result.get("test_count") != 0 and result.get("skipped") is not True
        and not any(re.search(r"\bran\s+0\s+tests?\b|\b0\s+tests?\s+(?:collected|run)\b", str(line), re.I)
                    for line in result.get("tail", []))
        for result in results
    )
    record: dict[str, Any] = {
        "ticket": label,
        "head_sha": head_sha,
        "status": "pass" if passed else "fail",
        "results": results,
        "dirty": dirty,
        "gate": gate,
    }
    if not results:
        record["reason"] = "no verification ran"
    return record


def run_checks(
    parent_id: str | int,
    ticket_id: str | int | None,
    repo_root: Path,
    config_path: str = DEFAULT_CONFIG_PATH,
    only: list[str] | None = None,
    extra_cmds: list[str] | None = None,
    spec: bool = False,
    named_cmds: list[tuple[str, str]] | None = None,
    exclude: list[str] | None = None,
    gate: bool = False,
    record_fields: dict[str, Any] | None = None,
    extra_unless_configured: str | None = None,
    authority: Authority | None = None,
    runner: Any = None,
) -> dict[str, Any]:
    """Run the configured checks, then named_cmds, then extra_cmds, in a ticket or spec worktree.

    exclude names configured checks to skip; named_cmds and extra_cmds always run. Ticket mode runs in
    .bong/worktrees/ticket-<ticket_id>. spec=True (ticket_id None) runs in
    .bong/worktrees/spec-<parent_id>, created when missing. The evidence object is written under
    <repo_root>/.bong/handoffs and returned with its path in "evidence_path". gate=True marks the record
    as written by gate-ticket; only bong_flow.gate_ticket passes it. record_fields are keys added to the
    evidence object, such as the brief and rule ids gate-ticket records. extra_unless_configured
    adds one previously approved command only if it is not already selected from project configuration.
    """
    if not isinstance(authority, Authority) or not callable(runner):
        raise RuntimeError("checks require a protected authority and independently controlled runner")
    _verified_policy(authority, repo_root)
    if record_fields and set(record_fields) & {"ticket", "head_sha", "status", "results", "dirty", "gate", "kind"}:
        raise ValueError("caller cannot replace observed check fields")
    pid = validate_id(parent_id)
    if spec and ticket_id is not None:
        raise ValueError("Give a ticket id or --spec, not both.")
    if not spec and ticket_id is None:
        raise ValueError("Give a ticket id, or --spec to run the spec worktree.")
    tid = None if spec else validate_id(ticket_id)

    config = load_config(config_path, repo_root=repo_root)
    configured = _select_checks(_check_entries(config), None if spec else only, exclude)
    extras = [(_extra_check_name(i), cmd) for i, cmd in enumerate(extra_cmds or [])]
    selected = configured + list(named_cmds or []) + extras

    if spec:
        # Validate selectors against both configurations before creating a worktree.
        if only and _branch_exists(repo_root, _spec_branch(pid)):
            branch_head = run_cmd(["git", "rev-parse", f"refs/heads/{_spec_branch(pid)}"], cwd=repo_root).stdout.strip()
            _select_checks(_check_entries(config) + _committed_check_entries(repo_root, branch_head, config_path), only, exclude)
        cwd = _spec_worktree(repo_root, pid)
        if not cwd.is_dir():
            raise WorktreeError("spec worktree must already exist under managed authority", status="spec_worktree_missing")
        label, stem = f"spec-{pid}", f"spec-{pid}"
    else:
        cwd = _existing_ticket_worktree(repo_root, tid)
        label, stem = tid, f"ticket-{tid}"

    head_sha = run_cmd(["git", "rev-parse", "HEAD"], cwd=cwd).stdout.strip()
    if spec:
        entries = _check_entries(config) + _committed_check_entries(repo_root, head_sha, config_path)
        configured = _select_checks(entries, only, exclude)
        seen: set[tuple[str, str]] = set()
        unique: list[tuple[str, str]] = []
        for entry in configured:
            if entry not in seen:
                unique.append(entry)
                seen.add(entry)
        configured = unique
        selected = configured + list(named_cmds or []) + extras
    if extra_unless_configured and not any(cmd == extra_unless_configured for _, cmd in configured):
        selected.append((_extra_check_name(len(extras)), extra_unless_configured))
    dirty = bool(run_cmd(["git", "status", "--porcelain"], cwd=cwd).stdout.strip())
    timeout = _check_timeout_s(config)
    results = [_run_one(name, cmd, cwd, timeout, authority=authority, repo_root=repo_root, parent=pid,
                        assignment=label, runner=runner) for name, cmd in selected]
    end_head = run_cmd(["git", "rev-parse", "HEAD"], cwd=cwd).stdout.strip()
    dirty = dirty or bool(run_cmd(["git", "status", "--porcelain"], cwd=cwd).stdout.strip()) or end_head != head_sha
    record = _checks_record(label, head_sha, results, dirty, gate)
    record.update(record_fields or {})
    if spec and not only and not exclude:
        record["kind"] = "final"
    evidence_path = repo_root / ".bong" / "handoffs" / f"{stem}-checks.json"
    save_json_atomic(evidence_path, record)
    return {**record, "evidence_path": str(evidence_path)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="bong-skills isolated git worktree manager")
    add_common_args(parser)
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to .bong/config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare-spec", help="Create or ensure bong/spec-<parent_id> branch")
    p_prep.add_argument("parent_id", help="Parent spec issue number")
    p_prep.add_argument(
        "--base", default=None,
        help="Base ref (defaults to the local or origin-tracking remote.branch, or HEAD if unconfigured)",
    )

    p_crt = sub.add_parser("create-ticket", help="Create isolated worktree for a child ticket")
    p_crt.add_argument("parent_id", help="Parent spec issue number")
    p_crt.add_argument("ticket_id", help="Child ticket issue number")

    p_ver = sub.add_parser("verify-touches", help="Verify ticket changes stay within Touches patterns")
    p_ver.add_argument("parent_id", help="Parent spec issue number")
    p_ver.add_argument("ticket_id", help="Child ticket issue number")
    p_ver.add_argument("--touches", nargs="+", required=True, help="Allowed path/glob patterns")

    p_mrg = sub.add_parser("merge-ticket", help="Merge ticket branch cleanly into bong/spec-<parent_id>")
    p_mrg.add_argument("parent_id", help="Parent spec issue number")
    p_mrg.add_argument("ticket_id", help="Child ticket issue number")

    p_cln = sub.add_parser("cleanup", help="Remove ticket worktree and delete ticket branch")
    p_cln.add_argument("ticket_id", help="Child ticket issue number")
    p_cln.add_argument("--parent", default=None, help="Parent spec issue number for merge verification")
    p_cln.add_argument("--force", action="store_true", help="Force removal of worktree and branch")

    p_clns = sub.add_parser("cleanup-spec", help="Remove temporary spec worktree")
    p_clns.add_argument("parent_id", help="Parent spec issue number")
    removal = p_clns.add_mutually_exclusive_group()
    removal.add_argument("--force", action="store_true", help="Force removal (manual use only)")
    removal.add_argument("--expected-head", help="Remove only the spec worktree at the just-published commit")

    p_chk = sub.add_parser("run-checks", help="Run configured checks and --cmd, write the checks evidence file")
    p_chk.add_argument("parent_id", help="Parent spec issue number")
    p_chk.add_argument("ticket_id", nargs="?", default=None, help="Child ticket issue number (omit with --spec)")
    p_chk.add_argument("--spec", action="store_true", help="Run in the spec worktree instead of a ticket worktree")
    p_chk.add_argument("--only", nargs="+", default=None, metavar="NAME", help="Run only these configured checks")
    p_chk.add_argument(
        "--exclude", nargs="+", default=None, metavar="NAME", help="Skip these configured checks (e.g. e2e)"
    )
    p_chk.add_argument(
        "--cmd", action="append", default=None, metavar="COMMAND",
        help="Extra command run after the checks (repeatable)",
    )

    sub.add_parser("status", help="List active .bong/worktrees entries")
    return parser


def _check_config(config_path: str, repo_root: Path) -> None:
    """Validate .bong/config.json when it exists; worktree commands also work without one."""
    try:
        config = load_config(config_path, repo_root=repo_root)
    except FileNotFoundError:
        return
    validate_config(config)


def _error_payload(exc: Exception) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": str(exc)}
    if isinstance(exc, WorktreeError):
        payload["status"] = exc.status
        payload.update(exc.fields)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = find_repo_root()
    try:
        _check_config(args.config, repo_root)
        if args.command == "prepare-spec":
            out = prepare_spec(args.parent_id, args.base, args.config, repo_root)
        elif args.command == "create-ticket":
            out = create_ticket_worktree(args.parent_id, args.ticket_id, repo_root)
        elif args.command == "verify-touches":
            out = verify_touches(args.parent_id, args.ticket_id, args.touches, repo_root)
        elif args.command == "merge-ticket":
            out = merge_ticket(args.parent_id, args.ticket_id, repo_root, config_path=args.config)
        elif args.command == "cleanup":
            out = cleanup_ticket(args.ticket_id, repo_root, parent_id=args.parent, force=args.force)
        elif args.command == "cleanup-spec":
            out = cleanup_spec(args.parent_id, repo_root, force=args.force, expected_head=args.expected_head)
        elif args.command == "run-checks":
            out = run_checks(
                args.parent_id,
                args.ticket_id,
                repo_root,
                config_path=args.config,
                only=args.only,
                extra_cmds=args.cmd,
                spec=args.spec,
                exclude=args.exclude,
            )
            emit(out, pretty=args.pretty)
            return 0 if out["status"] == "pass" else 1
        elif args.command == "status":
            out = list_worktree_status(repo_root)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2

        emit(out, pretty=args.pretty)
        return 0
    except Exception as exc:
        print(json.dumps(_error_payload(exc), separators=(",", ":"), ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
