---
name: setup-bong-skills
description: Use when setting up Bong Skills in a project, checking prerequisites, or adding starter project docs.
---

# Set up Bong Skills

Bong Skills needs no installation in the project; records stay outside it. The scripts are in this skill's own `scripts` folder (`<scripts>` below). References: `references/protocol.md`, `references/trust-model.md`, `references/host-tools.md`, `references/human-decisions.md`, `references/interview.md`.

1. **Check tools.** Run `python3 --version` (3.10+ required), `git --version`, and `python3 <scripts>/bong_build.py capabilities` to detect the harness and listed models. If unclear, ask and rerun with `--harness <name>`. Show anything missing.
2. **Offer starter docs** from `templates/`: `AGENTS.md`, `docs/context.md`, `docs/rules.md`, `docs/principles.md`, and `docs/design.md`. Copy only those the user picks. Never overwrite an existing file; for existing ones, show additions and let the user decide.
3. **Rules.** Ask: "What project-specific rules must we follow? What should we avoid?" Write answers to `docs/rules.md`. No rules is valid.
4. **Design.** Ask if the project has a UI. If unsettled, offer "Decide later" and keep `docs/design.md` pending.
5. **Legacy `.bong/`.** If `.bong/runtime/`, `.bong/scripts/`, or `.bong/config.json` exists, leave it untouched and read `references/legacy.md`.
6. **Inventory** existing checks, CI, build artifacts, deployment, rollback, and monitoring tools from project docs. Never run release commands.
7. Tell the user to ask for a plan so `bong-plan` takes over.
