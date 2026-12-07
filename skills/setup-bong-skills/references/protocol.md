# Protocol

## Asking the user

- Workers never ask. The Orchestrator alone asks.
- Use the session's question tool if it has one (names per host: `.bong/refs/host-tools.md`).
- Per call: at most 3 questions, 2 or 3 options each, each header 12 characters or less.
- List the recommended option first; free text goes through the tool's own "Other".
- Open-ended questions go in plain chat.
- Without a question tool, or when nobody can answer: ask one numbered question in chat, or take the skill's default and log it in `docs/context.md`.

## Task list

- Mirror the work in the host task-list tool. Without one, keep a checklist in `.bong/handoffs/tasks.md`.
- The tracker label is the source of truth; it wins over the list.
- At the start of every session, rebuild the list with `python3 .bong/scripts/bong_flow.py resume --parent <N>`: one task per ticket row. Only the Orchestrator writes it.

## Ticket states

Set any state with one command: `python3 .bong/scripts/bong_tracker.py ticket-state <id> <state>`

| State | Use when |
|---|---|
| `ready-for-agent` | scoped, unblocked and verified; ready for a worker |
| `in-progress` | assigned to a worker |
| `in-review` | gate passed; independent review pending |
| `blocked` | waiting on a dependency, or released at the failure cap |
| `needs-human` | a person must act first, for example on an external step |
| `needs-grilling` | ambiguous, needs user decisions, or cannot be done without breaking a rule |
| `closed` | `close-wave` closes it after `land-ticket`; `ticket-close --verified` alone refuses an unlanded ticket |

- One workflow label at a time: `ticket-state` removes the other state labels and `needs-triage`.
- `gate-ticket` sets `in-review` on pass; `release-ticket <T> --to` sets `ready-for-agent` or `blocked`.
- A `blocked` ticket keeps its Touches lock, so overlapping tickets stay deferred.
- `finish-spec` sets `awaiting-merge` on the parent. A person merges the pull request; never you.

## Evidence files

Files are in `.bong/handoffs/`.

- `ticket-<T>-checks.json`: `{"ticket", "head_sha", "status": "pass"|"fail", "results": [{"name", "cmd", "exit", "tail"}], "gate", "dirty", "brief", "rules"}`. `brief` holds the `touches` and `verification` the gate ran under; `rules` lists the applying `must` rule ids. `tail`: at most 20 lines, failed checks only. A rule check has `name` `rule:R<n>`.
- Only a `gate-ticket` file (`"gate": true`, `"dirty": false`) counts; a direct `run-checks` file does not.
- `ticket-<T>-review.md`: line 1 is exactly `Verdict: PASS` or `Verdict: BLOCKED`; line 2 is `Head: <sha>`; line 3 is `Rules: R1 ok, R4 fail`, naming each applying `must` rule `ok` or `fail` (`Rules: none` when no rule applies). A rule id listed twice is refused.
- Evidence is valid only at the current head of `bong/ticket-<T>`; a later commit makes both files stale.
- `land-ticket` and `ticket-close --verified` refuse when a file is missing, is not a pass, is for another head, has no `Rules:` line, has a `fail` on that line, or the rules file has an error.
- `land-ticket` refuses checks that ran under other Touches or Verification than the issue has now; after `start-ticket --refresh`, the ticket passes `gate-ticket` and review again.
- A rule binds the tickets gated after it was added: `land-ticket` needs evidence for every applying `must` rule (its id on `Rules:`, and a passing `rule:<ID>` result for a `check` rule); `ticket-close --verified` needs it only for the checks file's `rules`.
- `land-ticket` rechecks Touches, then merges exactly the reviewed commit.
- `--no-evidence "<reason>"` skips that check; the reason goes in the closing comment.
- `gate-ticket` and `close-wave` skip `e2e`; run it once at the end: `python3 .bong/scripts/bong_worktree.py run-checks <N> --spec`.

## Project rules

- Format: `- R<n> [must|should] <text> | applies: <glob> | check: <command>`. `applies` and `check` are optional; no `applies` means every ticket. Checks and Verification run without a shell; wrap shell syntax as `sh -c '...'`.
- Limits: 30 rules; 160 characters of text per rule.
- Rules live in the `Rules` section of `docs/rules.md`, read from the main checkout, never a ticket branch.
- Only the user changes rules.
- Protected paths: `docs/rules.md`, `docs/principles.md`, `AGENTS.md`, `CLAUDE.md`, `.bong/config.json`, and every file under `.bong/scripts/` and `.bong/refs/`. A ticket may change one only when its Touches names that exact file (a glob does not unlock it).
- `start-ticket` returns each applying `must` rule's text for the worker brief and records Touches and Verification. If they change, `gate-ticket` and `land-ticket` refuse until `python3 .bong/scripts/bong_flow.py start-ticket <N> <T> --refresh` accepts the change. Workers never edit issues.
- `gate-ticket` runs the `check` command of each applying `must` rule; `should` rule checks do not run. A `fail` blocks `land-ticket` and `ticket-close`.
- A ticket that cannot be done without breaking a rule goes to `needs-grilling`.
- Precedence: user instruction for the task, then project rules, then `docs/design.md`, then `docs/principles.md`. A rule that names a principle's id switches that principle off.
