---
name: bong-prototype
description: Use when a UI screen or flow is new or changing and docs/design.md has no approved prototype for it, or a prototype gate ticket is open.
---

# bong-prototype

Write no production UI before the user approves the prototype and `docs/design.md` is `Status: active`.

## Step 1: Preflight

```bash
python3 .bong/scripts/bong_flow.py preflight --need 2
```

Stop if the script is missing or preflight fails: tell the user to run `setup-bong-skills`.

Read `docs/rules.md`, `docs/context.md`, `docs/design.md` and the open `prototype` ticket `<T>`, if any: `python3 .bong/scripts/bong_tracker.py ticket-view <T> --full`.

List flows, user roles, data density, breakpoints and states (`default`, `loading`, `empty`, `validation error`, `failure`). Ask gaps in plain chat. Continue when every flow is listed.

## Step 2: Build

- Write a self-contained clickable `.bong/prototypes/<slug>.html`, or a preview route if the project has a frontend framework. Keep it apart from production code.
- If the visual direction is open, build 2 or 3 distinct directions the user can switch between.
- Wire real transitions: tabs, loading, empty and error states, dialogs, forms. No backend persistence.

Continue when every required state is clickable.

## Step 3: Present and decide

1. Give the user the exact path or URL and the key choices: layout, palette, typography, flow.
2. Ask through the host question tool (`.bong/refs/protocol.md`): `Approve`, `Iterate`, `New direction`, recommended first. No question tool: numbered question in chat.
3. On `Iterate` or `New direction`, change the prototype in step 2 and ask again.

Continue only when the answer is `Approve`.

## Step 4: Lock design.md

Set `Status: active` in `docs/design.md`. Fill each placeholder from the approved prototype:

- `## Approved Prototype`: path and approval date.
- `## Design Tokens`: colors (background, surface, text, accent, semantic states), typography, spacing, radii, elevation.
- `## Components & Layout Patterns`: navigation shell, grid rules, component anatomy.
- `## Required Interactive States`: hover, focus-visible, loading, empty, validation error, failure.
- `## Responsive Breakpoints & Accessibility`: breakpoints, keyboard, contrast; target `WCAG 2.2 AA` unless the user names another.

Record the decision in `docs/context.md`. Continue when `docs/design.md` has no placeholder left. Ask through the host question tool whether to commit `docs/design.md` and `docs/context.md` (worktrees cut from committed history would otherwise see `Status: pending`); commit only on a yes.

## Step 5: Close the gate ticket

Close the `prototype` gate ticket `<T>` so its UI tickets can start:

```bash
python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --no-evidence "prototype approved by user"
```

If it exits 1, tell the user why and stop. Without a gate ticket, skip this step.

Next: `bong-orchestrate`, or `bong-plan` when no spec exists yet.
