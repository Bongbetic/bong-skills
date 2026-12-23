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
- **Sources:** end in `| current`, `| superseded`, or `| ignored`. For long files add `**Source sections**` (`- docs/prd.md#Limits`).
- **Blocked by:** earlier ticket IDs in the same plan (or `none`).
- **Readiness:** new plans place `## Readiness` before `## Tickets` per `references/readiness.md` (L2 `small` may use `"omit": "auto"`).
