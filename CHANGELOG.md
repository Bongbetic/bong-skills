# Changelog

All notable changes to bong-skills are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `bong_flow.py`, a composite script with `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`, `release-ticket` and `rules`.
- Project rules: `docs/rules.md` gets a `## Rules` section with one rule per line, `- R1 [must] text | applies: glob | check: command`.
- `start-ticket` returns the text of each `must` rule that applies to the ticket, for the worker brief.
- `gate-ticket` runs the `check` command of each applying rule and records the result in the checks file.
- `land-ticket` refuses a review whose `Rules:` line does not name every applying `must` rule.
- `rules --lint` reports rule errors: duplicate ids, more than 30 rules, and rule text over 160 characters.
- Evidence files per ticket: `ticket-<id>-checks.json` from `run-checks`, and `ticket-<id>-review.md` with the verdict; both count only at the ticket branch's current head commit.
- `ticket-state <id> <state>` sets one workflow label and removes the other state labels in one call.
- `lint-plan` checks a plan file for publish errors and runs no tracker command.
- `finish-spec` pushes the spec branch, opens a pull request into the configured base branch and labels the parent issue `awaiting-merge`; the parent stays open.
- `run-checks` in `bong_worktree.py` runs the configured checks and `--cmd` commands for one ticket or the spec, with `--only` and `--exclude` to select checks.
- Shared reference files in `skills/setup-bong-skills/references/`: `protocol.md`, `host-tools.md` and `context7.md`.
- Principles in `templates/principles.md` have ids `P1` to `P26`; new principles P9 (compatibility and migrations), P10 (concurrency), P11 (change discipline) and P12 (agent conduct).
- `tests/check_skill.py` checks each SKILL.md for unknown subcommands and flags, removed config keys, invented labels, missing reference files, the size budget, the `Use when` description and the must-keep rules.
- Continuous integration in `.github/workflows/test.yml` runs the unit tests, the CLI help commands and the skill checker self-test on Python 3.10 and the newest Python 3.
- `tests/evals/triggers.md`, a manual checklist of prompts that should and should not start each skill.

### Changed

- `ticket-close --verified` refuses unless the ticket's checks and review evidence pass for its head commit; a ticket with no code branch needs `--no-evidence "<reason>"`, and the reason goes into the closing comment.
- The pack no longer closes the parent spec issue; its pull request body says `Closes #<parent>`, so merging that pull request closes it.
- Ticket merges (`merge-ticket` and `land-ticket`) run in the spec worktree; the pack never checks out a branch in the main checkout.
- `e2e` runs once at the end of a spec, with `bong_worktree.py run-checks <parent> --spec`; `gate-ticket` and `close-wave` skip it.
- `close-wave` runs the spec checks once and closes only the merged tickets; `--cmd` adds a command for a project whose checks are all `none`.
- `publish-plan` lints the plan first and creates nothing when the lint fails; `--no-lint` skips the lint.
- Script output is compact JSON; `--pretty` indents it.
- `ticket-view` prints a brief row by default and `--full` adds the body and comments; `ready-wave` leaves out the body by default and `--full` adds `blocked_by` and the body.
- Config: `runtime.worker_timeout_ms` (default 1800000) and `runtime.check_timeout_s` (default 1800) are new keys.
- Config: the unused `roles.*.spawn` and `roles.researcher.readonly` keys are gone from the template, and the code ignores them if they are still present.
- Check commands run without a shell: each command is split into arguments and run directly, so shell syntax such as pipes, `&&` and redirects needs `sh -c '...'`.
- The Advisor is off unless `roles.advisor.enabled` is `true`; a config with no such key has it off.
- Four skills are rewritten, `bong-plan`, `bong-review`, `bong-triage` and `bong-prototype`: shorter, with a `Use when` description, a preflight step and a must-keep rule check.

### Fixed

- State file updates are serialized with a lock on POSIX systems, so parallel updates no longer lose writes.
- A failed Herdr agent start closes the pane it created and reports whether the close worked.
- Gitea and GitLab issue listings read every page, not only the first; GitHub listing fails with an error instead of silently truncating at its fetch limit.
- Ticket and parent ids must be numbers, and timeouts (`--timeout`, `runtime.worker_timeout_ms`, `runtime.check_timeout_s`) must be whole numbers of 1 or more; a bad value is refused and named in the error.
- An open issue with a workflow state label is no longer listed for triage unless it still carries `needs-triage` or `needs-grilling`.
- A failed blocker link is reported in the `warnings` list of `publish-plan` output instead of being dropped.
- `ticket-close` posts no comment when the close command fails.

### Upgrade notes

- `BONG_VERSION` is 2. `bong-plan`, `bong-review`, `bong-triage` and `bong-prototype` run `bong_flow.py preflight --need 2` first; with older scripts they stop and say to run setup-bong-skills to upgrade.
- Projects set up earlier must copy the new `scripts/*.py` into `.bong/scripts/` before those skills run.
- Check commands in `.bong/config.json` under `checks` that use shell syntax must be wrapped in `sh -c '...'`.
- The Advisor needs `roles.advisor.enabled` set to `true`; configs without the key now have it off.
- `docs/rules.md` has no rules until it has a `## Rules` section; run `bong_flow.py rules --lint` to check it.
