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

- **Method:** `tdd` (default: failing test first), `check` (config or non-JUnit stacks; Verification must pass), `characterize` (locks behavior without a failing-first test; allows `(keeps)` criteria), `refactor` (behavior-preserving; production code must change), `inspection` (docs only; the reviewer cites each criterion). `investigate` is not a method; `plan new --from-investigation <id>` drafts from its report.
- **Touches:** each allowed file as `literal:<path>` or bounded `glob:<dir/**>`; `glob:**` is refused. A `tdd` ticket lists its test and source files.
- **Review depth:** `light` (small, low-risk), `standard` (default) or `deep` (security, data, api, money). Deep tickets need `"lenses": {...}` in reviewer JSON.
- **Design:** optional `- Design: docs/design.md#<screen-id>` on UI tickets. It needs `docs/design.md | current` with `Status: active` and approved screens committed under `docs/prototypes/`. It triggers strict token lint at `green` and `"design"` evidence in reviewer JSON.
- **Criteria:** IDs unique across the plan; test names include the ID (`test_ac1_...`). A requirement link reads `- [ ] AC-2 (REQ-1): text`; its ID must be a row for that ticket. A `tdd` criterion must fail now; `(keeps)` only if it passes now.
- **Setup / Tests / Checks:** optional single plain commands. `Tests:` writes JUnit XML to `{report}` for `{files}` (default: Python `unittest`). `Checks:` runs after `Verification` at `green`.
- **Full tests:** a header line before `## Tickets` with one plain command for every test. Bong runs it at `green` after `Verification` (skipped when identical) and before delivery; readiness regression may be `"full-tests"`. It must pass on the base commit unless the header `Full tests now: failing` (user-approved) says the plan starts on a failing suite; then the base check is skipped, failures warn at green and merge, and finish still needs a pass. `Full tests: none | <reason>` (user-approved) runs nothing and is reported as not run at green, final review and delivery; it cannot pair with `Full tests now: failing` or regression `full-tests`. A code ticket needs a Full tests line, `none`, or a Verification that is the whole suite. Lint warns without a Readiness section and errors with one; `accept --require-readiness` refuses.
- **Sources:** each line ends `| current`, `| superseded` or `| ignored`. `| when: <tokens>` (`security`, `data`, `api`, `money`, `refactor`, `planning`) on a current source limits it to tickets whose review lenses match (`refactor` matches `Method: refactor`); `planning` alone keeps it from workers and ticket reviewers. Without `when:` it applies to every ticket. A long file gets `**Source sections**` entries such as `- docs/prd.md#Limits`; the document must be current and the heading must appear exactly once, or approval refuses. A line without `#` names the whole document. A conditional source no ticket matches gets a `source-unmatched` warning.
- **Requirements (optional, before tickets):** IDs are uppercase tokens ending in a number, optionally dotted (`REQ-1`, `FR-12`, `NFR-2.1`, `REQ-FUN-001`, `US-3`; never `AC-n`). A row starts unindented: `- Requirement FR-1: <text> | Tickets: T1, T2` or `| Deferred: <reason>`. Lint lists each ID that leads a heading, list item, checkbox, numbered item or table cell in a current source and has no row. A mapped ticket needs a criterion that names the ID, and a criterion names only IDs mapped to its ticket. A milestone plan defers later-phase work in one row: `- Requirements deferred: FR-6, FR-9..FR-40 | <reason>` (at most 500 IDs); no ID is both mapped and deferred. Unmapped source IDs are recorded at accept and reported at delivery. The final review blocks on one only if the Goal claims it, and compares the current sources with the result. A row's text is quoted in briefs when no current source numbers its ID, so write it in the source's own words.
- **Blocked by:** earlier ticket IDs in this plan, or `none`.
- **Readiness:** new plans put `## Readiness` before `## Tickets` (`references/readiness.md`; L2 `small` may use `"omit": "auto"`).
- **Architecture Review:** `- Reviewer: <model>`, or `- Skipped by user: <reason>` when the user chose to skip it, with their reason. One-ticket plans need neither.
