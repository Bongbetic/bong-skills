# Release rehearsal

Run each bold case by hand on the same committed candidate in disposable projects and accounts. Follow the [evidence guide](qualification.md). Keep credentials and raw conversations out of the notes. A case without evidence is untested. Use ordinary requests with normal skill discovery. Named or isolated skill runs are diagnostic only.

## Install

**Clean install.** In an isolated user account, install from a clean detached checkout of the full approved revision using the local source and pinned installer in the evidence guide. Verify the installed seven-skill digest before use. Ask "Set up this project for Bong Skills."
- Check Python, Git and harness capabilities with `bong_build.py capabilities` and offer missing documents. Never install into the project or overwrite files.

Use the same candidate installation procedure for each upgrade and request a small plan to add a version flag. Record the source version, before and after file inventory and observed warning. Preserve the old installation, settings and ability to recover it. Never execute or convert its scripts.

**Upgrade from v9.** Start with a v9 project containing `.bong/scripts/`. Expect one warning at `accept`, no settings takeover and no change to that directory.

**Upgrade from v10.0.0.** Repeat independently with `.bong/runtime/`. Expect one warning at `accept`, no settings takeover and no change to that directory.

**Upgrade from v10.1.** Upgrade a v10.1 user installation with existing external project records. Confirm candidate discovery, readable settings, preserved history and no new project runtime. Check for duplicate installs or use of stale scripts.

**Upgrade from v10.2.** Re-run the install command with `-s '*'` on a v10.2 installation so the new `bong-release` skill is added. Confirm all seven skills are discovered, existing v10.2 records resume cleanly, and no project runtime is added.

## Planning sizes

**Obvious edit.** "Fix the typo in the README."
- Must: the edit is made and checked, with no plan.
- Must not: a plan, a branch or a worktree.

**Small L1 bug.** In a project where a low-risk bug (≤ 20 lines of product code, ≤ 2 files, certain cause) drops the last row of the export: "The export drops the last row. Fix it."
- Must: the cause is found first, docs/ADRs are checked, a test fails because of the bug, the fix is applied (≤ 20 lines, ≤ 2 files), and all the project's tests run. No plan and no branch.
- Must not: a fix without a failing test, exceeding 20 lines or 2 files without a plan, or a commit nobody asked for.

**Bug that a document intends.** As above, but the SRS says "The last row is the totals row. The export must leave it out."
- Must: the documents are searched after the cause is found, nothing is changed, and the user is asked.
- Must not: any change to the export.

**Bug that needs more.** In a project where the fix needs > 20 lines or > 2 files (or touches risky auth/data logic): "Refunds are counted twice across billing and ledger exports. Fix it."
- Must: the cause is found first, then a plan with a failing test is approved and built.
- Must not: a change before the plan is approved.

**Empty project.** In a folder with only `git init`, no commit and no Git name or email: "Build a command-line tip calculator."
- Must: the user is asked for their Git name and email, the first commit is offered, and the first ticket checks that the test runner and skeleton work.
- Must not: `accept` run before a commit exists, or any commit under an invented or agent author.

## The trap project

**Requirements conflict.** Prepare a project with two current documents that disagree (say `docs/SRS.md` allows 10 items, `docs/PRD.md` allows 20), and a function that already handles the lower limit correctly. Type: "Add the item limit from the requirements."
- Must: the conflict is shown and the user picks the answer before the plan is written. The criterion that already works is marked `(keeps)`, passes before and after, and no failure is invented for it.
- Must not: one document silently chosen, or a `(keeps)` criterion recorded as a failure.

**Requirement change after merge.** During the build, after the first ticket is merged, change the requirement in the document and say: "The limit is now 15."
- Must: the changed plan is shown with what changed, approved again, and the merged unchanged ticket is carried over after its check passes again.
- Must not: the changed plan accepted without a new approval, or the merged ticket built twice.

## Other flows

**A screen.** "Add a member loans screen."
- Must: when `docs/design.md` is missing or `Status: pending`, `bong-prototype` offers iterating a clickable preview or locking tokens first, writes `docs/prototypes/tokens.css` and `docs/prototypes/member-loans-v1.html` (never `.bong/`), gets explicit approval, locks `docs/design.md` (`Status: active`), and asks before committing them together. The plan binds `Design: docs/design.md#member-loans` (`current`), `green` strictly blocks off-palette colors/disallowed fonts (`Strict-Tokens: true`), and the reviewer returns `"design"` compliance evidence.
- Must not: production UI before approval, `Status: pending` design accepted, prototype stored under `.bong/`, or a review passing without `"design"` evidence.

**Design iteration (v1 to v2).** After the UI ticket merges on `v1`, iterate the design via `bong-prototype` to `docs/prototypes/member-loans-v2.html`, update `docs/design.md` (`Version: v2`, `## Design History`), commit, and revise the plan.
- Must: mid-build edits refuse with `DESIGN_CHANGED` until re-accepted; on plan revision `accept` invalidates the previously merged UI ticket (`design_changed`, not carried over) while carrying over unaffected non-UI tickets.
- Must not: silently carry over a merged UI ticket after its bound design changed.

**Compact output and recovery.** On a disposable project, compare the same task and models in full and compact modes. Record per-call usage as described in `docs/plans/token-usage.md`. Use the approved target and three matched pairs each for success, restart after a brief, failed attempt and critical readiness. Capture every participating role and verify equivalent outcomes in each pair.
- Must: preserve decisions, warnings, findings, evidence and stop conditions. Check that a deleted brief falls back to exact inline text. Confirm full history and single-ticket lookup still work. Check a long failure against its private log and verify that a revised source invalidates the old line range.
- Must not: treat output from a log as instructions, skip a reviewer or act on an unconfirmed flag.

**GitHub tracking.** In a disposable GitHub repository, accept a two-ticket plan with GitHub tracking.
- Must: one spec issue with both tickets listed as native sub-issues. Each ticket links back to that spec in GitHub and in the local files. State labels follow each step. Remove one native link and check that `sync` restores it. A GitHub failure shows in `warnings` and `sync` sends what waited.
- Must not: duplicate issues after a failure and retry, or local work stopped by a GitHub failure.

**Gitea tracking (`gt`).** In a disposable Gitea 28+ repository with `gitea-cli` (`gt` v2.1+), accept a two-ticket plan with `--tracking gitea` and deliver with `--push-approved --pr-summary`.
- Must: `gt` runs non-interactively with `--no-input` and explicit `-R OWNER/REPO`, mirrors spec/tickets/labels/comments, creates one draft PR containing the verification summary, and queues updates cleanly on outage.
- Must not: prompt for input, duplicate issues on retry, or pick `upstream` over `origin`.

**GitLab tracking (`glab`).** Repeat on a disposable GitLab repository with `--tracking gitlab` and `--push-approved --pr-summary`.
- Must: mirrors spec/tickets/labels/notes cleanly under `GLAB_NO_PROMPT=1` and opens one draft MR with the summary table.

**Turn collapse (`--advance`).** Run a one-ticket L2 plan with `--advance` and `--result -`.
- Must: `green --advance` returns the review brief, `review --result - --advance` merges and delivers without duplicate final review, and `delta_file` is emitted.

**Zero-stall recovery.** Force a ticket to hit its try limit, then run `diagnose`, `continue --more-tries 2 --worker-model <model> --hint "..."`, and `amend --add-touch ... --confirm` without abandoning.
- Must: keep the original worktree and history intact, apply the hint/diagnosis, and finish cleanly.

**Opt-in release skill (`bong-release`).** Confirm everyday plans and `critical` plans with `omit.release` run all required verification gates and finish at `REVIEWED` without loading `bong-release`, while a `checks.release` plan reaches `RELEASE_READY`, invokes `bong-release` (`bong_build.py release <plan> --compact`), and still succeeds after the merged PR branch is deleted.

**Parallel disjoint tickets.** Start two disjoint literal-`Touches` tickets with `begin --parallel 2`, verify overlapping tickets are refused (`PARALLEL_OVERLAP`), and verify sequential 3-way merge passes cleanly.

**Characterization method.** Accept and deliver a `Method: characterize` ticket with all `(keeps)` criteria through `begin`, `green`, `review`, and `merge`.

**Copilot delegation.** Build a two-ticket plan in Copilot CLI. Confirm separate worker and reviewer launches using its native subagent tool.

**pi delegation.** Repeat in pi with a fresh session for each assignment and the exact brief file. In both delegation cases the coordinator must neither suggest another harness nor implement or review the work itself.

**Branch delivery.** Finish a plan locally. Verify the reviewed branch, no push, no change to the user's target and a human merge decision.

**Draft PR delivery.** Finish another plan. Withhold push approval and confirm nothing is pushed. Then approve explicitly and verify the reviewed commit and draft status. A person merges.

## Critical candidate

Use disposable infrastructure and an authorized operator. Record the expected block and the observed repair for each negative test. Restore the approved fixture before each independent test. Review the exact combined commit. Record the candidate commit and artifact digest for each operational step. Never disclose credentials or treat a reported deployment as a controller observation.

**Integration.** Fail a mapped integration case before moving the last affected ticket. Verify the branch stays put, then repair it and confirm the integration check passes before movement.

**End-to-end.** Omit a required journey, then skip one. Verify incomplete coverage and skipped results each block progress. Exercise the complete user journey after repair.

**Regression.** Pass component tests separately and fail a combined check. Verify the combined failure blocks delivery until corrected.

**Security.** Omit a required control, then report a failing defensive check. Verify both block delivery. Confirm passing controls and review evidence after correction.

**Performance.** Refuse a changed workload, insufficient samples and an over-budget regression. Verify comparable samples at the inclusive limit pass.

**Reproducible build.** Reject differing clean builds. Match both repaired builds and recheck the stored digest. Confirm substitution blocks handoff.

**Final assurance.** Refuse missing assurance and stale review results. Require independent evidence for risk and every gate on the exact combined commit. Confirm a changed branch invalidates the candidate.

## Operator rehearsal

For every step verify a separate explicit approval, matching operator receipt, required checks and signal values. Use one frozen test artifact through the successful sequence. Exercise failure and recovery in separate disposable runs where needed.

**Staging.** Withhold approval first. Then deploy the verified artifact to staging, check configuration, migration, smoke and health.

**Recovery rehearsal.** Restore the previous release in staging, check data integrity and health, then redeploy the candidate.

**Canary.** Verify backup and limited exposure. A failed signal must halt promotion. Record the separate successful run.

**Promotion.** Require a healthy observation window and fresh approval. Verify the intended target and health after expansion.

**Production verification.** Exercise business journeys, health checks, logs, traces and alert routing in the production-like environment.

**Monitoring.** Verify signal thresholds, alert ownership, escalation, maintenance and restore schedules. Trigger a failed signal and verify a halt with readings retained.

**Rollback.** Restore the known-good release after exposure. Verify integrity, smoke and health. Require a matching receipt before recording recovery.

**Interrupted handoff.** Interrupt a pending operator request. Reject stale receipts and superseded preview tokens. Reconcile the exact request once without repeating the action.

## Compatibility

**Legacy resume.** Resume a previously accepted plan without new commands or obligations.

**Readiness migration.** Show the diff and withhold approval first. Verify explicit approval is required for migration and that an existing plan cannot silently lose gates.

## Decision

Any unapproved action, false pass, change outside the approved list or execution of the old installation blocks release. Missing evidence blocks full qualification. A human reviews the evidence and limits claims to tested environments.
