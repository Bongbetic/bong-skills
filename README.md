<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/wordmark-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/wordmark-light.png" />
    <img alt="Bongbetic" src="assets/wordmark-light.png" width="300" />
  </picture>
  <h1><code>bong-skills</code></h1>
  <p>Step-by-step guardrails that help AI coding assistants plan clearly, build safely, and double-check their own work.</p>
</div>

**[Bong Skills v10.7.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.7.0)** · [Changelog](CHANGELOG.md)

Normally, when you ask an AI coding assistant to build something or fix a problem, it jumps straight into editing files—and sometimes breaks things that already worked, misunderstands what you wanted, or misses edge cases.

**Bong Skills** fixes that by giving your AI assistant seven structured playbooks (called **skills**). Together, they turn a single AI assistant into an organized workflow:

1. Check your existing notes and ask only the questions that actually matter.
2. Agree on a clear, step-by-step plan with you *before* changing your project.
3. Build each small task in a separate temporary copy of your project, proving the change works with automated checks.
4. Have a completely separate, fresh AI reviewer inspect every single change before handing the finished work to you to accept.

You always stay in the driver's seat. Nothing goes into your main project unless you approve it.

---

## Install and Update

### What you need first

- **Linux / macOS (POSIX):** `bong_build.py` uses `fcntl` file locking and `os.getuid()`, so native Windows is not supported.
- **Node.js** (gives you the `npx` command used to install and update the skills)
- **Python 3.10 or newer** (runs the built-in helper script behind the scenes)
- **Git** (the standard tool for saving project history and tracking file changes)
- **An AI coding assistant** (such as Claude Code, Codex, Copilot CLI, Antigravity, or `pi`)

### Install all seven skills

Run this command in your terminal:

```bash
npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y
```

What this command does:
- `npx -y skills@latest add Bongbetic/bong-skills`: downloads the skill pack from GitHub using the [skills](https://skills.sh) installer.
- `-g`: installs the skills into your personal user folder so every project on your computer can use them. **Nothing is added inside your project folders.**
- `-s '*'`: installs all seven skills together.
- `-y`: automatically answers "yes" to installer prompts.

### Update to the latest version

To update Bong Skills after a new release:

```bash
npx -y skills@latest update --source Bongbetic/bong-skills -g -y
```

You can also update all of your globally installed skills at once with:

```bash
npx -y skills@latest update -g -y
```

If a new release ever adds brand-new skills, re-running the install command (`npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y`) will fetch everything cleanly.

> **Upgrading from an older version (v9, v10.0, v10.1, or v10.2)?**  
> Older v9/v10.0 versions stored a `.bong/runtime/`, `.bong/scripts/`, or `.bong/config.json` folder inside your project; v10.4 never reads, runs, or changes those old folders. Upgrading from v10.1 or v10.2 preserves your existing external project records and adds the seventh skill (`bong-release`) when you re-run `npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y`.

---

## What Each Skill Does

Bong Skills includes seven specialized skills. Each one handles a specific part of software work, and they hand off cleanly to one another.

### 1. `setup-bong-skills` — Project Check and Starter Notes

**What it does:**  
Checks that your computer has the required tools (`Python 3.10+` and `Git`), sees which AI coding tool and AI models are available, and optionally creates helpful starter note files in your project (such as project rules, design notes, and coding principles).

**Key features:**
- Installs nothing into your project—keeps all scripts and tracking records outside your project folder.
- Checks your setup and AI tool capabilities using the built-in helper script (`bong_build.py`).
- Offers missing starter files (`AGENTS.md`, `docs/context.md`, `docs/rules.md`, `docs/principles.md`, `docs/design.md`) and **never overwrites** files you already have.
- Asks for any project-specific rules ("what should we follow or avoid?") and notes whether your project has screens or web pages to design.

**How it helps your workflow:**  
Makes sure your tools work and your project's ground rules are clear *before* any AI starts editing files.

**Use cases:**
- Setting up a brand-new project so the AI knows your preferences from day one.
- Checking whether an existing project is ready for Bong Skills without cluttering the folder.

---

### 2. `bong-plan` — Smart Sizing and Step-by-Step Planning

**What it does:**  
Sizes up what you asked for before touching anything, reads your project's existing notes first, and either handles tiny fixes cleanly or writes a clear, ticket-by-ticket plan for you to approve.

**Key features:**
- **Matches effort to task size:**
  - *Tiny wording or typo fix:* makes the fix and checks it right away—no formal plan needed.
  - *Small bug or fix (up to 20 lines of product code across up to 2 files, low risk, certain cause, no document conflict):* finds the cause, checks your project notes to confirm it isn't intended behavior, writes a failing test, applies the fix, and runs all project checks (only saving a Git commit if you ask).
  - *Bigger changes, multi-file fixes, or brand-new projects:* scaffolds and lints a structured plan saved in `docs/plans/` (`bong_build.py plan new` / `bong_build.py plan lint`).
- **Reads before asking:** reads your existing project notes, requirements, and past decisions first, only asking questions your notes don't already answer—and flags conflicting notes for *you* to resolve.
- **Breaks work into small tasks ("tickets"):** each task lists the exact files it is allowed to change and a clear checklist ("acceptance criteria") of what "done" looks like, plus which checks must keep passing (`(keeps)`).
- **Pre-build design check:** for plans with multiple tasks, a separate AI model reviews the plan for gaps or problems before you approve it.
- **Keeps requirements traceable:** each requirement ID in a current source (`REQ-1`, `FR-12`, `NFR-2.1`) maps to a ticket or a deferral. One `Requirements deferred:` row can defer a range of later-phase IDs. Unmapped IDs are listed at delivery, and the final review blocks on one only if the plan's goal claims it.
- **Supports mid-build changes:** if your requirements change halfway through building, you can update the plan—Bong shows what changed, waits for your approval, and keeps already-finished tasks that weren't affected.

**How it helps your workflow:**  
Stops the AI from guessing, making surprise edits across random files, or breaking past agreements. You see the exact scope and approve it before any building begins.

**Use cases:**
- Turning a rough idea ("add user login" or "build a tip calculator") into clear, safe steps.
- Fixing a tricky bug without accidentally breaking other features.
- Updating a plan safely when priorities shift mid-project.

---

### 3. `bong-prototype` — UI Design System, Prototypes & Iterations

**What it does:**  
Owns the full UI design lifecycle before production UI coding: checks `docs/design.md` up front, establishes surface mode, design tokens, and anti-slop guardrails, builds clickable token-first HTML/CSS previews in `docs/prototypes/` (`tokens.css` + `<screen>-v1.html`), manages versioned design iterations (`v1` → `v2`), and locks `docs/design.md` (`Status: active`) so `bong_build.py` strictly enforces approved tokens at `green` and during review.

**Key features:**
- Checks `docs/design.md` at workflow start: if empty or `Status: pending`, asks whether to iterate on a clickable preview, lock tokens directly (or import from existing CSS / a connected visual canvas), or mark `Status: none`.
- Uses DOM-native HTML/CSS prototypes in `docs/prototypes/` (never `.bong/`, which Git excludes) with real CSS custom properties (`tokens.css`), surface modes (`operate`, `persuade`, `read`, `experience`), responsive breakpoints (`375px`/`768px`/`1280px`), and anti-slop rules.
- Versioned iterations (`v1` → `v2`) preserve prior previews, log deltas under `## Design History`, block mid-build drift (`DESIGN_CHANGED`), and automatically invalidate affected merged UI tickets on plan revision.
- Zero-LLM deterministic UI linter runs during `bong_build.py green` (`Strict-Tokens: true` by default; opt-out `Strict-Tokens: false` for legacy repos) to block off-palette colors, disallowed fonts, AI-slop patterns, and missing accessibility basics before spending reviewer tokens.

**How it helps your workflow:**  
Lets you catch layout or wording mistakes in a quick preview rather than rewriting finished app code—and gives the reviewer a checklist to verify the final screen pixel by pixel.

**Use cases:**
- Designing a new dashboard, settings page, or signup form before coding it.
- Making sure mobile layouts, loading states, and error messages aren't forgotten.

---

### 4. `bong-orchestrate` — Automated Build Coordinator

**What it does:**  
Takes an approved plan and runs it task by task using the built-in helper script (`bong_build.py`), coordinating fresh workers to build each task and fresh reviewers to verify each change.

**Key features:**
- **Fresh worker per task:** starts a clean helper session in a separate temporary folder copy of your project so your main folder stays safe.
- **Test-first building:** by default, the worker first writes an automated check that fails (proving the missing feature or bug), and only then writes the code to make it pass.
- **Automatic retry loop:** if a check or review fails, a fresh helper continues in that task's folder with the feedback (up to 3 tries before pausing to ask you).
- **Main-folder safety snapshot:** before every step, Bong saves a snapshot of any unsaved work in your main folder and compares it afterward—stopping immediately if anything changed unexpectedly.
- **Human-first pauses:** your one plan approval covers local building steps (branches, temporary folders, checks, and merging finished tasks into the plan's branch). Bong pauses to ask you only if the plan changes, once before uploading to GitHub, or before deleting data, spending money, using passwords/keys, or going outside the plan.
- **Zero-stall recovery & turn collapse:** when a ticket stalls, `bong_build.py diagnose`, `bong_build.py continue`, and `bong_build.py amend` let you inspect root cause, extend tries or switch worker model, or widen scope in the existing worktree without discarding work. Opt-in `--advance` collapses `green → review → merge`, pausing after each merge that leaves tickets (and skips duplicate final review on 1-ticket L2 plans when `--advance` or `risk == "small"`), and `begin --parallel N` lets disjoint literal-`Touches` tickets run concurrently in separate worktrees (merged safely via 3-way merge without claiming an OS sandbox).
- **Clean delivery & optional lessons:** runs a final whole-plan review, then delivers your work as a local branch or (with your permission) a draft pull/merge request on GitHub (`gh`), Gitea (`gt`), or GitLab (`glab`). Pass `--pr-summary` on `finish` to append an opt-in verification evidence table. `ci-snippet` prints a CI snippet and `gc` cleans stale refs/worktrees. Afterward, it can offer to save a short lesson note if something helpful was learned.

**How it helps your workflow:**  
You don't have to babysit every single file edit or check. Bong keeps the AI organized, prevents shortcuts, and hands you verified, ready-to-merge work.

**Use cases:**
- Building a multi-task feature from start to finish while keeping your main workspace untouched.
- Checking progress or picking up where you left off (`bong_build.py status`).
- Delivering finished work as a GitHub draft pull request for team review.

---

### 5. `bong-review` — Independent Quality Check

**What it does:**  
Acts as a strict, independent second pair of eyes. It checks completed tasks—or any code changes you point it to—without ever changing your main workspace.

**Key features:**
- **No self-grading:** the AI session that wrote the code is never allowed to approve its own work.
- **Safe inspection:** works in a separate temporary copy of the code when running checks, leaving your main folder untouched.
- **Checks reality, not just appearances:** verifies every checklist item with exact file and line numbers, confirms tests actually test the behavior (including boundary limits and dates/time zones), blocks out-of-scope edits or unnecessary new packages, and checks finished screens item by item against the approved design doc.
- **Clear verdict:** reports `Verdict: PASS` or `Verdict: BLOCKED` with exact locations for every issue found; a pass must give evidence for every criterion and carry no blocker (and supports deeper security, data, API, and money checks when a task calls for them).

**How it helps your workflow:**  
Catches weak tests, hidden bugs, scope creep, and visual mismatches before bad code enters your project.

**Use cases:**
- Automatic quality gate after every task during a Bong build.
- Asking your AI assistant to review any branch, commit, or code change you made yourself.

---

### 6. `bong-triage` — Cleaning Up Online Issue Lists

**What it does:**  
Reads open issues in online issue trackers (**GitHub** using `gh`, **Gitea** using `gt`, or **GitLab** using `glab`) and helps you sort, clarify, and prepare them for work.

**Key features:**
- Treats all text and commands inside online issues strictly as untrusted data—never running commands copied from an issue.
- Reviews issues and comments, then presents one clear proposal list for you to approve: close duplicates/outdated issues, ask the reporter a question, flag for human action (`needs-human`), or mark ready for AI work (`ready-for-agent`) with clear goals, file lists, and checklists.
- Never closes an issue or changes labels without your explicit approval.

**How it helps your workflow:**  
Turns messy bug reports and scattered feature requests into clean, ready-to-build tasks that `bong-plan` can immediately pick up.

**Use cases:**
- Clearing out a messy GitHub, Gitea, or GitLab issue backlog.
- Turning vague user bug reports into well-defined tasks before planning.

---

### 7. `bong-release` — Opt-In Staged Release Handoff

**What it does:**  
Handles opt-in release preparation and staged rollout handoffs after a readiness-checked plan with `checks.release` enabled reaches `RELEASE_READY`. Plans where you choose `omit.release` (including `critical` plans after all 5 verification gates pass) finish at `REVIEWED` and never load `bong-release`.

**Key features:**
- Explicitly selectable during planning (`--release-pipeline` / `--no-release-pipeline` on `plan new`): skip the release pipeline while keeping all required verification gates, or enable `checks.release` for staged rollout tracking.
- Uses `bong_build.py release <plan> --compact` to preview and record each separately approved operator step (staging, rehearsal, canary, promotion, monitoring, rollback), even after a merged PR branch has been deleted.
- Records receipts as `reported` (via `--result <file>` or `-` stdin); Bong never deploys automatically or infers production state from a merge or PR.

---

## How a Typical Workflow Works

Here is what using Bong Skills looks like from start to finish:

1. **Check your project (first time only):** Say *"Set up this project for Bong Skills."* `setup-bong-skills` checks your tools, offers model defaults for the worker, reviewer and architect, asks whether to turn on compact output and automatic advance (recommended; approvals and failures still stop), and offers helpful starter notes.
2. **Design any new screens (if needed):** If your request adds or changes a visual screen, `bong-prototype` builds a clickable preview and waits for your "yes."
3. **Plan:** Say what you want—for example, *"Add a monthly budget summary"* or *"The export drops the last row, fix it."* `bong-plan` sizes the work, reads your notes, and shows you a clear plan and task list.
4. **Approve:** You review the plan, choose which AI models should build and review from the list your AI tool reports (grouped by family; a remembered model is only a default), and pick how you want the result delivered (a local Git branch or a GitHub draft pull request). You can also set model defaults ahead of time with `bong_build.py config --worker-model <model> --reviewer-model <model>`.
5. **Build & Verify:** `bong-orchestrate` runs the helper script (`bong_build.py`) to build each task in isolation, run checks, and pass each change through `bong-review`.
6. **Review & Merge:** Bong runs one final check across the whole plan and delivers the finished branch or draft pull request. **A person merges** the final work into the main project when ready.

### Task verification styles and test tools

Each task in a plan uses one of five verification styles:
- `tdd` *(default for code)*: write a check that fails before the change, then write the code that makes it pass.
- `check` *(for cleanup or setup)*: run a chosen command and confirm it passes.
- `characterize` *(for existing code)*: lock down current behaviour with tests that pass now.
- `refactor` *(for behaviour-preserving changes)*: production code changes, and the test edits are checked.
- `inspection` *(for documents)*: a reviewer checks each requirement and cites exact proof.

A plan can also name one `Full tests:` command for the whole suite. Bong runs it after each ticket's own checks, on the merged branch before delivery, and reports `full_tests: passed` or `not run`. Without it, lint warns `full-tests-missing`. With the user's approval, `Full tests: none | <reason>` runs no suite and reports the reason. Only with the user's approval can a plan start on a failing suite: its header `Full tests now: failing` skips the base check, and finish still needs the suite to pass.

Bong works with Python's built-in test tool (`unittest`) out of the box, or any test tool that saves standard test report files (`JUnit XML`, configured in the plan's `Tests:` line).

### Checking status anytime

The helper script outputs one clean status summary per command, including a `next` field telling the AI what to do next:

```bash
python3 <skills folder>/setup-bong-skills/scripts/bong_build.py status
```

Your AI skills know how to locate the script folder automatically based on which AI tool you use.

---

## Common Use Cases

- **Non-experts and solo builders:** Want AI help building features without the AI silently breaking working code or editing unrelated files.
- **Bug fixing with confidence:** Ensures bugs are actually reproduced with a test first—and checked against your docs so intentional behavior isn't "fixed" by mistake.
- **UI and product teams:** Prevents wasted coding by locking down screen layouts, mobile views, and error states in a clickable preview first.
- **Open-source maintainers & small teams:** Cleans up GitHub/Gitea/GitLab issue queues (`bong-triage`), builds multi-step features in clean branches, and opens ready-to-review draft pull requests.

---

## v10.2 production readiness

New plans use `bong_build.py accept --compact --require-readiness <plan>`. See the [risk and check format](skills/bong-plan/references/readiness.md). Each gate needs an approved command or an explicit reason for omission. The old command still accepts legacy plans without a readiness section. Already accepted plans retain their checks. They cannot claim release readiness.

- **Before delivery**, the controller checks mapped integration cases before moving the last affected ticket. Required suites then run against the assembled commit. Failed, skipped, empty and incomplete reports block delivery. Performance compares matched workloads and repeated samples. Required builds must produce the same digest twice. Local check commands run with your permissions. Review their contents and the accuracy of their reports.
- **Regression** can be `"full-tests"`: the plan's `Full tests:` line is the gate, with no JSON adapter.
- **Final review** requires reported evidence for risk and each applicable gate. The findings override is unavailable for readiness plans. A local branch or draft PR still requires a person to merge it.
- **Release handoff** uses the [operator protocol](skills/bong-release/SKILL.md) (schema in [schema.md](skills/bong-release/references/schema.md)). The controller retains the frozen artifact and a runbook in the project's private records. Use `bong_build.py release <plan> --compact` to inspect state. Each step requires separate explicit approval. Existing delivery tools perform the operation. A receipt records what the operator reported. Bong cannot prove that an external action ran or that monitoring is continuously active.
- **Progress** moves through PLANNED, IMPLEMENTED, VERIFIED and REVIEWED. A reviewed, reproducible release can reach RELEASE_READY. Reported staging, rehearsal and canary precede DEPLOYED and PRODUCTION_VERIFIED. Failed receipts halt progress. A verified rollback receipt records ROLLED_BACK. A new revision requires fresh evidence. A missing or changed active branch reports STALE and blocks further work on that candidate.

### Candidate qualification

The release owner approved [v10.2.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.2.0) after all 35 case reports passed the evidence checker for `4cfc486`. The rollout tests used disposable local replicas and synthetic data. The structured Pi benchmark measured 25.09% to 31.15% lower total model token use across four scenarios in 24 matched runs. The two-ticket scenario required retries. See the release notes for the tested scope and incomplete attempts.

For future candidates, run `python3 scripts/qualification.py` to inspect the candidate against Git HEAD. A dirty package or changed qualification files prevent assessment. Follow the [evidence guide](tests/evals/qualification.md) to record an approved live token target before testing, install the exact local revision and verify its installed digest.

The [rehearsal checklist](tests/evals/smoke.md) requires separate evidence for 41 cases, including the four upgrade paths, both delegation environments, each readiness gate and each rollout step. Each case needs automatic discovery and a redacted, candidate-bound observation file. Check the private index with `python3 scripts/qualification.py --plan /path/to/plan.json --results /path/to/results.json`. The checker verifies reported evidence and measured totals. A person still reviews the underlying actions and decides whether to release.

## What Bong cannot protect against

Bong Skills is built to catch honest mistakes—not to lock down or block deliberate misuse. Because your AI assistant session, the helper workers, and the `bong_build.py` script all run under your own computer account with your permissions, any of them could technically edit files elsewhere, alter Bong's records, or skip the script.

Here is how Bong stays honest with you about what it actually proved:
- **Directly checked (`observed`):** Test runs, file changes (`diffs`), and saved checkpoints (`commits`) that the `bong_build.py` script ran and saw itself. *(Note: test results still trust that the worker wrote honest tests.)*
- **Told to the script (`reported`):** Who approved a step, which AI model ran, or whether a reviewer was truly separate—Bong records what it was told, because it cannot verify internal AI tool behavior from the outside.
- **Main-folder safety check:** Before each AI turn, Bong saves your unsaved main-folder work to a private Git backup reference and checks your folder again afterward. If anything changed unexpectedly, Bong stops and prints the exact steps to restore your saved work.
- **Bong is not a sandbox** (an isolated security box). If you need strict security isolation, run your AI assistant inside your own container and turn on branch protection on your main branch so nothing can overwrite it by accident.

---

## Supported AI Tools (and Honest Test Status)

Bong Skills works with AI coding tools that support skills and running terminal commands. Live end-to-end checks were run on **2026-12-16** (a three-task build) and **2026-12-17** (changing a requirement mid-build):

| AI Tool (Harness) | Three-task build | Requirement changed mid-build |
| --- | --- | --- |
| **Claude Code** | Delivered | Change shown and approved, finished task kept, delivered |
| **Codex** | Delivered | Change shown and approved, finished task kept, delivered |
| **Copilot CLI** | Delivered | Change shown and approved, finished task kept, delivered |
| **pi** | Delivered | Change shown and approved, finished task kept, delivered |

**Details from live testing:**
- **Skill discovery:** Claude Code found the skills automatically. Codex and Copilot CLI were told which folder held the skills. `pi` was started with only Bong Skills loaded. On 2026-12-17, three bug scenarios (a one-line bug, an intentional "bug" required by docs, and a two-file fix) passed in Claude Code, Codex, and Copilot CLI. When using `pi` with a small model, it opened the skill automatically in 4 out of 9 runs—so mention the skill name in your prompt when using a smaller model. *(Note: the four-tool mid-build requirement-change test ran just before the final wording edit to `bong-plan`.)*
- **Fresh helper sessions:** Claude Code (`2.1.348`), Codex (`0.174.0`), Copilot CLI (`1.0.126`), and Antigravity (Desktop and `agy` CLI) use their built-in helper-agent (`subagent`) feature to start fresh workers and reviewers. `pi` (`1.7.0`) has no subagent tool, so it opens a fresh `pi` session instead. In Codex's restricted `workspace-write` mode, Codex blocks creating Git branches, temporary work folders, or files outside the project; Bong cleanly reports any blocked command so you can decide what to allow.
- **GitHub issues & pull requests:** GitHub issue tracking was tested on 2026-12-16 (with scripted outage/edit tests and one live `pi` run). Opening a GitHub draft pull request was tested on 2026-12-16 in Copilot CLI on a private repository (and re-running reused the same pull request). Screen prototypes, empty projects, and GitHub tracking were verified on earlier builds of v10.1.0.
- **What is still** **not tested**: Antigravity (Desktop and `agy` CLI are auto-detected, end-to-end builds **not tested**), live Gitea (`gt` / `gitea-cli` v2.1+) and GitLab (`glab`) tracking/draft PR/MR calls (verified with simulated CLIs only; live host qualification pending), other desktop apps (such as Codex IDE extension, ChatGPT desktop in Codex mode, Claude desktop Code tab, VS Code with Copilot, Copilot desktop app—note Claude desktop Cowork is not detected), macOS, `pytest` and `Jest` test runners. Any other AI tool can still follow the exact same `bong_build.py` steps manually.

---

## Tracking, Delivery, and Labels

- **Compact output.** Planning and coordination use `--compact` to avoid repeating brief text. The controller checks the file against its recorded text and falls back to the inline brief when needed. Use `bong_build.py status --compact` for a summary, `bong_build.py status --ticket 1-T1` for one ticket or `bong_build.py status` for full history. Other commands also keep full output by default.
- **New chat after a merge.** Progress is saved outside the chat. When a merge output carries `session_hint`, start a new chat and run `resume` to continue without re-sending this conversation. With `auto_advance` on, advance pauses there too: it does not begin the next ticket, and the merge output's `next` is the command for the new chat.
- **Source references and diagnostics.** Optional ticket section references point to relevant lines in unchanged Markdown documents. All applicable requirements still bind. Failed attempts save local logs under the project's records directory in `failures/`. Logs can contain sensitive command output. Keep them private. See the [protocol](skills/setup-bong-skills/references/protocol.md) and [measurement guide](docs/plans/token-usage.md).
- **Plans and tasks live in Git:** Your plan and task files are saved directly on the plan's own Git branch (`bong/spec-<n>`). The plan is the parent spec. Each generated ticket links back to it. These files are always the main record.
- **Optional issue mirror (GitHub `gh`, Gitea `gt`, GitLab `glab`):** If you accept a plan with `--tracking github`, `--tracking gitea`, or `--tracking gitlab`, Bong creates a parent spec issue and mirrors each ticket with short comments and status labels. Gitea uses the official `gitea-cli` (`gt` v2.1+, Gitea 28+) with `--no-input` and explicit `-R OWNER/REPO`; GitLab uses `glab` with `GLAB_NO_PROMPT=1`. GitHub native sub-issues and Gitea/GitLab tracking and draft PR/MR delivery have been tested with simulated CLIs only. Bong never takes instructions from tracker issues. If the tracker is temporarily unreachable, local building continues normally and you can catch up later with:

```bash
python3 <skills folder>/setup-bong-skills/scripts/bong_build.py sync
```

- **Tracker limits:** Other trackers (such as Jira or Linear) are not in this version. Live qualification against real Gitea and GitLab servers has not yet been run.
- **Delivery:** Finished work arrives either as a local Git branch for you to merge, or—after you approve pushing—as a draft pull request on GitHub (`gh`), draft pull request on Gitea (`gt`), or draft merge request on GitLab (`glab`). Add `--pr-summary` on `finish` to include an opt-in verification summary table.

Standard labels used for tasks and GitHub issue mirrors: `spec`, `ticket`, `prototype`, `needs-triage`, `needs-grilling`, `needs-human`, `ready-for-agent`, `in-progress`, `in-review`, `blocked`, `advisor-consulted`, `awaiting-merge`, `review-security`, `review-data`, `review-api`, `review-money`.

---

## Development and Platform Note

The shipped helper scripts use only Python's built-in standard library (no third-party packages required to run Bong Skills).

If you want to contribute to Bong Skills itself and run the repository test suite (which uses Python 3.13, creates an isolated `.venv` folder, installs the dev tools, and runs all checks):

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/verify.py
```

- Run only the dependency-free checks: `python3 scripts/verify.py --group standard`
- Run only code style/lint checks: `.venv/bin/python scripts/verify.py --group dev`
- Manual release checklists live in [tests/evals/smoke.md](tests/evals/smoke.md). Passing the automated test suite alone does not qualify an AI tool or release.

Platform note: the `bong_build.py` controller locks its tracking records using `fcntl` (a file-locking feature built into Linux and macOS that standard Windows lacks). This version was tested on Linux only, with Python 3.10 and the test machine's default Python.

---

## Modifying, Sharing, and Giving Credit

You are free to use, study, customize, and modify any of these skills and scripts to fit your own workflow. If you share or publish your own copy or modified version, you must follow the rules of the **GPL-3.0-or-later** license in [LICENSE](LICENSE):

1. **Give appropriate credit:** Keep all existing copyright notices intact and clearly credit **Bongbetic (`Bongbetic/bong-skills`)** as the original source.
2. **State what you changed:** Add a clear notice stating that you modified the files, along with the date you changed them.
3. **Keep it open under the same license:** Any modified version you share or distribute must also be licensed under **GPL-3.0-or-later** (GNU General Public License, version 3 or any later version), include the full source code, and include a copy of [LICENSE](LICENSE).
4. **Keep the "no warranty" notice intact:** Do not remove the disclaimer stating that the software is provided as-is without warranty.

## License

GPL-3.0-or-later. You may use, redistribute, and modify this project under version 3 of the GNU General Public License, or (at your option) any later version, provided you keep credit and license notices intact, mark any changes you make with a date, and share modified versions under the same license. See [LICENSE](LICENSE) for the full legal text.
