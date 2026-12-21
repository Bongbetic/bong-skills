# Plan format reference

Load this file only when writing a plan from scratch or resolving a plan lint error.

```markdown
# Add subtraction

Setup: npm ci
Tests: node --test --test-reporter=junit --test-reporter-destination={report} {files}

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

- **Method:** `tdd` (default: failing test first), `check` (refactoring or config: no new test, Verification must pass), `inspection` (documents only: reviewer checks every criterion).
- **Touches:** every allowed file as `literal:<path>` (or bounded `glob:<pattern>` when enabled). For `tdd`, include both tests and sources.
- **Criteria:** unique IDs across the plan. Each test name holds its ID, e.g. `test_ac1_...`. A `tdd` criterion describes something that does not work yet. Mark `(keeps)` only if a test of it would pass now, e.g. `- [ ] AC-2 (keeps): other members' loans do not count`.
- **Setup / Tests:** optional single commands. `Tests:` writes JUnit XML to `{report}` for `{files}`; defaults to Python `unittest`.
- **Sources:** end in `current`, `superseded`, or `ignored`. For long files add `**Source sections**` with lines like `- docs/prd.md#Limits`.
- **Blocked by:** earlier ticket IDs in the same plan (or `none`).
- **Screens:** require an approved design first (via `bong-prototype`), listed as `current`. Add a criterion that the page follows that file.
- **Readiness:** new plans add `## Readiness` before `## Tickets` per `references/readiness.md`.
