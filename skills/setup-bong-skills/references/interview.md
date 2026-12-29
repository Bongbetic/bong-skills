# Setup questions

Look at the project first and ask only what is still open. Keep existing decisions, design, and rules. Show any change before writing it. Record environment variable names, never values.

Ask "What project-specific rules must we follow? What should we avoid?" when no current answer exists. Keep existing rule IDs. No rules is valid. Only write to `docs/rules.md` if the user picked or already keeps it.

Ask whether there is a user interface. With none, write `Status: none` in `docs/design.md` (if picked). With one, if `docs/design.md` is missing or `Status: pending`, offer to run `bong-prototype` immediately to establish tokens and iterate a clickable preview (or lock tokens directly), or offer "Decide later" (writing "Discuss before prototyping" and keeping `Status: pending`). `bong-prototype` records the actual approval (`Status: active`).

Model defaults: offer the worker, reviewer and architect picks from `model_menu` as `SKILL.md` step 1 says, and save only the picks. Skipping means each plan decides; `host-tools.md` (Models, Choices) has the rules. Defaults are never approval for a plan, and never go in the project.

Starter docs, offered from `templates/`: `AGENTS.md`, `docs/context.md`, `docs/rules.md`, `docs/principles.md`, `docs/design.md`. Copy only the picked ones; never overwrite an existing file.

Output: offer compact output and automatic advance (`config --compact on --auto-advance on`), with "on" recommended. Save it only if the user agrees; unanswered stays off. Advance still stops for approvals (plan accept and the push decision at delivery), for failed or stopped tickets, when a step warns, and after each merge that leaves tickets: the merge output carries `session_hint`, and its `next` is the command for the new chat (`resume`, or the next ticket's begin). Advance does not begin that ticket in the same call.
