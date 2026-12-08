---
name: bong-triage
description: Use when open issues have no workflow label or carry needs-triage or needs-grilling, or the user asks to sort, clarify or ready the issue queue.
---

1. Run `python3 .bong/scripts/bong_flow.py preflight --need 2`. On a missing script or `fail`, stop; tell the user to run `setup-bong-skills`.
2. Run `python3 .bong/scripts/bong_tracker.py list-triage`. An open issue with no workflow label is untriaged. The tracker or people apply `needs-triage`, not this pack; `ticket-state` clears it.
3. Mirror the steps in the host task-list tool, else `.bong/handoffs/tasks.md`; one task per issue.
4. Research first: read `python3 .bong/scripts/bong_tracker.py ticket-view <T> --full`, `docs/context.md`, `docs/rules.md`. Dispatch the read-only Researcher for modules, callers, tests and likely `Touches:`. Libraries: `.bong/refs/context7.md`. Check open issues for duplicates and missing `Blocked by:`.
5. Give each issue one outcome:
   - Duplicate or obsolete: show the user the duplicate issue or commit and ask. Never close a ticket without the user's confirmation. After yes: `python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --no-evidence "duplicate of #<M>"`.
   - Ambiguous: `python3 .bong/scripts/bong_tracker.py ticket-state <T> needs-grilling`. Ask open decisions through the host question tool (`.bong/refs/protocol.md`), one cluster per call, recommended option first. Record settled decisions in `docs/context.md`; reclassify when answered.
   - Needs a person (secrets, cloud accounts, billing, OAuth apps, DNS, production cutover, prototype approval): `python3 .bong/scripts/bong_tracker.py ticket-state <T> needs-human`. Write numbered steps and a check command to a `.bong/handoffs/` file; post it: `python3 .bong/scripts/bong_tracker.py ticket-comment <T> --body-file <file>`.
   - Ready, only when all six hold: one goal with `Scope` and `Out of Scope`; no open design or product decision; external APIs verified; `Touches:` declared; every `Blocked by:` declared (`Parent: #N` in a spec); binary `Acceptance Criteria` (`- [ ]`) and exact `Verification`. Write the body with `Parent:`, `Blocked by:`, `Touches:`, `Verification:` lines, then `**Scope**`, `**Out of Scope**`, `**Acceptance Criteria**` to a `.bong/handoffs/` file and run `python3 .bong/scripts/bong_tracker.py ticket-edit <T> --body-file <file>`. Then `python3 .bong/scripts/bong_tracker.py ticket-state <T> ready-for-agent`.
6. Once every issue has an outcome, report each one's next action: `bong-orchestrate` for ready tickets under a parent spec, `bong-plan` for work needing a spec first. A ready issue with no `Parent:` is a Trivial or Focused change: make it directly (`AGENTS.md`, Scale Gate). After the user confirms, close it: `python3 .bong/scripts/bong_tracker.py ticket-close <T> --verified --no-evidence "fixed in <sha>"`.
