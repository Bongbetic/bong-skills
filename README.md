<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/wordmark-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/wordmark-light.png" />
    <img alt="Bongbetic" src="assets/wordmark-light.png" width="300" />
  </picture>
  <h1><code>bong-skills</code></h1>
  <p>Software engineering skills for coding agents.</p>
</div>

**[Bong Skills v10.1.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.1.0)** · [Changelog](CHANGELOG.md)

Bong Skills is a pack of six skills for coding agents. You agree on a plan, and the agent builds it ticket by ticket: a fresh worker writes a failing test, then the code, a fresh reviewer checks the exact commit, and the finished work arrives as a branch or a draft pull request for you to merge.

## Install

```bash
npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y
```

This uses the [skills](https://skills.sh) installer to add all six skills (`-s '*'`) to your user folder (`-g`) without asking (`-y`). Without `-a`, it installs for the coding agent you run it in, or else for the agents it detects. Nothing is installed into your projects. The skills need Python 3.10 or newer and Git. To check a project, ask your agent to set up Bong Skills there.

## How it works

1. **Plan.** Ask for a feature, a bug fix or a change. `bong-plan` reads the documents your project already has, asks only what they do not answer, and writes a plan with tickets. A bug with a certain cause, no document that intends it, and a fix of one line in one file gets a failing test and the fix, with no plan. A plan with several tickets gets an architecture review by a model you choose.
2. **Approve.** The agent shows the plan, its tickets and the choices: which models work and review, and whether the result arrives as a branch or a draft pull request. Your approval covers the local steps: branches, worktrees, commits, checks and merging tickets into the plan's branch.
3. **Build.** `bong-orchestrate` follows the controller, `bong_build.py`. For each ticket a fresh worker writes a test that must fail for the right reason, then the code that makes it pass. A fresh reviewer checks the exact commit in its own copy. After a failure a fresh worker continues in the same folder, up to three tries.
4. **Deliver.** A final review checks the whole plan. Bong then leaves a branch for you to merge, or, once you approve the push, opens a draft pull request. A person merges.

The agent asks you again only to accept a changed plan, once to push and open the pull request, and before deleting data, spending money, using credentials or going outside the approved scope.

Each ticket has a method. `tdd` needs a failing test first. `check` is for refactoring and configuration: a command must pass. `inspection` is for documents: the reviewer gives evidence for every criterion. Tests can use any runner that writes JUnit XML, given in the plan's `Tests:` line.

The controller prints one JSON object per command, and its `next` field says what to do. For example:

```bash
python3 <skills folder>/setup-bong-skills/scripts/bong_build.py status
```

The skills folder depends on your agent and the installer. The skills tell the agent where to find the script.

## Skills

| Skill | Purpose |
| --- | --- |
| `setup-bong-skills` | Check Python, Git and the harness, and offer the project documents. |
| `bong-plan` | Turn a request into an approved plan, or just do an obvious edit or a tested one-line bug fix. |
| `bong-orchestrate` | Build an accepted plan, resume it, show its status and deliver it. |
| `bong-review` | Review a ticket's commit, or any branch or diff you name, without touching your checkout. |
| `bong-prototype` | Get a screen's design approved before production UI is built. |
| `bong-triage` | Sort and prepare issues in GitHub, Gitea or GitLab with the tracker's own tool. |

## What Bong cannot protect against

The agent session, the workers and the controller all run as you. Any of them could edit files elsewhere, change Bong's records or skip the controller. Bong catches mistakes; it does not prevent deliberate misuse.

- Test results are labelled `observed`: the controller ran them. They still assume an honest worker, because the tests are code the worker wrote.
- Approvals, model names and a reviewer's independence are labelled `reported`: Bong was told them and cannot prove them.
- Before each agent turn Bong saves your checkout's uncommitted work to a private Git ref and compares your checkout afterwards. A difference stops the run and prints how to restore the saved state.
- Bong is not a sandbox. If you need prevention, run your agent in a container of your own and protect your main branch.

## Supported harnesses

Shown live: the three-ticket plan on 2026-12-16, the requirement changed during the build on 2026-12-17.

| Harness | Three-ticket plan | Requirement changed during the build |
| --- | --- | --- |
| Claude Code | Delivered | Change shown and approved, merged ticket kept, delivered |
| Codex | Delivered | Change shown and approved, merged ticket kept, delivered |
| Copilot CLI | Delivered | Change shown and approved, merged ticket kept, delivered |
| pi | Delivered | Change shown and approved, merged ticket kept, delivered |

How the skills were found: Claude Code found them by itself. Codex and Copilot CLI were told in the request which folder held the skills. pi was started with only these skills loaded. The screen, empty project, draft pull request and GitHub issue runs were made on earlier builds of this version. On 2026-12-17 three bug cases (a one-line bug, a "bug" the SRS requires, a fix in two files) were run in all four CLIs. Claude Code, Codex and Copilot CLI handled all three. pi with a small model opened the skill by itself in 4 of 9 runs, so name the skill in the request when using a small model. The four-CLI build with a changed requirement ran before the last wording change to `bong-plan`.

GitHub issues: scripted workers for outage, changed plan and edits by hand, and one agent run in pi. Draft pull request: opened on 2026-12-16 by one agent run in Copilot CLI, from a two-ticket plan, in a private GitHub repository, and a repeat reused the same pull request. **Not tested**: desktop apps, macOS, pytest and Jest, Gitea and GitLab.

Fresh agents start with the harness's own subagent tool (Claude Code 2.1.348, Codex 0.174.0, Copilot CLI 1.0.126) or, in pi 1.7.0, which has none, a fresh pi session. Codex's `workspace-write` mode refuses branches, worktrees and files outside the project; Bong reports the refused command.

Documented by the vendors and **not tested**: the Codex IDE extension and ChatGPT desktop in Codex mode, the Claude desktop Code tab, VS Code with Copilot and the Copilot desktop app. Claude desktop Cowork is not detected. Any other harness can follow the same commands by hand.

## Tracking and delivery

Tickets are files committed with the plan to its own branch, `bong/spec-<n>`. These files stay the record. With `--tracking github`, Bong also keeps GitHub issues as a readable copy: one for the plan and one per ticket, with a state label and a short comment at each step. It never takes a decision from an issue. If GitHub fails, local work goes on and `bong_build.py sync` sends what waits. GitHub issue tracking was tested on 2026-12-16 with scripted workers for outage, changed plan and edits by hand, and one agent run in pi. Gitea and GitLab tracking are not in this version. Delivery is a local branch, or a draft pull request on GitHub.

An older Bong installation in a project (`.bong/runtime/`, `.bong/scripts/` or a `.bong/config.json` from v9 or v10.0) is left untouched and not run, and `accept` warns about it. Finish or abandon its open work with its own copy first. Its settings are not taken over.

Standard labels: `spec`, `ticket`, `prototype`, `needs-triage`, `needs-grilling`, `needs-human`, `ready-for-agent`, `in-progress`, `in-review`, `blocked`, `advisor-consulted`, `awaiting-merge`, `review-security`, `review-data`, `review-api`, `review-money`.

## Development

The shipped scripts use only the Python standard library. Repository development uses Python 3.13:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/verify.py
```

`python3 scripts/verify.py --group standard` runs the standard suite without development packages, and `--group dev` runs the development checks. Live rehearsals are in `tests/evals/smoke.md`. A passing suite does not qualify a harness or a release.

Platform note: the controller locks its records with `fcntl`, which native Windows lacks. It was tested on Linux only, with Python 3.10 and the test machine's default Python.

## License

GPL-3.0-or-later. You may redistribute and modify the project under version 3 of the GNU General Public License, or any later version. See [LICENSE](LICENSE).
