# `bong-skills`

`bong-skills` is six agent skills and the Python scripts they run. An Orchestrator agent turns a feature into a parent spec issue with child tickets. Each ticket runs in its own git worktree, passes checks and a fresh-context review, and merges into one spec branch. It works with GitHub (`gh`), Gitea (`gt`) and GitLab (`glab`).

## Installing the dependencies

The scripts use only the Python standard library, so there is nothing to `pip install`. The pack never installs a tool for you.

- **Always needed**
  - Python 3.10 or later (https://www.python.org, or your system's package manager). Check: `python3 --version`.
  - git (https://git-scm.com). Check: `git --version`.
- **One tracker CLI**, the one for where the repository is hosted, signed in:
  - GitHub: `gh` (https://cli.github.com; recent `gh` with native `--parent` and `--blocked-by` flags, tested on `gh` 2.106). Install: `brew install gh` (Homebrew, macOS or Linux); `winget install --id GitHub.cli --source winget` (Windows); for apt and dnf follow https://github.com/cli/cli/blob/trunk/docs/install_linux.md. Sign in: `gh auth login`. Check: `gh auth status`.
  - Gitea: `gt` version 2 or later (https://gitea.com/gitea/cli; its README says it needs Gitea 28 or newer). Install: `brew install gitea-cli`, or `curl -fsSL https://gitea.com/gitea/cli/raw/branch/main/scripts/install.sh | sh` (Linux, macOS), or `sudo pacman -S gitea-cli` (Arch). Sign in: `gt auth login --host https://your-instance --oauth`, or `gt auth login --host https://your-instance --with-token < token-file`. Check: `gt auth status`.
  - GitLab: `glab` (https://gitlab.com/gitlab-org/cli). Install: `brew install glab`; the other ways are on that page. Sign in as that page describes. Check: `glab auth status`. The GitLab paths are covered by tests with a fake CLI only; they have not been run against a real `glab`.
- **Optional**
  - Context7 (on by default in the config template): Node.js 22.13 or newer (https://nodejs.org, or `brew install node`), because `context7.cmd` defaults to `npx ctx7@latest`. Check: `npx --version`. Without Node.js, answer no to Context7 at setup; if it stays on, `preflight` warns and agents read the installed sources instead.
  - Herdr, only for `runtime.mode` `herdr` (https://herdr.dev). Install: `curl -fsSL https://herdr.dev/install.sh | sh` (Linux, macOS), or `brew install herdr`, or on Windows `powershell -ExecutionPolicy Bypass -c "irm https://herdr.dev/install.ps1 | iex"`. Start it with `herdr` and run your agent inside a pane; panes have `HERDR_ENV=1`. Without Herdr the pack runs in `subagents` or `single` mode.

In a project that is set up, `python3 .bong/scripts/bong_flow.py preflight --need 2` checks the tools: its `tools` row names a missing Python 3.10 or later, git, tracker CLI or (in `herdr` mode) Herdr, with its home page; the `auth` row checks the sign-in; a missing Context7 command is a warning. It does not check tool versions other than Python's.

> **Platform note:** `setup-bong-skills` (`ln -sfn`, `chmod +x`), shell-wrapped checks (`sh -c '...'`), and `fcntl` locking on `.bong/state.lock` target POSIX shells (Linux, macOS, WSL). On native Windows without `fcntl`, state updates run unlocked and symlink/permission steps require manual equivalents.

## Install (`skills.sh`)

### Interactive (Humans)

```bash
npx skills@latest add Bongbetic/bong-skills
```

### Non-Interactive (Coding Agents & CI)

Avoid bare `npx skills@latest add` in automated shells, because it prompts for scope, skills, and target agents. Use non-interactive flags instead:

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
ls -la ~/.agents/skills/setup-bong-skills/templates/config.example.json
ls -la ~/.agents/skills/setup-bong-skills/scripts/bong_tracker.py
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

`skills add` only registers the six skills. It does **not** initialize a repository. Before planning or coding in a project, run `setup-bong-skills` there, with `gh`, `gt` or `glab` authenticated. The config template names no model, and the Advisor is opt-in: setup asks for each role's model and whether to use an Advisor, and an empty model means the agent's own default.

## Skills

| Skill | Purpose |
|---|---|
| `setup-bong-skills` | Set up a repository (`.bong/`, `docs/`) or upgrade it. |
| `bong-plan` | Write a spec and publish it as a parent issue with child tickets. |
| `bong-prototype` | Approve a UI prototype before production UI tickets run. |
| `bong-triage` | Sort untriaged issues into `ready-for-agent`, `needs-human` or `needs-grilling`. |
| `bong-orchestrate` | Run a published spec to the end. |
| `bong-review` | Review one ticket branch in a fresh context. |

## Project rules

Rules are the `## Rules` section of `docs/rules.md`, one per line:

```
- R7 [must] No new runtime dependency without a ticket that names it | applies: src/** | check: <command>
```

`applies` and `check` are optional; without `applies` a rule covers every ticket. Limits: 30 rules, 160 characters each. `bong_flow.py rules --lint` reports errors.

- **Deliver:** `start-ticket` returns each applying `must` rule; the Orchestrator pastes it into every worker brief.
- **Verify:** `gate-ticket` runs each applying `must` rule's `check`, recorded as `rule:R7`; a `check` on a `should` rule is only a warning. `close-wave` also runs applying bound `must` rule checks on the merged spec branch. The reviewer marks each applying `must` rule `ok` or `fail` on the `Rules:` line. `land-ticket` and `ticket-close --verified` refuse a `fail` or a missing rule.
- **Change:** only the user changes rules. A ticket may not edit the protected files (rules, principles, `AGENTS.md`, `CLAUDE.md`, `.bong/config.json`, `.bong/scripts/`, `.bong/refs/`) unless its Touches names the exact file. A ticket that cannot be done without breaking a rule goes to `needs-grilling`.

## Scripts

Setup copies five scripts into `.bong/scripts/`. Commands print compact JSON; put `--pretty` before the subcommand to indent it. `--help` on each script lists its subcommands.

- `bong_flow.py`: composite commands: `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`, `release-ticket`, `rules`.
- `bong_tracker.py`: issue tracker commands (`ready-wave`, `ticket-state`, `ticket-edit`, `finish-spec`).
- `bong_herdr.py`: Herdr panes, failures and the Advisor.
- `bong_worktree.py`: git worktrees and checks (`run-checks`, `cleanup-spec`).
- `bong_common.py`: a library the other four import. It is not a command.

## Execution loop

`bong-orchestrate` runs one parent spec, `#N`:

1. `bong_flow.py preflight --need 2`, then `bong_flow.py resume --parent N` for one suggested action per child.
2. `bong_tracker.py ready-wave --parent N`: the next wave of unblocked tickets with disjoint Touches.
3. `bong_flow.py start-ticket N T`: creates the spec branch and the ticket worktree, sets `in-progress`, returns the worker brief and the handoff path.
4. A worker implements the ticket in its worktree and commits.
5. `bong_flow.py gate-ticket N T`: checks Touches, a clean commit, the checks and the rules; sets `in-review`.
6. `bong-review` runs in a fresh context (in `single` mode, the Orchestrator pauses for a fresh-session or manual review) and writes the review file.
7. `bong_flow.py land-ticket N T`: merges the reviewed commit into `bong/spec-N`.
8. `bong_flow.py close-wave N T ...`: runs the spec checks and closes the merged tickets. The Orchestrator then syncs `docs/context.md` and returns to step 2.
9. When all children close, `bong_worktree.py run-checks N --spec` runs every check, `e2e` included. After the user agrees, `bong_tracker.py finish-spec N` pushes the spec branch and opens the pull request.

## Evidence

A ticket closes only when both files pass for the current head of `bong/ticket-T`:

- `.bong/handoffs/ticket-T-checks.json`, written by `gate-ticket` on a clean worktree. A direct `run-checks` file does not count.
- `.bong/handoffs/ticket-T-review.md`, whose first line is `Verdict: PASS`.

A new commit makes both stale. Prototype and needs-human tickets close with `--no-evidence "<reason>"` instead. `ticket-close --verified` refuses a ticket whose branch `land-ticket` has not merged into its spec branch. A rule binds the tickets gated after it was added: `land-ticket` needs evidence for every applying `must` rule, and closing a landed ticket needs it only for the rules in force at its gate.

## Labels

| Label | Set by |
|---|---|
| `ready-for-agent` | `bong-triage`, `bong-plan`, `release-ticket --to ready-for-agent` |
| `in-progress` | `start-ticket`; a BLOCKED review |
| `in-review` | `gate-ticket` on pass |
| `blocked` | `release-ticket --to blocked` at the failure cap |
| `needs-human` | `bong-triage`, `bong-plan`: a person must act |
| `needs-grilling` | `bong-triage` for an open decision; the Orchestrator on a rule conflict |

`ticket-state` sets the one state label and removes the others; a closed ticket has none. `prototype` marks the UI gate ticket, `advisor-consulted` an answered consultation, and `needs-triage` (set by people) is cleared by `ticket-state`.

Standard labels: `spec`, `ticket`, `prototype`, `needs-triage`, `needs-grilling`, `needs-human`, `ready-for-agent`, `in-progress`, `in-review`, `blocked`, `advisor-consulted`, `awaiting-merge`

`finish-spec` labels the parent `awaiting-merge`. The pack never closes the parent or merges the pull request. The pull request body says `Closes #N`, so merging it closes the parent.

## Human approval gates

The pack stops for the user at setup (before anything is written; the git remote never changes without asking), before a plan creates issues, before production UI runs (prototype approval), at `needs-human` steps (a person performs them), at the Advisor cap (Retry, Release or Abandon), and before `finish-spec`. A person merges the pull request.

## Failures, the Advisor and blocked tickets

Each failure is recorded with `bong_herdr.py record-failure`. The Advisor is consulted only when `roles.advisor.enabled` is `true`: once per ticket, after more than `trigger_after_failures` failures (default 3). The worker then gets `max_post_advisor_retries` more attempts (default 2). In `herdr` mode, two unanswered consultations escalate to a human. With the Advisor off, every failure past `trigger_after_failures` escalates to a human in every runtime mode.

At the cap the ticket is released to `blocked`. It keeps its worktree and Touches lock, so overlapping tickets wait for the user to choose Retry, Release or Abandon.

Without Herdr (`HERDR_ENV` not `1`), the pack runs with host subagents (`runtime.mode` `subagents`) or one agent (`single`).

Skills ask through the host's question tool and mirror their steps in its task list when it has one (names in `.bong/refs/host-tools.md`). Otherwise they ask in chat and keep `.bong/handoffs/tasks.md`. Only the Orchestrator asks.

## Development & Tests

```bash
python3 -m unittest discover -s tests
python3 tests/check_skill.py --all
python3 skills/setup-bong-skills/scripts/bong_flow.py --help
python3 skills/setup-bong-skills/scripts/bong_tracker.py --help
python3 skills/setup-bong-skills/scripts/bong_herdr.py --help
python3 skills/setup-bong-skills/scripts/bong_worktree.py --help
```

`tests/check_skill.py` checks each `SKILL.md`; `tests/test_packaging.py` checks the documents against the scripts. CI (`.github/workflows/test.yml`) runs these checks on Python 3.10 and the newest Python 3. Trigger prompts: `tests/evals/triggers.md`.

## License

bong-skills is free software under the GNU General Public License, version 3 or (at your option) any later version (SPDX `GPL-3.0-or-later`); see `LICENSE`.
