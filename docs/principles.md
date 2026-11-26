# Coding Principles for LLM Agents

These principles apply to every coding task defined in [`AGENTS.md`](../AGENTS.md). Each rule appears once; other documents link here instead of restating it.

When principles conflict, apply this order:

1. Explicit requirements from the user and [`rules.md`](rules.md). If a requirement would introduce a security or correctness defect, raise the conflict instead of complying silently.
2. Security.
3. Correctness and data integrity.
4. Simplicity and consistency with the project.
5. Personal preference.

Use judgment rather than turning these principles into arbitrary metrics. Where a rule names an exception, the exception is the only allowed deviation; state the reason whenever you take it.

## 1. Scope and design

- **Apply YAGNI ("You Aren't Gonna Need It").** Implement current, well-understood requirements. Omit speculative features, configuration options, and abstractions. Mention closely related, valuable extensions as optional suggestions without implementing them; ask for a decision only when it affects the current requirements or design.

- **Choose the simplest sufficient solution.** Prefer clear, explicit logic over clever code. Add complexity, including performance optimizations, only when a concrete requirement or measured evidence (profiling, production data) justifies it.

- **Name things by intent.** Use precise, consistent names that reveal purpose, units, and side effects, such as a timeout in milliseconds named for its unit, a fetch function named for what it fetches, and a boolean named as a question. Follow the project's casing conventions.

- **Keep functions focused.** Give each function one clear responsibility, a small parameter set, and visible behavior. Split functions when it improves understanding, not to meet an arbitrary line count.

- **Build cohesive, deep modules.** Keep related behavior together, expose a small interface, and hide implementation details. A module should provide substantial behavior without requiring consumers to understand its internals.

- **Minimize coupling.** Keep business rules independent of frameworks, UI components, databases, and external providers. Isolate external integrations behind explicit boundaries. Exception: a small script or prototype with no business rules.

## 2. Single source of truth and duplication

- **Define each piece of knowledge once.** Every constant, type, schema, configuration value, business rule, and error message has one authoritative definition. Derive or generate other representations (types from schemas, client code from API specs, documentation from code) instead of copying them by hand. When copying is unavoidable, add a check that fails when the copies diverge.

- **Search before writing.** Before adding a function, type, constant, or helper, search the codebase and its dependencies for an existing one. Reuse identical behavior, extend a cohesive abstraction for current requirements, and keep materially different behavior separate. Inspect existing callers before adding branches, parameters, or parallel functions.

- **Abstract only stable patterns.** Allow incidental duplication (code that looks alike but changes for different reasons) until a shared abstraction is clear. Prefer a small amount of similar code to a misleading abstraction.

- **Change everything a change touches.** When you change a definition, contract, or behavior, update every consumer, test, configuration file, and document that depends on it in the same change. Search for all references before declaring the change complete.

- **Remove what is no longer used.** Delete dead code, unused exports, commented-out code, temporary debug output, obsolete feature flags, and unused dependencies. Version control keeps the history.

## 3. Correctness and reliability

- **Diagnose before fixing.** Reproduce the defect, establish the expected behavior, and identify the root cause from evidence before editing. Apply the smallest responsible fix at the layer that owns the defect rather than patching symptoms.

- **Make valid states explicit.** Use the type system, schemas, enums, and constraints to represent domain states accurately and make invalid states unrepresentable. Exception: the language or existing code offers no such mechanism; then validate explicitly.

- **Control side effects.** Separate calculations from network calls, persistence, and global-state changes. Make mutation, transactions, and asynchronous boundaries visible in the code.

- **Handle errors deliberately.** Handle each error at a layer that can respond meaningfully, or propagate it with its cause and useful context preserved. Never swallow an error or replace it with a silent fallback or default value. Return the system to a known-safe state after failure.

- **Validate at trust boundaries.** Validate request data, file uploads, external responses, environment configuration, and other untrusted input before use. Keep internal interfaces precise so valid data remains valid as it flows through the system.

- **Design explicit API contracts.** Define consistent validation, errors, status codes, pagination, and compatibility rules. Change public interfaces in a backward-compatible way, or version them.

- **Protect data integrity.** Use database constraints, transactions, appropriate isolation, and backward-compatible migrations. Derive indexes from actual query patterns and inspect data access for N+1 queries.

- **Design for partial failure and concurrency.** Set timeouts and cancellation behavior for external operations. Make operations idempotent when clients may retry them. Use bounded retries with backoff only for retryable failures, and account for races, duplicate delivery, and out-of-order events.

## 4. Security

- **Secure every protected operation.** Enforce authentication and authorization on the server using least privilege. Treat client-side checks as user experience, not security boundaries.

- **Use safe data-handling mechanisms.** Use parameterized queries, context-appropriate output encoding, safe file handling, and vetted cryptographic and authentication facilities.

- **Keep secrets and personal data contained.** Load secrets through the project's approved configuration or secret-management mechanism, never from source code or build artifacts. Keep credentials, tokens, and unnecessary personal data out of logs, errors, tests, and client-facing responses.

- **Minimize exposure.** Collect and retain only necessary data, restrict permissions and network access, and assess security implications at every new trust boundary.

## 5. Verifying your own output

- **Verify every API you use.** Confirm that each library function, option, flag, and version you rely on exists, by reading the installed source, its type definitions, or its official documentation. Do not write code against an API recalled from memory without checking it.

- **Deliver complete code.** Do not leave placeholders, stubs, `TODO` markers, or simulated results in place of requested behavior. If part of the work cannot be completed, state it plainly instead of hiding it in the code.

- **Report results faithfully.** Describe only what you ran and observed. Do not claim a check passed unless you ran it in this task.

## 6. Testing

- **Use TDD for logic and fixes.** For business rules, bug fixes, complex logic, and explicitly test-first requests, follow red-green-refactor:
  1. **Red:** Write a focused test that fails for the intended reason.
  2. **Green:** Write the minimum implementation that makes it pass.
  3. **Refactor:** Improve the design while keeping the tests green.

  Exception: exploratory UI, throwaway prototypes, infrastructure work, and projects without a test setup. Use the most effective risk-based verification instead and state which one you used.

- **Test observable behavior.** Prioritize critical business rules, boundary conditions, and failure paths. Do not couple tests to private implementation details, and do not mock the unit under test.

- **Use a balanced test suite.** Favor fast unit tests for focused logic, integration tests across real component boundaries, and a small set of high-value end-to-end tests for critical workflows.

- **Protect bug fixes with regression tests.** Add a test that fails on the unpatched behavior and passes with the fix, and keep it so the defect cannot return unnoticed. Never weaken or rewrite a test merely to make an incorrect implementation pass.

- **Verify the delivered behavior.** Run the project's check commands listed in [`rules.md`](rules.md) (formatting, linting, type checking, tests, build, security scanning) and exercise the original user scenario end to end. Fix failures caused by the change; leave failures that existed before it untouched and report them separately. Exception: a check or scenario that cannot run in the current environment; report it as unverified.

## 7. Change management

- **Keep changes small and coherent.** Separate structural refactoring from behavior changes. Make each change easy to understand, test, review, and revert.

- **Refactor safely.** Improve names, structure, and duplication as understanding grows. Use tests and small steps to preserve behavior instead of large unverified rewrites.

- **Follow project conventions.** Match local naming, formatting, architectural, and testing idioms. Change a convention only for a concrete reason and apply the change consistently across the codebase.

- **Manage dependencies conservatively.** Reuse suitable existing dependencies. Add a dependency only for a real need after checking its maintenance, security, licence, compatibility, and cost. Lock versions.

- **Review for impact.** During code review, check correctness, security, duplication and drift, test coverage, and operational behavior. Distinguish objective defects from optional stylistic preferences.

## 8. Documentation and operations

- **Document reasons and constraints.** Explain non-obvious decisions, invariants, workarounds, and trade-offs. Let clear code express routine syntax and mechanics.

- **Design for observability.** When the project has logging, metrics, or tracing, add them around important workflows and failure boundaries, with correlation information and useful context.

- **Make releases reversible.** When the project ships releases, use reproducible builds and keep a tested rollback or roll-forward path.

## Completion checklist

Before declaring coding work complete, confirm each applicable item. Each item refers to the section that defines it.

- [ ] Scope matches the explicit requirements, with no speculative additions (section 1).
- [ ] Nothing is defined twice, existing code was reused, every dependent was updated, and dead code is gone (section 2).
- [ ] Error handling, validation, concurrency, and data integrity are covered (section 3).
- [ ] Authorization, secrets, and sensitive data are handled safely (section 4).
- [ ] Every API used was verified, and no placeholders remain (section 5).
- [ ] Tests cover the behavior, with a regression test for any fix (section 6).
- [ ] Project checks ran and pass, and the original scenario was exercised (section 6).
- [ ] The change is small and coherent, and any new dependency is justified (section 7).
- [ ] Documentation and comments match the resulting behavior (section 8).
- [ ] Unverified behavior, skipped checks, and remaining risks are stated plainly.
