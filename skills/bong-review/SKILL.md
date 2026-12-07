---
name: bong-review
description: >-
  Run an independent multi-lens code review on a ticket worktree, branch, or diff
  comparing against Spec Acceptance Criteria and Touches scope, Engineering
  Principles (simplicity, debuggability, robustness), Context7 pinned APIs, and
  docs/design.md UI compliance.
---

# `bong-review` — Independent Multi-Lens Code Review

Evaluate changes strictly against requirements, code quality, and design contracts before merging or closing a ticket.

## Independence Rule

Never let the same Worker context that wrote a diff sign off its own work. Always run review in a fresh Orchestrator/Reviewer context or parallel read-only review subagents.

## Step 1: Collect Evidence

1. Identify diff target (e.g., `bong/spec-<parent>...bong/ticket-<id>`, PR branch, or `main...HEAD`) and list modified files (`git diff --name-only <range>`).
2. Read:
   - Target ticket Acceptance Criteria, `Scope`, `Out of Scope`, and `Touches:`
   - `docs/context.md` and `docs/rules.md`
   - `docs/principles.md`
   - `docs/design.md` (required whenever UI/style/component files are touched)

## Step 2: Inspect Across 3 Lenses (Parallel Read-Only When Supported)

1. **Lens 1 — Spec, Scope & `Touches:`**
   - Every Acceptance Criterion is proven by real code + deterministic tests (no stubs, `TODO`s, or mocked unit under test).
   - Zero unrequested changes outside `Scope` or `Touches:` (no drive-by reformatting or unrelated refactoring).
   - New or changed boundary conditions and failure paths have tests with literal expected values.

2. **Lens 2 — Craft, Debuggability, Robustness & Context7**
   - **Simplicity:** Flat control flow (guard clauses, early returns), no over-engineered single-use abstractions, no thin pass-through layers.
   - **Pragmatic DRY & Orthogonality:** Pure core separated from I/O shell; no duplicated domain rules/constants; orphans created by this diff removed.
   - **Fail-Fast & Errors:** Trust-boundary validation present; errors carry operation, identifier/shape (never secrets), and cause; zero swallowed errors or silent fake defaults.
   - **Debuggability & Robustness:** Boundary observability where appropriate; edge cases (empty, null/missing, bounds, timezones) handled; files/connections/timers cleaned up; loops/batches/retries bounded and timed out; no secret leakage or injection vectors.
   - **External API accuracy:** When unfamiliar or updated library APIs are used, verify signatures/options against `npx ctx7@latest` or installed definitions.

3. **Lens 3 — UI Design Contract (`docs/design.md`, when UI files touched)**
   - Uses approved tokens, typography, spacing, and components from `docs/design.md` (no ad-hoc hard-coded colors or conflicting styles).
   - Implements required states (`default`, `loading`, `empty`, `validation error`, `failure`), breakpoints, and accessibility requirements (`WCAG 2.2 AA`, keyboard navigation, focus visibility).

## Step 3: Report Verdict (`PASS` or `BLOCKED`)

Separate objective defects from optional polish:
- **Verdict:** `PASS` (only when zero Blockers exist and checks actually passed) or `BLOCKED`.
- **Blockers:** Numbered list with exact `file:line`, violated criterion/principle, and concrete minimal fix.
- **Suggestions:** Optional non-blocking improvements (never fail a ticket over Suggestions).
- **Evidence:** Exact test/check commands run and observed results.
