# First-run interview

Read on a first run only (SKILL.md step 3). Settle each item, or mark it `none`, then stop.
Q: host question tool (choice among known options; detected value first). C: chat (open-ended).
Each answer goes to the file named in its heading.

## 1. Remote and tracker lock (`.bong/config.json`: `remote`, `context7`)

- Q: platform: `github` (`gh`), `gitea` (`gt`, version 2 or later) or `gitlab` (`glab`). Detected from the `origin` host first.
- Q: remote URL and `owner/repo`. Confirm `origin` is right. Never lock to `Bongbetic/bong-skills` or `Bongbetic/bong-temp` unless this project is bong-skills itself.
- Q: default target branch. Default `main`.
- Q: Context7 on or off. Default on (`context7.enabled`).

## 2. Runtime (`.bong/config.json`: `runtime`)

- Q: `runtime.mode`: `herdr` (needs `HERDR_ENV=1`), `subagents` or `single`. `herdr` first when `HERDR_ENV` is `1`.
- Q: `runtime.max_parallel_workers`. Default 3.

## 3. Roles (`.bong/config.json`: `roles`)

Q for each agent and effort (`roles.<role>.agent|effort`), template value first. Model (`roles.<role>.model`): no preset; C: free text in chat, not a question-tool list. An empty answer writes `""`, meaning the agent's own default model.
- `orchestrator`: plans, schedules waves, verifies, coordinates review and closes tickets.
- `worker`: implements one isolated ticket at a time, in its worktree.
- `researcher`: read-only; gathers code paths and Context7 docs before specs, triage or unfamiliar tickets.
- `advisor`: Q for `roles.advisor.enabled`, default `false`. If on: agent and effort (Q), model (C, as above); `roles.advisor.trigger_after_failures` (default 3, so it is consulted on failure 4); `roles.advisor.max_post_advisor_retries` (default 2).

## 4. Seven domains (`docs/rules.md`, one line each)

Mostly C. Mark a domain `none` when it does not apply.
1. Product and end-to-end journeys: problem, users, acceptance scenarios, non-goals. Section 1.
2. Tech stack and versions: languages, runtimes, frameworks, database, package manager. Read pinned versions from the manifests; check libraries with Context7. Section 2.
3. Architecture and boundaries: module boundaries, dependency direction, external service adapters. Section 3.
4. Data and domain invariants: schemas, migrations, units, rounding, timezones, idempotency, edge cases. Section 7.
5. Toolchain and environment: dev start and seed commands (section 5), with environment variable names only, never values. Check commands for `format`, `lint`, `typecheck`, `test`, `build`, `e2e` go to `checks` in `.bong/config.json`; `none` where absent. Checks run without a shell: wrap shell syntax in `sh -c '...'`.
6. GUI and prototype gate (`docs/design.md`): Q, does the project have UI? If no, `Status: none`. If yes, C for breakpoints and Q for the accessibility standard (default `WCAG 2.2 AA`). `bong-prototype` must approve a prototype before production UI tickets run.
7. Human-in-the-loop boundaries (section 8): C. Work that a person must do, marked `needs-human`: secrets, API keys, DNS, OAuth apps, billing, production deploys.

Stop when every item is settled or marked `none`. Then go to SKILL.md step 4.
