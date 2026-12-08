# Changelog

All notable changes to bong-skills are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `bong_flow.py`, a composite script with `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`, `release-ticket` and `rules`.
- `bong_tracker.py ticket-edit`: edits an issue's title and/or body (`gh`, `gt`, `glab`) under the remote lock, so `bong-triage` and `bong-orchestrate` no longer shell out directly to the tracker CLI.
- `finish-spec` warns when `bong/spec-<parent>` is behind `origin/<base>` locally.
- `close-wave` runs bound applying `must` rule `check` commands on the merged spec worktree before closing tickets, and fails fast with `spec-dirty` before running checks when the spec worktree is already dirty.
- `preflight` warns on uncommitted `docs/principles.md`, `docs/design.md`, and `.bong/refs` when present, and on an empty `remote.branch`.
- Project rules: `docs/rules.md` gets a `## Rules` section with one rule per line, `- R1 [must|should] text | applies: glob | check: command`.
- `start-ticket` returns the issue body and the text of each `must` rule that applies to the ticket, for the worker brief.
- `start-ticket` returns `handoff_path`: the absolute path of the worker's summary file, `ticket-<id>-worker.md`, in the main checkout.
- `start-ticket` records the issue title, body, Touches and Verification. `start-ticket --refresh` adopts the current brief.
- `gate-ticket` runs the `check` command of each applying `must` rule and records the result in the checks file.
- `land-ticket` refuses a review whose `Rules:` line does not name every applying `must` rule.
- `rules --lint` reports rule errors: duplicate ids, more than 30 rules, and rule text over 160 characters.
- Evidence files per ticket include `ticket-<id>-checks.json` from `gate-ticket` and `ticket-<id>-review.md`. New review evidence carries the `Context:` value returned as `review_context` by the gate.
- `list-triage --parent <N>` selects issues under a parent spec and `list-triage --ticket <T>` selects one issue.
- `decision-open` and `decision-answer` save spec-scoped questions and explicit answers in local state. `resume` returns the current decisions. Replacement and answer commands check the decision ID so a delayed answer cannot authorize a changed proposal.
- `finish-spec --dry-run` previews the publication approval inputs (including `warnings` when `bong/spec-<parent>` is behind `origin/<base>`). `finish-spec` refuses by default unless `--approval <revision>` matches a recorded approved decision and pushes the pinned commit; `--no-approval` opts out explicitly for manual CLI runs.
- `bong_herdr.py observe` reconnects to a tracked worker and reports the current attempt and handoff without sending a prompt (exits `0`). Repeating `ask` observes the worker; `ask --retry` re-briefs a settled worker, and `ask --retry --force` recovers a confirmed-idle or `done` worker in `unknown` status. `spawn` and `ask` exit `1` on `failed` or `unknown`. `stop --forget` drops stale cross-session or unverified-terminal registrations from state without closing unverified panes.
- `ticket-state <id> <state>` sets one workflow label and removes the other state labels in one call.
- `lint-plan` checks a plan file for publish errors, including `blocker-cycle` errors, and runs no tracker command.
- `finish-spec` pushes the spec branch, opens a pull request into the configured base branch and labels the parent issue `awaiting-merge`; the parent stays open.
- `run-checks` in `bong_worktree.py` runs the configured checks and `--cmd` commands for one ticket or the spec, with `--only` and `--exclude` to select checks.
- `close-wave` refuses a spec worktree with uncommitted changes, including changes a spec check writes, and reports stage `spec-dirty`.
- Reference files: `bong-orchestrate` reads `references/herdr.md`, `references/escalation.md`, `references/decisions.md` and `references/learn.md`; `bong-review` reads `references/depth.md` for a deep ticket; setup reads `references/interview.md` on a first run. The shared files `protocol.md`, `host-tools.md`, `context7.md` and `human-decisions.md` are copied to `.bong/refs/`.
- Principles in `templates/principles.md` have ids `P1` to `P27`; new principles P9 (compatibility and migrations), P10 (concurrency), P11 (change discipline), P12 (agent conduct) and P18 (resource and memory efficiency).
- `tests/check_skill.py` checks each SKILL.md for unknown subcommands and flags, removed config keys, invented labels, missing reference files, the size budget, the `Use when` description and the must-keep rules.
- Continuous integration in `.github/workflows/test.yml` runs the unit tests, the CLI help commands and the skill checker self-test on Python 3.10 and the newest Python 3.
- `tests/evals/triggers.md`, a manual checklist of prompts that should and should not start each skill.
- `LICENSE`: the pack is licensed under GPL-3.0-or-later.
- `preflight` has a `tools` row that names each missing tool (Python 3.10 or later, git, the tracker CLI, Herdr in `herdr` mode) with its home page, and warns when Context7 is on but its command is not installed; when a tool is missing, the `remote`, `auth` or `herdr` row that needs it is `skipped` (a missing git skips `remote` and `auth` too).
- `preflight` prints a `runtime` block: the mode, whether `HERDR_ENV` is `1`, and per role the requested `agent`, `model`, `effort` and `extra_args` and whether they are applied. In `herdr` mode it lists the exact harness flags, any setting the harness has no flag for (`dropped`, such as `model` and `effort` on `opencode`) and whether the harness binary is on PATH; in `subagents` and `single` mode every role is marked as running on the host model, and roles naming different harnesses or models give a warning. `bong_herdr.py check` shows the same block.
- An unavailable harness route (`unknown_harness_settings`, `binary_missing`, `start_failed`) makes `bong_herdr.py` print an error with `"route": "unavailable"` and `"next_action": "ask_user"`, so the Orchestrator asks the user instead of falling back to another harness or model. A worker or reviewer whose `herdr agent start` could not be confirmed keeps its tracked pane and gets `"route": "unconfirmed"`, `"reason": "start_unconfirmed"` and `"next_action": "observe_pane"`, since the agent may be running: the Orchestrator observes the pane first and asks the user only if the agent did not start.
- A `reviewer` role (`roles.reviewer`, `bong_herdr.py spawn reviewer`), so the reviewer can use a different harness and model from the worker. In `herdr` mode a set `roles.reviewer` always reviews in a `spawn reviewer` pane, so the configured harness really runs; if that pane cannot start, the Orchestrator asks the user instead of reviewing in a host subagent. A config without `roles.reviewer` keeps working: the review runs in a host reviewer subagent on the host model, and a pane with the `roles.worker` settings is used only when the host has no subagents. Its `runtime` entry says so with `"inherited": true`, `"settings_from": "roles.worker"`, `"applied": false`, `"runs_on": "host"` and a `fallback_pane` object holding the worker's flags, rather than presenting the worker's harness as the reviewer. A reviewer pane is tracked like a worker's (`observe`, `ask --retry`, a kept pane on an unconfirmed start). `templates/config.example.json` has a `reviewer` on `claude`.
- Durable dispatch records: each new Herdr pane gets `.bong/handoffs/ticket-<T>-dispatch-<run_id>.json` (`dispatch-<run_id>.json` without a ticket) with the requested settings, the exact launch `argv`, the harness binary and its version (from `--version` with a 3-second timeout, only for `claude`, `codex`, `opencode` and `pi`; `unknown` otherwise or on failure), a timestamp, `start` and an `effective` section whose `model` and `effort` are `unverified`. `spawned` results and the state pane record carry `run_id` and `dispatch_record`. Writing the record from `spawn` is best effort, because the agent may already run: a write failure keeps the pane and adds `"dispatch_record_written": false` and `dispatch_record_error` to the `spawned` result or to the `start_unconfirmed` error, which is otherwise unchanged. `record-host-run`, which only writes the record, exits 1 on a write failure.
- `bong_herdr.py record-host-run <T> --role <role> --host-run-id <id> [--cwd <path>] [--reported-model <model>]` writes the same record for a host subagent in any mode. A model the subagent reported about itself goes to `effective.reported_model`, marked as reported; `effective.model` stays `unverified`. It replaces the `ticket-<T>-host.json` file `references/decisions.md` described, which no script wrote.
- `spawn worker` refuses a second worker for a worktree that already has a tracked worker not confirmed gone, whatever the pane names; reviewer and researcher panes for the same ticket are allowed.
- The failure cap is enforced by the scripts: at the human-escalation point `start-ticket` fails with `"stage": "human-decision"`, and `spawn worker`, `ask` (a new brief to the ticket's worker) and `reset-failures` exit 1 with `"status": "human_decision_required"`, until the user's answer is recorded as `approve` with `decision-open` and `decision-answer` under key `escalation-<T>` and the revision that `record-failure`, `gate-ticket`, `escalate`, each refusal and the ticket's `resume` row return in a `decision` object. The revision covers one escalation; a later failure needs a new answer. `observe` is never refused.
- `pi` is a mapped harness: `model` becomes `--model` and `effort` becomes `--thinking` (checked against `pi --help` 1.7.0; Herdr 0.9.5 accepts `--kind pi`).
- `tests/evals/smoke.md`, a manual checklist for a real Herdr run with the worker and reviewer on different harnesses.
- In `herdr` mode the `runtime` entry for the orchestrator has a `note`: its settings apply only to an orchestrator started with `bong_herdr.py spawn orchestrator`; the running session keeps its own model.
- Lessons: one file per lesson, `docs/learnings/<slug>.md` in the target project, with a title, `applies` globs, `status` (`active` or `stale`), an `updated` date, an optional `retire when`, and Root cause, Evidence, Fix and Prevention sections; at most 1500 bytes. The Orchestrator writes at most one per run on the spec branch, after a verified failure, a review correction or a spec that taught something, and only when the lesson would change what a future worker does on a different ticket and the cause is likely to recur; a routine or one-off failure writes nothing. It follows the new `skills/bong-orchestrate/references/learn.md` (a regression test first, a written lesson second, a rule change only as a proposal to the user).
- `start-ticket` returns `learnings`: up to 3 `active` lessons whose `applies` overlap the ticket's Touches, newest `updated` first, read from the main checkout's `docs/learnings/` and from `bong/spec-<parent>` (whose copy of a slug wins). Lessons are not part of the recorded brief or `review_context`, so adding one invalidates no gate or review. A malformed lesson file is skipped and named in `learnings_warnings`; it never fails `start-ticket`.
- `bong_flow.py learnings` lists lessons (`--touches` to filter, `--parent <N>` to include `bong/spec-<N>`); `learnings --lint` reports format errors, oversize files and duplicate slugs (two titles that reduce to the same slug).
- `close-wave` returns `lesson_candidates`: each ticket it closed that had recorded failures, with `failures`, `reasons` and `blocked_review` (a reason starting `review:`). The counts are kept in `.bong/state.json` under `lesson_evidence`, which `reset-failures` does not clear; `close-wave` drops a ticket's entry when it closes it. An empty list means the learn step is skipped.
- Risk-based review depth. A ticket declares `- Review depth: standard` (the default; a ticket without the line is standard) or `- Review depth: deep (<lens>, ...)` with specialist lenses from `security`, `data`, `api` and `money`, chosen by consequence (migrations, auth, money, data deletion, public API contracts), not diff size. `bong-plan` sets it when drafting tickets and shows it at the approval gate. `lint-plan` reports `bad-review-depth` for `deep` without a lens, an unknown lens or an unreadable value; `start-ticket` and `gate-ticket` refuse such a ticket with stage `review-depth`.
- Config `review.deep_paths`: a list of `{"paths": [...], "lenses": [...]}` entries, validated by `validate_config`. A ticket whose Touches overlap an entry's paths becomes deep with those lenses. It only raises depth. `templates/config.example.json` ships it empty.
- `start-ticket` and `gate-ticket` (and `resume` review rows) return `review_depth` and `review_lenses`. A deep ticket's brief records `review`, so the depth is part of `review_context` and changing it after a gate makes the gate and review stale. A standard brief has no `review` entry, so its `review_context` is unchanged. `start-ticket --refresh` that would drop a recorded lens fails with stage `review-depth` and a `decision` object until the user's approval is recorded under key `review-depth-<T>`.
- A deep review adds a fifth header line, `Lenses: security ok, data ok`. `land-ticket`, `close-wave` and `ticket-close --verified` refuse a deep ticket's review that has no such line, leaves out a required lens, or marks a lens `fail` under `Verdict: PASS`. Standard reviews and existing review files are read as before.
- `skills/bong-review/references/depth.md`: what each specialist lens checks, how a deep review runs (one independent subagent per lens where the host has subagents, otherwise one pass per lens, merged into the one review file with one verdict), the `Lenses:` line and the `Uncertain:` section.
- `bong-triage` keeps an existing `Review depth:` line exactly when it rewrites a ticket body; it may add or raise depth, and only the user lowers it. Before a ticket's first `start-ticket` the issue body is the only record of its depth, so an edit that lowers it there (by hand, or with `ticket-edit`, which does not read the current body) is not detected.
- Review files gain an `Uncertain:` section below Suggestions: findings the reviewer could not confirm either way, each with what would settle it. They never block.

### Changed

- `bong_herdr.py spawn` runs only in `runtime.mode` `herdr`; in `subagents` and `single` it is refused with an error naming the mode, because those modes run on the host model and launch no harness.
- `spawn` fails before splitting a pane, and records nothing, when the role's harness binary is not on PATH. A `spawned` result includes `flags` and `dropped`.
- `opencode` no longer gets a model flag. Its interactive command (checked on opencode 2.3.2) has no model or effort flag; `-m` exists only under `run` and `mini`. An `opencode` role's `model` is now reported as `dropped`, like its `effort`. The adapter table in `bong_common.py` records the CLI version each mapping was checked against (claude 2.1.339, codex 0.174.0, pi 1.7.0, opencode 2.3.2).
- No harness flag is guessed: a harness other than `claude`, `codex`, `opencode` or `pi` with a `model` or `effort` is refused by `spawn`, and by config validation when `runtime.mode` is `herdr`; in `subagents` and `single` mode, where role settings take no effect, `preflight` warns that `herdr` mode would refuse it. With neither it gets only its `extra_args`. Before, its `effort` was dropped silently and its model was passed as `--model`.
- `bong-orchestrate` no longer says `subagents` mode uses `roles.worker` model and effort; workers run on the host model. `references/herdr.md` lists what gates a launch. The README states that `gate-ticket` records its own failures and the Orchestrator records every other failure with `record-failure`.
- All six skills are rewritten: shorter text, a `Use when` description, a `bong_flow.py preflight --need 4` first step, and the rules each one must keep.
- `ticket-close --verified` enforces the project rules in force at the ticket's gate and refuses unless the ticket's checks and review evidence pass for its head commit. A ticket with no code branch needs `--no-evidence "<reason>"`, and the reason goes into the closing comment.
- Only checks evidence written by `gate-ticket` on a clean worktree counts; a checks file from a direct `run-checks` does not.
- `land-ticket` rechecks Touches and merges exactly the reviewed commit; when the ticket branch has moved since the review, it refuses with `head_moved`.
- Protected paths now include `CLAUDE.md`, `.bong/scripts/` and `.bong/refs/`, besides the rules, principles, `AGENTS.md` and `.bong/config.json`.
- `ticket-state` also removes `needs-triage`.
- `resume` sends a ticket whose checks are stale or invalid back to the gate (action `gate`).
- The Advisor is consulted once per ticket unless `--force` is given; two unanswered consultations lead to human escalation.
- `spawn` refuses a live pane name recorded for another role or working directory.
- The Advisor brief is a file, `ticket-<id>-advisor-brief.md`, not a prompt argument.
- The pack no longer closes the parent spec issue; its pull request body says `Closes #<parent>`, so merging that pull request closes it.
- Ticket merges (`merge-ticket` and `land-ticket`) run in the spec worktree; the pack never checks out a branch in the main checkout.
- `e2e` runs once at the end of a spec, with `bong_worktree.py run-checks <parent> --spec`; `gate-ticket` and `close-wave` skip it.
- `close-wave` runs the spec checks once and closes only the merged tickets; `--cmd` adds a command for a project whose checks are all `none`.
- `publish-plan` lints the plan first and creates nothing when the lint fails; `--no-lint` skips the lint.
- Script output is compact JSON; `--pretty` indents it.
- `ticket-view` prints a brief row by default and `--full` adds the body and comments; `ready-wave` leaves out the body by default and `--full` adds `blocked_by` and the body.
- Config: `runtime.worker_timeout_ms` (default 1800000) and `runtime.check_timeout_s` (default 1800) are new keys.
- Config: the unused `roles.*.spawn` and `roles.researcher.readonly` keys are gone from the template, and the code ignores them if they are still present.
- Check commands run without a shell: each command is split into arguments and run directly, so shell syntax such as pipes, `&&` and redirects needs `sh -c '...'`.
- The Advisor is off unless `roles.advisor.enabled` is `true`; a config with no such key has it off.
- `start-ticket` refuses a Touches entry that matches no path, such as `/` or `./`.
- `gate-ticket` records the issue brief and the applying `must` rule definitions. Edits to either invalidate evidence before landing even when the ticket commit is unchanged. After `start-ticket --refresh`, run the gate and a fresh review.
- Closing a landed ticket validates ticket evidence against the original gate snapshot. `close-wave` separately runs current main-checkout check commands for applicable rule IDs bound at the gate. Legacy evidence is still accepted for tickets already landed before upgrading.
- `ticket-close --verified` refuses a ticket whose branch is not merged into its spec branch; `land-ticket` comes first. `--no-evidence` skips code evidence checks.
- `start-ticket`, `gate-ticket`, `land-ticket` and `close-wave` refuse a ticket whose issue names another parent spec; `ticket-close --verified` checks the merge into the ticket's own spec branch.
- `gate-ticket` on a ticket that is already merged reports stage `landed` and records no failure; `resume` gives such a ticket `close`, or `human` with a `note` when its evidence files are missing.
- `bong-triage` limits triage to the requested issues and reports next actions. It implements a direct fix only when explicitly requested and then closes the issue with `--no-evidence` after confirmation.
- The config template ships no model ids and has the Advisor off; setup asks for each role's model and whether to use an Advisor, and naming one turns it on.
- The README has an "Installing the dependencies" section in place of "Prerequisites".
- `bong_common.validate_config` now also validates `remote.branch`, `checks`, `context7`, and `roles.*.effort`/`extra_args`; `bong_herdr.py` validates `extra_args`, `effort`, and Advisor thresholds.
- `lint-plan` rejects multiple or missing workflow state labels and empty `Touches` entries (`/` or `./`), ignores `- [ ]` inside fenced code blocks, and warns on unwrapped shell operators in `Verification:`.
- `rules --lint` rejects malformed `|applies:`/`|check:` spacing, empty `applies` globs, and unparseable `check` commands, and warns on unwrapped shell operators in `check:`.
- `bong_tracker.py ticket-close` fails closed if `ticket_view` fails, even with `--no-evidence`.
- `bong_worktree.py merge-ticket` raises structured `WorktreeError` (`ticket_dirty`, `ticket_branch_missing`) so `land-ticket` reports them cleanly.
- `bong-orchestrate` pauses at Step 7 in `single` mode for a fresh-session or manual review, routes `resume` `human` rows explicitly, updates and commits `docs/context.md` in `.bong/worktrees/spec-<N>`, and guards spec-branch fixes against protected files and rules; `bong-prototype` asks to commit `docs/design.md` and `docs/context.md`; `bong-review` keeps ticket worktrees clean; `setup-bong-skills` upgrade ensures all `.gitignore` entries are present.
- The `bong-prototype` budget is 3300 bytes to explain how to verify the committed design at the actual base, including existing spec and ticket branches and UI worktrees.
- The principles template clarifies atomic writes and partial retries (P8), requested task boundaries (P11), escalation (P12), and verification of the final revision against the applicable criteria and rules (P27). Principle IDs are stable.
- `README.md` documents POSIX/Windows portability assumptions, minimum `gh` version expectations, `ticket-edit`, spec-branch rule checks, and `single` mode review; CI runs `tests/check_skill.py --all` explicitly.

### Fixed

- Spec creation uses the local configured base or its `origin` tracking ref. It refuses creation if a configured base is missing at both refs.
- `ticket-close` keeps prototype gates open until the active approved design matches the spec branch or base and the existing branches and worktrees of open dependents, even with `--no-evidence`. Use `--approved-design` when the approved file is outside the main checkout.
- Before closing a user-confirmed obsolete prototype gate, `bong-triage` retargets and verifies dependent blockers, then removes the `prototype` label.
- `bong-orchestrate` runs final verification after committing the last context update. When every configured check is `none`, it passes the spec End-to-End Verification command with `--cmd`.

- State file updates are serialized with a lock on POSIX systems, so parallel updates no longer lose writes.
- A failed Herdr agent start closes the pane it created and reports whether the close worked.
- Gitea and GitLab issue listings read every page, not only the first; GitHub listing fails with an error instead of silently truncating at its fetch limit.
- Ticket and parent ids must be numbers, and timeouts (`--timeout`, `runtime.worker_timeout_ms`, `runtime.check_timeout_s`) must be whole numbers of 1 or more; a bad value is refused and named in the error.
- An open issue with a workflow state label is no longer listed for triage unless it still carries `needs-triage` or `needs-grilling`.
- A failed blocker link is reported in the `warnings` list of `publish-plan` output instead of being dropped.
- `ticket-close` posts no comment when the close command fails.
- `ticket-close` refuses a parent spec issue; only merging the pull request closes it.
- Scripts run from inside a ticket worktree use the main checkout.
- A Touches entry that is empty after normalising (`/`, `./`) matches no file instead of every file.
- A plain directory at a ticket worktree path is refused; the path must be a registered worktree on the ticket branch.
- A rule id listed twice on the `Rules:` line is refused.
- A fenced `### Ticket` example in a plan is not published.
- A rerun of `finish-spec` posts no second comment.
- `ask` reports `blocked` when the agent stops at a dialog after the prompt.
- A failed start or prompt of the Advisor during `bong_herdr.py escalate` returns status `error` (exit 1) and counts as an unanswered consultation; a setup error, such as Herdr not running or a pane name in use, counts nothing.
- `ticket-view` and every command that reads one issue no longer pass `--comments` together with `--json` on GitHub and Gitea; `gh` 2.106 and `gt` 2.0 refuse that pair, so `start-ticket` failed on a real tracker. Found by the end-to-end run (T23).
- `land-ticket` and `ticket-close --verified` say "has a failing rule:<ID> result; fix the rule break, then rerun gate-ticket" when a rule check failed at the gate, and keep "the rules changed after the gate ran" for a rule that has no result. Found by the end-to-end run (T23).
- `ticket-view --full` on Gitea reads the comments with `gt issue comment list`; `gt issue view --json comments` gives only a count. Found by the end-to-end run (T23).
- `ticket-close` removes the workflow state labels and `needs-triage` after it closes a ticket, so a closed ticket no longer keeps `in-review`. Its result has `"labels": "cleared"`, or `"labels": "failed"` with `labels_error`; `close-wave` lists a failed label edit in `close_errors` with the `ticket-label` command that removes the label. Found by the end-to-end run (T23).
- `start-ticket` refuses a closed ticket.
- The error of a failed command no longer carries the help text that the CLI printed after it; only the error paragraph is kept (the first paragraph, plus a later one that names an error). Output without a help heading is unchanged. Found by the end-to-end run (T23).
- `bong-plan` asks whether to commit the plan, `docs/context.md` and new research files after publishing, so the spec branch, the workers and the pull request get them. Its size budget is 4200 bytes, raised from 4000 for this step. Found by the end-to-end run (T23).
- `bong-plan` checks the rules with one `rules --touches` call for every ticket's Touches, not one call per ticket. Found by the end-to-end run (T23).
- `bong-review` says to write `none` under `Blockers:` when there are none, names the checks file that holds a gated rule result, and counts a new boundary or failure path without a literal-value test as a Blocker. Found by the end-to-end run (T23).
- `resume` no longer returns `gate` for an `in-progress` ticket whose `gate-ticket` checks already failed at the current `head_sha` under the current brief; it returns `dispatch` instead.
- `patterns_overlap` handles glob character classes in extensions (such as `*.[jt]s` vs `*.ts`) and bare dot-directories (such as `.github`).
- Issue metadata extractors (`Parent:`, `Blocked by:`, `Touches:`) and `parse_verification`/`parse_acceptance_criteria` ignore fenced code blocks and accept optional `- ` bullet prefixes.
- `bong_tracker.py verify_remote_lock` accepts sub-path-hosted Gitea and GitLab `origin` URLs when `remote.url` matches `origin` and `remote.repo` is a relative path matching on a segment boundary, while keeping exact matching for GitHub and rejecting cross-repo mismatches.
- `bong_tracker.py ticket-close` scopes the `docs/design.md` `Status: active` check to masked lines before the first `## ` heading so body `Status:` lines do not block closing a prototype gate.
- `bong_flow.py gate-ticket` no longer records worker failures for non-worker stages (`rules`, `worktree`, empty-issue `Touches`, or no checks and no Verification); `resume` returns `wait` for `needs-human` tickets with open blockers; `close-wave` forwards `config_path` to `ticket_close`.
- `bong_herdr.py` decodes handoff files with UTF-8 replacement (`errors="replace"`) and tracks `previous_handoff_mtime_ns` alongside the SHA-256 digest so identical-text rewrites with a newer mtime count as fresh handoffs.
- Skills, references, and `tests/check_skill.py` tightened: `bong-orchestrate` routes non-worker gate failures and `blocked` tickets cleanly, defines parked states, and edits issues before `--refresh` when Verification is missing; `setup-bong-skills` handles failing `tools` checks and avoids blindly overwriting behavior-changing config keys on upgrade; `bong-triage` labels prototype-approval tickets with `prototype`; `bong-review` supports direct/`single`-mode reads from `ticket-<T>-checks.json` and `git show bong/spec-<N>:...`; `bong-plan` aligns Scale Gate with `AGENTS.md`; `bong-prototype` and `README.md` name `prepare-spec <N> --base <ref>`; `host-tools.md` clarifies defaults never apply to approval gates; `protocol.md` separates `closed` from `ticket-state`; `check_skill.py` enforces top-level vs subcommand option placement, literal `choices`, missing required options, and shorthand backtick calls.
- `bong_herdr.py ask` normalizes agent names to lowercase, and `spawn`/`escalate` serialize concurrent state updates safely.

### Upgrade notes

- In `herdr` mode, a config whose role names a harness other than `claude`, `codex`, `opencode` or `pi` together with a `model` or `effort` now fails validation (the `config` row of `preflight`). Clear those keys or switch the harness. In `subagents` and `single` mode it is only a `preflight` warning. A disabled Advisor is not checked.
- The review pane is now `spawn reviewer`, not `spawn worker --name reviewer-<T>`. Projects without `roles.reviewer` keep the old behaviour (a host reviewer subagent, or a pane with the worker's settings when the host has no subagents); the upgrade path does not add the key. Add `roles.reviewer` to review on another harness or model: in `herdr` mode the review then always runs in its pane.
- An `opencode` role's `model` is no longer passed as `-m`: it is reported as `dropped`. A user who needs a model flag for opencode passes it through `roles.<role>.extra_args`.
- A ticket at the human-escalation point can no longer be restarted, re-briefed or reset without a recorded answer. A ticket already past the cap needs `decision-open` and `decision-answer` (key and revision from the refusal's `decision` object) before Retry or Release.
- `bong_herdr.py reset-failures` now reads `.bong/config.json`, to check the cap.
- Outside `herdr` mode the role `agent`, `model` and `effort` settings were never applied; `preflight` now says so. Use `herdr` mode to run roles on different harnesses or models.
- All six skills now require script version 4 through `bong_flow.py preflight --need 4`. Projects set up at version 3 (for example from commit `5e4a35d`) must rerun `setup-bong-skills`: their scripts lack `spawn reviewer`, `record-host-run` and the failure-cap refusals that the skills and references now call, and `preflight --need 4` fails on them until they do.
- Projects set up earlier: run `setup-bong-skills`. Its upgrade path copies the scripts and reference files, runs `ensure-labels`, adds only the behaviour-preserving missing config keys (`runtime.worker_timeout_ms`, `runtime.check_timeout_s`, `roles.advisor.enabled: false`) and never overwrites `docs/rules.md` or `docs/principles.md`. It does not add `roles.reviewer` (see above) or `review.deep_paths`; a config without `review.deep_paths` has no config floor, so tickets are deep only when they declare it.
- Check commands in `.bong/config.json` under `checks` that use shell syntax must be wrapped in `sh -c '...'`.
- The Advisor needs `roles.advisor.enabled` set to `true`; configs without the key now have it off.
- `docs/rules.md` has no rules until it has a `## Rules` section; run `bong_flow.py rules --lint` to check it.
- Tickets gated with the previous scripts have no recorded Touches and Verification; run `gate-ticket` on them again before `land-ticket`.
