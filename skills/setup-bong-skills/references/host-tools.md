# Harnesses

`python3 bong_build.py capabilities` (in `setup-bong-skills/scripts`) reports which harness runs the session, how it was detected, the models it lists and how it starts a fresh agent. Everything harness-specific lives in one table in the harness module beside it. No skill names a particular harness's tool.

- **Detection.** A harness sets its own markers in the environment, and the nearest harness process decides when one runs inside another. If detection is unclear or wrong, the user states the harness and the session passes it with `--harness <name>`. Nothing is guessed, and harnesses are never mixed.
- **Models.** The list is what the harness reports. A listed model may still be unavailable to the account: the first start confirms it, and a failure goes back to the user with no silent substitute. The worker and reviewer are chosen when a plan is accepted, and the architecture reviewer when a design is ready. Choices are remembered per harness in the user's own settings.
- **Fresh agents.** The session starts workers and reviewers with its harness's own subagent tool. A harness without one uses a fresh session of the same harness, given the brief file's path. A clean exit with an empty answer is not a result.
- **Any other harness** works through the same commands by hand: the controller prepares the worktree and the brief, and the user starts a fresh session.
- **Sandboxes.** A harness may refuse to create branches, worktrees or files outside the project in a restricted mode. The controller reports the refused command, and the user decides whether to allow it.
- **Questions.** Only the session that coordinates asks the user. It uses the harness's own question tool when there is one, otherwise the chat.
