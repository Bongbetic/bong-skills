# Live qualification evidence

The checker runs locally and never installs, deploys, launches models or authorizes an action. Use private disposable accounts and a separate evidence directory. Keep raw conversations, private data and credentials out of all files. Use a new directory for each candidate. The examples assume a shell in the candidate checkout with `EVIDENCE` set to the absolute private directory.

## Before testing

1. Commit the candidate when authorized. Use a clean detached checkout of the full approved commit. Run `python3 scripts/qualification.py`. An inventory is never a pass. The checker compares the skill files, executable status, rehearsal instructions, measurement guide and both checker scripts to Git HEAD. A mismatch sets `frozen` to false and prevents starting or assessing a plan.
2. Have the release owner agree on a positive whole percentage of total model tokens to save in **each** scenario. Set `MIN_PCT` to that number and `APPROVER` to the owner's identifier. There is no default. Record the agreement before collecting usage. Keep the approved plan read-only with the original approval record.

```sh
python3 scripts/qualification.py --min-saving-pct "$MIN_PCT" --approved-by "$APPROVER" > "$EVIDENCE/plan.json"
```

The plan ID binds the target, reported approver, time, revision, package, protocol and required cases. Retain that exact plan. Changing any of these requires a fresh plan and fresh evidence. A reviewer independently checks the approval, time, commit and provenance. Hashes establish consistency only.

## Candidate installation

In an isolated account set `REVISION` from the plan and `CANDIDATE` to a fresh absolute path. Set `INSTALLER_VERSION` to the reviewed exact installer version and record it. Use the detached local source for every install. Check the physical skill directory the harness actually reads. If the harness uses links, verify each target and pass the common physical parent to the checker. Stop on a mismatch.

```sh
git worktree add --detach "$CANDIDATE" "$REVISION" &&
cd "$CANDIDATE" &&
test "$(git rev-parse HEAD)" = "$REVISION" &&
npx -y "skills@$INSTALLER_VERSION" add "$CANDIDATE" -g -s '*' -y &&
python3 scripts/qualification.py --plan "$EVIDENCE/plan.json" --installed-skills "$INSTALLED_SKILLS"
```

Use only disposable projects and accounts approved for each rehearsal. Check the version and file inventory before and after each upgrade. Keep older runtimes inert.

## One evidence file per case

Use the exact case titles from the inventory. Save each redacted observation as a separate regular JSON file beside the results index. Use simple filenames made of letters, digits, underscores and hyphens with a .json extension. Copy the four binding values from the plan. Record a timestamp including its UTC offset. Use the following shape, replacing every example value.

```json
{
  "revision": "<full commit>",
  "package": "<package digest>",
  "protocol": "<protocol digest>",
  "plan_id": "<approved plan ID>",
  "case": "Clean install",
  "harness": "<harness>",
  "version": "<version>",
  "recorded_at": "<ISO timestamp>",
  "discovery": "automatic",
  "outcome": "pass",
  "installed_package": "<verified digest from installed-skills check>",
  "observations": "<expected result, actual checks, affected files and redacted evidence>"
}
```

Include installed_package for clean install and all three upgrades. For the delegation cases record Copilot CLI and pi separately. Only automatic discovery under normal conditions qualifies. Explicit invocation and loading only selected skills are diagnostic runs. Retain those notes separately. Preserve failures and stop for human review. Never omit a failure to obtain a pass.

## Live token comparison

For Compact output and recovery include a `runs` array in the evidence file. Use one harness and version throughout. Record three pairs numbered 1 through 3 for each of success, interrupted, failed and readiness. Each pair has one full and one compact run. Include all 24 unique run IDs. Match the project revision, task and role models across repeats within each scenario. Begin after plan creation. Each run has the following shape, shortened to one call for illustration.

```json
{
  "id": "success-1-full",
  "project": "fixture@commit",
  "task": "add a filter",
  "scenario": "success",
  "pair": 1,
  "mode": "full",
  "started_at": "<ISO timestamp>",
  "quality": {
    "decisions": "approved scope",
    "warnings": "none emitted",
    "findings": "no unresolved findings",
    "evidence": "filter and regression checks passed",
    "review_independence": "separate reviewer",
    "stop_conditions": "no override",
    "final_state": "branch delivered"
  },
  "calls": [
    {"role":"coordinator","model":"model-a","input":100,"cached":20,"file_read":30,"output":12,"retries":0}
  ]
}
```

Use normalized factual summaries for quality. Independently verify both modes against the same expectations. Every summary must match its pair. Include coordinator, worker and reviewer calls. A failed attempt may stop before review. Use [per-call accounting](../../docs/plans/token-usage.md). For each scenario sum all three full runs and all three compact runs separately. Savings equal 100 times the difference divided by the full total. Compare exactly before rounding. Do not substitute synthetic fixtures or estimates for unavailable counters.

## Assessment

Calculate SHA-256 over the exact bytes of each evidence file, for example with `sha256sum "$EVIDENCE/clean-install.json"`. List each case once in results.json using this format.

```json
[{"evidence":"clean-install.json","sha256":"<file digest>"}]
```

```sh
python3 scripts/qualification.py --plan "$EVIDENCE/plan.json" --results "$EVIDENCE/results.json"
```

Exit 1 lists missing cases. Exit 2 indicates invalid inputs or a failed check. Exit 0 with complete true indicates complete reported evidence only. A person must review the underlying observations, correct discovery, roles, all approvals, failure history, usage counters and operator receipts before making the release decision.
