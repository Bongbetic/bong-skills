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
- The role's `agent` has a verified flag mapping for any `model` or `effort` it sets: `claude`, `codex`, `opencode`. Any other harness may set only `extra_args` (config validation refuses the rest in `herdr` mode).
- The `agent` binary is on PATH (`herdr agent start --kind` runs the executable of that name).

`preflight` prints a `runtime` block: per role, the exact `flags` `spawn` passes, any `dropped` setting (for example `effort` on `opencode`, which has no effort flag) and `binary_on_path`. A `spawned` result repeats `flags` and `dropped`. The orchestrator entry is only what `spawn orchestrator` would run; your running session keeps its own model.

Unavailable route: the error JSON has `"route": "unavailable"`, a `reason` (`unknown_harness_settings`, `binary_missing` or `start_failed`) and `"next_action": "ask_user"`. Never substitute another harness or model. `start_unconfirmed` (a worker whose start could not be confirmed; its pane is kept and tracked) has `"next_action": "observe_pane"`: run `observe worker-<T>` first and ask the user only if the agent did not start. Record the question and the answer with `decision-open` and `decision-answer` (`.bong/refs/human-decisions.md`), key `route-<T>`, revision `<reason>-<role>`.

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
- The review runs in a reviewer subagent. With no subagents, start a new pane with `python3 .bong/scripts/bong_herdr.py spawn worker --name reviewer-<T> --cwd <main checkout>`. Send the review request with the parent and ticket IDs, `head_sha`, `review_path`, `review_rules` and `review_context` using `ask reviewer-<T> --cwd <main checkout> --prompt-file <file> --handoff <review_path>`. After the verdict, run `stop --name reviewer-<T>`.
- Landed ticket: `python3 .bong/scripts/bong_herdr.py stop --name worker-<T>`. End of spec (SKILL step 11): `python3 .bong/scripts/bong_herdr.py stop --all`. Exit 1: a pane did not close; tell the user which (`failed` list). After confirming a stale pane from another Herdr session or replaced terminal is gone, drop its registration without closing an unverified pane via `python3 .bong/scripts/bong_herdr.py stop --name worker-<T> --forget` (or `stop --all --forget`).
- `python3 .bong/scripts/bong_herdr.py status` lists panes and failure counts.
