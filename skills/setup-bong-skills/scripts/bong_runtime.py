#!/usr/bin/env python3
"""Host-neutral failure, advisor, recovery, and authority entry point.

No worker is launched by this module. Host claims and protected authority must be
provided by the live host; configuration is not proof of either.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

# The source package exposes migration preview/recovery even when a project's
# installation is incomplete. It never loads a target's Python files.
if __name__ == "__main__" and "migrate" in sys.argv[1:]:
    if ".bong" in Path(__file__).resolve().parts:
        print(json.dumps({"status": "refused", "error": "Use the separately trusted package for migration."}))
        raise SystemExit(1)
    sys.dont_write_bytecode = True
    from bong_migrate import add_migration_commands, handle_migration

    _migration_parser = argparse.ArgumentParser(description="Installation preview and recovery")
    _migration_parser.add_argument("--repo", type=Path, default=None)
    _migration_parser.add_argument("--pretty", action="store_true")
    _migration_subs = _migration_parser.add_subparsers(dest="command", required=True)
    add_migration_commands(_migration_subs)
    try:
        _migration_args = _migration_parser.parse_args()
        _migration_result = handle_migration(_migration_args)
    except (ValueError, OSError, RuntimeError) as _exc:
        print(json.dumps({"status": "refused", "error": str(_exc)}))
        raise SystemExit(1) from _exc
    print(json.dumps(_migration_result, indent=2 if _migration_args.pretty else None))
    raise SystemExit(1 if _migration_result.get("status") in {"refused", "hold"} else 0)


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
    pointer = json.loads((runtime / "current.json").read_text(encoding="utf-8"))
    journal = json.loads((runtime / "journal.json").read_text(encoding="utf-8"))
    if (pointer.get("generation") != generation.name or journal.get("generation") != generation.name
            or journal.get("phase") != "active"):
        raise ValueError("installation is not active; only recovery is permitted")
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
    manifest = json.loads((generation / ".generation-inventory.json").read_text(encoding="utf-8"))
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if manifest.get("schema") != 1 or manifest.get("version") != 10 or hashlib.sha256(canonical).hexdigest() != generation.name:
        raise ValueError("generation inventory does not match the active identity")
    files = manifest.get("files")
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
    actual: set[str] = set()
    for path in (generation / "skills").rglob("*"):
        if path.is_symlink() or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            raise ValueError("generation contains unverified links or bytecode")
        if path.is_file():
            rel = path.relative_to(generation).as_posix()
            actual.add(rel)
            if files.get(rel) != hashlib.sha256(path.read_bytes()).hexdigest():
                raise ValueError(f"generation content mismatch: {rel}")
    if actual != set(files):
        raise ValueError("generation inventory and installed files differ")
    if _read_only_entrypoint(script.name, sys.argv[1:]):
        sys.dont_write_bytecode = True
        return
    # Checkpoint every potentially consequential entry before a pack import.
    import fcntl
    import os
    import uuid

    descriptor = os.open(runtime / "migration.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        pointer = json.loads((runtime / "current.json").read_text(encoding="utf-8"))
        journal_path = runtime / "journal.json"
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        if (pointer.get("generation") != generation.name or journal.get("generation") != generation.name
                or journal.get("phase") != "active"):
            raise ValueError("installation changed during verification")
        effects = journal.get("effects")
        if not isinstance(effects, list):
            raise ValueError("installation effect history is invalid")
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

from bong_common import DEFAULT_STATE_PATH, emit, find_repo_root, load_config, update_state, validate_id

SCRIPT_VERSION = 10
FAILURE_HISTORY_LIMIT = 5
LESSON_EVIDENCE_KEY = "lesson_evidence"
LESSON_EVIDENCE_LIMIT = 10


class HumanDecisionRequiredError(RuntimeError):
    def __init__(self, ticket_id: str, decision: dict[str, Any], action: str) -> None:
        super().__init__(f"Ticket #{ticket_id} needs a current human decision before {action}: {decision['reason']}")
        self.ticket_id = ticket_id
        self.decision = decision

    def payload(self) -> dict[str, Any]:
        return {"error": str(self), "status": "human_decision_required", "ticket_id": self.ticket_id,
                "decision": decision_fields(self.decision), "next_action": "ask_user"}


def _advisor_cfg(config: dict[str, Any]) -> dict[str, Any]:
    roles = config.get("roles")
    advisor = roles.get("advisor") if isinstance(roles, dict) else None
    return advisor if isinstance(advisor, dict) else {}


def advisor_enabled(config: dict[str, Any]) -> bool:
    return _advisor_cfg(config).get("enabled") is True


def _advisor_thresholds(config: dict[str, Any]) -> tuple[int, int]:
    advisor = _advisor_cfg(config)
    before = advisor.get("trigger_after_failures", 3)
    after = advisor.get("max_post_advisor_retries", 2)
    if isinstance(before, bool) or not isinstance(before, int) or before < 1:
        raise ValueError("roles.advisor.trigger_after_failures must be an integer >= 1")
    if isinstance(after, bool) or not isinstance(after, int) or after < 0:
        raise ValueError("roles.advisor.max_post_advisor_retries must be an integer >= 0")
    return before, after


def _new_ticket() -> dict[str, Any]:
    return {"consecutive_failures": 0, "advisor_consultations": 0, "post_advisor_failures": 0,
            "history": [], "attempts": {}, "events": {}, "advisor_request": None}


def _ticket_entry(state: dict[str, Any], key: str) -> dict[str, Any]:
    tickets = state.get("tickets")
    record = tickets.get(key) if isinstance(tickets, dict) else None
    return {**_new_ticket(), **(record if isinstance(record, dict) else {})}


def _flags(config: dict[str, Any], entry: dict[str, Any]) -> dict[str, bool]:
    before, after = _advisor_thresholds(config)
    consulted = entry["advisor_consultations"] > 0
    return {"advisor_required": entry["consecutive_failures"] > before and not consulted,
            "human_escalation_required": consulted and entry["post_advisor_failures"] >= after}


def decision_fields(decision: dict[str, Any]) -> dict[str, Any]:
    return {key: decision[key] for key in ("key", "revision", "question")}


def _approved(state: dict[str, Any], key: str, revision: str, *, scope: str | None = None) -> bool:
    """Read an approval only from the exact local project and parent, never another parent."""
    if scope is None:
        return False
    decisions = state.get("decisions")
    parent = decisions.get(str(scope)) if isinstance(decisions, dict) else None
    record = parent.get(key) if isinstance(parent, dict) else None
    current = record.get("current") if isinstance(record, dict) else None
    return isinstance(current, dict) and current.get("revision") == revision and current.get("answer") == "approve"


def human_decision(config: dict[str, Any], state: dict[str, Any], ticket_id: str | int,
                   *, scope: str | None = None, action: str | None = None) -> dict[str, Any] | None:
    key = validate_id(ticket_id)
    tickets = state.get("tickets")
    if not isinstance(tickets, dict) or key not in tickets:
        return None
    entry = _ticket_entry(state, key)
    if not _flags(config, entry)["human_escalation_required"]:
        return None
    digest = hashlib.sha256(json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if action is not None and action not in {"retry", "release", "abandon"}:
        raise ValueError("escalation action must be retry, release or abandon")
    decision_key = f"escalation-{key}" + (f"-{action}" if action else "")
    revision = f"failures-{digest}"
    reason = "the post-advisor delivery retry limit was reached"
    return {"key": decision_key, "revision": revision, "reason": reason,
            "question": (f"Approve {action} for ticket #{key}?" if action
                         else f"Ticket #{key} reached its retry limit. Choose Retry, Release, or Abandon."),
            "approved": bool(action is not None and scope is not None and entry.get("scope") == str(scope)
                             and _approved(state, decision_key, revision, scope=scope))}


def require_human_decision(config: dict[str, Any], state: dict[str, Any], ticket_id: str | int,
                           action: str, *, scope: str | None = None, choice: str | None = None) -> None:
    decision = human_decision(config, state, ticket_id, scope=scope, action=choice)
    if decision is not None and not decision["approved"]:
        raise HumanDecisionRequiredError(validate_id(ticket_id), decision, action)


def _note_lesson_evidence(state: dict[str, Any], key: str, reason: str) -> None:
    store = state.setdefault(LESSON_EVIDENCE_KEY, {})
    if not isinstance(store, dict):
        raise ValueError("invalid lesson evidence state")
    entry = store.get(key, {})
    if not isinstance(entry, dict):
        raise ValueError("invalid lesson evidence record")
    reasons = entry.get("reasons", [])
    reasons = reasons if isinstance(reasons, list) else []
    store[key] = {"failures": int(entry.get("failures", 0)) + 1,
                  "reasons": (reasons + [reason])[-LESSON_EVIDENCE_LIMIT:]}


def record_failure(config: dict[str, Any], ticket_id: str | int, reason: str,
                   state_path: str = DEFAULT_STATE_PATH, repo_root: Path | None = None, *,
                   attempt_id: str | None = None, event_id: str | None = None,
                   category: str = "delivery", scope: str | None = None,
                   revision: str | None = None) -> dict[str, Any]:
    """Project reported failures for display; this state never grants a retry."""
    key = validate_id(ticket_id)
    if category not in {"delivery", "expected_red", "infrastructure"}:
        raise ValueError("unknown failure category")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("a failure reason is required")
    if not all(isinstance(value, str) and value.strip() for value in (attempt_id, event_id, scope, revision)):
        return {"ticket_id": key, "status": "unverified", "advisor_required": False,
                "human_escalation_required": False, "next_action": "reconcile_attempt"}
    root = repo_root or find_repo_root()
    duplicate = False

    def apply(locked: dict[str, Any]) -> None:
        nonlocal duplicate
        entry = _ticket_entry(locked, key)
        if entry.get("scope") not in (None, scope) or entry.get("scope_revision") not in (None, revision):
            raise ValueError("failure belongs to a different scope or revision; reconcile it first")
        entry["scope"], entry["scope_revision"] = scope, revision
        attempts, events = entry["attempts"], entry["events"]
        if not isinstance(attempts, dict) or not isinstance(events, dict):
            raise ValueError("invalid attempt or event history")
        reported = {"attempt_id": attempt_id, "category": category, "reason": reason.strip()}
        if event_id in events:
            if events[event_id] != reported:
                raise ValueError("event ID conflicts with its previous payload")
            duplicate = True
        else:
            prior = attempts.get(attempt_id) if category == "delivery" else None
            outcome = {"category": category, "reason": reason.strip()}
            if prior is not None and prior != outcome:
                raise ValueError("delivery attempt conflicts with its previous outcome")
            events[event_id] = reported
            if category == "delivery" and prior is not None:
                duplicate = True
            elif category == "delivery":
                attempts[attempt_id] = outcome
                entry["consecutive_failures"] += 1
                if entry["advisor_consultations"]:
                    entry["post_advisor_failures"] += 1
                history = entry["history"] if isinstance(entry["history"], list) else []
                stamp = {"attempt_id": attempt_id, "event_id": event_id, "reason": reason.strip(),
                         "timestamp": datetime.now(timezone.utc).isoformat()}
                entry["history"] = (history + [stamp])[-FAILURE_HISTORY_LIMIT:]
                _note_lesson_evidence(locked, key, reason.strip())
        locked.setdefault("tickets", {})[key] = entry

    saved = update_state(apply, state_path=state_path, repo_root=root)
    entry = _ticket_entry(saved, key)
    before, after = _advisor_thresholds(config)
    result = {"ticket_id": key, "status": "duplicate" if duplicate else "recorded",
              "consecutive_failures": entry["consecutive_failures"], "trigger_after_failures": before,
              "advisor_enabled": advisor_enabled(config), "advisor_consultations": entry["advisor_consultations"],
              "post_advisor_failures": entry["post_advisor_failures"], "max_post_advisor_retries": after,
              "authority": "advisory projection only", **_flags(config, entry)}
    if decision := human_decision(config, saved, key, scope=scope):
        result["decision"] = decision_fields(decision)
    return result


def prepare_advisor(config: dict[str, Any], ticket_id: str | int, *, scope: str, revision: str,
                    request_id: str, state_path: str = DEFAULT_STATE_PATH,
                    repo_root: Path | None = None) -> dict[str, Any]:
    key = validate_id(ticket_id)
    advisor = _advisor_cfg(config).get("model")
    if not advisor_enabled(config) or not isinstance(advisor, str) or not advisor.strip():
        raise ValueError("the selected advisor is unavailable or unspecified")
    if not all(isinstance(x, str) and x.strip() for x in (scope, revision, request_id)):
        raise ValueError("scope, revision and request_id are required")
    request: dict[str, Any] = {}

    def prepare(state: dict[str, Any]) -> None:
        entry = _ticket_entry(state, key)
        if entry.get("scope") != scope or entry.get("scope_revision") != revision or not _flags(config, entry)["advisor_required"]:
            raise ValueError("advisor request does not match the current required escalation")
        existing = entry.get("advisor_request")
        if isinstance(existing, dict) and existing.get("request_id") != request_id:
            raise ValueError("an advisor request is already pending")
        request.update({"request_id": request_id, "advisor": advisor, "scope": scope, "revision": revision,
                        "failure_count": entry["consecutive_failures"], "status": "pending"})
        entry["advisor_request"] = dict(request)
        state.setdefault("tickets", {})[key] = entry

    update_state(prepare, state_path=state_path, repo_root=repo_root or find_repo_root())
    return request


def record_advisor_reply(ticket_id: str | int, *, scope: str, revision: str, request_id: str,
                         advisor: str, answer: str, decision: str, state_path: str = DEFAULT_STATE_PATH,
                         repo_root: Path | None = None) -> dict[str, Any]:
    key = validate_id(ticket_id)
    if not all(isinstance(x, str) and x.strip() for x in (scope, revision, request_id, advisor, answer, decision)):
        raise ValueError("matching advisor, request, revision, answer and decision are required")

    def record(state: dict[str, Any]) -> None:
        entry = _ticket_entry(state, key)
        request = entry.get("advisor_request")
        if not isinstance(request, dict) or any(request.get(k) != v for k, v in {
            "scope": scope, "revision": revision, "request_id": request_id, "advisor": advisor,
            "status": "pending", "failure_count": entry["consecutive_failures"]}.items()):
            raise ValueError("advisor answer does not match the current pending request")
        entry["advisor_request"] = {**request, "status": "answered", "answer": answer, "decision": decision}
        entry["advisor_consultations"] += 1
        entry["post_advisor_failures"] = 0
        state.setdefault("tickets", {})[key] = entry

    update_state(record, state_path=state_path, repo_root=repo_root or find_repo_root())
    return {"status": "answered", "ticket_id": key, "request_id": request_id}


def reset_failures(ticket_id: str | int, state_path: str = DEFAULT_STATE_PATH, repo_root: Path | None = None,
                   config: dict[str, Any] | None = None, *, scope: str | None = None) -> dict[str, Any]:
    key = validate_id(ticket_id)
    existed = False

    def reset(state: dict[str, Any]) -> None:
        nonlocal existed
        if config is not None:
            require_human_decision(config, state, key, "failures are reset", scope=scope, choice="retry")
        existed = key in state.setdefault("tickets", {})
        state["tickets"].pop(key, None)

    update_state(reset, state_path=state_path, repo_root=repo_root or find_repo_root())
    return {"ticket_id": key, "reset": True, "had_history": existed}


def recover_attempt(record: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    """Interpret externally supplied settlement evidence without sending a request or retrying."""
    required = ("attempt_id", "attempt_key", "owner_generation")
    matches = all(record.get(k) is not None and observation.get(k) == record[k] for k in required)
    proven = (observation.get("independent") is True and isinstance(observation.get("source"), str)
              and bool(observation["source"].strip()) and isinstance(observation.get("evidence"), str)
              and bool(observation["evidence"].strip()))
    status = observation.get("status")
    if matches and proven and status in {"stopped", "refused", "isolated"}:
        return {"status": status, "reason": "independent observation matches the attempt",
                "evidence": observation["evidence"]}
    return {"status": "unresolved", "reason": "matching independent settlement or isolation is missing",
            "next_action": "hold reservation and reconcile"}


def resolve_failure(config: dict[str, Any], ticket_id: str | int, action: str, *, scope: str,
                    record: dict[str, Any], observation: dict[str, Any],
                    state_path: str = DEFAULT_STATE_PATH, repo_root: Path | None = None) -> dict[str, Any]:
    """Record the selected action; it is not a protected grant or an external cancellation."""
    if action not in {"retry", "release", "abandon"}:
        raise ValueError("resolution action must be retry, release or abandon")
    key = validate_id(ticket_id)
    settlement = recover_attempt(record, observation)
    if action in {"retry", "release"} and settlement["status"] == "unresolved":
        raise ValueError("retry or release requires independent settlement or isolation")
    outcome: dict[str, Any] = {}

    def apply(state: dict[str, Any]) -> None:
        decision = human_decision(config, state, key, scope=scope, action=action)
        if not decision or not decision["approved"]:
            raise ValueError("this exact escalation action has no current scoped approval")
        entry = _ticket_entry(state, key)
        entry.setdefault("resolutions", []).append({"action": action, "scope": scope,
                                                      "decision_revision": decision["revision"],
                                                      "settlement": settlement})
        state.setdefault("tickets", {})[key] = entry
        outcome.update({"status": action, "ticket_id": key, "settlement": settlement,
                        "authority": "projection; protected authority must approve any subsequent effect"})

    update_state(apply, state_path=state_path, repo_root=repo_root or find_repo_root())
    return outcome


def check_runtime(config: dict[str, Any] | None, repo_root: Path) -> dict[str, Any]:
    del config, repo_root
    return {"status": "unknown", "detail": "A live host report is required before delegation."}


def build_parser() -> argparse.ArgumentParser:
    from bong_authority import add_authority_commands
    from bong_hosts import add_host_commands
    from bong_migrate import add_migration_commands

    parser = argparse.ArgumentParser(description="Portable runtime and installation controls")
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--config", default=".bong/config.json")
    parser.add_argument("--state", default=DEFAULT_STATE_PATH)
    parser.add_argument("--pretty", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    add_host_commands(sub)
    add_authority_commands(sub)
    add_migration_commands(sub)
    recover = sub.add_parser("recover-attempt", help="Classify supplied independent settlement evidence")
    recover.add_argument("record", help="Attempt record JSON")
    recover.add_argument("observation", help="Settlement observation JSON")
    resolution = sub.add_parser("resolve-failure", help="Record an approved, action-specific failure resolution")
    resolution.add_argument("ticket")
    resolution.add_argument("action", choices=("retry", "release", "abandon"))
    resolution.add_argument("--scope", required=True)
    resolution.add_argument("--record", required=True, help="Attempt record JSON")
    resolution.add_argument("--observation", required=True, help="Independent observation JSON")
    failure = sub.add_parser("failure", help="Record one identified delivery outcome")
    failure.add_argument("ticket")
    failure.add_argument("reason")
    for option in ("attempt-id", "event-id", "scope", "revision"):
        failure.add_argument("--" + option, required=True)
    failure.add_argument("--category", choices=("delivery", "expected_red", "infrastructure"), default="delivery")
    request = sub.add_parser("advisor-request", help="Prepare a revision-bound advisor question")
    request.add_argument("ticket")
    for option in ("scope", "revision", "request-id"):
        request.add_argument("--" + option, required=True)
    reply = sub.add_parser("advisor-answer", help="Record the matching advisor answer and decision")
    reply.add_argument("ticket")
    for option in ("scope", "revision", "request-id", "advisor", "answer", "decision"):
        reply.add_argument("--" + option, required=True)
    return parser


def main(argv: list[str] | None = None, *, authority_factory: Callable | None = None,
         installation_authorizer: Callable | None = None) -> int:
    from bong_authority import handle_authority
    from bong_hosts import handle_host
    from bong_migrate import handle_migration

    args = build_parser().parse_args(argv)
    root = args.repo or find_repo_root()
    try:
        if args.command == "host":
            result = handle_host(args, authority_factory=authority_factory)
        elif args.command == "authority":
            result = handle_authority(args, authority_factory=authority_factory)
        elif args.command == "migrate":
            result = handle_migration(args, installation_authorizer=installation_authorizer)
        elif args.command == "recover-attempt":
            result = recover_attempt(json.loads(args.record), json.loads(args.observation))
        elif args.command == "resolve-failure":
            result = resolve_failure(load_config(args.config, root), args.ticket, args.action, scope=args.scope,
                                     record=json.loads(args.record), observation=json.loads(args.observation),
                                     state_path=args.state, repo_root=root)
        elif args.command == "failure":
            result = record_failure(load_config(args.config, root), args.ticket, args.reason, args.state, root,
                                    attempt_id=args.attempt_id, event_id=args.event_id, category=args.category,
                                    scope=args.scope, revision=args.revision)
        elif args.command == "advisor-request":
            result = prepare_advisor(load_config(args.config, root), args.ticket, scope=args.scope,
                                     revision=args.revision, request_id=args.request_id, state_path=args.state,
                                     repo_root=root)
        else:
            result = record_advisor_reply(args.ticket, scope=args.scope, revision=args.revision,
                                          request_id=args.request_id, advisor=args.advisor, answer=args.answer,
                                          decision=args.decision, state_path=args.state, repo_root=root)
    except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        emit({"status": "refused", "error": str(exc)}, args.pretty)
        return 1
    emit(result, args.pretty)
    return 1 if result.get("status") in {"refused", "unresolved", "unverified", "hold", "reconciliation"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
