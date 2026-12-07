# Protocol

## Asking the user

- Workers never ask. The Orchestrator alone asks.
- If the session's tool list has a question tool, use it. Tool names per host: `.bong/refs/host-tools.md`.
- Per call: at most 3 questions, 2 or 3 options each, each header 12 characters or less.
- List the recommended or detected option first. Free text goes through the tool's own "Other" choice.
- Open-ended questions (for example product journeys or domain invariants) go in plain chat.
- No question tool, or nobody can answer (non-interactive run): ask one numbered question in chat, or use the default the skill states and log it in `docs/context.md`.

## Task list

- If the session has a host task-list tool, mirror the work in it. If not, keep a checklist in `.bong/handoffs/tasks.md`.
- The tracker label is the source of truth. When the list and a label disagree, the label wins.
- At the start of every session, rebuild the list: `python3 .bong/scripts/bong_flow.py resume --parent <N>`. Make one task per ticket row.
- Only the Orchestrator writes the task list. Workers do not touch it.

## Ticket states

Set any workflow state with one command: `python3 .bong/scripts/bong_tracker.py ticket-state <id> <state>`

| State | Use when |
|---|---|
| `ready-for-agent` | the ticket is scoped, unblocked and verified; ready for a worker |
| `in-progress` | the ticket is assigned to a worker |
| `in-review` | the gate passed; independent review is pending |
| `blocked` | waiting on a dependency, or released after the failure cap |
| `needs-human` | a human-in-the-loop step is required, for example an external action |
| `needs-grilling` | ambiguous, needs user decisions, or cannot be done without breaking a rule |
| `closed` | not set by `ticket-state`: run `python3 .bong/scripts/bong_tracker.py ticket-close <id> --verified` once both evidence files pass |

- One workflow label at a time. `ticket-state` removes the other state labels and `needs-triage` in the same edit.
- Flow commands set states too: `gate-ticket` sets `in-review` on pass; `release-ticket <T> --to` sets `ready-for-agent` or `blocked`.
- A `blocked` ticket keeps its Touches lock: an overlapping ticket stays deferred.
- `finish-spec` sets `awaiting-merge` on the parent spec issue. A person merges the pull request. Never merge it yourself.

## Evidence files

Both files live in `.bong/handoffs/`.

- `ticket-<T>-checks.json`: `{"ticket", "head_sha", "status": "pass"|"fail", "results": [{"name", "cmd", "exit", "tail"}], "gate", "dirty"}`. `tail` holds at most 20 lines, failed checks only. A rule check has `name` `rule:R<n>`.
- Only a `gate-ticket` file (`"gate": true`, `"dirty": false`) counts. A direct `run-checks` file does not, for `land-ticket` or `ticket-close`.
- `ticket-<T>-review.md`: line 1 is exactly `Verdict: PASS` or `Verdict: BLOCKED`; line 2 is `Head: <sha>`; line 3 is `Rules: R1 ok, R4 fail`, naming each applying `must` rule `ok` or `fail` (`Rules: none` when no rule applies). A rule id listed twice is refused.
- Evidence is valid only for the current head commit of `bong/ticket-<T>`. Any later commit makes both files stale.
- `land-ticket` and `ticket-close --verified` refuse when a file is missing, is not a pass, is for another head, has no `Rules:` line, or has a `fail` on that line. They also refuse on a rules-file error and, for applying `must` rules, on a rule id missing from `Rules:` or a `check` rule with no passing `rule:<ID>` result.
- `land-ticket` rechecks Touches, then merges exactly the reviewed commit.
- `--no-evidence "<reason>"` skips that check; the reason goes in the closing comment.
- `gate-ticket` and `close-wave` skip `e2e`; run it once at the end: `python3 .bong/scripts/bong_worktree.py run-checks <N> --spec`.

## Project rules

- Format: `- R<n> [must|should] <text> | applies: <glob> | check: <command>`. `applies` and `check` are optional. No `applies` means every ticket. Checks and Verification run without a shell; wrap shell syntax as `sh -c '...'`.
- Limits: 30 rules; 160 characters of text per rule.
- Rules live in the `Rules` section of `docs/rules.md`. Run the scripts and read the rules from the main checkout, never a ticket branch.
- Only the user changes rules.
- Protected paths: `docs/rules.md`, `docs/principles.md`, `AGENTS.md`, `CLAUDE.md`, `.bong/config.json`, and every file under `.bong/scripts/` and `.bong/refs/`. A ticket may change one only when its Touches names that exact file; a glob does not unlock it.
- `start-ticket` returns the text of each applying `must` rule; the Orchestrator pastes it into the worker brief. It records Touches and Verification. If they change, `gate-ticket` and `land-ticket` refuse until the Orchestrator accepts the change with `python3 .bong/scripts/bong_flow.py start-ticket <N> <T> --refresh`. Workers never edit issues.
- `gate-ticket` runs each applying rule's `check` command. A `fail` blocks `land-ticket` and `ticket-close`.
- A ticket that cannot be done without breaking a rule goes to `needs-grilling`.
- Precedence: user instruction for the task, then project rules, then `docs/design.md`, then `docs/principles.md`. A rule that names a principle's id switches that principle off.
