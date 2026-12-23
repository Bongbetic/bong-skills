# Setup questions

Look at the project first and ask only what is still open. Keep existing decisions, design, and rules. Show any change before writing it. Record environment variable names, never values.

Ask "What project-specific rules must we follow? What should we avoid?" when no current answer exists. Keep existing rule IDs. No rules is valid. Only write to `docs/rules.md` if the user picked or already keeps it.

Ask whether there is a user interface. With none, write `Status: none` in `docs/design.md` (if picked). With one, if `docs/design.md` is missing or `Status: pending`, offer to run `bong-prototype` immediately to establish tokens and iterate a clickable preview (or lock tokens directly), or offer "Decide later" (writing "Discuss before prototyping" and keeping `Status: pending`). `bong-prototype` records the actual approval (`Status: active`).

Model choices are asked when a plan is accepted, not at setup, and remembered per harness in personal settings (`bong_build.py config`), never in the project.
