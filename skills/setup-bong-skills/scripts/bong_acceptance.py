"""Offline evaluation of supplied test-cycle and assembled-build observations.

The caller must separately establish the authority and independence of observers.
Evaluating supplied records does not attest that their events occurred.
"""

from __future__ import annotations

import re
from typing import Any

import bong_hosts
from bong_authority import Authority, intent_set_fingerprint
from bong_contract import fingerprint

SCRIPT_VERSION = 10
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_CONTEXT = ("project", "parent", "spec_revision", "scope_fingerprint", "head", "base", "destination",
            "policy_revision", "rules_fingerprint", "test_fingerprint", "implementer", "reviewer", "review_context",
            "component_heads")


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


def record_case(history: list[dict[str, Any]], observation: dict[str, Any]) -> list[dict[str, Any]]:
    """Append an observation without changing prior failures or silently rewriting the expectation."""
    if (not isinstance(history, list) or not isinstance(observation, dict)
            or not all(isinstance(observation.get(key), str) and observation[key].strip()
                       for key in ("id", "event_id", "head", "status", "steps", "expected", "actual", "evidence"))
            or observation["status"] not in {"passed", "failed", "blocked", "awaiting-human", "deferred"}
            or not _SHA.fullmatch(observation["head"])):
        raise ValueError("incomplete acceptance observation")
    if any(not isinstance(item, dict) or item.get("event_id") == observation["event_id"] for item in history):
        raise ValueError("invalid or duplicate acceptance event")
    previous = next((item for item in reversed(history) if item.get("id") == observation["id"]), None)
    if previous is not None:
        if previous.get("expected") != observation["expected"]:
            raise ValueError("changed expectation requires a new approved condition")
        if previous.get("status") == "failed" and (observation.get("repair_of") != previous.get("event_id")
                                                    or not observation.get("repair_evidence")):
            raise ValueError("repair must link the failed observation and its evidence")
    if observation["status"] == "passed" and (observation.get("matches_expected") is not True
                                               or observation["expected"] != observation["actual"]):
        raise ValueError("passing observation contradicts the expected outcome")
    if observation["status"] == "deferred" and not all(observation.get(key) for key in ("owner", "reason", "follow_up")):
        raise ValueError("deferral requires owner, reason and follow-up")
    return [*history, dict(observation)]


def current_cases(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select each condition's latest observation while preserving first-seen order."""
    latest: dict[str, dict[str, Any]] = {}
    for item in history:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ValueError("invalid acceptance history")
        latest[item["id"]] = item
    return list(latest.values())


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
    observed = bong_hosts._fresh_tracker(tracker, authority,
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


def _human_observation(authority: Authority, parent: str, ticket: str, operation_id: str,
                       approved: dict[str, Any]) -> dict[str, Any]:
    """Load an exact completed human decision for its approved human-only intent."""
    project = authority.project_id
    operation = authority.load_operation(project, parent, operation_id)
    observation = operation.get("payload") if isinstance(operation, dict) else None
    if (approved["content"].get("initial_state") not in {"needs-human", "needs-grilling"}
            or not isinstance(observation, dict) or operation.get("kind") != "human-observation"
            or operation.get("state") != "completed" or operation.get("outcome") != "completed"
            or operation.get("proof") != {"kind": "human-observation", "observation": observation}
            or observation.get("project") != project or observation.get("parent") != parent
            or observation.get("ticket") != ticket or observation.get("scope_fingerprint") != approved["fingerprint"]
            or observation.get("spec_revision") != approved["content"].get("spec_revision")
            or not all(isinstance(observation.get(key), str) and observation[key].strip()
                       for key in ("owner", "actor", "screen", "revision", "evidence"))
            or observation.get("owner") != observation.get("actor")):
        raise ValueError("protected human decision is missing or stale")
    conditions = [item["id"] for item in approved["content"].get("criteria", [])]
    cases = observation.get("cases")
    if (not conditions or len(conditions) != len(set(conditions)) or not isinstance(cases, list)
            or len(cases) != len(conditions) or any(not isinstance(case, dict) for case in cases)
            or {case.get("id") for case in cases} != set(conditions)
            or any(case.get("status") != "passed" or not all(case.get(key) for key in ("expected", "actual", "evidence"))
                   or case.get("expected") != case.get("actual") for case in cases)):
        raise ValueError("protected human conditions are unresolved or contradictory")
    return observation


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
    for cycle in cycles:
        if (tdd_problems(cycle) or cycle.get("attempt") != attempt_key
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


def record_human_observation(authority: Authority, parent: str, ticket: str, observation: dict[str, Any], *,
                             operation_id: str, grant_id: str, tracker: Any, verify_observation: Any) -> dict[str, Any]:
    """Record a named human decision under its own grant, without a writer reservation."""
    if not isinstance(authority, Authority) or not isinstance(observation, dict):
        raise ValueError("protected authority and human observation are required")
    project, generation = authority.project_id, authority.owner_generation()
    authority.require_owner(generation)
    authority.require_no_pending_effects(project, generation, except_operation=(parent, operation_id))
    approved = authority.load_intent(project, parent, ticket)
    if (not isinstance(approved, dict) or approved["content"].get("initial_state") not in {"needs-human", "needs-grilling"}
            or observation.get("project") != project or observation.get("parent") != parent
            or observation.get("ticket") != ticket or observation.get("scope_fingerprint") != approved["fingerprint"]
            or observation.get("spec_revision") != approved["content"].get("spec_revision")
            or not all(isinstance(observation.get(key), str) and observation[key].strip() for key in
                       ("owner", "actor", "screen", "revision", "evidence"))
            or observation.get("owner") != observation.get("actor")):
        raise ValueError("human owner, approved scope or decision revision is invalid")
    conditions = [item["id"] for item in approved["content"].get("criteria", [])]
    cases = observation.get("cases")
    if (not conditions or len(conditions) != len(set(conditions)) or not isinstance(cases, list)
            or len(cases) != len(conditions)):
        raise ValueError("human decision must cover each approved condition")
    by_id = {case.get("id"): case for case in cases if isinstance(case, dict)}
    if len(by_id) != len(cases) or set(by_id) != set(conditions):
        raise ValueError("human condition observations are missing or duplicated")
    for case in cases:
        if (case.get("status") != "passed" or not all(case.get(key) for key in ("expected", "actual", "evidence"))
                or case.get("expected") != case.get("actual")):
            raise ValueError("human condition is unresolved or contradictory")
    policy = authority.load_policy(project)
    if not isinstance(policy, dict):
        raise ValueError("current protected policy is required")
    _check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation)
    _trusted(verify_observation, "human", observation)
    kind = "human-observation"
    operation = authority.begin_operation(project, parent, operation_id, kind, observation, generation, grant_id=grant_id)
    state = operation["state"]
    if state not in {"new", "pending", "completed"}:
        raise ValueError("human observation requires reconciliation")
    if state != "completed":
        authority.require_effect(project, parent, operation_id, kind, observation, generation, grant_id=grant_id)
    if authority.load_intent(project, parent, ticket) != approved:
        raise ValueError("approved human decision changed")
    _check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation)
    _trusted(verify_observation, "human", observation)
    proof = {"kind": kind, "observation": observation}
    authority.finish_operation(project, parent, operation_id, "completed", generation, proof=proof)
    if authority.load_intent(project, parent, ticket) != approved or authority.load_policy(project) != policy:
        raise ValueError("human decision scope or policy changed while recorded")
    _check_tracker(authority, tracker, parent, ticket, approved, policy, verify_observation)
    _trusted(verify_observation, "human", observation)
    return {"state": "recorded", "parent": parent, "ticket": ticket, "operation_id": operation_id}


def record_build_acceptance(authority: Authority, parent: str, bindings: list[dict[str, str]],
                            record: dict[str, Any], current: dict[str, Any], *, verify_observation: Any,
                            tracker: Any, event_id: str, ordinal: int) -> dict[str, Any]:
    """Accept the exact integrated build using all current protected assignments.

    An implementation binding contains ticket, attempt and review_event. A
    human-only binding contains ticket and human_operation. The event is kept
    against the first implementation binding and preserves the complete set.
    """
    if (not isinstance(authority, Authority) or not isinstance(bindings, list) or not bindings
            or not isinstance(record, dict) or not isinstance(current, dict)):
        raise ValueError("protected authority, complete bindings and build evidence are required")
    project = authority.project_id
    generation = authority.owner_generation()
    authority.require_owner(generation)
    authority.require_no_pending_effects(project, generation)
    manifest = authority.load_parent_intents(project, parent)
    if (any(not isinstance(item, dict) or set(item) not in ({"ticket", "attempt", "review_event"},
                                                            {"ticket", "human_operation"})
            or any(not isinstance(value, str) or not value.strip() for value in item.values()) for item in bindings)
            or len({item["ticket"] for item in bindings}) != len(bindings)
            or {item["ticket"] for item in bindings} != {item.get("ticket_id") for item in manifest.values()}):
        raise ValueError("every approved assignment needs exactly one bound attempt and review")
    approved_set = {ref: {"content": item["content"], "fingerprint": item["fingerprint"]}
                    for ref, item in manifest.items()}
    conditions = sorted(criterion["id"] for item in manifest.values() for criterion in item["content"].get("criteria", []))
    if not conditions or len(conditions) != len(set(conditions)):
        raise ValueError("approved condition IDs must be present and unique across the build")
    policy = authority.load_policy(project)
    if (current.get("project") != project or current.get("parent") != parent or record.get("parent") != parent
            or current.get("scope_fingerprint") != intent_set_fingerprint(approved_set)
            or any(not item["content"].get("spec_revision")
                   or item["content"]["spec_revision"] != current.get("spec_revision") for item in manifest.values())
            or not isinstance(policy, dict) or current.get("policy_revision") != policy.get("revision")
            or current.get("rules_fingerprint") != policy.get("rules_fingerprint")):
        raise ValueError("build scope, parent or policy is stale")
    reviewed: dict[str, dict[str, Any]] = {}
    implementation_bindings = [binding for binding in bindings if "attempt" in binding]
    if not implementation_bindings:
        raise ValueError("integrated build acceptance requires at least one reviewed component")
    for binding in bindings:
        current_intent = authority.load_intent(project, parent, binding["ticket"])
        if not isinstance(current_intent, dict):
            raise ValueError("approved assignment is unavailable")
        _check_tracker(authority, tracker, parent, binding["ticket"], current_intent, policy, verify_observation,
                       allow_closed=True)
        if "human_operation" in binding:
            observation = _human_observation(authority, parent, binding["ticket"], binding["human_operation"], current_intent)
            result_cases = {case.get("id"): case for case in record.get("cases", []) if isinstance(case, dict)}
            for observed in observation["cases"]:
                case = result_cases.get(observed["id"], {})
                if any(case.get(key) != observed.get(key) for key in ("status", "expected", "actual", "evidence")):
                    raise ValueError("integrated human case differs from the protected observation")
            _trusted(verify_observation, "human", observation)
            continue
        approved, _ = _settled_attempt(authority, parent, binding["ticket"], binding["attempt"], allow_released=True)
        event = authority.load_event(project, parent, binding["ticket"], binding["attempt"], binding["review_event"])
        payload = event.get("payload") if isinstance(event, dict) else None
        review = payload.get("record") if isinstance(payload, dict) and payload.get("kind") == "independent-review" else None
        if (not isinstance(review, dict) or review.get("scope_fingerprint") != approved["fingerprint"]
                or review.get("assignment") != binding["ticket"] or review.get("attempt") != binding["attempt"]
                or review.get("project") != project or review.get("parent") != parent
                or review.get("verdict") != "pass" or review.get("independent") is not True
                or review.get("reviewer") == review.get("implementer")
                or review.get("policy_revision") != policy["revision"]
                or review.get("rules_fingerprint") != policy["rules_fingerprint"]
                or review.get("spec_revision") != current.get("spec_revision")):
            raise ValueError("protected independent component review is missing or stale")
        authority.require_delivery(project, parent, binding["ticket"], binding["attempt"], generation, review)
        if review["head"] in reviewed:
            raise ValueError("duplicate component review head")
        reviewed[review["head"]] = review
    components = record.get("component_reviews")
    if not isinstance(components, list) or not isinstance(current.get("component_heads"), list):
        raise ValueError("component review evidence is missing")
    for component in components:
        review = reviewed.get(component.get("head")) if isinstance(component, dict) else None
        if (not review or component.get("reviewer") != review.get("reviewer")
                or component.get("evidence") != review.get("evidence")):
            raise ValueError("component report does not match protected review")
    if set(current.get("component_heads", [])) != set(reviewed):
        raise ValueError("candidate components differ from protected reviews")
    outcome = evaluate(record, current, conditions)
    if not outcome["eligible"]:
        raise ValueError("integrated build is not eligible: " + "; ".join(outcome["problems"]))
    witness = {"parent": parent, "bindings": bindings, "record": record, "current": current, "conditions": conditions}
    _trusted(verify_observation, "build", witness)
    payload = {"ordinal": ordinal, "kind": "build-acceptance", **witness}
    anchor = implementation_bindings[0]
    result = authority.record_event(project, anchor["ticket"], anchor["attempt"], event_id, payload, generation)
    authority.require_no_pending_effects(project, generation)
    if authority.load_parent_intents(project, parent) != manifest or authority.load_policy(project) != policy:
        raise ValueError("approved scope or policy changed while acceptance was recorded")
    for binding in bindings:
        current_intent = authority.load_intent(project, parent, binding["ticket"])
        if not isinstance(current_intent, dict):
            raise ValueError("approved assignment changed while acceptance was recorded")
        _check_tracker(authority, tracker, parent, binding["ticket"], current_intent, policy, verify_observation,
                       allow_closed=True)
        if "attempt" in binding:
            _settled_attempt(authority, parent, binding["ticket"], binding["attempt"], allow_released=True)
            event = authority.load_event(project, parent, binding["ticket"], binding["attempt"], binding["review_event"])
            if not isinstance(event, dict) or not isinstance(event.get("payload"), dict):
                raise ValueError("protected component review disappeared")
            authority.require_delivery(project, parent, binding["ticket"], binding["attempt"], generation,
                                       event["payload"].get("record"))
        else:
            observation = _human_observation(authority, parent, binding["ticket"], binding["human_operation"], current_intent)
            _trusted(verify_observation, "human", observation)
    _trusted(verify_observation, "build", witness)
    return {**result, "parent": parent, "ticket": anchor["ticket"], "attempt": anchor["attempt"],
            "conditions": conditions, "current": current}
