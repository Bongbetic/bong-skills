# Setup questions

Look at the project first and ask only what is still open. Keep existing decisions, design and rules. Show a change before writing it. Record the names of environment variables, never their values.

Ask "What project-specific rules must we follow? What should we avoid?" when no current answer exists. Keep existing rule IDs. No rules is a valid answer.

Ask whether there is a user interface. With none, write `Status: none` in `docs/design.md`. With one, show existing approved designs and ask for references, flows, colours, type, components, states, accessibility and screen sizes. Offer "Decide later". If deferred, write "Discuss before prototyping" and keep the design pending. `bong-prototype` records the actual approval.

Model choices are asked when a plan is accepted, not at setup. They are remembered per harness in the user's own settings, never in the project.
