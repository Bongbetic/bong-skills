# Project Rules

Project-specific constraints. Precedence is defined in [`AGENTS.md`](../AGENTS.md).

## 1. Project Overview & End-to-End Journeys

<!-- What the system does, who uses it, core end-to-end flows, explicit non-goals. -->

## 2. Tech Stack & Pinned Versions

<!-- Languages, runtime versions, frameworks, package manager, database, key Context7-verified libraries. -->

## 3. Architecture & Boundaries

<!-- Module ownership, dependency direction (e.g., domain logic never imports UI/DB), external service adapters. -->

## 4. Layout

<!-- Map directories to responsibilities so agents know where code, tests, migrations, configs belong. -->

## 5. Environment Contract

<!-- Required env var names (never values). -->

- Dev start:
- Seed / setup:

## 6. Conventions

<!-- Naming, error formatting, test idioms, branch/commit message conventions. -->

## 7. Domain Invariants

<!-- Code must never violate (e.g., money rounding, units, UTC timestamps, idempotency keys, state transitions). -->

## 8. Orchestration & Human-in-the-Loop Boundaries

<!-- Operations that always need a person (secrets, DNS, billing, production cutovers). -->

## 9. Rules

One rule per line: `- R<n> [must|should] <rule text> | applies: <glob>[, <glob>]`.
`applies` is optional (none = every ticket). Workers and reviewers read these rules; nothing runs them. Only the user changes this file; agents propose, the user decides.

<!--
- R1 [must] Domain code never imports UI | applies: src/domain/**
- R2 [must] Never force-push or rewrite published history
- R3 [must] No .env file in src | applies: src/**
-->
