# Agent Instructions

Resolve all paths in this file relative to the directory containing this `AGENTS.md`, regardless of the agent's current working directory.

## Required coding principles

**Coding work:** At the start of every task that writes, modifies, refactors, reviews, or debugs code—including tests, scripts, migrations, configuration, and infrastructure definitions—read [`docs/princples.md`](docs/princples.md). Apply every applicable principle throughout the task, not only during the final review.

`docs/princples.md` is the single source of truth for coding standards. Keep its requirements intact unless the user explicitly asks to change them.

## Project rules

At the start of every project task, read [`docs/rules.md`](docs/rules.md) and apply any project-specific rules it defines.

## UI design

At the start of every task that designs, implements, or reviews UI, read [`docs/design.md`](docs/design.md) and apply the user-defined guidance it contains.

## Plans

Store all plan files in [`docs/plans/`](docs/plans/).

## Required completion gate

Before presenting coding work as complete:

1. Evaluate every item in the document's **Completion checklist** and every other principle applicable to the change.
2. Run the relevant project checks and exercise the original scenario end to end where feasible.
3. Resolve failures within the requested scope. Preserve unrelated existing failures and identify them separately.
4. State plainly any required check that could not be run, any unresolved failure, and any unverified behavior. Incomplete or unverified work must not be described as complete.

## Maintenance

When coding principles change, update `docs/princples.md` rather than duplicating detailed rules in agent entry points. `CLAUDE.md` is a symbolic link to this file. For agents with other instruction-file conventions, use a thin reference to `AGENTS.md`; for agents without project-instruction support, include `AGENTS.md` in the initial project context.
