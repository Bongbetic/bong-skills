# Principles

Generic defaults; `docs/rules.md` outranks these and can disable rules by ID. Order: Security > Correctness > Change discipline > Simplicity > Robustness > Testing.

## Security
- **P1 Server-side enforcement:** Authn/authz server-side per object, least privilege.
- **P2 Safe primitives:** Parameterized queries, escaping, safe paths, vetted crypto/auth.
- **P3 Secret containment:** Secrets from env/managers; no secrets/PII in code, git, logs, tests.

## Correctness and data integrity
- **P4 Crash early:** Check preconditions at entry; fail at source.
- **P5 Validate at boundaries:** Validate untrusted input, payloads, config.
- **P6 Actionable errors:** Name operation, ID (no secrets), cause; never swallow errors.
- **P7 Explicit states:** Encode states and units in types/constraints.
- **P8 Atomic state:** One transaction/lock; idempotent retries.
- **P9 Compatibility and migrations:** Ticket breaking changes; reversible migrations or rollback.
- **P10 Concurrency:** One owner or lock for shared mutable state.

## Change discipline and agent conduct
- **P11 YAGNI:** Only requested behavior; remove unused code you introduce.
- **P12 Agent conduct:** Resolve routine choices from evidence; ask on destructive/ambiguous work. Workers escalate via Orchestrator.

## Simplicity and design
- **P13 Dependencies:** Prefer stdlib/native/existing code; justify and pin new deps.
- **P14 DRY:** Reuse existing owners; one place per rule.
- **P15 Pure core:** Logic free of I/O; thin I/O shells.
- **P16 KISS:** Simplest cohesive design; guard clauses, no needless wrappers.
- **P17 Working changes:** Complete, tested behavior; no stubs or TODOs.
- **P18 Efficiency:** Bound reads/queries; measure before optimizing.

## Debuggability and robustness
- **P19 Reproducible failures:** Control time, randomness, external calls; preserve cause.
- **P20 Boundary observability:** Structured context at external calls/failures; no debug prints.
- **P21 Evidence-first debugging:** Reproduce, fix root cause, keep regression test.
- **P22 Edge cases:** Handle empty, null, zero, negative, limits, encodings, timezones.
- **P23 Cleanup and bounds:** Release resources; timeouts, limits, backoff.

## Testing and verification
- **P24 TDD:** Failing test first, minimal fix, refactor, green.
- **P25 Behavior, not mocks:** Assert observable outcomes and boundaries; never weaken tests.
- **P26 Never silence checks:** Fix root causes; document real false positives inline.
- **P27 Honest verification:** Bind results to exact revision/criteria; report omissions.
