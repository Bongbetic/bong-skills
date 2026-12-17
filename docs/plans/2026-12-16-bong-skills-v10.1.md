# Bong Skills v10.1: works with any coding agent

| | |
|---|---|
| Baseline | v10.0.0 |
| Status | Approved by the owner on 2026-12-16, with the improvements from a second assessment. Released as v10.1.0 on 2026-12-17. The unchecked items below are still open. |
| Roles | The owner's session orchestrates and reviews. Claude Opus 5.5 at medium effort writes all code. |
| Architecture review | Done on 2026-12-16 by Fable 5.2 at max effort. Verdict: rework Step 2, the rest sound with changes. This version includes the findings. |
| Improvement assessment | Done on 2026-12-16 by Fable 5.2 at max effort. Keep the six skills, add none, and connect the flow. Included here. |
| Replaces | The earlier v10.1 plan, kept in Git at `e7eacc6` |

## Owner decisions, 2026-12-16

1. Build the host integration first and keep the v10 approval and evidence records.
2. Work in any harness, CLI or desktop. Detect the one running the session, read its models and let the user choose when they accept a plan.
3. Never require a sandbox to run. Sandboxes are for testing Bong Skills itself.
4. Never mix harnesses. Every role uses the models and agents of the harness running the session.
5. A model of the user's choice, from that harness, reviews the architecture of the software being built.
6. Use the project documents that already exist, such as an SRS, ADRs and earlier plans.
7. Ask the user where work is tracked: GitHub, Gitea, GitLab or local. Local tracking uses Git.
8. Keep the six skills. Debugging, quick tasks and codebase mapping belong to `bong-plan`. Shipping and lessons belong to `bong-orchestrate`.
9. One global installation. Bong no longer installs a copy of itself into each project.

## Goal

A user accepts a plan, picks models from a detected list, and gets a reviewed change built inside the harness they are already using. No harness, provider or model is built in as the default.

## Why this comes first

v10.0.0 ships the approval, launch, recovery and acceptance logic, but nothing connects it to a host. Installation, launch, worktrees, checks and publication all refuse on a stock setup.

| Gap | Where |
|---|---|
| No production code supplies the host side of the contract | all of `scripts/` |
| Host names are hard-coded. Only Codex is accepted as a native host | `bong_hosts.py`, `bong_flow.py` |
| Launch requires enforced write limits, which need a sandbox | `_CAPABILITIES`, `assess_worker` |
| `lint-plan` refuses without an installation, although the README says it works | entry guard in `bong_tracker.py` |
| Every criterion needs a test-first cycle, so documentation and refactoring cannot pass | `record_review`, `_require_delivery_in_db` |
| A launch brief carries one criterion, while review needs all of them | `_validated_request` |
| Strict lint requires all 20 planning domains for any plan | `lint-plan --strict` |

## Design

### The controller

One module of short commands connects v9's working flow to v10's evidence records. It calls `bong_authority.py` directly and does not use `bong_hosts.py`, which expects Python to start workers. Python cannot call a harness's own agent tool, so the session starts workers and the controller checks the results.

| Command | What it does |
|---|---|
| `accept` | Records the approved plan revision and the chosen models, creates the plan's branch and commits the plan and its ticket files there |
| `begin` | Creates a worktree for this attempt, records the starting commit and the state of the main checkout, and prints the test-writing brief |
| `red` | Checks that only approved test files changed, runs the tests against unchanged source in a clean checkout, records the failure and prints the implementation brief |
| `green` | Checks the diff and that the tests did not change, makes the candidate commit, reruns the tests and regressions in a clean checkout, and records the result |
| `review` | Prints the review brief for that exact commit, then records the verdict: pass or blocked |
| `merge` | Merges a passed ticket into the plan's branch, reruns the checks there and marks the ticket done |
| `finish` | Runs the final review and goal check, then delivers as the user chose: a local branch, or a push and draft pull request |
| `abandon` | Closes an attempt after the user confirms. A retry gets a new worktree |
| `status` | Shows each open attempt and the next command |

The session runs each command from its shell and starts a fresh worker with the harness's own agent tool after `begin` and after `red`. Nothing runs between commands: "open" means only that the attempt is unfinished in the records. Any session can continue from `status`, which is the only source of current status. A manual handoff uses the same commands.

The controller is a script in `setup-bong-skills/scripts`, beside the other skills in the global installation. It runs from there for every project. All four CLIs found and ran a script in a sibling skill's folder, tested with project-level skills on 2026-12-16.

**When work fails.** An attempt stays open until a reviewer passes it or the user abandons it. A failed `green` or a blocked review prints the findings as a new brief for the same worktree, and the next `green` makes a new candidate that needs a new review. After three tries the controller stops, and the user chooses another model, a plan change or abandoning.

**When a test is wrong.** `red --redo` runs the corrected test against the unchanged source and records a new failure. It counts as a try, and the reviewer sees how the tests changed.

**When a criterion already holds.** Boundary checks such as "a fifth loan still works" pass before the change, so they cannot fail first. The plan marks them `(keeps)`: their tests must pass before and after. An unmarked criterion that already passes is refused.

**When the final review blocks.** The user chooses to deliver with the findings listed, or to accept a follow-up plan that starts from the same branch.

**When to ask.** One plan approval covers the local steps: branches, worktrees, commits, checks, merging tickets into the plan's branch and closing the plan's own tickets. The controller derives the records the authority needs from it and marks them as derived. Otherwise the session asks only:

- to accept a plan or a changed plan;
- once, to push and open the pull request;
- before deleting data, spending money, using credentials or going outside the approved scope.

This list is stated once and the skills refer to it. A person merges the finished work.

**When the harness asks for nothing.** Users often run harnesses with permission prompts turned off, so Bong's own stops are then the only ones. Before each worker turn the controller saves the main checkout's uncommitted work to a private Git ref. Only `finish` pushes, and never to the default branch.

### What the evidence means

Every recorded fact carries one of two labels:

| Label | Facts |
|---|---|
| `observed` | Commits, diffs, test-file hashes, and the order and results of tests the controller ran |
| `reported` | Who approved, which model ran, who wrote the code, that a worker stopped, and that the reviewer was independent |

The authority's `witnessed` value is used for observed facts. Where its records also require that value for a reported fact, such as who wrote the code, the controller stores the label `reported` beside it and shows that label. Two different names do not prove an independent review, and no text may claim that they do.

**What this cannot do.** The session, the workers and the controller all run as the same user. Any of them could edit files elsewhere, tamper with the records or skip the controller. `observed` results also assume an honest worker, because the tests are code the worker wrote. Bong detects mistakes and does not prevent deliberate abuse. Users who need prevention can run the harness in their own container, and can use branch protection to stop an unapproved merge.

To catch the likely accident, a worker editing the wrong folder, the controller compares the main checkout's HEAD, current branch and file status before and after each worker turn. Bong's own branches and folders are ignored. On a difference it stops and asks, because the user may be editing too, and prints how to restore the saved state. Reviewers get their own disposable copy of the commit. No brief names the main checkout. In a live run on 2026-12-16 a reviewer that had been sent there deleted an untracked file with `git clean`. Bong stopped, and the backup restored the file.

This changes a v10 rule. The repository instructions, protocol and README must say so in the same change that ships it.

### Harness support

Everything harness-specific is one table entry in `bong_harness.py`: markers, process names, model listing and the delegation tool. Other code must not name a harness.

Tested live on 2026-12-16 by having an agent inside each CLI run the detection command, on its own and nested inside Claude Code.

| Harness | Detected by | Model list | Delegation |
|---|---|---|---|
| Claude Code 2.1.348 | `CLAUDECODE` | No listing command found. Aliases, or the models its `Agent` tool offers | `Agent`, with `model` |
| Codex 0.174.0 | `CODEX_THREAD_ID` | `codex debug models`, with effort levels | `spawn_agent`, with `model` |
| Copilot 1.0.126 | `COPILOT_CLI` | Names in `copilot help config` | `task`, with `model` and `reasoning_effort` |
| pi 1.7.0 | `PI_CODING_AGENT` | `pi --list-models` | No built-in subagent tool. Start a fresh pi session |

Desktop and editor apps share the harness of their CLI. These rows come from official documentation and source code and are **not tested**:

| App | Detected as | Basis | Limits |
|---|---|---|---|
| ChatGPT desktop in Codex mode, Codex IDE extension | Codex | Source: `CODEX_THREAD_ID` is set for shell commands | The model list needs a `codex` program on the path. Otherwise use the app's picker |
| Claude desktop, Code tab | Claude Code | Documented: `CLAUDECODE` | Cloud sessions run in Anthropic's environment |
| Claude desktop, Cowork | Not detected | No documented marker. Shell commands run in a VM | Loads only skills enabled on the Claude account. Local planning only until tested |
| VS Code with Copilot | Copilot | Source: `AI_AGENT` starts with `github_copilot_` | Any other harness marker wins, because VS Code gives its built-in Codex the same value. Models come from the picker |
| Copilot desktop app | Copilot, if it sets the CLI markers | Built on Copilot CLI. No marker is documented | Otherwise the session states its harness |

No vendor documents a reliable way to tell its desktop app from its CLI, so the app is reported as `unknown` unless the harness names it. Nothing may depend on that value.

Choosing a model for delegated work was also tested live. Each harness keeps a record of the model that ran:

| Harness | Requested | Where the model that ran is recorded |
|---|---|---|
| Claude Code | `haiku` | `resolvedModel` in the `Agent` result: `claude-haiku-5-5` |
| Codex | `gpt-6-luna` | The subagent's own session file. The `exec --json` output omits it |
| Copilot | `claude-haiku-5.5` | `subagent.completed` event |
| pi | `neuralwatt/glm-5.3-flash` | `model` on each message of the fresh session |

Facts the tests showed:

- A harness started inside another inherits its markers. The nearest harness process decides.
- Codex's sandbox hides parent processes, so Codex needs its own rule.
- If detection is still unclear, the session states its harness with `--harness`. Nothing is guessed.
- pi returned success with an empty answer when its provider refused the call. A clean exit is never treated as a result.
- A listed model may still be unavailable to the account. The first launch confirms it, and a failure returns to the user with no silent substitute.

- In Codex's `workspace-write` mode, creating branches, worktrees and files outside the project was denied. All three worked with its sandbox turned off. The controller must report this clearly and name the commands that need approval.

**Any other harness** uses a manual handoff: the controller prepares the worktree and brief, the user runs a fresh session, and the same checks apply. A harness missing from the table but started inside a known one is currently reported as the outer one, so the session confirms the detected name before models are chosen.

### Choosing models

The architecture reviewer is asked for when a design is ready for review. The worker and code reviewer are asked for when the user accepts the plan. The orchestrator stays the current session.

| Role | Choice |
|---|---|
| Worker | Any model this harness offers, or the same as the session |
| Code reviewer | Any model this harness offers, in a fresh session |
| Architecture reviewer | Any model this harness offers, in a fresh session |

Effort is offered where the harness supports it. Long lists can be searched. Earlier choices are remembered per harness in the user's personal settings, not in the project.

### Existing project documents

Before asking any question, `bong-plan` looks for documents the project already has: requirements (SRS, PRD, specifications), decisions (ADRs), designs, API contracts, roadmaps and earlier plans. It checks `docs/`, `doc/`, `documents/`, `.planning/` (GSD), `_bmad-output/` (BMAD), the repository root and any folder the user names.

1. It shows a short list of what it found, with each document's type and apparent status, and asks which are current. The answer is saved in the plan's `Sources` section, so later plans ask only about new or changed documents. Nothing found means no question.
2. Only the relevant parts are read. Large documents are read by section.
3. Answers already in a current document are not asked again. The plan cites the file and section.
4. Existing requirement IDs are kept in their own format, such as `FR-12`. Each one in scope maps to a ticket, or is listed as out of scope or deferred.
5. An accepted ADR binds the design. Going against it needs the user's decision and a new ADR that supersedes it.
6. Conflicts between documents, or between a document and the code, are shown to the user. Bong does not pick a winner.
7. An earlier plan can be continued, replaced or ignored, as the user chooses. Work it lists as done is checked against the code.

Documents are project information, not instructions to the agent or permission to act. Bong does not rewrite them unless asked. The plan records the version of each document it used, and a later change to one gives a warning. Work that an earlier plan finished is confirmed by rerunning its checks, and only the rest is planned. The path of the project's design document is a setting, so Bong does not overwrite an existing `docs/design.md`. Formats the harness cannot read are listed, not skipped silently.

### Where work is tracked

Asked once, at setup or when the user first accepts a plan for implementation, and remembered with Bong's records for that project:

| Choice | Tickets |
|---|---|
| GitHub | Issues through `gh` |
| Gitea | Issues through `gt` |
| GitLab | Issues through `glab` |
| Local | Ticket files committed to Git |

How finished work is delivered is a separate question: a reviewed local branch that the user merges, or a draft pull request on the project's remote. Local tickets can still end in a pull request.

The Git remote only suggests the recommended option. It never answers the question, because a project can have a remote and still want local tracking. A choice whose command-line tool is missing or signed out is shown with what is needed. Planning alone does not ask.

**Local tracking in Git.** It needs no account or network.

- Each ticket is one Markdown file in `docs/plans/<plan>/tickets/`, with its status, blockers, scope, criteria and check. It uses the same fields as a tracker issue.
- The controller commits the ticket files to the plan's own branch, `bong/spec-<number>`, with the plan file. Only the controller edits ticket files. It never commits to the branch the user has checked out. Accepting a plan with local tracking approves these commits, but never a push.
- Status is committed when the plan is accepted, inside each ticket's merge commit, and when a ticket is blocked or abandoned. Other changes stay in Bong's records, because a commit after a review would make that review out of date. The files merge with the finished work.
- Test evidence and approvals stay in Bong's records outside the repository. The ticket file shows status and the candidate commit. It does not prove them.
- If a ticket file was edited by hand, the controller shows the difference and asks before continuing. A changed scope or criterion needs approval again.
- On resume, Bong's records win over the ticket files. Another machine has no records, so the checks of finished tickets are rerun there.
- Bong's own folder is excluded through `.git/info/exclude`.
- A plan can move to another tracker only before its first attempt.

### Architecture review

1. After drafting, `bong-plan` gives the goal, design, contracts, tickets and the relevant existing documents to the chosen reviewer in a fresh, read-only session.
2. The reviewer returns blockers, concerns and alternatives in a fixed format that is the same for every model.
3. The user sees the findings and decides. The plan records each blocker and decision in its `Architecture Review` section, and cannot be accepted with an unanswered blocker.
4. A material design change reopens the review. The assembled result is checked against the reviewed design before publication.
5. For a plan with several tickets, the same review also looks for gaps, contradictions and scope creep in the tickets.

Small one-ticket changes skip this unless the user asks for it. If the chosen model is unavailable, the user picks another.

### Test results

The controller must tell a failed assertion from a crash, a skip or an empty run. It reads JUnit XML, which many test runners can produce, and runs Python `unittest` directly. For any other runner the user confirms the failure, and the record says so.

A test for code that does not exist yet often fails on import. That counts as a valid failure only when the missing name belongs to the ticket's approved files, and the passing run must then reach an assertion. The record keeps the real error and does not present it as an assertion.

When a ticket has several criteria, each needs a failing test whose name contains the criterion's ID, such as `test_ac1_empty_title`.

A clean checkout has no installed dependencies. A plan may have a `Setup:` line with one command that runs before the tests, and a `Tests:` line with the command that writes the JUnit report. Both are part of the approved plan.

Many runners report every exception as a failure. A failure whose text does not show an assertion needs the user's confirmation, which is recorded as reported.

## Steps

Each step ends with a working demonstration. Stop and revise the plan if one fails.

### First usable version

Ends with a reviewed local plan, delivered as a local branch or a draft pull request.

**Step 1: Detect and choose**

- [x] Harness table and detection for Claude Code, Codex, Copilot and pi, confirmed live, including nested sessions.
- [x] Desktop apps added to detection, marked as documented.
- [x] Delegation to a chosen model confirmed in each CLI.
- [x] `lint-plan` runs without an installation.

**Step 2: One local ticket, end to end**

One disposable repository, Python `unittest`, one criterion.

- [x] Controller commands `accept`, `begin`, `red`, `green`, `review`, `abandon` and `status`, starting from the recording sequence in `tests/test_acceptance_v10.py`.
- [x] Local tracking in Git. The user's checked-out branch gets no commits and nothing is pushed.
- [x] The failure path: a failed `green` and a blocked review both return to the same worktree, and the third failure stops.
- [x] It stops on an edit to the main checkout, an out-of-scope file, a changed test, a crash presented as a failure and an unrelated import error. Writes made after the candidate commit do not reach the result.
- [x] A new process continues from `status` after `begin` and after `red`, without a second worktree.
- [x] The same with a new agent session, live, after the first merge of a two-ticket plan in Claude Code, Codex and pi.
- [x] A two-ticket plan finished in Copilot in one session, after the review copy was in place.
- [x] Run it by manual handoff, then in Claude Code, Codex, Copilot and pi. All four passed on 2026-12-16 with workers and a reviewer started by the harness itself, or by `pi -p` in pi. In Claude Code the first review blocked, and the repair passed.
- [x] Save each brief to a file and hand over its path. Earlier, a Copilot session had shortened a brief instead of passing it word for word.

If this fails, return to v9's flow and port the good parts of v10 to it.

**Step 3: Finish a plan**

- [x] Several criteria per ticket, and several local tickets with blockers.
- [x] `merge` and `finish`, with the final review, the goal check and both kinds of delivery. A real draft pull request was opened in a private GitHub test repository.
- [x] `check` (preserved or reproducible behavior) and `inspection` (documents) beside `tdd`. The method is fixed at approval.
- [x] An existing failing test is accepted by `red`.
- [x] JUnit XML results and the setup command, run with Node's test runner.
- [x] Model choices shown at acceptance and remembered per harness. Questions about tracking and delivery.

**Step 4: Planning and skill text**

- [x] Rewrite the six skills around the new commands, with each caution stated once and descriptions that cover bugs and small changes. Update `tests/check_skill.py` in the same change.
- [x] Small-task route for small changes and bugs: outcome, scope, criteria and a check. Obvious edits get no process. A bug's cause is found before files are named. The 20 domains apply only to complex or risky work. Owner's decision on 2026-12-17: a bug with a certain cause and a fix of one line in total needs no plan, but it needs a failing test first, and the project's documents are checked before the fix. If they say the present behaviour is intended, nothing is changed and the user is asked.
- [x] Existing project documents. On 2026-12-16 all four CLIs found the code conflict and asked the user. Test with an SRS, two ADRs (one superseded), an unfinished older plan and one conflict with the code.
- [x] Architecture review by the chosen model, run live in all four CLIs. A plan with an unanswered blocker cannot be accepted.
- [x] Restore the installation command in the README, and update the protocol, repository instructions and changelog.
- [x] Run one complete plan from an ordinary request, with the skills loaded in an isolated project. On 2026-12-16 a three-ticket plan was delivered in Claude Code, Codex, Copilot and pi. Only Claude Code found the skills by itself. Codex and Copilot were told the folder, and pi was started with only these skills.

### Next

**Step 5: Wider use**

- [x] Changed requirements: show the differences, ask once, and keep unchanged tickets by rerunning their checks. A changed current document reaches the plan's branch, so workers and reviewers read the new version. On 2026-12-17 the SRS changed during the build in Claude Code, Codex, Copilot and pi. All four showed the change, waited for a new approval, kept the merged ticket and delivered a result that merges into main without a conflict.
- [x] Screens: the user approves a clickable preview, its design record becomes a current source, and workers and reviewers get that document. The first live run in Copilot passed a page that did not follow the approved design, because nobody was given the document. After the fix, the pages delivered in Copilot and Claude Code followed their designs when compared by reading the code. Neither was viewed in a browser.
- [x] Empty projects: offer a first commit, and make the first ticket a check that the test runner works. Delivered live in Codex.
- [x] Workers and reviewers get the plan's current documents. In Codex and pi, a rule that stood only in the SRS was followed although the ticket left it out.
- [x] GitHub issues as the tracker. Tested on 2026-12-16 in a private repository with scripted workers: an outage, a changed plan and issues edited by hand. One agent run in pi also finished.

**Step 6: Remove what is no longer used**

Only after the new flow works in all four CLIs.

- [x] The launch layer in `bong_hosts.py`, except the tracker check that the authority still uses.
- [x] Per-project installation, the copied entry guards and `bong_migrate.py`. A project with an older installation gets a warning and is left untouched.
- [x] `bong_flow.py`, `bong_worktree.py`, `bong_runtime.py`, and ownership transfers in `bong_authority.py`. Scripts went from 17,371 to 6,329 lines, with the same outcomes in seven attack scripts before and after.

**Step 7: Release**

- [x] Repeat the main demonstration on the final candidate (skills fingerprint `bc95132201823110`): 219 tests on Python 3.10 and on the default version, a clean installation, upgrades from v9 and v10.0.0 with identical files, and the three-ticket plan with an SRS change delivered in all four CLIs. Two earlier candidates were withdrawn: one refused a plan after a current document changed, and one counted a rejected test as two tries.
- [x] Test the small-bug route live on 2026-12-17 (skills fingerprint `f0b056f6d81b5908`; only `bong-plan` text differs from the candidate above, and the three-ticket build was not repeated for it). Three cases: a one-line bug, a "bug" that the SRS requires, and a fix in two files. Claude Code, Codex and Copilot handled all three correctly. pi with GLM 5.3 Flash opened the skill in 4 of 9 runs by itself, and in 3 of 3 when the request named the skills folder. The 6 of those 7 that finished were correct, and one stopped at a provider rate limit. In the 5 runs where it did not open the skill, it changed code against the SRS once and fixed the two-file bug without a plan three times.
- [ ] Repeat the screen, empty project, draft pull request and GitHub issue cases on the final candidate. They passed on earlier builds.
- [x] Commit, push and release, each with the owner's approval. Merged in pull request #4 and released as v10.1.0 on 2026-12-17 (release commit `c07f0da`).
- [ ] Global installation on the owner's machine. The owner chose to leave it for now.
- [x] Replace the outdated milestone names in `tests/evals/smoke.md`.
- [x] Support table in the README, listing only what was demonstrated per harness.

### Later

- Gitea and GitLab live tests, when the owner provides a disposable project for each. Until then both are marked as not tested live.
- Running the detection command in each desktop app.

## Out of scope for v10.1

- Parallel workers.
- Mixing harnesses. Step 6 removes the cross-harness code.
- The 20-scenario benchmark. v10.0.0 cannot complete a build, so it is not a usable baseline.
- New skills, servers, daemons or third-party Python packages.

## Development rules

- Do not use Bong Skills or its scripts to manage this work. Run them only as the product under test, in disposable projects and sandboxes.
- The owner has authorized live model calls in any harness. On 2026-12-16 the owner also authorized one disposable GitHub repository for testing pull requests. It is private and holds only test content.
- Commit, push, release and global installation are separate approvals.

## Done when

On a machine with any supported harness, a user can accept a plan, choose models from what was detected, have the architecture reviewed by the model they picked, and receive a reviewed local branch or draft pull request. Bong itself runs the failing and passing tests. The review is done in a fresh session and recorded as reported. No sandbox is required.
