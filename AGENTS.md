# `bong-skills` Repository Instructions

This repository defines the `Bongbetic/bong-skills` agent skill pack (`skills.sh`-compatible) for orchestrated, conflict-free software engineering.

## Repository Layout

- `skills/<name>/SKILL.md` — 6 skills (`setup-bong-skills`, `bong-plan`, `bong-prototype`, `bong-triage`, `bong-orchestrate`, `bong-review`). Each `SKILL.md` must have valid YAML frontmatter with `name` matching its directory and a clear `description`.
- `skills/setup-bong-skills/scripts/` — Deterministic Python 3 CLIs (`bong_common.py`, `bong_tracker.py`, `bong_herdr.py`, `bong_worktree.py`).
- `skills/setup-bong-skills/templates/` — Starter files scaffolded into target projects (`.bong/config.json` schema, `AGENTS.md`, `principles.md`, `rules.md`, `design.md`, `context.md`).
- `tests/` — Standard-library `unittest` suite covering scripts, scheduling, tracker CLI builders, Herdr/Advisor escalation, and git worktree operations.
- `CLAUDE.md` — Symlink to `AGENTS.md`.
- `.claude/skills` — Symlink to `../skills`.

## Rules

- **Zero external Python dependencies:** Keep all files under `skills/setup-bong-skills/scripts/` strictly Python 3 standard library only so target repositories need no virtualenv or `pip install`.
- **Keep skills, scripts, and templates aligned:** Whenever a CLI flag, config key, label name, or template file changes, update every referencing `SKILL.md`, template, `README.md`, and test in the same change.
- **No accidental target-project scaffolding here:** When testing or dogfooding, keep `ref/` and runtime artifacts ignored in `.gitignore` and never commit project-specific `.bong/config.json` or `docs/` generated for other repositories.

## Verification

Run before declaring changes complete:

```bash
python3 -m unittest discover -s tests -v
python3 skills/setup-bong-skills/scripts/bong_tracker.py --help
python3 skills/setup-bong-skills/scripts/bong_herdr.py --help
python3 skills/setup-bong-skills/scripts/bong_worktree.py --help
```
