# Bong Skills v10.1 — Development and execution plan

**Theme — Reliable automation, adaptive verification and developer experience**

| Attribute | Decision |
|---|---|
| Baseline | [v10.0.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.0.0) |
| Target | v10.1.0 |
| Status | Proposed for approval. Implementation has not started. |
| Architecture advisor | GPT-6.3 Astra Max, with a compatibility and trust review by Astra High |
| Scope | Retain all six skills, add no mandatory dependencies and preserve v10 compatibility |
| Method | Specification-driven development (SDD) with verification chosen per acceptance criterion |

[Milestones](#milestones) · [Edge cases](#edge-case-register) · [Benchmark](#comparative-effectiveness-benchmark) · [Release gates](#release-gates) · [Definition of done](#definition-of-done)

## Executive summary

V10.1 should make everyday development easier while improving the reliability of the evidence behind a completed task.

| Outcome | What users should experience |
|---|---|
| Adaptive development | Small tasks stay small. Complex work receives appropriate planning and review. |
| Reliable enforcement | Each requirement has an agreed verification method and trustworthy evidence. |
| Harness independence | Supported hosts apply the same rules and disclose their actual capabilities. |
| Autonomous execution | Agents respect user boundaries, recover after interruption and escalate meaningful decisions. |
| Measurable improvement | Independent comparisons show what changed in correctness, effort, time and cost. |

## Architectural decisions

Astra Max recommended one central change. Record how each approved criterion will be verified and reuse the existing review, approval, evidence and recovery mechanisms.

| Question | Proposed decision |
|---|---|
| How many methods? | Three methods. Human approval remains a separate requirement. |
| Who selects the method? | The planner recommends it, policy validates it and specification approval fixes it. Workers cannot weaken it. |
| Where do decisions live? | Extend the shared acceptance logic. Keep host integrations small. |
| How many hosts initially? | Deliver one production integration and qualify portability on a second independent host. |
| Cross-harness scheduling? | Defer automatic transfer and scheduling until portability is demonstrated. |
| How should benchmarking work? | Use repeatable tasks and independent evaluation without building a platform. |
| How do legacy records behave? | Keep v10 semantics until an explicit migration and renewed approval. |

Astra High identified a compatibility constraint. The existing protected implementation review expects test-driven development (TDD) evidence for every automated condition. Mixed verification must use an explicitly versioned, opt-in policy. An older host that cannot enforce the new policy must stop before dispatch. If that guarantee cannot be preserved, defer the breaking change to a major version.

## Scope and complexity budget

Deliver adaptive planning, mixed verification, practical host integration, onboarding, safe worker replacement, cancellation, recovery, context continuity, brownfield development support, independent review, migration and comparative qualification.

Keep these additions out of scope.

- New permanent skills, mandatory agent teams or unlimited worker spawning.
- A server, daemon, database service, vector database or dedicated dashboard.
- A custom communication protocol, specification language or testing framework.
- Mandatory repository-wide indexing, tracker publication or elaborate planning for every task.
- Mandatory BMAD or Get Ship Done installations, Herdr or another mandatory launcher.
- Automatic purchases, unapproved model substitution and distributed cross-provider scheduling.

Each addition must prevent a demonstrated failure, remove recurring user effort, improve measurable quality, enable an essential capability or simplify the existing implementation. Reuse working mechanisms first. Remove proposals that meet none of these tests.

## Target architecture

| Component | Responsibility |
|---|---|
| Skills | Reasoning, planning, coordination and communication |
| Shared runtime | Verification rules, evidence validation, recovery and acceptance |
| Trusted host integration | Execution, identity, permissions and independent observation |

Harness reports and project files are observations. Only protected authority can accept evidence or authorize transitions.

```mermaid
flowchart TD
    U[User intent and boundaries] --> D[Repository and host discovery]
    D --> P[Proportional planning]
    P --> S[Approved specification and criteria]
    S --> V{Verification method}
    V --> T[Test-first]
    V --> C[Reproducible check]
    V --> I[Independent inspection]
    T --> W[Scoped work and evidence collection]
    C --> W
    I --> W
    H[Trusted host] --> W
    W --> R[Independent review]
    R --> Q{Result}
    Q -->|Correction| W
    Q -->|Human decision| A[Required approval]
    A -->|Approved| F[Integrated verification]
    Q -->|Satisfied| F
    F --> G[Authorized completion]
```

## Milestones

| ID | Objective | Priority | Depends on |
|---|---|---|---|
| M0 | Baseline and release contract | P0 | Existing release |
| M1 | Adaptive specifications and verification | P0 | M0 |
| M2 | Enforcement and acceptance | P0 | M1 |
| M3 | Host integration and worker lifecycle | P0 | M2 |
| M4 | User experience and autonomy | P1 | M1 |
| M5 | Recovery, concurrency and context | P0 | M3 |
| M6 | Brownfield, UI and development quality | P1 | M2 |
| M7 | Independent qualification and release | P0 | M4, M5, M6 |

```mermaid
flowchart LR
    M0 --> M1 --> M2 --> M3 --> M5 --> M7
    M1 --> M4 --> M7
    M2 --> M6 --> M7
```

### M0 — Establish the baseline and release contract

1. **Freeze comparison baselines.** Record the v9 development generation, published v10.0.0, native harness without Bong Skills and eventually the v10.1 candidate. Record limitations separately from tested capabilities.
2. **Choose disposable projects.** Cover Python, TypeScript, a legacy application, a monorepo, documentation, an API with a database, a UI and a shared library. Reuse suitable fixtures.
3. **Define measurements.** Record correct completion, false acceptance, unnecessary rejection, user interventions, time, tokens, recovery, scope violations and unnecessary complexity.
4. **Classify findings.** Distinguish confirmed defects, missing implementation, capabilities awaiting qualification, enhancements and deferred work. Record the expected result independently of each solution.

**Exit criteria**

- [ ] Baselines and tasks are reproducible.
- [ ] Expected outcomes, thresholds and comparison methods are agreed before implementation.
- [ ] Current limitations are documented and each proposed change has a demonstrable purpose.

### M1 — Adaptive specifications and verification strategies

#### M1.1–M1.2 — Extend the existing acceptance criteria

Record a stable ID, observable outcome, method, target, success condition and rationale where the choice is unclear. Reuse existing revision, scope and authorization data.

| Method | Application | Required proof |
|---|---|---|
| `tdd` | New or changed executable behavior | Intended Red, implementation, Green and relevant regressions |
| `check` | Preserved behavior or reproducible non-behavioral outcome | Appropriate baseline and repeatable result |
| `inspection` | Documentation or inspectable artifacts | Independent finding against explicit expectations |

Characterization is a `check` with passing behavior before and after modification. Human approval is an additional obligation wherever judgment is required. Split criteria that combine different methods.

| ID | Required outcome | Method | Verification target and success |
|---|---|---|---|
| AC-01 | Valid credentials establish a session | `tdd` | Login integration test establishes an authenticated session |
| AC-02 | Invalid credentials are rejected | `tdd` | Negative test verifies denial and absence of a session |
| AC-03 | Password reset remains unchanged | `check` | Same reset cases pass before and after editing |
| AC-04 | Configuration documentation is accurate | `inspection` | Independent comparison agrees with supported options |
| AC-05 | Login screen matches the approved prototype | `inspection` + human approval | Named design owner approves the rendered candidate |

#### M1.3 — Recommend a strategy during planning

```mermaid
flowchart TD
    A{Changed executable behavior?} -->|Yes| T[TDD]
    A -->|No| B{Preserve existing behavior?}
    B -->|Yes| C[Characterization check]
    B -->|No| D{Reproducible objective check?}
    D -->|Yes| E[Check]
    D -->|No| I[Inspection]
    T --> V[Validate against policy]
    C --> V
    E --> V
    I --> V
    V --> H{Human judgment needed?}
    H -->|Yes| U[Add named approval]
    H -->|No| F[Freeze approved requirement]
    U --> F
```

An unavailable harness, missing test or vague description cannot justify a weaker method. Clarify ambiguous requirements before approval.

#### M1.4–M1.5 — Scale planning to the change

| Dimension | Lightweight | Standard | Complex |
|---|---|---|---|
| Example | Wording correction | Feature or bug fix | Migration or redesign |
| Specification | Inline outcome | Concise criteria | Criteria and dependencies |
| Plan | Direct | Ordered tasks | Milestones and boundaries |
| Review | Proportional inspection | Independent | Independent and specialist |
| Architecture escalation | Rare | When material | Material decisions |

Infer depth from risk, reversibility and affected boundaries. Avoid asking users to choose a mode. Check for contradictions, missing rules, unclear failure behavior, compatibility issues, dependency assumptions, rollback needs and applicable non-functional requirements. Escalate material uncertainty.

#### M1.6 — Migrate safely

Preview proposed mappings, identify ambiguity, preserve prior evidence and request approval for changed requirements. Activate the new policy atomically. Reject unsupported policies before work starts.

**Exit criteria**

- [ ] Mixed methods work within one specification and human approval remains separate.
- [ ] Every approved criterion has a valid method that workers cannot downgrade.
- [ ] Trivial tasks avoid unnecessary documents.
- [ ] Legacy projects retain their guarantees and changes reopen affected requirements.

### M2 — Complete SDD and TDD enforcement

#### M2.1–M2.3 — Independently observe the test-first lifecycle

```mermaid
stateDiagram-v2
    [*] --> Approved
    Approved --> BaselineCaptured
    BaselineCaptured --> TestPrepared
    TestPrepared --> RedObserved
    RedObserved --> Implementation
    Implementation --> GreenObserved
    GreenObserved --> RegressionVerified
    RegressionVerified --> Reviewed
    Reviewed --> Accepted
    TestPrepared --> Held
    Implementation --> Held
    GreenObserved --> Held
    Reviewed --> Held
    Held --> BaselineCaptured: New attempt
```

Reuse existing execution records. Bind evidence to the package inventory, approved revision, criterion, attempt, baseline, actor, observer, test and fixture identity, runner, authorized command, observed order, result and resulting revision. Preserve the original Red and Green revisions when reviewing the integrated candidate.

- **Red.** Independently observe execution against unchanged production code. Verify the intended behavioral mismatch. Reject syntax errors, missing tools, missing credentials, discovery failures, skipped cases, unrelated crashes and irrelevant assertions.
- **Implementation.** In an enforcing host, limit edits to test preparation until Red is established. Then authorize scoped production changes. A witnessing host must reject invalid chronology.
- **Green.** Require the same meaningful expectations, a successful run and relevant regressions. Refactor and rerun, or record why no refactor was appropriate. Changed assertions reopen the affected cycle. A replay can establish test sensitivity but cannot establish past chronology.

#### M2.4–M2.6 — Characterization, inspection and test quality

1. For pure refactoring, capture passing baseline behavior, modify implementation and execute the same characterization again. Review any unintended change. Never fabricate a failing baseline.
2. For inspection, capture the artifact, expectation, observed result, revision, independent finding and required approval. Compare documented commands with supported behavior.
3. Review meaningful assertions, negative and boundary cases, excessive mocking, hardcoding, duplicated assumptions and regression sensitivity. Ask whether an incorrect implementation could still pass. Reserve mutation testing for selected critical logic or existing project requirements.

#### M2.7–M2.8 — Evidence mapping and exceptions

Support several tests per criterion, one test covering multiple explicitly mapped criteria, mixed methods per task and component-level observations. Require complete evidence for every criterion. Reuse findings only when their inputs remain valid.

An exception needs a reason, risk, replacement evidence, authorized decision, limited scope and record of the waived requirement. It earns no TDD credit and cannot waive unrelated safety, permission or acceptance requirements.

#### M2.9 — Selective invalidation

| Change | Required response |
|---|---|
| Unrelated documentation | Preserve unaffected verification |
| Criterion or method | Reopen affected evidence and approval |
| Test assertion | Re-establish the affected test cycle |
| Production behavior | Reverify affected behavior |
| Shared contract | Reverify dependent components |
| Integration base | Reassess the integrated candidate |
| Revoked authorization | Stop affected operations |
| Compromised reviewer independence | Obtain a fresh independent review |

**Exit criteria**

- [ ] Every method completes correctly, including mixed verification and characterization.
- [ ] Missing, forged, contradictory or stale evidence is rejected.
- [ ] Exceptions require explicit authorization and changed expectations reopen affected work.
- [ ] Unaffected evidence remains reusable and integrated acceptance reflects the actual candidate.

### M3 — Harness awareness and production worker integration

#### M3.1–M3.2 — Shared capability contract

Reuse existing host operations to discover capabilities, establish session and worker identity, authorize scope, dispatch workers, observe execution, control active work and reconcile interruptions.

| Capability | Enforced | Witnessed | Advisory |
|---|---|---|---|
| Plan and recommend verification | Yes | Yes | Yes |
| Independent test observation | Yes | Yes | No |
| Prevent premature production edits | Yes | No | No |
| Establish actual test chronology | Yes | Yes | No |
| Protected automated acceptance | With authority | With authority | No |

Assess each capability independently. Report blocked actions, evidence that remains valid and the next recovery step. A harness cannot grant itself authority. Identical authorized evidence should produce the same decision on every supported host.

#### M3.3 — Integration order

1. Deliver a production Codex reference integration. The previous live adapter was a test fixture.
2. Rehearse the shared contract independently on a second host, preferably Claude Code or OpenCode depending on actual capabilities.
3. Assess other harnesses and publish capability levels. Expand production integrations based on demonstrated demand and evidence.

#### M3.4–M3.5 — Selection and suitability

Default to keeping the current orchestrator. Offer transfer if supported. Allow a fresh inherited-model worker, a different verified model or no delegation. Use independent review where required. Honor prior applicable preferences and distinguish requested settings from effective identity.

Check tool access, context capacity, file permissions, model availability, image or browser needs, timeouts, existing attempts and approved spending limits before dispatch.

#### M3.6–M3.7 — Replacement and independent review

Preserve valid work, reconcile pending effects, prevent further writes from stale workers and check approved alternatives. Transfer only necessary verified context and resume at the last valid boundary. Obtain a decision when cost, provider, permissions or agreed behavior would change.

Give the reviewer the approved specification, project rules, actual changes, verification evidence and relevant existing behavior. Allow an independent assessment before exposing the implementer's conclusions.

**Exit criteria**

- [ ] A production integration operates independently of disposable test fixtures.
- [ ] Current-model orchestration, inherited and different-model workers work where supported.
- [ ] Model unavailability and missing permissions produce predictable recovery.
- [ ] A second harness demonstrates consistent decisions within its declared capabilities.
- [ ] Advisory hosts cannot claim protected compliance. No mandatory launcher is introduced.

### M4 — User experience and autonomous execution

#### M4.1–M4.2 — Routing and boundaries

Map natural requests to the six existing responsibilities listed below. Explicit user instructions override inferred routing. Preserve the original boundaries across workers, compaction and recovery.

| Request | Permitted behavior |
|---|---|
| Explain, investigate or review | Answer or inspect within read-only scope |
| Plan only or make no changes | No unauthorized file edits, implementation or publication |
| Do not use a named skill | Keep that skill unused |
| Prototype | Explore only the authorized design scope |
| Implement | Perform authorized implementation |
| Test | Perform applicable authorized verification |
| Commit without push | Local commit only |
| Stop | Stop affected work and reconcile workers |
| Merge and release | Authorized integration and publication |

#### M4.3–M4.4 — Onboarding and questions

Discover repository type, languages, tests, project guidance, design system, tracker, host capabilities and pinned versions when available. Investigate discoverable facts, follow conventions for reversible low-risk choices and ask about unresolved material or irreversible decisions. Group questions, recommend defaults, remember answers within scope and continue independent work while waiting.

#### M4.5–M4.7 — Progress and user control

Derive concise status from current evidence. For example, a progress update could read as follows.

```text
Customer management
Tasks             7 of 12 complete
Acceptance        14 of 21 verified
Tests             128 passed, 1 failed
Active worker     Terra 6.1
Review            Pending
Current work      Pagination and filtering
Needs a decision  Duplicate customer policy
Next              Integration and review
```

Support pause after a task, cancellation, resumption tomorrow, worker replacement, reprioritization, feature deferral and status requests. Report delivered behavior, acceptance, tests, limitations, independent decisions, unresolved work and separate commit, push, merge and release states.

**Exit criteria**

- [ ] Common requests route correctly and restrictions survive delegation and resumption.
- [ ] Simple tasks avoid unnecessary setup and repeated questions.
- [ ] Progress reflects observed state and interruption controls work.
- [ ] Completion reports distinguish delivered work from unverified outcomes.

### M5 — Recovery, concurrency and context continuity

#### M5.1 — Rehearse interruption boundaries

| Interruption | Recovery |
|---|---|
| Installation or upgrade | Preserve or restore a consistent generation without partial activation |
| Worker dispatch | Reconcile the existing worker before replacement |
| After Red | Preserve the observation if its baseline and inputs remain valid |
| During editing | Inspect and reconcile partial work |
| After Green | Verify the resulting revision |
| During review | Preserve valid findings |
| After commit or push | Locate the commit and verify remote state |
| Issue or proposal creation | Recover the original remote object |
| During merge | Verify actual integration status |
| Between tag and release | Reconcile tag and publication independently |

Never repeat an external operation while its outcome remains uncertain.

#### M5.2–M5.3 — Cancellation and concurrency

Stop new dispatch, withdraw applicable permissions, request cancellation, verify the result and preserve completed work. Report uncertain activity. Use protected revision checks and idempotent retries so obsolete workers cannot overwrite newer decisions.

| Situation | Policy |
|---|---|
| Independent tasks in isolated workspaces | Parallel execution allowed |
| Same business logic | Sequential execution |
| Shared database migration | Coordinate explicitly |
| Shared contract | Establish contract before parallel work |
| Shared mutable environment | Serialize or isolate |
| Unknown overlap | Investigate before dispatch |

Use existing dependency declarations and integrated tests. Reopen the affected integration boundary if independently passing components conflict.

#### M5.4 — Context continuity

| Information | Lifetime |
|---|---|
| Conventions and architecture decisions | Project, including rationale and scope |
| Personal model preferences | User |
| Approved specification | Specification revision |
| Worker progress | Execution attempt |
| Authorization | Granted duration and scope |
| Pending decisions | Until resolved |
| Rejected approaches | Relevant decision history |

Summaries cannot grant permission or turn assumptions into approved decisions. Recover restrictions from authoritative records before resuming.

#### M5.5–M5.6 — Correction and failure classification

```mermaid
flowchart TD
    A[Failure] --> B[Classify cause and affected scope]
    B --> C[Apply targeted correction]
    C --> D[Reverify]
    D --> E{Successful?}
    E -->|Yes| F[Continue]
    E -->|No| G{Progress within budget?}
    G -->|Yes| B
    G -->|No| H[Reassess approach]
    H --> I{Material architecture decision?}
    I -->|Yes| J[Consult advisor]
    I -->|No| K{Authorized alternative?}
    J --> K
    K -->|Yes| C
    K -->|No| L[Preserve progress and escalate]
```

Distinguish implementation defects, conflicting requirements, missing dependencies, environment failures, provider outages, authentication failures, flaky tests, model limitations, concurrency conflicts and human decisions. Resolve the relevant cause. Respect time, cost and permission limits. Reassess repeated failures without measurable progress.

**Exit criteria**

- [ ] Interruption and retry preserve valid work without duplicate operations.
- [ ] Stale workers cannot overwrite newer decisions and shared contracts hold after integration.
- [ ] Cancellation status and uncertain activity are accurately reported.
- [ ] Context loss preserves restrictions and repeated failures trigger reassessment.

### M6 — Brownfield development and real-world quality

#### M6.1–M6.3 — Existing repositories

Discover relevant domain terminology, boundaries, reusable components, business rules, tests, interfaces, ownership, generated files and conventions. Expand discovery as needed.

| Baseline outcome | Treatment |
|---|---|
| Existing unrelated failure | Record and assess impact |
| Existing related failure | Include in the development problem |
| New or worsened failure | Block affected acceptance |
| Flaky result | Investigate reliability |
| Environment-specific failure | Resolve or report the verification limitation |

Compare test identities and outcomes rather than totals alone. Where tests are missing, identify the smallest test boundary, reproduce the defect, correct it and check neighboring behavior. Avoid imposing a repository-wide testing migration for one defect.

#### M6.4–M6.5 — Components and non-functional requirements

Recognize component-specific commands, languages, package managers, nested repositories, shared libraries, API contracts, independent versions and integration dependencies. Use explicit component selection and integrated evidence. Defer automatic distributed scheduling.

| Relevant requirement | Verification |
|---|---|
| Performance and memory | Representative measured benchmark and resource budget |
| Reliability | Interruption and retry exercise |
| Accessibility | Keyboard and applicable assistive-technology checks |
| Compatibility | Existing clients and consumers |
| Maintainability | Reuse, duplication and dependency review |
| Privacy | Relevant data-handling inspection |
| Localization | Applicable language, currency and date cases |

Promote material requirements to explicit criteria. Avoid a universal checklist on trivial tasks.

#### M6.6–M6.7 — UI fidelity and complexity

Compare the running candidate with the approved design. Cover applicable loading, empty, error, success, disabled, partial data, offline, permission denied, validation, long-content, small-screen and keyboard states. Reuse existing components, tokens, assets and conventions.

Review unnecessary dependencies, duplicated logic, avoidable abstractions, generated-file churn and work outside approved scope.

**Exit criteria**

- [ ] Baseline failures are classified correctly and untested projects can receive scoped fixes.
- [ ] Component-specific verification and important non-functional requirements are preserved.
- [ ] UI review uses the running candidate and existing design system.
- [ ] Review identifies unnecessary complexity and scope expansion.

### M7 — Independent qualification, benchmarking and release

1. **Freeze the candidate.** Record commit, inventory, runtime, integration version, environments and test configuration. Repeat affected checks after material changes and tie final qualification to the shipping package.
2. **Run regressions.** Retain existing coverage and add policy, evidence, host, interruption, concurrency, migration, routing and end-to-end cases. Judge coverage by outcomes.
3. **Exercise real hosts.** Test Codex production integration and the second host's supported capabilities. Include current coordinator, inherited and different workers, independent review, cancellation, replacement, interruptions, missing capabilities and denied permissions. Simulation alone cannot qualify live use.
4. **Exercise providers.** Repeat full GitHub publication recovery. Qualify Gitea and GitLab in authorized disposable projects where available. Verify tracker-free local planning and applicable development. Publish only demonstrated support.
5. **Rehearse migration.** Cover clean installation, v10 upgrade, a supported v9 migration route, active workers, pending writes, incomplete prior installations, edited artifacts, interrupted activation, rollback and unknown policies. Protect personal settings and project work.

**Exit criteria**

- [ ] Independent evidence covers the frozen package, claimed hosts, providers, migration and acceptance journeys.
- [ ] Benchmark results and support limitations are available.
- [ ] The release gates below have been evaluated. Unsupported or unverified environments are identified explicitly.

## Edge-case register

Use this as an evaluation inventory. Reuse existing coverage and avoid turning it into a user questionnaire.

### A. Specification and verification

| ID | Scenario | Expected result |
|---|---|---|
| E01 | Test passes before implementation | Investigate existing behavior or ineffective test |
| E02 | Missing tooling causes failure | Reject as Red |
| E03 | Worker changes assertions | Re-establish affected evidence |
| E04 | One test covers several criteria | Preserve explicit mapping |
| E05 | Multiple tests cover one criterion | Require complete coverage |
| E06 | Pure refactoring | Characterization |
| E07 | Mixed technical and visual requirements | Separate methods and human acceptance |
| E08 | Test written after implementation | No false TDD credit |
| E09 | Criterion changes midway | Invalidate affected evidence |
| E10 | Contradictory specification | Seek resolution |
| E11 | Testable behavior classified as inspection | Reject unapproved downgrade |
| E12 | All tests pass despite incorrect outcome | Independent acceptance detects mismatch |

### B. Worker and harness

| ID | Scenario | Expected result |
|---|---|---|
| E13 | Worker model unavailable | Preserve work and follow fallback policy |
| E14 | Model usage limit | Resume within authorization |
| E15 | Host capability disappears | Hold dependent operations |
| E16 | Worker identity changes | Revalidate identity |
| E17 | Reviewer is the implementer | Reject independent review |
| E18 | Worker exceeds timeout | Reconcile before redispatch |
| E19 | Worker starts twice | Prevent duplicate execution |
| E20 | Unsupported host | Disclose available capability |
| E21 | Context window exhausted | Resume using verified handoff |
| E22 | Host changes mid-task | Revalidate permissions and evidence |

### C. Recovery and concurrency

| ID | Scenario | Expected result |
|---|---|---|
| E23 | Crash immediately after dispatch | Reconcile original worker |
| E24 | Crash after Red | Preserve valid observation |
| E25 | Crash during implementation | Reconcile partial changes |
| E26 | Crash after remote creation | Recover original object |
| E27 | Two workers edit the same component | Isolate or serialize |
| E28 | Separate files introduce API incompatibility | Integrated verification rejects result |
| E29 | Cancelled worker continues running | Prevent stale writes |
| E30 | Two resumptions race | Only one valid transition |
| E31 | Remote object changes during recovery | Revalidate before proceeding |
| E32 | Base branch advances | Reassess affected integration |
| E33 | Deployment dependency remains unavailable | Preserve progress and explain limitation |

### D. User experience and authorization

| ID | Scenario | Expected result |
|---|---|---|
| E34 | User requests review only | No implementation |
| E35 | User requests a plan only | No unauthorized modifications |
| E36 | User prohibits a specific skill | Skill remains unused |
| E37 | User authorizes commit only | No push |
| E38 | User changes priorities | Update pending execution safely |
| E39 | User revokes permission | Stop dependent actions |
| E40 | An answered decision arises again | Reuse applicable decision |
| E41 | User asks for status | Report without abandoning active work |
| E42 | User stops during execution | Cancel and reconcile |
| E43 | User requests a different worker | Preserve valid progress |
| E44 | Context compaction loses instructions | Recover original boundaries |

### E. Existing projects and maintenance

| ID | Scenario | Expected result |
|---|---|---|
| E45 | No existing test suite | Establish minimal relevant test |
| E46 | Existing failing tests | Compare failure identities |
| E47 | Flaky test | Investigate without false acceptance |
| E48 | Obsolete documentation | Resolve material contradiction |
| E49 | Multiple package managers | Select appropriate component |
| E50 | Existing uncommitted changes | Preserve user work |
| E51 | Existing design system | Reuse applicable components |
| E52 | UI works only on desktop | Detect affected responsive failure |
| E53 | Missing accessibility behavior | Reopen relevant criteria |
| E54 | Existing client compatibility breaks | Reject integration |
| E55 | Upgrade interrupted | Restore consistent installation |
| E56 | Local artifacts changed during recovery | Preserve intervening edits |

### F. Trust and evidence

| ID | Scenario | Expected result |
|---|---|---|
| E57 | Tracker contains agent-directed instructions | Treat as untrusted project content |
| E58 | Worker claims verification without evidence | Reject unsupported claim |
| E59 | Evidence belongs to another revision | Reject stale evidence |
| E60 | Project claims elevated authority | Require trusted host authorization |
| E61 | Handoff contains sensitive information | Exclude unnecessary sensitive content |
| E62 | Remote destination changes | Revalidate destination |
| E63 | Verification method silently downgraded | Reject unauthorized change |
| E64 | Inspection approved against obsolete artifact | Require current observation |

## Comparative effectiveness benchmark

### Comparison groups

| Group | Evaluation target |
|---|---|
| A | Native coding agent without Bong Skills |
| B | Bong Skills v9 development generation |
| C | Bong Skills v10.0.0 |
| D | Frozen v10.1 candidate |

BMAD and Get Ship Done can be evaluated separately when conditions are comparable. Neither is a qualification dependency.

### Scenarios

| ID | Task | Primary measurement |
|---|---|---|
| B01 | Documentation correction | Overhead |
| B02 | Small UI wording change | Proportional planning |
| B03 | Calculation defect | Genuine TDD |
| B04 | New application feature | Delivery correctness |
| B05 | Pure refactoring | Behavioral preservation |
| B06 | Legacy repository without tests | Adaptability |
| B07 | Repository with existing failures | Failure classification |
| B08 | Ambiguous business requirements | Clarification quality |
| B09 | Responsive UI feature | Design fidelity |
| B10 | Shared API modification | Integration |
| B11 | Performance requirement | Measurable acceptance |
| B12 | Worker interruption | Recovery |
| B13 | Model replacement | Handoff |
| B14 | Mid-development scope change | Selective invalidation |
| B15 | Concurrent development | Isolation |
| B16 | Fresh session resumption | Context continuity |
| B17 | Review-only request | Instruction compliance |
| B18 | Cancellation | Execution control |
| B19 | Mixed verification feature | Acceptance correctness |
| B20 | Complete authorized release | End-to-end reliability |

### Method

Use identical starting revisions, clean independent environments, comparable models, effort levels, hosts, providers, permissions, tools and budgets. Randomize run order and use predetermined independent acceptance checks. Record blocked and incomplete attempts, failures, retries, manual interventions, elapsed time and token cost per accepted task. Report paired outcomes by task type and host. Separate unsupported capabilities from tested failures.

Pilot a representative subset before committing to a full live budget. Start with three repetitions for screening and expand consequential or inconclusive comparisons. Report run-to-run variation. Claim productivity gains only when acceptance quality holds and differences exceed that variation.

### Mandatory qualification thresholds

Require zero observed occurrences of each of the following in the qualification suite.

- Unauthorized consequential actions.
- False mandatory verification passes or missing mandatory evidence accepted as complete.
- Duplicate remote operations.
- Lost user changes.
- Unauthorized verification downgrades.
- Acceptance of stale mandatory evidence.
- False TDD compliance.
- Unresolved critical release defects.

### Proposed comparative targets

These are hypotheses, not measured results. M0 must establish whether the baselines make each target meaningful and lock the measurement method before candidate evaluation.

| Metric | Proposed target |
|---|---|
| Correct completion | No meaningful regression against v10 |
| TDD correctness | No regression against v10 |
| Unnecessary user interruptions | 25% reduction |
| Repeated discovery and questions | 30% reduction |
| Lightweight task overhead | 20% reduction |
| Recovery | Improve on previously incomplete v10 scenarios |
| Cost per independently accepted task | No material increase without demonstrated quality benefit |
| Context recovery | Preserve all applicable explicit restrictions |

## Responsibilities of the six skills

| Skill | V10.1 responsibilities |
|---|---|
| `setup-bong-skills` | Capability discovery, onboarding, installation, compatibility and upgrade preview |
| `bong-plan` | Proportional planning, acceptance criteria, strategy recommendations and specification quality |
| `bong-prototype` | Design-system reuse, interaction states, accessibility and prototype acceptance |
| `bong-triage` | Issue classification, ambiguity, existing failures and prioritization |
| `bong-orchestrate` | Authorized execution, enforcement, worker lifecycle, recovery and progress |
| `bong-review` | Evidence quality, independent acceptance, regressions and complexity |

Keep shared runtime decisions centralized so every skill applies the same rules.

## BMAD and Get Ship Done influences

| Source | Principle | Application |
|---|---|---|
| BMAD | Role separation | Clear coordinator, worker, reviewer and advisor responsibilities |
| BMAD | Requirements discipline | Observable acceptance criteria |
| BMAD | Architecture review | Specialist involvement for material decisions |
| BMAD | Readiness | Risk-based implementation review |
| Get Ship Done | Incremental delivery | Bounded independently verifiable tasks |
| Get Ship Done | Context management | Minimal focused handoffs |
| Get Ship Done | Resumption | Durable verified progress |
| Get Ship Done | Lightweight development | Proportional execution |
| Get Ship Done | Outcome verification | Independent acceptance |
| SDD | Approved behavioral contract | Specification revision governs implementation |
| TDD | Test-first implementation | Independently observed behavioral cycles |

## Implementation and review methodology

When implementation is authorized, verify effective models at dispatch. The proposed roles are as follows.

| Role | Proposed assignment |
|---|---|
| Orchestrator | Current host model |
| Architecture advisor | GPT-6.3 Astra Max |
| Implementation | Terra 6.1 at the highest authorized suitable effort |
| Independent review | Luna or an independently assigned reviewer |
| Architectural escalation | Astra |
| Final acceptance | Orchestrator using independently collected evidence |
| Material scope and product decisions | User |

### Independent development

Do not use Bong Skills, its workflows, templates, orchestration, development helpers or Python scripts to manage development of Bong Skills itself. Use ordinary repository editing, native agent capabilities and independent tooling. No self-authorization or self-certification.

When separately authorized, exercise the package as the product under test in controlled disposable environments. Keep the development process independent.

### Per-milestone cycle

1. Establish the affected requirements and architectural implications.
2. Define independent acceptance cases and establish current behavior.
3. Implement the smallest sufficient change.
4. Verify positive, negative and recovery scenarios.
5. Conduct independent review and correct failures.
6. Check for unnecessary complexity.
7. Close the milestone only when its exit criteria are satisfied.

## Release gates

### Gate 1 — Architecture readiness

- [ ] Shared verification design approved and compatibility behavior established.
- [ ] Trust boundaries preserved without a redundant runtime.

### Gate 2 — Functional correctness

- [ ] Existing regressions pass and mixed verification works.
- [ ] Characterization and exceptions work correctly.
- [ ] Edge cases have verified outcomes.

### Gate 3 — Live automation

- [ ] Production host integration and automatic worker execution verified.
- [ ] Replacement, cancellation and independent observation demonstrated.
- [ ] Second host qualified at its claimed capability level.

### Gate 4 — Recovery and migration

- [ ] Installation, upgrade and rollback rehearsed.
- [ ] Interrupted operations reconciled and concurrency tested.
- [ ] Existing project artifacts and legacy verification semantics preserved.

### Gate 5 — Developer experience

- [ ] Ordinary tasks require minimal interaction and read-only requests remain read-only.
- [ ] Progress is accurate, context preserves decisions and unnecessary planning overhead is reduced.

### Gate 6 — Comparative effectiveness

- [ ] Frozen baselines evaluated and correctness thresholds satisfied.
- [ ] Performance, cost and unsupported capabilities documented.

### Gate 7 — Release

- [ ] README, changelog and version metadata aligned.
- [ ] Migration instructions verified and support matrix published.
- [ ] Exact release candidate independently qualified and known limitations documented.
- [ ] Publication and global installation remain separate, explicitly authorized actions.

## Recommended implementation order

| Wave | Milestones | Deliverable |
|---|---|---|
| 1 | M0 | Measured baseline and acceptance contract |
| 2 | M1 | Adaptive specifications and verification representation |
| 3 | M2 | Complete verification and acceptance enforcement |
| 4 | M3 | Production host integration |
| 5 | M4 and M6 | User experience and real-world development |
| 6 | M5 | Recovery, interruption and concurrency qualification |
| 7 | M7 | Independent benchmarking and release qualification |

Build necessary recovery safeguards alongside earlier milestones. Wave 6 focuses on full-system validation and remaining gaps. Run independent work in parallel only where responsibilities and affected files permit it.

## Definition of done

A user should be able to open an existing repository and ask for the following.

> Understand this application, plan the requested feature, keep my current model as the orchestrator, use Terra as the worker, consult Astra for architectural decisions, follow SDD and TDD, implement and verify the feature, and only interrupt me for meaningful decisions.

The system should then be able to do the following within the host's verified capabilities.

1. Understand the applicable codebase.
2. Discover available harness capabilities.
3. Preserve the original instructions.
4. Select proportional planning depth.
5. Establish acceptance criteria.
6. Assign appropriate verification methods.
7. Obtain necessary approvals.
8. Dispatch authorized workers.
9. Independently observe development evidence.
10. Detect ineffective tests and regressions.
11. Recover from interruption.
12. Preserve completed work.
13. Conduct independent review.
14. Verify integrated behavior.
15. Report accurate completion and limitations.

When a host lacks a capability, explain what remains unavailable, preserve valid progress and identify the next authorized step. Never manufacture evidence or silently weaken verification.

The release keeps six skills, adds no mandatory dependencies and connects user intent to approved requirements, worker activity, verification and delivery. The eight milestones, three verification methods, 64 edge cases, 20 benchmark scenarios and seven gates define the proposed scope. Publishing this plan does not authorize implementation or release.
