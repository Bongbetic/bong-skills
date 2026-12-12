# Project Rules

Project-specific constraints and verification commands. Precedence is defined in [`AGENTS.md`](../AGENTS.md).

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

Check commands live only in `.bong/config.json` under `checks`.

## 6. Conventions

<!-- Naming, error formatting, test idioms, branch/commit message conventions. -->

## 7. Domain Invariants

<!-- Code must never violate (e.g., money rounding, units, UTC timestamps, idempotency keys, state transitions). -->

## 8. Orchestration & Human-in-the-Loop Boundaries

<!-- Remote/tracker lock summary and list operations that always require `needs-human` tickets (secrets, DNS, billing, prod cutovers). -->

## 9. Rules

<!-- After asking the user, add one visible line here. Use "Rules decision: confirmed"
for approved rules or "Rules decision: none" only for an explicitly empty list. -->

One rule per line: `- R<n> [must|should] <rule text> | applies: <glob>[, <glob>] | check: <command>`.
Optional: `applies` (none = every ticket), `check` (passes on exit 0). Max 30 rules, 160 characters each. Only the user changes this file; agents propose, the user decides.

<!--
- R1 [must] Domain code never imports UI | applies: src/domain/**
- R2 [must] Never force-push or rewrite published history
- R3 [must] No .env file in src | applies: src/** | check: test ! -e src/.env
-->
