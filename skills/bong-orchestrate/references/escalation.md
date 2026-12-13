# Advisor and human escalation

## Advisor (`advisor_required: true`)

1. Save the failure output to `.bong/handoffs/ticket-<T>-failures.log`.
2. `python3 .bong/scripts/bong_herdr.py escalate <T> --log-file .bong/handoffs/ticket-<T>-failures.log`
3. In every result, check `human_escalation_required`, then `status`:
   - `escalated` (Herdr mode, answered): the Advisor wrote `.bong/handoffs/ticket-<T>-advisor.md`.
   - `brief_ready` (`subagents` or `single`): in `subagents`, start an Advisor subagent on `.bong/handoffs/ticket-<T>-advisor-brief.md`, applying only explicitly opted-in native overrides via `.bong/refs/host-tools.md`; Herdr role fields are unused. In `single`, ask the user to arrange an independent Advisor session or disable the Advisor. The Advisor writes `.bong/handoffs/ticket-<T>-advisor.md`. Wait for it.
   - `blocked` or `timeout` (Herdr mode, not answered): `response` holds the pane output (`terminal_output` or `tail`). For `blocked`, read it, ask the user, never approve it blindly. Then run step 2 once more; the second such result sets `human_escalation_required`.
   - `error` (exit 1, Herdr mode): the Advisor's agent could not be started or prompted; it counts as unanswered. Run step 2 once more, as for `blocked` and `timeout`. A failed start also carries `"route": "unavailable"` and `"next_action": "ask_user"`: if the retry fails the same way, ask the user; never switch to another harness or model.
   - Exit 1 with an `error` message and no `status` (for example Herdr not running, or the pane name in use): nothing was counted. Fix what the message says, or stop and show the user the message. With `"route": "unavailable"` (the Advisor's harness cannot run as configured), ask the user as `references/herdr.md` describes; never switch to another harness or model.
   - `already_consulted` (exit 1): one consultation per ticket. Go on with the worker. Use `--force` only when the user asks for a second opinion.
   - `human_escalation_required` true: the Human escalation section.
4. Once the Advisor has answered (`escalated`, or its file exists): `python3 .bong/scripts/bong_tracker.py ticket-label <T> --add advisor-consulted`, send the worker the Advisor's plan, and go back to the gate (SKILL step 6).
5. After the consultation the worker gets `roles.advisor.max_post_advisor_retries` more attempts (default 2); then `human_escalation_required` is true.

## Human escalation (`human_escalation_required: true`)

The scripts enforce this point. Until the user's answer is recorded, `start-ticket` and `gate-ticket` fail with `"stage": "human-decision"` (no `failure` object; nothing is recorded), `land-ticket` returns `"status": "refused"` with `"stage": "human-decision"` (nothing is merged), and `spawn worker`, `ask` (a new brief to the ticket's worker), `record-host-run --role worker` and `reset-failures` exit 1 with `"status": "human_decision_required"`. A `resume` row that would say `land` says `human` with a `note`. `observe`, and `record-host-run` for the Advisor or a reviewer, still work. Each refusal carries the `decision` object for step 2.

What no script can stop: in `subagents` mode the worker is a host subagent, and sending it another brief calls no script; in `single` mode you are the worker, and another attempt calls no script either. So never re-brief a worker, or work on the ticket yourself, at this point. If you did, `record-host-run` will not record a new worker subagent (only after the host has started it), and `gate-ticket` refuses the result before any check runs, so that work cannot reach review or landing through the gate until the user answers. A failure you never record with `record-failure` never counts toward the cap.

1. `python3 .bong/scripts/bong_flow.py release-ticket <T> --to blocked --reason "<last failure>"`. Keep the worktree.
2. Take `key` (`escalation-<T>`), `revision` and `question` from the `decision` object of the last `record-failure`, `gate-ticket` `failure`, `escalate` result or refusal, or of the ticket's `resume` row (in a new session; `"approved": true` there means the answer is already recorded). Open it before asking: `python3 .bong/scripts/bong_flow.py decision-open <N> <key> <revision> --question "<question>"` (`.bong/refs/human-decisions.md`).
3. Stop and ask the user (question tool): Retry, Release or Abandon. Record the answer with `decision-answer <N> <key> <revision> --id <decision-id>`: `--answer approve` for Retry or Release, `--answer reject` for Abandon.
   - Retry: `python3 .bong/scripts/bong_herdr.py reset-failures <T>`, then the Release command, then SKILL step 3.
   - Release: `python3 .bong/scripts/bong_flow.py release-ticket <T> --to ready-for-agent`, for a later session. The failures stay; the approval lets `start-ticket` and the worker run until the next failure, which needs a new decision.
   - Abandon: the ticket stays `blocked` for the user to decide; the scripts keep refusing it.

The revision covers one escalation only: a new failure, or a reset followed by new failures, gives a new revision and needs a new answer. A gate that fails, or a landing refused, with stage `human-decision` is this section: follow it from step 1, and gate or land again only after Retry or Release.
