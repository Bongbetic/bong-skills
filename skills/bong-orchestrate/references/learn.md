# Recording a lesson

After `finish`, offer once to record a lesson. Write one only if the user agrees and something is worth keeping: a failure that cost a try, a surprise in the tools, a check that caught a mistake.

1. Write one file, `docs/learnings/<lower-case-words>.md`, in this format:

```markdown
# <Short title>

- applies: <the files or folders it is about, such as src/**>
- status: active
- updated: <YYYY-MM-DD>
- retire when: <the change that makes it stale>

## Root cause
<What failed and why, in one or two sentences.>

## Evidence
<The ticket, the try and what was seen.>

## Fix
<What fixed it.>

## Prevention
<The test, check or rule that now catches it.>
```

2. Keep it short and about this project's scope. Never include credentials, private data or a conversation. Bong sends no telemetry.
3. Show the file to the user before saving it. They retire it when it no longer applies.

A lesson is advice. It cannot alter a specification, approve a command or relax a rule.
