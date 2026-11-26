# Project template for coding agents

A starting set of instruction files that tells LLM coding agents (Claude Code and others) how to work in a project: which coding standards to follow, which project rules apply, how to verify their work, and when it counts as done.

This README is for people. Agents get their instructions from `AGENTS.md`, and the rules themselves live only in the files listed below, so this page explains how to use them without restating them.

## Files

| File | Purpose | Who edits it |
|---|---|---|
| `AGENTS.md` | Entry point for agents: which file to read for which task, precedence between files, plans, subagents, and the completion gate. | Rarely; only to change routing. |
| `CLAUDE.md` | One line, `@AGENTS.md`, so Claude Code loads `AGENTS.md`. | Never. |
| `docs/principles.md` | General coding standards and the completion checklist. Shared by every project made from this template. | Only to change the standards for all projects. |
| `docs/rules.md` | Rules for this project, and the commands agents run to check their work. | You, per project. |
| `docs/design.md` | UI guidance: design tokens, components, accessibility target. | You, per project with a UI. |
| `docs/plans/` | Plans agents write for larger or multi-session tasks, named `YYYY-MM-DD-short-topic.md`. | Agents, and you when reviewing. |

## Start a new project

1. Copy this repository's files into the new project's root, keeping the folder layout.
2. Fill in the check commands in `docs/rules.md`, for example `npm test` or `pytest`. Write `none` for a check the project does not have. A blank entry means "not filled in yet": agents then look for the command in the CI configuration or manifest scripts, and skip it if there is none.
3. Add any project-specific rules under **Rules** in `docs/rules.md`.
4. If the project has a UI, fill in `docs/design.md`. Otherwise leave it as is.
5. Commit the files so every agent and teammate gets the same instructions.

## How agents load the files

- **Claude Code** reads `CLAUDE.md`, which imports `AGENTS.md`, which in turn imports `docs/rules.md` and `docs/principles.md`. These load into every session automatically. `docs/design.md` is read only for UI tasks.
- **Agents that read `AGENTS.md` directly** follow its reading table and open the linked files themselves.
- **Agents with their own instruction file** need a one-line pointer to `AGENTS.md` in that file. For agents without project instructions, give them `AGENTS.md` at the start of the session.

The always-loaded files come to about 190 lines of context per Claude Code session. Keep `docs/rules.md` short to stay within that budget.

## Change the rules

- Put each rule in exactly one file: general standards in `docs/principles.md`, project rules in `docs/rules.md`, UI guidance in `docs/design.md`. Never copy a rule into a second file; link to it instead.
- When files disagree, the order in `AGENTS.md` under **Precedence** decides.
- Agents are told not to edit these files unless you ask, and to propose changes in their report instead. Review such proposals and apply them yourself, or ask the agent to.
