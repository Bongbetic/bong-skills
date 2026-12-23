# Harnesses & personal config

`python3 bong_build.py capabilities` (in `setup-bong-skills/scripts`) reports which harness runs the session, how it was detected, listed models, delegation mechanism, and installed tracker CLIs (`gh`, `gt`, `glab`). Everything harness-specific lives in the harness module beside it. No skill names a particular harness's tool.

- **Detection.** A harness sets environment markers; the nearest process decides when nested. If detection is unclear or wrong, pass `--harness <name>`. Never guess or mix harnesses.
- **Custom harnesses.** Optional user-defined entries in `<records_base>/harnesses.json` (keyed by harness name with `markers`, optional `processes`, `binary`, `aliases`, `resumable`, `delegate`) extend detection without overriding built-in harnesses.
- **Personal settings (`bong_build.py config`).** Run `python3 bong_build.py config --show` or set defaults in `<records_base>/settings.json` (`--compact on|off`, `--auto-advance on|off`, `--auto-diagnose on|off`, `--escalation-model <model>`). Model choices are remembered per harness here, never in the project.
- **Models.** Listed models may still be unavailable to the account: the first start confirms availability, and failures return to the user with no silent substitute.
- **Fresh & resumed agents.** Start workers and reviewers with the harness's own subagent tool (or a fresh session of the same harness). On resumable harnesses, resume the worker within tries 1–2 using `delta_file`; start fresh on try 3 or model switch. Reviewers are always fresh. A clean exit with an empty answer is not a result.
- **Sandboxes & questions.** If a restricted sandbox blocks branches, worktrees, or external records, the controller reports the refused command so the user decides. Only the coordinating session asks the user.
