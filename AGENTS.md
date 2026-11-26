# Agent Instructions

Resolve all paths in this file relative to the directory containing this `AGENTS.md`, regardless of the agent's current working directory.

## Required reading

| When | Read | Contains |
|---|---|---|
| Every project task | [`docs/rules.md`](docs/rules.md) | Project-specific rules and the project's check commands |
| Every task that writes, modifies, refactors, reviews, or debugs code, including tests, scripts, migrations, configuration, and infrastructure definitions | [`docs/principles.md`](docs/principles.md) | Coding standards and the completion checklist |
| Every task that designs, implements, or reviews UI | [`docs/design.md`](docs/design.md) | UI design guidance |

Read them at the start of the task and apply them throughout, not only during the final review.

## Precedence

1. Explicit instructions from the user in the current task.
2. [`docs/rules.md`](docs/rules.md).
3. [`docs/design.md`](docs/design.md), for UI work.
4. [`docs/principles.md`](docs/principles.md).

A higher source overrides a lower one only where they conflict. The conflict-handling rules in `docs/principles.md` still apply: raise a requirement that would introduce a security or correctness defect instead of complying silently.

## Plans

Store plan files in [`docs/plans/`](docs/plans/), named `YYYY-MM-DD-short-topic.md`.

## Completion gate

Do not present coding work as complete until every applicable item in the **Completion checklist** of [`docs/principles.md`](docs/principles.md) holds. Incomplete or unverified work must not be described as complete.

## Maintenance

- Each rule lives in exactly one file: coding standards in `docs/principles.md`, project rules and check commands in `docs/rules.md`, UI guidance in `docs/design.md`. This file only routes to them; do not copy rules into it.
- `CLAUDE.md` is a symbolic link to this file. For agents with other instruction-file conventions, add a thin reference to `AGENTS.md`; for agents without project-instruction support, include `AGENTS.md` in the initial project context.
