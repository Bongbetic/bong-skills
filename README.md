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
| `CLAUDE.md`, `.claude/settings.json`, `.gemini/settings.json`, `.aider.conf.yml`, `opencode.json` | Point Claude Code, Gemini CLI, Aider, and opencode to `AGENTS.md` and the docs; `.claude/settings.json` also stores Claude Code's plan-mode plans in `docs/plans/`. | Only to merge in your project's own settings for these tools. |
| `scripts/check-principles.sh`, `.github/workflows/principles.yml`, `.gitattributes` | CI check that fails when `docs/principles.md` was changed; `.gitattributes` keeps line endings identical on every platform so the checksum matches. | Never. |

## Start a new project

1. Copy this repository's files into the new project's root, keeping the folder layout and the hidden files (`.claude/`, `.gemini/`, `.github/`, `.aider.conf.yml`, `.gitattributes`). Leave out any files in `docs/plans/` other than `.gitkeep`. If the project already has one of these configuration files, merge the entries instead of overwriting it. If you clone this repository instead of copying it, run `git remote remove origin` before you open an agent: agents treat a checkout whose `origin` is `Bongbetic/bong-temp` as the template repository (default rule 3 in `AGENTS.md`).
2. **Brainstorm first, code second.** Open your coding agent and talk through the project before asking for any code: its goals, stack, check commands, conventions, the domain rules the code must preserve (such as money rounding, units, and time zones), and, if it has a UI, its design. Until that setup is done, the agent starts this conversation itself and proposes the filled-in `docs/rules.md` and `docs/design.md` for your approval (default rule 1 in `AGENTS.md`). Review them until they describe the project correctly.
3. Make sure the check commands in `docs/rules.md` are exact, for example `npm test` or `pytest`. Write `none` for a check the project does not have. A blank entry means "not filled in yet".
4. Commit the files so every agent and teammate gets the same instructions.
5. From then on, agents keep their plans in `docs/plans/` (default rule 2 in `AGENTS.md`); `.claude/settings.json` also sends Claude Code's plan-mode files there. Review them there, and tell the agent to wait for your approval when you want to check a plan before it is implemented.

## Supported agents

| Agent | How it finds the instructions |
|---|---|
| Claude Code | `CLAUDE.md` imports `AGENTS.md`, which imports `docs/rules.md` and `docs/principles.md`. |
| Amp | Reads `AGENTS.md` and its `@` imports. |
| Gemini CLI | `.gemini/settings.json` makes it read `AGENTS.md` and its `@` imports, in a folder you have trusted. |
| Aider | `.aider.conf.yml` loads `AGENTS.md` and the three docs. |
| opencode | Reads `AGENTS.md`; `opencode.json` adds the two docs. |
| OpenAI Codex, GitHub Copilot, Cursor, Windsurf, Cline, JetBrains Junie, Zed | Read `AGENTS.md` directly and open the docs it links to. |

Notes:

- Start Claude Code, Gemini CLI, and Aider from the project root. Claude Code started from a subfolder asks once to allow the imports; a non-interactive run (`claude -p`) cannot ask, so the agent then reads the files itself, as `CLAUDE.md` and `AGENTS.md` tell it to. Gemini CLI reads `.gemini/settings.json` only from the folder it starts in, and Aider resolves the `read:` paths in `.aider.conf.yml` from the folder it starts in, so from a subfolder neither loads the instructions.
- Gemini CLI ignores `.gemini/settings.json` in a folder you have not trusted; trust the project folder when it asks.
- Keep this file set as the only agent instructions. Adding `.rules`, `.cursorrules`, `.windsurfrules`, `.clinerules`, `AGENT.md`, or `.github/copilot-instructions.md` makes some agents, such as Zed, ignore `AGENTS.md`.
- The always-loaded files come to about 200 lines of context per Claude Code session. Keep `docs/rules.md` short.

## `docs/principles.md` is locked

The principles are the same in every project, so they are never changed inside a project:

- Agents refuse to change `docs/principles.md` or its check files, even when asked, and offer to put a project-specific rule in `docs/rules.md` instead (default rule 3 in `AGENTS.md`).
- The `principles` CI workflow runs `scripts/check-principles.sh` on every push and pull request and fails if the file differs from its recorded checksum. It runs on GitHub Actions, and on Gitea Actions when Actions is enabled and a runner has the `ubuntu-latest` label (the act_runner default). Gitea reads `.github/workflows/` only while the repository has no `.gitea/workflows/` folder; if you add one, copy `principles.yml` into it. Make the check required in branch protection to block merges.
- To change the principles for all projects, change them in the template repository, run `scripts/check-principles.sh --update`, and copy both files into existing projects.

A person with write access can still edit both the file and its checksum; the check catches accidental and agent-made changes, and review catches the rest.

## Change the other rules

- Put each rule in exactly one file: project rules in `docs/rules.md`, UI guidance in `docs/design.md`. Never copy a rule into a second file; link to it instead.
- When files disagree, the order in `AGENTS.md` under **Precedence** decides.
- Which files agents may edit on their own is set under **Maintenance** in `AGENTS.md`.
