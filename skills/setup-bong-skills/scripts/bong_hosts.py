"""Translate supplied host observations into offline role decisions.

This is not a host probe: the trusted host integration must obtain, authenticate
and refresh the report. A JSON file, worker assertion or executable's presence
cannot establish host identity, model, authority or isolation.
"""
from __future__ import annotations

import json
import hashlib
import math
import os
import re
import stat
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from bong_authority import Authority
from bong_common import DEFAULT_WORKER_TIMEOUT_MS, validate_config
from bong_contract import contained_path, fingerprint, selector_matches
from bong_decisions import Decision, decide

SCRIPT_VERSION = 10


def _time(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return result if result.tzinfo is not None and result.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def assess_worker(snapshot: Mapping, *, direction: str = "native") -> Decision:
    """Assess a supplied current report. This neither probes nor grants access."""
    unavailable = Decision("Hold", "Route unavailable", "Report the unavailable operation")
    if not isinstance(snapshot, Mapping):
        return unavailable
    report, qualification, selection = (snapshot.get(key) for key in ("report", "qualification", "selection"))
    if not isinstance(report, Mapping) or not isinstance(qualification, Mapping) or not isinstance(selection, Mapping):
        return unavailable
    required_report = ("host", "version", "session_id", "account", "policy_revision", "checkout")
    if not all(_text(report.get(key)) for key in required_report):
        return unavailable
    now, observed, expiry, qualified_until = (_time(value) for value in (
        snapshot.get("now"), report.get("observed_at"), report.get("expires_at"), qualification.get("expires_at")))
    if now is None or observed is None or expiry is None or qualified_until is None:
        return unavailable
    if not observed <= now < expiry or not now < qualified_until:
        return unavailable
    if not _text(report.get("observation_id")):
        return unavailable
    if (report.get("source") != "host_interface" or report.get("policy") != "allowed"
            or any(qualification.get(key) != report.get(key) for key in ("host", "version", "account", "policy_revision"))
            or direction not in ("native", "codex_to_claude_code")
            or qualification.get("direction") != direction or qualification.get("operation") != "worker_write"
            or qualification.get("status") not in ("automatic", "supervised")):
        return unavailable
    if direction == "codex_to_claude_code" and (report.get("host") != "claude_code" or report.get("root_host") != "codex"):
        return unavailable
    capabilities = report.get("capabilities")
    if not isinstance(capabilities, Mapping) or any(capabilities.get(key) is not True for key in (
            "fresh_context", "checkout_enforced", "scoped_writes", "revocable", "permission_current")):
        return unavailable
    if not _text(selection.get("checkout")) or selection["checkout"] != report["checkout"]:
        return unavailable
    if selection.get("mode") not in ("exact", "inherit", "default") or type(selection.get("different_required")) is not bool:
        return unavailable
    mode, requested = selection["mode"], selection.get("model")
    effective, root = report.get("effective_model"), report.get("root_model")
    if any(value is not None and not _text(value) for value in (requested, effective, root)):
        return unavailable
    effort, observed_effort = selection.get("effort"), report.get("effective_effort")
    if any(value is not None and not _text(value) for value in (effort, observed_effort)):
        return unavailable
    if mode == "exact":
        verified = report.get("identities_canonical") is True or report.get("model_selection_guaranteed") is True
        model_status = "satisfied" if verified and _text(requested) and requested == effective else "unmet"
    else:
        model_status = "not_required"
    effort_status = "not_required" if effort is None else ("satisfied" if effort == observed_effort else "unmet")
    canonical = report.get("identities_canonical") is True
    if mode == "inherit":
        conflict = canonical and _text(root) and _text(effective) and root != effective
        inherited = not conflict and (report.get("inheritance") == "guaranteed" or (canonical and _text(root) and root == effective))
        inheritance_status = "unmet" if conflict else ("satisfied" if inherited else "unconfirmed")
    else:
        inheritance_status = "not_required"
    if mode == "inherit" and selection["different_required"]:
        difference = "same"
    elif canonical and _text(root) and _text(effective) and root == effective:
        difference = "same"
    elif report.get("difference_proved") is True:
        difference = "different"
    elif canonical and _text(root) and _text(effective):
        difference = "different"
    else:
        difference = "unknown"
    role = {"route": {"policy": "allowed", "capability": "current"}, "selection": {
        "model": model_status, "effort": effort_status, "inheritance": inheritance_status,
        "different_required": selection["different_required"], "difference": difference,
    }}
    return decide("assess_worker", role)


def evaluate_at_elevation(selected: Mapping, current: Mapping, *, automatic: bool = True,
                          direction: str = "native") -> Decision:
    """Reassess with a newly obtained report and preserve the root binding."""
    previous = assess_worker(selected, direction=direction)
    if previous.decision != "Allow":
        return previous
    fresh = assess_worker(current, direction=direction)
    if fresh.decision != "Allow":
        return fresh
    if automatic and current["qualification"].get("status") != "automatic":
        return Decision("Hold", "Route unavailable", "Report the unavailable operation")
    old_time, new_time = _time(selected.get("now")), _time(current.get("now"))
    old_report, new_report = _time(selected["report"].get("observed_at")), _time(current["report"].get("observed_at"))
    if old_time is None or new_time is None or old_report is None or new_report is None:
        return Decision("Hold", "Route unavailable", "Report the unavailable operation")
    if new_time < old_time or new_report < old_report or selected["report"]["observation_id"] == current["report"]["observation_id"]:
        return Decision("Hold", "Route unavailable", "Report the unavailable operation")
    if selected.get("selection") != current.get("selection") or any(
        selected["report"].get(key) != current["report"].get(key)
        for key in ("host", "version", "session_id", "account", "policy_revision", "root_model", "checkout")
    ):
        return Decision("Hold", "Route unavailable", "Report the unavailable operation")
    return fresh


# These interfaces are for a host-controlled embedding, never for JSON or
# project configuration to select a program, arguments, environment or adapter.
# The embedding must authenticate the adapter and independent observer, enforce
# the reported limits, and qualify the exact host version and direction. Nothing
# in this module by itself establishes a live qualification.
_DIRECTIONS = frozenset({"native", "codex_to_claude_code"})
_INITIAL_TOOLS = frozenset({"read_file", "edit_test"})
_PHASE_TOOLS = _INITIAL_TOOLS | {"edit_source"}
_REQUEST_KEYS = frozenset({"version", "direction", "transport", "project", "parent", "assignment", "attempt_key",
                           "owner_generation", "recipient", "account", "policy_revision", "rules_fingerprint", "checkout", "base",
                           "actions", "files", "tools", "selection", "effective_identity", "brief", "limits"})
_CAPABILITIES = ("controlled_tools", "bounded_input", "bounded_output", "deadline_enforced",
                 "attempt_lookup", "one_use_submission", "fixed_interface", "minimal_environment", "no_auth_prompts")
_LOOKUP_TIMEOUT_SECONDS = 30


def _wire(value, maximum=65536):
    try:
        data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("non-JSON transport data") from exc
    if len(data) > maximum:
        raise ValueError("transport size limit exceeded")
    return data


def _token(value, maximum=256):
    return (_text(value) and len(value) <= maximum
            and all(ord(char) >= 32 and ord(char) != 127 for char in value))


def _unique_tokens(value, *, maximum=128, item_limit=512):
    return (isinstance(value, list) and len(value) <= maximum
            and all(_token(item, item_limit) for item in value) and len(value) == len(set(value)))


def _validated_request(request):
    if (not isinstance(request, dict) or set(request) != _REQUEST_KEYS
            or type(request.get("version")) is not int or request["version"] != 1):
        raise ValueError("unsupported or non-minimal host request")
    if not isinstance(request.get("direction"), str) or request["direction"] not in _DIRECTIONS:
        raise ValueError("unsupported direction")
    if request.get("transport") not in ("automatic", "supervised"):
        raise ValueError("unsupported transport")
    for field in ("project", "parent", "assignment", "attempt_key", "recipient", "account", "policy_revision", "rules_fingerprint", "base"):
        if not _token(request.get(field)):
            raise ValueError("invalid host request identity")
    if type(request.get("owner_generation")) is not int or request["owner_generation"] < 1:
        raise ValueError("invalid owner generation")
    checkout = request.get("checkout")
    if not _token(checkout, 4096) or not Path(checkout).is_absolute():
        raise ValueError("an absolute checkout is required")
    if request.get("actions") != ["edit_test"]:
        raise ValueError("only test edits are supported by this launch")
    if not _unique_tokens(request.get("files")) or not request["files"]:
        raise ValueError("concrete unique files are required")
    if any(not contained_path(Path(checkout), path) for path in request["files"]):
        raise ValueError("request escapes checkout")
    if not _unique_tokens(request.get("tools")) or not set(request["tools"]).issubset(_INITIAL_TOOLS):
        raise ValueError("unsupported tool")
    selection = request.get("selection")
    if (not isinstance(selection, dict) or set(selection) != {"mode", "model", "effort", "different_required", "checkout"}
            or selection.get("mode") not in ("exact", "inherit", "default")
            or type(selection.get("different_required")) is not bool or selection.get("checkout") != checkout
            or any(value is not None and not _token(value) for value in (selection.get("model"), selection.get("effort")))
            or (selection["mode"] == "exact" and not _token(selection.get("model")))):
        raise ValueError("invalid model selection")
    identity = request.get("effective_identity")
    if (not isinstance(identity, dict) or set(identity) != {"model", "effort"}
            or any(value is not None and not _token(value) for value in identity.values())):
        raise ValueError("invalid effective identity")
    brief = request.get("brief")
    if (not isinstance(brief, dict) or set(brief) != {"condition_id", "condition_text", "check_refs"}
            or not _token(brief.get("condition_id")) or not _text(brief.get("condition_text"))
            or len(brief["condition_text"].encode("utf-8")) > 8192
            or not _unique_tokens(brief.get("check_refs"))
            or any(re.fullmatch(r"[0-9a-f]{64}", item) is None for item in brief["check_refs"])):
        raise ValueError("invalid approved brief")
    limits = request.get("limits")
    if not isinstance(limits, dict) or set(limits) != {"max_input_bytes", "max_output_bytes", "timeout_seconds", "max_turns"}:
        raise ValueError("resource limits are required")
    for field, upper in (("max_input_bytes", 65536), ("max_output_bytes", 65536), ("timeout_seconds", 600), ("max_turns", 16)):
        if type(limits.get(field)) is not int or not 1 <= limits[field] <= upper:
            raise ValueError("invalid resource limit")
    return _wire(request, limits["max_input_bytes"])


def host_request_digest(request):
    """Digest the exact bounded request before reserving and approving launch."""
    return hashlib.sha256(_validated_request(request)).hexdigest()


def _unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _launch_config(authority):
    """Read one regular project config without following links or blocking on a FIFO."""
    if not all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")):
        raise ValueError("safe authoritative config reading is unavailable")
    directory_fd = None
    config_fd = None
    try:
        directory_fd = os.open(Path(authority.repo_root) / ".bong", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        config_fd = os.open("config.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        if not stat.S_ISREG(os.fstat(config_fd).st_mode):
            raise ValueError("authoritative config is not a regular file")
        with os.fdopen(config_fd, "r", encoding="utf-8") as stream:
            config_fd = None
            config = json.load(stream, object_pairs_hook=_unique_json_keys)
        validate_config(config)
        return config
    except (OSError, ValueError, UnicodeError, TypeError, NotImplementedError) as exc:
        raise ValueError("current authoritative project config is unavailable or invalid") from exc
    finally:
        if config_fd is not None:
            os.close(config_fd)
        if directory_fd is not None:
            os.close(directory_fd)


def _launch_request(authority, request, expected_digest):
    """Freeze the approved request and apply the authoritative project's timeout."""
    encoded = _validated_request(request)
    if hashlib.sha256(encoded).hexdigest() != expected_digest:
        raise ValueError("host request changed since reservation")
    config = _launch_config(authority)
    runtime = config.get("runtime", {})
    configured_ms = runtime.get("worker_timeout_ms", DEFAULT_WORKER_TIMEOUT_MS)
    if type(configured_ms) is not int or configured_ms < 1:
        raise ValueError("runtime.worker_timeout_ms must be a positive integer")
    frozen = json.loads(encoded)
    if frozen["limits"]["timeout_seconds"] * 1000 > configured_ms:
        raise ValueError("worker request exceeds the configured timeout")
    return encoded, frozen


def _scope(request, *, phase="test"):
    result = {key: request[key] for key in ("transport", "project", "parent", "assignment", "attempt_key", "owner_generation",
                                             "recipient", "policy_revision", "rules_fingerprint", "checkout", "base", "actions", "files", "tools")}
    result["phase"] = phase
    return result


def _check_context(authority, request, reservation, snapshot, *, allow_settled=False):
    if not isinstance(authority, Authority):
        raise ValueError("protected authority required")
    digest = host_request_digest(request)
    if not isinstance(reservation, dict) or reservation.get("operation_id") != "launch:" + request["attempt_key"]:
        raise ValueError("atomic launch reservation required")
    payload = reservation.get("launch_payload")
    expected = {"assignment": request["assignment"], "attempt_key": request["attempt_key"],
                "checkout": request["checkout"], "base": request["base"], "phase": "test",
                "actor": request["recipient"], "actions": request["actions"], "host_request_digest": digest}
    if (not isinstance(payload, dict) or set(payload) != set(expected) | {"selectors", "intent_approval_id", "policy_approval_id"}
            or any(payload.get(k) != v for k, v in expected.items())):
        raise ValueError("request differs from protected launch")
    if not _unique_tokens(payload["selectors"]) or not payload["selectors"]:
        raise ValueError("invalid protected selectors")
    if any(not any(selector_matches(selector, path) for selector in payload["selectors"]) for path in request["files"]):
        raise ValueError("request exceeds protected selectors")
    project, parent, assignment, attempt = (request[key] for key in ("project", "parent", "assignment", "attempt_key"))
    if authority.project_id != project:
        raise ValueError("project mismatch")
    owner = authority.owner_record()
    authority.require_owner(request["owner_generation"])
    if owner["generation"] != request["owner_generation"] or owner["paused"]:
        raise ValueError("ownership changed or is paused")
    record = authority.get_reservation(project, parent, assignment, attempt)
    allowed_states = ("reserved", "settled") if allow_settled else ("reserved",)
    if (not isinstance(record, dict) or record["state"] not in allowed_states or record["phase"] != "test"
            or record["generation"] != request["owner_generation"] or record["checkout"] != request["checkout"]
            or record["base"] != request["base"] or json.loads(record["actions"]) != request["actions"]
            or json.loads(record["selectors"]) != payload["selectors"]):
        raise ValueError("reservation is stale or differs from request")
    intent = authority.load_intent(project, parent, assignment) or authority.load_intent_by_ref(project, parent, assignment)
    if not isinstance(intent, dict) or intent.get("fingerprint") != record["fingerprint"]:
        raise ValueError("approved intent is unavailable")
    content = intent["content"]
    brief = request["brief"]
    criteria = [item for item in content.get("criteria", []) if item.get("id") == brief["condition_id"]]
    verification = content.get("verification", "")
    checks = [hashlib.sha256(verification.encode("utf-8")).hexdigest()] if verification else []
    if len(criteria) != 1 or criteria[0].get("text") != brief["condition_text"] or brief["check_refs"] != checks:
        raise ValueError("brief differs from approved condition or checks")
    if not isinstance(snapshot, dict):
        raise ValueError("fresh decision required")
    decision_request = snapshot.get("request")
    expected_request = {"actor": request["recipient"], "project": project, "revision": request["base"],
                        "checkout": request["checkout"], "files": request["files"], "tools": request["tools"],
                        "policy_revision": request["policy_revision"]}
    if decision_request != expected_request or snapshot.get("condition") != {"approved": fingerprint(criteria[0]), "current": fingerprint(criteria[0])}:
        raise ValueError("decision scope or condition changed")
    policy = authority.load_policy(project)
    if (not isinstance(policy, dict) or policy.get("revision") != request["policy_revision"]
            or policy.get("rules_fingerprint") != request["rules_fingerprint"]):
        raise ValueError("current protected policy required")
    if snapshot.get("host_request_digest") != digest:
        raise ValueError("decision does not bind exact request")
    return owner


def _check_report(request, snapshot, owner, *, automatic, phase="test"):
    if not isinstance(snapshot, Mapping) or not isinstance(snapshot.get("report"), Mapping):
        raise ValueError("host report missing")
    report = snapshot["report"]
    scope = report.get("scope")
    if (not isinstance(scope, Mapping) or type(scope.get("owner_generation")) is not int
            or snapshot.get("selection") != request["selection"] or scope != _scope(request, phase=phase)
            or report.get("coordinator_actor") != owner["owner"] or report.get("account") != request["account"]
            or report.get("policy_revision") != request["policy_revision"]
            or report.get("effective_model") != request["effective_identity"]["model"]
            or report.get("effective_effort") != request["effective_identity"]["effort"]):
        raise ValueError("host actor, scope, account, policy or effective identity changed")
    if request["direction"] == "native" and report.get("host") != "codex":
        raise ValueError("unsupported native host")
    capabilities = report.get("capabilities")
    if not isinstance(capabilities, Mapping) or any(capabilities.get(key) is not True for key in _CAPABILITIES):
        raise ValueError("host does not enforce bounded test-only submission")
    if capabilities.get("test_only" if phase == "test" else "phase_scoped") is not True:
        raise ValueError("the current work phase is not enforced")
    if request["direction"] == "codex_to_claude_code" and report.get("provider_transfer_approved") is not True:
        raise ValueError("provider transfer is not approved")
    if request["direction"] == "codex_to_claude_code" and (not _token(report.get("interface_version"))
            or snapshot["qualification"].get("interface_version") != report["interface_version"]):
        raise ValueError("external interface version is unqualified")
    if assess_worker(snapshot, direction=request["direction"]).decision != "Allow":
        raise ValueError("host selection or permissions are unavailable")
    if automatic and snapshot["qualification"].get("status") != "automatic":
        raise ValueError("supervised qualification cannot authorize automation")


def _refresh(adapter, request, *, phase="test"):
    # Only bounded, non-brief context is sent to the local trusted observer.
    return adapter.observe(_scope(request, phase=phase), request["selection"])


def _fresh_tracker(tracker, authority, request, *, accepting=False, allow_closed=False):
    """Read complete canonical assignment, parent revision and blocker state from a trusted adapter."""
    import bong_contract
    import bong_tracker

    if getattr(tracker, "project_id", None) != request["project"] or not request["parent"].isdigit():
        raise ValueError("trusted tracker project and parent identity are required")
    intent = (authority.load_intent(request["project"], request["parent"], request["assignment"])
              or authority.load_intent_by_ref(request["project"], request["parent"], request["assignment"]))
    if not isinstance(intent, dict) or not isinstance(intent.get("content"), dict):
        raise ValueError("approved assignment is unavailable")
    content = intent["content"]
    revision = content.get("spec_revision")
    ticket = intent.get("ticket_id")
    if not _token(revision) or not isinstance(ticket, str) or not ticket.isdigit():
        raise ValueError("approved revision or bound tracker assignment is missing")
    parent_detail = tracker.read_issue(int(request["parent"]))
    detail = tracker.read_issue(int(ticket))
    spec = tracker.current_spec_revision(request["parent"])
    if (not isinstance(parent_detail, dict) or parent_detail.get("complete") is not True
            or not isinstance(parent_detail.get("issue"), dict) or not isinstance(detail, dict)
            or detail.get("complete") is not True or not isinstance(detail.get("issue"), dict)
            or not isinstance(spec, dict) or spec.get("complete") is not True or spec.get("revision") != revision):
        raise ValueError("tracker detail or current spec revision is incomplete")
    parent, issue = parent_detail["issue"], detail["issue"]
    issue_status = bong_tracker._issue_state(issue)
    allowed_issue_states = {"open", "closed"} if allow_closed and accepting else {"open"}
    if (bong_tracker._issue_num(parent) != int(request["parent"]) or bong_tracker._issue_state(parent) != "open"
            or bong_tracker._issue_num(issue) != int(ticket) or issue_status not in allowed_issue_states
            or bong_tracker._extract_parent_from_issue(issue) != int(request["parent"])):
        raise ValueError("tracker parent or assignment changed")
    if (not isinstance(parent.get("labels"), list)
            or bong_tracker._extract_labels(parent).intersection({"blocked", "needs-human", "needs-grilling", "needs-triage"})
            or parent.get("_bong_external_blockers") or parent.get("_bong_blocker_error")
            or parent.get("_bong_blockers_complete") is not True
            or ("blockedBy" not in parent and "blocked_by" not in parent)):
        raise ValueError("parent holds or blocker details are incomplete")
    if not isinstance(issue.get("labels"), list):
        raise ValueError("assignment labels are incomplete")
    state = bong_contract.validate_labels(bong_tracker._extract_labels(issue))
    states = ("ready-for-agent", "in-progress", "in-review") if accepting else ("ready-for-agent",)
    if state not in states and not (accepting and allow_closed and issue_status == "closed" and state == "none"):
        raise ValueError("assignment is held or not ready")
    def lookup_for(approved_content):
        refs = approved_content.get("dependencies", [])
        def lookup(number):
            explicit = f"#{number}"
            return explicit if explicit in refs else authority.lookup_local_ref(request["project"], request["parent"], str(number))
        return lookup
    lookup = lookup_for(content)
    if bong_tracker.compare_approved_intent(intent, issue, lookup, expected_state=state):
        raise ValueError("current tracker assignment differs from approval")
    blockers = sorted(bong_tracker._extract_blockers_from_issue(issue))
    parent_blockers = sorted(bong_tracker._extract_blockers_from_issue(parent))
    managed_predecessors = []
    for blocker in sorted(set(blockers + parent_blockers)):
        observation = tracker.read_issue(blocker)
        if (not isinstance(observation, dict) or observation.get("complete") is not True
                or not isinstance(observation.get("issue"), dict)
                or bong_tracker._issue_num(observation["issue"]) != blocker
                or bong_tracker._issue_state(observation["issue"]) != "closed"):
            raise ValueError("a tracker blocker is unresolved or incomplete")
        managed = authority.lookup_managed_ticket(request["project"], request["parent"], str(blocker))
        if managed is None:
            continue
        previous = observation["issue"]
        raw_labels = previous.get("labels")
        if (not managed.get("active") or not isinstance(managed.get("content"), dict)
                or not isinstance(raw_labels, list) or any(not (
                    isinstance(label, str) and label.strip() or isinstance(label, dict)
                    and isinstance(label.get("name"), str) and label["name"].strip()) for label in raw_labels)
                or not isinstance(previous.get("revision"), str) or not previous["revision"].strip()
                or bong_tracker._extract_parent_from_issue(previous) != int(request["parent"])):
            raise ValueError("managed predecessor approval, parent, labels or revision is incomplete")
        labels = sorted(bong_tracker._extract_labels(previous))
        if set(labels) & {"spec", "blocked", "needs-human", "needs-grilling", "needs-triage"}:
            raise ValueError("managed predecessor has an unresolved hold")
        previous_state = bong_contract.validate_labels(labels)
        if bong_tracker.compare_approved_intent(managed, previous, lookup_for(managed["content"]), expected_state=previous_state):
            raise ValueError("managed predecessor differs from its approved intent")
        fact = {"ticket": blocker, "local_ref": managed["local_ref"], "revision": previous["revision"],
                "state": "closed", "labels": labels, "approved_fingerprint": managed["fingerprint"],
                "spec_revision": managed["content"].get("spec_revision")}
        authority.require_managed_predecessor(request["project"], request["parent"], fact, revision)
        managed_predecessors.append(fact)
    observed = {"source": "tracker_adapter", "project": request["project"], "parent": request["parent"],
                "assignment": ticket, "spec_revision": revision, "approved_fingerprint": intent["fingerprint"],
                "state": state, "issue_state": issue_status, "parent_state": "open", "parent_holds": False,
                "blockers": blockers, "parent_blockers": parent_blockers,
                "dependency_refs": sorted(lookup(number) or f"#{number}" for number in blockers),
                "managed_predecessors": managed_predecessors}
    _wire(observed)
    return observed


def _fresh_decision(snapshot, current, digest, tracker_observation):
    # Copy the supplied facts so the caller or host cannot mutate the evidence
    # after the protected grant verifier has examined it.
    data = json.loads(_wire(snapshot).decode("utf-8"))
    data["observed_at"] = current["now"]
    data["host_report"] = json.loads(_wire(current).decode("utf-8"))
    data["host_request_digest"] = digest
    data["tracker_observation"] = json.loads(_wire(tracker_observation).decode("utf-8"))
    if (data.get("spec_revision") != tracker_observation["spec_revision"]
            or not isinstance(data.get("readiness"), dict)
            or data["readiness"].get("approval") != "approved"
            or data["readiness"].get("ready") is not True
            or data["readiness"].get("dependencies_resolved") is not True
            or data["readiness"].get("hold") is not False):
        raise ValueError("current approval, readiness and all independent holds are required")
    return data


def launch_worker(authority, adapter, witness, request, reservation, selected, snapshot, *, tracker, launch_grant_id, work_grant_id):
    """Submit once through an authenticated injected adapter; never launch on replay.

    ``adapter.observe`` returns a current host-interface snapshot; ``submit``
    accepts only the canonical bytes and enforced limits. ``lookup`` returns
    bounded JSON bytes. ``witness`` is a distinct, independently controlled
    observer whose proofs are checked again by Authority. The host embedding,
    not project data, provides and qualifies both objects.
    """
    if adapter is witness or getattr(adapter, "direction", None) != request.get("direction"):
        raise ValueError("independent witness and matching trusted adapter required")
    if request.get("transport") != "automatic":
        raise ValueError("supervised handoff cannot launch automatically")
    operation = _recovery_context(authority, request, reservation)
    if operation["state"] != "prepared":
        return reconcile_worker(authority, adapter, witness, request, reservation, selected, snapshot,
                                tracker=tracker, launch_grant_id=launch_grant_id, work_grant_id=work_grant_id)
    owner = _check_context(authority, request, reservation, snapshot)
    _check_report(request, selected, owner, automatic=True)
    current = _refresh(adapter, request)
    _check_report(request, current, owner, automatic=True)
    if evaluate_at_elevation(selected, current, direction=request["direction"]).decision != "Allow":
        raise ValueError("fresh host assessment failed")
    tracker_observation = _fresh_tracker(tracker, authority, request)
    payload = reservation["launch_payload"]
    digest = payload["host_request_digest"]
    _launch_request(authority, request, digest)
    project, parent, operation, generation = request["project"], request["parent"], reservation["operation_id"], request["owner_generation"]
    decision = _fresh_decision(snapshot, current, digest, tracker_observation)
    started = authority.begin_operation(project, parent, operation, "launch", payload, generation,
                                        grant_id=launch_grant_id, decision_snapshot=decision, work_grant_id=work_grant_id)
    if started["state"] != "new":
        return reconcile_worker(authority, adapter, witness, request, reservation, selected, snapshot,
                                tracker=tracker, launch_grant_id=launch_grant_id, work_grant_id=work_grant_id)
    # A failure after the durable pending receipt remains pending until a
    # witness proves the submission right is invalidated and no writer exists.
    try:
        final = _refresh(adapter, request)
        _check_report(request, final, owner, automatic=True)
        if evaluate_at_elevation(current, final, direction=request["direction"]).decision != "Allow":
            raise ValueError("host changed before submission")
        tracker_observation = _fresh_tracker(tracker, authority, request)
        decision = _fresh_decision(snapshot, final, digest, tracker_observation)
        authority.require_effect(project, parent, operation, "launch", payload, generation,
                                 grant_id=launch_grant_id, decision_snapshot=decision, work_grant_id=work_grant_id)
        encoded, submitted = _launch_request(authority, request, digest)
        limits = submitted["limits"]
        raw = adapter.submit(encoded, timeout_seconds=limits["timeout_seconds"], max_output_bytes=limits["max_output_bytes"])
        acknowledgement = _parse_reply(raw, limits["max_output_bytes"])
        if (set(acknowledgement) != {"status", "attempt_key", "handle"} or acknowledgement["status"] != "accepted"
                or acknowledgement["attempt_key"] != submitted["attempt_key"] or not _token(acknowledgement["handle"])):
            raise ValueError("invalid acknowledgement")
        handle = acknowledgement["handle"]
        if not authority.mark_launch_progress(project, parent, operation, generation, digest, "accepted", handle=handle):
            # A concurrent reconciliation may already have independently
            # verified the same run. Anything else remains ambiguous.
            recorded = _recovery_context(authority, submitted, reservation)
            proof = recorded.get("proof")
            if (not isinstance(proof, dict) or proof.get("handle") != handle
                    or not (recorded["state"] == "pending" and proof.get("stage") == "accepted"
                            or recorded["state"] == "completed" and recorded.get("outcome") == "completed")):
                raise ValueError("accepted handle conflicts with protected history")
    except Exception:
        # Timeout, malformed output, revocation and unknown submission have the
        # same conservative outcome. Recovery performs lookup only.
        return {"state": "hold", "reason": "submission unconfirmed; reconcile the original attempt"}
    return reconcile_worker(authority, adapter, witness, submitted, reservation, selected, snapshot,
                            tracker=tracker, launch_grant_id=launch_grant_id, work_grant_id=work_grant_id,
                            expected_handle=acknowledgement["handle"])


def _parse_reply(raw, maximum):
    if not isinstance(raw, bytes) or len(raw) > maximum:
        raise ValueError("structured output missing or too large")
    def reject_constant(_value):
        raise ValueError("non-JSON number")
    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("non-finite number")
        return number
    try:
        reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_keys,
                           parse_constant=reject_constant, parse_float=finite_float)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("malformed structured output") from exc
    if not isinstance(reply, dict):
        raise ValueError("structured output must be an object")
    return reply


def _recovery_context(authority, request, reservation):
    """Check the original binding without renewing access or assuming a live writer stopped."""
    if not isinstance(authority, Authority) or authority.project_id != request.get("project"):
        raise ValueError("protected project authority required")
    digest = host_request_digest(request)
    payload = reservation.get("launch_payload") if isinstance(reservation, dict) else None
    if (not isinstance(payload, dict) or reservation.get("operation_id") != "launch:" + request["attempt_key"]
            or payload.get("host_request_digest") != digest or payload.get("assignment") != request["assignment"]
            or payload.get("attempt_key") != request["attempt_key"] or payload.get("checkout") != request["checkout"]
            or payload.get("base") != request["base"] or payload.get("phase") != "test"
            or payload.get("actor") != request["recipient"] or payload.get("actions") != request["actions"]):
        raise ValueError("recovery request differs from original launch")
    operation = authority.load_operation(request["project"], request["parent"], reservation["operation_id"], request["owner_generation"])
    if (not isinstance(operation, dict) or operation.get("kind") != "launch"
            or operation.get("payload") != payload or operation.get("generation") != request["owner_generation"]):
        raise ValueError("protected launch record differs")
    return operation


def _observation(witness, request, handle, *, phase="test"):
    observation = witness.observe_attempt(_scope(request, phase=phase), handle)
    if not isinstance(observation, dict):
        raise ValueError("independent attempt observation missing")
    _wire(observation)
    binding = {**_scope(request, phase=phase), "account": request["account"], "effective_identity": request["effective_identity"],
               "handle": handle}
    observed_binding = observation.get("binding")
    if (observation.get("source") != "independent" or not isinstance(observed_binding, dict)
            or type(observed_binding.get("owner_generation")) is not int or observed_binding != binding):
        raise ValueError("independent attempt binding is incomplete")
    return observation


def _result_payload(request, handle, result, observation, *, phase_request=None, writer_phase="test"):
    keys = {"version", "attempt_key", "owner_generation", "recipient", "handle", "effective_identity", "checkout", "phase",
            "base", "revision", "changed_paths", "check_refs"}
    if not isinstance(result, dict) or set(result) != keys:
        raise ValueError("worker result is incomplete")
    expected = {"version": 1, "attempt_key": request["attempt_key"], "owner_generation": request["owner_generation"],
                "recipient": request["recipient"], "handle": handle, "effective_identity": request["effective_identity"],
                "checkout": request["checkout"], "base": request["base"], "phase": writer_phase}
    revision = result.get("revision")
    if (type(result.get("version")) is not int or type(result.get("owner_generation")) is not int
            or any(result.get(key) != value for key, value in expected.items()) or not isinstance(revision, str)
            or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision) is None):
        raise ValueError("worker result identity, generation or revision differs")
    authorized_files = set(request["files"]) | set((phase_request or request)["files"])
    if (not _unique_tokens(result.get("changed_paths")) or not set(result["changed_paths"]).issubset(authorized_files)
            or not _unique_tokens(result.get("check_refs")) or not set(result["check_refs"]).issubset(request["brief"]["check_refs"])):
        raise ValueError("worker result exceeds approved scope")
    workspace = {key: result[key] for key in ("revision", "changed_paths", "check_refs")}
    if observation.get("workspace") != workspace:
        raise ValueError("worker result differs from independently observed repository")
    ordinal = observation.get("ordinal")
    evidence = observation.get("result_proof")
    if type(ordinal) is not int or ordinal < 1 or not isinstance(evidence, dict) or not evidence:
        raise ValueError("independent result evidence is required")
    return {"kind": "host_result", "ordinal": ordinal, "attempt": request["attempt_key"],
            "generation": request["owner_generation"], "recipient": request["recipient"], "handle": handle,
            "request_digest": host_request_digest(request), "result": result, "proof": evidence}


def _record_result(authority, request, event, decision, work_grant_id, writer_phase):
    return authority.record_event(request["project"], request["assignment"], request["attempt_key"],
                                  "host-result:" + request["attempt_key"], event, request["owner_generation"],
                                  decision_snapshot=decision, work_grant_id=work_grant_id, writer_phase=writer_phase)


def _phase_request(request, snapshot, phase):
    actions = {"test": "edit_test", "implementation": "implement", "refactor": "refactor"}
    if phase not in actions or not isinstance(snapshot, dict) or not isinstance(snapshot.get("request"), dict):
        raise ValueError("supported current writer phase and decision are required")
    current = snapshot["request"]
    fixed = {"actor": request["recipient"], "project": request["project"], "revision": request["base"],
             "checkout": request["checkout"], "policy_revision": request["policy_revision"]}
    if any(current.get(key) != value for key, value in fixed.items()):
        raise ValueError("writer phase changes protected actor or checkout")
    tools = _INITIAL_TOOLS if phase == "test" else _PHASE_TOOLS
    if (not _unique_tokens(current.get("files")) or not current["files"]
            or not _unique_tokens(current.get("tools")) or not set(current["tools"]).issubset(tools)):
        raise ValueError("writer phase scope is invalid")
    return {**request, "actions": [actions[phase]], "files": current["files"], "tools": current["tools"]}


def _check_result_context(authority, adapter, request, phase_request, reservation, selected, snapshot, event,
                          *, tracker, work_grant_id, writer_phase, automatic):
    owner = authority.owner_record()
    authority.require_owner(request["owner_generation"])
    if owner["generation"] != request["owner_generation"] or owner["paused"]:
        raise ValueError("owner changed before result acceptance")
    current = _refresh(adapter, phase_request, phase=writer_phase)
    _check_report(phase_request, current, owner, automatic=automatic, phase=writer_phase)
    if (not automatic and current["qualification"].get("status") != "supervised"
            or evaluate_at_elevation(selected, current, automatic=automatic, direction=request["direction"]).decision != "Allow"):
        raise ValueError("host changed before result acceptance")
    policy = authority.load_policy(request["project"])
    if (not isinstance(policy, dict) or policy.get("revision") != request["policy_revision"]
            or policy.get("rules_fingerprint") != request["rules_fingerprint"]):
        raise ValueError("current protected policy required")
    event_id = "host-result:" + request["attempt_key"]
    event_key = {"project": request["project"], "assignment": request["assignment"],
                 "attempt": request["attempt_key"], "event_id": event_id}
    existing = authority.load_event(request["project"], request["parent"], request["assignment"], request["attempt_key"], event_id)
    recorded = [] if existing is None else [{**event_key, "payload_fingerprint": hashlib.sha256(_wire(existing["payload"])).hexdigest()}]
    tracker_observation = _fresh_tracker(tracker, authority, request, accepting=True)
    decision = _fresh_decision(snapshot, current, host_request_digest(request), tracker_observation)
    decision["condition_id"] = request["brief"]["condition_id"]
    decision["event"] = {**event_key, "payload_fingerprint": hashlib.sha256(_wire(event)).hexdigest(), "recorded": recorded}
    authority.require_phase(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                            request["owner_generation"], decision, work_grant_id, writer_phase=writer_phase)
    return decision


def reconcile_worker(authority, adapter, witness, request, reservation, selected, snapshot, *, launch_grant_id,
                     tracker, work_grant_id, writer_phase="test", expected_handle=None):
    """Look up the original attempt; a missing response never authorizes another submit."""
    del launch_grant_id  # Readback and containment do not renew a launch grant.
    if adapter is witness or getattr(adapter, "direction", None) != request.get("direction"):
        raise ValueError("independent witness and matching trusted adapter required")
    operation = _recovery_context(authority, request, reservation)
    if operation["state"] == "prepared":
        return {"state": "hold", "reason": "launch was not submitted; reconcile the prepared reservation"}
    try:
        proof = operation.get("proof")
        pinned = None
        if operation["state"] == "pending" and proof is not None:
            if not isinstance(proof, dict) or proof.get("stage") != "accepted" or not _token(proof.get("handle")):
                raise ValueError("automatic launch progress is unresolved")
            pinned = proof["handle"]
        elif operation["state"] == "completed" and operation.get("outcome") == "completed":
            if not isinstance(proof, dict) or not _token(proof.get("handle")):
                raise ValueError("completed launch has no verified handle")
            pinned = proof["handle"]
        if expected_handle is not None and (not _token(expected_handle) or pinned is not None and pinned != expected_handle):
            raise ValueError("accepted handle conflicts with protected history")
        expected_handle = pinned or expected_handle
        encoded = _validated_request(request)
        if hashlib.sha256(encoded).hexdigest() != operation["payload"].get("host_request_digest"):
            raise ValueError("lookup request changed since reservation")
        request = json.loads(encoded)
        phase_request = _phase_request(request, snapshot, writer_phase)
        raw = adapter.lookup(request["attempt_key"], timeout_seconds=min(request["limits"]["timeout_seconds"], _LOOKUP_TIMEOUT_SECONDS),
                             max_output_bytes=request["limits"]["max_output_bytes"])
        reply = _parse_reply(raw, request["limits"]["max_output_bytes"])
        if reply.get("attempt_key") != request["attempt_key"] or reply.get("status") not in ("running", "stopped", "not_found", "unknown"):
            raise ValueError("lookup does not identify the original attempt")
        if reply["status"] in ("not_found", "unknown"):
            if set(reply) != {"status", "attempt_key"}:
                raise ValueError("invalid empty lookup")
            if reply["status"] == "unknown":
                return {"state": "hold", "reason": "attempt lookup is inconclusive"}
            if expected_handle is not None:
                return {"state": "hold", "reason": "lookup conflicts with the accepted acknowledgement"}
            observed = _observation(witness, phase_request, None, phase=writer_phase)
            if (observed.get("state") != "confirmed_absent" or observed.get("submission_invalidated") is not True
                    or not isinstance(observed.get("launch_proof"), dict) or not isinstance(observed.get("settlement_proof"), dict)
                    or operation["state"] == "completed" and operation.get("outcome") != "confirmed_absent"):
                return {"state": "hold", "reason": "absence or submission prevention is unproved"}
            if operation["state"] != "completed":
                authority.finish_operation(request["project"], request["parent"], reservation["operation_id"],
                                           "confirmed_absent", request["owner_generation"], proof=observed["launch_proof"])
            authority.settle(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                             request["owner_generation"], proof=observed["settlement_proof"])
            return {"state": "confirmed_absent", "attempt_key": request["attempt_key"]}
        required = {"status", "attempt_key", "handle"} | ({"result"} if reply["status"] == "stopped" else set())
        handle = reply.get("handle")
        if set(reply) != required or not _token(handle) or expected_handle is not None and handle != expected_handle:
            raise ValueError("lookup handle or output is inconsistent")
        observed = _observation(witness, phase_request, handle, phase=writer_phase)
        launch_proof = observed.get("launch_proof")
        if observed.get("state") != reply["status"] or not isinstance(launch_proof, dict) or launch_proof.get("handle") != handle:
            raise ValueError("host run is not independently observed")
        if operation["state"] == "completed" and operation.get("outcome") != "completed":
            raise ValueError("run conflicts with prior absence proof")
        if operation["state"] != "completed":
            authority.finish_operation(request["project"], request["parent"], reservation["operation_id"],
                                       "completed", request["owner_generation"], proof=launch_proof)
        if reply["status"] == "running":
            return {"state": "running", "attempt_key": request["attempt_key"], "handle": handle}
        proof = observed.get("settlement_proof")
        if not isinstance(proof, dict) or not proof:
            raise ValueError("writer stop is not independently witnessed")
        try:
            event = _result_payload(request, handle, reply["result"], observed, phase_request=phase_request,
                                    writer_phase=writer_phase)
            existing = authority.load_event(request["project"], request["parent"], request["assignment"],
                                            request["attempt_key"], "host-result:" + request["attempt_key"])
            if existing is not None:
                if existing.get("generation") != request["owner_generation"] or existing.get("payload") != event:
                    raise ValueError("worker return conflicts with recorded evidence")
                return {"state": "already_recorded", "attempt_key": request["attempt_key"], "handle": handle}
        except (TypeError, ValueError, KeyError):
            event = None
        # Containment/settlement remains possible after permissions change. It
        # does not accept the worker's result or release its file claim.
        try:
            if event is None:
                raise ValueError("worker result is malformed or conflicts with evidence")
            decision = _check_result_context(authority, adapter, request, phase_request, reservation, selected, snapshot,
                                             event, tracker=tracker, work_grant_id=work_grant_id, writer_phase=writer_phase, automatic=True)
            accept = True
        except Exception:
            accept = False
        authority.settle(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                         request["owner_generation"], proof=proof)
        if not accept:
            return {"state": "hold", "reason": "writer stopped; result or current authority requires reconciliation"}
        recorded = _record_result(authority, request, event, decision, work_grant_id, writer_phase)
        return {"state": "result_recorded" if recorded["state"] == "recorded" else "already_recorded",
                "attempt_key": request["attempt_key"], "handle": handle}
    except Exception:
        return {"state": "hold", "reason": "lookup, independent evidence or settlement is unresolved"}


def _handoff_record(authority, request, reservation):
    record = authority.get_reservation(request["project"], request["parent"], request["assignment"], request["attempt_key"])
    if not isinstance(record, dict):
        raise ValueError("reservation missing")
    return {"version": 1, "transfer_id": reservation["operation_id"], "project": request["project"],
            "parent": request["parent"], "scope_revision": fingerprint({"id": request["brief"]["condition_id"],
                                                                             "text": request["brief"]["condition_text"]}),
            "scope_fingerprint": record["fingerprint"], "assignment": request["assignment"],
            "attempt": request["attempt_key"], "owner_generation": request["owner_generation"],
            "recipient": request["recipient"], "checkout": request["checkout"], "base": request["base"],
            "permission_limits": {key: request[key] for key in ("actions", "files", "tools", "limits")},
            "expected_return": "independent result and stopped-writer evidence",
            "claim_location": str(authority.authority_path), "request_digest": host_request_digest(request)}


def _matches_handoff_record(record, expected):
    return (isinstance(record, dict) and type(record.get("version")) is int
            and type(record.get("owner_generation")) is int and record == expected)


def prepare_supervised_handoff(authority, observer, request, reservation, selected, snapshot, *, tracker, launch_grant_id, work_grant_id):
    """Issue one named worker handoff while the original coordinator remains owner."""
    if request.get("transport") != "supervised":
        raise ValueError("supervised handoff request required")
    original = _recovery_context(authority, request, reservation)
    if original["state"] != "prepared":
        return {"state": "hold", "reason": "handoff already issued; reconcile the existing claim"}
    owner = _check_context(authority, request, reservation, snapshot)
    _check_report(request, selected, owner, automatic=False)
    if selected["qualification"].get("status") != "supervised":
        raise ValueError("a supervised qualification is required")
    current = _refresh(observer, request)
    _check_report(request, current, owner, automatic=False)
    if (current["qualification"].get("status") != "supervised"
            or evaluate_at_elevation(selected, current, automatic=False, direction=request["direction"]).decision != "Allow"):
        raise ValueError("supervised handoff is unavailable")
    payload, operation = reservation["launch_payload"], reservation["operation_id"]
    digest = payload["host_request_digest"]
    tracker_observation = _fresh_tracker(tracker, authority, request)
    _launch_request(authority, request, digest)
    decision = _fresh_decision(snapshot, current, digest, tracker_observation)
    started = authority.begin_operation(request["project"], request["parent"], operation, "launch", payload,
                                        request["owner_generation"], grant_id=launch_grant_id,
                                        decision_snapshot=decision, work_grant_id=work_grant_id)
    if started["state"] != "new":
        return {"state": "hold", "reason": "handoff already issued; reconcile the existing claim"}
    final = _refresh(observer, request)
    _check_report(request, final, owner, automatic=False)
    if (final["qualification"].get("status") != "supervised"
            or evaluate_at_elevation(current, final, automatic=False, direction=request["direction"]).decision != "Allow"):
        raise ValueError("supervised handoff changed before issuance")
    tracker_observation = _fresh_tracker(tracker, authority, request)
    authority.require_effect(request["project"], request["parent"], operation, "launch", payload,
                             request["owner_generation"], grant_id=launch_grant_id,
                             decision_snapshot=_fresh_decision(snapshot, final, digest, tracker_observation), work_grant_id=work_grant_id)
    _, frozen = _launch_request(authority, request, digest)
    record = _handoff_record(authority, frozen, reservation)
    _launch_request(authority, request, digest)
    if not authority.mark_launch_progress(frozen["project"], frozen["parent"], operation,
                                          frozen["owner_generation"], digest, "issued"):
        return {"state": "hold", "reason": "handoff issuance is unresolved"}
    return {"state": "prepared", "record": record}


def _finish_recorded_handoff_claim(authority, request, reservation, record):
    claim = authority.load_event(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                                 "handoff-claim:" + request["attempt_key"])
    if claim is None:
        return False
    event = claim.get("payload")
    expected = {"kind": "handoff_claim", "ordinal": 1, "transfer_id": record["transfer_id"],
                "recipient": request["recipient"], "request_digest": record["request_digest"],
                "generation": request["owner_generation"]}
    if (claim.get("generation") != request["owner_generation"] or not isinstance(event, dict)
            or type(event.get("ordinal")) is not int or type(event.get("generation")) is not int
            or set(event) != set(expected) | {"proof"} or any(event.get(key) != value for key, value in expected.items())
            or not isinstance(event.get("proof"), dict) or not event["proof"]):
        raise ValueError("recorded handoff claim differs from its reservation")
    authority.finish_operation(request["project"], request["parent"], reservation["operation_id"], "completed",
                               request["owner_generation"], proof=event["proof"])
    return True


def acknowledge_handoff(authority, observer, request, reservation, record, selected, snapshot, *, tracker, launch_grant_id, work_grant_id):
    """Atomically record the recipient's independently witnessed one-use claim."""
    if request.get("transport") != "supervised":
        raise ValueError("supervised handoff request required")
    operation = _recovery_context(authority, request, reservation)
    if (not _matches_handoff_record(record, _handoff_record(authority, request, reservation))
            or operation["state"] not in ("pending", "completed")):
        raise ValueError("handoff record is stale or does not match its reservation")
    if operation["state"] == "completed":
        if operation.get("outcome") != "completed":
            raise ValueError("handoff was not acknowledged")
        return {"state": "already_consumed"}
    if _finish_recorded_handoff_claim(authority, request, reservation, record):
        return {"state": "already_consumed"}
    if operation.get("proof") != {"stage": "issued", "handle": None}:
        return {"state": "hold", "reason": "handoff claim is unresolved"}
    digest = reservation["launch_payload"]["host_request_digest"]
    _launch_request(authority, request, digest)
    owner = _check_context(authority, request, reservation, snapshot)
    current = _refresh(observer, request)
    _check_report(request, current, owner, automatic=False)
    if (current["qualification"].get("status") != "supervised"
            or evaluate_at_elevation(selected, current, automatic=False, direction=request["direction"]).decision != "Allow"):
        raise ValueError("supervised authority changed before claim")
    tracker_observation = _fresh_tracker(tracker, authority, request)
    authority.require_effect(request["project"], request["parent"], reservation["operation_id"], "launch",
                             reservation["launch_payload"], request["owner_generation"], grant_id=launch_grant_id,
                             decision_snapshot=_fresh_decision(snapshot, current, digest, tracker_observation),
                             work_grant_id=work_grant_id)
    _, frozen = _launch_request(authority, request, digest)
    expected_record = _handoff_record(authority, frozen, reservation)
    checked_record = json.loads(_wire(record).decode("utf-8"))
    if not _matches_handoff_record(checked_record, expected_record):
        raise ValueError("handoff record changed before claim")
    _launch_request(authority, request, digest)
    if not authority.mark_launch_progress(frozen["project"], frozen["parent"], reservation["operation_id"],
                                          frozen["owner_generation"], digest, "claiming"):
        if _finish_recorded_handoff_claim(authority, frozen, reservation, expected_record):
            return {"state": "already_consumed"}
        return {"state": "hold", "reason": "handoff claim is unresolved"}
    try:
        acknowledgement = observer.acknowledge(json.loads(_wire(checked_record).decode("utf-8")))
    except Exception:
        return {"state": "hold", "reason": "handoff acknowledgement is unconfirmed"}
    if (not isinstance(acknowledgement, dict) or acknowledgement.get("source") != "independent"
            or acknowledgement.get("recipient") != frozen["recipient"] or acknowledgement.get("transfer_id") != expected_record["transfer_id"]
            or not isinstance(acknowledgement.get("proof"), dict) or not acknowledgement["proof"]):
        return {"state": "hold", "reason": "recipient claim is unverified"}
    event = {"kind": "handoff_claim", "ordinal": 1, "transfer_id": expected_record["transfer_id"],
             "recipient": frozen["recipient"], "request_digest": expected_record["request_digest"],
             "generation": frozen["owner_generation"], "proof": acknowledgement["proof"]}
    receipt = authority.record_event(frozen["project"], frozen["assignment"], frozen["attempt_key"],
                                     "handoff-claim:" + frozen["attempt_key"], event, frozen["owner_generation"])
    if operation["state"] != "completed":
        authority.finish_operation(frozen["project"], frozen["parent"], reservation["operation_id"], "completed",
                                   frozen["owner_generation"], proof=acknowledgement["proof"])
    return {"state": "claimed" if receipt["state"] == "recorded" else "already_consumed"}


def finish_handoff(authority, observer, request, reservation, record, selected, snapshot, result, handle, *,
                   tracker, work_grant_id, writer_phase="test"):
    """Settle and record a supervised return only from independent observations."""
    if request.get("transport") != "supervised":
        raise ValueError("supervised handoff request required")
    operation = _recovery_context(authority, request, reservation)
    if (not _matches_handoff_record(record, _handoff_record(authority, request, reservation)) or operation["state"] != "completed"
            or operation.get("outcome") != "completed"):
        raise ValueError("acknowledged handoff required")
    claim = authority.load_event(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                                 "handoff-claim:" + request["attempt_key"])
    if not isinstance(claim, dict) or claim.get("generation") != request["owner_generation"]:
        raise ValueError("current one-use claim required")
    phase_request = _phase_request(request, snapshot, writer_phase)
    observed = _observation(observer, phase_request, handle, phase=writer_phase)
    if observed.get("state") != "stopped" or not isinstance(observed.get("settlement_proof"), dict):
        raise ValueError("independent writer settlement required")
    try:
        event = _result_payload(request, handle, result, observed, phase_request=phase_request, writer_phase=writer_phase)
        decision = _check_result_context(authority, observer, request, phase_request, reservation, selected, snapshot,
                                          event, tracker=tracker, work_grant_id=work_grant_id, writer_phase=writer_phase, automatic=False)
        valid = True
    except Exception:
        valid = False
    authority.settle(request["project"], request["parent"], request["assignment"], request["attempt_key"],
                     request["owner_generation"], proof=observed["settlement_proof"])
    if not valid:
        return {"state": "hold", "reason": "writer stopped; result or current authority requires reconciliation"}
    receipt = _record_result(authority, request, event, decision, work_grant_id, writer_phase)
    return {"state": "result_recorded" if receipt["state"] == "recorded" else "already_recorded"}


def add_host_commands(subparsers):
    parser = subparsers.add_parser("host", help="assess supplied host observations (does not probe or grant)")
    parser.add_argument("operation", choices=("pairing", "assess", "elevation"))
    parser.add_argument("--snapshot", default="-", help="bounded JSON input file, or - for stdin")
    return parser


def _read_snapshot(path):
    if path == "-":
        content = sys.stdin.read(262145)
    else:
        with Path(path).open("r", encoding="utf-8") as stream:
            content = stream.read(262145)
    if len(content) > 262144:
        raise ValueError("snapshot exceeds input limit")
    return json.loads(content)


def handle_host(args, *, authority_factory=None):
    """Display an offline result; JSON input is never proof of live facts."""
    try:
        snapshot = _read_snapshot(args.snapshot)
        if args.operation == "pairing":
            result = decide("show_pairing", snapshot)
        elif args.operation == "assess":
            result = assess_worker(snapshot)
        else:
            result = evaluate_at_elevation(snapshot.get("selected"), snapshot.get("current"))
        return {"status": "eligible" if result.decision == "Allow" else "ask" if result.decision == "Ask" else "hold",
                "decision": result._asdict(), "evidence": "caller-supplied; live authenticity unverified"}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        return {"status": "hold", "reason": str(exc)}
