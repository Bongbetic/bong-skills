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
- **P8 Atomic state:** Check preconditions and apply writes in one transaction or critical section. Across systems, make retries idempotent and handle partial success.
- **P9 Compatibility and migrations:** No breaking change to a public contract or stored data without a ticket naming it. Migrations are reversible or have a rollback.
- **P10 Concurrency:** Shared mutable state has one owner or a lock. Assume concurrent callers unless code proves otherwise.

## Change discipline and agent conduct

- **P11 YAGNI:** Implement only the requested behavior. Remove unused code you introduce. Skip speculative options, extension points and unrelated cleanup.
- **P12 Agent conduct:** Resolve routine, reversible choices from evidence. Seek user approval for consequential ambiguity or destructive or irreversible actions. Workers escalate through the Orchestrator and never ask the user directly.

## Simplicity and design

- **P13 Dependencies:** Look for a native framework feature, existing project code or standard library solution first. For a new dependency, name the unmet need, explain why existing options fall short and pin its version.
- **P14 DRY:** Search for an existing implementation before adding a function. Keep each business rule, validation and calculation in one place. Reuse or extend its owner. Keep unrelated rules separate even when they look alike.
- **P15 Pure core:** Keep business rules free of I/O and hidden globals. Push databases, network, files and UI to thin shells.
- **P16 KISS and cohesion:** Choose the simplest design that meets the requirements. Give each function one clear job and a name that describes it. Prefer direct calls, guard clauses and readable steps. Remove needless wrappers, flags and nesting.
- **P17 Working changes:** Deliver complete, tested behavior. Add a layer only when it isolates a real source of complexity. No placeholder code or TODOs in place of required behavior.
- **P18 Efficiency:** Bound large reads and avoid repeated queries or copies. Measure before adding caches, concurrency or other performance complexity.

## Debuggability and robustness

- **P19 Reproducible failures:** Keep the path from input to failure easy to trace. Control time, randomness and external calls in tests where they affect behavior. Preserve the original cause when adding error context.
- **P20 Boundary observability:** Log structured context (operation, ID, duration, outcome) at external calls and failures. No debug prints.
- **P21 Evidence-first debugging:** Reproduce with a failing check, find root cause, fix it at its owner, keep the regression test, drop debug code.
- **P22 Edge cases:** Handle empty collections, nulls, zero and negative numbers, limits, encodings, timezones.
- **P23 Cleanup and bounds:** Release files, sockets, connections, subprocesses on every path. Set timeouts, cancellation, batch and page limits, backoff.

## Testing and verification

- **P24 TDD:** For logic and fixes: failing test first, minimal code to pass, then refactor, tests green.
- **P25 Behavior, not mocks:** Assert observable outcomes, boundaries and failures with literal values. Never mock the unit under test or weaken assertions.
- **P26 Never silence checks:** Fix root causes of lint, type, security and coverage failures. No suppressions or type escapes; document real false positives inline.
- **P27 Honest verification:** Bind approvals and results to the exact revision, acceptance criteria and rules. After final edits, run the stage's configured checks, ticket Verification and applicable mandatory rule checks. Run end-to-end checks at spec completion. Report commands, results and omissions.
