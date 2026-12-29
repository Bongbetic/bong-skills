---
name: setup-bong-skills
description: Use when setting up Bong Skills in a project, checking prerequisites, or adding starter project docs.
---

# Set up Bong Skills

Bong Skills needs no installation in the project. The scripts are in this skill's own `scripts` folder (`<scripts>`). References (`references/`): `protocol.md`, `trust-model.md`, `host-tools.md`, `human-decisions.md`, `interview.md`.

1. **Check tools.** Run `python3 --version` (3.10+), `git --version`, `python3 <scripts>/bong_build.py capabilities`. Unknown harness: ask which it is; never guess. Offer worker, reviewer and architect defaults from `model_menu` (your harness's question tool or a numbered list). Save picks only via `next`. Skipping means: decide at each plan.
2. **Output.** Offer compact output and auto-advance, "on" recommended; save `config --compact on --auto-advance on` only if agreed. Unanswered: off. Advance still stops for approvals and failures, and after merges that leave tickets.
3. **Starter docs.** Offer `templates/` docs; copy picks only; never overwrite an existing file: show additions; the user decides.
4. **Rules.** Ask: "What project-specific rules must we follow? What should we avoid?" Write answers to `docs/rules.md` if present or picked; no rules is valid.
5. **Design.** UI? If so and `docs/design.md` is empty/`pending`, offer `bong-prototype` now or "Decide later".
6. **Legacy `.bong/`.** If present, leave it untouched; read `references/legacy.md`.
7. **Inventory** checks, CI, deploy, rollback and monitoring from docs (never run release commands); hand off to `bong-plan`.
