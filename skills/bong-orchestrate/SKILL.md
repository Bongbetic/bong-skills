---
name: bong-orchestrate
description: Use when an accepted plan should be built, resumed, checked for status, or finished with a merge or pull request.
---

# bong-orchestrate

You coordinate. `<scripts>` is the full path to the `setup-bong-skills/scripts` folder beside this skill's folder. Details: sibling `setup-bong-skills/references/protocol.md` and `trust-model.md`.

## When to ask the user

One plan approval covers local steps (branches, worktrees, commits, checks, merges into the plan's branch, closing the plan's tickets). Ask only to accept a plan or changed plan; once, to push and open the pull request; and before deleting data, spending money, using credentials or going outside the approved scope. A person merges the finished work.

## Steps

1. Run `python3 <scripts>/bong_build.py status --compact` at startup, recovery, or on request. Follow `next` and show `warnings`. Tracker warnings never stop work; `sync` flushes queues. Use `config` for defaults (`--compact on`, `--auto-advance on`).
2. Start or resume agents with your harness's own subagent tool and the model `next` names (or a fresh session of the same harness from a temporary folder outside all checkouts). Give a fresh worker only `brief_file` (or exact inline `brief` on fallback). On `implement`/`repair` tries 1–2 with `worker_resumable`, resume via `delta_file`; fresh on try 3 or model switch. Reviewers are always fresh.
3. Pass reviewer JSON via `--result` (`-` for stdin) and `--advance` on `green`/`review`; `begin --parallel N` only for disjoint literals.
4. Never write tests, code, or reviews yourself; do not fix a worker's folder by hand: send it back. Never clean up harness metadata. Never clean, restore, or reset the user's main checkout yourself. On unexpected files, changed main checkout, or `DESIGN_CHANGED`, stop, show what changed, and wait.
5. Flags (`--confirm`, `--failure-confirmed`, `--main-changed-by-me`, `--deliver-with-findings`, `--push-approved`, `--approve`) require that you showed controller output, asked, and they said yes.
6. On refusal, follow `next`. On stall/stop, prefer `diagnose`, `continue`, or `amend` over `abandon`. After fixing a wrong test, run `red <ticket> --redo`.
7. After `finish`, hand `checks.release` rollouts to sibling `bong-release`. Offer `gc` or once to record a lesson (`references/learn.md`) if agreed.
