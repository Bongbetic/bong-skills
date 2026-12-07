---
name: setup-bong-skills
description: >-
  Initialize a repository for bong-skills orchestrated engineering. Locks the git
  remote and issue tracker (GitHub gh, Gitea gt, GitLab glab), configures Context7,
  Orchestrator/Worker/Researcher/Advisor models and effort levels, Herdr TUI multi-pane
  or subagent runtime, conducts the 7-domain context interview, scaffolds .bong/ and
  docs/, and hands off automatically into bong-plan.
---

# Setup `bong-skills`

Run once per repository (or when `.bong/config.json` or `docs/rules.md` is missing) before planning or coding.

## Step 1: Inspect the Environment First

Before asking the user anything, inspect the workspace so you never ask questions the repository already answers:
- Check git remote and current branch (`git remote -v`, `git branch --show-current`).
- Check existing manifests (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `.env.example`, CI files, existing `docs/`).
- Check installed tools: `gh`, `gt` (`gitea-cli`, not `tea`), `glab`, `herdr` (`echo "$HERDR_ENV"`), `npx ctx7@latest --version`.
- Locate this skill's own directory (`<skill_dir>`, containing `scripts/` and `templates/`).

## Step 2: Gather Setup & 7-Domain Context

Ask concise, focused batches of questions (stop once every domain is resolved or marked `none`):

1. **Remote & Issue Tracker Lock (Required)**
   - Target platform: `github` (`gh`), `gitea` (`gt` v2+), or `gitlab` (`glab`).
   - Exact remote URL and `owner/repo` to lock (confirm whether current `origin` is right; refuse to lock to `Bongbetic/bong-skills` or `Bongbetic/bong-temp` unless working on `bong-skills` itself).
   - Default target branch (e.g., `main`).
   - Enable Context7 (`npx ctx7@latest`) for live library doc lookups? (Default: `true`).

2. **Orchestration Runtime & Role / Model / Effort Matrix**
   - **Runtime mode:**
     - `herdr`: multi-pane Herdr TUI orchestration (requires `HERDR_ENV=1`).
     - `subagents`: host CLI native subagents.
     - `single`: single-agent sequential execution fallback.
   - **Max parallel workers** per conflict-free wave (default: `3`).
   - **Orchestrator role** (higher-end model + effort level, e.g., `claude` + `claude-opus-4-6` + `high`): owns context, planning, wave scheduling, verification, review coordination, and ticket closing.
   - **Worker role** (agent kind + model + effort level, e.g., `codex` + `gpt-5.4` + `medium`): implements one isolated ticket at a time in its worktree.
   - **Researcher role** (read-only agent kind + model + effort level, lazy spawn): gathers codebase paths and Context7 docs before specs, triage, or unfamiliar tickets.
   - **Advisor role** (enable `true`/`false`): if enabled, ask agent kind + higher-end model + effort level (e.g., `claude` + `claude-opus-4-6` + `max`), failure threshold (default `3`, triggers on failure #4), post-Advisor retry cap (default `2`), and spawn mode (`lazy` default — opens only on failure #4 — or `eager`).

3. **Exhaustive 7-Domain Project Context**
   - **Product & E2E Journeys:** Problem statement, target users, end-to-end acceptance scenarios, explicit non-goals.
   - **Tech Stack & Versions:** Languages, runtimes, frameworks, database, package manager (verify pinned library details with `npx ctx7@latest` where relevant).
   - **Architecture & Boundaries:** Module boundaries, dependency direction, external service adapters.
   - **Data & Domain Invariants:** Schemas, persistence, migrations, units, rounding, timezones, idempotency, critical edge cases.
   - **Toolchain & Env Contract:** Dev start command, seed command, required env var names (never secrets), exact check commands (`format`, `lint`, `typecheck`, `test`, `build`, `e2e` — write `none` where absent).
   - **GUI / Prototype Gate:** Does this project include GUI/UI work? If yes, record target breakpoints, accessibility standard (default `WCAG 2.2 AA`), and note that `bong-prototype` must lock `docs/design.md` before production UI tickets run. If no UI, set `docs/design.md` Status to `none`.
   - **Human-in-the-Loop (`needs-human`) Boundaries:** Operations agents must hand to the user (cloud secrets, API keys, DNS, OAuth apps, billing, production deploys).

## Step 3: Propose, Approve, and Scaffold

Present the proposed configuration and summary of `docs/rules.md`, `docs/design.md`, and initial `docs/context.md`. On explicit user approval:

1. Create directories `.bong/scripts/`, `docs/plans/`, `.claude/`.
2. Copy all `*.py` files from `<skill_dir>/scripts/` into `.bong/scripts/` (`chmod +x .bong/scripts/*.py`).
3. Write `.bong/config.json` from `<skill_dir>/templates/config.example.json` populated with the user's locked values.
4. Write `AGENTS.md`, `docs/principles.md`, `docs/rules.md`, `docs/design.md`, and `docs/context.md` from `<skill_dir>/templates/` (if project is `bong-skills` itself, adapt rather than overwriting repo docs).
5. Ensure `CLAUDE.md` is a symlink to `AGENTS.md` (`ln -sfn AGENTS.md CLAUDE.md`), `.claude/settings.json` sets `"plansDirectory": "docs/plans"`, and `.gitignore` ignores `.bong/state.json`, `.bong/handoffs/`, `.bong/worktrees/`, `.bong/prototypes/`, `__pycache__/`, `*.pyc`.
6. If `origin` remote is unset or needs updating to the approved remote, confirm before running `git remote`.

## Step 4: Verify Setup & Hand Off to Planning

1. Run pre-flight checks:
   ```bash
   python3 .bong/scripts/bong_tracker.py verify
   python3 .bong/scripts/bong_tracker.py ensure-labels
   ```
   If `runtime.mode == "herdr"`, also run:
   ```bash
   python3 .bong/scripts/bong_herdr.py check
   ```
   If any auth or Herdr check fails, give the exact fix command (e.g., `gh auth login`, `gt auth login`, `glab auth login`, or launch inside Herdr) and pause until verified.
2. Once verified, automatically ask the user:
   > "Setup and project context are locked and verified. Would you like me to create the project plan and spec now (`bong-plan`)?"
3. On approval, immediately execute `bong-plan` using the newly gathered context.
