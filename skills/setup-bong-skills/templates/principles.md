# Principles

Generic. A project rule in `docs/rules.md` outranks these and can switch one off by id.

Priority order: Security; Correctness and data integrity; Change discipline and agent conduct; Simplicity and design; Debuggability and robustness; Testing and verification.

## Security

- **P1 Server-side enforcement:** Enforce authn and authz server-side on every object access, least privilege. Client checks are UX only.
- **P2 Safe primitives:** Use parameterized queries, escaping, safe paths, vetted crypto or auth libraries.
- **P3 Secret containment:** Load secrets only from approved env or secret managers. Keep secrets and PII out of source, git, logs, errors, tests.

## Correctness and data integrity

- **P4 Crash early:** Check preconditions and invariants at entry points; fail at the source.
- **P5 Validate at boundaries:** Validate untrusted input, payloads, uploads and config. Skip checks types already prove.
- **P6 Actionable errors:** Errors name operation, identifier (no secrets) and cause. Never swallow them or fall back silently.
- **P7 Explicit states:** Encode states, transitions and units in types or constraints, not loose flags or magic strings.
- **P8 Atomic state:** Check preconditions before mutating; wrap multi-record changes in transactions; make retries idempotent.
- **P9 Compatibility and migrations:** No breaking change to a public contract or stored data without a ticket naming it. Migrations are reversible or have a rollback.
- **P10 Concurrency:** Shared mutable state has one owner or a lock. Assume concurrent callers unless code proves otherwise.

## Change discipline and agent conduct

- **P11 Change discipline:** Do only what the ticket asks; nothing speculative. Touch only what the change needs; remove only orphans you made.
- **P12 Agent conduct:** Stop and ask when unclear or two readings exist. Never run destructive or irreversible commands (data deletion, force-push, production changes) without the user.

## Simplicity and design

- **P13 Dependencies:** Reuse existing modules and standard library first. A new dependency needs a stated reason and a pinned version; prefer what the project uses.
- **P14 DRY knowledge:** One definition per constant, schema, rule and error contract. Tolerate small duplication until a third use.
- **P15 Pure core:** Keep business rules free of I/O and hidden globals. Push databases, network, files and UI to thin shells.
- **P16 Deep modules:** Hide logic behind small, stable interfaces, not pass-through wrappers. Prefer guard clauses.
- **P17 Reversible slices:** Keep vendors and storage behind narrow adapters. Ship working end-to-end slices, not stubs or TODOs.
- **P18 Resource and memory efficiency:** Minimize memory and compute in every language: avoid unnecessary allocations, copies and N+1 work; stream or bound large data; choose efficient data structures and algorithms without sacrificing security or correctness.

## Debuggability and robustness

- **P19 Deterministic logic:** Inject clocks, randomness and clients at boundaries so bugs reproduce.
- **P20 Boundary observability:** Log structured context (operation, ID, duration, outcome) at external calls and failures. No debug prints.
- **P21 Evidence-first debugging:** Reproduce with a failing check, find root cause, fix it at its owner, keep the regression test, drop debug code.
- **P22 Edge cases:** Handle empty collections, nulls, zero and negative numbers, limits, encodings, timezones.
- **P23 Cleanup and bounds:** Release files, sockets, connections, subprocesses on every path. Set timeouts, cancellation, batch and page limits, backoff.

## Testing and verification

- **P24 TDD:** For logic and fixes: failing test first, minimal code to pass, then refactor, tests green.
- **P25 Behavior, not mocks:** Assert observable outcomes, boundaries and failures with literal values. Never mock the unit under test or weaken assertions.
- **P26 Never silence checks:** Fix root causes of lint, type, security and coverage failures. No suppressions or type escapes; document real false positives inline.
- **P27 Honest verification:** After final edits, run every check in `.bong/config.json` (`checks`), the only home of check commands. Report commands, results and gaps.
