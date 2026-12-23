---
name: bong-release
description: Use when a delivered plan with a release gate needs staged rollout, operator handoff, monitoring, or rollback.
---

# bong-release

`<scripts>` is the full path to the `setup-bong-skills/scripts` folder beside this skill's folder.

The release pipeline is opt-in: plans with `omit.release` finish at `REVIEWED` and never load this skill. Local delivery never authorizes a deployment. The operator runs the project's existing release tools; Bong only records proposals, reported approvals, and matching receipts. Read `references/schema.md` for the release gate JSON, required checks, and operations fields.

## Operator handoff

1. Read the approved runbook and confirm the exact reviewed artifact, destination, and prerequisites.
2. Preview the step with `python3 <scripts>/bong_build.py release <plan> --step staging --compact` (then `rehearse`, `canary`, `promote`, `verify`, `monitor`; `rollback` is a separate action after production exposure).
3. Show the exact proposal, artifact digest, target, risks, and recovery plan to the user. Each step needs explicit approval: only after they say yes, run the command in `next` with `--approve`. Only the latest preview token is valid.
4. Give the operator the pending request and artifact. If the candidate changed, stop and reconcile the request. Never repeat an uncertain action. Run `python3 <scripts>/bong_build.py release <plan> --compact` to recover a pending request.
5. Record the operator's outcome with `python3 <scripts>/bong_build.py release <plan> --result <file> --compact` (or `--result -` via stdin). Copy `request`, `step`, `commit`, and `artifact` from the pending request, add boolean `passed`, a short non-secret `evidence` ref/URL (≤ 240 chars), `checks`, and `metrics`. Results are reported, never independent proof.
6. A failed check or signal limit halts advancement. Repeat a failed `staging` or `rehearse` step only after remediation and new approval. For production failures, escalate to the owner and propose `rollback`. A verified rollback ends that rollout.
