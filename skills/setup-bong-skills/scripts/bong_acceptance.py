"""Offline evaluation of supplied test-cycle and assembled-build observations.

The caller must separately establish the authority and independence of observers.
Evaluating supplied records does not attest that their events occurred.
"""

from __future__ import annotations

import json
import re
from typing import Any

from bong_authority import Authority
from bong_contract import fingerprint

_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_CONTEXT = ("project", "parent", "spec_revision", "scope_fingerprint", "head", "base", "destination",
            "policy_revision", "rules_fingerprint", "test_fingerprint", "implementer", "reviewer", "review_context",
            "component_heads")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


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


def tdd_problems(cycle: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if cycle.get("trust") not in {"enforced", "witnessed"}:
        problems.append("test-first observation is unverified")
    for key in ("condition", "spec_revision", "attempt", "baseline", "source_revision", "observer", "actor"):
        if not cycle.get(key):
            problems.append(f"missing {key}")
    for key in ("baseline", "source_revision"):
        if not isinstance(cycle.get(key), str) or not _SHA.fullmatch(cycle[key]):
            problems.append(f"invalid {key}")
    red_raw, green_raw, implementation_raw = cycle.get("red"), cycle.get("green"), cycle.get("implementation")
    red: dict[str, Any] = red_raw if isinstance(red_raw, dict) else {}
    green: dict[str, Any] = green_raw if isinstance(green_raw, dict) else {}
    implementation: dict[str, Any] = implementation_raw if isinstance(implementation_raw, dict) else {}
    if (red.get("outcome") != "fail" or not isinstance(red.get("executed"), int)
            or isinstance(red.get("executed"), bool) or red["executed"] < 1 or not red.get("reason")
            or red.get("reason_kind") != "behavior" or not red.get("expected") or not red.get("actual")
            or red.get("expected") == red.get("actual") or red.get("source_revision") != cycle.get("baseline")):
        problems.append("missing observed behavioral Red")
    if (green.get("outcome") != "pass" or not isinstance(green.get("executed"), int)
            or isinstance(green.get("executed"), bool) or green["executed"] < 1
            or green.get("source_revision") != cycle.get("source_revision")):
        problems.append("missing observed Green")
    if not (isinstance(red.get("sequence"), int) and not isinstance(red.get("sequence"), bool)
            and isinstance(implementation.get("sequence"), int) and not isinstance(implementation.get("sequence"), bool)
            and isinstance(green.get("sequence"), int) and not isinstance(green.get("sequence"), bool)
            and 0 < red["sequence"] < implementation["sequence"] < green["sequence"]
            and implementation.get("source_revision") == cycle.get("source_revision")):
        problems.append("observed Red must precede implementation and Green")
    for key in ("case", "test_fingerprint", "fixture_fingerprint", "runner"):
        if not red.get(key) or red.get(key) != green.get(key):
            problems.append(f"test cycle {key} changed or is missing")
    return problems


def method_problems(cycle: dict[str, Any]) -> list[str]:
    """A check or inspection cycle: the same bindings and order as tdd, without a failing test."""
    problems = [f"missing {key}" for key in ("condition", "spec_revision", "attempt", "observer", "actor") if not cycle.get(key)]
    problems += [f"invalid {key}" for key in ("baseline", "source_revision")
                 if not isinstance(cycle.get(key), str) or not _SHA.fullmatch(cycle[key])]
    before, middle, after = (cycle.get(key) if isinstance(cycle.get(key), dict) else {}
                             for key in ("red", "implementation", "green"))
    sequences = [item.get("sequence") for item in (before, middle, after)]
    if (not all(type(value) is int for value in sequences) or not 0 < sequences[0] < sequences[1] < sequences[2]
            or before.get("source_revision") != cycle.get("baseline") or after.get("outcome") != "pass"
            or middle.get("source_revision") != cycle.get("source_revision")
            or after.get("source_revision") != cycle.get("source_revision")):
        problems.append("before, implementation and after must be ordered and bound to the candidate")
    return problems


def next_unresolved(cases: list[dict[str, Any]], required: list[str] | None = None,
                    head: str | None = None) -> str | None:
    valid = [case for case in cases if isinstance(case, dict)]
    if required is None:
        if len(valid) != len(cases):
            return "invalid case"
        return next((str(case.get("id", "")) for case in valid if case.get("status") != "passed"), None)
    for ident in required:
        matches = [case for case in valid if case.get("id") == ident]
        if (len(matches) != 1 or matches[0].get("status") != "passed" or (head and
                (matches[0].get("head") != head or not all(matches[0].get(k) for k in ("steps", "expected", "actual", "evidence"))
                 or matches[0].get("matches_expected") is not True or matches[0].get("expected") != matches[0].get("actual")))):
            return ident
    return None


def evaluate(record: dict[str, Any], current: dict[str, Any], conditions: list[str]) -> dict[str, Any]:
    """Check evidence shape and freshness; eligibility is not a publication grant."""
    problems: list[str] = []
    for key in _CONTEXT:
        if not current.get(key) or record.get(key) != current.get(key):
            problems.append(f"missing or stale {key}")
    for key in ("head", "base"):
        if not isinstance(current.get(key), str) or not _SHA.fullmatch(current[key]):
            problems.append(f"invalid full {key}")
    for key in ("scope_fingerprint", "rules_fingerprint", "test_fingerprint"):
        if not isinstance(current.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", current[key]):
            problems.append(f"invalid {key}")
    if record.get("independent") is not True or record.get("reviewer") == record.get("implementer"):
        problems.append("independent reviewer required")
    expected_heads = current.get("component_heads")
    if (not isinstance(expected_heads, list) or not expected_heads
            or any(not isinstance(head, str) or not _SHA.fullmatch(head) for head in expected_heads)
            or len(expected_heads) != len(set(expected_heads))):
        problems.append("reviewed component heads missing or invalid")
        expected_heads = []
    reviews = record.get("component_reviews")
    if not isinstance(reviews, list) or not reviews:
        problems.append("component reviews missing")
    else:
        for review in reviews:
            if (not isinstance(review, dict) or review.get("verdict") != "pass" or review.get("independent") is not True
                    or review.get("reviewer") == current.get("implementer") or not review.get("reviewer")
                    or not isinstance(review.get("head"), str) or not _SHA.fullmatch(review["head"])
                    or not review.get("evidence")):
                problems.append("component review is incomplete or not independent")
        reviewed_heads = [review.get("head") for review in reviews if isinstance(review, dict)
                          and isinstance(review.get("head"), str)]
        if len(reviewed_heads) != len(set(reviewed_heads)) or set(reviewed_heads) != set(expected_heads):
            problems.append("component reviews do not match the candidate's reviewed revisions")
    checks = record.get("checks")
    if not isinstance(checks, list) or not checks:
        problems.append("integrated checks missing")
    else:
        for check in checks:
            if (not isinstance(check, dict) or check.get("head") != current.get("head")
                    or type(check.get("exit")) is not int or check.get("exit") != 0
                    or not isinstance(check.get("executed"), int) or isinstance(check.get("executed"), bool)
                    or check["executed"] < 1 or type(check.get("skipped")) is not int
                    or check.get("skipped") != 0 or not check.get("evidence")
                    or any(key in check and (type(check[key]) is not int or check[key] != 0)
                           for key in ("failures", "errors", "failed"))
                    or ("test_count" in check and (type(check["test_count"]) is not int
                                                   or check["test_count"] != check["executed"]))
                    or any(key in check and check[key] not in ("pass", "passed", "ok", "success", "succeeded")
                           for key in ("status", "outcome"))):
                problems.append("integrated check failed, skipped, empty or stale")
    cases = record.get("cases")
    by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(cases, list):
        cases = []
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or case["id"] in by_id:
            problems.append("invalid or duplicate acceptance condition")
            continue
        by_id[case["id"]] = case
    if not conditions or len(conditions) != len(set(conditions)):
        problems.append("required conditions missing or duplicated")
    for ident in conditions:
        case = by_id.get(ident, {})
        if (case.get("status") != "passed" or case.get("head") != current.get("head")
                or case.get("matches_expected") is not True or case.get("expected") != case.get("actual")
                or not all(case.get(key) for key in ("steps", "expected", "actual", "evidence"))):
            problems.append(f"acceptance condition {ident} unresolved or stale")
    for ident, case in by_id.items():
        if ident not in conditions and case.get("status") != "passed":
            problems.append(f"additional acceptance condition {ident} unresolved")
    return {"eligible": not problems, "problems": problems,
            "next": next_unresolved(cases, conditions, current.get("head"))}


def _settled_attempt(authority: Authority, parent: str, ticket: str, attempt_key: str, *,
                     allow_released: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    project = authority.project_id
    approved = authority.load_intent(project, parent, ticket)
    attempt = authority.get_reservation(project, parent, ticket, attempt_key)
    if (not isinstance(approved, dict) or not isinstance(attempt, dict)
            or attempt.get("state") not in ({"settled", "released"} if allow_released else {"settled"})
            or attempt.get("phase") != "review"
            or attempt.get("fingerprint") != approved.get("fingerprint")):
        raise ValueError("current approved intent and settled review-phase attempt are required")
    return approved, attempt


def _trusted(verify_observation: Any, kind: str, value: dict[str, Any]) -> None:
    """The verifier is a host-controlled observer, never a project setting."""
    if not callable(verify_observation) or verify_observation(kind, value) is not True:
        raise ValueError(f"independent {kind} observation is unverified or stale")


def _check_tracker(authority: Authority, tracker: Any, parent: str, ticket: str, approved: dict[str, Any],
                   policy: dict[str, Any], verify_observation: Any, *, allow_closed: bool = False) -> None:
    """Refresh the same complete parent, assignment and blocker proof used at launch."""
    project = authority.project_id
    observed = _fresh_tracker(tracker, authority,
        {"project": project, "parent": parent, "assignment": ticket}, accepting=True, allow_closed=allow_closed)
    if (approved["content"].get("initial_state") in {"needs-human", "needs-grilling"}
            and observed.get("state") != "in-review"
            and not (allow_closed and observed.get("issue_state") == "closed" and observed.get("state") == "none")):
        raise ValueError("human decision is held or not resolved")
    _trusted(verify_observation, "tracker", observed)
    criteria = approved["content"].get("criteria", [])
    if not criteria:
        raise ValueError("approved conditions are missing")
    for item in criteria:
        condition = fingerprint(item)
        snapshot = {"condition_id": item["id"], "condition": {"approved": condition, "current": condition},
                    "spec_revision": approved["content"].get("spec_revision"),
                    "rules_fingerprint": policy.get("rules_fingerprint"),
                    "request": {"policy_revision": policy.get("revision")}, "tracker_observation": observed}
        authority.require_tracker_context(project, parent, ticket, authority.owner_generation(), approved["fingerprint"],
                                          snapshot, allow_closed=allow_closed)


def record_review(authority: Authority, parent: str, ticket: str, attempt_key: str, review: dict[str, Any], *,
                  tracker: Any, verify_observation: Any, event_id: str, ordinal: int) -> dict[str, Any]:
    """Record an independent exact-candidate review in the protected attempt history.

    The observer verifies identity, live tracker/hold facts, policy, and the
    actual captured review. The authority independently verifies each event.
    Characterization and exceptions stay held until their approval path exists.
    """
    if not isinstance(authority, Authority) or not isinstance(review, dict):
        raise ValueError("protected authority and review are required")
    project = authority.project_id
    generation = authority.owner_generation()
    authority.require_owner(generation)
    authority.require_no_pending_effects(project, generation)
    approved, attempt = _settled_attempt(authority, parent, ticket, attempt_key)
    policy = authority.load_policy(project)
    expected = {"project": project, "parent": parent, "assignment": ticket, "attempt": attempt_key,
                "scope_fingerprint": approved["fingerprint"], "baseline": attempt["base"]}
    if any(review.get(key) != value for key, value in expected.items()):
        raise ValueError("review is for another assignment, attempt or scope")
    if (not isinstance(policy, dict) or review.get("policy_revision") != policy.get("revision")
            or review.get("rules_fingerprint") != policy.get("rules_fingerprint")
            or review.get("spec_revision") != approved["content"].get("spec_revision")
            or review.get("verdict") != "pass" or review.get("independent") is not True
            or not all(isinstance(review.get(key), str) and review[key].strip() for key in
                       ("spec_revision", "reviewer", "implementer", "review_context", "evidence"))
            or review["reviewer"] == review["implementer"]
            or any(not isinstance(review.get(key), str) or not _SHA.fullmatch(review[key])
                   for key in ("head", "baseline", "integration_base"))):
        raise ValueError("review identity, revision, policy or evidence is incomplete")
    required = [item["id"] for item in approved["content"].get("criteria", [])]
    cycles = review.get("cycles")
    if (not required or len(required) != len(set(required)) or not isinstance(cycles, list)
            or len(cycles) != len(required)):
        raise ValueError("review must cover every approved condition")
    by_condition = {cycle.get("condition"): cycle for cycle in cycles if isinstance(cycle, dict)}
    if len(by_condition) != len(cycles) or set(by_condition) != set(required):
        raise ValueError("review conditions are missing or duplicated")
    tdd = approved["content"].get("method", "tdd") == "tdd"
    keeps = {item["id"] for item in approved["content"].get("criteria", []) if item.get("keeps")}
    for cycle in cycles:  # A keeps criterion was seen passing before the change, as a check records it.
        check = tdd_problems if tdd and cycle.get("condition") not in keeps else method_problems
        if (check(cycle) or cycle.get("attempt") != attempt_key
                or cycle.get("baseline") != attempt["base"] or cycle.get("source_revision") != review["head"]
                or cycle.get("actor") != review["implementer"]
                or cycle.get("spec_revision") != review["spec_revision"]):
            raise ValueError("review test cycle is incomplete or belongs to another candidate")
    _check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation)
    authority.require_delivery(project, parent, ticket, attempt_key, generation, review)
    _trusted(verify_observation, "review", review)
    payload = {"ordinal": ordinal, "kind": "independent-review", "record": review}
    result = authority.record_event(project, ticket, attempt_key, event_id, payload, generation)
    _settled_attempt(authority, parent, ticket, attempt_key)
    _check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation)
    authority.require_delivery(project, parent, ticket, attempt_key, generation, review)
    authority.require_no_pending_effects(project, generation)
    if authority.load_policy(project) != policy:
        raise ValueError("policy changed while the review was recorded")
    _trusted(verify_observation, "review", review)
    return {**result, "parent": parent, "ticket": ticket, "attempt": attempt_key, "review": review}
