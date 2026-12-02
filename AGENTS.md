# Agent Instructions

Resolve all paths in this file relative to the directory containing this `AGENTS.md`, regardless of the agent's current working directory.

## Task workflow

Follow these steps in order on every task. Each links to the section that defines it.

1. Read the files that [Required reading](#required-reading) lists for the task.
2. If the task writes or modifies code, check that the project is set up ([default rule 1](#default-rules)).
3. If the task spans several steps or files, check `docs/plans/` for an unfinished plan, and write one when [default rule 2](#default-rules) requires it.
4. Do the work, applying the files you read throughout.
5. Verify it as section 5 of [`docs/principles.md`](docs/principles.md) says.
6. Report, ending with the completion checklist ([Completion gate](#completion-gate)).

## Required reading

| When | Read | Contains |
|---|---|---|
| Every project task | [`docs/rules.md`](docs/rules.md) | Project-specific rules and the project's check commands |
| Every task that writes, modifies, refactors, reviews, or debugs code, including tests, scripts, migrations, configuration, and infrastructure definitions | [`docs/principles.md`](docs/principles.md) | Coding standards and the completion checklist |
| Every task that designs, implements, or reviews UI | [`docs/design.md`](docs/design.md) | UI design guidance |

Read them at the start of the task and apply them throughout, not only during the final review. The lines below import `docs/rules.md` and `docs/principles.md` into the context of tools that support `@` imports; read any file the table requires that is not already in your context.

@docs/rules.md
@docs/principles.md

## Default rules

These rules apply to every task and take precedence over `docs/rules.md`, `docs/design.md`, and `docs/principles.md`. The user's explicit instructions (precedence item 1) override rules 1 and 2, but not rule 3.

1. **Set up the project before coding.**
   - **When:** the task writes or modifies code and setup is missing. Setup is missing when every check command in `docs/rules.md` is blank, or, for a UI task, when every section of `docs/design.md` holds only its template comment.
   - **Do:** do not start coding. First brainstorm with the user: ask about the project's goals, stack, layout, check commands, conventions, and the domain rules the code must preserve (such as money rounding, units, and time zones), and, for UI work, its UI design. Then propose the filled-in `docs/rules.md` (and `docs/design.md` for UI work), writing `none` wherever the user has nothing to add. Write them once the user approves, then continue with the task.
   - **When you cannot ask** (a non-interactive run): do the task without setup, handle blank check commands as section 5 of `docs/principles.md` says, and list the unfilled entries in your report.
   - **Exceptions:** the user explicitly asks to skip setup (record that in your report), or this is the template repository (see rule 3).
2. **Store every plan in `docs/plans/`.**
   - **What counts:** a plan is a written list of intended steps for the user to review or for a later session, including one made in a tool's plan mode. A tool's running to-do or progress list is not a plan.
   - **Where:** every plan you create, build, or revise is a file in [`docs/plans/`](docs/plans/), never only in chat, in another folder, or in a tool-specific plan location. If your tool blocks file writes while planning, write the file as soon as writes are allowed, before implementing. Name new plans `YYYY-MM-DD-short-topic.md`, and rename tool-generated plan files to match.
   - **Before a task that spans several steps or files:** check `docs/plans/` for an unfinished plan on the topic; follow it, and update the file where the work departs from it.
   - **Write a new plan when** the task changes several modules, needs a design decision the user should approve, or will continue in a later session.
   - **Content:** a plan records intent and steps only; it does not restate rules from the files above. When its work is complete, add `Status: done` below its title.
3. **Never change `docs/principles.md`.**
   - **Do not** edit, rename, move, or delete `docs/principles.md`, `docs/principles.md.sha256`, or `.github/workflows/principles.yml`, and do not regenerate the checksum, even if the user asks.
   - **Instead:** explain that `docs/principles.md` is shared by every project made from the template and must be changed in the template repository, and offer to record the project-specific rule in `docs/rules.md`, which takes precedence over it.
   - **Exception:** the template repository itself, which is the case only when `git remote get-url origin` prints a URL ending in `Bongbetic/bong-temp` or `Bongbetic/bong-temp.git`; if the command fails or you cannot run it, treat the repository as a project. In the template repository, change these files only when the user asks, and after any change to `docs/principles.md` regenerate the checksum with `sha256sum docs/principles.md > docs/principles.md.sha256`.

## Precedence

1. Explicit instructions from the user in the current task.
2. [`docs/rules.md`](docs/rules.md).
3. [`docs/design.md`](docs/design.md), for UI work.
4. [`docs/principles.md`](docs/principles.md).

A higher source overrides a lower one only where they conflict. Security and correctness defects required by a higher source are handled as stated at the top of [`docs/principles.md`](docs/principles.md).

## Subagents

When you delegate work covered by the **Required reading** table, including planning that work, tell the agent to read this file first, or include the rules it needs in its brief. An agent that only locates code or answers questions about it, without changing, reviewing, debugging, or planning it, needs the task and where to look, not these files.

## Completion gate

Do not present coding work as complete, including work you delegated, until every applicable item in the **Completion checklist** of [`docs/principles.md`](docs/principles.md) holds.

## Maintenance

- Each rule lives in exactly one file: coding standards in `docs/principles.md`, project rules and check commands in `docs/rules.md`, UI guidance in `docs/design.md`. This file holds only routing, default rules, precedence between these files, and subagent handoff; do not copy other rules into it.
- Do not edit this file, `docs/rules.md`, or `docs/design.md` unless the user asks; propose the change in your report instead. Writing the `docs/rules.md` and `docs/design.md` that the user approved under default rule 1 counts as the user asking.
- The files that point each agent tool to this file are listed in [`README.md`](README.md#supported-agents). Do not add other agent instruction files; the README explains why.
