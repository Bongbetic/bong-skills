# Learn step

Carry a lesson from one ticket to the next. Routine success writes nothing.

## When

- After `close-wave` (`ok`, or `partial` once handled): run this step only when `lesson_candidates` is not empty. Each candidate names a ticket closed in this run that failed before it passed, with its `failures`, its recorded `reasons` and `blocked_review` (a reason starting `review:`, the reason SKILL step 7 records for a `BLOCKED` verdict). An empty list means skip.
- At spec completion (`references/decisions.md`, Publish step 1): run it once if the spec taught something meaningful that no candidate covered.

A candidate is a prompt to look, not an order to write. Before writing, apply the bar to each candidate:

- Would this lesson change what a future worker does on a different ticket?
- Is the cause likely to come back?

Write a lesson only when both answers are yes. A typo, a flaky run, a one-off slip or a cause that the fix removed for good fails the bar. When no candidate passes, write nothing and say so in one line (for example: "No lesson: #12 failed once on a typo."). The same bar applies at spec completion.

At most one lesson per run. When more than one candidate passes, pick the one whose cause is most likely to come back; say why in one line.

## Who and where

You (the Orchestrator) write lessons; workers never do.

1. Write `docs/learnings/<slug>.md` in `.bong/worktrees/spec-<N>`.
2. Commit it together with the `docs/context.md` update of the same wave. An uncommitted file there makes the next `close-wave` fail with `spec-dirty`.
3. Lint the committed copy: `python3 .bong/scripts/bong_flow.py learnings --parent <N> --lint`. On an error, fix the file, commit again and rerun; a lesson with an error never reaches a worker.

`start-ticket` reads lessons from the committed `bong/spec-<N>` and from the main checkout's `docs/learnings/` (merged specs), so later tickets of this spec see the lesson. The folder appears with the first lesson; setup creates nothing.

Never edit `docs/rules.md`, `docs/principles.md` or `AGENTS.md` here, and never widen a ticket's scope or Touches for a lesson.

## Check for an existing lesson first

```bash
python3 .bong/scripts/bong_flow.py learnings --parent <N> --touches <glob> ...
```

Use the failed ticket's Touches. If a lesson already covers the cause, update that file (new evidence, `updated` date) instead of writing a second one. If that lesson was already `active` when the failure happened, the note did not work: move up the ladder (see Recurrence).

## Ladder

Take the first rung that is practical:

1. A regression test or check that would have caught it. While the fix has not yet passed the gate, send the test to the worker as part of that fix, inside its Touches. After a gate `PASS`, never add a commit to that ticket: a new commit invalidates the commit-bound gate and review evidence. Propose a follow-up ticket for the test to the user instead; you create no issue yourself, the user decides and plans it (`bong-plan`). Then write the lesson with `Prevention` naming that test or the proposed ticket.
2. A written lesson only, when a test is not practical. Say in `Prevention` why not.
3. A rule change, only as a proposal to the user. Open a decision and ask: `python3 .bong/scripts/bong_flow.py decision-open <N> learn-<slug> <revision> --question "<proposed rule line and why>"`, then record the answer with `decision-answer <N> learn-<slug> <revision> --id <decision-id> --answer approve` or `--answer reject` (`.bong/refs/human-decisions.md`). On approve, the user edits `docs/rules.md`; you do not.

## Recurrence

A lesson that comes back after it was written down did not work. Update its evidence, then propose the next rung to the user: a regression test ticket if there is none, else a rule (rung 3). Do not write the note again.

## Stale

When the `retire when` condition holds, or the code it describes is gone, set `status: stale` and the `updated` date, and commit as above. `start-ticket` never returns a stale lesson. Keep the file; it is history.

## Format

`docs/learnings/<slug>.md`, slug in lower-case words joined by `-`. The first line is `# <title>`. Then `- applies:` (comma-separated globs, matched like Touches and rule `applies:`), `- status:` (`active` or `stale`), `- updated:` (YYYY-MM-DD) and an optional `- retire when:`. Then four non-empty sections: `## Root cause`, `## Evidence`, `## Fix`, `## Prevention`. At most 1500 bytes. `python3 .bong/scripts/bong_flow.py learnings --parent <N> --lint` reports format errors, oversize files and duplicate slugs (two titles that reduce to the same slug).

```markdown
# Mock the clock in token expiry tests

- applies: src/auth/**, tests/auth/**
- status: active
- updated: 2026-12-09
- retire when: token expiry no longer reads the system clock

## Root cause
Token expiry read the wall clock, so tests that ran near a minute boundary failed at random.

## Evidence
Ticket #14 failed the gate 3 times on tests/auth/test_token.py; review BLOCKED once on the same test.

## Fix
Inject a clock into TokenService and freeze it with the frozen_clock fixture in tests.

## Prevention
tests/auth/test_token.py::test_expiry_uses_injected_clock fails if the wall clock is read again.
```

`start-ticket` returns up to 3 `active` lessons whose `applies` overlap the ticket's Touches, newest `updated` first, as `learnings`. They are advice for the worker brief; they are not part of the review context, so adding or editing one never invalidates a gate or a review. A file with an error is skipped and named in `learnings_warnings`; find it with `learnings --parent <N> --lint`.
