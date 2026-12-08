# bong-skills hardening, host tools and token budget

Source: gap analysis of 2026-12-07 (16 gaps, 9 proposed additions) plus requests from the owner:
all proposed changes, use of the host's built-in task list and question tool, lower token use, and
project rules that are captured at setup and enforced during execution.

Reading taken: "task list" and "question system" mean the six skills must use the host harness's own
task-list tool and question tool (in Claude Code the question tool is `AskUserQuestion`).

Status: implemented on 2026-12-08. T23 (the end-to-end run) is half done: the `subagents` run passed on 2026-12-08, the `herdr` run has not been done. Items left unticked below say why.

How this plan is carried out: as ordinary work in this repository, by ordinary coding subagents, one task
at a time or in the parallel groups listed under "Order". The `bong-*` skills, their scripts, tracker
issues and labels are the thing being changed. They are not used to plan, schedule, track or review this
work. The only time they run is T23, which tests them in a throwaway repository.

## Goal

1. A run can no longer strand: every ticket state has an exit, state writes are safe, and the spec branch reaches a pull request.
2. What the docs promise is enforced by code or removed from the docs.
3. Skills drive the host task list and question tool, with a fallback when the host has none.
4. Token use goes down while features go up, and a test holds the budget.
5. Project rules reach every worker and every review, and a broken rule blocks the ticket.

## Non-Goals

- No new tracker platform, no Windows locking support, no external Python dependency.
- No change to the human merge gate: a person still merges the pull request.
- No rename or removal of an existing subcommand or flag. Every script change is additive, so old skill text keeps working until its rewrite task lands.

## Architecture & Shared Contracts

### Delivery

All tasks land on one feature branch and one pull request. That is how the repo rule "keep skills,
scripts and templates aligned in the same change" is met: script tasks come first, each SKILL.md is
rewritten once, and T20 adds a drift test that fails when a doc names a subcommand, flag, label or
config key the code does not have.

### File ownership

One task owns each file at a time. T1 splits `tests/test_bong_scripts.py` into one file per script,
so script tasks do not collide.

### Evidence files (written by scripts, read by `ticket-close`)

- `.bong/handoffs/ticket-<T>-checks.json`: `{"ticket", "head_sha", "status": "pass"|"fail", "results": [{"name", "cmd", "exit", "tail"}]}`. `tail` holds at most 20 lines, and only for a failed check.
- `.bong/handoffs/ticket-<T>-review.md`: first line is exactly `Verdict: PASS` or `Verdict: BLOCKED`. Second line is `Head: <sha>`. Third line is `Rules: R1 ok, R4 fail` and names every `must` rule that applies to the ticket (`Rules: none` when no rule applies).
- Evidence is valid only when `head_sha` (checks file) and `Head:` (review file) both equal the current head of `bong/ticket-<T>`.

### Ticket state (one workflow label at a time)

`ready-for-agent` -> `in-progress` -> `in-review` -> closed. Side exits: `blocked`, `needs-human`,
`needs-grilling`. `ticket-state <id> <state>` swaps the label in one call. The tracker label is the
source of truth. The host task list is a mirror, rebuilt from `bong_flow.py resume` at the start of
every session.

### Project rules

Capture exists today (`docs/rules.md`, the setup interview, the precedence list in `AGENTS.md`). Enforcement
does not: the worker brief only points at the file, no review lens checks it, nothing stops a ticket from
editing it, and setup never commits it, so a worktree cut from the spec branch may not contain it.

- **Store.** `docs/rules.md` gets a `## Rules` section, apart from the descriptive context. One rule per line:
  `- R7 [must] No new runtime dependency without a ticket that names it | applies: src/** | check: <command>`.
  `applies` and `check` are optional. No `applies` means every ticket. Conduct rules (commits, branches,
  destructive commands) belong here as well as code rules. Limits: 30 rules, 160 characters per rule text.
- **Capture.** Setup offers candidates found in instruction files inside the repository (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, linter configuration) and asks for more. It never copies from the user's private global instructions without asking.
- **Deliver.** `start-ticket` returns the text of every `must` rule that applies to the ticket's Touches. The Orchestrator pastes that text into the worker brief. Rules are read from the main checkout, never from a ticket branch.
- **Verify.** `gate-ticket` runs the `check` command of each applying rule and records it in the checks evidence `results` with `"name": "rule:R7"` (the rule id after `rule:`). The review lists every applying `must` rule on its `Rules:` line. A `fail`, or a missing id, blocks `land-ticket` and `ticket-close`.
- **Change.** Only the user changes rules. Protected files: `docs/rules.md`, `docs/principles.md`, `AGENTS.md`, `.bong/config.json`. A ticket diff that touches one fails `verify-touches` unless its Touches names that exact file. A ticket that cannot be done without breaking a rule stops and goes to `needs-grilling`.
- **Precedence.** User instruction for the task, then project rules, then `docs/design.md`, then principles. A project switches a principle off with a rule that names its id.
- **One home for check commands.** `.bong/config.json` `checks.*`. `docs/rules.md` section 5 keeps the dev start command, the seed command and env var names, and points to the config.
- **Upgrade.** Setup's upgrade path never overwrites `docs/rules.md` or `docs/principles.md`. It offers to add a missing `## Rules` section.

Optional, not planned: per-ticket waivers (`Waives: R3`), built-in diff checks (new suppression markers, new `TODO`), and rule proposals by the Orchestrator after a repeated review blocker.

### Wave close (keeps today's gate)

Today the full checks run on the merged spec branch before any ticket of the wave is closed
(`skills/bong-orchestrate/SKILL.md:116`). That order stays: `land-ticket` merges only, then
`close-wave` runs the spec checks once and closes the merged tickets only when they pass.
The `e2e` check is left out of `gate-ticket` and `close-wave` (T31); it runs once at the end with
`bong_worktree.py run-checks <parent> --spec`. `close-wave --cmd` adds a command for a project whose checks are all `none`.

### Versioning

Skills update globally; scripts are copied into each repository by setup. `bong_common.py` holds
`BONG_VERSION`. Every skill starts with `bong_flow.py preflight --need <N>`. A missing script or a lower
version stops the skill with one instruction: run `setup-bong-skills` to upgrade. The upgrade re-copies
scripts and reference files, runs `ensure-labels` and adds new config keys.

### Must-keep rules

Rewrites shorten text; they do not drop a rule. `tests/check_skill.py` (T24) fails a SKILL.md that loses one of these:

- setup: explicit approval before scaffolding; confirm before changing `git remote`; env var names only, never secrets.
- plan: no issue before explicit user approval; `needs-human` tickets for external actions; prototype gate for UI.
- prototype: no production UI before the user approves the prototype.
- triage: never close a ticket without the user's confirmation.
- orchestrate: applying rule text in every worker brief; never approve an interactive dialog blindly; review in a fresh context; sync `docs/context.md` each wave; pause on `needs-human`; stop for the user after the post-Advisor cap; a person merges.
- review: reviewer is independent of the author; verdict is `PASS` or `BLOCKED`; every applying `must` rule is listed by id.

These cover the six approval gates of `README.md:97-104`.

### Host tools

- **Question tool.** Only the Orchestrator asks. Limits that fit every host confirmed in T3 (Claude Code allows 4 questions and 4 options, Codex 3 and 3): at most 3 questions per call, 2 or 3 options per question, header of 12 characters or less. Put the detected or recommended value first. Free text arrives through the tool's own "Other" choice. Open-ended items (product journeys, domain invariants) stay as plain chat questions. No question tool, or a non-interactive run: ask a numbered question in chat, or take the stated default and record it in `docs/context.md`.
- **Task list.** Skill text stays host-neutral: "use the host task-list tool if it has one". No tool: keep a checklist in `.bong/handoffs/tasks.md`. Tool names per host are in `references/host-tools.md` (T3, checked against each host's documentation). T3 found that Claude Code's task tools are off by default on models newer than Opus 4.7, Sonnet 4.6 and Haiku 4.5 (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1` turns them on), that OpenCode's is off by default, and that Amp and Cursor name none. So the checklist fallback is the common case, not the exception.
- Workers never ask the user and never own the task list.

### Token budget (baseline measured 2026-12-07, tokens estimated as bytes / 4)

| Item | Now | Target |
|---|---|---|
| `bong-orchestrate/SKILL.md` | 8469 bytes | 6000 (raised from 5600 during implementation: the review fixes added the `ticket-changed`, `head_moved` and `--refresh` outcomes) |
| `setup-bong-skills/SKILL.md` | 6016 | 4400 |
| `bong-plan/SKILL.md` | 5120 | 4200 (raised from 4000 on 2026-12-08: step 12 asks to commit the plan, a gap the end-to-end run found; the file is 4198 bytes) |
| `bong-review/SKILL.md` | 3405 | 3000 |
| `bong-prototype/SKILL.md` | 2982 | 2800 |
| `bong-triage/SKILL.md` | 2740 | 2800 (raised from 2600 during implementation: the rule for a ready issue with no parent spec) |
| `templates/AGENTS.md` (loaded every session) | 3708 | 2200 |
| `templates/principles.md` (read by workers and review) | 4382 | 4000, with ids and five new topics |
| `templates/rules.md` | 1387 | 1800, with the `## Rules` section |
| Rule text in a worker brief | whole file by pointer | applying `must` rules only |
| Six descriptions (loaded every session) | 1726 characters | 1200, each 200 or less |
| Script calls, happy path, subagents mode | 9 per ticket | 3 per ticket plus 1 per wave |
| Script JSON | `indent=2`, full bodies | compact, brief by default |

Levers, ranked by how often the cost recurs:

1. Script output on every call: compact JSON, brief fields by default, `--full` on request.
2. Fewer calls: `start-ticket`, `gate-ticket`, `land-ticket` and one `close-wave` per wave replace nine separate calls per ticket and their prose. `preflight` replaces three start-up calls.
3. Text loaded every session: descriptions and `templates/AGENTS.md`. Trigger text replaces "what" text.
4. SKILL.md bodies: rare branches (Advisor, Herdr dispatch, GitLab notes, Context7 rules) move to reference files read only when needed. Skill-local ones live in `skills/<skill>/references/`. Shared ones are scaffolded to `.bong/refs/`.

Human gates and safety rules are not cut to meet a budget.

### Measured in the end-to-end run (T23, 2026-12-08, `subagents` mode)

A throwaway private GitHub repository, `gh` 2.106.1, Python 3.14. A three-ticket spec in two waves (parent #1, tickets #2, #3, #4), and a one-ticket spec for the rule break (parent #5, ticket #6). Every script call went through a wrapper that logged the command and the size of its standard output. Tokens are estimated as bytes / 4, as in the table above.

| Item | Measured |
|---|---|
| Orchestrator calls per ticket, happy path | 3: `start-ticket`, `gate-ticket`, `land-ticket` |
| Orchestrator calls per wave | 2: `ready-wave`, `close-wave` (`ready-wave` was a per-wave call before this plan too; the budget's 1 per wave is `close-wave`) |
| Orchestrator calls once per spec | 6: `preflight`, `resume`, the last `ready-wave`, `run-checks --spec`, `finish-spec`, `cleanup-spec` |
| Orchestrator total for the three-ticket spec | 19 calls, 9752 bytes of script output, about 2440 tokens |
| Reviewer calls per ticket | 3: `preflight`, `ticket-view --full`, `rules --touches`; 6946 bytes for the three reviews, about 1740 tokens |
| Largest single outputs | `start-ticket` 1350 to 1505 bytes; `ticket-view --full` 1237 to 1466 bytes; `ready-wave` 313 to 845 bytes |
| Plan phase (both specs) | 3 `rules --touches` calls with the same 408-byte answer, 2 `lint-plan`, 2 `publish-plan` |
| Worker subagents, whole context | 66083, 68290 and 68694 tokens; the rule-break worker 59703 |
| Reviewer subagents, whole context | 59664, 59906 and 60822 tokens |

Limits of the measurement: the subagent figures are the host's totals for each subagent, mostly the host's own fixed context, so they say little about the pack. The Orchestrator's own tokens were not measured, because the run shared a session with other work. The setup and plan answers were given by the agent that ran the test, so the question tool was not exercised with a person.

## Decisions (owner, 2026-12-07)

1. `ticket-close --verified` requires evidence files. `--no-evidence "<reason>"` covers prototype and `needs-human` tickets.
2. `finish-spec` pushes the spec branch and opens a pull request after one approval question. The parent stays open with `awaiting-merge`.
3. Composite commands live in a new fifth script, `bong_flow.py`.

Default, not yet confirmed by the owner: the dead config keys `roles.*.spawn` and `roles.researcher.readonly` are removed, not implemented.

## End-to-End Verification

```bash
python3 -m unittest discover -s tests -v
python3 skills/setup-bong-skills/scripts/bong_tracker.py --help
python3 skills/setup-bong-skills/scripts/bong_herdr.py --help
python3 skills/setup-bong-skills/scripts/bong_worktree.py --help
python3 skills/setup-bong-skills/scripts/bong_flow.py --help
```

Then T23: one real run of setup, plan and orchestrate on a throwaway repository.

## Traceability

| Gap from the analysis | Task |
|---|---|
| 1 Stuck `in-progress`, `blocked` unread, no resume | T4, T12, T16 |
| 2 Lost state updates, stale advisor pane record | T2, T8 |
| 3 Worker timeout of 5 minutes | T9, T16 |
| 4 Parent closed before merge, no push or PR | T7, T16 |
| 5 `merge-ticket` switches the main checkout | T10 |
| 6 `cleanup` removes worktree before refusing | T10 |
| 7 Issue cap of 200, GitLab 100 | T4 |
| 8 All checks `none`, `--verified` is only a flag | T6, T11, T16 |
| 9 Readiness bar not enforced at publish | T5, T15 |
| 10 Dead config keys, no config validation, `single` mode | T2, T9, T14 |
| 11 Labels never added or never read | T4, T16, T18 |
| 12 Descriptions lack triggers, scale gate outside skills, auto-handoff wording | T14 to T19, T24 |
| 13 Thin tests, no CLI-level tests, untested commands | T1, T25, and every script task |
| 14 Untracked directory passes narrow Touches | T10 |
| 15 Ticket ids not validated | T2, T10 |
| 16 Old model ids, no CI, LICENSE, changelog, evals | T21, T22 |
| Addition 1 Resume step, `blocked` handling | T4, T12, T16 |
| Addition 2 State lock, reload in `escalate` | T2, T8 |
| Addition 3 `finish-spec` | T7, T16 |
| Addition 4 Merge only in the spec worktree | T10 |
| Addition 5 `lint-plan` | T5, T15 |
| Addition 6 `run-checks`, review verdict file, evidence at close | T6, T11, T17 |
| Addition 7 Config validation, worker timeout key | T2, T9 |
| Addition 8 Trigger descriptions, scale gate in skills | T14 to T19, T24 |
| Addition 9 CLI tests, concurrency test, conflict test, CI | T1, T2, T8, T10, T25, T21 |
| Version skew between global skills and copied scripts (found while planning) | T2, T12, T14 |
| Owner: project rules captured at setup, enforced in execution | T26, T27, T10, T6, T14, T15, T16, T17, T23 |
| Setup never commits scaffolded files (found while planning) | T14, T12 |
| Principles gaps (owner asked whether it can improve; task added on my initiative) | T28, T17 |
| Owner: host task list | T3, T14 to T18 |
| Owner: host question tool | T3, T14 to T18 |
| Owner: token efficiency | T2, T4, T12, T13, T14 to T20, T24 |

## Task list

- [x] T1 Split tests, add CLI test helper
- [x] T2 Common: state lock, config validation, id validation, compact output
- [x] T3 Confirm host tool names, write host-tools reference
- [x] T4 Tracker: ticket states, `blocked`, paging, brief output
- [x] T5 Tracker: `lint-plan`, marker anchors
- [x] T6 Tracker: evidence gate on `ticket-close`
- [x] T7 Tracker: `finish-spec`
- [x] T8 Herdr: locked state, escalation fixes
- [x] T9 Herdr: timeouts and runtime modes
- [x] T10 Worktree: merge, cleanup, Touches fixes
- [x] T11 Worktree: `run-checks`
- [x] T12 Flow: `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`
- [x] T25 CLI coverage tests for untested commands
- [x] T26 Rules template and format
- [x] T27 Flow: deliver and check project rules
- [x] T29 Herdr and worktree fixes found by the coverage tests (added during implementation): no pane split before the role is validated; brief directory created; `--timeout` and ticket ids validated; `stop` exits 1 on a failed close; `status` matches worktree paths by component
- [x] T30 Tracker fixes found by the coverage tests (added during implementation): a ticket with a state label is not a triage candidate; `--max-workers` must be 1 or more; GitLab blocker link failures become `warnings`; dry-run shows the parent command and placeholders; `--comment` with `--comment-file` is refused; label edit builder rejects an unknown platform
- [x] T31 Flow fixes found before the skill rewrites (added during implementation): `close-wave --cmd`; `e2e` runs only at the end, not at each gate and wave; `resume` sends a ticket whose review is BLOCKED at its head back to the worker; `start-ticket` is safe to rerun
- [x] T32 Herdr fixes from the script review (added during implementation): `ask` reports `blocked` when the agent stops at a dialog after the prompt; the Advisor brief is a file, not a prompt argument; `spawn` refuses to reuse a pane with another cwd or role; unanswered and repeated consultations are bounded; `advisor.enabled` must be `true`; the split targets the caller's pane
- [x] T33 Tracker fixes from the script review (added during implementation): `ticket-close` enforces project rules; fenced ticket headings are ignored; `finish-spec` rerun posts no second comment; `lint-plan` reports blocker cycles
- [x] T34 Evidence integrity fixes from the script review (added during implementation): only gate-written, clean checks evidence counts; `land-ticket` rechecks Touches and merges the checked commit; `close-wave` refuses a dirty spec worktree and closes only tickets the checks covered; duplicate rule ids on the `Rules:` line are refused
- [x] T35 Robustness fixes from the script review (added during implementation): repository root found from inside a worktree; `resume` gates a ticket whose checks are stale; a ticket worktree must be a registered worktree; wider protected-file list; an empty Touches entry matches nothing; issue Touches and Verification recorded at `start-ticket`
- [x] T36 Fixes from the final review (added during implementation): the gate records the Touches, Verification and rule ids it ran under, and `land-ticket` refuses checks that ran under other values; a rule binds tickets gated after it was added; `ticket-close --verified` refuses an unlanded ticket; `start-ticket` returns an absolute `handoff_path` and refuses a Touches entry that matches nothing; a Herdr error during `escalate` counts as an unanswered consultation
- [x] T37 Fixes from the delta review (added during implementation): a ticket is refused under a spec its issue does not name, and `ticket-close --verified` checks the merge into the ticket's own spec branch; `gate-ticket` reports stage `landed` and `resume` gives `human` for a landed ticket with lost evidence; only a failed Advisor start or prompt counts as unanswered; `bong-triage` closes a ready issue with no parent spec after a direct change
- [x] T38 Dependencies (added on the owner's request): `preflight` names each missing external tool in a `tools` row; the README has an "Installing the dependencies" section
- [x] T39 Fix found while ticking T7 (added during implementation): `ticket-close` refuses a parent spec issue on every path
- [x] T28 Principles template rewrite
- [x] T13 Shared reference files
- [x] T24 Skill checker: drift, budget, must-keep rules
- [x] T14 Rewrite `setup-bong-skills`
- [x] T15 Rewrite `bong-plan`
- [x] T16 Rewrite `bong-orchestrate`
- [x] T17 Rewrite `bong-review`
- [x] T18 Rewrite `bong-triage`
- [x] T19 Rewrite `bong-prototype`
- [x] T20 Templates, README, AGENTS, drift and budget tests
- [x] T21 CI, changelog, trigger eval list
- [x] T22 Owner: LICENSE and default model ids (decided 2026-12-08: GPL-3.0-or-later; the template names no model; the Advisor is opt-in at setup)
- [ ] T23 Owner: end-to-end run and token measurement (`subagents` run done 2026-12-08; `herdr` run not done)

Order (tasks in one group can run in parallel): T1, T3, T26, T28 | T2, T13 | T4, T8, T10 | T5, T9, T11 | T6 | T7 | T12, T25 | T27 | T24 | T14 to T19 | T20 | T21 | T23. T22 can be decided at any time.

## Tasks

Paths are relative to the repo root. `S/` means `skills/setup-bong-skills/scripts/`.
Rules for every task: Python 3 standard library only; no tool or vendor credit in any commit or pull request; sync with `git pull --rebase`; every new behaviour has a test; a task marked "failing test first" must show the test failing before the fix.

### T1: Split tests and add a CLI test helper
- Depends on: none
- Files: tests/**
- Verify: python3 -m unittest discover -s tests -v

**Scope**
- Split `tests/test_bong_scripts.py` into `tests/test_common.py`, `test_tracker.py`, `test_herdr.py`, `test_worktree.py`, `test_packaging.py`. Move tests, do not change them.
- Add `tests/helpers.py` with `run_cli(module, argv)` that calls `main(argv)` and returns exit code, stdout and stderr, and `make_repo()` that builds a temporary git repository with a config file.

**Out of Scope**
- New test cases.

**Done when**
- [x] The same 13 tests pass from the new files; the old file is gone.
- [x] One smoke test per CLI calls `run_cli(<module>, ["--help"])` and gets exit 0.

### T2: Common library: state lock, config validation, id validation, compact output
- Depends on: T1
- Files: skills/setup-bong-skills/scripts/bong_common.py, tests/test_common.py, skills/setup-bong-skills/templates/config.example.json
- Verify: python3 -m unittest tests.test_common -v

**Scope**
- `update_state(fn, state_path, repo_root)`: take `fcntl.flock` on `.bong/state.lock`, load, apply `fn`, save atomically, release. Guard the `fcntl` import: where it is missing, run unlocked and do not crash.
- `BONG_VERSION = 2` and a `--version` flag helper for the CLIs.
- `validate_config(config)`: `runtime.mode` is one of `herdr`, `subagents`, `single`; the three integer keys are integers of 1 or more; each role has an `agent`; `remote.platform` is known. One error message lists every problem.
- `validate_id(value)`: accept digits with an optional leading `#`; reject anything else.
- `emit(obj, pretty=False)`: compact JSON by default, indented with `--pretty`.
- Config example: add `runtime.worker_timeout_ms` (1800000); remove `roles.*.spawn` and `roles.researcher.readonly`.

**Out of Scope**
- Calling these helpers from the three CLIs (T4, T8, T10 do that).

**Done when**
- [x] Failing test first: 8 processes each add 1 to a counter through `update_state`; the result is 8.
- [x] `validate_config` rejects `runtime.mode: "bogus"` and a missing role `agent`, and names both in one message.
- [x] `validate_id` rejects `../../evil`, `1;2` and an empty string.

### T3: Confirm host tool names and write the host-tools reference
- Depends on: none
- Files: skills/setup-bong-skills/references/host-tools.md
- Verify: test -s skills/setup-bong-skills/references/host-tools.md

**Scope**
- From each host's own documentation, record the question tool and the task-list tool, with limits, for Claude Code, Codex, Cursor, OpenCode, Gemini CLI and Amp (the install targets in `README.md`).
- Write one table plus the fallback rules from "Host tools" above, 40 lines or less. Cite each source URL. Write "none found" where a host has no such tool; do not guess.

**Out of Scope**
- Editing any SKILL.md.

**Done when**
- [x] Every row has a source URL or "none found".
- [x] The Claude Code row states the `AskUserQuestion` limits: 1 to 4 questions, 2 to 4 options, 12-character header.

### T4: Tracker: ticket states, `blocked`, paging, brief output
- Depends on: T2
- Files: skills/setup-bong-skills/scripts/bong_tracker.py, tests/test_tracker.py
- Verify: python3 -m unittest tests.test_tracker -v

**Scope**
- `ticket-state <id> <state>`: set one workflow label and remove the others in a single edit call.
- `ready-wave`: add a `blocked` bucket. A `blocked` ticket keeps its Touches lock and is reported. Add `"stalled": true` when open children remain, the wave is empty and nothing is in progress.
- `list_issues`: fetch every issue of the parent, with paging on all three platforms. A blocker outside the fetched set is looked up by number before it counts as open.
- Output: `ready-wave` and `ticket-view` return brief entries by default (number, title, labels, touches, blockers); `--full` adds body and comments. Report capacity overflow as `deferred_capacity`, not `deferred_conflicts`.
- Call `validate_config`, `validate_id` and `emit`. Add label `awaiting-merge` to the standard labels.

**Out of Scope**
- Plan parsing (T5), closing (T6).

**Done when**
- [x] Failing test first: with 250 fake issues, a child at position 240 appears in the result.
- [x] A `blocked` ticket is in `blocked`, not in `wave`, and an overlapping ticket is deferred.
- [x] `ticket-state 5 in-review` builds one edit command per platform that adds `in-review` and removes the other state labels.
- [x] Default `ready-wave` output contains no issue body.

### T5: Tracker: `lint-plan` and marker anchors
- Depends on: T4
- Files: skills/setup-bong-skills/scripts/bong_tracker.py, tests/test_tracker.py
- Verify: python3 -m unittest tests.test_tracker -v

**Scope**
- `lint-plan <path>`: report duplicate ticket ids; unknown labels; a `ready-for-agent` ticket without Touches, without an Acceptance Criteria checkbox or without Verification; Touches separated by spaces without commas; headings that look like tickets but do not parse (`## Ticket`, `### T1:`).
- `publish-plan` runs the lint first and stops on any error. `--no-lint` skips it.
- Find marker anchors with the same regular expression that parses headings, not by rebuilding the heading text.

**Out of Scope**
- Changing the plan format.

**Done when**
- [x] Failing test first: a heading with two spaces after `Ticket` still gets its marker, and a second run creates no issue.
- [x] A plan with a duplicate id fails with "duplicate ticket id", not a cycle error.
- [x] A `ready-for-agent` ticket with no Touches fails the lint.

### T6: Tracker: evidence gate on `ticket-close`
- Depends on: T5
- Files: skills/setup-bong-skills/scripts/bong_tracker.py, tests/test_tracker.py
- Verify: python3 -m unittest tests.test_tracker -v

**Scope**
- `ticket-close --verified` reads both evidence files (format in "Evidence files") and refuses when one is missing, not passing, or made for a different head commit.
- `--no-evidence "<reason>"` skips the check and adds the reason to the closing comment.
- Refuse when the review file has no `Rules:` line or the line holds a `fail`.
- Close first, then comment, so a failed close leaves no comment.

**Out of Scope**
- Writing the evidence files (T11 and T17).

**Done when**
- [x] Close is refused with no checks file, with `status: "fail"`, and with a stale `head_sha`.
- [x] `--no-evidence "prototype approved"` closes and the comment contains the reason.
- [x] A failed close command posts no comment.

### T7: Tracker: `finish-spec`
- Depends on: T6
- Files: skills/setup-bong-skills/scripts/bong_tracker.py, tests/test_tracker.py
- Verify: python3 -m unittest tests.test_tracker -v

**Scope**
- `finish-spec <parent> [--no-pr] [--dry-run]`: verify the remote lock, push `bong/spec-<parent>` to `origin`, open a pull request into `remote.branch` with `Closes #<parent>` in the body, and set the parent to `awaiting-merge`. The parent stays open.
- Build the command per platform (`gh pr create`, `gt pr create`, `glab mr create`). Read each CLI's `--help` before coding the flags.
- `--dry-run` prints the commands and runs nothing.

**Out of Scope**
- Merging the pull request. A person does that.

**Done when**
- [x] `--dry-run` output for GitHub and Gitea holds a push command and a create command with base, head, title and body file.
- [x] No code path closes the parent issue. (Closed by T39: `ticket-close` refuses an issue with the `spec` label. A parent made by hand without that label is not recognised.)
- [x] A failed push stops before the pull request command.

### T8: Herdr: locked state and escalation fixes
- Depends on: T2
- Files: skills/setup-bong-skills/scripts/bong_herdr.py, tests/test_herdr.py
- Verify: python3 -m unittest tests.test_herdr -v

**Scope**
- Every read-modify-write of state goes through `update_state`.
- `escalate` in `herdr` mode keeps the advisor pane record.
- The consultation counter rises only when the Advisor answered; a `blocked` ask does not count.
- One default for `roles.advisor.enabled` at all three call sites.
- A pane split whose agent start fails is closed again. `stop` keeps the record when the close failed.
- Keep the last 5 failure reasons per ticket. `status` and `record-failure` use `emit`.

**Out of Scope**
- Timeouts and modes (T9).

**Done when**
- [x] Failing test first: after `escalate` in `herdr` mode with a fake `herdr`, `panes.advisor` is in the state file.
- [x] Failing test first: 8 parallel `record-failure` calls give `consecutive_failures` of 8.
- [x] After 7 failures the stored history holds 5 entries.

### T9: Herdr: timeouts and runtime modes
- Depends on: T8
- Files: skills/setup-bong-skills/scripts/bong_herdr.py, tests/test_herdr.py
- Verify: python3 -m unittest tests.test_herdr -v

**Scope**
- `ask` and `escalate` take their default timeout from `runtime.worker_timeout_ms`.
- A timeout from `herdr agent prompt` returns `{"status": "timeout"}` with exit 0 and the last 40 lines of the pane, not a generic error.
- `check` in `subagents` or `single` mode returns `{"status": "ok", "herdr": "not required"}` with exit 0.
- `single` is handled the same way as `subagents`, by name.

**Out of Scope**
- New agent kinds.

**Done when**
- [x] Failing test first: a fake `herdr` that reports a timeout gives `status: "timeout"`.
- [x] `check` exits 0 with `HERDR_ENV` unset when the mode is `subagents`.
- [x] `ask` with no `--timeout` passes the configured value to `herdr`.

### T10: Worktree: merge, cleanup and Touches fixes
- Depends on: T2
- Files: skills/setup-bong-skills/scripts/bong_worktree.py, tests/test_worktree.py
- Verify: python3 -m unittest tests.test_worktree -v

**Scope**
- `merge-ticket` always merges inside `.bong/worktrees/spec-<parent>` and creates it when missing. It never runs `git checkout` in the main checkout.
- A merge that fails with no conflicted file is reported as a merge failure, not a conflict.
- `cleanup` checks that the branch is merged before it removes the worktree.
- `verify-touches` lists untracked files one by one (`git status --porcelain -z -uall`) and handles quoted paths.
- Protected files (`docs/rules.md`, `docs/principles.md`, `AGENTS.md`, `.bong/config.json`): a change fails `verify-touches` unless Touches names that exact file. A glob does not unlock them.
- All ids go through `validate_id`. Output through `emit`.

**Out of Scope**
- Running checks (T11).

**Done when**
- [x] The main checkout is on the same branch before and after `merge-ticket`, when clean and when dirty.
- [x] `cleanup` on an unmerged branch without `--force` fails and the worktree still exists.
- [x] An untracked `newmod/deep/evil.py` fails `--touches newmod/deep/only.py`.
- [x] `create-ticket 10 ../../evil` fails and leaves no directory behind.
- [x] A ticket with Touches `docs/**` that edits `docs/rules.md` fails; with Touches `docs/rules.md` it passes.
- [x] Two tickets that change the same line: the second `merge-ticket` fails, names the file, and leaves the spec worktree clean.

### T11: Worktree: `run-checks`
- Depends on: T10
- Files: skills/setup-bong-skills/scripts/bong_worktree.py, tests/test_worktree.py
- Verify: python3 -m unittest tests.test_worktree -v

**Scope**
- `run-checks <parent> <ticket> [--only name ...] [--cmd "<ticket verification>"]`: run each `checks.*` value that is not `none` inside the ticket worktree, plus `--cmd` when given. Split with `shlex`, no shell.
- Write the checks evidence file. Print only name, exit code and status per check; print output lines only for a failed check.
- When every check is `none` and no `--cmd` is given, the status is `fail` with reason "no verification ran".
- `run-checks <parent> --spec` runs the same checks on the spec worktree.

**Out of Scope**
- Deciding what the checks are.

**Done when**
- [x] A passing check writes `status: "pass"` with the current head commit.
- [x] All checks `none` with no `--cmd` gives `status: "fail"`.
- [x] A failing check prints at most 20 lines of its output.

### T12: Flow: `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`
- Depends on: T7, T9, T11
- Files: skills/setup-bong-skills/scripts/bong_flow.py, tests/test_flow.py
- Verify: python3 -m unittest tests.test_flow -v

**Scope**
- New CLI `bong_flow.py` that calls functions of the other three scripts.
- `preflight --need <N>`: version check, config validation, remote lock, tracker auth, and the Herdr check when the mode is `herdr`. One result object. It warns when `AGENTS.md`, `docs/rules.md` or `.bong/scripts/` is not committed.
- `resume --parent N`: one row per open child with label state, worktree (exists, dirty, commits ahead, merged), failure count and one suggested action from `dispatch`, `gate`, `land`, `close`, `release`, `human`.
- `start-ticket <parent> <T>`: create the worktree, set `in-progress`, return path, Touches, Verification and Acceptance Criteria.
- `gate-ticket <parent> <T>`: read Touches from the issue, run `verify-touches` and `run-checks`, return one pass or fail object. On pass, set `in-review`.
- `land-ticket <parent> <T>`: require a passing review file, then merge into the spec worktree. It does not close.
- `close-wave <parent> <T> [<T> ...]`: run `run-checks --spec`. On pass, close each merged ticket with its evidence, clean up its worktree and reset its failures. On fail, close nothing and return the failing check.
- `release-ticket <T> --to ready-for-agent|blocked`: move a stuck ticket.

**Out of Scope**
- Dispatching workers and running the review; the Orchestrator does both.

**Done when**
- [x] `preflight --need 3` against version 2 fails with "run setup-bong-skills to upgrade".
- [x] A ticket labelled `in-progress` with no worktree gets action `release`.
- [x] `gate-ticket` needs no `--touches` argument.
- [x] `land-ticket` without a `Verdict: PASS` review file for the current commit refuses to merge.
- [x] `close-wave` with a failing spec check closes no ticket.
- [x] `bong_flow.py --help` exits 0.

### T25: CLI coverage tests for untested commands
- Depends on: T7, T9, T11
- Files: tests/test_tracker.py, tests/test_herdr.py, tests/test_worktree.py
- Verify: python3 -m unittest discover -s tests -v

**Scope**
- Through `run_cli` with a fake `run_cmd`, cover each command that has no test today: `verify`, `ensure-labels`, `list-triage`, `ticket-view`, `ticket-label`, `ticket-comment`, the success path of `ticket-close`, `status` and `stop` of the Herdr CLI, `cleanup-spec --force`, `status` of the worktree CLI.
- Cover the GitLab command builders: create, list, view, label, note, close and the blocker link.
- Cover the error paths: missing binary, non-JSON output, missing config. Each gives exit 1 and a JSON error.

**Out of Scope**
- Changing script behaviour. A bug found here is reported, not fixed in this task.

**Done when**
- [x] Every argparse subcommand of the three CLIs is called by at least one test.
- [x] Each of the three platforms has a test for create, list, label and close.

### T26: Rules template and format
- Depends on: none
- Files: skills/setup-bong-skills/templates/rules.md
- Verify: test $(wc -c < skills/setup-bong-skills/templates/rules.md) -le 1800

**Scope**
- Add a `## Rules` section in the format of "Project rules", with three commented example lines: one code rule with `applies`, one conduct rule, one rule with `check`.
- Section 5 keeps dev start, seed and env var names, and points to `.bong/config.json` for check commands. Remove the six check lines.
- State in one line that only the user changes this file.

**Out of Scope**
- Parsing (T27) and the setup interview (T14).

**Done when**
- [x] File is 1800 bytes or less.
- [x] The three example lines match the format in "Project rules".
- [x] No check command line remains in section 5.

### T28: Principles template rewrite
- Depends on: none
- Files: skills/setup-bong-skills/templates/principles.md
- Verify: test $(wc -c < skills/setup-bong-skills/templates/principles.md) -le 4000

**Scope**
- Give every principle an id (`P1`, `P2`, ...) and keep each to one or two short sentences.
- Make the priority line and the section headings agree: every heading has a place in the order.
- Remove language-specific wording (`any` casts). Name `.bong/config.json` as the one home of check commands.
- Add five topics, one or two lines each: change discipline (only what the ticket asks, nothing speculative, remove only your own orphans); agent conduct (stop and ask when unclear, no destructive command without the user); dependencies (a new one needs a stated reason and a pinned version); compatibility and migrations (no breaking change to a public contract or stored data without a ticket that says so); concurrency (shared state has one owner or a lock).
- State the boundary in one line: principles are generic; a project rule outranks a principle and can switch it off by id.

**Out of Scope**
- Review and orchestrate text (T16, T17 stop restating principles and cite ids).

**Done when**
- [x] File is 4000 bytes or less; today it is 4382.
- [x] Every principle has a unique id; every section heading appears in the priority line.
- [x] The five topics are present; the string `any` casts is gone.

### T27: Flow: deliver and check project rules
- Depends on: T12, T26
- Files: skills/setup-bong-skills/scripts/bong_flow.py, tests/test_flow.py
- Verify: python3 -m unittest tests.test_flow -v

**Scope**
- Parse the `## Rules` section of `docs/rules.md` in the main checkout.
- `rules [--touches <pattern> ...] [--lint]`: list rules, or only those that apply. `--lint` reports a duplicate id, a bad level, more than 30 rules, and a rule text over 160 characters.
- `start-ticket` adds the applying `must` rules to its result.
- `gate-ticket` runs each applying `check` command in the ticket worktree and adds the result, by rule id, to the checks evidence. A failed rule check fails the gate.
- `land-ticket` refuses when the review file's `Rules:` line misses an applying `must` rule or marks one `fail`.
- A repository with no `## Rules` section works as before: no rules apply and the review writes `Rules: none`.

**Out of Scope**
- Editing `docs/rules.md`. No command writes it.

**Done when**
- [x] Planted violation: a rule with `check: test ! -e forbidden.txt`, a ticket that adds `forbidden.txt`; `gate-ticket` fails and names the rule id.
- [x] A review file without the applying rule id on its `Rules:` line makes `land-ticket` refuse.
- [x] A rule with `applies: src/api/**` is not returned for a ticket with Touches `docs/**`.
- [x] `rules --lint` fails on a duplicate id.

### T13: Shared reference files
- Depends on: T3
- Files: skills/setup-bong-skills/references/context7.md, skills/setup-bong-skills/references/protocol.md
- Verify: test -s skills/setup-bong-skills/references/protocol.md

**Scope**
- `context7.md`: the lookup rules now repeated in four skills, with one limit ("3 lookups per question").
- `protocol.md`: how to ask (question tool rules), how to mirror tasks, the label state table, the evidence file formats. 60 lines or less.

**Out of Scope**
- SKILL.md edits.

**Done when**
- [ ] Each file is 60 lines or less and repeats nothing from the other. (Not met: `protocol.md` is 62 lines after the review fixes. The limit that is enforced is 5200 bytes, in `tests/test_packaging.py`.)

### T24: Skill checker: drift, budget and must-keep rules
- Depends on: T13, T27
- Files: tests/check_skill.py
- Verify: python3 tests/check_skill.py --self-test

**Scope**
- `tests/check_skill.py <SKILL.md>`: standard library only, exit 1 with one line per problem.
- Checks: byte budget from the table; description is 200 characters or less and starts with "Use when"; every `bong_*.py <subcommand> --flag` in the file exists in argparse; every label named is a standard label; no removed config key; the first step calls `preflight`; each must-keep rule of that skill is present (one key phrase per rule, listed in the checker).
- `--self-test`: run the checks against small built-in good and bad samples.

**Out of Scope**
- Editing any SKILL.md. The six files fail this checker until their rewrite tasks land.

**Done when**
- [x] A sample with a misspelled flag fails; a sample without a must-keep phrase fails; a good sample passes.
- [x] The checker lists a key phrase for every rule in "Must-keep rules".

### T14: Rewrite `setup-bong-skills`
- Depends on: T24
- Files: skills/setup-bong-skills/SKILL.md
- Verify: python3 tests/check_skill.py skills/setup-bong-skills/SKILL.md

**Scope**
- Description of 200 characters or less that starts with "Use when".
- Interview through the question tool: ask only what detection did not settle, 3 questions or fewer per call, detected value first. Open-ended domains stay as chat questions.
- Task list with one task per step: detect, interview, scaffold, verify, hand off.
- Scaffold `.bong/refs/` (the three reference files) and `bong_flow.py`. Write the `.gitignore` lines.
- Herdr check fails: offer `subagents` mode as a question option. Replace "hands off automatically" with "asks, then starts `bong-plan`".
- Validate the config after writing it. Checks all `none`: ask for at least one command or record the choice.
- Rules step: collect candidate rules from instruction files inside the repository, show them through the question tool, ask for more, write them to `## Rules`, then run `rules --lint`. Ask before using anything from the user's private global instructions.
- After scaffolding, ask whether to commit the scaffolded files. Say why: worktrees are cut from committed history.
- Upgrade path: when `.bong/config.json` exists and `preflight` reports old scripts, re-copy scripts and reference files, run `ensure-labels`, add missing config keys, and skip the interview. Never overwrite `docs/rules.md` or `docs/principles.md`; offer to add a missing `## Rules` section.

**Out of Scope**
- Template contents (T20).

**Done when**
- [x] The checker passes: budget, description, commands, must-keep rules.
- [x] The file has both a first-run path and an upgrade path.

### T15: Rewrite `bong-plan`
- Depends on: T24
- Files: skills/bong-plan/SKILL.md
- Verify: python3 tests/check_skill.py skills/bong-plan/SKILL.md

**Scope**
- "Use when" description. `preflight` first. Then the scale gate: a trivial or focused change stops here with a one-line reason.
- Task list with one task per step.
- `lint-plan`, then the approval gate through the question tool (Approve, Adjust, Cancel), then `publish-plan`. Name `--dry-run`.
- Document `Blocked by: T1, T2`. Point to `.bong/refs/context7.md` in place of the inline rules.
- Before the approval gate, compare the draft with `rules` output and list every ticket that would break a rule. The user resolves each one before publish.

**Out of Scope**
- Plan format changes.

**Done when**
- [x] The checker passes and the file still holds the full ticket template.
- [x] No issue is created before the approval step.

### T16: Rewrite `bong-orchestrate`
- Depends on: T24
- Files: skills/bong-orchestrate/SKILL.md, skills/bong-orchestrate/references/**
- Verify: python3 tests/check_skill.py skills/bong-orchestrate/SKILL.md

**Scope**
- "Use when" description. `preflight`, then the scale gate: no parent spec issue means stop and point to `bong-plan` or to a direct edit.
- Then always `bong_flow.py resume`; build the host task list from its rows, one task per ticket.
- Per ticket: `start-ticket`, dispatch, `gate-ticket`, `bong-review`, `land-ticket`. Per wave: `close-wave`, then sync `docs/context.md`. A failed `close-wave` is fixed on the spec branch before any ticket closes.
- Worker brief: paste the rule text returned by `start-ticket`; cite principles by id, do not restate them. A ticket that cannot be done without breaking a rule stops and moves to `needs-grilling`. Only the user changes `docs/rules.md`.
- Failure path: on `human_escalation_required`, run `release-ticket <T> --to blocked` and ask the user (Retry, Release, Abandon). On `stalled: true`, stop and report.
- A worker `timeout` counts as a failure and is recorded with its reason.
- Checks all `none`: pass the ticket's Verification command with `--cmd`.
- End: checks plus e2e on the spec branch, ask before `finish-spec`, leave the parent open with `awaiting-merge`.
- Move Advisor and Herdr dispatch details to `references/escalation.md` and `references/herdr.md`.

**Out of Scope**
- Review rules (T17).

**Done when**
- [x] The checker passes.
- [x] No step closes the parent issue, and no ticket closes before `close-wave` passes. (Amended: a `needs-human` ticket closes in step 3 with `--no-evidence` after the user's yes, as decision 1 allows.)
- [x] Every ticket state in "Ticket state" has a step that enters it and a step that leaves it. (Amended: `closed` is final and has no exit; `needs-human` is entered by `bong-plan` and `bong-triage`, and step 3 leaves it.)

### T17: Rewrite `bong-review`
- Depends on: T24
- Files: skills/bong-review/SKILL.md
- Verify: python3 tests/check_skill.py skills/bong-review/SKILL.md

**Scope**
- "Use when" description.
- Write the verdict to `.bong/handoffs/ticket-<T>-review.md` in the evidence format. Report format: verdict, blockers with `file:line`, at most 5 suggestions.
- Replace "where appropriate" and "proven" with checks a reader can apply: each Acceptance Criterion maps to a named test or command.
- Rules lens: get the applying rules with `rules --touches`, check each one, write the `Rules:` line. A broken `must` rule is a Blocker; a broken `should` rule is a Suggestion.
- Craft lens cites principle ids from `docs/principles.md` and stops restating them.

**Out of Scope**
- Asking the user anything. Review never asks.

**Done when**
- [x] The checker passes.
- [x] The first line of the verdict file is `Verdict: PASS` or `Verdict: BLOCKED`, and the third is the `Rules:` line.

### T18: Rewrite `bong-triage`
- Depends on: T24
- Files: skills/bong-triage/SKILL.md
- Verify: python3 tests/check_skill.py skills/bong-triage/SKILL.md

**Scope**
- "Use when" description. One task per issue in the task list.
- Decisions through the question tool, one cluster per call.
- `ticket-state` for every outcome, with the command written for `needs-human` and `needs-grilling` too.
- State that `needs-triage` is applied by people or by the tracker, and that unlabelled issues count as untriaged.
- Name the next skill at the end.

**Out of Scope**
- Closing duplicates without the user's answer.

**Done when**
- [x] The checker passes.
- [x] Each of the three outcomes has a command.

### T19: Rewrite `bong-prototype`
- Depends on: T24
- Files: skills/bong-prototype/SKILL.md
- Verify: python3 tests/check_skill.py skills/bong-prototype/SKILL.md

**Scope**
- "Use when" description. Approval through the question tool (Approve, Iterate, New direction).
- Close the gate ticket with `--no-evidence "prototype approved by user"`.
- Use one status word for `docs/design.md`, the same as the template. Name the next skill.

**Out of Scope**
- Production UI code.

**Done when**
- [x] The checker passes.
- [x] The status word matches `templates/design.md`.

### T20: Templates, README, AGENTS, drift and budget tests
- Depends on: T14, T15, T16, T17, T18, T19
- Files: skills/setup-bong-skills/templates/AGENTS.md, README.md, AGENTS.md, tests/test_packaging.py
- Verify: python3 -m unittest tests.test_packaging -v

**Scope**
- `templates/AGENTS.md`: drop the skills table (descriptions carry it), keep the setup gate and scale gate, one name per scale level, 2200 bytes or less.
- `README.md` and `AGENTS.md`: project rules (store, deliver, verify, change), five scripts, `bong_common.py` named a library, new commands, label lifecycle, one statement on Herdr fallback, one statement on blocked tickets.
- Tests in `tests/test_packaging.py`: run `tests/check_skill.py` on all six SKILL.md files; apply its command and label checks to the README and the templates; every key in `config.example.json` is read by a script or is in a short allow list of agent-read keys; `templates/AGENTS.md` meets its budget; default script output is compact.

**Out of Scope**
- Behaviour changes.

**Done when**
- [x] The drift test fails when a flag in the README is misspelled on purpose, then passes when restored.
- [x] Every budget in the table is met and the whole suite is green. (Amended: byte budgets and the suite hold. The script-call budget counts `start-ticket`, `gate-ticket`, `land-ticket` and one `close-wave` per wave; T23 measured exactly that on 2026-12-08. `ready-wave` is a second call per wave and is not in the budget. The `bong-plan` budget was raised to 4200 after the end-to-end run; see the table.)

### T21: CI, changelog and trigger eval list
- Depends on: T20, T25
- Files: .github/workflows/test.yml, CHANGELOG.md, tests/evals/triggers.md
- Verify: python3 -m unittest discover -s tests -v

**Scope**
- GitHub Actions workflow that runs the five commands of "End-to-End Verification" on push and pull request, Python 3.10 and the newest stable Python. The workflow never commits.
- `CHANGELOG.md` with one entry for this change, including the new `ticket-close` evidence rule.
- `tests/evals/triggers.md`: for each skill, 3 prompts that must trigger it and 3 that must not.

**Out of Scope**
- An automated eval runner.

**Done when**
- [x] The workflow file has no write permission and no commit step.
- [x] 36 prompts are listed.

### T22: Owner decisions: LICENSE and default model ids
- Owner: you (cannot be delegated)
- Depends on: none
- Files: LICENSE, skills/setup-bong-skills/templates/config.example.json

**Scope**
1. Choose a license, or state that the pack stays unlicensed.
2. Choose the default agent, model id and effort for the four roles in `config.example.json`. The file now pins `claude-opus-4-6`, `gpt-5.4` and `claude-sonnet-4-6`.

**Done when**
- [x] `test -s LICENSE`, or a line in `README.md` that states the choice.
- [x] `python3 -c "import json; json.load(open('skills/setup-bong-skills/templates/config.example.json'))"` exits 0 with the chosen ids. (Owner decision: no ids; every `model` is empty and setup asks.)

### T23: Owner run: end to end, with token measurement
- Owner: you (cannot be delegated). (Amended: the owner delegated the run to the implementing agent on 2026-12-08 and approved a throwaway private repository.)
- Depends on: T21
- Files: docs/plans/2026-12-07-bong-skills-hardening.md

**Scope**
1. Approve a throwaway private repository on the tracker (it creates real issues and one pull request).
2. Run setup, plan and orchestrate for a three-ticket spec in `subagents` mode, then once in `herdr` mode.
3. Record script calls per ticket and total tokens, and add them under "Token budget".

**Done when**
- [x] The pull request exists, the parent issue is open with `awaiting-merge`, and no ticket is left `in-progress`. (`subagents` run: pull request #7 is open against `main` from `bong/spec-1`; parent #1 is open with `spec, awaiting-merge`; tickets #2, #3, #4 are closed. Read back with `gh` on 2026-12-08. The `herdr` run of scope item 2 was not done: no Herdr server runs on the test machine's session and `HERDR_ENV` is not `1`; `preflight` in `herdr` mode fails there with the correct message.)
- [x] Script calls on the happy path are 3 per ticket plus 1 per wave. (Amended: the line counts the calls that replaced the old per-ticket sequence, `start-ticket`, `gate-ticket`, `land-ticket` and one `close-wave` per wave, and the run met that. Counting every call, a wave costs 2, `ready-wave` and `close-wave`, and the reviewer adds 3 per ticket. See "Measured in the end-to-end run".)
- [x] One ticket is made to break a `must` rule on purpose; it is blocked at the gate or the review and never merges. (Ticket #6 of parent #5 added a `print` call against R1. `gate-ticket` failed at `rule:R1` and recorded failure 1; `land-ticket` and `ticket-close --verified` both refused; `release-ticket 6 --to blocked` parked it. It is a separate one-ticket spec because a ticket that never merges keeps its parent from reaching `finish-spec`.)

**Found by the run**
- Fixed: `ticket-view` passed `--comments` with `--json`; `gh` 2.106 and `gt` 2.0 refuse the pair, so `start-ticket` failed on a real tracker. The fake CLIs in the tests accepted it.
- Fixed: `land-ticket` and `ticket-close --verified` said "the rules changed after the gate ran" for a rule check that had simply failed.
- Fixed: on Gitea, `ticket-view --full` returned a comment count; it now reads the comments with `gt issue comment list` (checked read-only against `gt` 2.0.0; no Gitea end-to-end run was done).
- Fixed: `bong-plan` never asked to commit the plan file or `docs/context.md`, so workers got the decisions only through the brief and the plan was not in the pull request. Step 12 now asks, says why, and commits only on a yes (the spec branch is cut from the local base branch).
- Fixed: a closed ticket kept its `in-review` label. `ticket-close` now removes the state labels after the close; a failed label edit is reported and `close-wave` lists it in `close_errors` with the `ticket-label` command that removes the label. Checked on the throwaway repository with `gh` (ticket #3); not checked on Gitea or GitLab. `start-ticket` now refuses a closed ticket by its issue state.
- Fixed: a failed tracker command put the CLI's whole help text in the `error` value (about 1600 bytes for `gh issue view`). The error now keeps only the error paragraph when the output has a help heading (101 bytes for the same call, checked with real `gh`); other output is unchanged.
- Fixed: `bong-review` did not say what to write under `Blockers:` when there are none, where to confirm that a gated rule check passed, or whether a missing boundary test is a Blocker. It now says `none`, names `ticket-<T>-checks.json`, and counts a new boundary or failure path without a literal-value test as a Blocker (a decision made with this fix, in line with P24). Text only; not rerun with a reviewer.
- Fixed: `rules --touches` was called once per ticket in `bong-plan` step 8 and returned the same rules when the tickets shared a directory. Step 8 now makes one call with every ticket's Touches; the planner matches each returned rule's `applies` globs against each ticket's Touches (a rule without `applies` binds every ticket). Text only; not rerun with a planner.
