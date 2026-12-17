"""Pure, offline decisions over a caller-supplied snapshot.

This module does not authenticate facts or enforce access. In particular,
route and observation statuses must come from a separately trusted observer.
Files and tools are compared as literal tokens; selector expansion and actual
filesystem enforcement belong to a later, independently controlled boundary.
All timestamps are timezone-aware ISO 8601 strings. No state is changed.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import NamedTuple

SCRIPT_VERSION = 10


class Decision(NamedTuple):
    decision: str
    reason: str
    next_step: str


_INCOMPLETE = Decision("Hold", "Incomplete input", "Identify the missing or invalid fact")
_EFFECTS = frozenset({"edit_test", "implement", "refactor", "request_review", "check_event"})
_SELECTION_STATUSES = frozenset({"satisfied", "unmet", "unconfirmed", "not_required"})
_APPROVALS = frozenset({"approved", "pending", "denied", "withdrawn", "invalidated", "unconfirmed"})
_OBSERVATIONS = frozenset({"intended_failure", "baseline_recorded", "environment_error", "wrong_failure", "skipped", "no_tests", "already_passing", "missing"})
_SEQUENCES = frozenset({"valid", "test_after_fix", "reordered", "changed_expectation", "unknown"})


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _one_of(value: object, choices: frozenset[str]) -> bool:
    return isinstance(value, str) and value in choices


def _strings(value: object) -> bool:
    return isinstance(value, (list, tuple)) and all(_text(item) for item in value)


def _bool_or_unknown(value: object) -> bool:
    return value is True or value is False or value is None


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        return result if result.tzinfo is not None and result.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _valid_role(data: object) -> bool:
    if not isinstance(data, Mapping):
        return False
    route, selection = data.get("route"), data.get("selection")
    if not isinstance(route, Mapping) or not isinstance(selection, Mapping):
        return False
    return (
        route.get("policy") in ("allowed", "denied", "unknown")
        and route.get("capability") in ("current", "missing", "stale", "revoked")
        and all(_one_of(selection.get(key), _SELECTION_STATUSES) for key in ("model", "effort", "inheritance"))
        and type(selection.get("different_required")) is bool
        and selection.get("difference") in ("different", "same", "unknown", "not_required")
    )


def _assess_role(data: Mapping) -> Decision:
    route, selection = data["route"], data["selection"]
    if route["policy"] != "allowed" or route["capability"] != "current":
        return Decision("Hold", "Route unavailable", "Report the unavailable operation")
    if any(selection[key] in ("unmet", "unconfirmed") for key in ("model", "effort", "inheritance")):
        return Decision("Hold", "Selection unmet", "Request a supported choice")
    if selection["different_required"] and selection["difference"] != "different":
        return Decision("Hold", "Difference unproved", "Obtain independent evidence or a new choice")
    return Decision("Allow", "Selection satisfied", "Display eligible route only")


def _valid_scope(scope: object, grant: bool = False) -> bool:
    if not isinstance(scope, Mapping):
        return False
    required = ("actor", "project", "revision", "checkout", "policy_revision")
    if not all(_text(scope.get(key)) for key in required):
        return False
    if not all(key in scope and _strings(scope[key]) for key in ("files", "tools")):
        return False
    if not grant:
        return True
    return (
        "actions" in scope and _strings(scope["actions"])
        and type(scope.get("revoked")) is bool
        and _timestamp(scope.get("starts_at")) is not None
        and _timestamp(scope.get("expires_at")) is not None
    )


def _valid_cycle(cycle: object, action: str) -> bool:
    if action == "edit_test" and cycle is None:
        return True
    if not isinstance(cycle, Mapping):
        return False
    if not _text(cycle.get("condition_fingerprint")) or type(cycle.get("implementation_present")) is not bool:
        return False
    if action == "edit_test":
        return True
    if not all(_text(cycle.get(key)) for key in ("attempt", "baseline", "candidate_revision")):
        return False
    if type(cycle.get("green")) is not bool:
        return False
    if "verified_revision" not in cycle or not (cycle["verified_revision"] is None or _text(cycle["verified_revision"])):
        return False
    if cycle.get("regressions") not in ("passed", "failed", "unknown") or "evidence" not in cycle:
        return False
    evidence = cycle["evidence"]
    if evidence is None:
        return True
    return (
        isinstance(evidence, Mapping)
        and all(_text(evidence.get(key)) for key in ("condition_fingerprint", "attempt", "baseline"))
        and _one_of(evidence.get("sequence"), _SEQUENCES)
        and _one_of(evidence.get("observation"), _OBSERVATIONS)
        and evidence.get("assurance") in ("enforced", "witnessed", "unverified", "none")
    )


def _valid_event(event: object) -> bool:
    if not isinstance(event, Mapping) or not isinstance(event.get("recorded"), (list, tuple)):
        return False
    fields = ("project", "assignment", "attempt", "event_id", "payload_fingerprint")
    return all(_text(event.get(key)) for key in fields) and all(
        isinstance(entry, Mapping) and all(_text(entry.get(key)) for key in fields)
        for entry in event["recorded"]
    )


def _valid_effect(action: str, data: Mapping) -> bool:
    condition = data.get("condition")
    readiness = data.get("readiness")
    owner = data.get("owner")
    if not isinstance(condition, Mapping) or not all(_text(condition.get(key)) for key in ("approved", "current")):
        return False
    if not isinstance(readiness, Mapping) or not _one_of(readiness.get("approval"), _APPROVALS):
        return False
    if not all(key in readiness and _bool_or_unknown(readiness[key]) for key in ("ready", "dependencies_resolved", "hold")):
        return False
    if not isinstance(owner, Mapping) or not all(type(owner.get(key)) is int and owner[key] >= 0 for key in ("expected", "supplied")):
        return False
    if _timestamp(data.get("observed_at")) is None or not _valid_scope(data.get("request")):
        return False
    if "grant" not in data or (data["grant"] is not None and not _valid_scope(data["grant"], grant=True)):
        return False
    if not _valid_role(data.get("role_assessment")):
        return False
    if action == "check_event":
        return _valid_event(data.get("event"))
    return "cycle" in data and _valid_cycle(data["cycle"], action)


def _grant_covers(action: str, request: Mapping, grant: Mapping) -> bool:
    if any(request[key] != grant[key] for key in ("actor", "project", "revision", "checkout", "policy_revision")):
        return False
    return action in grant["actions"] and set(request["files"]).issubset(grant["files"]) and set(request["tools"]).issubset(grant["tools"])


def _effect_decision(action: str, data: Mapping) -> Decision:
    condition, readiness, owner = data["condition"], data["readiness"], data["owner"]
    if condition["approved"] != condition["current"]:
        return Decision("Hold", "Specification changed", "Reopen affected work and dependents")
    if (readiness["approval"] != "approved" or readiness["ready"] is not True
            or readiness["dependencies_resolved"] is not True or readiness["hold"] is not False):
        return Decision("Hold", "Work not ready", "Resolve the specific blocker")
    if owner["expected"] != owner["supplied"]:
        return Decision("Hold", "Stale owner", "Reconcile ownership")
    grant, now = data["grant"], _timestamp(data["observed_at"])
    if not isinstance(grant, Mapping) or now is None:
        return Decision("Hold", "No current grant", "Obtain current permission")
    starts_at, expires_at = _timestamp(grant.get("starts_at")), _timestamp(grant.get("expires_at"))
    if starts_at is None or expires_at is None:
        return _INCOMPLETE
    if grant["revoked"] or starts_at > now:
        return Decision("Hold", "No current grant", "Obtain current permission")
    if expires_at <= now:
        return Decision("Hold", "Expired grant", "Renew permission")
    if not _grant_covers(action, data["request"], grant):
        return Decision("Hold", "Outside grant", "Request the scoped permission")
    if action == "check_event" and data["event"]["project"] != data["request"]["project"]:
        return Decision("Hold", "Outside grant", "Request the scoped permission")
    if _assess_role(data["role_assessment"]).decision != "Allow":
        return Decision("Hold", "Route unavailable", "Reassess the selected route")
    if action == "check_event":
        event = data["event"]
        keys = ("project", "assignment", "attempt", "event_id")
        matches = [entry for entry in event["recorded"] if all(entry[key] == event[key] for key in keys)]
        if any(entry["payload_fingerprint"] != event["payload_fingerprint"] for entry in matches):
            return Decision("Hold", "Event conflict", "Reconcile the event")
        if matches:
            return Decision("Already recorded", "Duplicate event", "Leave state unchanged")
        return Decision("Allow", "New event", "Validate the payload independently")
    cycle = data["cycle"]
    if action == "edit_test":
        if cycle is not None and cycle["condition_fingerprint"] == condition["current"] and cycle["implementation_present"]:
            return Decision("Hold", "Existing implementation", "Preserve the attempt and review the change")
        return Decision("Allow", "Test edit authorized", "Edit scoped test")
    evidence = cycle["evidence"]
    if cycle["condition_fingerprint"] != condition["current"] or (evidence is not None and any(
            evidence[key] != cycle[key] for key in ("condition_fingerprint", "attempt", "baseline"))):
        return Decision("Hold", "Stale evidence", "Begin a fresh affected cycle")
    if evidence is not None and evidence["sequence"] in ("test_after_fix", "reordered", "changed_expectation"):
        return Decision("Hold", "Sequence invalid", "Preserve work and restart a witnessed cycle")
    if evidence is not None and evidence["observation"] in ("environment_error", "wrong_failure", "skipped", "no_tests"):
        return Decision("Hold", "Invalid observation", "Correct the setup and rerun")
    if evidence is not None and evidence["observation"] == "already_passing":
        return Decision("Hold", "Behavior already present", "Inspect for characterization")
    # baseline_recorded stands for Red only where the approved method is not tdd; the Authority enforces that.
    if (evidence is None or evidence["sequence"] != "valid"
            or evidence["observation"] not in ("intended_failure", "baseline_recorded")
            or evidence["assurance"] not in ("enforced", "witnessed")):
        return Decision("Hold", "Red required", "Observe the intended failure")
    if action == "implement":
        if cycle["green"] is True:
            return Decision("Hold", "Cycle already green", "Refactor or request review")
        return Decision("Allow", "Implementation authorized", "Make the smallest scoped fix")
    if (cycle["green"] is not True or cycle["verified_revision"] != cycle["candidate_revision"]
            or cycle["regressions"] != "passed"):
        return Decision("Hold", "Current pass required", "Run the relevant checks and resolve failures")
    if action == "refactor":
        return Decision("Allow", "Refactoring eligible", "Refactor within scope and retest")
    return Decision("Allow", "Review eligible", "Seek independent review")


def decide(action: str, snapshot: Mapping) -> Decision:
    """Return one offline decision, reason and next step without mutating input.

    See tests/test_decisions.py for complete example snapshots. Explicit unknown
    states are meaningful; missing or malformed required facts fail closed.
    An Allow is advisory for this one step, not a grant or a live host claim.
    """
    if not isinstance(action, str) or not isinstance(snapshot, Mapping):
        return _INCOMPLETE
    if action == "show_pairing":
        choices = (snapshot.get("orchestrator"), snapshot.get("worker"))
        if any(choice is not None and not _text(choice) for choice in choices):
            return _INCOMPLETE
        missing = sum(choice is None for choice in choices)
        if missing == 2:
            return Decision("Ask", "Both roles missing", "Ask the two role questions")
        if missing == 1:
            return Decision("Ask", "One role missing", "Ask only for the other role")
        return Decision("Allow", "Pairing complete", "Display choices without changing the root")
    if action == "assess_worker":
        return _assess_role(snapshot) if _valid_role(snapshot) else _INCOMPLETE
    if action not in _EFFECTS or not _valid_effect(action, snapshot):
        return _INCOMPLETE
    return _effect_decision(action, snapshot)
