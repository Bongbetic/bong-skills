# Herdr dispatch

Read only in `herdr` mode. Per ticket `<T>`:

```bash
python3 .bong/scripts/bong_herdr.py spawn worker --name worker-<T> --cwd <worktree_path>
python3 .bong/scripts/bong_herdr.py ask worker-<T> --prompt-file <brief file> --handoff <handoff_path>
```

`<handoff_path>` is the `handoff_path` that `start-ticket` returned; it is absolute, so the worker's own working directory does not matter.

- One pane name per ticket: `worker-<T>`. `spawn` exits 1 when a live pane has that name with another role or cwd. Run `python3 .bong/scripts/bong_herdr.py stop --name worker-<T>` first, or use another `--name`. The same role and cwd reuse the pane (`status` `reused`).
- Run a wave's `ask` calls at the same time when the host allows.
- `ask` `status`:
  - `ok`: read the handoff file.
  - `blocked`: the worker waits at a dialog. Read `terminal_output`, ask the user, never approve it blindly.
  - `timeout`: a failure. `python3 .bong/scripts/bong_herdr.py record-failure <T> --reason "worker timeout"`, then SKILL step 10. The default wait is `runtime.worker_timeout_ms`; `--timeout <ms>` overrides it.
- Re-brief: `ask worker-<T> --prompt-file <file>`.
- Researcher (read-only), before a worker on an unfamiliar module: `spawn researcher --name researcher-<T> --cwd <worktree_path>`, then `ask researcher-<T> --prompt-file <file> --handoff <absolute path to the main checkout>/.bong/handoffs/ticket-<T>-context.md`.
- The review runs in a reviewer subagent. With no subagents, a new pane: `python3 .bong/scripts/bong_herdr.py spawn worker --name reviewer-<T> --cwd <main checkout>`, then `ask reviewer-<T> --prompt-file <file with the bong-review request and the five values>`, and `stop --name reviewer-<T>` after the verdict.
- Landed ticket: `python3 .bong/scripts/bong_herdr.py stop --name worker-<T>`. End of spec (SKILL step 11): `python3 .bong/scripts/bong_herdr.py stop --all`. Exit 1: a pane did not close; tell the user which (`failed` list).
- `python3 .bong/scripts/bong_herdr.py status` lists panes and failure counts.
