<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/wordmark-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/wordmark-light.png" />
    <img alt="Bongbetic" src="assets/wordmark-light.png" width="300" />
  </picture>
  <h1><code>bong-skills</code></h1>
  <p>Software engineering skills for coding agents.</p>
</div>

Bong Skills is a six-skill pack for spec-driven software work, distributed in a skills.sh-compatible layout. The v10 candidate keeps the current session in charge by default and separates the orchestrator from the implementer. It replaces the former Herdr integration with a host-neutral decision and recovery interface.

**Candidate status:** The ordinary CLI can assess supplied role observations, inspect a candidate migration, lint local plans and return supported read-only projections. It does not authenticate host observations or provide the trusted host integration needed to activate an installation, grant protected access, dispatch a worker, execute protected checks, publish, or clean up. Those actions remain on hold. No live host, cross-harness direction or tracker provider is qualified by this repository's synthetic checks. Do not use the candidate as a complete autonomous delivery workflow.

## Quickstart

For a safe local draft, ask your agent to plan the desired change without coding or publishing. Read the draft and approve only the behavior and scope you want. This needs no installation, tracker authentication or role interview.

For installed operations, inspect a migration preview from an independently trusted candidate first. Until a trusted installation authorizer is integrated, activation and protected workflow actions remain on hold. The steps below explain this boundary.

## Skills

| Skill | Purpose |
| --- | --- |
| `setup-bong-skills` | Inspect and plan a project installation or upgrade. |
| `bong-plan` | Agree on the observable result, decisions, checks and a proportional plan. Local planning needs no setup. |
| `bong-prototype` | Obtain approval for affected UI screens before production UI work. |
| `bong-triage` | Clarify and classify a scoped issue queue. |
| `bong-orchestrate` | Coordinate authorized work, recovery and independent acceptance when the host can enforce the required boundaries. |
| `bong-review` | Independently evaluate the exact candidate, evidence and user journey. |

## Project installation and upgrade

The candidate's Python runtime uses the standard library. Git and a provider CLI are required only for operations using them. Possessing a tool or authentication is not a grant to contact a service. The project uses the configuration in `skills/setup-bong-skills/templates/config.example.json` as a starting point. It does not store personal worker model choices in shared configuration.

Obtain a separately trusted complete candidate source. From that source, the migration preview can inspect an existing project without writing to it or executing its old runtime:

Set `TRUSTED_CANDIDATE` to the absolute path of the independently trusted package root and `PROJECT` to the absolute project path. Then run:

```bash
python3 "$TRUSTED_CANDIDATE"/skills/setup-bong-skills/scripts/bong_runtime.py --repo "$PROJECT" migrate preview --candidate "$TRUSTED_CANDIDATE"
```

The preview reports the candidate inventory, proposed fingerprint and project state. Inspect it with the owner, preserve existing edits and decisions, and reconcile any missing files, mixed versions, active or uncertain writers, and pending effects. The preview is not an approval or a host capability report.

Activation and recovery require a trusted in-process `installation_authorizer` that independently verifies the project, action, fingerprint, permissions and boundary. The stock CLI provides no such authorizer and therefore cannot perform either operation. Supplying `--evidence` as JSON cannot change that. Once an integrated host is available, obtain approval for the exact candidate and preview, settle old writers and pending effects, and have that host stage a complete generation. The active pointer is `.bong/runtime/current.json`, and the installed generation lives under `.bong/runtime/generations/<inventory SHA256>/skills/`. It verifies pointer, journal and inventory before loading its modules. Never repair an old installation by executing it or by copying individual scripts into `.bong/scripts/`.

An interrupted changeover permits recovery only through the separately trusted source and the trusted authorizer. Recovery evidence must include `generation` and `activation_id` from the preview's `recovery` object, together with the independently verified shutdown and revocation evidence. These identify one particular changeover; supplying them does not grant authority. Restore only when the backup and target are verified and no new or possible effect occurred. After an approval, edit, tracker change, launch or ambiguous external effect, preserve the current state and reconcile first. Never stop unrelated sessions.

For an active verified generation, let the trusted host resolve `$BONG_SCRIPTS` and `$BONG_REFS` to the setup skill's `scripts/` and `references/` directories within that generation. Check the required version before installed operations:

```bash
python3 "$BONG_SCRIPTS"/bong_flow.py preflight --need 10
```

A missing or failed preflight requires reconciliation. It does not authorize using an older installation. `bong_flow.py`, `bong_tracker.py`, `bong_runtime.py` and `bong_worktree.py` are the four public CLI entry points. Other Python modules are libraries. The runtime exposes `host pairing`, `host assess`, `host elevation`, `authority status`, `migrate preview`, `migrate activate`, `migrate recover`, `recover-attempt`, `failure`, `advisor-request`, `advisor-answer` and `resolve-failure`. Host snapshots and runtime projections are supplied observations. They are never authenticated evidence by themselves.

## Choosing roles

Only an implementation request prompts role choices, and only for choices the user has not already supplied:

1. **Who orchestrates?** Keep the current session, which preserves its selected model, effort and permissions, or choose another agent and an explicit transfer.
2. **Who implements?** Choose a fresh worker using the orchestrator's model when the host guarantees it, a particular available worker model with an optional strict difference, or an agent in another harness.

Show the resolved pairing before work starts. An explicitly named worker stays attached to its selected harness. If the orchestrator transfers, only a relative “same model” choice follows the destination. An undisclosed current model can continue the existing session. A new worker cannot be claimed to match it without a reliable guarantee. Exact model and effort require an enforceable binding, and strict difference requires proof of distinct canonical models or an authenticated inequality assertion. Unknown or mismatched identity holds the request. Do not substitute a different choice automatically.

A live host must independently establish the current session, policy, checkout, isolation, permissions, identity and recovery capabilities. Recheck at selection, resume, transfer, immediately before launch and before elevation. Native delegation, automatic cross-harness work and supervised handoff are distinct routes. An external handoff needs permission for its recipient and bounded content. A copied handoff cannot transfer authority. No role choice grants edits, provider access, spending, publication or merge.

New worker launches and supervised claims honor `runtime.worker_timeout_ms` from the authoritative project's configuration. The requested whole-second limit must fit that value exactly, without rounding; an omitted setting defaults to 1,800,000 ms, and the host request also has a 600-second maximum. Missing or invalid configuration holds a new launch. Recovery of an already submitted attempt remains available with its original request and a separately bounded lookup, even if the configuration later changes.

After a valid acknowledgement is recorded, later lookups and independent launch evidence must match its protected handle. A supervised claim with an unverified or lost acknowledgement stays on hold for independent reconciliation. It is not claimed again automatically. This requires a trusted host integration and an independent observer. A fixture or claimed report does not qualify a live host.

## Planning and verification

The approved specification governs behavior. Record the user, current and desired result, boundaries, failure and recovery cases, contracts and stable acceptance conditions. Derive tasks and checks from that revision. Apply planning review by risk: inspect a wording change directly, use a short ordered plan for a bounded reversible change, and obtain independent readiness review for a shared contract, uncertain interaction or multi-component journey. Permission, money, deletion, sensitive data, migration and operational risk also need a specialist and decision owner. Consult the chosen advisor on material architecture. A changed behavior, boundary, proof or risk creates a new revision and reopens affected work.

New or changed testable behavior requires an independently observed Red on unchanged production for the intended reason, a scoped implementation, the same check passing, relevant regressions and refactoring or an explicit no-refactor decision. A crash, skipped case, zero discovery or changed assertion cannot establish Red. Existing behavior uses characterization, and an approved exception receives no TDD credit. A protected observer and check runner must be outside worker control. Every command needs current authorization for its exact arguments and directory. A tracker field is only a proposal.

Use `literal:pages/[id].tsx` for a literal filename and `glob:src/**` for a pattern. A format 2 plan maps requirements to tickets and uses conditions such as `- [ ] AC-1: REQ-1 The saved draft appears after reload`. Account for both ends of a rename, shared manifests and migrations. Uncertain overlap serializes work. One coordinator and one writer are the initial limit until parallel isolation and capacity are qualified.

Independently review the exact candidate and evidence in a fresh context, then verify the assembled journey against the current base. A passing component suite cannot substitute for a broken end-to-end result. Preserve failed cases, repairs and unresolved human observations. A changed head, base, rule or hold invalidates affected readiness. Publication requires its own current grant. A person rechecks the actual provider limits and makes the merge decision.

A trusted integration can close an individually reviewed and integrated child, or a resolved human-only child, before the whole build is accepted. Each close needs its own exact grant, fresh tracker and hold checks, and a revision-bearing readback. Record a human observation with the trusted tracker and independent observer. Unresolved blockers hold it. Release a settled integrated claim with separate authorization before assigning overlapping work. Finish and publication still require exact-build acceptance.

A managed dependency is complete only when its current closed revision and hold-free tracker details match its protected completed close. An out-of-band or uncertain close requires reconciliation before dependent work can proceed.

For interrupted GitHub parent issue or proposal creation, a trusted host can inject a GET-only `get_json(relative_path)` into `github_creation_readback(repo, kind, payload, operation_id, get_json)`. The reader performs no writes. It checks marker candidates, remote identities and content, and proposal refs and commit IDs. The host must supply trustworthy, complete GitHub responses. This helper does not authenticate the transport or establish approval. Missing, ambiguous or stale evidence holds reconciliation. Older proposals without the parent marker require manual reconciliation.

Standard labels: `spec`, `ticket`, `prototype`, `needs-triage`, `needs-grilling`, `needs-human`, `ready-for-agent`, `in-progress`, `in-review`, `blocked`, `advisor-consulted`, `awaiting-merge`, `review-security`, `review-data`, `review-api`, `review-money`.

## Development and qualification

Repository development requires Python 3.13 for the documented development environment. The shipped scripts have no third-party Python dependencies. To run the repository's full checks when authorized:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/verify.py
```

`python3 scripts/verify.py --group standard` runs the standard suite without development packages. `--group dev` runs development checks. A static or synthetic pass cannot qualify a live host, provider, migration or release. The disposable rehearsal and GitHub, Gitea and GitLab provider matrix are in `tests/evals/smoke.md`. Qualify the exact frozen candidate, report limitations, and obtain separate authorization for real accounts, resources and publication.

Platform note: the protected lock and migration implementation requires a platform with `fcntl` support. Unsupported environments must hold protected operations.

## License

GPL-3.0-or-later. You may redistribute and modify the project under version 3 of the GNU General Public License, or any later version. See [LICENSE](LICENSE).
