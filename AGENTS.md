# `bong-skills` Repository Instructions

This repository defines the `Bongbetic/bong-skills` skill pack. Treat the current candidate as unqualified until the exact frozen package passes independent host, provider, migration and acceptance rehearsals.

## Repository layout

- `skills/<name>/SKILL.md`: six skills. Each has matching `name`, a `Use when` description, a budget and must-keep checks in `tests/check_skill.py`.
- `skills/setup-bong-skills/scripts/`: four public standard-library Python entry points: `bong_flow.py`, `bong_tracker.py`, `bong_runtime.py` and `bong_worktree.py`. The other modules are libraries.
- `skills/setup-bong-skills/references/` and `templates/`: setup instructions and target-project templates. The complete project installation is pinned under `.bong/runtime/generations/<inventory SHA256>/skills/`, not copied to a separate references directory.
- `skills/bong-orchestrate/references/` and `skills/bong-review/references/`: workflow references bundled with their skills.
- `tests/`: standard-library unit tests, checker and manual evaluation instructions. `CHANGELOG.md` records user-visible changes. `CLAUDE.md` and `.claude/skills` are symlinks.

## Rules

- Keep shipped Python modules limited to the Python 3 standard library.
- Keep skills, scripts, templates, README and tests aligned whenever interfaces or settings change. Keep byte budgets unless a change records its reason.
- Protect user-specific project artifacts and configuration. Do not commit another project's generated `.bong/config.json` or docs.
- A trusted host integration and protected authority are required for installation and managed operations. A JSON observation, project worktree or claimed identity is not that authority.
- Consult the user-selected advisor for material architecture and escalation. A missing advisor leaves the affected decision open.

## Verification

When authorized, create the development environment documented in README and run `.venv/bin/python scripts/verify.py`. This runs the standard suite, skill checker self-test and all-skills check, four public help checks and development checks. `python3 scripts/verify.py --group standard` runs the dependency-free portion. Qualification requires the separate exact-candidate live rehearsals in `tests/evals/smoke.md`.
