---
name: bong-plan
description: >-
  Research the codebase and Context7 docs, grill ambiguities, write a structured
  spec in docs/plans/YYYY-MM-DD-topic.md, partition work into conflict-free
  parent/child tickets with Touches ownership and binary Acceptance Criteria,
  and publish to GitHub, Gitea (gt), or GitLab.
---

# `bong-plan` — Spec & Conflict-Free Ticket Breakdown

Turn project requirements into an approved spec and a conflict-free ticket DAG locked to the issue tracker.

## Step 1: Pre-Flight Context Check

1. Confirm `.bong/config.json`, `docs/rules.md`, and `docs/context.md` exist. If missing, stop and run `setup-bong-skills` first.
2. Run `python3 .bong/scripts/bong_tracker.py verify`.
3. Read `docs/context.md`, `docs/rules.md`, and `docs/design.md`.

## Step 2: Research First (Read-Only + Context7)

Before grilling the user on things code or docs already settle:
- Dispatch the **Researcher** role (read-only subagent or Herdr `researcher` pane via `bong_herdr.py spawn researcher`, fallback direct read-only inspection) to map relevant existing files, types, tests, and call sites.
- For every external library/SDK/framework involved, query live documentation via Context7 (when enabled in `.bong/config.json`):
  ```bash
  npx ctx7@latest library "<LibraryName>" "<specific topic>"
  npx ctx7@latest docs "/<org>/<project>" "<specific question>"
  ```
  Rules: max 3 lookups per library question; never include secrets or proprietary code; run outside network-restricted sandboxes. If Context7 fails or quota is exhausted, inspect installed source/types or official docs and note the fallback explicitly.
- Save non-trivial findings in `docs/research/YYYY-MM-DD-<topic>.md` (or `.bong/handoffs/`) and cite exact `file:line` and pinned versions.

## Step 3: Grill Unresolved Decisions

Walk remaining product, architecture, and edge-case forks with the user one focused cluster at a time, giving a concrete recommended default for each question. Do not silently assume behavior.
Record settled decisions as dated one-line ADRs in `docs/context.md`.

## Step 4: Draft the Spec (`docs/plans/YYYY-MM-DD-<short-topic>.md`)

Design the breakdown so parallel execution is fast and conflict-free:
- **Foundation / shared contracts first:** Schemas, shared types, interfaces, and migrations land in early blocking tickets so later feature tickets do not touch the same files.
- **Disjoint `Touches:` per parallel branch:** Partition files/directories explicitly (`src/auth/**`, `src/billing/**`) so sibling tickets can run simultaneously in separate worktrees without overlap. Never leave `Touches:` blank on parallel tickets.
- **GUI Prototype Gate:** If the feature introduces or changes GUI screens/flows and `docs/design.md` does not yet lock an approved prototype for it, make the first UI ticket a `prototype` gate (`Labels: ticket, prototype, needs-human`) blocking all production UI tickets (`bong-prototype`).
- **HITL tickets (`needs-human`):** Extract credentials, external dashboard setup, DNS, billing, or prod actions into explicit `needs-human` tickets containing numbered steps + a machine-checkable verification command.
- **Readiness bar:** Every autonomous ticket (`Labels: ticket, ready-for-agent`) must have: single goal, explicit `Touches:`, `Blocked by:`, `Scope`, `Out of Scope`, binary `Acceptance Criteria` (`- [ ]`), and exact `Verification` command(s). Any ticket with unresolved design questions gets `Labels: ticket, needs-grilling`.

Use this exact structure in `docs/plans/YYYY-MM-DD-<short-topic>.md` (required for `bong_tracker.py publish-plan`):

```markdown
# <Spec Title>

## Goal
## Non-Goals
## Architecture & Shared Contracts
## End-to-End Verification

## Tickets

### Ticket T1: <Short imperative title>
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: src/shared/types.ts, tests/shared/types.test.ts
- Verification: npm test -- tests/shared/types.test.ts

**Scope**
- ...

**Out of Scope**
- ...

**Acceptance Criteria**
- [ ] ...
```

## Step 5: Ticket Count & Breakdown Approval Gate

Before creating any tracker issue, present to the user:
1. Total ticket count and breakdown by classification (`ready-for-agent`, `prototype`, `needs-human`, `needs-grilling`).
2. Proposed parallel wave order (which tickets run concurrently without `Touches:` conflict, which wait on blockers).
3. Each ticket's title, `Touches:`, blockers, and Acceptance Criteria.

Wait for explicit user approval (adjust scope/splits if requested).

## Step 6: Publish to Locked Tracker

1. Run dry-run preview first if needed, then publish:
   ```bash
   python3 .bong/scripts/bong_tracker.py publish-plan docs/plans/YYYY-MM-DD-<short-topic>.md
   ```
   The script writes `<!-- bong-parent: #N -->` and `<!-- bong-issue: #M -->` back into the plan file immediately after each issue creation, making retries safe after partial network failures.
2. Update `docs/context.md` **Active Focus** with the new Parent Spec `#N` and open child queue.
3. Ask whether to start execution now with `bong-orchestrate` (or `bong-prototype` first if a prototype gate was created).
