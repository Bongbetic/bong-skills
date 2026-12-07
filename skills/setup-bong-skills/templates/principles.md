# Engineering Principles

Priority order on conflict: **1. Security**, **2. Correctness & data integrity**, **3. Simplicity & local consistency**, **4. Style**.

## 1. Pragmatic Design & Simplicity

- **DRY knowledge, not coincidental code:** Every constant, schema, business rule, and error contract has one authoritative definition. Derive secondary types or docs instead of hand-copying. Tolerate small incidental duplication until a third real use reveals the true shared abstraction.
- **Orthogonality & functional core:** Keep business rules pure (inputs in, outputs out, zero hidden globals or I/O). Push databases, network calls, filesystem access, and UI to thin outer shells so changes in one area do not ripple through unrelated modules.
- **Deep modules & flat control flow:** Hide non-trivial logic behind small, stable interfaces instead of thin pass-through wrappers. Prefer guard clauses and early returns over deep nesting.
- **Reversibility & tracer bullets:** Keep external vendors and storage behind narrow adapters. Deliver working end-to-end vertical slices rather than disconnected stubs or `TODO` placeholders.
- **Search before writing:** Check existing project modules, dependencies, and standard library before adding new helpers.

## 2. Correctness, Errors & Design by Contract

- **Crash early, fail loud:** Check preconditions and invariants at entry points so corrupt state fails at the source.
- **Validate at trust boundaries:** Validate untrusted user inputs, API payloads, uploads, and environment config before use. Skip redundant defensive checks for internal invariants the type system already proves.
- **Actionable errors:** Every raised or logged error must state what operation failed, the relevant identifier or input shape (never secrets), and the underlying cause. Never swallow errors or hide failures behind silent fallback defaults.
- **Explicit valid states:** Encode domain states, transitions, and units in types, schemas, or database constraints rather than loose flags or magic strings.
- **Atomic / safe multi-step state:** Validate all preconditions before mutating state; wrap multi-record DB changes in transactions; handle retries idempotently.

## 3. Debuggability & Robustness

- **Deterministic logic:** Inject clocks, randomness, and external clients at boundaries so tests and debugging reproduce reliably.
- **Boundary observability:** Log structured context (operation, entity ID, duration, outcome) at external calls, state transitions, and failure boundaries without committing noisy debug prints.
- **Evidence-first debugging:** Reproduce the bug with a failing check, inspect actual logs/state/inputs, isolate root cause, apply the minimal fix at the owning layer, keep the regression test, and remove temporary instrumentation.
- **Edge cases:** Explicitly handle empty collections, missing/null fields, zero/negative numbers, boundary limits, character encoding, and UTC/timezone rules.
- **Resource cleanup & bounded work:** Release files, sockets, DB connections, timers, and subprocesses on both success and failure paths. Enforce explicit timeouts, cancellation, batch sizes, pagination limits, and bounded retries with backoff.

## 4. Security

- **Server-side enforcement:** Enforce authn/authz with least privilege on the server; client checks are UX only.
- **Safe primitives:** Use parameterized queries, context-appropriate escaping, safe path resolution, and vetted crypto/auth libraries.
- **Secret containment:** Load secrets from approved env/secret managers only; keep credentials, tokens, and PII out of source, git, logs, errors, and tests.

## 5. Testing & Verification

- **TDD for logic and fixes:** Write a failing test first (Red), make it pass with minimal code (Green), then clean up structure while keeping tests green (Refactor).
- **Test behavior, not mocks:** Assert observable outcomes, boundary conditions, and failure paths using literal expected values. Never mock the unit under test or weaken assertions to pass.
- **Never silence checks:** Fix root causes of lint, type, security, or coverage failures instead of adding suppressions or `any` casts (document rare confirmed false positives inline).
- **Honest verification:** Run every applicable command in `.bong/config.json` / `docs/rules.md` after final edits and report exact commands run, observed results, and any gaps.
