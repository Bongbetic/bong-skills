---
name: bong-orchestrate
description: Use when a parent spec issue with child tickets exists and the user wants it executed, continued or finished.
---

# bong-orchestrate

`<N>` parent issue, `<T>` ticket.

1. Preflight: `python3 .bong/scripts/bong_flow.py preflight --need 2`. Missing script or `fail`: show `detail`, tell the user to run `setup-bong-skills`, stop. No parent `<N>`: stop; point to `bong-plan`.

2. Resume: `python3 .bong/scripts/bong_flow.py resume --parent <N>`. One host task per row (`.bong/refs/protocol.md`). Finish in-flight work first. By `action`:
   - `gate` step 6; `review` step 7; `land` step 8; `close` step 9; `human` step 3; `wait` nothing.
   - `dispatch`: `ready-for-agent` goes to step 3; `in-progress` or `in-review` to step 4, with the review Blockers or last failure.
   - `release`: `python3 .bong/scripts/bong_flow.py release-ticket <T> --to ready-for-agent`.

3. Wave: `python3 .bong/scripts/bong_tracker.py ready-wave --parent <N>`. Start only `wave` tickets.
   - `all_children_closed`: step 11. `stalled`: stop; report each open ticket's blocker.
   - `needs_human`: pause on `needs-human`; never do its steps. `prototype` goes to `bong-prototype`. Else show the user its steps and check; when done and the check passes: `python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --no-evidence "<what the user did>"` (only close outside step 9).
   - `needs_grilling`: run `bong-triage`.

4. Start: `python3 .bong/scripts/bong_flow.py start-ticket <N> <T>` per wave ticket (rerun for an in-flight brief). `status` not `ok`: do what `error` or `reason` says; no dispatch. Worker brief, from the result only:
   - work in `worktree_path` inside `touches`; `body`, `acceptance_criteria`, `verification`;
   - paste each `rules` text into every worker brief;
   - `docs/principles.md` by id; `docs/design.md` for UI; `docs/context.md` decisions that apply;
   - failing test first; commit when `verification` passes; write the summary to `handoff_path`;
   - never ask the user, edit issues, labels or the task list; if it cannot be done within `touches` or without breaking a rule: say so in the summary and stop.
   Unknown library or module: read-only Researcher first, handoff at the absolute main-checkout path of `.bong/handoffs/ticket-<T>-context.md` (`.bong/refs/context7.md`).
   Rule conflict: `python3 .bong/scripts/bong_tracker.py ticket-state <T> needs-grilling` (only the user changes rules). Touches too narrow: ask the user; on yes, edit the issue, then `start-ticket <N> <T> --refresh`.

5. Dispatch by `runtime.mode`: `herdr` read `references/herdr.md`; `subagents` one worker subagent per ticket, in parallel, with `roles.worker` model and effort; `single` do the tickets yourself, serially. Worker timeout or no summary: `python3 .bong/scripts/bong_herdr.py record-failure <T> --reason "<reason>"`, then step 10. Worker blocked on a dialog: read it, ask the user; never approve it blindly.

6. Gate: `python3 .bong/scripts/bong_flow.py gate-ticket <N> <T>`.
   - `pass`: step 7 with `head_sha`, `review_path`, `review_rules`.
   - `ticket-changed` (no failure recorded): Touches or Verification changed. Ask the user; then `start-ticket <N> <T> --refresh`, or restore the issue.
   - `fail`: send `stage`, `reason`, `failed` tails to the worker; step 10 on `failure`; gate after the fix.
   - All checks `none` and no Verification: ask the user for a command for the Verification line, then `start-ticket <N> <T> --refresh`.

7. Review in a fresh context: `bong-review` in a subagent that saw none of the worker's context (`herdr` without subagents: a new pane, `references/herdr.md`); never in the worker or yourself. Pass `<N>`, `<T>`, `head_sha`, `review_path`, `review_rules`.
   - `PASS`: step 8.
   - `BLOCKED`: `record-failure <T> --reason "review: <first blocker>"`; `ticket-state <T> in-progress`; Blockers to the worker; step 10; step 6 after the fix.

8. Land: `python3 .bong/scripts/bong_flow.py land-ticket <N> <T>`.
   - `merged`: step 9. `refused`: do what `problems` say.
   - `conflict`: the worker merges `bong/spec-<N>` into the ticket branch and resolves it; then step 6.
   - `head_moved`: step 6 (no merge needed).
   - Other status: stop; show the user `error`.

9. Close the wave when every ticket is merged or parked: `python3 .bong/scripts/bong_flow.py close-wave <N> <T> [<T> ...]` (the merged tickets). All checks `none`: add `--cmd "<spec End-to-End command>"`.
   - `fail`: nothing closed. Fix on the spec branch in `.bong/worktrees/spec-<N>`, commit, rerun. Stage `rules`: the user fixes `docs/rules.md`.
   - `partial`: handle each `skipped` and `close_errors` entry.
   - `ok` (or `partial`, handled): sync `docs/context.md` (modules, boundaries, decisions, Active Focus; under 100 lines); then step 3.

10. Failures: read the `failure` object or `record-failure` output. `advisor_required` or `human_escalation_required`: read `references/escalation.md`. On human escalation, stop and ask the user: Retry, Release or Abandon. Neither: send the failure to the worker and try again.

11. Finish when `all_children_closed`: `python3 .bong/scripts/bong_worktree.py run-checks <N> --spec` (e2e included) and the spec's End-to-End Verification. Fix failures on the spec branch (step 9) or make tickets. Prune finished detail from `docs/context.md`, keeping architecture, ADRs, gotchas. Ask the user before publishing, then `python3 .bong/scripts/bong_tracker.py finish-spec <N>` (opens the PR, labels the parent `awaiting-merge`). In `herdr` mode, stop the panes (`references/herdr.md`). The parent stays open; a person merges the PR; never merge or close the parent. Last: `python3 .bong/scripts/bong_worktree.py cleanup-spec <N>`.

## Always

- Run every script from the main checkout, never from a worktree.
- Only you ask the user and write the task list (`.bong/refs/protocol.md`).
- The tracker label wins over the task list.
- After `start-ticket <N> <T> --refresh`, steps 6 and 7 run again.
