Paste one prompt into a fresh session in a project that has the pack installed, with no other instructions.
For a prompt under "Must trigger", check that the skill under that heading started; for a prompt under "Must not trigger", check that no bong skill started and that the reply does what the note says.
Record pass or fail for each prompt; a prompt that fails in two fresh sessions means that skill's description needs changing.

## setup-bong-skills

Should start when a repository has no `.bong/config.json` or its scripts are out of date, and the user wants to start using the pack.

Must trigger:

- "this repo has no .bong/config.json, can we get it set up for the agent workflow?"
- "I just cloned this project, set it up so the agents can run tickets here"
- "the scripts in .bong are from an old version, bring them up to date"

Must not trigger:

- "what does the checks section in .bong/config.json do?" → no skill: explain it from the docs.
- "my gh login gets a 401 on this laptop, why?" → no skill: troubleshoot the CLI directly.
- "add requests to requirements.txt and pin it" → no skill: ordinary edit.

## bong-plan

Should start when the user wants a feature or project planned, specified or split into tickets before any coding.

Must trigger:

- "I want CSV export on the reports page. Can we plan it out before anyone codes?"
- "plan out the billing feature and break it into tickets I can approve"
- "before we build invites, write up the spec and split it into tasks"

Must not trigger:

- "fix the typo in the README title" → no skill: one-line edit, no plan (scale gate).
- "the billing spec is already published, run its tickets" → bong-orchestrate, since the plan exists.
- "why does the login test fail on CI?" → no skill: diagnose the failure directly.

## bong-prototype

Should start when a UI screen or flow is new or changing and has no approved prototype yet.

Must trigger:

- "we're redesigning the checkout screen, mock it up so I can see it before we build"
- "can you make a clickable version of the new onboarding flow first? I want to approve it"
- "before we touch the settings page, put together a quick prototype I can look at"

Must not trigger:

- "the checkout button is 3px off, fix the CSS" → no skill: edit the existing styles.
- "write the API endpoint that saves settings" → no skill: backend work, no UI prototype.
- "the onboarding prototype is approved in docs/design.md, build the real screen" → no skill: build from the approved prototype.

## bong-triage

Should start when open issues have no workflow label or carry needs-triage or needs-grilling, or the user asks to sort the queue.

Must trigger:

- "go through the open issues and sort out the ones nobody has labelled"
- "clean up the issue queue, a bunch of them still say needs-triage"
- "which of the backlog issues are actually ready to pick up?"

Must not trigger:

- "what's the status of issue 42?" → no skill: read the issue and answer.
- "label issue 42 as a bug" → no skill: one label change, done directly.
- "summarize last week's merged pull requests" → no skill: summarize from git or the tracker directly.

## bong-orchestrate

Should start when a parent spec issue with child tickets exists and the user wants it executed.

Must trigger:

- "run the child tickets under the CSV export spec issue, start to finish"
- "spec 31 is planned and its tickets are ready, go ahead and build it"
- "execute the billing spec through its tickets and tell me when it's ready to merge"

Must not trigger:

- "fix the typo in the README title" → no skill: one-line edit, no ticket run (scale gate).
- "plan out the invite feature from scratch" → bong-plan first, since no tickets exist yet.
- "run the test suite and tell me what fails" → no skill: run the checks directly.

## bong-review

Should start when a ticket branch has passed its gate and needs an independent review before merge.

Must trigger:

- "ticket 14's branch passed the gate, review it before it merges"
- "I want an independent review of the changes for ticket 9 before we land them"
- "check whether the branch for ticket 22 does what the ticket asked"

Must not trigger:

- "review this colleague's pull request for style issues" → no skill: ordinary code review, no ticket.
- "run the test suite on this branch" → no skill: run the tests directly.
- "why did the gate fail for ticket 14?" → no skill: read the gate output and explain it.
