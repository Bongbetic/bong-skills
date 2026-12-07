#!/usr/bin/env python3
"""Composite workflow commands for bong-skills: preflight, resume, start, gate, land and close a wave.

Each command calls the functions of bong_common, bong_tracker, bong_herdr and bong_worktree in one step,
so a skill makes one call where it used to make several.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import bong_herdr
import bong_tracker
import bong_worktree
from bong_common import (
    BONG_VERSION,
    DEFAULT_CONFIG_PATH,
    DEFAULT_STATE_PATH,
    add_common_args,
    checks_evidence_path,
    emit,
    evidence_problems,
    find_repo_root,
    load_config,
    load_state,
    parse_review_evidence,
    review_evidence_path,
    review_head_matches,
    run_cmd,
    ticket_head_sha,
    validate_config,
    validate_id,
)

HUMAN_STATES = frozenset({"needs-human", "needs-grilling", "blocked"})
START_STATES = frozenset({"ready-for-agent", "in-progress"})
WARNED_PATHS = ("AGENTS.md", "docs/rules.md", ".bong/scripts", ".bong/config.json")
OK_STATUSES = frozenset({"ok", "pass", "merged"})
EMPTY_VERIFICATION = frozenset({"", "none", "-", "n/a"})
_VERIFICATION_RE = re.compile(r"^[ \t]*(?:-[ \t]*)?Verification:[ \t]*(.*?)[ \t]*$", re.IGNORECASE | re.MULTILINE)
_CRITERION_RE = re.compile(r"^[ \t]*-[ \t]*\[[ xX]\][ \t]*(.+?)[ \t]*$", re.MULTILINE)


def _num(value: str) -> int:
    return int(validate_id(value))


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _issue_body(issue: dict[str, Any]) -> str:
    return str(issue.get("body") or issue.get("description") or "")


def _workflow_state(labels: set[str]) -> str:
    """The one workflow state label a ticket carries, or 'none'."""
    for label in bong_tracker.TICKET_STATE_LABELS:
        if label in labels:
            return label
    return "none"


def parse_verification(body: str) -> str:
    """Command on the body's Verification line; '' when the line is absent or says none, -, n/a."""
    match = _VERIFICATION_RE.search(body)
    if match is None:
        return ""
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] == "`":
        value = value[1:-1].strip()
    return "" if value.lower() in EMPTY_VERIFICATION else value


def parse_acceptance_criteria(body: str) -> list[str]:
    """Text of every '- [ ]' and '- [x]' checkbox line in the body, in order."""
    return [match.group(1) for match in _CRITERION_RE.finditer(body)]


def _load_valid_config(config_path: str, repo_root: Path) -> dict[str, Any]:
    config = load_config(config_path, repo_root=repo_root)
    validate_config(config)
    return config


def _check(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def _load_config_check(config_path: str, repo_root: Path) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """The config dict (None when it cannot be read) and the config check."""
    try:
        config = load_config(config_path, repo_root=repo_root)
    except (OSError, ValueError) as exc:
        return None, _check("config", "fail", str(exc))
    try:
        validate_config(config)
    except ValueError as exc:
        return config, _check("config", "fail", str(exc))
    return config, _check("config", "ok", f"{config_path} is valid")


def _guarded(name: str, probe: Callable[[], str]) -> dict[str, str]:
    """Run one check; a failure is reported as that check's detail, so the other checks still run."""
    try:
        return _check(name, "ok", probe())
    except (OSError, RuntimeError, ValueError) as exc:
        return _check(name, "fail", str(exc))


def _remote_detail(config: dict[str, Any], repo_root: Path) -> str:
    info = bong_tracker.verify_remote_lock(config, repo_root=repo_root)
    return f"origin matches {info['normalized_origin']}"


def _auth_detail(config: dict[str, Any], repo_root: Path) -> str:
    info = bong_tracker.verify_tracker_auth(config, repo_root=repo_root)
    return f"{info['cli']} auth status ok"


def _herdr_detail(config: dict[str, Any], repo_root: Path) -> str:
    result = bong_herdr.check_runtime(config, repo_root)
    if result.get("herdr") == "not required":
        return f"not required in {result.get('mode')} mode"
    return "Herdr session reachable"


def _version_check(need: int) -> dict[str, str]:
    if BONG_VERSION < need:
        return _check(
            "version",
            "fail",
            f"scripts are version {BONG_VERSION}, this skill needs {need}; run setup-bong-skills to upgrade",
        )
    return _check("version", "ok", f"scripts version {BONG_VERSION}")


def _is_committed(repo_root: Path, rel: str) -> bool:
    tracked = run_cmd(["git", "ls-files", "--error-unmatch", "--", rel], cwd=repo_root, check=False)
    if tracked.returncode != 0:
        return False
    return not run_cmd(["git", "status", "--porcelain", "--", rel], cwd=repo_root, check=False).stdout.strip()


def _path_warnings(repo_root: Path) -> list[str]:
    warnings: list[str] = []
    for rel in WARNED_PATHS:
        if not (repo_root / rel).exists():
            warnings.append(f"{rel} is missing")
        elif not _is_committed(repo_root, rel):
            warnings.append(
                f"{rel} is not committed; ticket worktrees are cut from committed history and will not have it"
            )
    return warnings


def preflight(need: int, config_path: str, repo_root: Path) -> dict[str, Any]:
    """Start-up checks for a skill: scripts version, config, remote lock, tracker auth and Herdr."""
    checks = [_version_check(need)]
    config, config_check = _load_config_check(config_path, repo_root)
    checks.append(config_check)
    if config is None:
        checks.extend(_check(name, "skipped", "needs a readable config") for name in ("remote", "auth", "herdr"))
    else:
        checks.append(_guarded("remote", lambda: _remote_detail(config, repo_root)))
        checks.append(_guarded("auth", lambda: _auth_detail(config, repo_root)))
        checks.append(_guarded("herdr", lambda: _herdr_detail(config, repo_root)))
    failed = any(check["status"] == "fail" for check in checks)
    return {
        "status": "fail" if failed else "ok",
        "version": BONG_VERSION,
        "need": need,
        "checks": checks,
        "warnings": _path_warnings(repo_root),
    }


def _rev_count(repo_root: Path, base: str, head: str) -> int:
    proc = run_cmd(["git", "rev-list", "--count", f"{base}..{head}"], cwd=repo_root, check=False)
    return int(proc.stdout.strip()) if proc.returncode == 0 and proc.stdout.strip() else 0


def _is_ancestor(repo_root: Path, ancestor: str, descendant: str) -> bool:
    proc = run_cmd(["git", "merge-base", "--is-ancestor", ancestor, descendant], cwd=repo_root, check=False)
    return proc.returncode == 0


def _worktree_facts(repo_root: Path, ticket: int, parent: int) -> dict[str, Any]:
    """exists, dirty, ahead and merged for the ticket worktree and branch."""
    wt = bong_worktree._ticket_worktree(repo_root, ticket)
    t_br = bong_worktree._ticket_branch(ticket)
    s_br = bong_worktree._spec_branch(parent)
    exists = wt.is_dir()
    dirty = exists and bool(run_cmd(["git", "status", "--porcelain"], cwd=wt, check=False).stdout.strip())
    both = bong_worktree._branch_exists(repo_root, t_br) and bong_worktree._branch_exists(repo_root, s_br)
    ahead = _rev_count(repo_root, s_br, t_br) if both else 0
    merged = both and _is_ancestor(repo_root, t_br, s_br) and checks_evidence_path(repo_root, ticket).is_file()
    return {"exists": exists, "dirty": dirty, "ahead": ahead, "merged": merged}


def _head_or_none(repo_root: Path, ticket: int) -> str | None:
    try:
        return ticket_head_sha(repo_root, ticket)
    except RuntimeError:
        return None


def _review_blocked_for(repo_root: Path, ticket: int, head: str | None) -> bool:
    """True when the review file for the current head says BLOCKED."""
    path = review_evidence_path(repo_root, ticket)
    if head is None or not path.is_file():
        return False
    parsed = parse_review_evidence(path.read_text(encoding="utf-8", errors="replace"))
    return parsed["verdict"] == "BLOCKED" and review_head_matches(parsed["head"], head)


def _blocker_closed(num: int, by_num: dict[int, dict[str, Any]], config: dict[str, Any], repo_root: Path) -> bool:
    """A blocker outside the fetched issues is looked up by number; one that cannot be found counts as open."""
    issue = by_num.get(num)
    if issue is None:
        try:
            issue = bong_tracker.ticket_view(config, repo_root, str(num))
        except (RuntimeError, ValueError):
            return False
    return bong_tracker._issue_state(issue) == "closed"


def _blockers_closed(
    issue: dict[str, Any], by_num: dict[int, dict[str, Any]], config: dict[str, Any], repo_root: Path
) -> bool:
    return all(
        _blocker_closed(num, by_num, config, repo_root)
        for num in bong_tracker._extract_blockers_from_issue(issue)
    )


def next_action(facts: dict[str, Any]) -> str:
    """Suggested action for one ticket from its facts; the first matching rule wins."""
    state = facts["state"]
    if state in HUMAN_STATES:
        return "human"
    if facts["merged"]:
        return "close"
    if state == "in-review":
        if facts["evidence_ok"]:
            return "land"
        return "dispatch" if facts["review_blocked"] else "review"
    if state == "in-progress":
        if not facts["worktree_exists"]:
            return "release"
        if not facts["dirty"] and facts["ahead"] > 0:
            return "gate"
        return "dispatch"
    if state == "ready-for-agent":
        return "dispatch" if facts["blockers_closed"] else "wait"
    return "human"


def _ticket_facts(
    config: dict[str, Any],
    repo_root: Path,
    parent: int,
    issue: dict[str, Any],
    by_num: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    number = bong_tracker._issue_num(issue)
    state = _workflow_state(bong_tracker._extract_labels(issue))
    worktree = _worktree_facts(repo_root, number, parent)
    facts: dict[str, Any] = {
        "state": state,
        "merged": worktree["merged"],
        "worktree": worktree,
        "evidence_ok": False,
        "review_blocked": False,
        "worktree_exists": worktree["exists"],
        "dirty": worktree["dirty"],
        "ahead": worktree["ahead"],
        "blockers_closed": False,
    }
    if state == "in-review":
        head = _head_or_none(repo_root, number)
        facts["evidence_ok"] = head is not None and not evidence_problems(repo_root, number, head)
        facts["review_blocked"] = _review_blocked_for(repo_root, number, head)
    if state == "ready-for-agent":
        facts["blockers_closed"] = _blockers_closed(issue, by_num, config, repo_root)
    return facts


def _failure_count(state_data: dict[str, Any], number: int) -> int:
    entry = state_data["tickets"].get(str(number))
    value = entry.get("consecutive_failures", 0) if isinstance(entry, dict) else 0
    return value if isinstance(value, int) else 0


def resume(config: dict[str, Any], repo_root: Path, parent: int, state_path: str) -> dict[str, Any]:
    """One row per open child of parent with its state, worktree facts, failure count and action."""
    issues = bong_tracker.list_issues(config, repo_root)
    by_num = {bong_tracker._issue_num(issue): issue for issue in issues}
    children = [
        issue
        for issue in issues
        if bong_tracker._extract_parent_from_issue(issue) == parent and bong_tracker._issue_state(issue) != "closed"
    ]
    state_data = load_state(state_path, repo_root)
    rows: list[dict[str, Any]] = []
    for issue in sorted(children, key=bong_tracker._issue_num):
        facts = _ticket_facts(config, repo_root, parent, issue, by_num)
        number = bong_tracker._issue_num(issue)
        rows.append(
            {
                "number": number,
                "title": issue.get("title", ""),
                "state": facts["state"],
                "worktree": facts["worktree"],
                "failures": _failure_count(state_data, number),
                "action": next_action(facts),
            }
        )
    summary: dict[str, int] = {}
    for row in rows:
        summary[row["action"]] = summary.get(row["action"], 0) + 1
    return {"parent": parent, "tickets": rows, "summary": summary}


def _start_refusal(state: str, touches: list[str]) -> str:
    if state not in START_STATES:
        return f"ticket state is {state}; start-ticket needs ready-for-agent or in-progress"
    if not touches:
        return "ticket has no Touches; add the paths it may change before starting it"
    return ""


def start_ticket(
    config: dict[str, Any], repo_root: Path, parent: int, ticket: int, config_path: str
) -> dict[str, Any]:
    """Create the ticket worktree, set in-progress and return what the worker needs."""
    issue = bong_tracker.ticket_view(config, repo_root, str(ticket))
    touches = bong_tracker._extract_touches_from_issue(issue)
    refusal = _start_refusal(_workflow_state(bong_tracker._extract_labels(issue)), touches)
    if refusal:
        return {"status": "fail", "ticket": ticket, "parent": parent, "reason": refusal}

    bong_worktree.prepare_spec(str(parent), None, config_path, repo_root)
    wt = bong_worktree.create_ticket_worktree(str(parent), str(ticket), repo_root)
    base = {
        "ticket": ticket,
        "parent": parent,
        "title": issue.get("title", ""),
        "worktree_path": wt["worktree_path"],
        "branch": wt["branch"],
    }
    try:
        bong_tracker.ticket_state(config, repo_root, str(ticket), "in-progress")
    except (RuntimeError, ValueError, OSError) as exc:
        return {"status": "fail", "stage": "label", "error": _one_line(exc), **base}

    body = _issue_body(issue)
    return {
        "status": "ok",
        **base,
        "touches": touches,
        "verification": parse_verification(body),
        "acceptance_criteria": parse_acceptance_criteria(body),
        "rules": [],
    }


def _failed_results(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"name": result["name"], "exit": result["exit"], "tail": result["tail"]}
        for result in record["results"]
        if result["exit"] != 0
    ]


def _checks_reason(record: dict[str, Any], failed: list[dict[str, Any]]) -> str:
    if failed:
        return "failed check(s): " + ", ".join(result["name"] for result in failed)
    return str(record.get("reason", "checks did not pass"))


def _gate_fail(
    config: dict[str, Any],
    repo_root: Path,
    state_path: str,
    ticket: int,
    stage: str,
    reason: str,
    **extra: Any,
) -> dict[str, Any]:
    """Record the failure (the label stays in-progress) and return the fail object with the escalation flags."""
    text = _one_line(reason)
    failure = bong_herdr.record_failure(
        config, str(ticket), f"{stage}: {text}", state_path=state_path, repo_root=repo_root
    )
    return {"status": "fail", "ticket": ticket, "stage": stage, "reason": text, **extra, "failure": failure}


def _dirty(wt: Path) -> bool:
    return bool(run_cmd(["git", "status", "--porcelain"], cwd=wt).stdout.strip())


def gate_ticket(
    config: dict[str, Any],
    repo_root: Path,
    parent: int,
    ticket: int,
    config_path: str,
    state_path: str,
) -> dict[str, Any]:
    """Verify Touches, require a commit, run the checks and the issue's Verification; pass sets in-review."""
    issue = bong_tracker.ticket_view(config, repo_root, str(ticket))
    touches = bong_tracker._extract_touches_from_issue(issue)
    verification = parse_verification(_issue_body(issue))
    wt = bong_worktree._ticket_worktree(repo_root, ticket)
    ctx = {"config": config, "repo_root": repo_root, "state_path": state_path, "ticket": ticket}

    if not wt.is_dir():
        reason = f"ticket worktree {wt} does not exist; run start-ticket first"
        return _gate_fail(**ctx, stage="worktree", reason=reason)
    if not touches:
        return _gate_fail(
            **ctx, stage="touches", reason="the issue has no Touches", violations=[], protected_violations=[]
        )
    try:
        bong_worktree.verify_touches(parent, ticket, touches, repo_root)
    except bong_worktree.WorktreeError as err:
        return _gate_fail(
            **ctx,
            stage="touches",
            reason=str(err),
            violations=err.fields["violations"],
            protected_violations=err.fields["protected_violations"],
        )
    if _dirty(wt):
        return _gate_fail(
            **ctx,
            stage="uncommitted",
            reason="ticket worktree has uncommitted changes; commit them, then rerun gate-ticket",
        )

    record = bong_worktree.run_checks(
        parent, ticket, repo_root, config_path=config_path, extra_cmds=[verification] if verification else None
    )
    if record["status"] != "pass":
        failed = _failed_results(record)
        return _gate_fail(**ctx, stage="checks", reason=_checks_reason(record, failed), failed=failed)

    bong_tracker.ticket_state(config, repo_root, str(ticket), "in-review")
    return {
        "status": "pass",
        "ticket": ticket,
        "head_sha": record["head_sha"],
        "evidence_path": record["evidence_path"],
        "review_path": str(review_evidence_path(repo_root, ticket)),
    }


def land_ticket(
    config: dict[str, Any], repo_root: Path, parent: int, ticket: int, config_path: str
) -> dict[str, Any]:
    """Merge the ticket into the spec worktree when its evidence is valid at the current head. Never closes."""
    problems = evidence_problems(repo_root, ticket, ticket_head_sha(repo_root, ticket))
    if problems:
        return {"status": "refused", "ticket": ticket, "problems": problems}
    try:
        return bong_worktree.merge_ticket(str(parent), str(ticket), repo_root, config_path=config_path)
    except bong_worktree.WorktreeError as err:
        return {"status": err.status, "ticket": ticket, "error": str(err), **err.fields}


def _not_closable(repo_root: Path, parent: int, ticket: int) -> str:
    """Why a ticket must not be closed by close-wave; '' when it may be."""
    t_br = bong_worktree._ticket_branch(ticket)
    s_br = bong_worktree._spec_branch(parent)
    if not bong_worktree._branch_exists(repo_root, t_br):
        return f"branch {t_br} does not exist; nothing to verify"
    if not _is_ancestor(repo_root, t_br, s_br):
        return f"branch {t_br} is not merged into {s_br}"
    return "; ".join(evidence_problems(repo_root, ticket, ticket_head_sha(repo_root, ticket)))


def _cleanup_closed(repo_root: Path, parent: int, ticket: int, state_path: str) -> str:
    """Remove the closed ticket's worktree and reset its failures. Returns '' or the error text."""
    error = ""
    try:
        bong_worktree.cleanup_ticket(str(ticket), repo_root, parent_id=str(parent))
    except RuntimeError as exc:
        error = f"closed, but cleanup failed: {_one_line(exc)}"
    bong_herdr.reset_failures(str(ticket), state_path=state_path, repo_root=repo_root)
    return error


def close_wave(
    config: dict[str, Any],
    repo_root: Path,
    parent: int,
    tickets: list[int],
    config_path: str,
    state_path: str,
) -> dict[str, Any]:
    """Run the spec checks once; on pass close each merged ticket with valid evidence, clean up and reset."""
    spec = bong_worktree.run_checks(parent, None, repo_root, config_path=config_path, spec=True)
    if spec["status"] != "pass":
        failed = _failed_results(spec)
        return {"status": "fail", "stage": "spec-checks", "failed": failed, "reason": _checks_reason(spec, failed)}

    closed: list[int] = []
    skipped: list[dict[str, Any]] = []
    close_errors: list[dict[str, Any]] = []
    comment_tail = f"spec checks pass at {spec['head_sha'][:12]}."
    for ticket in tickets:
        reason = _not_closable(repo_root, parent, ticket)
        if reason:
            skipped.append({"ticket": ticket, "reason": reason})
            continue
        comment = f"Closed by close-wave: ticket head {ticket_head_sha(repo_root, ticket)[:12]}, {comment_tail}"
        try:
            bong_tracker.ticket_close(config, repo_root, str(ticket), True, comment_text=comment)
        except (RuntimeError, ValueError, OSError) as exc:
            close_errors.append({"ticket": ticket, "error": f"close failed: {_one_line(exc)}"})
            continue
        closed.append(ticket)
        cleanup_error = _cleanup_closed(repo_root, parent, ticket, state_path)
        if cleanup_error:
            close_errors.append({"ticket": ticket, "error": cleanup_error})

    status = "ok" if not skipped and not close_errors else "partial"
    return {
        "status": status,
        "closed": closed,
        "skipped": skipped,
        "close_errors": close_errors,
        "spec_checks": "pass",
    }


def release_ticket(config: dict[str, Any], repo_root: Path, ticket: int, to: str, reason: str | None) -> dict[str, Any]:
    """Move a stuck ticket to ready-for-agent or blocked. The worktree and branch stay."""
    bong_tracker.ticket_state(config, repo_root, str(ticket), to)
    if reason:
        bong_tracker.ticket_comment(config, repo_root, str(ticket), reason)
    return {"status": "ok", "ticket": ticket, "state": to}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="bong-skills composite workflow commands")
    add_common_args(parser)
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to .bong/config.json")
    parser.add_argument("--state", default=DEFAULT_STATE_PATH, help="Path to .bong/state.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pre = sub.add_parser("preflight", help="Check scripts version, config, remote, tracker auth and Herdr")
    p_pre.add_argument("--need", type=int, required=True, help="Scripts version the calling skill needs")

    p_res = sub.add_parser("resume", help="One suggested action per open child ticket of a parent")
    p_res.add_argument("--parent", required=True, help="Parent spec issue number")

    for name, help_text in (
        ("start-ticket", "Create the ticket worktree, set in-progress and return the worker brief"),
        ("gate-ticket", "Check Touches, a clean commit and the checks; pass sets in-review"),
        ("land-ticket", "Merge a ticket with valid evidence into the spec worktree (never closes)"),
    ):
        p_ticket = sub.add_parser(name, help=help_text)
        p_ticket.add_argument("parent", help="Parent spec issue number")
        p_ticket.add_argument("ticket", help="Child ticket issue number")

    p_close = sub.add_parser("close-wave", help="Run the spec checks, then close the merged tickets")
    p_close.add_argument("parent", help="Parent spec issue number")
    p_close.add_argument("tickets", nargs="+", help="Child ticket issue numbers of the wave")

    p_rel = sub.add_parser("release-ticket", help="Move a stuck ticket to ready-for-agent or blocked")
    p_rel.add_argument("ticket", help="Child ticket issue number")
    p_rel.add_argument("--to", required=True, choices=["ready-for-agent", "blocked"])
    p_rel.add_argument("--reason", default=None, help="Comment to post on the ticket")
    return parser


def _run(args: argparse.Namespace, repo_root: Path) -> dict[str, Any]:
    if args.command == "preflight":
        return preflight(args.need, args.config, repo_root)
    config = _load_valid_config(args.config, repo_root)
    if args.command == "release-ticket":
        return release_ticket(config, repo_root, _num(args.ticket), args.to, args.reason)
    parent = _num(args.parent)
    if args.command == "resume":
        return resume(config, repo_root, parent, args.state)
    if args.command == "close-wave":
        tickets = [_num(item) for item in args.tickets]
        return close_wave(config, repo_root, parent, tickets, args.config, args.state)
    ticket = _num(args.ticket)
    if args.command == "start-ticket":
        return start_ticket(config, repo_root, parent, ticket, args.config)
    if args.command == "gate-ticket":
        return gate_ticket(config, repo_root, parent, ticket, args.config, args.state)
    return land_ticket(config, repo_root, parent, ticket, args.config)


def _exit_code(out: dict[str, Any]) -> int:
    """The one place that maps a result to an exit code: only ok, pass and merged succeed."""
    return 0 if out.get("status", "ok") in OK_STATUSES else 1


def _error_payload(exc: Exception) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": str(exc)}
    if isinstance(exc, bong_worktree.WorktreeError):
        payload["status"] = exc.status
        payload.update(exc.fields)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = find_repo_root()
    try:
        out = _run(args, repo_root)
    except Exception as exc:
        print(json.dumps(_error_payload(exc), separators=(",", ":"), ensure_ascii=False), file=sys.stderr)
        return 1
    emit(out, pretty=args.pretty)
    return _exit_code(out)


if __name__ == "__main__":
    raise SystemExit(main())
