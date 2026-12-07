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

## When to Trigger Each Skill

| Skill | Triggered by | When to trigger | What it does |
|---|---|---|---|
| `setup-bong-skills` | User (or `AGENTS.md` setup gate) | First run in a repo, or when `.bong/config.json` / `docs/rules.md` is missing | Locks remote/tracker, configures Context7, Herdr/subagent runtime, and role models/effort; runs 7-domain interview; scaffolds `.bong/` + `docs/`; hands off to `bong-plan`. |
| `bong-plan` | User or auto-handoff from `setup-bong-skills` | New project, epic, multi-file feature, or multi-module refactor | Runs read-only Research + Context7, grills ambiguities, writes `docs/plans/YYYY-MM-DD-topic.md` with `Touches:` + ACs, inserts `prototype` gate if GUI, publishes parent + child tickets. |
| `bong-prototype` | User or `bong-orchestrate` | Project adds/changes GUI screens or `prototype` gate ticket is open | Builds interactive HTML/route prototype(s), iterates until approved, locks tokens/components/states/accessibility in `docs/design.md`, and closes the gate ticket. |
| `bong-triage` | User or `bong-orchestrate` | Backlog has untriaged issues or `needs-grilling` tickets | Grounds issues in code + Context7, grills open decisions, writes `Touches:` + ACs, and transitions issues to `ready-for-agent`, `needs-human`, or `needs-grilling`. |
| `bong-orchestrate` | User | Executing a published Parent Spec issue `#N` end-to-end | Schedules conflict-free parallel waves, creates isolated worktrees, dispatches Herdr/subagent Workers, runs checks + `bong-review`, escalates >3 failures to Advisor, merges, syncs `docs/context.md`, closes verified tickets. |
| `bong-review` | `bong-orchestrate` (auto before every merge) or User | Before merging a ticket, branch, or PR | Independent fresh-context review across Spec/ACs/`Touches:`, Pragmatic & Karpathy craft, Context7 APIs, and `docs/design.md`. Outputs `PASS` or `BLOCKED`. |

### 3-Tier Scale Gate (`AGENTS.md`)

- **Trivial (single file, obvious small fix):** Direct surgical edit, run relevant checks, report. Skip `bong-plan` and `bong-orchestrate`.
- **Focused (small feature or bug, 1-2 slices):** Ensure one `ready-for-agent` ticket with ACs and tests, implement, run `bong-review`, close `--verified`.
- **Epic / New Project / Multi-file Refactor:** Full pipeline: `setup-bong-skills` (if unset) -> `bong-plan` -> `bong-prototype` (if UI) -> `bong-orchestrate`.

## How Automation Works

### Human Approval Gates (Never Bypassed)

1. **Setup & Context:** Approve locked remote/tracker, role model/effort matrix, `docs/rules.md`, and `docs/context.md`.
2. **Plan & Ticket Breakdown:** Approve total ticket count, `Touches:` wave layout, and Acceptance Criteria before publishing issues.
3. **GUI Prototype Lock (`bong-prototype`):** Approve interactive prototype(s) before any production UI ticket runs.
4. **Human-in-the-Loop (`needs-human`):** Execute external actions agents cannot touch (API keys, secrets, DNS, billing, OAuth, prod cutovers) and close the ticket.
5. **Post-Advisor Failure Cap:** If a ticket fails >3 times, consults the Advisor, and still fails after `max_post_advisor_retries` (default `2`), execution pauses for human decision.
6. **Final Merge / PR:** Orchestrator leaves a verified integration branch `bong/spec-<parent>` ready for your review and merge.

### Automated Execution Loop (`/bong-orchestrate`)

Once you approve the plan and trigger `/bong-orchestrate` on Parent `#N`, the Orchestrator drives everything deterministically via `.bong/scripts/*.py`:

1. **Lock & Branch:** Runs `bong_tracker.py verify` (checks `origin` lock + tracker auth), `bong_herdr.py check` (if Herdr mode), and `bong_worktree.py prepare-spec <N>` (`bong/spec-<N>`).
2. **Conflict-Free Scheduling:** Calls `bong_tracker.py ready-wave --parent <N>`, picking only open `ready-for-agent` tickets whose `Blocked by:` issues are closed and whose `Touches:` paths/globs and shared manifests (`package.json`, `pyproject.toml`, `migrations/`, etc.) do not overlap active or sibling wave tickets. Surfaces any `needs-human` or `needs-grilling` items while running unblocked branches.
3. **Isolation & Grounding:** Creates `.bong/worktrees/ticket-<T>` per wave ticket (`bong_worktree.py create-ticket`), gathers a Researcher + Context7 Context Pack when unfamiliar APIs/modules appear, and marks tickets `in-progress`.
4. **Parallel Workers:** Dispatches Workers concurrently — either in live Herdr panes (`bong_herdr.py spawn worker --name worker-<k>` + `ask` with `blocked` UI protection) or via parallel subagents in their isolated worktrees (with sequential fallback in `single` mode).
5. **Automated Quality Gate & Lazy Advisor Escalation:**
   - Enforces file allowlist via `bong_worktree.py verify-touches`.
   - Runs ticket verification + independent `bong-review` in fresh context.
   - Any failure calls `bong_herdr.py record-failure`: failures 1-3 retry directly with error context; **failure #4 (>3)** triggers `bong_herdr.py escalate`, lazily spawning the higher-end **Advisor** to write a root-cause fix plan (`.bong/handoffs/ticket-<T>-advisor.md`), capped at 2 post-Advisor retries.
6. **Merge, Full Checks, Context Sync & Close:** Approved branches merge into `bong/spec-<N>` (`bong_worktree.py merge-ticket`), full project checks run on the merged wave, `docs/context.md` updates with architecture changes and ADRs, verified tickets close (`bong_tracker.py ticket-close --verified`), worktrees clean up, and the loop advances to the next wave until Parent `#N` closes after E2E verification.

## Ticket Labels & Script Backbone

- **Standard Labels (auto-created by `ensure-labels`):** `spec`, `ticket`, `prototype`, `needs-triage`, `needs-grilling`, `needs-human`, `ready-for-agent`, `in-progress`, `in-review`, `blocked`, `advisor-consulted`.
- **`.bong/scripts/bong_tracker.py`:** Unified CLI over `gh` (GitHub), `gt` v2+ (Gitea), and `glab` (GitLab) — remote-lock verification, crash-safe idempotent `publish-plan`, `ready-wave` conflict scheduler, triage queue, and `--verified` close guard.
- **`.bong/scripts/bong_herdr.py`:** Herdr TUI pane lifecycle (`HERDR_ENV=1`), per-agent model/effort CLI adapters, `blocked` UI guard, and persistent failure/Advisor state in `.bong/state.json`.
- **`.bong/scripts/bong_worktree.py`:** Git worktree isolation, `verify-touches` scope enforcement, dirty-main-safe spec integration merges, and merge-checked branch cleanup.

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
