The unit tests mock Herdr, so they cannot show that a real mixed-harness run works. Run this checklist by hand after a change to `bong_herdr.py`, `bong_common.py` dispatch code or the Herdr reference, and before a release.
Record pass or fail for each step, with the Herdr version and the version line of each harness used. A step that fails is a bug in the pack, not in the session: do not edit records or state by hand to make it pass.

## Setup

- A scratch project with the pack installed (`setup-bong-skills`), a parent spec `<N>` and one `ready-for-agent` ticket `<T>`, inside a Herdr session (`HERDR_ENV=1`).
- `codex` and `claude` installed. In `.bong/config.json`: `runtime.mode` `herdr`, `roles.worker` `{"agent": "codex", "model": "", "effort": "medium"}`, `roles.reviewer` `{"agent": "claude", "model": "", "effort": "high"}`, `roles.advisor.enabled` `false`. Do not use `opencode` here: its interactive command has no model or effort flag, so both would be `dropped`.
- Run every command from the main checkout.
- Both harnesses already trust the scratch project folder. Start `codex` and then `claude` once by hand in the main checkout and accept each folder-trust prompt; Claude Code's prompt defaults to "No, exit", so choose the trust option on purpose. Ticket worktrees live under `.bong/worktrees/` in that folder; if a harness still asks there, step 2 says what to do.

## 1. Runtime block

```bash
python3 .bong/scripts/bong_flow.py preflight --need 9
```

- `runtime.mode` is `herdr`, `herdr_env` is `true`, `role_settings_applied` is `true`.
- `roles.worker`: `flags` `["-c", "model_reasoning_effort=medium"]`, `binary_on_path` `true`.
- `roles.reviewer`: `"inherited": false`, `"settings_from": "roles.reviewer"`, `"applied": true`, `"runs_on": "harness"`, `flags` `["--effort", "high"]`, `binary_on_path` `true`, and a `note` saying the review always runs in a `spawn reviewer` pane.
- Remove `roles.reviewer`, run preflight again: `roles.reviewer` now has `"inherited": true`, `"settings_from": "roles.worker"`, `"applied": false`, `"runs_on": "host"`, no top-level `flags`, and a `fallback_pane` with the worker's `flags` for a host without subagents; no extra warning. Put `roles.reviewer` back.

## 2. Worker dispatch and its record

```bash
python3 .bong/scripts/bong_flow.py start-ticket <N> <T>
python3 .bong/scripts/bong_herdr.py spawn worker --name worker-<T> --cwd <worktree_path>
```

- The result is `spawned`, `kind` `codex`, with `run_id` and `dispatch_record` (`.bong/handoffs/ticket-<T>-dispatch-<run_id>.json`).
- A Codex session is running in the new pane, in the ticket worktree.
- In the record: `role` `worker`, `ticket` `"<T>"`, `start` `confirmed`, `argv` is the `herdr agent start` command with `-- -c model_reasoning_effort=medium`, `harness.version` equals the first line of `codex --version`, `timestamp` is now.
- `effective.model` and `effective.effort` are `unverified`. The configured or default model never appears under `effective`. Note in your results the model the Codex pane itself shows; do not write it into the record.
- If a folder-trust prompt appears anyway, `herdr agent start` fails with `agent_not_ready` and `spawn` exits 1 with `"route": "unconfirmed"`, `"reason": "start_unconfirmed"` and `"next_action": "observe_pane"`; the pane is kept and the record has `start` `unconfirmed`. That is correct pack behaviour, not a failure of this step. `observe worker-<T> --cwd <worktree_path>` reports `blocked` with the prompt text in `terminal_output`. A person accepts the prompt in the pane; then `observe` must report `ready`. The record keeps `start` `unconfirmed`. Note the prompt in your results and check the rest of the step against that record; a missing prompt text, or any status other than `ready` after the prompt is accepted, fails the step.

## 3. Duplicate-worker refusal

```bash
python3 .bong/scripts/bong_herdr.py spawn worker --name fixer-<T> --cwd <worktree_path>
```

- Exit 1. The error names `worker-<T>` and says one live worker per worktree.
- No new pane appears and no new `ticket-<T>-dispatch-*.json` is written.

## 4. Reviewer on another harness

```bash
python3 .bong/scripts/bong_herdr.py spawn reviewer --name reviewer-<T> --cwd <main checkout>
```

- `spawned` with `kind` `claude`, alongside the live worker (the duplicate guard does not count reviewers). If Claude Code shows its folder-trust prompt anyway, handle it as in step 2 with `observe reviewer-<T> --cwd <main checkout>`.
- A Claude Code session is running in the new pane. Its record has `role` `reviewer`, `settings_from` `roles.reviewer`, `argv` ending in `-- --effort high`, `harness.version` equal to the first line of `claude --version`, and `effective.model` `unverified`.
- `python3 .bong/scripts/bong_herdr.py observe reviewer-<T> --cwd <main checkout>` exits 0 with status `ready`.
- With `roles.reviewer` set, the Orchestrator's review step (`bong-orchestrate` step 7) uses this pane even on a host with subagents; a host reviewer subagent here is a failure.
- `python3 .bong/scripts/bong_herdr.py record-host-run <T> --role reviewer --host-run-id smoke` exits 1 and names `spawn reviewer --name reviewer-<T>`; no new `ticket-<T>-dispatch-*.json` is written.

## 5. Missing-harness refusal

Set `roles.reviewer.agent` to `pi` with `pi` not installed, or run the command below with a `PATH` that leaves out the `claude` binary.

```bash
python3 .bong/scripts/bong_herdr.py spawn reviewer --name reviewer2-<T> --cwd <main checkout>
```

- Exit 1. stderr JSON has `"route": "unavailable"`, `"reason": "binary_missing"`, `"role": "reviewer"` and `"next_action": "ask_user"`.
- No pane was split, nothing new in `.bong/state.json` panes, no new dispatch record. Restore the config.

## 6. Failure cap

```bash
python3 .bong/scripts/bong_herdr.py record-failure <T> --reason "smoke"
```

- Run it four times. The fourth result has `"human_escalation_required": true` and a `decision` object with key `escalation-<T>`.
- With the worker idle, `python3 .bong/scripts/bong_herdr.py ask worker-<T> --cwd <worktree_path> --prompt "smoke" --handoff <handoff_path> --retry` exits 1 with `"status": "human_decision_required"`; nothing is typed into the worker pane.
- `python3 .bong/scripts/bong_herdr.py record-host-run <T> --role worker --host-run-id smoke` and `python3 .bong/scripts/bong_flow.py gate-ticket <N> <T>` both exit 1: the first with `"status": "human_decision_required"`, the gate with `"stage": "human-decision"`, no `failure` object and no checks run.
- If the ticket already has a `PASS` review at its head, `python3 .bong/scripts/bong_flow.py land-ticket <N> <T>` exits 1 with `"status": "refused"` and `"stage": "human-decision"`; `bong/spec-<N>` does not move.
- Open and approve the decision with `decision-open` and `decision-answer` (`.bong/refs/human-decisions.md`), using that key, revision and question. Now `reset-failures <T>` succeeds.

## 7. Clean up

```bash
python3 .bong/scripts/bong_herdr.py stop --all
```

- Both panes close and `bong_herdr.py status` lists no panes. The dispatch records stay in `.bong/handoffs/`.

## Setup and design checks independent of Herdr

Use scratch repositories. Repeat each setup with and without a question tool.

- Start with no instructions. Check that setup asks for project rules and waits. Answer “Reuse native Frappe DocTypes where possible” and confirm a mandatory rule. Check the wording in the approval preview, saved rules and worker brief. A missing answer must never become “none”.
- Choose no rules explicitly. Check that the visible decision is `Rules decision: none` and `python3 .bong/scripts/bong_flow.py rules --lint --require-interview` succeeds. Remove the decision in the scratch copy and expect failure.
- Choose no UI. Expect `Status: none` and no visual questions.
- Provide a color, an existing component and a sample screen only. Check that setup preserves those inputs without inventing the rest or approving a design. Verify the preview uses them.
- Choose “Decide later”. Finish setup with `Status: pending`. Start the first UI change. Expect a design discussion before prototyping and no production UI until the exact preview has approval.
- Upgrade a project with custom rules, principles and an approved screen. Keep the rules and defer new visual guidance. Verify existing IDs, custom text and the approved screen remain intact.
- Review a change that copies a business rule and adds an unnecessary package. Expect blockers identifying the existing implementation and a simpler fix. Unrelated functions that happen to look similar should remain separate.

## Local planning and recovery

- In a clean repository without `.bong`, select Plan only. Verify discovery and tracker authentication are not invoked, all twenty domain dispositions and requirement mappings are present, bundled `lint-plan --strict` succeeds, and a sibling handoff describes the next action. Confirm there is no execution or publication.
- Approve a revision, edit a criterion, and verify publication with the old revision fails before contacting the tracker, even with `--no-lint`. Reapprove the current revision and publish to a disposable tracker. Interrupt and resume; verify existing parent and children are recovered without duplicates.
- Remove one child from a marked parent and confirm `resume`, `ready-wave` and `start-ticket` refuse dispatch. Restore it, including a closed child, and verify reconciliation succeeds. Select Plan and publish and confirm no worker starts.
- In subagents mode opt in to a separate native worker model only with a host that supports it. Confirm the spawn request and receipt, and that the effective model remains unverified unless independently established. Repeat with opt-in disabled and confirm Herdr fields do not alter the host spawn.
