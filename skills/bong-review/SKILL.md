---
name: bong-review
description: Use when a ticket branch passed its gate and needs an independent review before merge, or the user asks for a review of a branch or diff against its ticket.
---

Review in a fresh context independent of the author. Change only the verdict file. Never ask the user.

1. Run `python3 .bong/scripts/bong_flow.py preflight --need 3`. On failure, tell the caller to run `setup-bong-skills`.

2. Inputs from the Orchestrator: parent `<N>`, ticket `<T>`, and `head_sha`, `review_path`, `review_rules`, `review_context` from the `gate-ticket` result. Stop when `git rev-parse bong/ticket-<T>` differs from `head_sha`; tell the caller to rerun `gate-ticket`. For a plain diff, use the changed paths as Touches, read docs in the main checkout, and report only in chat.

3. For a ticket, read `.bong/handoffs/ticket-<T>-checks.json`. Require a clean gate pass, matching head and matching `review_context`; otherwise stop and request a new gate. Review against `brief.body` (Acceptance Criteria, Scope, Out of Scope), `brief.touches`, and `rule_definitions` in that file. Read `docs/principles.md` in the main checkout and `docs/context.md` and `docs/design.md` (UI only) from `bong/spec-<N>`. Read `git diff bong/spec-<N>...bong/ticket-<T>`. Get advisory rules via `python3 .bong/scripts/bong_flow.py rules --touches <glob> ...` in the main checkout.

4. Apply the lenses; each finding is a Blocker or Suggestion.
   - Spec: map each Acceptance Criterion to a named test or command, run it in `.bong/worktrees/ticket-<T>`, leave the worktree clean (remove any test or cache files created), and list it under Evidence. A stub, `TODO` or mocked unit under test standing in for behaviour, a change outside Scope or Touches, or a new boundary or failure path without a literal-value test, is a Blocker.
   - Rules: a `must` rule in `review_rules` with a `check` passed the gate (`rule:<ID>` in `ticket-<T>-checks.json`): mark it `ok`, do not rerun. Judge other applying rules from the diff. Broken `must` is a Blocker; broken `should` a Suggestion.
   - Craft: judge against `docs/principles.md`; cite the id (`P7`), never restate it. Skip principles `docs/rules.md` switches off by id. Security, correctness or data risk is a Blocker, the rest Suggestions. Unknown library API: check it per `.bong/refs/context7.md`.
   - Design, UI files only: a break of `docs/design.md` (tokens, components, required states, breakpoints, accessibility) is a Blocker.

5. Write `review_path` (`.bong/handoffs/ticket-<T>-review.md` in the main checkout, not the ticket worktree). Start with:

```
Verdict: PASS
Head: <head_sha>
Rules: R1 ok, R4 ok
Context: <review_context>
```

- Line 1: `Verdict: PASS` with zero Blockers, else `Verdict: BLOCKED`.
- Line 2: `Head:` and the full `head_sha`.
- Line 3: every applying `must` rule by id from `review_rules`, `ok` or `fail`; `Rules: none` if none. Keep `should` rules off. Any `fail` makes it `BLOCKED`.
- Line 4: copy `review_context` from the passing gate result.

Below them: `Blockers:` (numbered, or `none`; `file:line`, criterion, rule or principle id, smallest fix), `Suggestions:` (at most 5), `Evidence:` (commands, results).

Return the verdict line and Blockers to the caller.
