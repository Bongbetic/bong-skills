# `bong-skills`

Orchestrator-driven engineering skill pack for coding agents, built for `skills.sh`, multi-model/effort routing, Herdr TUI multi-pane coordination, Context7 grounding, prototype-first GUI workflows, and conflict-free parallel execution.

## Install (`skills.sh`)

### Interactive (Humans)

```bash
npx skills@latest add Bongbetic/bong-skills
```

### Non-Interactive (Coding Agents & CI)

Avoid bare `npx skills@latest add` in automated shells — it prompts for scope, skills, and target agents. Use non-interactive flags instead:

```bash
# 1. Inspect available skills without installing
npx -y skills@latest add Bongbetic/bong-skills -l

# 2a. Install globally for all detected agents (recommended once per workstation)
npx -y skills@latest add Bongbetic/bong-skills -g --all

# 2b. Install globally for specific agent(s) (e.g., claude-code, codex, antigravity-cli, cursor, opencode, gemini-cli, amp)
npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -a claude-code codex antigravity-cli -y

# 2c. Install project-local into the current repository only
npx -y skills@latest add Bongbetic/bong-skills -s '*' -a claude-code -y
```

> **Scope rule:** Install globally (`-g`) OR project-local for an agent, not both, so skills are not registered twice.

### Verify Installation

```bash
npx -y skills@latest list -g --json   # omit -g to check project-local installs
```

Confirm the bundled scripts and templates are present alongside `setup-bong-skills/SKILL.md` (for example under `~/.agents/skills/setup-bong-skills/` for global installs):

```bash
ls -la ~/.agents/skills/setup-bong-skills/scripts/bong_tracker.py ~/.agents/skills/setup-bong-skills/templates/config.example.json
```

### Manual Install (No Node / No `npx`)

```bash
git clone https://github.com/Bongbetic/bong-skills.git /tmp/bong-skills
mkdir -p ~/.agents/skills ~/.claude/skills
cp -R /tmp/bong-skills/skills/* ~/.agents/skills/
ln -sfn ~/.agents/skills/* ~/.claude/skills/
```

### Update & Uninstall

```bash
# Update installed skills
npx -y skills@latest update -g -y

# Uninstall bong-skills globally
npx -y skills@latest remove setup-bong-skills bong-plan bong-prototype bong-triage bong-orchestrate bong-review -g -y
```

### Post-Install Note for Coding Agents

`skills add` only registers the 6 skill files (`SKILL.md`, scripts, and templates) in your agent environment — it does **not** initialize a repository. Before planning or coding in any project, invoke `setup-bong-skills` (and ensure `gh`, `gt`, or `glab` is authenticated) to lock the remote, configure models/Herdr, scaffold `.bong/` + `docs/`, and hand off to `bong-plan`.

## Why `bong-skills`

- **Single Orchestrator pipeline:** One connected lifecycle (`setup-bong-skills` -> `bong-plan` -> `bong-prototype` / `bong-triage` -> `bong-orchestrate` -> `bong-review`) instead of 20+ disconnected manual commands.
- **Tiered models, effort levels & lazy Advisor:** High-end **Orchestrator** owns context and verification; fast **Worker** executes isolated tickets; read-only **Researcher** maps code and Context7 docs; optional higher-end **Advisor** spawns lazily only after **>3 consecutive failures** (failure #4) to diagnose deadlocks with a hard 2-retry post-Advisor cap.
- **Herdr TUI multi-pane or native subagents:** Run mixed agent CLIs (`claude`, `codex`, `opencode`, `agy`, `gemini`, etc.) side by side in Herdr sibling panes (`HERDR_ENV=1`) or fall back cleanly to host subagents / single-agent mode.
- **Conflict-free parallel execution:** Every ticket declares `Touches:` path/glob ownership and `Blocked by:` edges. Running `bong-orchestrate` on a parent ticket schedules maximal non-overlapping waves (`ready-wave`), runs each worker in an isolated git worktree (`.bong/worktrees/ticket-<id>`), audits diff boundaries (`verify-touches`), runs independent `bong-review`, merges cleanly into `bong/spec-<parent>`, and syncs `docs/context.md`.
- **First-class GitHub, Gitea (`gt`), and GitLab (`glab`):** Supports `gh`, Gitea's `gt` CLI v2+ (replacing deprecated `tea`), and `glab`, hard-locked to your verified `origin` remote.
- **Prototype-first UI gate:** GUI work pauses behind `bong-prototype` until interactive prototype(s) are user-approved and locked into `docs/design.md`.
- **Anti-drift living context:** Capped ~100-line `docs/context.md` keeps active spec/ticket focus, architecture snapshot, dated ADRs, and known gotchas synced on every wave.

## Skills Included

| Skill | Role |
|---|---|
| `setup-bong-skills` | Locks remote/tracker, configures Context7, Herdr/subagent mode, Orchestrator/Worker/Researcher/Advisor models & effort, gathers 7-domain context, scaffolds `.bong/` + `docs/`, and hands off to `bong-plan`. |
| `bong-plan` | Runs read-only Research + Context7 (`npx ctx7@latest`), grills unresolved branches, writes `docs/plans/YYYY-MM-DD-topic.md`, gets approval on ticket count/waves, and publishes parent + child tickets. |
| `bong-prototype` | Builds interactive GUI prototype(s) for visual approval, locks tokens/components/states/accessibility in `docs/design.md`, and unblocks UI tickets. |
| `bong-triage` | Researches untriaged/`needs-grilling` issues, grills ambiguities, and enforces `ready-for-agent`, `needs-human`, or `needs-grilling` labels. |
| `bong-orchestrate` | Executes a parent spec ticket end-to-end via conflict-free parallel waves, worktrees, TDD, `bong-review`, >3-failure Advisor escalation, and `docs/context.md` sync. |
| `bong-review` | Independent multi-lens review against Spec/ACs/`Touches:`, Pragmatic & Karpathy engineering craft, Context7 APIs, and `docs/design.md`. |

## Quick Start in Any Project

1. Install the skills (or use this repository as your starting workspace).
2. Run `/setup-bong-skills` in your coding agent and answer the setup + 7-domain interview.
3. Approve the scaffolded `.bong/config.json`, `AGENTS.md`, and `docs/*.md`, then confirm the automatic handoff to `/bong-plan`.
4. Approve the ticket breakdown and publish to your locked tracker (`gh`, `gt`, or `glab`).
5. Run `/bong-orchestrate` on the parent spec issue `#N`.

## Prerequisites

- **Python 3.10+** (stdlib only; zero external pip packages required for `.bong/scripts/*.py`)
- **Tracker CLI (authenticated):** `gh` (GitHub), `gt` v2+ (`gitea-cli` for Gitea), or `glab` (GitLab)
- **Context7 (optional, enabled by default):** Node.js with `npx ctx7@latest`
- **Herdr (optional, for `herdr` runtime mode):** Run your Orchestrator agent inside a Herdr TUI pane (`HERDR_ENV=1`)

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```
