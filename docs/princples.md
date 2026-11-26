# Coding Principles for LLM Agents

Apply every applicable principle when writing, modifying, reviewing, or refactoring code. Follow the project's explicit requirements and established conventions. Keep changes within the requested scope.

When principles conflict, prioritize correctness, security, and explicit requirements first; simplicity and project consistency second; personal preference last. Use judgment rather than turning these principles into arbitrary metrics.

## 1. Scope and design

- **Apply YAGNI — “You Aren’t Gonna Need It.”** Implement current, well-understood requirements. Omit speculative features, configuration options, and abstractions. Keep likely future changes straightforward without building them in advance.

- **Separate optional suggestions from implementation.** Mention closely related, valuable extensions as optional suggestions without implementing them. Ask for a decision only when it affects the current requirements or design.

- **Optimize for readability.** Prefer clear, explicit logic over clever code. Make control flow, data flow, mutation, and asynchronous behavior easy to follow.

- **Choose the simplest sufficient solution.** Use existing project patterns and standard capabilities where they fit. Add complexity only when a concrete requirement or measured problem justifies it.

- **Name things by intent.** Use precise, consistent names that reveal purpose, units, and side effects, such as `timeoutMs`, `fetchUser`, and `isSubscriptionActive`.

- **Keep functions focused.** Give each function one clear responsibility, a small parameter set, and visible behavior. Split functions when it improves understanding, not to meet an arbitrary line count.

- **Build cohesive, deep modules.** Keep related behavior together, expose a small interface, and hide implementation details. A module should provide substantial behavior without requiring consumers to understand its internals.

- **Minimize coupling.** Keep business rules independent of frameworks, UI components, databases, and external providers where practical. Isolate external integrations behind explicit boundaries.

- **Abstract only stable patterns.** Centralize duplicated knowledge and business rules, but allow incidental duplication until the shared abstraction is clear. Prefer a small amount of similar code to a misleading abstraction.

- **Extend behavior deliberately.** Inspect existing implementations and callers before adding branches, parameters, or parallel functions. Reuse identical behavior, extend cohesive abstractions for current requirements, and separate materially different behavior. Preserve existing contracts and test both existing and new behavior.

## 2. Correctness and reliability

- **Make valid states explicit.** Use the available type system, schemas, enums, and constraints to represent domain states accurately. Make invalid states unrepresentable where practical.

- **Control side effects.** Separate calculations from network calls, persistence, and global-state changes where practical. Make mutation, transactions, and asynchronous boundaries visible.

- **Handle errors deliberately.** Handle each error at a layer that can respond meaningfully or propagate it with its cause and useful context preserved. Return the system to a known-safe state after failure.

- **Validate at trust boundaries.** Validate request data, file uploads, external responses, environment configuration, and other untrusted input before use. Keep internal interfaces precise so valid data remains valid as it flows through the system.

- **Design explicit API contracts.** Define consistent validation, errors, status codes, pagination, and compatibility rules. Make operations idempotent when clients may safely retry them.

- **Protect data integrity.** Use database constraints, transactions, appropriate isolation, and backward-compatible migrations. Derive indexes from actual query patterns and inspect data access for N+1 queries.

- **Design for partial failure and concurrency.** Set timeouts and cancellation behavior for external operations. Use bounded retries with backoff only for retryable failures, coordinate retries with idempotency, and account for races, duplicate delivery, and out-of-order events.

## 3. Security

- **Secure every protected operation.** Enforce authentication and authorization on the server using least privilege. Treat client-side checks as user experience, not security boundaries.

- **Use safe data-handling mechanisms.** Use parameterized queries, context-appropriate output encoding, safe file handling, and vetted cryptographic and authentication facilities.

- **Keep secrets out of source and artifacts.** Load secrets through the project's approved configuration or secret-management mechanism. Keep credentials, tokens, and unnecessary personal data out of logs, errors, tests, and client-facing responses.

- **Minimize exposure.** Collect and retain only necessary data, restrict permissions and network access, and assess security implications at every new trust boundary.

## 4. Testing and TDD

- **Diagnose before fixing.** Reproduce the bug, establish the expected behavior, and identify the root cause from evidence before editing. Apply the smallest responsible fix at the layer owning the defect rather than patching symptoms.

- **Use TDD where it fits the work.** For business rules, bug fixes, complex logic, and explicitly test-first requests, follow the red-green-refactor cycle when the project's test setup supports it:
  1. **Red:** Write a focused test that fails for the intended reason.
  2. **Green:** Write the minimum implementation that makes it pass.
  3. **Refactor:** Improve the design while keeping the tests green.

- **Choose a suitable workflow outside TDD’s sweet spot.** For exploratory UI, throwaway prototypes, and infrastructure work, use the most effective risk-based verification approach. TDD is a workflow, not a substitute for verification or a universal requirement.

- **Test observable behavior.** Prioritize critical business rules, boundary conditions, and failure paths. Avoid coupling tests to private implementation details that can change without changing behavior.

- **Use a balanced test suite.** Favor fast unit tests for focused logic, integration tests across real component boundaries, and a small set of high-value end-to-end tests for critical workflows.

- **Protect bug fixes with regression coverage.** When practical, add a regression test that fails on the unpatched behavior and passes with the fix. Verify the original scenario and preserve existing behavior. Never weaken or rewrite a test merely to make an incorrect implementation pass. Preserve the regression test so the same defect cannot return unnoticed.

- **Verify the delivered behavior.** Run the project's relevant formatting, linting, type-checking, test, and build commands. Exercise the original user scenario end to end when feasible. Report any check that could not be run and any remaining uncertainty.

## 5. Change management and maintainability

- **Keep changes small and coherent.** Separate structural refactoring from behavior changes. Make each change easy to understand, test, review, and revert.

- **Refactor continuously and safely.** Improve names, structure, and duplication as understanding grows. Use tests and small steps to preserve behavior instead of relying on large unverified rewrites.

- **Measure before optimizing.** Use profiling or production evidence to locate bottlenecks. Preserve readability and correctness unless measurements justify additional complexity.

- **Follow project conventions.** Match local naming, formatting, architectural, and testing idioms. Change a convention only for a concrete reason and apply the change consistently.

- **Manage dependencies conservatively.** Reuse suitable existing dependencies. Add a dependency only for a real need after checking its maintenance, security, compatibility, and cost. Lock versions and remove unused dependencies.

- **Automate repeatable quality checks.** Use the project's CI and local tooling for formatting, linting, type checking, tests, builds, and security scanning. Keep the main branch releasable.

- **Review for impact.** During code review, check correctness, security, maintainability, test coverage, and operational behavior. Distinguish objective defects from optional stylistic preferences.

## 6. Documentation and operations

- **Document reasons and constraints.** Explain non-obvious decisions, invariants, workarounds, and trade-offs. Keep comments and documentation synchronized with the code; let clear code express routine syntax and mechanics.

- **Design for observability.** Add structured logs, metrics, traces, and health checks around important workflows and failure boundaries. Include correlation information and useful context while protecting sensitive data.

- **Make releases repeatable and reversible.** Use reproducible builds, backward-compatible interface changes, safe migrations, and a tested rollback or roll-forward path.

## Completion checklist

Before declaring coding work complete, confirm all applicable conditions:

- The implementation satisfies the explicit requirements without unrelated scope.
- The code follows YAGNI, remains readable, and fits the project's architecture and conventions.
- Relevant validation, authorization, error handling, concurrency, and data-integrity paths are covered.
- Tests focus on observable behavior, and applicable TDD or regression steps were followed.
- Relevant quality checks pass, and the original scenario has been exercised where feasible.
- Documentation and comments match the resulting behavior.
- Remaining assumptions, risks, and unverified behavior are stated plainly.
