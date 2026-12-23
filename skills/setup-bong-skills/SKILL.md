---
name: setup-bong-skills
description: Use when setting up Bong Skills in a project, checking prerequisites, or adding starter project docs.
---

# Set up Bong Skills

Bong Skills needs no installation in the project; records stay outside it. The scripts are in this skill's own `scripts` folder (`<scripts>` below). References: `references/protocol.md`, `references/trust-model.md`, `references/host-tools.md`, `references/human-decisions.md`, `references/interview.md`.

1. **Check tools.** Run `python3 --version` (3.10+), `git --version`, and `python3 <scripts>/bong_build.py capabilities` (harness, models, `trackers`). If unclear, ask and rerun with `--harness <name>`. Mention `bong_build.py config` for personal defaults (`--compact on`, `--auto-advance on`).
2. **Offer starter docs** from `templates/`: `AGENTS.md`, `docs/context.md`, `docs/rules.md`, `docs/principles.md`, `docs/design.md`. Copy only picked files; never overwrite an existing file (show additions and let the user decide).
3. **Rules.** Ask: "What project-specific rules must we follow? What should we avoid?" Write answers to `docs/rules.md` if present/picked. No rules is valid.
4. **Design.** Ask if the project has a UI. If yes and `docs/design.md` is empty/`pending`, offer `bong-prototype` now or "Decide later".
5. **Legacy `.bong/`.** If `.bong/runtime/`, `.bong/scripts/`, or `.bong/config.json` exists, leave it untouched and read `references/legacy.md`.
6. **Inventory** checks, CI, deploy, rollback, and monitoring from docs (never run release commands), then hand off to `bong-plan`.
