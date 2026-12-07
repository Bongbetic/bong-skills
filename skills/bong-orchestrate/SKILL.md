---
name: bong-orchestrate
description: >-
  Execute a parent spec ticket end-to-end. Schedules conflict-free parallel child
  ticket waves via Touches ownership, runs isolated git worktrees via Herdr panes
  or subagents, enforces TDD + bong-review + design.md, consults a lazy Advisor
  model after >3 failures, and syncs docs/context.md before closing verified tickets.
---

# `bong-orchestrate` — Conflict-Free End-to-End Execution

Execute a Parent Spec issue (`#N`) from ready child tickets through final end-to-end verification and close.

## Step 1: Verify Lock & Prepare Integration Branch

1. Verify remote lock, tracker auth, and runtime:
   ```bash
   python3 .bong/scripts/bong_tracker.py verify
   ```
   If `.bong/config.json` sets `runtime.mode == "herdr"`, also run:
   ```bash
   python3 .bong/scripts/bong_herdr.py check
   ```
2. Read `docs/context.md`, `docs/rules.md`, `docs/principles.md`, and `docs/design.md` (if UI is active).
3. Fetch parent spec (`python3 .bong/scripts/bong_tracker.py ticket-view <parent_id>`) and create/ensure its integration branch:
   ```bash
   python3 .bong/scripts/bong_worktree.py prepare-spec <parent_id>
   ```

## Step 2: Schedule Next Conflict-Free Wave

Run the scheduler:
```bash
python3 .bong/scripts/bong_tracker.py ready-wave --parent <parent_id>
```

Inspect the JSON result:
- **If `all_children_closed` is `true`:** proceed to **Step 7 (Final Spec Verification & Close)**.
- **If `needs_human` or `needs_grilling` exist:**
  - Any `prototype` + `needs-human` ticket can be driven interactively right now with `bong-prototype`.
  - Other `needs-human` tickets: print the exact required human steps and verification check, and ask the user to act while continuing any other unblocked `wave` tickets.
  - `needs-grilling` tickets: run `bong-triage` to resolve questions before Workers can touch them.
- **If `wave` is empty** and `waiting_on_blockers` / `needs_human` remain: report exact blockers clearly and pause for human completion.

## Step 3: Build Context Packs & Create Isolated Worktrees

For each ticket `#T` in `wave` (up to `runtime.max_parallel_workers`):

1. View full ticket details (`bong_tracker.py ticket-view <T>`).
2. If the ticket touches unfamiliar modules or external libraries, dispatch the **Researcher** role (read-only) + Context7 (`npx ctx7@latest`, max 3 lookups per topic) and save a concise Context Pack under `.bong/handoffs/ticket-<T>-context.md`.
3. Create an isolated worktree branched from `bong/spec-<parent_id>`:
   ```bash
   python3 .bong/scripts/bong_worktree.py create-ticket <parent_id> <T>
   ```
4. Mark the ticket `in-progress`:
   ```bash
   python3 .bong/scripts/bong_tracker.py ticket-label <T> --add in-progress --remove ready-for-agent
   ```

## Step 4: Dispatch Conflict-Free Parallel Workers

Each Worker receives a narrow, explicit brief (NEVER open-ended codebase exploration):
- Exact worktree path (`.bong/worktrees/ticket-<T>`)
- Ticket body, `Touches:` allowlist, and binary Acceptance Criteria
- Context Pack (`.bong/handoffs/ticket-<T>-context.md` if generated) + relevant ADRs from `docs/context.md`
- Rules: follow `docs/principles.md` (TDD red-green-refactor, flat flow, actionable errors, boundary logging, resource cleanup), `docs/rules.md`, and `docs/design.md` (when UI files are touched). Edit ONLY inside `Touches:`, commit inside the worktree branch when tests pass, and write a summary to `.bong/handoffs/ticket-<T>-worker.md`.

Dispatch according to `runtime.mode` in `.bong/config.json`:
- **`herdr`:** For slot `k` (`1..len(wave)`), run:
  ```bash
  python3 .bong/scripts/bong_herdr.py spawn worker --name worker-<k> --cwd <worktree_path>
  python3 .bong/scripts/bong_herdr.py ask worker-<k> --prompt-file <brief_file> --handoff .bong/handoffs/ticket-<T>-worker.md
  ```
  Run independent `ask` dispatches concurrently when supported. If `ask` returns `status == "blocked"`, inspect the agent output and ask the user — NEVER blindly approve interactive dialogs.
- **`subagents`:** Invoke parallel Worker subagents configured with `roles.worker` model/effort, each operating strictly inside its assigned `<worktree_path>`.
- **`single`:** Execute each ticket in `wave` sequentially inside its `<worktree_path>`, re-reading context fresh between tickets.

## Step 5: Verify Scope, Run Checks, Independent `bong-review`, and Handle Failures

For each finished ticket `#T` in `wave`:

1. **Enforce `Touches:` boundary:**
   ```bash
   python3 .bong/scripts/bong_worktree.py verify-touches <parent_id> <T> --touches <pattern...>
   ```
2. **Run targeted ticket verification** inside `<worktree_path>` (and relevant project checks).
3. **Independent review (`bong-review`):**
   - Run `bong-review` against `bong/spec-<parent_id>...bong/ticket-<T>` in a fresh context separate from the authoring Worker.
   - Check Spec/ACs/Scope, Craft/Robustness/`docs/principles.md`, and `docs/design.md` (if UI touched).
4. **If any gate fails (Touches violation, failed checks, or review Blockers):**
   - Save exact failure log/output to `.bong/handoffs/ticket-<T>-failures.log`.
   - Record the failure:
     ```bash
     python3 .bong/scripts/bong_herdr.py record-failure <T> --reason "<concise root error>"
     ```
   - Inspect returned JSON:
     - **If `human_escalation_required` is `true`:** mark ticket `blocked`, preserve worktree for inspection, and stop that ticket with a clear report to the user (never loop indefinitely).
     - **If `advisor_required` is `true` (>3 consecutive failures, failure #4):**
       ```bash
       python3 .bong/scripts/bong_herdr.py escalate <T> --log-file .bong/handoffs/ticket-<T>-failures.log
       ```
       In `herdr` mode this lazily spawns the higher-end **Advisor** pane (`roles.advisor`) and produces `.bong/handoffs/ticket-<T>-advisor.md`. In `subagents`/`single` mode, invoke the **Advisor** subagent/model with `.bong/handoffs/ticket-<T>-advisor-brief.md` to produce `.bong/handoffs/ticket-<T>-advisor.md`. Label ticket `advisor-consulted`, then re-dispatch the Worker with the Advisor's corrective plan (capped at `max_post_advisor_retries`, default 2).
     - **Otherwise:** send exact failure feedback back to the Worker inside `<worktree_path>` and retry Step 5.
5. **If all gates pass:**
   ```bash
   python3 .bong/scripts/bong_herdr.py reset-failures <T>
   ```

## Step 6: Merge Wave, Run Full Checks, Sync Context, Close Tickets

1. Merge each passed ticket branch into `bong/spec-<parent_id>`:
   ```bash
   python3 .bong/scripts/bong_worktree.py merge-ticket <parent_id> <T>
   ```
   (If a merge conflict ever occurs despite `Touches:` partitioning, abort merge, resolve cleanly or re-queue against the updated integration branch.)
2. Run the project's full check suite from `.bong/config.json` (`format`, `lint`, `typecheck`, `test`, `build`) on the merged `bong/spec-<parent_id>` branch. Fix any cross-ticket integration regression before closing tickets.
3. Update `docs/context.md` (keep under ~100 lines): record new modules/boundaries, any ADRs made, and updated active focus.
4. For each verified merged ticket `#T`:
   ```bash
   python3 .bong/scripts/bong_tracker.py ticket-label <T> --remove in-progress in-review
   python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --comment "Merged to bong/spec-<parent_id>; checks and bong-review passed."
   python3 .bong/scripts/bong_worktree.py cleanup <T> --parent <parent_id>
   ```
5. Loop back to **Step 2** for the next wave.

## Step 7: Final End-to-End Verification & Parent Spec Close

Once `ready-wave` reports `all_children_closed: true`:
1. Run full `checks` + `e2e` scenarios defined in the Parent Spec and `docs/rules.md`.
2. Prune finished ticket details from `docs/context.md` while keeping Architecture Snapshot, durable ADRs, and Known Gotchas current.
3. Clean up any temporary spec worktree and close Herdr panes created by `bong-skills` (`if runtime.mode == "herdr"`):
   ```bash
   python3 .bong/scripts/bong_worktree.py cleanup-spec <parent_id>
   python3 .bong/scripts/bong_herdr.py stop --all
   ```
4. Close Parent Spec issue `#<parent_id>` with `--verified`:
   ```bash
   python3 .bong/scripts/bong_tracker.py ticket-close <parent_id> --verified --comment "All child tickets closed and end-to-end checks passed on bong/spec-<parent_id>."
   ```
5. Present the verified integration branch `bong/spec-<parent_id>`, check results, and next step (open PR / merge to default branch).
