# Herdr dispatch

Read only in `herdr` mode. Per ticket `<T>`:

```bash
python3 .bong/scripts/bong_herdr.py spawn worker --name worker-<T> --cwd <worktree_path>
python3 .bong/scripts/bong_herdr.py ask worker-<T> --cwd <worktree_path> --prompt-file <brief file> --handoff <handoff_path>
```

`<handoff_path>` is the `handoff_path` that `start-ticket` returned; it is absolute, so the worker's own working directory does not matter.

What gates a launch. `spawn` starts a harness only when all of these hold; otherwise it exits `1` before any pane is split or recorded:
- `runtime.mode` is `herdr`. In `subagents` and `single` mode `spawn` is refused: the work runs on the host model and no harness is launched.
- `HERDR_ENV` is `1`, and the role is configured (the Advisor only when `roles.advisor.enabled` is `true`).
- The role's `agent` has a verified flag mapping for any `model` or `effort` it sets: `claude`, `codex`, `pi`. `opencode` is known but has neither flag on the command Herdr starts, so its `model` and `effort` are `dropped`; pass a flag it needs through `extra_args`. Any other harness may set only `extra_args` (config validation refuses the rest in `herdr` mode).
- The `agent` binary is on PATH (`herdr agent start --kind` runs the executable of that name).
- For a `worker`: no other tracked worker for the same worktree is live or unverified, whatever its pane name (reuse it with its `--name`, or confirm its writer stopped and `stop --name <it>` first). Reviewer and researcher panes are not counted.
- For a `worker` in a ticket worktree: the ticket is not at the human-escalation point, unless the user's approval is recorded (`references/escalation.md`, Human escalation). The error has `"status": "human_decision_required"` and a `decision` object. `ask` refuses to brief that worker the same way; `observe` is never refused.

`preflight` prints a `runtime` block: per role, the exact `flags` `spawn` passes, any `dropped` setting (for example `model` and `effort` on `opencode`) and `binary_on_path`. A `reviewer` entry has `inherited` and `settings_from`. `"inherited": false` (`roles.reviewer` set): the review always runs in a `spawn reviewer` pane, with the flags shown. `"inherited": true`: the review runs in a host reviewer subagent on your model (`"applied": false`, `"runs_on": "host"`), and `fallback_pane` shows the `roles.worker` settings a reviewer pane would use when you have no subagents. A `spawned` result repeats `flags` and `dropped`, and gives `run_id` and `dispatch_record`; when the record could not be written it adds `"dispatch_record_written": false` and `dispatch_record_error` (the agent did start; the start error of an unconfirmed pane carries the same two fields). The orchestrator entry is only what `spawn orchestrator` would run; your running session keeps its own model.

Dispatch record: each new pane gets `.bong/handoffs/ticket-<T>-dispatch-<run_id>.json` (`dispatch-<run_id>.json` when no ticket is known from the worktree or a `<role>-<T>` name). It holds the requested settings, the exact `argv`, the harness `binary` and `version` (`unknown` when it cannot be read), the timestamp, `start` (`confirmed` or `unconfirmed`) and `effective`, whose `model` and `effort` are `unverified`: Herdr confirms that the agent started, not which model it runs. Never report the requested model as the one used.

Unavailable route: the error JSON has `"route": "unavailable"`, a `reason` (`unknown_harness_settings`, `binary_missing` or `start_failed`) and `"next_action": "ask_user"`. Never substitute another harness or model. `start_unconfirmed` (a worker or reviewer whose start could not be confirmed; its pane is kept and tracked, and the agent may be running) has `"route": "unconfirmed"` and `"next_action": "observe_pane"`: run `observe <name>` first and ask the user only if the agent did not start. Record the question and the answer with `decision-open` and `decision-answer` (`.bong/refs/human-decisions.md`), key `route-<T>`, revision `<reason>-<role>`.

- One pane name per ticket: `worker-<T>`. `spawn` records the pane before starting the agent. A matching live worker is `reused`; mismatched identities and uncertain lookups leave the tracked pane alone.
- Run a wave's `ask` calls at the same time when the host allows.
- After a restart, timeout or uncertain start, run `python3 .bong/scripts/bong_herdr.py observe worker-<T> --cwd <worktree_path>`. It reads the tracked worker without sending input. Repeating `ask` observes a recorded attempt.
- `ask` and `observe` statuses (`spawn` and `ask` exit `1` on `failed` or `unknown`; `observe` is read-only and exits `0`):
  - `ready`: no prompt recorded. Send the initial brief.
  - `working`: keep observing. The default wait is `runtime.worker_timeout_ms`; `--timeout <ms>` overrides it.
  - `blocked`: read `terminal_output`, ask the user, never approve blindly. Observe after the dialog is resolved.
  - `ok`: read the current handoff. Its contents or mtime must advance past the file present before the prompt.
  - `failed`: the pane is gone or an acknowledged attempt settled without a current handoff. Record the failure once with `record-failure <T> --reason "<reason>"`, then SKILL step 10. For a confirmed missing pane, `stop --name worker-<T>` clears the registration before a replacement.
  - `unknown`: inspect the tracked pane and observe again. A timeout or failed lookup can leave the submission unconfirmed. Resolve the ambiguity before replacing a pane or retrying. Once confirmed `idle` or `done`, `ask worker-<T> --cwd <worktree_path> --prompt-file <brief file> --handoff <handoff_path> --retry --force` re-briefs an unconfirmed attempt (refused for `working`, `blocked`, `missing`, or `unknown` lifecycles).
- Re-brief a settled worker by adding `--retry` to `ask`. Keep the same name and worktree.
- Researcher (read-only), before a worker on an unfamiliar module: `spawn researcher --name researcher-<T> --cwd <worktree_path>`, then `ask researcher-<T> --prompt-file <file> --handoff <absolute path to the main checkout>/.bong/handoffs/ticket-<T>-context.md`.
- Review. With `roles.reviewer` set, the review always runs in a pane, so the configured harness really runs: `python3 .bong/scripts/bong_herdr.py spawn reviewer --name reviewer-<T> --cwd <main checkout>`. If that `spawn` is refused or the route is unavailable, ask the user; never review in a host subagent instead. Without `roles.reviewer`, the review runs in a host reviewer subagent on your model (record it with `record-host-run <T> --role reviewer`, `references/decisions.md`); only with no subagents start the same pane, which then uses the worker's settings. A reviewer pane is tracked like a worker's (`observe`, `--retry`). A reviewer that is `failed` or gone is not a ticket failure: do not run `record-failure`; `stop --name reviewer-<T>` and spawn a new reviewer. Only a `BLOCKED` verdict counts (SKILL step 7). Send the review request with the parent and ticket IDs, `head_sha`, `review_path`, `review_rules`, `review_context` and `review_lenses` (empty for a standard review; a deep review applies each lens) using `ask reviewer-<T> --cwd <main checkout> --prompt-file <file> --handoff <review_path>`. After the verdict, run `stop --name reviewer-<T>`.
- Landed ticket: `python3 .bong/scripts/bong_herdr.py stop --name worker-<T>`. End of spec (SKILL step 11): `python3 .bong/scripts/bong_herdr.py stop --all`. Exit 1: a pane did not close; tell the user which (`failed` list). After confirming a stale pane from another Herdr session or replaced terminal is gone, drop its registration without closing an unverified pane via `python3 .bong/scripts/bong_herdr.py stop --name worker-<T> --forget` (or `stop --all --forget`).
- `python3 .bong/scripts/bong_herdr.py status` lists panes and failure counts.
