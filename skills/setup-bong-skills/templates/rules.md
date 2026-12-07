# Project Rules

Project-specific constraints and verification commands. Precedence is defined in [`AGENTS.md`](../AGENTS.md).

## 1. Project Overview & End-to-End Journeys

<!-- State what the system does, who uses it, core end-to-end acceptance flows, and explicit non-goals. -->

## 2. Tech Stack & Pinned Versions

<!-- List languages, runtime versions, frameworks, package manager, database, and key Context7-verified libraries. -->

## 3. Architecture & Boundaries

<!-- Define module ownership, dependency direction (e.g., domain logic never imports UI/DB), and external service adapters. -->

## 4. Layout

<!-- Map directories to responsibilities so agents know where code, tests, migrations, and configs belong. -->

## 5. Environment Contract & Check Commands

<!-- Required env var names (never values) and seed/dev startup commands. -->

- Dev start:
- Seed / setup:
- Format:
- Lint:
- Type check:
- Test:
- Build:
- E2E:

## 6. Conventions

<!-- Naming, error formatting, test idioms, branch/commit message conventions. -->

## 7. Domain Invariants

<!-- Rules code must never violate (e.g., money rounding, units, UTC timestamps, idempotency keys, state transitions). -->

## 8. Orchestration & Human-in-the-Loop Boundaries

<!-- Mirror remote/tracker lock summary and list operations that always require `needs-human` tickets (secrets, DNS, billing, prod cutovers). -->
