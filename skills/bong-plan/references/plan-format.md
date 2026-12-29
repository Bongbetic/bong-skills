# Plan format reference

Load this file only when writing a plan from scratch or resolving a plan lint error.

```markdown
# Add subtraction

Setup: npm ci
Tests: node --test --test-reporter=junit --test-reporter-destination={report} {files}
Checks: npm run lint

## Goal
Users can subtract two numbers.

## Sources
- docs/prd.md | current

## Architecture Review
- Reviewer: <model>
- Blocker: <problem> | Decision: <the user's decision>

## Tickets
### Ticket T1: Add sub
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/calc.mjs, literal:test/calc.test.mjs
- Method: tdd
- Verification: node --test
- Review depth: standard

**Scope**
- Add sub(a, b) to src/calc.mjs

**Acceptance Criteria**
- [ ] AC-1: sub(5, 3) returns 2
```

## Field rules

- **Method:** `tdd` (default: failing test first), `check` (refactoring/config/non-JUnit stacks: Verification must pass), `characterize` (lock down existing behavior without a failing-first test; supports all `(keeps)` criteria), `inspection` (docs only: reviewer cites evidence per criterion).
- **Touches:** every allowed file as `literal:<path>` or bounded `glob:<dir/**>` (broad globs like `glob:**` are refused). For `tdd`, include both test and source files.
- **Review depth:** `light` (L2 small low-risk tickets), `standard` (default), or `deep (security, data, api, money)`. Deep lenses are required in reviewer JSON (`"lenses": {...}`).
- **Design:** optional `- Design: docs/design.md#<screen-id>` (or `docs/design.md`) for UI tickets. Requires `docs/design.md | current` with `Status: active`, approved screen `Version`/`Prototype` committed under `docs/prototypes/`. Triggers strict zero-LLM token lint at `green` and required `"design"` reviewer JSON evidence.
- **Criteria:** unique IDs across the plan. Test names include their ID (e.g. `test_ac1_...`). A `tdd` criterion describes behavior that fails now; mark `(keeps)` only if passing now, e.g. `- [ ] AC-2 (keeps): existing loans stay valid`.
- **Setup / Tests / Checks:** optional single plain commands. `Tests:` writes JUnit XML to `{report}` for `{files}` (defaults to Python `unittest`). `Checks:` runs static/lint checks after `Verification` at `green`.
- **Sources:** end in `| current`, `| superseded`, or `| ignored`. A current source may add `| when: <tokens>` (comma separated: `security`, `data`, `api`, `money`, `refactor`, `planning`). It reaches a ticket whose review lenses match a token (or `Method: refactor` for `refactor`). `planning` alone withholds the source from workers and ticket reviewers; with other tokens, those tokens still apply. Without `when:` a source applies to every ticket. For long files add `**Source sections**` (`- docs/prd.md#Limits`): the document must be a current source and the heading must appear exactly once in it, or approval refuses the hint. Bullets, backticks and `none`/`n/a` are ignored in that field. A line without `#` names the whole document.
- **Requirements (optional, plan level, before the tickets):** a row is a line that starts `- Requirement REQ-<n>: ` (unindented), such as `- Requirement REQ-1: <text> | Tickets: T1, T2` or `- Requirement REQ-1: <text> | Deferred: <reason>`. Once any such row exists, each mapped ticket needs an acceptance criterion that mentions its REQ ID, and a criterion may mention only the REQ IDs mapped to its ticket. A ticket merged earlier and not listed again keeps its saved criteria for this check. Tickets without a requirement are fine. Lines that look like a row but are not read as one (indented, starred, another case, or after the first ticket) are warnings that name the line. A current-source heading with a REQ ID that the plan neither maps nor defers gives a warning. A plan with a `Bong plan format:` line keeps these findings as warnings. A finding about a ticket merged earlier and unchanged is a warning too, since accept carries that ticket over; a merged ticket whose content changed is still refused.
- **Blocked by:** earlier ticket IDs in the same plan (or `none`).
- **Readiness:** new plans place `## Readiness` before `## Tickets` per `references/readiness.md` (L2 `small` may use `"omit": "auto"`).
