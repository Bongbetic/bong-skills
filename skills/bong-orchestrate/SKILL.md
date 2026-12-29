---
name: bong-orchestrate
description: Use when an accepted plan should be built, resumed, checked for status, or finished with a merge or pull request.
---

# bong-orchestrate

`<scripts>` is the `setup-bong-skills/scripts` folder beside this skill's folder. Details: `protocol.md`, `trust-model.md`.

## Ask the user

One plan approval covers local steps. Ask only to accept a changed plan; once, to push and open the pull request; and before deleting data, spending money, using credentials or going outside the approved scope. A person merges finished work.

## Steps

1. Run `python3 <scripts>/bong_build.py status --compact` (or `resume`). Follow `next`; show `warnings`. After a merge, pause on any `session_hint`: show it so the user can resume in a new chat. Build straight through only if the user asked for it; then run `next`.
2. Launch agents with your harness's own subagent tool (or a fresh session of the same harness from a temporary folder outside all checkouts). Fresh workers get only `brief_file` (or exact inline `brief`). On tries 1–2 with `worker_resumable`, resume via `delta_file`; fresh on try 3/switch. Reviewers are always fresh.
3. Pass reviewer JSON via `--result` (`-` stdin). Always pass `--advance` on `green`/`review`/`finish` (`--no-advance` overrides). Every `begin` while another attempt is open needs `--parallel N`, and only for disjoint literal Touches.
4. Never write tests, code, or reviews yourself; do not fix a worker's folder by hand: send it back. Never clean up harness metadata. Never clean, restore, or reset the user's main checkout yourself. Stop on drift or `DESIGN_CHANGED`.
5. Confirmation flags (`--confirm`, `--failure-confirmed`, `--main-changed-by-me`, `--deliver-with-findings`, `--push-approved`, `--approve`) require: showed output, asked, and they said yes. `--deliver-with-findings` only for legacy plans.
6. On stall/stop, offer the ticket's `options` (diagnose, continue, amend, abandon) with your harness's own question tool, else as a numbered list; recommend one, never pick. If a criterion contradicts its quoted source or is wrong, show the user the conflict; once they agree, fix the plan text, run `abandon <t> --confirm`, and accept the revised plan. Use `design-lint`, `reverify`, `red <t> --redo`.
7. After `finish`, hand `checks.release` to `bong-release`. Offer `gc` or `references/learn.md`.
