---
name: bong-prototype
description: >-
  Build interactive GUI prototypes first for visual review, iterate until the user
  approves, lock approved design tokens, components, states, and accessibility rules
  into docs/design.md, and unblock downstream production UI tickets.
---

# `bong-prototype` — Prototype-First GUI Gate

Never build production UI code before an interactive prototype is approved and locked in `docs/design.md`.

## Step 1: Ground Requirements

1. Read `docs/rules.md`, `docs/context.md`, `docs/design.md`, and the active prototype ticket (if any).
2. Identify target flows, user roles, data density, responsive breakpoints, and required states (`default`, `loading`, `empty`, `validation error`, `failure`).

## Step 2: Build Interactive Prototype(s)

- Generate a self-contained clickable prototype under `.bong/prototypes/<slug>.html` (or an isolated preview route when the project already has a running frontend framework, keeping prototype files cleanly separated).
- When visual direction is undecided, present **2-3 distinct layout/aesthetic directions** toggleable in the prototype so the user can compare concrete tradeoffs instead of guessing from prose.
- Wire realistic interactive transitions (switching tabs, triggering loading/empty/error states, opening dialogs/forms) so layout hierarchy and edge states can be verified before locking tokens.
- Keep prototypes lightweight and fast to iterate; do not build backend persistence inside the prototype.

## Step 3: Present & Iterate

1. Give the user the exact local path (e.g., `.bong/prototypes/<slug>.html`) or preview URL to open and test.
2. Summarize the key design choices (layout structure, color palette, typography, interaction flow).
3. Gather feedback and revise the prototype until the user explicitly approves a direction.

## Step 4: Lock `docs/design.md` & Unblock UI Tickets

Once the user approves the prototype:
1. Update `docs/design.md` setting `Status: active` and filling every section directly from the approved prototype:
   - **Approved Prototype:** exact file/route path + approval date.
   - **Design Tokens:** exact colors (bg, surface, text, accent, semantic error/warn/ok), font families/sizes/weights, spacing scale, border radii, shadows.
   - **Components & Layout Patterns:** navigation shell, grid/flex rules, reusable component anatomy.
   - **Required Interactive States:** explicit styling/behavior for hover, focus-visible, loading, empty, validation error, and API error.
   - **Responsive Breakpoints & Accessibility:** breakpoints and target standard (default `WCAG 2.2 AA`, keyboard navigation, contrast).
2. Record the approved design decision in `docs/context.md`.
3. If executed for a `prototype` gate ticket `#T`, close it with verification evidence so downstream UI tickets become eligible:
   ```bash
   python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --comment "Approved prototype <path> and locked docs/design.md."
   ```
