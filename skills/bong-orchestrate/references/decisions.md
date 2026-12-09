# Resuming decisions and publication

Open and answer through `.bong/refs/human-decisions.md`.

For an external `needs-human` step, ask the user to perform the steps and confirm completion, and run the check. Then run `ticket-close <T> --verified --no-evidence "<what the user did>"`. It refuses with a `decision` object: key `human-<T>`, a revision the script computes from the ticket's number, title and body, and the `parent` to open it under. Open that decision with its fields unchanged, ask the user whether to close the ticket, record the answer, and rerun the close only on `approve`. An edit to the ticket after the approval voids it. Keep credentials out of decision records.

Review depth is approved with the plan, and `publish-plan` records it as one `review-<lens>` label per lens. When `start-ticket` or `gate-ticket` fails with stage `review-depth`, never send it to a worker. An unreadable `Review depth:` line: show the user the `reason` and fix the line with their answer (`ticket-edit`, then `start-ticket <N> <T> --refresh`). A start (the first one included) or a refresh that would drop a labelled or recorded lens comes with a `decision` object, key `review-depth-<T>`: restore the issue's line or the config entry, or open that decision with its `key`, `revision` and `question` unchanged, ask the user, record the answer, and rerun the same `start-ticket` command only on `approve`. It then removes the dropped lenses' labels itself; never remove a `review-<lens>` label yourself (`ticket-label` refuses). A lowered depth then needs a new gate and review.

## Publish

1. When every child is closed, prune finished detail from `docs/context.md` (keep architecture, ADRs and gotchas). If the spec taught something meaningful that no lesson covers yet, run the learn step once (`references/learn.md`). Commit changes in `.bong/worktrees/spec-<N>`. Run `python3 .bong/scripts/bong_worktree.py run-checks <N> --spec` (including e2e). Pass the spec's End-to-End Verification with `--cmd` if it differs from configured checks or all checks are `none`. Fix failures on the spec branch or make tickets. On resume, reuse clean passing evidence only when the head and required commands still match.
2. Run `python3 .bong/scripts/bong_tracker.py finish-spec <N> --dry-run` with the desired publication options. Inspect its planned PR and any `warnings`, and use the returned `approval.key`, `approval.revision` and `approval.question` unchanged. Verify that `approval.head_sha` is the reviewed, checked commit. Open the decision and record an answer as above.
3. On a matching approval, run `python3 .bong/scripts/bong_tracker.py finish-spec <N> --approval <revision>` with the same publication options. It pushes the approved commit, opens the PR and labels the parent `awaiting-merge`. If it refuses or the inputs changed, preview again and handle the resulting decision before any publish.

## Recover native workers

Every dispatch has one durable record, `.bong/handoffs/ticket-<T>-dispatch-<run_id>.json` in the main checkout. In Herdr mode `spawn` writes it (`references/herdr.md`). For a host subagent (subagent mode, or a reviewer subagent in any mode; in `herdr` mode only without `roles.reviewer`), write it as soon as the host returns an ID (`--role reviewer` for a review subagent). It refuses, and writes nothing, in two cases; stop that subagent when it does: `--role reviewer` in `herdr` mode with `roles.reviewer` set (that review runs only in a `spawn reviewer` pane, and `land-ticket` refuses a review without one), and `--role worker` for a ticket at the human-escalation point without the user's recorded answer (`references/escalation.md`, Human escalation).

```bash
python3 .bong/scripts/bong_herdr.py record-host-run <T> --role worker --host-run-id <id> --cwd <worktree_path>
```

Add `--reported-model <model>` only when the subagent itself said which model it runs; it is stored as `effective.reported_model`, not verified, and `effective.model` stays `unverified`. Never pass the configured model there. On timeout or resume, find the ticket's latest `ticket-<T>-dispatch-*.json` and recover that attempt and wait or inspect its result through the host when supported. In single mode inspect the worktree and prior handoff before continuing. If a handle is missing, reconcile host state and the worktree. A clean tree alone cannot establish that its writer stopped. When ownership is uncertain, pause for user intervention before retrying or gating. Herdr mode follows `references/herdr.md`.
