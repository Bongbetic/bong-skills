# Plan format reference

Load this file only when writing a plan from scratch or resolving a plan lint error.

```markdown
# Add subtraction

Setup: npm ci
Tests: node --test --test-reporter=junit --test-reporter-destination={report} {files}
Checks: npm run lint
Full tests: node --test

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

- **Method:** `tdd` (default: failing test first), `check` (config or non-JUnit stacks: Verification must pass), `characterize` (lock behavior without a failing-first test; supports `(keeps)` criteria), `refactor` (behavior-preserving; production code must change), `inspection` (docs only; the reviewer cites evidence per criterion). `investigate` is not a method: `plan new --from-investigation <id>` turns its saved report into a draft.
- **Touches:** every allowed file as `literal:<path>` or bounded `glob:<dir/**>` (broad globs like `glob:**` are refused). For `tdd`, include both test and source files.
- **Review depth:** `light` (small low-risk tickets), `standard` (default), or `deep` (security, data, api, money). Deep lenses are required in reviewer JSON (`"lenses": {...}`).
- **Design:** optional `- Design: docs/design.md#<screen-id>` for UI tickets. Needs `docs/design.md | current` with `Status: active`, and approved screens committed under `docs/prototypes/`. Triggers strict token lint at `green` and `"design"` reviewer JSON evidence.
- **Criteria:** unique IDs across the plan; test names include the ID (`test_ac1_...`). Link a requirement as `- [ ] AC-2 (REQ-1): text`; the ID must be a row for that ticket. A `tdd` criterion describes behavior that fails now; mark `(keeps)` only if it passes now.
- **Setup / Tests / Checks:** optional single plain commands. `Tests:` writes JUnit XML to `{report}` for `{files}` (default: Python `unittest`). `Checks:` runs after `Verification` at `green`.
- **Full tests:** header line (before `## Tickets`) with one plain command that runs every test. Bong runs it at `green` after `Verification` (skipped when identical), before delivery, and readiness regression may be `"full-tests"`. It must pass on the base commit, unless the header line `Full tests now: failing` (with the user's approval) says the plan starts on a failing suite: then the base check is skipped, a failing suite is a warning at green and merge, and finish still needs a pass. `Full tests: none | <reason>` (approved by the user with the plan) runs no suite and is reported as not run, with the reason, at green, the final review and delivery; it cannot pair with `Full tests now: failing` or regression `full-tests`. Code tickets need a `Full tests:` line, `none`, or a Verification that is the whole suite: lint warns without a Readiness section and errors with one; `accept --require-readiness` refuses.
- **Sources:** end in `| current`, `| superseded`, or `| ignored`. A current source may add `| when: <tokens>` (`security`, `data`, `api`, `money`, `refactor`, `planning`), which limits it to tickets whose review lenses match (`refactor` matches `Method: refactor`); `planning` alone withholds it from workers and ticket reviewers. Without `when:` a source applies to every ticket. For long files add `**Source sections**` (`- docs/prd.md#Limits`): the document must be current and the heading must appear exactly once, or approval refuses. A line without `#` names the whole document. A conditional source no ticket matches gets a `source-unmatched` warning.
- **Requirements (optional, before the tickets):** IDs are uppercase tokens ending in a number, optionally dotted (`REQ-1`, `FR-12`, `NFR-2.1`, `REQ-FUN-001`, `US-3`; never `AC-n`). A row starts unindented: `- Requirement FR-1: <text> | Tickets: T1, T2` or `| Deferred: <reason>`. Every ID that leads a heading, list item, checkbox, numbered item or table cell in a current source needs a row; the lint lists the missing ones. A mapped ticket needs a criterion that mentions the ID, and a criterion may mention only IDs mapped to its ticket. A milestone plan defers later-phase work in one row: `- Requirements deferred: FR-6, FR-9..FR-40 | <reason>` (at most 500 IDs). An ID cannot be both mapped and deferred. Unmapped source IDs are recorded at accept and reported at delivery; the final review blocks on one only if the Goal claims it, and compares the current sources with the result. A row's text is the wording briefs quote for its ID when no current source numbers that ID, so a plan on unnumbered sources writes each row in the source's own words.
- **Blocked by:** earlier ticket IDs in the same plan (or `none`).
- **Readiness:** new plans place `## Readiness` before `## Tickets` per `references/readiness.md` (L2 `small` may use `"omit": "auto"`).
- **Architecture Review:** `- Reviewer: <model>`, or `- Skipped by user: <reason>` once the user chose to skip it, with their reason. A plan with one ticket needs neither.
