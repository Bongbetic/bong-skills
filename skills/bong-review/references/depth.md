# Deep review

Read this when the gate gives `review_depth` `deep`. `review_lenses` names the specialist lenses the ticket needs. When you were invoked without the gate's outputs, read `brief.review.lenses` in `.bong/handoffs/ticket-<T>-checks.json`; a brief without `review` is a standard review and this file does not apply.

Depth is set when the plan is approved: the ticket's `Review depth: deep (<lens>, ...)` line, raised by the project's `review.deep_paths` config for the paths it touches. `publish-plan` records it on the tracker as one `review-<lens>` label per lens, and `start-ticket` refuses a ticket whose issue drops a labelled lens until the user approves. It is part of `review_context`, so you never choose or lower it. A deep review adds lenses. It does not replace the standard lenses (Spec, Rules, Craft, Design), the Touches and scope checks, or the commit-bound header, and the review is still yours alone: one file, one verdict.

## How a deep review runs

1. Do the standard review first (SKILL steps 3 and 4).
2. Apply each lens in `review_lenses`:
   - With host subagents: one independent subagent per lens, run at the same time. Give each the parent and ticket IDs, the ticket worktree path, the diff command (`git diff bong/spec-<N>...bong/ticket-<T>`), `brief.body`, and the text of its lens section below pasted into the prompt (a subagent cannot resolve this file's relative path). It reports findings in the three classes below with `file:line`, and writes no file.
   - Without subagents: apply the lenses yourself one after another, each as a separate pass over the whole diff, before you merge.
3. Merge every finding into your one review file. Two findings with the same cause at the same `file:line` are one finding that names each lens that raised it. Keep each finding in its class: a specialist Blocker stays a Blocker.
4. A lens is `fail` when it has at least one Blocker, else `ok`. Any `fail` makes the verdict `Verdict: BLOCKED`. An Uncertain item never makes a lens fail.

A specialist Blocker needs what every Blocker needs: `file:line`, the criterion, rule, principle or lens it breaks, and the smallest fix.

## Lens line

A deep review has a fifth header line, `Lenses:`, right after `Context:`:

```
Verdict: PASS
Head: <head_sha>
Rules: R1 ok
Context: <review_context>
Lenses: security ok, data ok
```

List every lens in `review_lenses`, each `ok` or `fail`, separated by commas. `land-ticket`, `close-wave` and `ticket-close --verified` refuse a deep ticket's review when this line is missing or malformed, when a required lens is absent, or when any lens is `fail`, whatever the verdict line says. A standard review needs no fifth line; one there is ignored.

## Lenses

### security

Authentication, authorization, sessions, secrets and untrusted input. Blockers:
- A route, handler, query, job or file reachable without the authentication its siblings have, or an authorization check on the wrong subject (signed in, but not the owner of the record, not in the tenant, not the role).
- A client-supplied identity, role, tenant, price or permission flag trusted on the server.
- Untrusted input reaching SQL, a shell, a file path, a template, HTML, a redirect URL or a deserializer without parameters, escaping or an allow-list.
- A secret, token or password in code, a committed fixture, a log line, an error message or a URL; a credential compared with non-constant-time equality.
- A session or token without expiry, not revoked on logout or password change, or made with a non-cryptographic random source.
- Hand-made cryptography, a fast hash (MD5, SHA-1, plain SHA-256) for passwords, or TLS verification turned off.
- A new permission boundary without a test where the wrong user is refused.

### data

Schema and data migrations, backfills, deletion of data and integrity. Blockers:
- A migration with no way back: no down migration where the project writes them, or no stated rollback.
- A destructive step that running code still depends on: a dropped or renamed column or table, a type narrowed so values truncate, `NOT NULL` added to existing rows without a default or backfill. Expand first, switch the code, contract later.
- Code and migration order where the deployed code breaks before or after the migration runs.
- A lock-heavy change on a large table (an index built without the database's online option, a backfill in one transaction).
- A delete without its scope (missing `WHERE`, tenant or owner filter), a cascade that removes more than the ticket intends, a hard delete where the project soft-deletes, or no audit record where the spec asks for one.
- A uniqueness or reference the code relies on with no constraint, or a read-modify-write without a transaction or lock.
- No test that runs the migration on a database that already has rows, or a deletion test that does not assert what must remain.

### api

Public contracts: HTTP or RPC endpoints, library exports, CLI commands and flags, events and file formats that other systems read. Blockers:
- A removed or renamed endpoint, field, export, flag or enum value; a changed type, unit, default, nullability, error code, ordering or pagination rule that clients rely on.
- A new required request field or a stricter validation on an existing contract without a new version, where the project promises compatibility.
- A schema or contract document (OpenAPI, type definitions, CLI help, changelog) not updated with the code, or no version bump where the project versions its API.
- An error response that leaks internals (stack traces, SQL, file paths).
- No contract test for the changed shape, or none showing an old client still works when compatibility is promised.

### money

Prices, payments, billing, balances, payouts and refunds. Blockers:
- Amounts in floating point, or not in integer minor units or a decimal type; rounding that is implicit or differs from the documented rule; a missing or mixed currency.
- A charge, payout or refund that a retry, a redelivered webhook or a double submit can repeat: no idempotency key, or none passed to the payment provider.
- A balance update without a transaction or with a lost-update race; no ledger or audit entry where the project keeps one.
- A price, total, discount or tax taken from the client, or computed in two places that can disagree.
- A provider webhook accepted without its signature check.
- No test for rounding at the boundaries, a repeated request, and a partial refund where the ticket touches them.

## Uncertain

Every review, standard or deep, may list `Uncertain:` items below Suggestions: things you could not confirm either way, such as behaviour that depends on production data size, an external provider or a document you cannot read. Each item says what would settle it: a command, a document or a person. Uncertain items never block, are never reported as Blockers and never make a lens fail. When a command you can run would settle it, run it instead and report the result as a Blocker, a Suggestion or nothing.
