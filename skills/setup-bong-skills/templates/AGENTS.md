# Agent Instructions

Resolve paths relative to this file. Follow the workflow matching task size.

## Core Behavioral Rules

1. **Think before coding:** State assumptions, ambiguities, tradeoffs, and simpler alternatives before editing. If uncertain or requirements conflict, stop and ask.
2. **Simplicity first:** Write the minimum code that solves the current problem. No speculative features, no single-use abstractions, no unrequested configurability. If 200 lines can be 50, simplify.
3. **Surgical changes:** Touch only what the active task or ticket owns. Do not restyle or refactor unrelated code. Clean up only unused imports/variables your change created; report pre-existing dead code instead of deleting it.
4. **Goal-driven execution:** Convert vague tasks into testable checks before writing code, and verify against live output before reporting done.

## Setup & Context Rules

- **Setup gate:** Before coding, check `.bong/config.json` and `docs/rules.md`. If setup is missing or checks are blank, run `setup-bong-skills` first.
- **Living context:** Read `docs/context.md` before starting any non-trivial work, and update it whenever architecture, layout, active focus, or decisions change. Keep `docs/context.md` under ~100 lines.
- **Re-read before editing:** Read target files, callers, and tests immediately before editing so decisions match live code, not memory.
- **Context7 docs:** When designing or coding against external libraries, SDKs, or frameworks, verify current APIs via `npx ctx7@latest` (or installed type definitions/source) when Context7 is enabled in `.bong/config.json`.
- **Remote lock:** Always run `python3 .bong/scripts/bong_tracker.py verify` before creating tickets, commenting, closing issues, or pushing. Never target any remote other than the locked `origin` in `.bong/config.json`.

## Scale Gate

- **Trivial (single file, obvious small fix):** Surgical edit + run relevant checks + brief report.
- **Focused (small feature or bug, 1-2 slices):** Verify or create a single ticket with `ready-for-agent` criteria and tests, implement, review with `bong-review`, close `--verified`.
- **Epic / New Feature / Multi-file Refactor:** Run `bong-plan` (grill, Context7 research, spec, prototype gate if UI, ticket breakdown, publish) then `bong-orchestrate` (conflict-free waves, worktrees, independent review, context sync).

## Skills

| Skill | When to use |
|---|---|
| `setup-bong-skills` | Initialize project setup, tracker/remote lock, roles/models, Herdr mode, and 7-domain context |
| `bong-plan` | Research, grill ambiguities, write spec in `docs/plans/`, and publish parent + child tickets |
| `bong-prototype` | Build interactive GUI prototype(s) and lock approved tokens/components into `docs/design.md` |
| `bong-triage` | Research, grill, scope, and classify backlog issues (`ready-for-agent` / `needs-human` / `needs-grilling`) |
| `bong-orchestrate` | Execute a parent spec ticket end-to-end via conflict-free parallel waves, worktrees, and lazy Advisor |
| `bong-review` | Run independent review on a ticket, branch, or PR against Spec, Craft (`docs/principles.md`), and UI (`docs/design.md`) |

## Required Reading & Precedence

1. Explicit user instructions for the current task
2. [`docs/rules.md`](docs/rules.md) — project stack, layout, check commands, and domain invariants
3. [`docs/design.md`](docs/design.md) — UI tokens, components, accessibility, and approved prototype (when UI files are touched)
4. [`docs/principles.md`](docs/principles.md) — coding standards, debuggability, robustness, and verification rules
5. [`docs/context.md`](docs/context.md) — active focus, architecture snapshot, decision log (ADRs), and gotchas
