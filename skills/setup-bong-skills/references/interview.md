# First-run interview

First run only (SKILL.md step 3). Settle each item, or mark it `none`, then stop.
Q: host question tool, detected value first. C: chat.

## 1. Remote and tracker lock (`.bong/config.json`: `remote`, `context7`)

- Q: platform: `github` (`gh`), `gitea` (`gt`, version 2 or later) or `gitlab` (`glab`). Detected from the `origin` host first.
- Q: remote URL and `owner/repo`. Confirm `origin` is right. Never lock to `Bongbetic/bong-skills` or `Bongbetic/bong-temp` unless this project is bong-skills itself.
- Q: default target branch. Default `main`.
- Q: Context7 on or off. Default on (`context7.enabled`).

## 2. Runtime (`.bong/config.json`: `runtime`)

- Q: `runtime.mode`: `herdr` (needs `HERDR_ENV=1`), `subagents` or `single`. `herdr` first when `HERDR_ENV` is `1`. Write the chosen mode: the template says `herdr`, but a config without `runtime.mode` runs as `subagents`.
- Tell the user: only `herdr` launches each role's harness with its model and effort. In `subagents` and `single` every role runs on the host agent's own model and the role settings are not applied; `preflight` shows this in its `runtime` block.
- Q: `runtime.max_parallel_workers`. Default 3.

## 3. Roles (`.bong/config.json`: `roles`)

Q for each agent and effort (`roles.<role>.agent|effort`), template value first. Model (`roles.<role>.model`): C, free text in chat, no preset; empty writes `""`, the agent's own default. Agents with model and effort flags: `claude`, `codex`, `pi` (effort becomes `--thinking`). `opencode` has neither flag on the command Herdr starts: its model and effort are reported as dropped, so suggest leaving them empty; a user who needs a flag passes it through `roles.<role>.extra_args`. Any other Herdr agent kind must leave model and effort empty; in `herdr` mode config validation refuses a model or effort for it, and in other modes `preflight` warns. Outside `herdr` mode still ask and write them (they apply once the mode is `herdr`), and say that until then they take no effect.
- `orchestrator`: plans, schedules waves, verifies, coordinates review and closes tickets.
- `worker`: implements one isolated ticket at a time, in its worktree.
- `reviewer`: reviews a gated ticket in a fresh context. Offer a harness other than the worker's (template `claude`), so the review is independent of the author. To keep the worker's settings, leave `roles.reviewer` out: the reviewer then inherits `roles.worker`, and the `runtime` block shows `"inherited": true`. Say what each choice does in `herdr` mode: a set `roles.reviewer` always reviews in its own pane on that harness; without it the review runs in a host subagent on the host model, and a pane with the worker's settings is used only when the host has no subagents.
- `researcher`: read-only; gathers code paths and Context7 docs before specs, triage or unfamiliar tickets.
- `advisor`: opt-in. Q: "No Advisor" (default) or "Use one". No Advisor writes `roles.advisor.enabled` `false` and asks nothing more. Use one writes `true`, then Q for `roles.advisor.agent`: `claude` (template) first, then `codex`, `opencode`, `pi`; effort (Q); model (C, as above); `trigger_after_failures` (default 3, so it is consulted on failure 4); `max_post_advisor_retries` (default 2). Outside `herdr` a host subagent runs it on the host model; `agent`, model and effort are unused.
## 4. Seven domains (`docs/rules.md`, one line each)

Mostly C. `none` if a domain does not apply.
1. Product and end-to-end journeys: problem, users, acceptance scenarios, non-goals. Section 1.
2. Tech stack and versions: languages, runtimes, frameworks, database, package manager. Pinned versions from the manifests; libraries checked with Context7. Section 2.
3. Architecture and boundaries: module boundaries, dependency direction, external service adapters. Section 3.
4. Data and domain invariants: schemas, migrations, units, rounding, timezones, idempotency, edge cases. Section 7.
5. Toolchain and environment: dev start and seed commands (section 5); environment variable names only, never values. Check commands for `format`, `lint`, `typecheck`, `test`, `build`, `e2e` go to `checks` in `.bong/config.json`; `none` where absent. Checks run without a shell: wrap shell syntax in `sh -c '...'`.
6. GUI and prototype gate (`docs/design.md`): Q, does the project have UI? If no, `Status: none`. If yes, C for breakpoints and Q for the accessibility standard (default `WCAG 2.2 AA`). `bong-prototype` must approve a prototype before production UI tickets run.
7. Human-in-the-loop boundaries (section 8): C. Work that a person must do, marked `needs-human`: secrets, API keys, DNS, OAuth apps, billing, production deploys.

Then go to SKILL.md step 4.
