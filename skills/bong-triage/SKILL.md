---
name: bong-triage
description: >-
  Triage incoming backlog issues and needs-grilling tickets. Researches the codebase
  and Context7 docs, grills ambiguous decisions, defines Touches scope and testable
  Acceptance Criteria, and classifies issues as ready-for-agent, needs-human, or
  needs-grilling.
---

# `bong-triage` — Issue Readiness & Classification

Keep the execution queue clean so Workers only ever receive unambiguous, conflict-free `ready-for-agent` tickets.

## Step 1: Fetch Untriaged Queue

```bash
python3 .bong/scripts/bong_tracker.py verify
python3 .bong/scripts/bong_tracker.py list-triage
```

## Step 2: Research Before Asking

For each issue in the queue:
1. Read `docs/context.md` and `docs/rules.md`.
2. Dispatch the **Researcher** role (read-only) to find affected modules, callers, tests, and potential `Touches:` ownership.
3. If external libraries or SDKs are involved and Context7 is enabled, query pinned docs via `npx ctx7@latest` (max 3 calls per topic).
4. Inspect related open issues/PRs for duplicates or missing `Blocked by:` dependencies.

## Step 3: Classify & Grill Ambiguities

Classify each issue into one bucket:

- **Duplicate / Obsolete:** Propose closing to the user with the duplicate issue/commit reference. Never close an unexecuted ticket without explicit user confirmation.
- **Ambiguous (`needs-grilling`):** Walk unresolved product, UX, or architecture questions with the user one decision cluster at a time with a recommended default. Record settled choices in `docs/context.md`.
- **Human-in-the-Loop (`needs-human`):** Tasks agents cannot execute (secrets, cloud provisioning, billing, OAuth apps, DNS, prod cutovers, visual prototype approval). Write numbered human instructions plus a concrete verification command (e.g., `test -n "$SECRET_NAME"`).
- **Ready (`ready-for-agent`):** Promote ONLY when ALL 6 criteria hold:
  1. Single focused goal with explicit `Scope` and `Out of Scope`.
  2. Zero unresolved design or product forks.
  3. External APIs verified against Context7 or installed source.
  4. Explicit `Touches:` paths/globs declared for conflict-free scheduling.
  5. All `Blocked by:` dependencies declared (`Parent: #N` if part of a spec).
  6. Binary `Acceptance Criteria` (`- [ ]`) and exact `Verification` command(s) stated.

## Step 4: Update Tracker Labels & Ticket Body

Edit the issue body on the tracker (`gh issue edit`, `gt issue edit`, `glab issue update`) to follow the standard `Parent:`, `Blocked by:`, `Touches:`, `Scope`, `Out of Scope`, `Acceptance Criteria`, `Verification` format, then transition labels:

```bash
python3 .bong/scripts/bong_tracker.py ticket-label <id> \
  --add ready-for-agent \
  --remove needs-triage needs-grilling
```
