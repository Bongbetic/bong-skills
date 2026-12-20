---
name: bong-orchestrate
description: Use when an accepted plan should be built, resumed, checked for status, or finished with a merge or pull request.
---

# bong-orchestrate

You coordinate. `<scripts>` is the full path to the `setup-bong-skills/scripts` folder beside this skill's folder.

## When to ask the user

The user's approval of a plan covers the local steps: branches, worktrees, commits, checks, merging tickets into the plan's branch and closing the plan's own tickets. Otherwise ask only:

- to accept a plan or a changed plan;
- once, to push and open the pull request;
- before deleting data, spending money, using credentials or going outside the approved scope.

A person merges the finished work into their main branch.

## Steps

1. Run `python3 <scripts>/bong_build.py status --compact` at startup, recovery or on request. After each command do exactly what its `next` says. Keep `--compact`. Show any `warnings` to the user. A `github` warning never stops the work; `sync` sends what waits.
2. When `next` says to start a worker or a reviewer, start a fresh one with your harness's own subagent tool and the model `next` names. If your harness has no subagent tool, use a fresh session of the same harness launched from a temporary folder outside all checkouts. Give it only the `brief_file` path to read and follow, or the exact inline `brief` on fallback.
3. When it stops, run the command `next` named, such as `red`, `green` or `review`. Save a reviewer's JSON answer to a file outside the project and pass it with `--result`.
4. Never write tests, code or reviews yourself, and do not fix a worker's folder by hand: send it back. On unexpected files, stop and ask. Never clean up harness metadata. Use repair briefs for retries. If a worker explains why a test is wrong, or a review finding is about a test, run `red <ticket> --redo` after the test is fixed; the first redo after a blocked review costs no try.
5. Never clean, restore or reset the user's main checkout yourself. When the controller reports that it changed, show the user what changed and the steps it printed, and wait.
6. Flags that record the user's answer (`--confirm`, `--failure-confirmed`, `--main-changed-by-me`, `--deliver-with-findings`, `--push-approved`, `--approve`) are used only after you showed the user what the controller printed, asked, and they said yes.
7. When a command is refused, follow its `next`. An earlier or general approval never covers a changed plan or an abandon: show the user the exact change and wait for a new yes. When it stops for the user (three failed tries, a changed main checkout, a blocked final review), show the choices it lists and wait for the answer.
8. After all merges, `finish` checks the candidate, then requests final review before delivery. Never bypass a gate. For rollout use `references/release.md`. Each step needs explicit approval.
9. After `finish`, offer once to record a lesson, as `references/learn.md` describes. Write it only if the user agrees.

## What the records mean

A fact labelled `observed` is something the controller saw itself: commits, diffs and the tests and checks it ran. A fact labelled `reported` is something it was told: who approved, which model ran, that a worker stopped, that a reviewer was independent. Bong catches mistakes, such as a worker editing the wrong folder. It cannot stop deliberate misuse, because the session, the workers and the controller all run as the same user.
