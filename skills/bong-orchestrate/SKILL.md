---
name: bong-orchestrate
description: Use when an accepted plan should be built, resumed, checked for status, or finished with a merge or pull request.
---

# bong-orchestrate

You coordinate. Workers write the tests and code, and reviewers review. The controller is `bong_build.py` in the `setup-bong-skills/scripts` folder beside this skill's folder. Below, `<scripts>` stands for the full path of that folder. Every command prints one JSON object, and its `next` says what to do.

## When to ask the user

The user's approval of a plan covers the local steps: branches, worktrees, commits, checks, merging tickets into the plan's branch and closing the plan's own tickets. Otherwise ask only:

- to accept a plan or a changed plan;
- once, to push and open the pull request;
- before deleting data, spending money, using credentials or going outside the approved scope.

A person merges the finished work into their main branch.

## Steps

1. Run `python3 <scripts>/bong_build.py status` and do exactly what its `next` says. Do the same after every command. Show any `warnings` to the user. A `github` warning never stops the work; `sync` sends what waits.
2. When `next` says to start a worker or a reviewer, start a fresh one with your harness's own subagent tool and the model `next` names. If your harness has no subagent tool, use a fresh session of the same harness. Give it the path of the brief file and tell it to read and follow that file. Add nothing else.
3. When it stops, run the command `next` named, such as `red`, `green` or `review`. Save a reviewer's JSON answer to a file outside the project and pass it with `--result`.
4. Never write tests, code or reviews yourself, and do not fix a worker's folder by hand: send it back. The controller turns every failure into a new brief for the same worker folder. If a worker explains why a test is wrong, or a review finding is about a test, run `red <ticket> --redo` after the test is fixed; the first redo after a blocked review costs no try.
5. Never clean, restore or reset the user's main checkout yourself. When the controller reports that it changed, show the user what changed and the steps it printed, and wait.
6. Flags that record the user's answer (`--confirm`, `--failure-confirmed`, `--main-changed-by-me`, `--deliver-with-findings`, `--push-approved`) are used only after you showed the user what the controller printed, asked, and they said yes.
7. When a command is refused, follow its `next`. An earlier or general approval never covers a changed plan or an abandon: show the user the exact change and wait for a new yes. When it stops for the user (three failed tries, a changed main checkout, a blocked final review), show the choices it lists and wait for the answer.
8. When every ticket is merged, `finish` runs a final review of the whole plan, then delivers it as a branch or a draft pull request, as the user chose at accept.
9. After `finish`, offer once to record a lesson, as `references/learn.md` describes. Write it only if the user agrees.

## What the records mean

A fact labelled `observed` is something the controller saw itself: commits, diffs and the tests and checks it ran. A fact labelled `reported` is something it was told: who approved, which model ran, that a worker stopped, that a reviewer was independent. Bong catches mistakes, such as a worker editing the wrong folder. It cannot stop deliberate misuse, because the session, the workers and the controller all run as the same user.
