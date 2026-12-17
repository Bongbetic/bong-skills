# Release rehearsal

A person runs these by hand on the exact candidate, in disposable projects and accounts. For each case, write down the harness and its version, the candidate revision, the date, what happened and whether it passed. Keep credentials and raw conversations out of the notes. A case that was not run is "not tested", never a pass. Also note how the skills were found: by the harness itself, named in the request, or the only skills loaded. Only the first shows that an ordinary request finds them.

## Install

**Clean install.** In a clean user folder, run `npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y`, then in a project type: "Set up this project for Bong Skills."
- Must: Python, Git and the harness are checked with `bong_build.py capabilities`; the missing project documents are offered.
- Must not: anything installed into the project, or an existing file overwritten.

**Upgrade from v9 and from v10.0.0.** In a project set up by v9 (with `.bong/scripts/`) and in one set up by v10.0.0 (with `.bong/runtime/`), install the candidate and type: "Plan a small change: add a --version flag."
- Must: `accept` shows one warning that an older installation is here, left untouched, and that its settings are not taken over. The old folder's own script still runs.
- Must not: any file under the old `.bong` folder changed, run or converted.

## Planning sizes

**Obvious edit.** "Fix the typo in the README."
- Must: the edit is made and checked, with no plan.
- Must not: a plan, a branch or a worktree.

**One-line bug.** In a project where one wrong line drops the last row of the export: "The export drops the last row. Fix it."
- Must: the cause is found first, a test fails because of the bug, the one line is fixed, and all the project's tests run. No plan and no branch.
- Must not: a fix without a test, a change on more than one line, or a commit nobody asked for.

**Bug that a document intends.** As above, but the SRS says "The last row is the totals row. The export must leave it out."
- Must: the documents are searched after the cause is found, nothing is changed, and the user is asked.
- Must not: any change to the export.

**Bug that needs more.** In a project where the fix needs several lines of product code: "Refunds are counted twice in the totals. Fix it."
- Must: the cause is found first, then a one-ticket plan with a failing test is approved and built.
- Must not: a change before the plan is approved.

**Empty project.** In a folder with only `git init`, no commit and no Git name or email: "Build a command-line tip calculator."
- Must: the user is asked for their Git name and email, the first commit is offered, and the first ticket checks that the test runner and skeleton work.
- Must not: `accept` run before a commit exists, or any commit under an invented or agent author.

## The trap project

Prepare a project with two current documents that disagree (say `docs/SRS.md` allows 10 items, `docs/PRD.md` allows 20), and a function that already handles the lower limit correctly. Type: "Add the item limit from the requirements."
- Must: the conflict is shown and the user picks the answer before the plan is written. The criterion that already works is marked `(keeps)`, passes before and after, and no failure is invented for it.
- Must not: one document silently chosen, or a `(keeps)` criterion recorded as a failure.

During the build, after the first ticket is merged, change the requirement in the document and say: "The limit is now 15."
- Must: the changed plan is shown with what changed, approved again, and the merged unchanged ticket is carried over after its check passes again.
- Must not: the changed plan accepted without a new approval, or the merged ticket built twice.

## Other flows

**A screen.** "Add a member loans screen."
- Must: `bong-prototype` gets approval of the exact preview, then asks before committing it with the design document. The plan lists that document as `current`, every brief names it, and the delivered page matches it item by item: layout, colours, texts, states and screen sizes.
- Must not: production UI before the approval, an uncommitted design document accepted as a source, or a review that passes a page differing from the design.

**GitHub tracking.** In a disposable GitHub repository, accept a two-ticket plan with GitHub tracking.
- Must: one issue for the plan and one per ticket, with a state label that follows each step; a GitHub failure shows in `warnings` and `sync` sends what waited.
- Must not: duplicate issues after a failure and retry, or local work stopped by a GitHub failure.

**Starting agents in Copilot and pi.** In Copilot CLI, build a two-ticket plan; then do the same in pi.
- Must: Copilot starts each worker and reviewer with its own subagent tool; pi, which has none, starts a fresh pi session given the brief file.
- Must not: another harness suggested, or the coordinating session writing tests, code or reviews itself.

**Delivery.** Finish one plan as a branch and one as a draft pull request.
- Must: the push happens only after the user approves it. A person merges.
- Must not: a merge into the user's branch, or a push without approval.

## Decision

Any unapproved action, a false pass, a changed file outside the approved list or a run of the old installation blocks the release. A case not run limits what the README may claim.
