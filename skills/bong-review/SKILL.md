---
name: bong-review
description: Use when a ticket branch passed its gate and needs an independent review before merge, or the user asks for a review of a branch or diff against its ticket.
---

The reviewer is independent of the author: a fresh context, never the one that wrote the diff. Change no file but the verdict file. Never ask the user.

1. Run `python3 .bong/scripts/bong_flow.py preflight --need 2`. If the script is missing or `status` is `fail`, stop; tell the caller to run `setup-bong-skills`.

2. Inputs from the Orchestrator: parent `<N>`, ticket `<T>`, and `head_sha`, `review_path`, `review_rules` from the `gate-ticket` result. Stop when `git rev-parse bong/ticket-<T>` differs from `head_sha`; tell the caller to rerun `gate-ticket`. With no ticket (a plain branch or diff): take the changed paths as Touches, report in chat, write no verdict file.

3. Run `python3 .bong/scripts/bong_tracker.py ticket-view <T> --full` (Acceptance Criteria, Scope, Out of Scope, Touches). Read `docs/principles.md`, `docs/context.md`, and `docs/design.md` (UI only) from the main checkout, not the ticket branch. Read `git diff bong/spec-<N>...bong/ticket-<T>`. Get applying rules: `python3 .bong/scripts/bong_flow.py rules --touches <glob> ...`.

4. Apply the lenses; each finding is a Blocker or Suggestion.
   - Spec: map each Acceptance Criterion to a named test or command, run it in `.bong/worktrees/ticket-<T>`, leave the worktree clean (remove any test or cache files created), and list it under Evidence. A stub, `TODO` or mocked unit under test standing in for behaviour, a change outside Scope or Touches, or a new boundary or failure path without a literal-value test, is a Blocker.
   - Rules: a `must` rule in `review_rules` with a `check` passed the gate (`rule:<ID>` in `ticket-<T>-checks.json`): mark it `ok`, do not rerun. Judge other applying rules from the diff. Broken `must` is a Blocker; broken `should` a Suggestion.
   - Craft: judge against `docs/principles.md`; cite the id (`P7`), never restate it. Skip principles `docs/rules.md` switches off by id. Security, correctness or data risk is a Blocker, the rest Suggestions. Unknown library API: check it per `.bong/refs/context7.md`.
   - Design, UI files only: a break of `docs/design.md` (tokens, components, required states, breakpoints, accessibility) is a Blocker.

5. Write `review_path` (`.bong/handoffs/ticket-<T>-review.md` in the main checkout, not the ticket worktree). Its first three lines, nothing above them:

```
Verdict: PASS
Head: <head_sha>
Rules: R1 ok, R4 ok
```

- Line 1: `Verdict: PASS` with zero Blockers, else `Verdict: BLOCKED`.
- Line 2: `Head:` and the full `head_sha`.
- Line 3: every applying `must` rule by id from `review_rules`, `ok` or `fail`; `Rules: none` if none. Keep `should` rules off. Any `fail` makes it `BLOCKED`.

Below them: `Blockers:` (numbered, or `none`; `file:line`, criterion, rule or principle id, smallest fix), `Suggestions:` (at most 5), `Evidence:` (commands, results).

Return the verdict line and Blockers to the caller.
