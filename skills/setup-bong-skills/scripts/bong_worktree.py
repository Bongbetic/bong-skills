#!/usr/bin/env python3
"""Git worktree manager for conflict-free parallel wave execution."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from bong_common import (
    DEFAULT_CONFIG_PATH,
    find_repo_root,
    load_config,
    pattern_matches_file,
    run_cmd,
)


def _spec_branch(parent_id: str | int) -> str:
    return f"bong/spec-{str(parent_id).lstrip('#')}"


def _ticket_branch(ticket_id: str | int) -> str:
    return f"bong/ticket-{str(ticket_id).lstrip('#')}"


def _ticket_worktree(repo_root: Path, ticket_id: str | int) -> Path:
    return repo_root / ".bong" / "worktrees" / f"ticket-{str(ticket_id).lstrip('#')}"


def _spec_worktree(repo_root: Path, parent_id: str | int) -> Path:
    return repo_root / ".bong" / "worktrees" / f"spec-{str(parent_id).lstrip('#')}"


def _branch_exists(repo_root: Path, branch: str) -> bool:
    proc = run_cmd(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=repo_root, check=False)
    return proc.returncode == 0


def _default_base_branch(repo_root: Path, config_path: str) -> str:
    try:
        cfg = load_config(config_path, repo_root=repo_root)
        branch = str((cfg.get("remote") or {}).get("branch", "")).strip()
        if branch and _branch_exists(repo_root, branch):
            return branch
    except FileNotFoundError:
        pass
    proc = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, check=False)
    cur = proc.stdout.strip() if proc.returncode == 0 else "HEAD"
    return cur or "HEAD"


def prepare_spec(parent_id: str, base_branch: str | None, config_path: str, repo_root: Path) -> dict[str, Any]:
    """Create integration branch bong/spec-<parent_id> if missing."""
    branch = _spec_branch(parent_id)
    if _branch_exists(repo_root, branch):
        return {"parent_id": str(parent_id).lstrip("#"), "branch": branch, "status": "existing"}

    base = base_branch or _default_base_branch(repo_root, config_path)
    run_cmd(["git", "branch", branch, base], cwd=repo_root)
    return {"parent_id": str(parent_id).lstrip("#"), "branch": branch, "base": base, "status": "created"}


def create_ticket_worktree(parent_id: str, ticket_id: str, repo_root: Path) -> dict[str, Any]:
    """Create isolated worktree .bong/worktrees/ticket-<id> branched from bong/spec-<parent>."""
    spec_br = _spec_branch(parent_id)
    if not _branch_exists(repo_root, spec_br):
        raise RuntimeError(f"Spec integration branch '{spec_br}' missing; run prepare-spec first.")

    tid = str(ticket_id).lstrip("#")
    t_br = _ticket_branch(tid)
    wt_path = _ticket_worktree(repo_root, tid)

    if wt_path.exists():
        return {
            "parent_id": str(parent_id).lstrip("#"),
            "ticket_id": tid,
            "branch": t_br,
            "worktree_path": str(wt_path),
            "status": "existing",
        }

    wt_path.parent.mkdir(parents=True, exist_ok=True)
    if _branch_exists(repo_root, t_br):
        run_cmd(["git", "worktree", "add", str(wt_path), t_br], cwd=repo_root)
    else:
        run_cmd(["git", "worktree", "add", "-b", t_br, str(wt_path), spec_br], cwd=repo_root)

    return {
        "parent_id": str(parent_id).lstrip("#"),
        "ticket_id": tid,
        "branch": t_br,
        "worktree_path": str(wt_path),
        "status": "created",
    }


def verify_touches(
    parent_id: str,
    ticket_id: str,
    touches: list[str],
    repo_root: Path,
) -> dict[str, Any]:
    """Verify all committed + uncommitted changes in ticket branch/worktree match Touches."""
    if not touches:
        raise ValueError("Provide at least one --touches pattern to verify.")

    spec_br = _spec_branch(parent_id)
    tid = str(ticket_id).lstrip("#")
    t_br = _ticket_branch(tid)
    wt_path = _ticket_worktree(repo_root, tid)

    diff_proc = run_cmd(["git", "diff", "--name-only", f"{spec_br}...{t_br}"], cwd=repo_root)
    changed_files = [line.strip() for line in diff_proc.stdout.splitlines() if line.strip()]

    if wt_path.exists():
        st_proc = run_cmd(["git", "status", "--porcelain"], cwd=wt_path)
        for line in st_proc.stdout.splitlines():
            if len(line) > 3:
                path_part = line[3:].strip()
                if " -> " in path_part:
                    path_part = path_part.split(" -> ", 1)[1].strip()
                if path_part and path_part not in changed_files:
                    changed_files.append(path_part)

    violations = [
        f for f in changed_files if not any(pattern_matches_file(pat, f) for pat in touches)
    ]
    if violations:
        raise RuntimeError(
            f"Ticket #{tid} modified files outside declared Touches ({', '.join(touches)}): "
            + ", ".join(violations)
        )

    return {
        "ticket_id": tid,
        "touches": touches,
        "changed_files": changed_files,
        "violations": [],
        "status": "ok",
    }


def merge_ticket(parent_id: str, ticket_id: str, repo_root: Path) -> dict[str, Any]:
    """Merge clean ticket branch into bong/spec-<parent_id>."""
    spec_br = _spec_branch(parent_id)
    tid = str(ticket_id).lstrip("#")
    t_br = _ticket_branch(tid)
    wt_path = _ticket_worktree(repo_root, tid)

    if wt_path.exists():
        dirty_wt = run_cmd(["git", "status", "--porcelain"], cwd=wt_path).stdout.strip()
        if dirty_wt:
            raise RuntimeError(
                f"Ticket worktree {wt_path} has uncommitted changes; commit or discard before merge."
            )

    spec_wt = _spec_worktree(repo_root, parent_id)
    if spec_wt.exists():
        merge_cwd = spec_wt
    else:
        # Check which worktree (if any) currently has spec_br checked out, or if main repo is clean.
        cur_branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root).stdout.strip()
        main_dirty = run_cmd(["git", "status", "--porcelain"], cwd=repo_root).stdout.strip()
        if cur_branch == spec_br and not main_dirty:
            merge_cwd = repo_root
        elif not main_dirty:
            run_cmd(["git", "checkout", spec_br], cwd=repo_root)
            merge_cwd = repo_root
        else:
            spec_wt.parent.mkdir(parents=True, exist_ok=True)
            run_cmd(["git", "worktree", "add", str(spec_wt), spec_br], cwd=repo_root)
            merge_cwd = spec_wt

    merge_proc = run_cmd(
        ["git", "merge", "--no-ff", "--no-edit", t_br, "-m", f"Merge ticket #{tid} into {spec_br}"],
        cwd=merge_cwd,
        check=False,
    )
    if merge_proc.returncode != 0:
        conflict_files = run_cmd(
            ["git", "diff", "--name-only", "--diff-filter=U"],
            cwd=merge_cwd,
            check=False,
        ).stdout.splitlines()
        run_cmd(["git", "merge", "--abort"], cwd=merge_cwd, check=False)
        detail = (merge_proc.stderr or merge_proc.stdout or "").strip()
        raise RuntimeError(
            f"Merge conflict merging {t_br} into {spec_br}. Conflicting files: "
            f"{', '.join(conflict_files) or 'unknown'}\n{detail}"
        )

    return {
        "parent_id": str(parent_id).lstrip("#"),
        "ticket_id": tid,
        "merged_branch": t_br,
        "target_branch": spec_br,
        "merge_cwd": str(merge_cwd),
        "status": "merged",
    }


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
) -> dict[str, Any]:
    """Remove ticket worktree and delete ticket branch once merged into spec or HEAD."""
    tid = str(ticket_id).lstrip("#")
    wt_path = _ticket_worktree(repo_root, tid)
    t_br = _ticket_branch(tid)

    removed_wt = False
    if wt_path.exists():
        cmd = ["git", "worktree", "remove"]
        if force:
            cmd.append("--force")
        cmd.append(str(wt_path))
        run_cmd(cmd, cwd=repo_root)
        removed_wt = True

    deleted_branch = False
    if _branch_exists(repo_root, t_br):
        if not force and not _is_branch_merged(repo_root, t_br, parent_id=parent_id):
            raise RuntimeError(f"Could not delete branch {t_br}: not merged into spec branch or HEAD (use --force).")
        run_cmd(["git", "branch", "-D", t_br], cwd=repo_root)
        deleted_branch = True

    return {
        "ticket_id": tid,
        "worktree_removed": removed_wt,
        "branch_deleted": deleted_branch,
    }


def cleanup_spec(parent_id: str, repo_root: Path, force: bool = False) -> dict[str, Any]:
    """Remove temporary spec worktree (keeps bong/spec-<parent> branch for final PR)."""
    spec_wt = _spec_worktree(repo_root, parent_id)
    removed = False
    if spec_wt.exists():
        cmd = ["git", "worktree", "remove"]
        if force:
            cmd.append("--force")
        cmd.append(str(spec_wt))
        run_cmd(cmd, cwd=repo_root)
        removed = True
    return {"parent_id": str(parent_id).lstrip("#"), "spec_worktree_removed": removed}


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

    wt_prefix = str((repo_root / ".bong" / "worktrees").resolve())
    bong_worktrees = [
        e for e in entries if str(Path(e.get("worktree", "")).resolve()).startswith(wt_prefix)
    ]
    return {"worktrees": bong_worktrees, "all_worktree_count": len(entries)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="bong-skills isolated git worktree manager")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to .bong/config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare-spec", help="Create or ensure bong/spec-<parent_id> branch")
    p_prep.add_argument("parent_id", help="Parent spec issue number")
    p_prep.add_argument("--base", default=None, help="Base branch (defaults to config.remote.branch or HEAD)")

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
    p_clns.add_argument("--force", action="store_true", help="Force removal")

    sub.add_parser("status", help="List active .bong/worktrees entries")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = find_repo_root()
    try:
        if args.command == "prepare-spec":
            out = prepare_spec(args.parent_id, args.base, args.config, repo_root)
        elif args.command == "create-ticket":
            out = create_ticket_worktree(args.parent_id, args.ticket_id, repo_root)
        elif args.command == "verify-touches":
            out = verify_touches(args.parent_id, args.ticket_id, args.touches, repo_root)
        elif args.command == "merge-ticket":
            out = merge_ticket(args.parent_id, args.ticket_id, repo_root)
        elif args.command == "cleanup":
            out = cleanup_ticket(args.ticket_id, repo_root, parent_id=args.parent, force=args.force)
        elif args.command == "cleanup-spec":
            out = cleanup_spec(args.parent_id, repo_root, force=args.force)
        elif args.command == "status":
            out = list_worktree_status(repo_root)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2

        print(json.dumps(out, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
