# `bong-skills` Repository Instructions

This repository defines the `Bongbetic/bong-skills` skill pack. Treat the current candidate as unqualified until the exact frozen package passes the live rehearsals in `tests/evals/smoke.md`.

## Repository layout

- `skills/<name>/SKILL.md`: seven skills. Each has matching `name`, a `Use when` description, a budget and must-keep checks in `tests/check_skill.py`.
- `skills/setup-bong-skills/scripts/`: standard-library Python. `bong_build.py` is the only command, the controller the skills use. The other modules are its libraries.
- `skills/setup-bong-skills/references/` and `templates/`: shared references and target-project templates. Nothing is installed into a project; the controller keeps its records outside it.
- `skills/bong-orchestrate/references/`, `skills/bong-plan/references/`, `skills/bong-prototype/references/`, `skills/bong-release/references/` and `skills/bong-review/references/`: workflow references bundled with their skills.
- `tests/`: standard-library unit tests, checker and manual evaluation instructions. `CHANGELOG.md` records user-visible changes. `CLAUDE.md` and `.claude/skills` are symlinks.

## Rules

- Keep shipped Python modules limited to the Python 3 standard library.
- Keep skills, scripts, templates, README and tests aligned whenever interfaces or settings change. Keep byte budgets unless a change records its reason.
- Protect user-specific project artifacts and configuration. Do not commit another project's generated `.bong/config.json` or docs.
- The controller runs the local steps with the user's own permissions after a plan approval and labels each fact `observed` or `reported`. This replaced the v10.0 rule that held managed operations until a trusted host integration could enforce them. Never claim a sandbox, a proven approval or untested support.
- Consult the user-selected advisor for material architecture and escalation. A missing advisor leaves the affected decision open.
- Skills never name one harness's tool and never suggest a different harness. Name the scripts folder in words: `setup-bong-skills/scripts` beside the skill's folder.

## Verification

When authorized, create the development environment documented in README and run `.venv/bin/python scripts/verify.py`. This runs the standard suite, skill checker self-test and all-skills check, the controller's help check and development checks. `python3 scripts/verify.py --group standard` runs the dependency-free portion. Qualification requires the separate exact-candidate live rehearsals in `tests/evals/smoke.md`.
