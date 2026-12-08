# `bong-skills` Repository Instructions

This repository defines the `Bongbetic/bong-skills` agent skill pack (`skills.sh`-compatible) for orchestrated, conflict-free software engineering.

## Repository Layout

- `skills/<name>/SKILL.md`: 6 skills (`setup-bong-skills`, `bong-plan`, `bong-prototype`, `bong-triage`, `bong-orchestrate`, `bong-review`). Each needs frontmatter with `name` matching its directory and a `Use when` description.
- `skills/setup-bong-skills/scripts/`: Python 3 CLIs `bong_flow.py`, `bong_tracker.py`, `bong_herdr.py`, `bong_worktree.py`. `bong_common.py` is a library they import, not a command.
- `skills/setup-bong-skills/references/`: reference files copied to `.bong/refs/` (`protocol.md`, `host-tools.md`, `context7.md`, `human-decisions.md`), plus `interview.md`, which setup reads and does not copy.
- `skills/bong-orchestrate/references/`: reference files only `bong-orchestrate` reads (`herdr.md`, `escalation.md`, `decisions.md`, `learn.md`).
- `skills/bong-review/references/`: reference files only `bong-review` reads (`depth.md`).
- `skills/setup-bong-skills/templates/`: starter files for target projects.
- `tests/`: standard-library `unittest` suite. `tests/check_skill.py` checks each SKILL.md for budget, description, commands, labels, removed keys, references and must-keep rules. `tests/evals/triggers.md` lists trigger prompts; `tests/evals/smoke.md` is a manual smoke run in a real Herdr session.
- `CHANGELOG.md`: user-visible changes.
- `CLAUDE.md`: symlink to `AGENTS.md`. `.claude/skills`: symlink to `../skills`.

## Rules

- **Zero external Python dependencies:** Keep all files under `skills/setup-bong-skills/scripts/` strictly Python 3 standard library only so target repositories need no virtualenv or `pip install`.
- **Keep skills, scripts, and templates aligned:** Whenever a CLI flag, config key, label name, or template file changes, update every referencing `SKILL.md`, template, `README.md`, and test in the same change.
- **No accidental target-project scaffolding here:** When testing or dogfooding, keep `ref/` and runtime artifacts ignored in `.gitignore` and never commit project-specific `.bong/config.json` or `docs/` generated for other repositories.
- **Budgets and must-keep rules:** Each `SKILL.md` has a byte budget and must-keep rules in `tests/check_skill.py`. Change a budget only with a stated reason in the same change.

## Verification

Run before declaring changes complete:

```bash
python3 -m unittest discover -s tests -v
python3 tests/check_skill.py --all
python3 skills/setup-bong-skills/scripts/bong_flow.py --help
python3 skills/setup-bong-skills/scripts/bong_tracker.py --help
python3 skills/setup-bong-skills/scripts/bong_herdr.py --help
python3 skills/setup-bong-skills/scripts/bong_worktree.py --help
```
