#!/usr/bin/env python3
"""Plan parsing, plan lint and the approved ticket format, for bong_build.py."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
sys.dont_write_bytecode = True

from bong_common import (
    fenced_lines,
    has_unwrapped_shell_syntax,
    lens_label,
    masked_lines,
    matches_no_path,
    REVIEW_LENS_LABEL_PREFIX,
    REVIEW_LENSES,
    parse_review_depth,
    validate_id,
)
import bong_contract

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
    # One per review lens, set from the plan's 'Review depth:' line, never written by hand.
    *(
        (lens_label(lens), "e99695", f"Review lens {lens} approved with the plan; lowering needs the user")
        for lens in REVIEW_LENSES
    ),
]
STANDARD_LABEL_NAMES = frozenset(name for name, _, _ in STANDARD_LABELS)

# Ticket heading as parse_plan_markdown and the marker code read it; group 1 is the ticket id.
TICKET_HEADING_RE = re.compile(r"^###\s+Ticket\s+([A-Za-z0-9._-]+):\s+(.+?)\s*$")
# Looser than TICKET_HEADING_RE: a level-2 to level-6 heading that starts like a ticket. Group 1 or 2 holds
# the id when the heading names one. _near_miss_indexes decides which candidates are reported.
LOOSE_TICKET_HEADING_RE = re.compile(r"^\s*#{2,6}\s*(?:ticket\b(?:\s+(T\d+)\b)?|(T\d+)\b)", re.IGNORECASE)
# Field values that mean "no value" for Verification (Touches is already filtered by the parser).
EMPTY_FIELD_VALUES = frozenset({"", "none", "-", "n/a"})


# One ticket carries exactly one of these at a time; ticket-state swaps them.
TICKET_STATE_LABELS: tuple[str, ...] = (
    "ready-for-agent",
    "in-progress",
    "in-review",
    "blocked",
    "needs-human",
    "needs-grilling",
)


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
        if state == "ready-for-agent" and (not content["touches"] or not content["criteria"] or (
                content["verification"].lower() in EMPTY_FIELD_VALUES and content.get("method") != "inspection")):
            raise ValueError(f"assignment {ident} needs selectors, identified conditions and verification")
        intents[ident] = {"fingerprint": bong_contract.fingerprint(content), "content": content}
    topological_sort_tickets(tickets)
    return intents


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
                    f"label '{label}' records an approved review lens and is set from the "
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


# --- Sources, section hints and requirement rows: shared by bong_build and bong_plan_cmd ----------

SOURCE_KINDS = ("current", "superseded", "ignored")
SOURCE_WHEN_TOKENS = ("security", "data", "api", "money", "refactor", "planning")
_SOURCE_LINE_RE = re.compile(r"-\s*(.+?)\s*\|\s*(current|superseded|ignored)\s*(?:\|\s*when:\s*(.*?)\s*)?", re.I)
_HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+)$")
# A requirement ID: an uppercase-led token whose last dash part is a number, optionally dotted (REQ-1, FR-12, NFR-2.1,
# REQ-FUN-001, US-3). Prefixes that look alike but name standards or criteria are never requirements (AC-n is a criterion).
NON_REQ_PREFIXES = ("AC", "ADR", "AES", "BCP", "COVID", "CVE", "CWE", "ECMA", "GPT", "HTTP", "HTTPS", "IEEE", "IPV", "ISO",
                    "ITU", "MP", "NIST", "PCI", "PEP", "PHASE", "PKCS", "RFC", "RSA", "SHA", "SOC", "SSL", "STEP", "TLS",
                    "UTF", "UUID", "W3C", "WCAG")
REQ_ID = rf"(?!(?:{'|'.join(NON_REQ_PREFIXES)})-)[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-[0-9]+(?:\.[0-9]+)*"
ID_TOKEN_RE = re.compile(rf"(?<![A-Za-z0-9_.-])({REQ_ID})(?![A-Za-z0-9_-])(?!\.[0-9])")  # Whole tokens only: FR-1 is not FR-12.
REQUIREMENT_RE = re.compile(rf"- Requirement ({REQ_ID}): (.+?) \| (?:Tickets: (.+?)|Deferred: (.+?))")
REQUIREMENT_START_RE = re.compile(rf"- Requirement {REQ_ID}(?![A-Za-z0-9_])")  # A row: enforced only when it starts a line like this.
DEFERRED_START = "- Requirements deferred:"  # One row defers many IDs: unindented, above the first ticket.
DEFERRED_ROW_RE = re.compile(r"- Requirements deferred: (.+?) \| (.+)")
MAX_DEFERRED_IDS = 500
_NEAR_MISS_RE = re.compile(rf"(?i)^\s*(?:[-*+]\s+)?requirement\s+{REQ_ID}\s*:")
# An ID that leads a heading, a list item or the first cell of a table row (after bold, code or brackets).
# Several IDs may lead one item: `- REQ-1, REQ-2: both`. The list is captured whole, then split into IDs.
_ID_LIST = rf"{REQ_ID}(?:(?:\*\*|`|_)*\s*(?:,|/|&|and)\s*(?:\*\*|`|\[|_)*{REQ_ID})*"
_ITEM_LEAD_RE = re.compile(rf"^\s*(?:[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)(?:\*\*|`|\[|_)*({_ID_LIST})(?![A-Za-z0-9_-])")
# A plain line counts only when its leading ID is followed by a colon or a dash: 'FR-1: text', '**FR-1** - text'.
_PLAIN_LEAD_RE = re.compile(rf"^\s*(?:\*\*|`|_)*({_ID_LIST})(?![A-Za-z0-9_-])(?=(?:\*\*|`|_)*\s*(?:[:\u2013\u2014]|-(?:\s|$)))")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s")


def parse_sources(section: str) -> dict[str, Any]:
    """Read a Sources section: {'sources': {path: kind}, 'source_when': {path: tokens}, 'bad_sources': [lines]}.

    A line is '- <path> | current|superseded|ignored'. A current source may add '| when: <tokens>', comma
    separated from SOURCE_WHEN_TOKENS. Lines that do not read that way are bad_sources, not sources.
    """
    kinds: dict[str, str] = {}
    when: dict[str, list[str]] = {}
    bad: list[str] = []
    for raw in section.splitlines():
        line = raw.strip()
        if not line.startswith("-"):
            continue
        m = _SOURCE_LINE_RE.fullmatch(line)
        tokens = None if m is None or m.group(3) is None else [t.strip().lower() for t in m.group(3).split(",")]
        if m is None or (tokens is not None and (m.group(2).lower() != "current"
                                                 or not all(t in SOURCE_WHEN_TOKENS for t in tokens))):
            bad.append(line)
            continue
        path = m.group(1).strip("` ")
        kinds[path] = m.group(2).lower()
        if tokens is not None:
            when[path] = tokens
    return {"sources": kinds, "source_when": when, "bad_sources": bad}


def markdown_headings(text: str) -> tuple[list[str], list[tuple[int, int, str]]]:
    """A document's lines, and its headings outside code fences as (1-based line, depth, title)."""
    lines = text.splitlines()
    heads = []
    for i, line in enumerate(_masked_lines(lines), 1):
        m = _HEADING_LINE_RE.match(line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    return lines, heads


def heading_section(lines: list[str], heads: list[tuple[int, int, str]], title: str) -> tuple[int, int] | str:
    """The 1-based first and last line of the section under the one heading called title, or 'missing' / 'ambiguous'."""
    hits = [(i, depth) for i, depth, name in heads if name == title]
    if not hits:
        return "missing"
    if len(hits) > 1:
        return "ambiguous"
    start, depth = hits[0]
    end = next((i - 1 for i, level, _ in heads if i > start and level <= depth), len(lines))
    return start, end


def split_hint(hint: str) -> tuple[str, str | None]:
    """A Source sections line 'path#Heading' as (path, heading). A line without '#' names a whole document: heading None."""
    path, sep, heading = hint.partition("#")
    return path.strip(), (heading.strip() if sep else None)


def normalise_hint(line: str) -> str | None:
    """One Source sections entry as the hint it names: without its bullet or backticks. None when it names nothing."""
    text = re.sub(r"^[-*+]\s+", "", line.strip()).replace("`", "").strip()
    return None if not text or text.lower() in ("none", "n/a") else text


def source_hints(section: str) -> list[str]:
    """The hints of a ticket's Source sections field, normalised. Empty and none-like entries are dropped."""
    return [hint for hint in (normalise_hint(line) for line in section.splitlines()) if hint]


def bad_when_message(line: str) -> str:
    return (f"A Sources line has a bad when: part (use '| current | when: <tokens>' with tokens from "
            f"{', '.join(SOURCE_WHEN_TOKENS)}; when: needs '| current'): {line}")


def section_hint_problems(ref: str, hints: list[str], current: dict[str, Path],
                          when: dict[str, list[str]]) -> list[tuple[str, str]]:
    """(problem, fix) for each Source sections hint that would otherwise be silently ignored."""
    out: list[tuple[str, str]] = []
    for hint in hints:
        path, heading = split_hint(hint)
        where = f"Ticket {ref}: Source sections hint '{hint}'"
        if path not in current:
            out.append((f"{where} is not a current source ({path or 'empty'} is not listed under Sources as '| current').",
                        "List the document under Sources as '| current' and commit it, or remove the hint."))
        elif set(when.get(path, ())) == {"planning"}:
            out.append((f"{where} names a planning-only source, which never reaches workers or ticket reviewers.",
                        "Remove the hint, or give the source another when: token."))
        elif heading is not None and current[path].is_file():
            try:
                lines, heads = markdown_headings(current[path].read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue  # Reported elsewhere as a current source that cannot be read.
            found = heading_section(lines, heads, heading)
            if found == "missing":
                out.append((f"{where} has no such heading in {path}.",
                            f"Use the exact heading text from {path}, or remove the hint."))
            elif found == "ambiguous":
                out.append((f"{where}: the heading appears more than once in {path}.",
                            f"Rename one heading in {path} so the hint names one section, commit it, then approve again."))
    return out


def plan_visible(text: str) -> str:
    """The plan text before its first ticket heading, with fenced lines blanked."""
    masked = _masked_lines(text.splitlines())
    first = next((i for i, line in enumerate(masked) if TICKET_HEADING_RE.match(line)), len(masked))
    return "\n".join(masked[:first])


def id_mentions(text: str) -> set[str]:
    """Every requirement-style ID in text, as whole tokens."""
    return {m.group(1) for m in ID_TOKEN_RE.finditer(text)}


def declared_ids(visible: str) -> set[str]:
    """The IDs of the requirement rows (mapped or deferred), including those named by deferral rows."""
    rows = {m.group(1) for line in visible.splitlines() if REQUIREMENT_START_RE.match(line)
            and (m := REQUIREMENT_RE.fullmatch(line.strip()))}
    return rows | set(deferred_rows(visible)[0])


def _has_rows(visible: str) -> bool:
    """Whether the plan opts into traceability: a requirement row or a deferral row."""
    return any(REQUIREMENT_START_RE.match(line) or line.startswith(DEFERRED_START) for line in visible.splitlines())


def _expand_item(item: str) -> tuple[list[str], str | None]:
    """One comma-separated item of a deferral row: (IDs, problem). A range is FR-9..FR-40: one prefix and plain numbers
    (zero-padded numbers need equal widths), start not after end, and at most MAX_DEFERRED_IDS IDs."""
    if ".." not in item:
        return ([item], None) if re.fullmatch(REQ_ID, item) else ([], f"'{item}' is not a requirement ID")
    a, _, b = item.partition("..")
    pa, _, na = a.rpartition("-")
    pb, _, nb = b.rpartition("-")
    if not (re.fullmatch(REQ_ID, a) and re.fullmatch(REQ_ID, b) and pa == pb and na.isdigit() and nb.isdigit()):
        return [], f"'{item}' is not a range like FR-9..FR-40 (one prefix, plain numbers)"
    padded = na.startswith("0") or nb.startswith("0")
    if padded and len(na) != len(nb):
        return [], f"'{item}' is a zero-padded range whose ends differ in width"
    start, end = int(na), int(nb)
    if end < start:
        return [], f"'{item}' runs backwards"
    if end - start + 1 > MAX_DEFERRED_IDS:
        return [], f"'{item}' names more than {MAX_DEFERRED_IDS} IDs"
    width = len(na) if padded else 0
    return [f"{pa}-{n:0{width}d}" if width else f"{pa}-{n}" for n in range(start, end + 1)], None


def deferred_rows(visible: str) -> tuple[dict[str, str], list[str]]:
    """IDs that '- Requirements deferred: <IDs> | <reason>' rows defer, as {ID: reason}, and the problems found."""
    out: dict[str, str] = {}
    problems: list[str] = []
    for line in visible.splitlines():
        if not line.startswith(DEFERRED_START):
            continue
        m = DEFERRED_ROW_RE.fullmatch(line.strip())
        if m is None:
            problems.append(f"Malformed deferral row: {line.strip()}. Write '- Requirements deferred: FR-6, FR-9..FR-40 "
                            "| <reason>'.")
            continue
        reason = m.group(2).strip()
        for item in (part.strip() for part in m.group(1).split(",")):
            ids, problem = _expand_item(item)
            if problem:
                problems.append(f"Deferral row: {problem}.")
                continue
            for rid in ids:
                if rid in out:
                    problems.append(f"{rid} is deferred more than once.")
                out[rid] = reason
    if len(out) > MAX_DEFERRED_IDS:
        problems.append(f"Deferral rows name {len(out)} IDs; the limit is {MAX_DEFERRED_IDS} per plan.")
    return out, problems


def compact_ids(ids) -> str:
    """Short form of requirement IDs for messages and outputs: runs of three or more consecutive numbers under one
    prefix become a range (FR-9..FR-40); other IDs stay as listed, in order."""
    groups: dict[str, set[tuple[int, str]]] = {}
    loose: list[str] = []
    for rid in dict.fromkeys(ids):
        prefix, _, number = rid.rpartition("-")
        if prefix and number.isdigit():
            groups.setdefault(prefix, set()).add((int(number), number))
        else:
            loose.append(rid)
    parts: list[str] = []
    for prefix, pairs in groups.items():
        runs: list[list[tuple[int, str]]] = []
        for pair in sorted(pairs):
            if runs and pair[0] == runs[-1][-1][0] + 1:
                runs[-1].append(pair)
            else:
                runs.append([pair])
        for run in runs:
            if len(run) >= 3:
                parts.append(f"{prefix}-{run[0][1]}..{prefix}-{run[-1][1]}")
            else:
                parts.extend(f"{prefix}-{text}" for _, text in run)
    return ", ".join([*parts, *loose])


def _mentions(text: str, declared=()) -> set[str]:
    """IDs a criterion names for traceability: every REQ-<n>, and other IDs only when a requirement row declares them."""
    return {t for t in id_mentions(text) if re.fullmatch(r"REQ-[0-9]+", t) or t in declared}


def criterion_mentions(c: dict[str, Any], declared=()) -> set[str]:
    """IDs a criterion names for traceability: the mentions in its text, and its link when that is a declared requirement."""
    link = c.get("requirement")
    return _mentions(c["text"], declared) | ({link} if link in declared else set())


def plan_full_tests(text: str) -> list[str]:
    """The `Full tests:` values in a plan's header (before its first ticket), read like its Checks: lines."""
    top = re.split(r"(?m)^#+\s*Tickets\s*$", text)[0]
    return [m.group(1).strip().strip("`") for m in re.finditer(r"(?mi)^Full tests:\s*(\S.*?)\s*$", top)]


FULL_NONE_RE = re.compile(r"(?i)none\s*\|\s*(\S.*)")


def plan_full_tests_command(text: str) -> list[str]:
    """The plan's Full tests: commands: its values, except `none | <reason>`, which runs nothing."""
    return [v for v in plan_full_tests(text) if not FULL_NONE_RE.fullmatch(v)]


def plan_full_tests_none(text: str) -> list[str]:
    """The reasons of `Full tests: none | <reason>` lines: the user approved a plan that runs no full suite."""
    return [m.group(1).strip() for v in plan_full_tests(text) if (m := FULL_NONE_RE.fullmatch(v))]


def plan_full_tests_now(text: str) -> list[str]:
    """The `Full tests now:` values in a plan's header: the user approved a plan that starts on a failing suite."""
    top = re.split(r"(?m)^#+\s*Tickets\s*$", text)[0]
    return [m.group(1).strip() for m in re.finditer(r"(?mi)^Full tests now:[ \t]*(.*?)[ \t]*$", top)]


def is_format_plan(visible: str) -> bool:
    """A plan that declares a 'Bong plan format:' line. Its requirement findings are warnings, as before v10.6."""
    return bool(re.search(r"(?m)^Bong plan format:", visible))


# A ticket merged earlier and unchanged is carried over by accept, so these findings about it are warnings.
CARRIED_FINDINGS = frozenset({"traceability-criterion", "traceability-reference"})


def carried_finding(finding: dict[str, Any], carried) -> bool:
    """True for a requirement finding about a ticket in `carried` (merged and unchanged, or merged earlier in lint)."""
    return finding.get("ticket") in carried and finding.get("code") in CARRIED_FINDINGS


def requirement_check(visible: str, criteria: dict[str, list[dict[str, str]]], known: set[str], *,
                      carried: dict[str, list[dict[str, str]]] | None = None,
                      unknown_is_warning: bool = False) -> list[dict[str, Any]]:
    """Opt-in traceability. A plan with any requirement row (a line that starts '- Requirement REQ-<n>') must map each
    requirement to tickets whose acceptance criteria mention it, or defer it with a reason. Tickets without requirements
    are fine. Each finding carries 'severity': 'error', or 'warning' where the plan cannot be sure: a merged earlier
    ticket whose saved criteria do not mention the requirement, and an unknown ticket when unknown_is_warning is set.

    criteria: ticket ID -> acceptance criteria ({'id', 'text'}) of the tickets listed in this plan.
    carried: ticket ID -> saved criteria of tickets merged under an earlier revision and not listed again.
    known: every ticket ID that exists, listed here or merged earlier.
    """
    if not _has_rows(visible):
        return []
    carried = carried or {}
    declared = declared_ids(visible)
    findings: list[dict[str, Any]] = []

    def add(ticket_id: str | None, code: str, message: str, severity: str = "error") -> None:
        findings.append({**_finding(ticket_id, None, code, message), "severity": severity})

    mapped: dict[str, set[str]] = {}
    seen: set[str] = set()
    for line in visible.splitlines():
        if not REQUIREMENT_START_RE.match(line):
            continue
        m = REQUIREMENT_RE.fullmatch(line.strip())
        if m is None:
            add(None, "traceability-row", f"malformed requirement row: {line.strip()}. Write "
                "'- Requirement REQ-<n>: <text> | Tickets: T1, T2' or '... | Deferred: <reason>'.")
            continue
        req, text, tickets_text, reason = m.group(1), m.group(2).strip(), m.group(3), m.group(4)
        if req in seen:
            add(None, "traceability-id", f"{req} has more than one row; give each requirement one row")
        seen.add(req)
        if _plan_placeholder(text):
            add(None, "traceability-row", f"{req} needs a description")
        if reason is not None:
            if _plan_placeholder(reason):
                add(None, "traceability-deferred", f"{req} is deferred without a reason")
            continue
        tickets = [t.strip() for t in tickets_text.split(",") if t.strip()]
        if not tickets:
            add(None, "traceability-row", f"{req} names no ticket after Tickets:")
        for tid in tickets:
            if tid not in known:
                add(None, "traceability-ticket", f"{req} maps to {tid}, which is not a ticket of this plan" + (
                    ", but an accepted plan may own it, so accept decides" if unknown_is_warning else ""),
                    "warning" if unknown_is_warning else "error")
            mapped.setdefault(tid, set()).add(req)
    deferred, problems = deferred_rows(visible)
    for problem in problems:
        add(None, "traceability-deferred", problem)
    if any(_plan_placeholder(reason) for reason in set(deferred.values())):
        add(None, "traceability-deferred", "A deferral row has no reason after '|'.")
    for rid in sorted(set(deferred) & seen):
        add(None, "traceability-id", f"{rid} is named by a requirement row and by a deferral row; keep one.")
    for tid, reqs in sorted(mapped.items()):
        listed = tid in criteria
        if not listed and tid not in carried:
            continue  # Merged under an earlier revision with nothing saved to compare.
        saved = criteria[tid] if listed else carried[tid]
        for req in sorted(reqs):
            if not any(req in criterion_mentions(c, declared) for c in saved):
                if listed:
                    add(tid, "traceability-criterion", f"{tid} is mapped to {req}, but no acceptance criterion of {tid} mentions {req}")
                else:
                    add(tid, "traceability-criterion", f"{tid} was merged earlier and its saved criteria do not mention {req}, "
                        "so the final review cannot confirm it", "warning")
    for tid, items in criteria.items():
        for c in items:
            link = c.get("requirement")
            if link and re.fullmatch(REQ_ID, link) and link not in declared:  # Like a REQ-<n> mention: it needs its own row.
                add(tid, "traceability-reference", f"{c['id']} is linked to {link}, which has no requirement row; add "
                    f"'- Requirement {link}: <text> | Tickets: {tid}' or remove the link")
            for req in sorted(criterion_mentions(c, declared) - mapped.get(tid, set())):
                add(tid, "traceability-reference", f"{c['id']} mentions {req}, which is not mapped to {tid}")
    return findings


def requirement_near_misses(text: str) -> list[dict[str, Any]]:
    """Lines that look like a requirement row but are not read as one, so they would be ignored: indented, starred,
    in another case, or after the first ticket heading. Each is {'line', 'message'}; they are warnings."""
    masked = _masked_lines(text.splitlines())
    first = next((i for i, line in enumerate(masked) if TICKET_HEADING_RE.match(line)), len(masked))
    out: list[dict[str, Any]] = []
    for i, line in enumerate(masked):
        if not _NEAR_MISS_RE.match(line) or (i < first and REQUIREMENT_START_RE.match(line)):
            continue
        why = "after the first ticket heading" if i >= first else "not at the start of the line, or not in the exact form"
        out.append({"line": i + 1, "message": f"Line {i + 1} looks like a requirement row but is {why}, so it is ignored: "
                    f"'{line.strip()}'. Write it unindented above the first ticket as '- Requirement REQ-<n>: <text> | "
                    "Tickets: T1' or '| Deferred: <reason>'."})
    return out


def requirement_table(visible: str, criteria: dict[str, list[dict[str, str]]]) -> list[dict[str, Any]]:
    """The valid requirement rows, for the final review: {'id', 'text', 'tickets': {ticket: [criterion IDs]}, 'deferred'}."""
    out: list[dict[str, Any]] = []
    declared = declared_ids(visible)
    for line in visible.splitlines():
        m = REQUIREMENT_RE.fullmatch(line.strip()) if REQUIREMENT_START_RE.match(line) else None
        if m is None:
            continue
        if m.group(4) is not None:
            out.append({"id": m.group(1), "text": m.group(2).strip(), "tickets": {}, "deferred": m.group(4).strip()})
            continue
        tickets = {}
        for tid in (t.strip() for t in m.group(3).split(",")):
            if tid:
                tickets[tid] = [c["id"] for c in criteria.get(tid, []) if m.group(1) in criterion_mentions(c, declared)]
        out.append({"id": m.group(1), "text": m.group(2).strip(), "tickets": tickets, "deferred": None})
    out.extend({"id": rid, "tickets": {}, "deferred": reason} for rid, reason in deferred_rows(visible)[0].items())
    return out


def _ids_of(text: str) -> list[str]:
    return ID_TOKEN_RE.findall(text)


def source_line_ids(line: str) -> list[str]:
    """Requirement IDs a source line makes requirements: any ID in a heading; the leading IDs of a list item, checkbox
    item or table row (every table cell that starts with one); a plain line whose leading ID is followed by a colon or
    a dash."""
    if _HEADING_RE.match(line):
        return _ids_of(line)
    if line.lstrip().startswith("|"):
        found: list[str] = []
        for cell in line.strip().strip("|").split("|"):
            m = re.match(rf"\s*(?:\*\*|`|\[|_)*({_ID_LIST})(?![A-Za-z0-9_-])", cell)  # Every cell that starts with IDs.
            if m:
                found += _ids_of(m.group(1))
        return found
    item = _ITEM_LEAD_RE.match(line)  # A list item, checkbox item or numbered item: the marker is required.
    if item:
        return _ids_of(item.group(1))
    plain = _PLAIN_LEAD_RE.match(line)
    return _ids_of(plain.group(1)) if plain else []


REQUIREMENT_LINE_MAX = 600  # Characters of a source's wording shown for one requirement in a brief.


def cut_wording(pieces: list[tuple[int, str]], limit: int, where=lambda line: f"at line {line}") -> str:
    """Wording from (line, text) pieces joined with spaces, cut to limit characters between two words. A cut is always
    marked with where the rest continues, as '… (cut; continues at line N)'. A single word longer than the limit is kept."""
    full = " ".join(text for _, text in pieces)
    if len(full) <= limit:
        return full
    cut = full.rfind(" ", 0, limit + 1)
    if cut <= 0:
        cut = full.find(" ", limit)
    if cut == -1:
        return full
    rest_start = len(full) - len(full[cut:].lstrip(" "))
    starts, offset = [], 0
    for line, text in pieces:
        starts.append((offset, line))
        offset += len(text) + 1
    line = next(line for start, line in reversed(starts) if start <= rest_start)
    return full[:cut].rstrip() + f" … (cut; continues {where(line)})"


def requirement_excerpts(docs: dict[str, list[str]], ids: Sequence[str],
                         skip: dict[str, list[tuple[int, int]]] | None = None) -> dict[str, tuple[str, int, str]]:
    """The best place each ID is named by a source line (see source_line_ids): {ID: (path, line, wording)}. A heading or
    a list item beats a plain line, and a plain line beats a table cell; among equals the first path and line win. The
    wording is that line and the rest of its paragraph, stopping at a blank line, a heading, a new list item or a line
    that names a requirement. After a heading, blank lines are skipped first. Longer wording is cut between words to
    REQUIREMENT_LINE_MAX characters, with a mark that says where it continues.
    Lines in a skip range (path -> [(first, last)]) are ignored, because their text is already inlined."""
    skip = skip or {}
    wanted, best = set(ids), {}
    for path in sorted(docs):
        raw = docs[path]
        for i, line in enumerate(_masked_lines(raw), 1):
            if any(first <= i <= last for first, last in skip.get(path, [])):
                continue
            hits = [rid for rid in source_line_ids(line) if rid in wanted]
            if not hits:
                continue
            rank = 0 if (_HEADING_RE.match(line) or _ITEM_LEAD_RE.match(line)) else 2 if line.lstrip().startswith("|") else 1
            start = i  # raw[start] is the line after the match (0-based).
            if _HEADING_RE.match(line):
                while start < len(raw) and not raw[start].strip():
                    start += 1
            pieces = [(i, raw[i - 1].strip())]  # The paragraph under the match, up to a blank line, heading, item or ID line.
            for j in range(start, len(raw)):
                if (not raw[j].strip() or _HEADING_RE.match(raw[j]) or _ITEM_LEAD_RE.match(raw[j])
                        or source_line_ids(raw[j])):
                    break
                pieces.append((j + 1, raw[j].strip()))
            wording = cut_wording(pieces, REQUIREMENT_LINE_MAX)
            for rid in hits:
                if rid not in best or rank < best[rid][0]:
                    best[rid] = (rank, path, i, wording)
    return {rid: (path, i, wording) for rid, (_, path, i, wording) in best.items()}


RULE_HEADING_RE = re.compile(r"(?i)\b(?:rules?|constraints?|general|conventions?|global|common|security|errors?|"
                             r"non-functional|standards?|polic(?:y|ies)|assumptions?|formats?|units?)\b")


_SETEXT_UNDERLINE_RE = re.compile(r"^ {0,3}(?:=+|-+)\s*$")
_BOLD_LINE_RE = re.compile(r"^ {0,3}\*\*(?=\S)(.+?)(?<=\S)\*\*:?\s*$")
GENERAL_BOLD_DEPTH = 6  # A line that is only bold text is the lowest heading level, for general sections only.


def _front_matter_end(lines: list[str]) -> int:
    """The index just after a YAML-style front matter block at the top of a document, or 0 when there is none."""
    if not lines or lines[0].strip() != "---":
        return 0
    for j in range(1, min(len(lines), 200)):
        if lines[j].strip() in ("---", "..."):
            yaml_like = all(not line.strip() or line.lstrip().startswith(("#", "-")) or ":" in line or line[:1].isspace()
                            for line in lines[1:j])
            return j + 1 if yaml_like else 0
    return 0


def section_headings(lines: list[str]) -> tuple[list[str], list[tuple[int, int, str, int]]]:
    """A document's lines with code fences and front matter blanked, and its headings for general sections as
    (line, depth, title, underline lines). Headings are ATX (# ...), setext (text over a line of = or -) and a line that
    is only bold text. Requirement detection reads markdown_headings, which does not change."""
    masked = list(_masked_lines(lines))
    for i in range(_front_matter_end(lines)):
        masked[i] = ""
    heads: list[tuple[int, int, str, int]] = []
    i = 0
    while i < len(masked):
        line = masked[i]
        atx = _HEADING_LINE_RE.match(line)
        if atx:
            heads.append((i + 1, len(atx.group(1)), atx.group(2).strip(), 0))
        elif (line.strip() and not line.lstrip().startswith("|") and i + 1 < len(masked)
              and _SETEXT_UNDERLINE_RE.match(masked[i + 1])):
            heads.append((i + 1, 1 if masked[i + 1].strip().startswith("=") else 2, line.strip(), 1))
            i += 1
        elif (bold := _BOLD_LINE_RE.match(line)):
            heads.append((i + 1, GENERAL_BOLD_DEPTH, bold.group(1).strip(), 0))
        i += 1
    return masked, heads


def general_sections(lines: list[str]) -> list[tuple[int, int, str, bool]]:
    """Sections that may apply to every requirement, as (first line, last line, heading, suggests rules) in document
    order. A section has text of its own, up to the next heading of any level. It is excluded when its heading or one of
    its lines makes a requirement ID a requirement (see source_line_ids), or when it is nested under a heading that does.
    An ID-like token in prose, such as 'INV-0001' or 'P-256', does not exclude a section."""
    masked, heads = section_headings(lines)
    found: list[tuple[int, int, str, bool]] = []
    stack: list[tuple[int, str]] = []
    for k, (line_no, depth, title, underline) in enumerate(heads):
        while stack and stack[-1][0] >= depth:
            stack.pop()
        nested = any(source_line_ids("# " + name) for _, name in stack)
        stack.append((depth, title))
        end = heads[k + 1][0] - 1 if k + 1 < len(heads) else len(lines)
        body = masked[line_no + underline:end]
        if nested or source_line_ids("# " + title) or any(source_line_ids(line) for line in body):
            continue
        if any(line.strip() for line in body):
            found.append((line_no, end, title, RULE_HEADING_RE.search(title) is not None))
    return found


def source_ids(sources: dict[str, Path]) -> dict[str, str]:
    """Requirement IDs a current source makes requirements (see source_line_ids), outside code: {ID: path}."""
    where: dict[str, str] = {}
    for path, full in sorted(sources.items()):
        if not full.is_file():
            continue
        for line in _masked_lines(full.read_text(encoding="utf-8", errors="replace").splitlines()):
            for rid in source_line_ids(line):
                where.setdefault(rid, path)
    return where


def _listed(ids: list[str], limit: int = 12) -> str:
    """A short list for a message: the first IDs, then how many more there are."""
    return ", ".join(ids[:limit]) + (f" and {len(ids) - limit} more" if len(ids) > limit else "")


def unmapped_source_ids(visible: str, sources: dict[str, Path]) -> list[str]:
    """IDs in the current sources that no requirement row of the plan maps or defers, sorted."""
    rows = declared_ids(visible)
    return sorted(req for req in source_ids(sources) if req not in rows)


def requirement_warnings(visible: str, sources: dict[str, Path]) -> list[str]:
    """Warnings, never errors: requirement IDs in current sources that the plan neither maps nor defers."""
    where = source_ids(sources)
    if not where:
        return []
    if not _has_rows(visible):
        first = sorted(where)[0]
        return [f"Requirement traceability is not checked: {_listed(sorted(where))} appear in current sources "
                f"({_listed(sorted(set(where.values())))}), but this plan has no requirement rows. Add one row per "
                f"requirement, for example '- Requirement {first}: <text> | Tickets: T1' or "
                f"'- Requirement {first}: <text> | Deferred: <reason>'."]
    missing = unmapped_source_ids(visible, sources)
    if missing:
        ids = compact_ids(missing)
        return [f"{ids} appear in current sources, but this plan neither maps nor defers "
                f"{'it' if len(missing) == 1 else 'them'}. Map each with a '- Requirement' row ('| Tickets: T1'), or defer "
                f"the work for later phases in one row: '- Requirements deferred: {ids} | <reason>'."]
    return []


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
    domains = re.findall(r"(?m)^- Domain ([a-z]+): (resolved|n/a|deferred) \| (.+)$", visible)
    if strict or format_headers:
        if not current or len(format_headers) != 1:
            errors.append(_finding(None, None, "plan-format", "exactly one Bong plan format: 2 line is required"))
    if current and strict:  # The 20 domain dispositions are checked only by strict callers, not by normal lint or accept.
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
    full_now, full = plan_full_tests_now(text), plan_full_tests(text)
    if full_now and full:  # Every try of such a ticket would fail on the old failures the whole suite still has.
        for t in tickets:
            if t["verification"].strip() == full[0].strip():
                errors.append(_finding(t["id"], None, "full-tests-now-verification",
                                       f"Ticket {t['id']} has the whole suite as its Verification, so with Full tests now: "
                                       "failing every try fails on the old failures. Give it a narrower Verification command "
                                       "for its own tests."))
    ids = {t["id"] for t in tickets}
    for ticket in tickets:
        errors.extend(_ticket_errors(ticket, ids))
        warnings.extend(_ticket_warnings(ticket))
    if current:
        errors.extend(_current_plan_errors(visible, domains if strict else [], tickets))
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


def _extract_labels(issue: dict[str, Any]) -> set[str]:
    raw_labels = issue.get("labels") or []
    out: set[str] = set()
    for lbl in raw_labels:
        if isinstance(lbl, str):
            out.add(lbl.strip())
        elif isinstance(lbl, dict) and "name" in lbl:
            out.add(str(lbl["name"]).strip())
    return out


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


def _issue_num(issue: dict[str, Any]) -> int:
    return int(issue.get("number") if issue.get("number") is not None else issue["iid"])


def _issue_state(issue: dict[str, Any]) -> str:
    state = str(issue.get("state") or "").strip().lower()
    if state == "opened":
        return "open"
    if state not in {"open", "closed"}:
        raise ValueError("issue state is missing or unknown")
    return state


def component_close_request(ticket_id: str, expected_revision: str, component: dict[str, str]) -> dict[str, Any]:
    """Describe a child close using one protected component or human decision."""
    if not isinstance(expected_revision, str) or not expected_revision.strip():
        raise ValueError("current issue revision required")
    if (not isinstance(component, dict)
            or set(component) not in ({"attempt", "review_event", "integration_operation"}, {"human_operation"})
            or any(not isinstance(value, str) or not value.strip() for value in component.values())):
        raise ValueError("one complete protected component or human observation reference is required")
    return {"ticket": int(validate_id(ticket_id)), "expected_revision": expected_revision, "component": dict(component)}
