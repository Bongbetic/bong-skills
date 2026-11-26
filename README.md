# Project template for coding agents

A starting set of instruction files that tells LLM coding agents (Claude Code and others) how to work in a project: which coding standards to follow, which project rules apply, where plans go, how to verify their work, and when it counts as done.

This README is for people. Agents get their instructions from `AGENTS.md`, and the rules themselves live only in the files listed below, so this page explains how to use them without restating them.

## Files

| File | Purpose | Who edits it |
|---|---|---|
| `AGENTS.md` | Entry point for agents: which file to read for which task, the default rules (setup first, plans in `docs/plans/`, `docs/principles.md` locked), precedence, subagents, and the completion gate. | Rarely; only to change routing or default rules. |
| `docs/principles.md` | General coding standards and the completion checklist, shared by every project made from this template. | Nobody in a project. Change it only in the template repository. |
| `docs/principles.md.sha256` | Checksum the CI check compares `docs/principles.md` against. | Only the template repository, through `scripts/check-principles.sh --update`. |
| `docs/rules.md` | Rules for this project, and the commands agents run to check their work. | You, with the agent, during setup and later. |
| `docs/design.md` | UI guidance: design tokens, components, accessibility target. | You, with the agent, for projects with a UI. |
| `docs/plans/` | Every plan agents create or revise, named `YYYY-MM-DD-short-topic.md`. | Agents, and you when reviewing. |
| `CLAUDE.md`, `.gemini/settings.json`, `.aider.conf.yml`, `opencode.json` | Point Claude Code, Gemini CLI, Aider, and opencode to `AGENTS.md` and the docs. | Never. |
| `scripts/check-principles.sh`, `.github/workflows/principles.yml` | CI check that fails when `docs/principles.md` was changed. | Never. |

## Start a new project

1. Copy this repository's files into the new project's root, keeping the folder layout and the hidden files (`.gemini/`, `.github/`, `.aider.conf.yml`).
2. **Brainstorm first, code second.** Open your coding agent and talk through the project before asking for any code: its goals, stack, check commands, conventions, and, if it has a UI, its design. The agent is instructed to do this on its own when `docs/rules.md` is still blank, and to propose the filled-in `docs/rules.md` and `docs/design.md` for your approval. Review them until they describe the project correctly.
3. Make sure the check commands in `docs/rules.md` are exact, for example `npm test` or `pytest`. Write `none` for a check the project does not have. A blank entry means "not filled in yet".
4. Commit the files so every agent and teammate gets the same instructions.
5. From then on, larger tasks start with a plan in `docs/plans/`. Read and approve plans there before the agent implements them.

## Supported agents

| Agent | How it finds the instructions |
|---|---|
| Claude Code | `CLAUDE.md` imports `AGENTS.md`, which imports `docs/rules.md` and `docs/principles.md`. |
| Amp | Reads `AGENTS.md` and its `@` imports. |
| Gemini CLI | `.gemini/settings.json` makes it read `AGENTS.md`. |
| Aider | `.aider.conf.yml` loads `AGENTS.md` and the two docs. |
| opencode | Reads `AGENTS.md`; `opencode.json` adds the two docs. |
| OpenAI Codex, GitHub Copilot, Cursor, Windsurf, Cline, JetBrains Junie, Zed | Read `AGENTS.md` directly and open the docs it links to. |

Notes:

- Start Claude Code from the project root. Started from a subfolder, it asks once to allow the imports; a non-interactive run (`claude -p`) cannot ask, so the agent then reads the files itself, as `CLAUDE.md` and `AGENTS.md` tell it to.
- Keep this file set as the only agent instructions. Adding `.rules`, `.cursorrules`, `.windsurfrules`, `.clinerules`, `AGENT.md`, or `.github/copilot-instructions.md` makes some agents, such as Zed, ignore `AGENTS.md`.
- The always-loaded files come to about 200 lines of context per Claude Code session. Keep `docs/rules.md` short.

## `docs/principles.md` is locked

The principles are the same in every project, so they are never changed inside a project:

- Agents refuse to edit, rename, or delete `docs/principles.md`, even when asked, and offer to put a project-specific rule in `docs/rules.md` instead. Rules there take precedence over the principles.
- The `principles` CI workflow runs `scripts/check-principles.sh` on every push and pull request and fails if the file differs from its recorded checksum. It works on GitHub Actions and on Gitea Actions. Make it a required check in branch protection to block merges.
- To change the principles for all projects, change them in the template repository, run `scripts/check-principles.sh --update`, and copy both files into existing projects.

A person with write access can still edit both the file and its checksum; the check catches accidental and agent-made changes, and review catches the rest.

## Change the other rules

- Put each rule in exactly one file: project rules in `docs/rules.md`, UI guidance in `docs/design.md`. Never copy a rule into a second file; link to it instead.
- When files disagree, the order in `AGENTS.md` under **Precedence** decides.
- Outside setup, agents do not edit these files unless you ask; they propose changes in their report instead.
