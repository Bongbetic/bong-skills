# First-run interview

First setup covers all sections. Repeat setup and upgrades repeat sections 2 and 3, 4.6 and 5; preserve choices unless explicitly changed.
Q: host question tool, detected value first. C: chat.

## 1. Remote and tracker lock (`.bong/config.json`: `remote`, `context7`)

- Q: platform: `github` (`gh`), `gitea` (`gt`, version 2 or later) or `gitlab` (`glab`). Detected from the `origin` host first.
- Q: remote URL and `owner/repo`. Confirm `origin` is right. Never lock to `Bongbetic/bong-skills` or `Bongbetic/bong-temp` unless this project is bong-skills itself.
- Q: default target branch. Default `main`.
- Q: Context7 on or off. Default on (`context7.enabled`).

## 2. Runtime (`.bong/config.json`: `runtime`)

- Q: `runtime.mode`: `herdr` (needs `HERDR_ENV=1`), `subagents` or `single`. `herdr` first when `HERDR_ENV` is `1`. Write the chosen mode: the template says `herdr`, but a config without `runtime.mode` runs as `subagents`.
- Run `python3 <skill_dir>/scripts/bong_flow.py capabilities` before scaffolding. Show its actual Herdr kinds, PATH and adapter mappings; unknown help is unknown, not a guessed list. Herdr absence does not prevent other modes.
- Ask separately: “Which agent, model and reasoning effort should the orchestrator use?” and “Which agent, model and reasoning effort should workers use?” Present discovered options first, split questions to fit the host tool, or use chat. For Herdr write answers to `roles.orchestrator.agent|model|effort` and `roles.worker.agent|model|effort`; show and explicitly confirm both. A running orchestrator cannot be switched by config: explain how to start a new session if needed. Ask whether to configure reviewer and researcher separately; retain Advisor opt-in below.
- Discover choices only from the selected host or harness: use the host model capability tool if available (for example Codex `list_agent_models`, including its supported efforts); for Pi use its verified noninteractive `pi --list-models` if installed. These listings describe that host or harness only, not Herdr dispatch support. If no reliable listing exists, offer its default and an explicit custom ID with the caveat that availability and effective model are unverified. Never invent IDs or effort choices. Confirm the selection, including on repeat and upgrade.
- In `herdr`, use only kinds returned by discovery and mapped settings shown by the adapter. When unknown, ask the user to verify compatibility; never guess flags. Empty model uses the harness default. The running orchestrator remains on its current model. `opencode` has no mapped model or effort; ask before using explicit `extra_args`.
- In `subagents`, independently offer native per-role overrides only when the host exposes model/effort arguments. Explicit opt-in writes `runtime.native_subagents.enabled: true` and `runtime.native_subagents.roles.<role>` with `model` and `effort`; it never copies dormant Herdr role settings. If the host cannot apply a requested override, ask before falling back. Requests do not prove effective settings. In `single`, roles execute in the host session. Existing configs without this opt-in retain their behavior.
- Q: `runtime.max_parallel_workers`. Default 3.

## 3. Roles (`.bong/config.json`: `roles`)

- `orchestrator`: plans, schedules waves, verifies, coordinates review and closes tickets.
- `worker`: implements one isolated ticket at a time, in its worktree.
- `reviewer`: reviews a gated ticket in a fresh context. Offer a harness other than the worker's (template `claude`), so the review is independent of the author. To keep the worker's settings, leave `roles.reviewer` out: the reviewer then inherits `roles.worker`, and the `runtime` block shows `"inherited": true`. Say what each choice does in `herdr` mode: a set `roles.reviewer` always reviews in its own pane on that harness; without it the review runs in a host subagent on the host model, and a pane with the worker's settings is used only when the host has no subagents.
- `researcher`: read-only; gathers code paths and Context7 docs before specs, triage or unfamiliar tickets.
- `advisor`: opt-in. Q: "No Advisor" (default) or "Use one". No Advisor writes `roles.advisor.enabled` `false` and asks nothing more. Use one writes `true`, then ask for `roles.advisor.agent`, model and effort using the discovered choices and caveats above; `trigger_after_failures` (default 3, so it is consulted on failure 4); `max_post_advisor_retries` (default 2). Outside `herdr`, only explicitly opted-in native overrides apply where the host supports them; Herdr role fields are unused.
## 4. Seven domains (`docs/rules.md`, one line each)

Mostly C. `none` if a domain does not apply.
1. Product and end-to-end journeys: problem, users, acceptance scenarios, non-goals. Section 1.
2. Tech stack and versions: languages, runtimes, frameworks, database, package manager. Pinned versions from the manifests; libraries checked with Context7. Section 2.
3. Architecture and boundaries: module boundaries, dependency direction, external service adapters. Section 3.
4. Data and domain invariants: schemas, migrations, units, rounding, timezones, idempotency, edge cases. Section 7.
5. Toolchain and environment: dev start and seed commands (section 5); environment variable names only, never values. Check commands for `format`, `lint`, `typecheck`, `test`, `build`, `e2e` go to `checks` in `.bong/config.json`; `none` where absent. Checks run without a shell: wrap shell syntax in `sh -c '...'`.
6. UI and design (`docs/design.md`). Ask once in setup step 4.
   - Confirm whether there is a UI. For no UI, use `Status: none` and skip design questions.
   - For UI, show any existing guidance and ask “Do you have design guidelines or examples to share now, or should we decide later?” Accept partial answers. Keep approved screens intact and record new requests separately.
   - If available, ask for brand assets or links, colors, type, layout, navigation, components to reuse or avoid, important screens and states, device sizes and accessibility needs. Record supplied details in the matching sections and list open items under Design inputs.
   - If deferred or unavailable, write “Discuss before prototyping” under Design inputs and continue setup. Leave new designs `Status: pending`. Never invent customer preferences. Only `bong-prototype` can mark a design active after the user approves the preview.
7. Human-in-the-loop boundaries (section 8): C. Work that a person must do, marked `needs-human`: secrets, API keys, DNS, OAuth apps, billing, production deploys.

## 5. Project rules (SKILL.md step 4)

- Start with the current Rules section and candidates from repository instructions. Ask permission before using private global instructions. Always ask the open question in step 4. Detection cannot answer it.
- Prompt for native framework features, forbidden shortcuts or dependency limits when helpful. For example, a Frappe user might require `- R1 [must] Reuse native Frappe DocTypes where they cover the requirement`. Never adopt an example by default.
- Confirm each rule's wording, `must` or `should`, optional paths and optional check command per `references/protocol.md`. Only mandatory checks run. Preserve existing IDs. Clarify whether “none” means no additions or removing existing rules.
- Show the final list and decision for explicit approval before writing. Under `## Rules` or `## 9. Rules` in `docs/rules.md`, keep exactly one plain line, `Rules decision: confirmed` for a nonempty approved list or `Rules decision: none` for an explicitly empty list. Replace any previous decision. Never infer consent from missing instructions or an unattended run.
- Return to setup. Step 7 checks the saved decision and the approved list.
