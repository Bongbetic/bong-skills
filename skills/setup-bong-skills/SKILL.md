---
name: setup-bong-skills
description: Use when the user wants to start using Bong Skills in a project, check that it can run here, or add the project documents.
---

# Set up Bong Skills

Bong Skills needs no installation in the project. The skills run from where they were installed, and the controller keeps its records outside the project. The scripts are in this skill's own `scripts` folder. Below, `<scripts>` stands for the full path of that folder. `references/protocol.md` describes the controller's commands and records, `references/host-tools.md` the harnesses, `references/human-decisions.md` how the user's decisions are asked and recorded, and `references/interview.md` the setup questions.

1. **Check the tools.** Run `python3 --version` (3.10 or newer is needed) and `git --version`. Then run `python3 <scripts>/bong_build.py capabilities` to see which harness this is and which models it offers. If the harness is unclear, ask the user which one this is and run it again with `--harness <name>`. Show the user what is missing, if anything.
2. **Offer the project documents** from this skill's `templates` folder: `AGENTS.md` (instructions for agents), `docs/context.md`, `docs/rules.md`, `docs/principles.md` and `docs/design.md`. List the ones the project lacks and copy only those the user picks. Never overwrite an existing file. For an existing one, show what the template would add and let the user decide.
3. **For the rules,** ask: "What project-specific rules must we follow? What should we avoid?" Write the answers to `docs/rules.md`. No rules is a valid answer.
4. **For the design,** ask whether the project has a user interface. If it does and the design is not settled, offer "Decide later" and keep `docs/design.md` pending.
5. **An older installation:** if the project has a `.bong/runtime/` or `.bong/scripts/` folder or a `.bong/config.json` from Bong v9 or v10.0, it is left untouched and not run, and its settings are not taken over. Tell the user to finish or abandon its open work with its own copy first, and that they may delete it once no older session uses it.
6. Inventory existing local checks, CI, build artifacts, deployment, rollback and monitoring tools from project docs. Record gaps. Never run release commands during setup.
7. Tell the user how to start: ask for a plan, and bong-plan takes it from there.
