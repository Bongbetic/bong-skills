# Advisor and human escalation

## Advisor

Read when a failure result has `advisor_required: true`.

1. Save the exact failure output to `.bong/handoffs/ticket-<T>-failures.log`.
2. `python3 .bong/scripts/bong_herdr.py escalate <T> --log-file .bong/handoffs/ticket-<T>-failures.log`
3. Check `human_escalation_required` in every result, then `status`:
   - `escalated` (Herdr mode, answered): the Advisor wrote `.bong/handoffs/ticket-<T>-advisor.md`.
   - `brief_ready` (`subagents` or `single`): start an Advisor subagent with `roles.advisor` model and effort on `.bong/handoffs/ticket-<T>-advisor-brief.md`. It writes `.bong/handoffs/ticket-<T>-advisor.md`. Wait for that file.
   - `blocked` or `timeout` (Herdr mode, not answered): `response` holds the pane output (`terminal_output` or `tail`). For `blocked`, read it, ask the user, never approve it blindly. Then run step 2 once more. The second such result sets `human_escalation_required`.
   - `error` (exit 1, Herdr mode, a spawn or prompt failed): `error` says why; there is no pane output to read. Run step 2 once more, as for `blocked` and `timeout`.
   - `already_consulted` (exit 1): one consultation per ticket. Go on with the worker. Use `--force` only when the user asks for a second opinion.
   - `human_escalation_required` true: the Human escalation section.
4. Once the Advisor has answered (`escalated`, or its file exists): `python3 .bong/scripts/bong_tracker.py ticket-label <T> --add advisor-consulted`, send the worker the Advisor's plan, and go back to the gate (SKILL step 6).
5. After the consultation the worker has `roles.advisor.max_post_advisor_retries` more attempts (default 2). Then `human_escalation_required` is true.

## Human escalation

Read when a result has `human_escalation_required: true`.

1. `python3 .bong/scripts/bong_flow.py release-ticket <T> --to blocked --reason "<last failure>"`. Keep the worktree.
2. Stop and ask the user through the question tool: Retry, Release or Abandon.
   - Retry: `python3 .bong/scripts/bong_herdr.py reset-failures <T>`, then `python3 .bong/scripts/bong_flow.py release-ticket <T> --to ready-for-agent`, then SKILL step 3.
   - Release: `python3 .bong/scripts/bong_flow.py release-ticket <T> --to ready-for-agent`, for a later session.
   - Abandon: the ticket stays `blocked` for the user to decide.
