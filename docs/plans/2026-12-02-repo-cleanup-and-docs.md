# Repo cleanup and documentation improvements

Status: awaiting approval; nothing below is implemented yet.

## Goal

Make the template smaller and more uniform, and raise how reliably agents follow it and how maintainable their code is.

## A. Cleanup

1. Delete `opencode.json`. opencode still reads `AGENTS.md` and follows its **Required reading** table, like Codex and Cursor.
2. Delete `scripts/check-principles.sh` and the `scripts/` folder. Replace it in `.github/workflows/principles.yml` with `sha256sum -c docs/principles.md.sha256`; the checksum file is already in that format. The update command becomes `sha256sum docs/principles.md > docs/principles.md.sha256`.
3. Decision needed: delete `.gemini/settings.json` and `.aider.conf.yml` too (Gemini CLI and Aider then stop loading the instructions automatically), or keep them.
4. Keep `CLAUDE.md`, `.claude/settings.json`, `.gitattributes` (minus the script line), `.github/workflows/principles.yml`.
5. Update every reference to the removed files: `AGENTS.md` default rule 3, `README.md` (Files table, Supported agents, notes, lock section), `.gitattributes`.

## B. `AGENTS.md`

1. Add a short numbered **Task workflow** at the top (read, check setup, check plans, work, verify, report), linking to the sections that define each step.
2. Rewrite the three default rules from single paragraphs into trigger / action / exceptions bullets, without changing their meaning.

## C. `docs/rules.md` template

1. Add sections with template comments, matching the topics default rule 1 already asks about: Project overview (goal, stack), Layout (where code, tests, and config live), Conventions (naming, commits, branches), Domain rules, Check commands, Other rules.
2. Keep "every check command blank" as the setup-missing test.

## D. `docs/principles.md` (template repository only; refresh the checksum afterwards)

1. Completion checklist: require evidence on each `met` line (for sections 5 and 6, the commands run and their results) instead of a bare attestation.
2. Add "Understand before changing": read the code being changed, its callers, and its tests before editing. Today this is required only for bug fixes and new helpers.
3. Add to section 6: tests are maintained code (name states the behaviour, one behaviour per test, expected values not computed by the code under test).
4. Add to section 7: one logical change per commit, with a message that states the reason.
5. Tighten wording where a bullet repeats another; no rule removed.

## E. `README.md`

1. Recommend GitHub's "Use this template" over copying files, so `origin` never points at the template.
2. Reflect A to D.

## Verification

- `sha256sum -c docs/principles.md.sha256` passes locally and the `principles` workflow passes on the pull request.
- `grep` finds no remaining reference to `opencode.json`, `scripts/`, or `check-principles`.
- Every relative link in the Markdown files resolves.

## Impact on existing projects

Projects already made from the template keep working. To pick up the changes they copy `AGENTS.md`, `docs/principles.md`, `docs/principles.md.sha256`, and `principles.yml`, and delete their `scripts/check-principles.sh`.
