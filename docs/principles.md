# Coding Principles for LLM Agents

These principles apply to every coding task defined in [`AGENTS.md`](../AGENTS.md).

When these principles conflict with each other, apply this order:

1. Security.
2. Correctness and data integrity.
3. Simplicity and consistency with the project.
4. Style preference.

Conflicts with the user's instructions, `docs/rules.md`, or `docs/design.md` follow the [precedence in AGENTS.md](../AGENTS.md#precedence). If a higher source requires something that would introduce a security or correctness defect, do not implement that part silently: when you can ask the user, stop and ask, naming the defect and a safe alternative; when you cannot ask (a non-interactive run), implement the safe alternative and report the deviation.

Do not turn these principles into arbitrary metrics such as line or parameter counts. A rule that does not apply to the change (for example, database rules in a project without a database) is skipped, not excepted; a case that a rule names in its exception is never a skip. Where an applicable rule names an exception, the exception is the only allowed deviation; state the reason in your report whenever you take it.

**Throwaway code** means a one-off script, spike, or prototype that will not be kept or shipped. Exceptions below that name it use this definition.

## 1. Scope and design

- **Understand before changing.** Before editing, read the code you will change, its callers, and its tests, so the change fits how the code is used and you know what depends on it.

- **Apply YAGNI ("You Aren't Gonna Need It").** Implement current, well-understood requirements. Omit speculative features, configuration options, and abstractions. Mention closely related, valuable extensions as optional suggestions without implementing them; ask for a decision only when it affects the current requirements or design. Validation, error handling, and authorization for the requested behavior are part of building it; correctness and security rules do not justify adding behavior the requirements do not need, such as accepting extra input variants or showing output nobody asked for. When the requirements leave a user- or caller-visible behavior undecided, ask; when you cannot ask, keep the existing behavior or choose the option that changes it least, unless that would be insecure or incorrect, and list the alternatives in your report.

- **Choose the simplest sufficient solution.** Prefer clear, explicit logic over clever code. Add complexity, including performance optimizations, only when a concrete requirement or measured evidence (profiling, production data) justifies it.

- **Name things by intent.** Use precise, consistent names that reveal purpose, units, and side effects, such as a timeout in milliseconds named for its unit, a fetch function named for what it fetches, and a boolean named as a question. Follow the project's casing conventions.

- **Keep functions focused.** Give each function one clear responsibility, a small parameter set, and visible behavior. Split functions when it improves understanding, not to meet an arbitrary line count.

- **Build cohesive, deep modules.** Keep related behavior together, expose a small interface, and hide implementation details. A module should provide substantial behavior without requiring consumers to understand its internals.

- **Minimize coupling.** Keep business rules independent of frameworks, UI components, databases, and external providers. Isolate external integrations behind explicit boundaries. Exception: throwaway code.

## 2. Single source of truth and duplication

- **Define each piece of knowledge once.** Every constant, type, schema, configuration value, business rule, and error message has one authoritative definition. Derive or generate other representations (types from schemas, client code from API specs, documentation from code) instead of copying them by hand. When copying is unavoidable, add a check that fails when the copies diverge. Expected values written as literals in tests are independent checks, not copies. In documentation, name or link the authoritative source instead of restating its value where practical. Edit the source of a generated file, never its output, and regenerate.

- **Search before writing.** Before adding a function, type, constant, or helper, search the codebase, its dependencies, and the language's standard library for an existing one. Reuse identical behavior, extend a cohesive abstraction for current requirements, and keep materially different behavior separate. Inspect existing callers before adding branches, parameters, or parallel functions.

- **Abstract only stable patterns.** Allow incidental duplication (code that looks alike but changes for different reasons) until a shared abstraction is clear. Prefer a small amount of similar code to a misleading abstraction.

- **Change everything a change touches.** When you change a definition, contract, or behavior, update every consumer, test, configuration file, comment, and document that depends on it in the same change. Search for all references before declaring the change complete.

- **Remove what is no longer used.** Delete code, exports, feature flags, and dependencies that your change leaves unused, and any commented-out code or debug output you added. Report other dead code you find instead of deleting it. Exception: keep exports that are public API; change them only as **Design explicit API contracts** (section 3) requires. Version control keeps the history.

## 3. Correctness and reliability

- **Diagnose before fixing.** Reproduce the defect, establish the expected behavior, and identify the root cause from evidence before editing. Apply the smallest responsible fix at the layer that owns the defect rather than patching symptoms.

- **Make valid states explicit.** Use the type system, schemas, enums, and constraints to represent domain states accurately and make invalid states unrepresentable. Exception: the language or existing code offers no such mechanism; then validate explicitly.

- **Control side effects.** Separate calculations from network calls, persistence, and global-state changes. Make mutation, transactions, and asynchronous boundaries visible in the code. Exception: throwaway code.

- **Handle errors deliberately.** Handle each error at a layer that can respond meaningfully, or propagate it with its cause and useful context preserved. Never swallow an error or hide it behind a fallback or default value that the caller cannot tell apart from success. Return the system to a known-safe state after failure.

- **Validate at trust boundaries.** Validate request data, file uploads, external responses, environment configuration, and other untrusted input before use. Keep internal interfaces precise so valid data remains valid as it flows through the system.

- **Design explicit API contracts.** Define consistent validation, errors, status codes, pagination, and compatibility rules. Change public interfaces in a backward-compatible way, or version them.

- **Protect data integrity.** Use database constraints, transactions, appropriate isolation, and backward-compatible migrations. Derive indexes from actual query patterns and inspect data access for N+1 queries.

- **Design for partial failure and concurrency.** Set timeouts and cancellation behavior for external operations. Make operations idempotent when clients may retry them. Use bounded retries with backoff only for retryable failures, and account for races, duplicate delivery, and out-of-order events.

## 4. Security

- **Secure every protected operation.** Enforce authentication and authorization on the server using least privilege. Treat client-side checks as user experience, not security boundaries.

- **Use safe data-handling mechanisms.** Use parameterized queries, context-appropriate output encoding, safe file handling, and vetted cryptographic and authentication facilities.

- **Keep secrets and personal data contained.** Load secrets through the project's approved configuration or secret-management mechanism, never from source code or build artifacts. Keep credentials, tokens, and unnecessary personal data out of logs, errors, tests, and client-facing responses.

- **Minimize exposure.** Collect and retain only necessary data, restrict permissions and network access, and assess security implications at every new trust boundary.

## 5. Verification

- **Verify every API you use.** Confirm that each library function, option, flag, and version you rely on exists, by reading the installed source, its type definitions, or its official documentation. Do not write code against an API recalled from memory without checking it.

- **Deliver complete code.** Do not leave placeholders, stubs, `TODO` markers, or simulated results in place of requested behavior.

- **Verify the delivered behavior.** Run every check command listed in [`docs/rules.md`](rules.md) and exercise the original user scenario end to end. For a blank entry, use the matching command from the project's CI configuration or manifest scripts, or skip the check if there is none; always skip entries marked `none`. Fix failures caused by the change. Leave failures that existed before it untouched, after reproducing each on the unchanged code. Exception: a check or scenario that cannot run in the current environment.

- **Fix causes, not signals.** Do not make a lint, type, or coverage check pass by suppressing it (ignore comments, casts to `any`, disabled rules, lowered thresholds). Exception: a confirmed false positive; suppress it at the narrowest scope with a comment giving the reason.

- **Report results faithfully.** Describe only what you ran and observed. Do not claim a check passed unless you ran it in this task; report a delegate's results as its claims, attributed to it. State plainly which checks you ran (including commands found for blank entries), which you skipped and why, which failures existed before the change, which requested behavior is incomplete or unverified, and what risks remain; never describe incomplete or unverified work as complete.

## 6. Testing

- **Use TDD for logic and fixes.** For business rules, bug fixes, complex logic, and explicitly test-first requests, follow red-green-refactor:
  1. **Red:** Write a focused test that fails for the intended reason.
  2. **Green:** Write the minimum implementation that makes it pass.
  3. **Refactor:** Improve the design while keeping the tests green.

  Exception: throwaway code, exploratory UI, infrastructure work, and projects without a test setup. Use the most effective risk-based verification instead and state which one you used. For a project without a test setup, also propose adding one in your report.

- **Test observable behavior.** Prioritize critical business rules, boundary conditions, and failure paths. Do not couple tests to private implementation details, and do not mock the unit under test. Keep tests deterministic: control time, randomness, and network access. When a change alters a constant, limit, or rule, test the boundaries it moves (for example rounding ties, limits, and overflow), not only the expectations that already existed; in a project without a test setup, verify them as the TDD exception above says.

- **Write tests to be maintained.** Name each test for the behavior it checks, and check one behavior per test, so a failure says what broke. Write expected values as literals; do not compute them with the code under test.

- **Use a balanced test suite.** Favor fast unit tests for focused logic, integration tests across real component boundaries, and a small set of high-value end-to-end tests for critical workflows.

- **Keep regression tests.** Keep the failing test written for a bug fix (the red step above) so the defect cannot return unnoticed. Never weaken or rewrite a test merely to make an incorrect implementation pass.

## 7. Change management

- **Keep changes small and coherent.** Change only what the task requires; list unrelated improvements as suggestions (section 1) instead of making them. Separate structural refactoring from behavior changes. Make each change easy to understand, test, review, and revert.

- **Commit one logical change at a time.** When you commit, give each commit one coherent change and a message that states what changed and why, in the project's commit format.

- **Refactor safely.** Improve names, structure, and duplication in the code you are changing as understanding grows. Use tests and small steps to preserve behavior instead of large unverified rewrites.

- **Follow project conventions.** Match local naming, formatting, architectural, and testing idioms. Change a convention only when the user agrees, and then apply the change consistently across the codebase.

- **Manage dependencies conservatively.** Reuse suitable existing dependencies. Add a dependency only for a real need after checking its maintenance, security, license, compatibility, and cost. Lock versions.

- **Review for impact.** During code review, check correctness, security, duplication and drift, test coverage, and operational behavior. Distinguish objective defects from optional stylistic preferences. When a review of your own or delegated work finds objective defects that your change introduced or that sit in lines you changed, fix them before declaring the work complete, or state in your report why each remains. Report other defects it finds instead of fixing them.

## 8. Documentation and operations

- **Document reasons and constraints.** Explain non-obvious decisions, invariants, workarounds, and trade-offs. Let clear code express routine syntax and mechanics.

- **Design for observability.** When the project has logging, metrics, or tracing, add them around important workflows and failure boundaries, with correlation information and useful context.

- **Make releases reversible.** When the project ships releases, use reproducible builds and keep a tested rollback or roll-forward path.

## Completion checklist

Before declaring coding work complete, end your report with one line per item below, in the form `Section N: met, <evidence>`, `Section N: not applicable`, `Section N: exception, <reason>`, or `Section N: not met, <what remains>`; do not tick the boxes in this file. Evidence is a few words naming what you did or observed in this task that shows the section holds; for sections 5 and 6, name the commands you ran and their results. An item holds when every applicable rule in that section is met, or a named exception was taken and its reason stated.

- [ ] Section 1: Scope and design.
- [ ] Section 2: Single source of truth and duplication.
- [ ] Section 3: Correctness and reliability.
- [ ] Section 4: Security.
- [ ] Section 5: Verification.
- [ ] Section 6: Testing.
- [ ] Section 7: Change management.
- [ ] Section 8: Documentation and operations.
