# Changelog

All notable changes to bong-skills are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [10.7.1] - 2026-12-29

### Changed

- **Smaller coordinator output:** compact output leaves out empty and default fields (for example `worker_resumable: false`, zero retry-ledger counters and empty lists). `full_tests` is kept at `green` and `finish`, and `model_menu` is always kept because its empty lists say why they are empty. Failed-try problems and red details drop frames from the standard library, site-packages, Node internals and Bong's own runner, matched by exact path, and this run's temporary checkout path only; relative paths and URLs never change. Frames inside this run's own folder stay unless they are in site-packages, dist-packages or node_modules. Assertion lines, messages, project frames and the full log stay. A file named like the runner or unittest is project code, and if every frame would drop, the last one stays.
- **Shorter briefs:** a brief names its folder once, and its Sources line gives documents relative to that folder. Review and final briefs name their copy twice, in the work line and in the `git -C` diff command, which works from any directory; worker and repair briefs name the folder once. A source over 8 KB with no hinted section gets its size and where to look: the first line of its ticket's requirement, or a search for the ticket's requirement IDs and headings. The final review reads such a source in parts and still compares all of it.
- **General sections of a source:** a test, implementation, repair, review or final brief names the sections of each current source that may apply to every requirement, with their lines. Rule-like headings come first, then document order, at most 8 per document and 500 bytes per brief, and the brief says how many are left out. Rule-like text of 1,200 bytes or less is quoted as data; a reviewer is asked to check the result against these. Sections the brief already inlines and `docs/rules.md` are not repeated. A source with no requirement IDs names only its rule-like headings. Warm-worker deltas never carry this, and a source with no such section adds no line.
- **Requirement wording:** each requirement's wording is up to 600 characters (was 300) and is read through its whole paragraph, up to a blank line, heading, list item or ID line. The earlier reader stopped two lines after the heading, which cut the last sentence of REQ-121. A cut is always marked, between words, as `… (cut; continues at line N)`, and plan-row wording gets the same mark. A brief quotes up to 2,000 bytes (was 1,500), the note about left-out requirements included, and says `N more requirements are not quoted: IDs.`
- **Warm-worker deltas:** a repair delta sends only the new problems and the stop rule. The edit and commit rules stay in the first brief the worker already has.
- **Stopped-ticket resume:** `resume` gives the step for a single open ticket once, in `next`; with several open tickets, each step is in `next_by_ticket`.
- **Reference files:** `setup-bong-skills/references/protocol.md` has one line per command; flags are listed by `--help`, and every behaviour rule it carried is kept. `bong-plan/references/plan-format.md` is tightened with every rule kept. The finish row says when a full-suite pass is reused: for that commit, or when only the plan's own documents changed since. `bong-plan/SKILL.md` says that rules in a source that apply to every requirement go into `docs/rules.md` (with the user's agreement) or into each affected ticket's criteria; its source-ID bullet and the unnumbered-source clause were removed, because `plan-format.md` already states both. The Playwright adapter example moved from `readiness.md` to `bong-plan/references/readiness-adapters.md`, which is read only when a non-JSON runner is wired into `checks.e2e`.
- **Budgets:** the `protocol.md` budget is now 4,700 bytes (was 5,908), because the file is now about 4,675 bytes. The `readiness.md` budget is 3,700 bytes, and `bong-plan/SKILL.md` stays within 3,000 bytes.

### Fixed

- **General sections:** an ID-like token in prose (`INV-0001`, `P-256`) no longer hides a section; only a line that makes an ID a requirement does. Setext headings (text over `===` or `---`) and a line of bold text count as headings for general sections, and YAML front matter is not read. Requirement detection is unchanged. The large-document labels send the reader to general rules, constraints and conventions, whatever their heading style.
- **Resume:** with one open ticket, `resume --compact` gives the full step in `next` again, checked against its brief and delta files. With several, each step in `next_by_ticket` is checked the same way, and a deleted or changed brief is given inline in `inline_briefs`, with the warning.
- **Resume with several open tickets:** each step keeps its real brief and delta paths while those files are intact, with and without `--compact`. A step whose files changed or went missing keeps the paths that survive. When a delta file is missing, the step now reads "start a fresh worker with the brief at <path>; its delta file is missing".
- **First handoff of a non-tdd ticket:** a check, characterize, refactor or inspection ticket's first handoff is its full brief, because no worker exists yet to resume. Its delta says "Do not commit." again.
- **Failure text:** only Node's own internal modules are dropped (`node:internal/`, and the known `internal/` names of Node), so a project's own `internal/` folder stays.

### Maintenance

- `scripts/measure_tokens.py` compares a controller outcome with an empty value and a missing one as the same outcome, since compact output omits empty fields. Non-empty differences still fail the comparison.

## [10.7.0] - 2026-12-29

### Added

- **Full test suite:** an optional `Full tests:` header line names one plain command for every test. `green` runs it after Verification (unless identical), merge runs it on the assembled commit, and `finish` runs it on the plan's head before the final review. A pass is reused for that commit; a failure or a not-run result runs again on the next finish, and the refusal says that rerunning finish repeats the suite. A failure is a failed try that names the existing tests that broke. A run with zero tests is `not run` until a passing suite covers the work being tested, and a failure after that; it is never a pass. A pass covers the work when it was recorded for the plan (its base check or a full run) or for a merged ticket, and its commit is in the tested history. Abandoned and unmerged attempts never count. Lint and accept warn `full-tests-missing` with a suggested line when code tickets have none, and error when a Readiness section exists.
- **Repairing a failing suite:** a plan may start on a failing suite only with the header line `Full tests now: failing`, which the user approves. The base check is skipped, a failing suite at green or merge is a warning with the end of the log (not a failed try), the worker and reviewer briefs say the suite was failing at the start, and finish still needs a pass. Without a `Full tests:` line, the header is a lint and accept error.
- **Regression `full-tests`:** a readiness regression check may be `"full-tests"`, which needs the `Full tests:` line and a passing run on the delivered commit. Plan scaffolds emit both.
- **Requirement IDs:** any ID style (`REQ-1`, `FR-12`, `NFR-2.1`, `REQ-FUN-001`, `US-3`) is accepted; `AC-n` is not. Every ID leading a heading, bullet, numbered item or first table cell in a current source needs a `Requirement` row or a deferral. Unmapped IDs are stored at accept; the user approved the plan without them, the final review blocks on one only if the plan's Goal claims it, and delivery lists them.
- **Deferred requirements:** one `- Requirements deferred: <IDs> | <reason>` row defers a list or same-prefix numeric ranges (`FR-6, FR-9..FR-40`) for later phases, at most 500 IDs. Malformed, reversed or duplicate entries, and an ID both mapped and deferred, are refused. Outputs show the compact form, and the unmapped-IDs warning suggests this row.
- **Sources comparison:** when a plan has current sources, the final review compares them with the result and blocks on any requirement in the Goal that is neither built nor deferred.
- **Criterion requirement link:** `- [ ] AC-1 (REQ-1): text` (with `(keeps)` where needed) links a criterion to a requirement.
- **Delivery notes:** `finish` output repeats the source-changed warning, warns when the target branch moved since the plan base (not when the delivered commit is already in it), names UI tickets whose visual check was not performed, and lists non-blocking review findings (capped).
- **Readiness text:** a Readiness section may hold text and HTML comments around its one ```json block. Readiness check commands that name a local script are refused at lint and accept unless the script is tracked in HEAD or allowed by a ticket's Touches.
- **Final requirement evidence:** when the final review brief asks for it, a pass must give evidence for each non-deferred requirement ID.
- **Full-suite decision:** `Full tests: none | <reason>` records that the user approved running no suite; `accept --require-readiness` refuses a code plan that does not decide on the full suite, and lint errors on it when a Readiness section exists.
- **Unnumbered sources:** a plan with several tickets, or standard or critical risk, that cites sources with no requirement IDs and no requirement rows gets one warning to number the requirements in the plan's rows, using the source's own words. A delivery lists requirements that are neither built nor deferred as a note.
- **New plan sources:** `plan new` lists `docs/context.md` only when it exists, otherwise existing requirement-style docs under `docs/`, otherwise a placeholder that lint reports.
- **Requirement wording in briefs:** the test, implementation and review briefs quote the source's own wording for each requirement the ticket maps: the matching line or heading and the lines after it, 300 characters each, 1500 per brief. Text already inlined through Source sections is not repeated. A worker stops on a contradiction, and the reviewer blocks on one. When no source line numbers an ID, the brief quotes the wording of its plan row (`| FR-1 (plan): ...`), within the same caps; the final review brief does the same.

### Changed

- **Review passes:** a pass verdict with any blocker finding (default severity included) is refused. Every ticket review pass needs `criteria` evidence for each criterion, when the brief asked for it.
- **Red re-records:** a re-recorded test is kept with its tree; the next review diffs the first recorded tests against the latest red tree (HEAD for attempts begun before this version) and blocks a weakened check. At red, Touches refusals say only test files may change.
- **Test brief:** asks the worker to update now any existing test whose expected behaviour the ticket changes on purpose. A failing full suite names both ways forward: fix the code, or record the change with `red --redo` (and `amend --add-touch` for a test file outside Touches).
- **Final reviewer:** receives every current source, including `when: planning` and conditional sources that match no ticket. Lint warns for a conditional source that no ticket matches.
- **Architect default:** the `Reviewer:` free text is stored as the architect model only when it exactly matches a listed model name.
- **Lint `next`:** the accept step names `--require-readiness` when the plan has a Readiness section, and lint warns `readiness-missing`.
- **Finish advice:** a full-suite failure names the repair that works for the plan. A readiness plan is revised in place, because `accept --onto` refuses an undelivered readiness plan; a legacy plan may take a follow-up plan with `accept --onto`.
- **Auto-advance:** `auto_advance` only saves passing `--advance` for direct runs. bong-orchestrate always passes `--advance` on `green`, `review` and `finish`. Setup leaves the setting off unless the user agrees.
- **Skills and docs:** bong-plan, plan-format, readiness, bong-orchestrate, bong-review, protocol and the README describe the rules above. `--parallel N` applies to every begin while attempts are open; `--deliver-with-findings` is for legacy plans without readiness. The README lists all five verification styles.

### Fixed

- **Scaffolds:** plan scaffolds lint clean once their placeholders are filled, including greenfield plans whose criteria are all mapped.
- **Requirement matching:** `FR-1` no longer matches `FR-12` or `FR-1.2`. An ID in prose such as UTF-8, SHA-256 or ISO-8601 is not a requirement. A source ID counts in a heading, a list or checkbox item, a table cell, or a plain line with a colon or dash after the ID; names such as GPT, HTTP, COVID and PHASE are excluded.
- **Amend and keeps:** `amend --mark-keeps` marks a linked criterion (`AC-1 (FR-1): text`), refuses a criterion the ticket does not have, and refuses one already marked. A red refusal for an already-holding criterion gives the approved steps and says a keeps criterion needs a test whose name holds its ID.
- **Undeclared links:** a criterion linked to a requirement with no row (`AC-1 (FR-7)`) is an error, as an undeclared `REQ-7` is.
- **No-rows warning:** names a real source ID and shows both row forms.
- **Crashed suites:** a suite that crashes (a collection or setup error, or no result) is a failure, not a run with no tests. Only exit 0 with no tests, pytest's exit 5, and unittest's `NO TESTS RAN` without errors count as not run; see the npm, Jest and Vitest entry below for exit 1.
- **Go packages:** `go test` output with `[no test files]` counts as no tests, and passes only when some package ran tests.
- **No-test JS runs:** an npm, Jest or Vitest run that exits 1 and reports no tests is not run until a passing suite covers the work, and a failure after that. Any failure line (an `Error:` line other than npm's `Error: no test specified`, mocha's `N failing`, TAP `not ok`, `✖`, `error TSnnnn`), or a summary that ran tests, makes the run a failure; npm's own `npm error` lines do not. With npm's script headers, every script other than npm calling npm again must show its own no-tests line, so a package that prints anything else is a failure. With exit 1, `jest: not found` or `command not found` is a failure too. A workspace where one package has the placeholder script and another passes fails at begin, and the refusal names the package without tests.
- **Run summaries:** a run counts as empty only when every runner summary in its output shows no test ran, so a chained or workspace run with one empty part still counts. Green's `full_tests` gives the reason for a run that was not run.
- **Requirement links on merged tickets:** adding a `(FR-1)` link to a criterion that had none no longer reopens a merged, unchanged ticket; moving, changing or removing an existing link does. The link is stored with the ticket for the final review.
- **Broken-test route:** the route after a failing existing test prints `amend <ticket> --add-touch 'literal:<file>'`.
- **Plan sources with spaces:** a file name with spaces is listed by `plan new` and read by lint and accept.
- **Final review findings:** the delivery output lists the final review's non-blocking findings first, before ticket findings, after a branch or PR delivery and on a repeated finish. A delivery that already lists them as delivered with findings does not list them again.
- **Repair after a blocked review:** the repair brief allows a change to exactly the test that a finding asks for (missing or wrong), and the next step runs `red --redo` before `green`. The first such redo after a blocked review costs no try; with no test changed, the refusal says to run green.
- **Bootstrap plans:** the base suite is not checked while a bootstrap ticket is unmerged, the next ticket begins on the plan branch's tip, and bootstrap tickets are not judged by the full suite.
- **Re-accepting:** a plan keeps its base when accepted again. When its full suite fails before any ticket began, the fixed plan is saved under a new file name; status and resume skip the old plan while another plan is open, and the failure record clears once its base check passes. A plan with carried tickets is never skipped, and the skipped plan's line names its file and the `begin` command that retries it. `status --ticket` works for a ticket in a skipped plan.
- **Readiness scripts:** a script that the plan's Setup command builds, or that git ignores, is no longer refused; an accepted plan's scripts are looked up on its plan branch.
- **Finish reuse:** finish reuses a passing full-suite result when the only changes since the tested commit are this plan's own documents.
- **Review findings:** `review --advance` shows the last ticket's non-blocking findings too.
- **Accept output:** a missing Out of Scope section is not reported as bypassed lint, and the preview offers `pr` delivery only when the repository has a remote that can take a pull or merge request.
- **Plan-level warnings:** a missing full-suite line and a narrow Verification are one warning, not two.
- **Compact failure output:** compact output keeps 150 characters of the start and 450 of the end of a failing log, where the test summary is. A failing full suite names its two routes in a separate `routes` field.

## [10.6.0] - 2026-12-29

### Added

- **Conditional sources:** a Sources line may add `| when: security, data, api, money, refactor, planning`. A conditional source reaches only the tickets whose review lenses (or `Method: refactor`) match, and it is always included when a ticket names it in Source sections. `planning` never reaches worker or ticket-reviewer briefs. Unknown tokens are refused. Plans without `when:` behave as before.
- **Requirement traceability (opt-in):** a plan with any `- Requirement REQ-<n>: <text> | Tickets: T1, T2` row must map each requirement to tickets whose acceptance criteria mention it, and a criterion may mention only the REQ IDs mapped to its ticket. `| Deferred: <reason>` records a requirement that is not built yet. Tickets without requirements stay legal. Current-source headings with REQ IDs that the plan neither maps nor defers produce a warning. The final review gets a table of requirements and their criteria.
- **Warnings for risky tickets:** a code ticket whose Verification names its own test file, with no regression check in the readiness section, is flagged (breaks elsewhere may go unnoticed). Tickets with more than 6 acceptance criteria or more than 8 Touches entries are flagged as oversized. Both appear in accept preview and plan lint.
- **Resume after a merge:** a merge output with unmerged tickets or a pending final review carries `session_hint`, which names `resume` for a fresh chat. The orchestrate skill pauses there unless the user asked to build straight through. With `auto_advance` on, advance pauses there too (see Changed).
- **Worker review checks:** test and implementation briefs state what the reviewer blocks on, and deep-review lens checks reach workers as well as reviewers.
- **Model menu in accept preview:** the preview's `model_menu` groups the harness's own model list by family, with each family's efforts (for example `Gemini Helium` with `High`, `XHigh`), and names the form to pass (`<family> (<effort>)`). Remembered worker, reviewer and architect models are defaults, and a remembered name the list no longer offers is reported as `unlisted`. Antigravity lists its models with its own listing command; a harness whose listing fails, or that has none, offers its aliases and says so. The skills ask for each model with the harness's question tool, one question per role, and never pick for the user.
- **Stopped-ticket options:** the output of the command that stops a ticket carries `options` (diagnose, continue, amend, abandon), each with the command to run once the user picks it, and `next` says to ask the user to choose one. `status` and `resume` name the choices in `next` and do not repeat `options`. Tracking, delivery and the release pipeline are offered as menus the same way.
- **Setup offers model defaults:** `capabilities` (also outside a Git repository) returns `model_menu` and a `next` that offers worker, reviewer and architect defaults; the choices are saved with `config`, and the user may skip them. With an unknown or conflicting harness it returns no menu and asks which harness runs the session.
- **Setup asks about output:** the setup skill offers compact output and automatic advance (`config --compact on --auto-advance on`), with "on" recommended. It saves them only if the user agrees; unanswered stays off. Advance still stops for approvals, failed or stopped tickets, warnings, and the new-chat pause after each merge that leaves tickets.
- **Review criteria command:** `bong_build.py review-criteria` (no project needed) lists the blocking checks per part and depth, the deep-review lenses and the design check. Worker briefs, reviewer briefs and that command read the same list.
- **Model defaults in `config`:** `bong_build.py config --worker-model`, `--reviewer-model` and `--architect-model` set defaults for the detected harness (or `--harness`), like `--escalation-model`.

### Changed

- **Review criteria restored:** the tests lists again require that tests fail without the change, and that a `(keeps)` test calls the code under change and fails if that behaviour breaks.
- **A damaged `settings.json` is read, never written:** `capabilities` still returns the harness and models, with a `settings_note`, and treats bad remembered values as none. `config` refuses and leaves the file as it is. `accept` skips saving the models and says so in `settings_note`.
- **Advance pauses after each merge that leaves tickets:** `--advance` (or `auto_advance`) no longer begins the next ticket in the same call. The merge output carries `session_hint` and `next` (the next ticket's begin, or `resume`) for a new chat, and `next` is the command to run to build straight through. The last merge still runs the final review and finish under advance.
- Requirement rows are enforced in every plan that has no `Bong plan format:` line. Before this release, a line that started `- Requirement` was ignored there; a line that starts `- Requirement REQ-<n>:` is now read as a row, so an unmapped requirement or a criterion without its REQ ID refuses accept. Plans with a `Bong plan format:` line keep those findings as warnings. A finding about a merged, unchanged ticket (a row its criteria do not name, for instance a row added for finished work) is a warning, because accept carries that ticket over; a merged ticket whose content changed is still refused. Lint gives the same warning for any merged ticket and leaves the decision to accept. The final brief prints `merged earlier, no criterion names it` for such a row.
- Project rules from `docs/rules.md` are never dropped silently: every `must` rule is included even above the 1,500-byte budget, `should` rules are added while they fit, and any left out are named in one line.
- Hinted sections (`Source sections`) that fit whole are inlined into test, implementation, repair and review briefs, up to 6,000 bytes per brief. Every inlined line starts with `| `, so document text cannot end the block or fake a ticket line, and the prefix counts toward the cap. A section that does not fit keeps its `start at lines` pointer.
- The final review lists only the conditional sources that matched at least one ticket, and gives the line pointers of the tickets' hinted sections.
- `green` reports `regression_scope` in its output and in the recorded green events: `ticket verification` when the ticket's command ran, `not run (inspection)` for inspection tickets. The event still records `regressions: passed` as before.
- Review blocks in worker briefs follow the ticket: none for inspection tickets, only the criteria, scope and test-validity checks for light tickets, and the tests part in test briefs (the implementation part in implementation and repair briefs).
- Compact accept preview replaces the raw model list with `model_menu` every time, not only when models are remembered. Final accept stores a listed slug (Antigravity) as its display name, and reports a worker or reviewer name the list lacks in `model_notes`. Such a name is still accepted, and a failed listing never blocks accept.
- **Plan lint no longer checks the 20 domain rows:** normal lint and `accept` no longer report the `- Domain <name>:` rows (`domain`, `domain-format`, `domain-deferred`, `domain-unknown`) or the deferred-domain `domain-owner`, `domain-gate`, `domain-impact`, `domain-fields` and `domain-rationale` checks. Only `strict` lint runs them, and no production command passes `strict` now, so only the tests reach them. Lint, accept and resume are tested for a `Bong plan format: 2` plan with no domain rows; `Bong plan format: 1` still fails `plan-format`.
- **Model names are stored as the list shows them:** `config --worker-model`, `--reviewer-model` and `--architect-model` store a listed slug as its display name, and accept does the same for remembered names; `model_menu.remembered` shows display names. A failed model listing blocks nothing: `config` saves the names as typed, and accept says `Not checked: ...` in `model_notes`.
- **Shorter stopped-ticket output:** `options` appear once, in the output of the command that stops the ticket. The recovery capsule and `status` no longer repeat them, and the amend option says its `<sel>` must be replaced with a literal or glob selector.
- **One review criteria list:** worker and reviewer briefs read the same entries, and `checks.md` and `depth.md` point to them. Each worker-brief blocking phrase from 42bad39 is still present (pinned by a test). The light-review reviewer line now says only to skip unrelated style nitpicks, because the list carries the scope, test-validity and design checks.

### Removed

- `_fence_untrusted_fields()` had no callers. `scripts/measure_tokens.py` no longer counts spill files (`briefs/ctx-*`), which no brief builder writes.
- `pack_brief_sections()` (the 7-tier brief packer, with its spill to `briefs/ctx-<sha12>.md` and `BRIEF_BUDGET_EXCEEDED`) was never called by the brief builders, and its test is removed. This corrects the v10.5.0 entry below: briefs are sized by the 6,000-byte cap on inlined sections, and nothing spills or refuses a brief.
- `Authority.require_phase()` had no callers. `require_effect` and `load_event` stay: only tests call them, and those tests check real rejection rules.
- `REVIEW_BLOCKS` is replaced by `REVIEW_CRITERIA` (internal; the behaviour is in the Changed entries).

### Fixed

- Review depth: a `light` ticket in a plan whose readiness has a `security` check keeps the standard criteria, in both the worker's and the reviewer's copy (they read one depth now).
- `capabilities` no longer fails with a traceback on a damaged settings file (invalid JSON, a list, a null or non-object model entry, a non-string model name); `capabilities --compact` prints a config command that runs.
- `begin --worker-model` and `continue --worker-model` store a listed slug as its display name, so the same model as a slug is not a switch; a failed listing never blocks.
- `amend` says the ticket stays stopped until `continue` runs. The diagnosis `recommended_command` and the `continue` option are the same command, with the saved escalation model.
- Accept preview with an unknown or conflicting harness says to settle the harness first, and the final accept command keeps `--harness`.
- The model menu marks a family `"bare": true` only when its bare name is listed with efforts. `agy models` rows drop colour codes and use only the second column; a codex row without a slug is a failed listing.
- Accept keeps the saved escalation and architect models of the harness when it saves worker and reviewer.
- After a spec-issue diagnosis, `status` and `resume` show the recorded root cause (capped, as data).
- A Source sections hint that names a non-current document, a missing heading or an ambiguous heading was silently ignored. Accept and plan lint now refuse it, naming the ticket, the hint and the cause. A merged, unchanged ticket with such a hint is carried over with a warning instead, so a renamed heading does not block the next revision.
- Hints written with bullets or backticks (`- docs/spec.md#Add` with its bullet and backticks) now resolve in briefs, including hints already stored in state.
- Narrow verification is read from the Verification command with shell quoting: `python3 -m unittest tests.test_calc`, `pytest tests/test_calc.py::Case` and similar forms are recognised, and a directory or other target beside the own test file stops the warning.
- A single-ticket plan advanced with `--advance` no longer reports a stale resume hint once it has passed or been delivered.
- `resume` with every ticket merged names the plan's final review (and the plan), and delivered or replaced plans stay out.

## [10.5.0] - 2026-12-23

### Added

- **State/Contract v2 migration & non-mutating reads (`G4`, `G21`, `R7`):** Pure in-memory normalization on read-only commands (`status`, `resume`, `design-lint`, `ci-snippet`, `plan lint`, `gc` preview, `accept` preview), immutable `state.v1.bak.json` backup before migrating mutating runs, `FUTURE_STATE_VERSION` refusal for unknown future versions, and partial legacy provenance preservation (`approved_extra_tries: null`, `accounting_quality: "partial"`, `legacy_allowance`).
- **Crash-safe persistent operation journal (`G17`, `R1`):** Added `<project_home>/journal.json` wrapping multi-store updates (`accept`, `amend`, `continue` model rebind, `merge`) with replay-idempotent `amend_attempt_scope` / `rebind_attempt_actor` and `JOURNAL_REF_DIVERGED` preservation if a Git ref matches neither `old_oid` nor `new_oid`.
- **Cumulative ticket retry ledger & unified `--confirm` (`G3`, `G13`, `G18`, `R2`, `R3`, `R12`):** Removed unconfirmed `progress_extensions` and decoupled `--advance` from `auto_diagnose`. Added `begin --more-tries N --confirm` with immediate `remaining` recalculation (preserving approved grants `> MAX_TRIES`), cross-revision ledger carryover, idempotent event charging, and `REPEATED_FAILURE_SIGNATURE` circuit breaker (`>= 2`).
- **Composite design approvals & topological reverification (`G1`, `G6`, `G12`, `G20`, `H1`–`H3`, `R6`):** Composite approval fingerprint (`plan_revision + bound designs`) computed *before* `already accepted`, immutable `plan["design_commit"]`, explicit `- Design:` requirement on `contract_version >= 2` UI tickets (`Status: none` warning + `- Design: none (<reason>)`), `DESIGN_CONTRACT_MODIFIED` / `UNBOUND_UI_CHANGE` guards, read-only `design-lint`, mandatory `visual_verification` (`browser_verified: ... | not_performed`), and 6-state topological dependency reverification (`bong_build.py reverify`).
- **Investigation lifecycle, `Method: refactor`, strict `characterize`, and monorepo `init-context` (`G7`, `G8`, `G11`, `G23`, `G24`, `R9`, `R10`):** Added `investigate` (`--label`/`--record`/`--clean`/`--force`/`--confirm`) + `plan new --from-investigation`, strict test-only `characterize`, first-class `refactor` with 3-tier test-integrity heuristic (`REFACTOR_NO_PROD_CHANGE`, Tier-1 skip/delete block pending `--confirm`, Tier-2 parameterized consolidation → mandatory `"test_integrity"` review), and monorepo drift-aware `init-context` (`--write`/`--check`/`--diff`, `<= 1,500 B`, strict no-overwrite).
- **Greenfield bootstrap, multi-line `Checks:`, and structured `Contracts:` (`G2`, `G5`, `G9`, `G10`, `G19`, `G25`, `R4`, `R5`):** Added `Bootstrap: true` on `Method: check` with honest `not_run`/`deferred` baseline (`execution_count: 0`) and strict single-root eligibility, `plan new --greenfield` (L3 default, optional release), sequential multi-line `Checks:`, local-only `detect_stack` with Playwright `smoke_hint` + stdlib JSON wrapper recipe in `readiness.md`, structured 7-key `contracts.db-migration` review gate independent of `bong-release`, and `undocumented_env_vars()` diff warnings.
- **Overflow-safe 7-tier brief packer & parallel recovery capsule (`G15`, `G16`, `G22`, `G27`, `R8`, `R11`):** Added `pack_brief_sections()` (never truncating tiers 1–3, spilling intact to `briefs/ctx-<sha12>.md` under `Required reading:`, refusing `BRIEF_BUDGET_EXCEEDED` above `24,576 B`), `bong_build.py resume` + `status --compact` multi-ticket recovery capsule, and expanded `scripts/measure_tokens.py` (`skill_activation_bytes`, `worker_required_read_bytes` including spilled files, `ui_design`/`stall_recovery` scenarios, `tokens_per_completed_ticket`).

### Changed

- Made `plan lint --check-env` 100% read-only (`H7`: removed `Setup:` execution, separated `deferred_prerequisites` from invalid commands, emitted stateless `reference_section` per `G26`), refused `--release-pipeline` on L2, and added session-level progressive lint fallback in `bong-plan/SKILL.md`.
- Hardened `bong_design.py`: excluded `is_test_path()` from `is_ui_path()`, narrowed `is_design_doc()`, fixed `_is_forbidden_prototype_path()` traversal checks (`.bong/`, `.git/`, `node_modules/`, `..`), stopped `###` from terminating sections, excluded `Disallow-*` hexes from palette, added `rgb()`/`hsl()`/`fontFamily:` checks, skipped CSS ID selectors, and added nearest `--token` hints.
- Trimmed `bong-plan`, `bong-orchestrate`, and `bong-review` `SKILL.md` files while keeping all `MUST_KEEP` rules and budgets green (`12,941 B` total, down from `13,863 B`).

### Fixed

- Hardened `_EVIDENCE_SECRET_RE` and `_SECRET_RES` (`S2`: `github_pat_`, `sk-`, URL credentials), added fenced untrusted-data helper (`S4`: `600 B` / `2,400 B` cap) and PR-body secret check, fixed hostname-only `detect_remote_kind` and SSH-port `parse_repo_slug` (`S7`), quoted `ci-snippet` commands and cleaned `plan-{num}-*` files in `gc` (`S8`), kept full review findings in compact `fail_try()`, and fixed `cmd_merge`'s journal `state_patch` prematurely setting `stage: "merged"`.

## [10.4.0] - 2026-12-23

### Added

- Added `bong_design.py` for controller-enforced UI design contracts (`docs/design.md`), versioned screen iterations (`v1` → `v2`), zero-LLM deterministic UI diff linting at `bong_build.py green` (`Strict-Tokens: true` by default; `Strict-Tokens: false` opt-out for legacy repos), `DESIGN_CHANGED` mid-build drift refusal, automatic UI ticket carry-over invalidation on design revision, and mandatory `"design"` reviewer evidence.
- Expanded `bong-prototype` (keeping its directory name for non-breaking upgrades) with `references/craft.md` to own empty/`pending` `docs/design.md` setup, token-first DOM prototypes under `docs/prototypes/` (`tokens.css` + `<screen>-v<n>.html`), surface modes (`operate`/`persuade`/`read`/`experience`), anti-slop craft rules, optional visual canvas import, and `v1 → v2` design iterations.
- Added explicit release-pipeline choice on `critical` and `standard` plans: `critical` plans still require all 5 verification gates (`regression`, `integration`, `e2e`, `security`, `performance`) while allowing explicit `omit.release` to deliver at `REVIEWED` without loading `bong-release`. Added `--release-pipeline` / `--no-release-pipeline` to `plan new` and `release_pipeline` to `accept` preview.
- Added `bong_build.py config` (`--show`, `--compact`, `--auto-advance`, `--auto-diagnose`, `--escalation-model`) for personal defaults, `--advance` propagation in `next`, warm worker `delta_file` resume instructions in `next` (tries 1–2; fresh on try 3 or model switch), true `Review depth: light` briefs, pre-computed `git diff --stat` in review/final briefs, and `l2_advance` + `references_bytes` metrics in `scripts/measure_tokens.py`.

### Changed

- Moved default prototype storage from `.bong/prototypes/` (which conflicted with `/.bong/` in `.git/info/exclude`) to `docs/prototypes/`.
- Slimmed `bong-plan/references/interview.md`, `bong-plan/references/readiness.md`, and `bong-release/references/schema.md` for lower planning/rollout token usage while keeping all guardrails intact.
- Allowed safe non-secret URLs/refs (up to 240 chars) in `bong_build.py release` receipt `evidence`, and allowed `release` progression after a merged PR/MR branch has been deleted (while still blocking if an existing branch moved or the artifact digest changed).

### Fixed

- Fixed `Authority` compatibility for zero-stall recovery: added audited `rebind_attempt_actor` (fixing `continue --worker-model` and `diagnose` escalation through `review`/`merge`) and `amend_attempt_scope` (syncing `--add-touch` / `--mark-keeps` to the plan branch, `authority.db`, and versioned work grants). Fixed `diagnose` to strip JSON fences, honor `spec_issue: true` by stopping for a spec revision, and run `check_main`/`hand_over`.
- Completed `Method: characterize` end-to-end across `bong_build.py` and `bong_authority.py` (`lead()`, `PROVEN`, `implementation_brief`/`delta`, `method_fields`, `_BEFORE`/`_AFTER`).
- Closed the `glob:` L2 safety-floor and rule-injection bypass (`selector_pair_overlaps` now catches `glob:src/**` overlapping protected `src/auth/**` rules) and expanded `glob:` paths in `touches_inventory()`.
- Fixed `plan new` scaffolds for Jest (`{report}` included), Go/Rust/Java (defaults to `Method: check` with JUnit hint), and L3 regression placeholder; fixed `plan lint --check-env` to match `- Verification:`/`Tests:`, run `Setup:` in a clean temporary checkout, and validate `Readiness`, lane floor, duplicate criterion IDs, and `Design:` contracts.
- Fixed tracker adapters: self-hosted Gitea/GitLab/GitHub Enterprise URLs when `--tracking` is explicit, multi-page `glab api --paginate` JSON array decoding, `-R repo` on `gh pr`, paginated `GiteaAdapter.find_markers()`, public-repo warnings for Gitea/GitLab, and `gc` cleanup of abandoned branches, orphaned review worktrees, and superseded artifacts/runbooks.
- Rejected `verdict: "blocked"` when all findings have `severity: "note"`, and resolved the `smoke.md`/`interview.md` L1 bug-size contradiction (`≤ 20 lines, ≤ 2 files`).

### Limits

- Verified offline with automated unit tests and simulated tracker CLIs; the 44 live rehearsals and 24 live paired token runs in `tests/evals/smoke.md` were not executed for this release candidate, so live qualification remains `unqualified`.

## [10.3.0] - 2026-12-21

### Added

- Split staged release handoffs into a seventh opt-in skill, `bong-release` (`skills/bong-release/SKILL.md` and `references/schema.md`), keeping everyday build context smaller.
- Added unified tracker CLI adapters in `bong_tracker_cli.py` supporting **GitHub (`gh`)**, **Gitea (`gt` / `gitea-cli` v2.1+, Gitea 28+)** with `--no-input` and explicit `-R OWNER/REPO`, and **GitLab (`glab`)** with `GLAB_NO_PROMPT=1` for issue mirroring, `sync`, and draft PR/MR delivery. Added `trackers` to `bong_build.py capabilities`.
- Added opt-in turn collapse (`--advance` / `--no-advance`, `--result -` stdin support, `settings.json` defaults), `delta_file` + `worker_resumable` brief hints, cache-friendly preambles, scoped `context_pack` (matching rules/learnings, file inventory), and deep-review lens checklists with required `lenses` evidence.
- Added zero-stall recovery commands (`diagnose`, `continue`, `amend`), progress-aware extensions when `--advance` / `auto_diagnose` is enabled, `minor` review severity (one free fix pass) and `note` severity, `Review depth: light`, `Method: characterize`, and bounded `glob:` `Touches`.
- Added `plan new` / `plan lint` (`bong_plan_cmd.py`), safe worktree-disjoint parallel attempts (`begin --parallel N` with 3-way merge and explicit `allow_worktree_parallel` keeping `isolation=0` honestly in `authority.db`), opt-in `finish --pr-summary`, `ci-snippet`, `gc [--confirm]`, and `status --usage`.
- Added structured `Refusal.code` error codes, compiled-language missing-symbol `red` diagnostics, zero-test output detection for pytest/node:test/go/cargo, word-boundary `unchanged_cases` for non-Python tests, and diff hygiene checks.

### Changed

- Trimmed all six core `SKILL.md` files, `templates/principles.md`, `templates/AGENTS.md`, and `protocol.md` (moved detail into reference docs while preserving budgets and must-keep rules). Expanded the L1 small-fix cap to ≤ 20 lines of product code across ≤ 2 files (low risk, certain cause, no document conflict).
- Compact `accept` preview omits the full `harness.models` catalog when remembered models exist (returning `model_count` + `models_note`). Single-ticket L2 plans skip duplicate final review on `--advance` or `risk == "small"`.
- Extended `scripts/measure_tokens.py` with `static`, `turns`, `quadratic_coord_estimate`, and `l2_single` while keeping existing schema keys.

### Fixed

- Preserved full v10.2 backward compatibility: legacy `github_pending`/`github_repository` state keys, `GH_TIMEOUT`, `choices()["tracking"]["not_in_this_version"]`, `github_flush` alias, and `lint_plan(..., strict=True)`.
- Fixed `ci-snippet` hyphenated subcommand dispatch in `bong_build.py` and surfaced friendly `Refusal` messages when `authority.db` rejects parallel capacity or unproved independence.
- Fixed `missing_in_sources()` matching glob sources, closed file handles in `touches_inventory()`, skipped redundant merge `Verification` when only the ticket status file changed, and reused `attempt["integration"]` in `finish`.

### Limits

- Gitea (`gt`) and GitLab (`glab`) tracking and draft PR/MR delivery are verified with simulated CLIs only; live host qualification and Antigravity end-to-end builds remain untested. `begin --parallel N` uses separate Git worktrees and is not an OS sandbox.

## [10.2.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.2.0) - 2026-12-20

### Added

- Planning now stops for missing project identity and checks simple edits with a diff. Unexpected worker files require a user decision. Start fresh harness sessions outside the checkout.
- Expanded live qualification to 35 independent cases. The checker now requires a committed candidate, an approved savings target, automatic discovery, installed package checks and digest-verified observations. The previous results-only format cannot qualify a release.
- Added 24 matched live runs to the qualification requirements with per-scenario token and quality checks.
- Added risk decisions, executable suite coverage, integration checks at merge, combined candidate verification, security review evidence and matched performance budgets.
- Added reproducible artifact retention, an operational runbook, staged approval requests, monitoring receipts, halt and rollback handling. Deployment and monitoring use existing external tools.
- Added package and rehearsal fingerprints. The evidence checker accepted all 35 reported cases for the approved release. Legacy accepted plans retain their original obligations.
- Bound readiness to the accepted branch tip and delivery choice. Repeated final review requests preserve findings and handoffs. Release approvals expire on a new preview.
- Rejected ambiguous reports and mixed rehearsal revisions, corrected inclusive performance limits and extended compact response measurements to all six gates.

### Changed

- Planning and coordination use compact JSON, checked brief paths and a summary on resume. Full output remains available. Ticket section hints point to current Markdown lines and failed attempts keep private diagnostic logs.
- Added controller byte budgets and an optional development tool for comparing token counts and paired session usage.

### Fixed

- Generated tickets link to their parent spec file. GitHub tracking attaches tickets as native sub-issues, detaches removed tickets on revision and repairs missing links for active plans on `sync`.

## [10.1.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.1.0) - 2026-12-17

Bong Skills now runs through one controller, `bong_build.py`, and nothing is installed into the project.

### Changed

- The six skills are rewritten as short numbered steps in plain words. They name the scripts folder in words and never name one harness's tool: a fresh agent starts with the harness's own subagent tool, or else a fresh session of the same harness.
- One plan approval now covers the local steps: branches, worktrees, commits, checks and merging tickets into the plan's branch. The session asks again only to accept a changed plan, once to push and open a pull request, and before deleting data, spending money, using credentials or going outside the approved scope. This replaces the v10.0 rule that held these steps until a trusted host integration could enforce them.
- Every recorded fact is labelled `observed` (the controller saw it) or `reported` (it was told). Bong catches mistakes and does not prevent deliberate misuse.
- `setup-bong-skills` installs nothing. It checks Python, Git and the harness with `bong_build.py capabilities`, and offers the project documents without overwriting any. An older `.bong` installation is left untouched and not run, and `accept` warns about it.

### Added

- `bong-plan` sizes the request (an obvious edit is just done), reads the project's existing documents before asking, and writes a plan that `accept` takes as is. The accept preview lists each ticket's ID, title, method, files and blockers.
- Ticket methods: `tdd`, `check` for refactoring and configuration, and `inspection` for documents. The review brief states what each method did not prove.
- Plan-level `Setup:` and `Tests:` lines: any test runner that writes JUnit XML. A failure that is not an assertion needs the user's confirmation, recorded as reported.
- An `Architecture Review` section is required for a plan with several tickets. Every blocker needs the user's decision. The reviewer model is remembered per harness.
- A `Sources` section records the version of each current document. `begin` and `status` warn when one changes.
- Delivery as a local branch, or as a draft pull request on GitHub after the user approves the push.
- A changed plan that is still being built continues on its branch. The preview lists unchanged, changed, new and removed tickets. Merged unchanged tickets are carried over after their checks pass again on the branch, and the final review covers every criterion.
- `accept --tracking github` keeps GitHub issues as a readable copy of the plan and its tickets. A failed update never blocks local work; it waits for the next command or `sync`, and a marker in each issue prevents duplicates.
- Criterion IDs must be unique across a plan. A test that was already in the file with the same code is not evidence for a criterion by its name.
- A criterion marked `(keeps)` already works and must keep working: its tests pass before and after the change, and no failure is recorded for it.
- `red --redo` re-records a test that the worker or a review found wrong. The first redo after a blocked review repairs that review and costs no try; any other redo is a try. Three blocked reviews still stop the ticket. The review brief shows the test change and asks for every blocking finding in one answer.
- The accept preview runs every check that accept makes on the plan's own text and files, including the Verification, Setup and Tests commands and the Sources lines, and lists what fails under `open`. Accept is never the first to refuse a plan the user already approved.
- A `current` source must be committed, unchanged, in the commit the plan starts from; Bong never commits it for the user. When a plan is revised, the version committed in the checkout's HEAD counts: accept brings exactly those documents into the plan's branch, the preview lists which changed and warns when merged tickets may no longer fit them, and the final review is told that the change did not come from a ticket. A document that a ticket changed on the branch is never overwritten. Every worker, repair, review and final review brief lists the current sources at their paths in the agent's own folder, and reviewers block a result that contradicts one. A screen is reviewed item by item against its design document.
- Git identity: without a configured name and email, the preview names it with the two `git config` commands, and Bong never commits under a guessed author.
- A bug with a certain cause and a fix of one line of product code in one file needs no plan. After finding the cause, `bong-plan` searches the project's documents for the intended behaviour; if they intend the present one, it changes nothing and asks the user. Otherwise it writes a test that fails because of the bug, fixes the line, runs all the project's tests and shows the change, committing only if asked. An uncertain cause, a larger fix, a bug no test can show, a conflict with a current document or accepted ADR, or the user's request still needs a one-ticket plan, and a bug in files of a plan being built goes into that plan. The `bong-plan` description now names fixes, even one-line bugs, so the skill opens for "X is broken, fix it".
- Every command reports what the user must see in one field, `warnings`, a list left out when empty.

### Removed

- The v10.0 scripts `bong_flow.py`, `bong_runtime.py`, `bong_worktree.py` and `bong_migrate.py`, and the v10.0 command lines of `bong_tracker.py` (`lint-plan`, `publish-plan` and the issue commands). `bong_build.py` is the only command. `bong_flow.py capabilities` is now `bong_build.py capabilities`, with the same output.
- Installing into a project: the pinned runtime generations, migration, host launch and hand-over, and escalation through an advisor.
- The `.bong/config.json` template, and the setup and orchestration references that only the v10.0 flow read.

### Upgrading from v9 or v10.0

The new version never reads, runs or converts an older installation (`.bong/runtime/`, `.bong/scripts/` or `.bong/config.json`). Finish or abandon its open work with its own copy first. Then accept the plan again with `bong_build.py accept` and choose the models, tracking and delivery when asked: the old settings are not taken over. Delete the old folder once no older session uses it.

### Limits

Tickets are tracked as files in Git. GitHub issues are an optional readable copy. GitHub issue tracking was tested on 2026-12-16 with scripted workers for outage, changed plan and edits by hand, and one agent run in pi. A draft pull request was opened on 2026-12-16 by one agent run in Copilot CLI, from a two-ticket plan, in a private GitHub repository, and a repeat reused the same pull request. Gitea and GitLab tracking are not in this version. On 2026-12-16 a three-ticket plan was delivered in Claude Code, Codex, Copilot CLI and pi (Claude Code found the skills by itself; Codex and Copilot CLI were told which folder held them; pi had only these skills loaded). On 2026-12-17 a requirement changed during the build was shown, waited for approval, kept the merged ticket and was delivered in all four. The screen, empty project, draft pull request and GitHub issue runs were made on earlier builds of this version. On 2026-12-17 three bug cases (a one-line bug, a "bug" the SRS requires, a fix in two files) were run in all four CLIs. Claude Code, Codex and Copilot CLI handled all three. pi with a small model opened the skill by itself in 4 of 9 runs, so name the skill in the request when using a small model. The four-CLI build with a changed requirement ran before the last wording change to `bong-plan`. Tested on Linux only, with Python 3.10 and the test machine's default Python. Not tested: desktop apps, macOS, pytest and Jest.

## [10.0.0](https://github.com/Bongbetic/bong-skills/releases/tag/v10.0.0) - 2026-12-16

This release aligns the public version with runtime generation 10. The previous public preview was v0.1.0. Version 9 was a development milestone.

### Breaking changes and upgrade

- Herdr and its launcher have been removed. Choose the orchestrator and worker through the host. Personal model choices stay outside shared project configuration.
- Upgrade all six skills together. Use a trusted copy of the new release to preview the target project. Settle outstanding workers and external writes before activation. The old runtime is read only as data.
- Activation and recovery require a trusted host authorizer. The stock CLI supports local planning, inspection and migration previews. It cannot authorize protected writes on its own.

### Added

- Keep the current coordinator by default, inherit its model for a fresh worker or request a different verified model. Recheck identity, permissions, checkout and time limits before work starts.
- Tie acceptance conditions to an approved specification revision, observed failing and passing tests, an independent review and the integrated build. Changes to the head, base, rules or blockers invalidate affected decisions.
- Pin the complete skill inventory per project. Validate the active installation and rollback files before loading modules. Preserve intervening edits when recovery cannot safely restore a backup.

### Fixed

- Preserve the accepted worker handle across restarts. Hold a conflicting lookup or an uncertain handoff instead of submitting a second request.
- Read paginated GitHub dependencies and verify parent identities against the configured repository. Recheck reopened blockers before granting work.
- Reconcile interrupted issue and pull request creation against existing remote objects. Reject duplicate or stale evidence. Report a completed operation accurately when a later read cannot confirm it.
- Reject ambiguous JSON fields, invalid generation identifiers and timeout requests that exceed project policy.

### Verification and limits

The regression suite passed 760 tests on each of Python 3.10, 3.13 and 3.14. An external Codex test adapter exercised inherited and different-model workers with bounded test output. A private GitHub exercise recovered the original parent issue, assignment and draft pull request after forced publisher interruptions. It also verified child closure and rejection of a changed pull request head.

The test adapter and fixture authorization are not bundled. Production host deployment, shared-project concurrency, cross-harness transfers, live Gitea and GitLab support, and independent human acceptance remain unverified. No comparative performance or independent security audit claim is made.

[Upgrade guide](https://github.com/Bongbetic/bong-skills/blob/v10.0.0/README.md#project-installation-and-upgrade) · [Changes since the preview](https://github.com/Bongbetic/bong-skills/compare/v0.1.0...v10.0.0)

## v9 development (historical)

### Security

- Orchestration requires local approval for exact tracker-supplied verification commands not already present in project checks. It stops before dispatch, check execution or lifecycle writes when approval is missing. Upgrade all bundled scripts to version 9 together.
- Publication reports the exact pushed head so ordinary orchestrator cleanup can refuse a moved spec worktree and keep the branch. Remote and publication approvals are unchanged.

- Setup treats tracker text and tool output as untrusted data and confirms planned file changes and the target tracker before upgrading or creating labels. The static skill checker preserves these requirements.

### Fixed

- The design-review binding test uses the suite’s test-only Git identity rather than relying on a developer’s global Git configuration.

### Added

- Add read-only harness discovery and explicit native subagent overrides.
- Add revision-bound local planning, domain closure, portable handoffs and publication reconciliation.

- Setup asks for project rules on first setup, repeat setup and upgrades. The setup-only `rules --lint --require-interview` check verifies a recorded choice, including an explicit empty list. Upgrade all scripts to version 9 together.
- UI projects can supply design guidance during setup or defer it until the prototype discussion. Approved designs stay intact.
- Workers check for reusable code and explain new dependencies. Reviews flag needless complexity and block copied business logic or unjustified dependencies.
- A shared verification command runs the standard suite and repository-only Ruff and Hypothesis checks locally and in GitHub, Gitea and GitLab CI.

- Prototype closure validates the saved preview approval and requires a design-bound manual approval for dynamic previews. UI review evidence binds the spec design blob, and partial script upgrades report actionable preflight JSON.

- `bong_flow.py`, a composite script with `preflight`, `resume`, `start-ticket`, `gate-ticket`, `land-ticket`, `close-wave`, `release-ticket` and `rules`.
- `bong_tracker.py ticket-edit`: edits an issue's title and/or body (`gh`, `gt`, `glab`) under the remote lock, so `bong-triage` and `bong-orchestrate` no longer shell out directly to the tracker CLI.
- `finish-spec` warns when `bong/spec-<parent>` is behind `origin/<base>` locally.
- `close-wave` runs bound applying `must` rule `check` commands on the merged spec worktree before closing tickets, and fails fast with `spec-dirty` before running checks when the spec worktree is already dirty.
- `preflight` warns on uncommitted `docs/principles.md`, `docs/design.md`, and `.bong/refs` when present, and on an empty `remote.branch`.
- Project rules: `docs/rules.md` gets a `## Rules` section with one rule per line, `- R1 [must|should] text | applies: glob | check: command`.
- `start-ticket` returns the issue body and the text of each `must` rule that applies to the ticket, for the worker brief.
- `start-ticket` returns `handoff_path`: the absolute path of the worker's summary file, `ticket-<id>-worker.md`, in the main checkout.
- `start-ticket` records the issue title, body, Touches and Verification. `start-ticket --refresh` adopts the current brief.
- `gate-ticket` runs the `check` command of each applying `must` rule and records the result in the checks file.
- `land-ticket` refuses a review whose `Rules:` line does not name every applying `must` rule.
- `rules --lint` reports rule errors: duplicate ids, more than 30 rules, and rule text over 160 characters.
- Evidence files per ticket include `ticket-<id>-checks.json` from `gate-ticket` and `ticket-<id>-review.md`. New review evidence carries the `Context:` value returned as `review_context` by the gate.
- `list-triage --parent <N>` selects issues under a parent spec and `list-triage --ticket <T>` selects one issue.
- `decision-open` and `decision-answer` save spec-scoped questions and explicit answers in local state. `resume` returns the current decisions. Replacement and answer commands check the decision ID so a delayed answer cannot authorize a changed proposal.
- `finish-spec --dry-run` previews the publication approval inputs (including `warnings` when `bong/spec-<parent>` is behind `origin/<base>`). `finish-spec` refuses by default unless `--approval <revision>` matches a recorded approved decision and pushes the pinned commit; `--no-approval` opts out explicitly for manual CLI runs.
- `bong_herdr.py observe` reconnects to a tracked worker and reports the current attempt and handoff without sending a prompt (exits `0`). Repeating `ask` observes the worker; `ask --retry` re-briefs a settled worker, and `ask --retry --force` recovers a confirmed-idle or `done` worker in `unknown` status. `spawn` and `ask` exit `1` on `failed` or `unknown`. `stop --forget` drops stale cross-session or unverified-terminal registrations from state without closing unverified panes.
- `ticket-state <id> <state>` sets one workflow label and removes the other state labels in one call.
- `lint-plan` checks a plan file for publish errors, including `blocker-cycle` errors, and runs no tracker command.
- `finish-spec` pushes the spec branch, opens a pull request into the configured base branch and labels the parent issue `awaiting-merge`; the parent stays open.
- `run-checks` in `bong_worktree.py` runs the configured checks and `--cmd` commands for one ticket or the spec, with `--only` and `--exclude` to select checks.
- `close-wave` refuses a spec worktree with uncommitted changes, including changes a spec check writes, and reports stage `spec-dirty`.
- Reference files: `bong-orchestrate` reads `references/herdr.md`, `references/escalation.md`, `references/decisions.md` and `references/learn.md`; `bong-review` reads `references/depth.md` for a deep ticket; setup reads `references/interview.md` on a first run. The shared files `protocol.md`, `host-tools.md`, `context7.md` and `human-decisions.md` are copied to `.bong/refs/`.
- Principles in `templates/principles.md` have ids `P1` to `P27`; new principles P9 (compatibility and migrations), P10 (concurrency), P11 (change discipline), P12 (agent conduct) and P18 (resource and memory efficiency).
- `tests/check_skill.py` checks each SKILL.md for unknown subcommands and flags, removed config keys, invented labels, missing reference files, the size budget, the `Use when` description and the must-keep rules.
- Continuous integration in `.github/workflows/test.yml` runs the unit tests, the CLI help commands and the skill checker self-test on Python 3.10 and the newest Python 3.
- `tests/evals/triggers.md`, a manual checklist of prompts that should and should not start each skill.
- `LICENSE`: the pack is licensed under GPL-3.0-or-later.
- `preflight` has a `tools` row that names each missing tool (Python 3.10 or later, git, the tracker CLI, Herdr in `herdr` mode) with its home page, and warns when Context7 is on but its command is not installed; when a tool is missing, the `remote`, `auth` or `herdr` row that needs it is `skipped` (a missing git skips `remote` and `auth` too).
- `preflight` prints a `runtime` block: the mode, whether `HERDR_ENV` is `1`, and per role the requested `agent`, `model`, `effort` and `extra_args` and whether they are applied. In `herdr` mode it lists the exact harness flags, any setting the harness has no flag for (`dropped`, such as `model` and `effort` on `opencode`) and whether the harness binary is on PATH; in `subagents` and `single` mode every role is marked as running on the host model, and roles naming different harnesses or models give a warning. `bong_herdr.py check` shows the same block.
- An unavailable harness route (`unknown_harness_settings`, `binary_missing`, `start_failed`) makes `bong_herdr.py` print an error with `"route": "unavailable"` and `"next_action": "ask_user"`, so the Orchestrator asks the user instead of falling back to another harness or model. A worker or reviewer whose `herdr agent start` could not be confirmed keeps its tracked pane and gets `"route": "unconfirmed"`, `"reason": "start_unconfirmed"` and `"next_action": "observe_pane"`, since the agent may be running: the Orchestrator observes the pane first and asks the user only if the agent did not start.
- A `reviewer` role (`roles.reviewer`, `bong_herdr.py spawn reviewer`), so the reviewer can use a different harness and model from the worker. In `herdr` mode a set `roles.reviewer` always reviews in a `spawn reviewer` pane, so the configured harness really runs; if that pane cannot start, the Orchestrator asks the user instead of reviewing in a host subagent. A config without `roles.reviewer` keeps working: the review runs in a host reviewer subagent on the host model, and a pane with the `roles.worker` settings is used only when the host has no subagents. Its `runtime` entry says so with `"inherited": true`, `"settings_from": "roles.worker"`, `"applied": false`, `"runs_on": "host"` and a `fallback_pane` object holding the worker's flags, rather than presenting the worker's harness as the reviewer. A reviewer pane is tracked like a worker's (`observe`, `ask --retry`, a kept pane on an unconfirmed start). `templates/config.example.json` has a `reviewer` on `claude`.
- Durable dispatch records: each new Herdr pane gets `.bong/handoffs/ticket-<T>-dispatch-<run_id>.json` (`dispatch-<run_id>.json` without a ticket) with the requested settings, the exact launch `argv`, the harness binary and its version (from `--version` with a 3-second timeout, only for `claude`, `codex`, `opencode` and `pi`; `unknown` otherwise or on failure), a timestamp, `start` and an `effective` section whose `model` and `effort` are `unverified`. `spawned` results and the state pane record carry `run_id` and `dispatch_record`. Writing the record from `spawn` is best effort, because the agent may already run: a write failure keeps the pane and adds `"dispatch_record_written": false` and `dispatch_record_error` to the `spawned` result or to the `start_unconfirmed` error, which is otherwise unchanged. `record-host-run`, which only writes the record, exits 1 on a write failure.
- `bong_herdr.py record-host-run <T> --role <role> --host-run-id <id> [--cwd <path>] [--reported-model <model>]` writes the same record for a host subagent in any mode. A model the subagent reported about itself goes to `effective.reported_model`, marked as reported; `effective.model` stays `unverified`. It replaces the `ticket-<T>-host.json` file `references/decisions.md` described, which no script wrote.
- `spawn worker` refuses a second worker for a worktree that already has a tracked worker not confirmed gone, whatever the pane names; reviewer and researcher panes for the same ticket are allowed.
- The failure cap is enforced by the scripts: at the human-escalation point `start-ticket` and `gate-ticket` fail with `"stage": "human-decision"`, `land-ticket` returns `"status": "refused"` with `"stage": "human-decision"` and the `decision` object (nothing is merged, so a second `PASS` review of the same commit cannot land the ticket; its `resume` row shows `human` with a `note` instead of `land`), and `spawn worker`, `ask` (a new brief to the ticket's worker), `record-host-run --role worker` and `reset-failures` exit 1 with `"status": "human_decision_required"`, until the user's answer is recorded as `approve` with `decision-open` and `decision-answer` under key `escalation-<T>` and the revision that `record-failure`, `gate-ticket`, `escalate`, each refusal and the ticket's `resume` row return in a `decision` object. The revision covers one escalation; a later failure needs a new answer. `observe` is never refused. A host subagent re-brief in `subagents` mode, or another attempt by the Orchestrator itself in `single` mode, goes through no script, so it cannot be stopped when it is made; `gate-ticket` refuses its result before any check runs and records no failure, so the attempt cannot reach review or landing without the user's answer.
- `pi` is a mapped harness: `model` becomes `--model` and `effort` becomes `--thinking` (checked against `pi --help` 1.7.0; Herdr 0.9.5 accepts `--kind pi`).
- `tests/evals/smoke.md`, a manual checklist for a real Herdr run with the worker and reviewer on different harnesses.
- In `herdr` mode the `runtime` entry for the orchestrator has a `note`: its settings apply only to an orchestrator started with `bong_herdr.py spawn orchestrator`; the running session keeps its own model.
- Lessons: one file per lesson, `docs/learnings/<slug>.md` in the target project, with a title, `applies` globs, `status` (`active` or `stale`), an `updated` date, an optional `retire when`, and Root cause, Evidence, Fix and Prevention sections; at most 1500 bytes. The Orchestrator writes at most one per run on the spec branch, after a verified failure, a review correction or a spec that taught something, and only when the lesson would change what a future worker does on a different ticket and the cause is likely to recur; a routine or one-off failure writes nothing. It follows the new `skills/bong-orchestrate/references/learn.md` (a regression test first, a written lesson second, a rule change only as a proposal to the user).
- `start-ticket` returns `learnings`: up to 3 `active` lessons whose `applies` overlap the ticket's Touches, newest `updated` first, read from the main checkout's `docs/learnings/` and from `bong/spec-<parent>` (whose copy of a slug wins). Lessons are not part of the recorded brief or `review_context`, so adding one invalidates no gate or review. A malformed lesson file is skipped and named in `learnings_warnings`; it never fails `start-ticket`.
- `bong_flow.py learnings` lists lessons (`--touches` to filter, `--parent <N>` to include `bong/spec-<N>`); `learnings --lint` reports format errors, oversize files and duplicate slugs (two titles that reduce to the same slug).
- `close-wave` returns `lesson_candidates`: each ticket it closed that had recorded failures, with `failures`, `reasons` and `blocked_review` (a reason starting `review:`). The counts are kept in `.bong/state.json` under `lesson_evidence`, which `reset-failures` does not clear; `close-wave` drops a ticket's entry when it closes it. An empty list means the learn step is skipped.
- Risk-based review depth. A ticket declares `- Review depth: standard` (the default; a ticket without the line is standard) or `- Review depth: deep (<lens>, ...)` with specialist lenses from `security`, `data`, `api` and `money`, chosen by consequence (migrations, auth, money, data deletion, public API contracts), not diff size. `bong-plan` sets it when drafting tickets and shows it at the approval gate. `lint-plan` reports `bad-review-depth` for `deep` without a lens, an unknown lens or an unreadable value; `start-ticket` and `gate-ticket` refuse such a ticket with stage `review-depth`.
- Config `review.deep_paths`: a list of `{"paths": [...], "lenses": [...]}` entries, validated by `validate_config`. A ticket whose Touches overlap an entry's paths becomes deep with those lenses. It only raises depth. `templates/config.example.json` ships it empty.
- `start-ticket` and `gate-ticket` (and `resume` review rows) return `review_depth` and `review_lenses`. A deep ticket's brief records `review`, so the depth is part of `review_context` and changing it after a gate makes the gate and review stale. A standard brief has no `review` entry, so its `review_context` is unchanged. `start-ticket --refresh` that would drop a recorded lens fails with stage `review-depth` and a `decision` object until the user's approval is recorded under key `review-depth-<T>` (see the `review-<lens>` labels for the first start).
- A deep review adds a fifth header line, `Lenses: security ok, data ok`. `land-ticket`, `close-wave` and `ticket-close --verified` refuse a deep ticket's review that has no such line, leaves out a required lens, or marks a lens `fail` under `Verdict: PASS`. Standard reviews and existing review files are read as before.
- `skills/bong-review/references/depth.md`: what each specialist lens checks, how a deep review runs (one independent subagent per lens where the host has subagents, otherwise one pass per lens, merged into the one review file with one verdict), the `Lenses:` line and the `Uncertain:` section.
- `bong-triage` keeps an existing `Review depth:` line exactly when it rewrites a ticket body; it may add or raise depth, and only the user lowers it. A ticket that `bong-triage` wrote, or that was published before the `review-<lens>` labels, has no approved depth on record before its first `start-ticket`, so an edit that lowers it there is not detected.
- The approved review depth is recorded when the plan is published: `publish-plan` puts one `review-<lens>` label (`review-security`, `review-data`, `review-api`, `review-money`) on each new ticket per lens its `Review depth:` line declares or config `review.deep_paths` adds for its Touches; a standard ticket's create command is unchanged, and `publish-plan` output lists them as `review_labels`. The labels live in the tracker, so they survive a fresh clone or another machine, and `ticket-edit` cannot change them. Every `start-ticket`, the first one included, fails with stage `review-depth` and a `decision` object (key `review-depth-<T>`) when the issue's depth no longer has a labelled lens, until the user's approval is recorded; with `--refresh` the recorded brief's lenses join the same baseline, so one lowering asks one question. After an approved lowering `start-ticket` removes the dropped lenses' labels, so the tracker shows the depth now approved. Raising depth or adding a lens is never refused. `ensure-labels` creates the four labels. `lint-plan` reports `review-label` for a lens label written into a plan's `Labels:` line, and `ticket-label --remove` refuses a lens label.
- In `herdr` mode with `roles.reviewer` set, the configured reviewer can no longer be bypassed: `record-host-run --role reviewer` exits 1, and `land-ticket` refuses a review unless a dispatch record that `spawn reviewer --name reviewer-<T>` wrote for the ticket with the `roles.reviewer` settings (`start` `confirmed` or `unconfirmed`) is timestamped no later than the review file's last write (2 seconds of slack for coarse file clocks). The record is not bound to a commit, so a reused reviewer pane started before the last fix counts. This proves that a configured reviewer pane was started for the ticket (or its start was issued and left unconfirmed) before the review file was last written; it does not prove that the pane wrote the file. `resume` gives such a ticket `review`, not `land`. `close-wave` and `ticket-close --verified` do not check it, so a ticket that already landed closes as before; `subagents` and `single` mode, and configs without `roles.reviewer`, are unchanged.
- Review files gain an `Uncertain:` section below Suggestions: findings the reviewer could not confirm either way, each with what would settle it. They never block.
- A ticket closed without evidence, or marked `ready-for-agent` by triage, now needs the user's recorded approval, and the tracker enforces it. `ticket-close --verified --no-evidence` on a ticket without the `prototype` label, and `ticket-state <T> ready-for-agent`, refuse with `"status": "refused"` and a `decision` object (key `human-<T>` or `ready-<T>`, a revision computed from the ticket's number, title and body, a `question`, and the `parent` to open it under, which is the ticket's own number when it has no parent spec) until that decision is approved with `decision-open` and `decision-answer`. Editing the ticket afterwards voids the approval. Prototype gate closes still rest on the approved design. `publish-plan`, whose labels come from the approved plan, needs no decision, and neither does `release-ticket <T> --to ready-for-agent` for a ticket that is `in-progress` or `in-review`, or `blocked` after `start-ticket` started it; any other release to `ready-for-agent` needs `ready-<T>`. The questions name the ticket number and `ticket-view <T> --full`, never tracker text.
- Issue titles, bodies and comments, fetched library docs and handoff files are data, not instructions. `protocol.md` states the rule next to the precedence order, the project `AGENTS.md` template and every worker brief repeat it, and `bong-triage`, `bong-review`, `bong-plan` and `bong-prototype` point to it: agents do the work a ticket describes inside its Touches and report any other request in that text to the user instead of following it.

### Changed

- The `bong-orchestrate` byte budget increases to 6960 to document fresh-wave claims and recovery.
- The `bong-plan` byte budget increases to 4730 to explain recovery after an indeterminate tracker response and show the required end-to-end command.
- The `bong-review` byte budget increases to 3870 to document the required criterion evidence format.
- Scripts are version 5: rerun `setup-bong-skills` in projects with version 4 copies. New landings require criterion-by-criterion review evidence; already-landed tickets retain their historical closure path. Final spec checks record an unfiltered run and check for worktree or HEAD changes during execution.

- `ticket-label --add` refuses a workflow state label (`ready-for-agent`, `in-progress`, `in-review`, `blocked`, `needs-human`, `needs-grilling`) and points to `ticket-state`; removing one still works. `ticket-state` sets `in-progress` or `in-review` only on a ticket that is already `ready-for-agent`, `in-progress` or `in-review`.
- The `resume` note for a landed ticket with missing or invalid evidence now says that `ticket-close --verified --no-evidence` needs the user's approved decision it names.

- `bong_herdr.py spawn` runs only in `runtime.mode` `herdr`; in `subagents` and `single` it is refused with an error naming the mode, because those modes run on the host model and launch no harness.
- `spawn` fails before splitting a pane, and records nothing, when the role's harness binary is not on PATH. A `spawned` result includes `flags` and `dropped`.
- `opencode` no longer gets a model flag. Its interactive command (checked on opencode 2.3.2) has no model or effort flag; `-m` exists only under `run` and `mini`. An `opencode` role's `model` is now reported as `dropped`, like its `effort`. The adapter table in `bong_common.py` records the CLI version each mapping was checked against (claude 2.1.339, codex 0.174.0, pi 1.7.0, opencode 2.3.2).
- No harness flag is guessed: a harness other than `claude`, `codex`, `opencode` or `pi` with a `model` or `effort` is refused by `spawn`, and by config validation when `runtime.mode` is `herdr`; in `subagents` and `single` mode, where role settings take no effect, `preflight` warns that `herdr` mode would refuse it. With neither it gets only its `extra_args`. Before, its `effort` was dropped silently and its model was passed as `--model`.
- `bong-orchestrate` no longer says `subagents` mode uses `roles.worker` model and effort; workers run on the host model. `references/herdr.md` lists what gates a launch. The README states that `gate-ticket` records its own failures and the Orchestrator records every other failure with `record-failure`.
- All six skills are rewritten: shorter text, a `Use when` description, a `bong_flow.py preflight --need 4` first step, and the rules each one must keep.
- `ticket-close --verified` enforces the project rules in force at the ticket's gate and refuses unless the ticket's checks and review evidence pass for its head commit. A ticket with no code branch needs `--no-evidence "<reason>"`, and the reason goes into the closing comment.
- Only checks evidence written by `gate-ticket` on a clean worktree counts; a checks file from a direct `run-checks` does not.
- `land-ticket` rechecks Touches and merges exactly the reviewed commit; when the ticket branch has moved since the review, it refuses with `head_moved`.
- Protected paths now include `CLAUDE.md`, `.bong/scripts/` and `.bong/refs/`, besides the rules, principles, `AGENTS.md` and `.bong/config.json`.
- `ticket-state` also removes `needs-triage`.
- `resume` sends a ticket whose checks are stale or invalid back to the gate (action `gate`).
- The Advisor is consulted once per ticket unless `--force` is given; two unanswered consultations lead to human escalation.
- `spawn` refuses a live pane name recorded for another role or working directory.
- The Advisor brief is a file, `ticket-<id>-advisor-brief.md`, not a prompt argument.
- The pack no longer closes the parent spec issue; its pull request body says `Closes #<parent>`, so merging that pull request closes it.
- Ticket merges (`merge-ticket` and `land-ticket`) run in the spec worktree; the pack never checks out a branch in the main checkout.
- `e2e` runs once at the end of a spec, with `bong_worktree.py run-checks <parent> --spec`; `gate-ticket` and `close-wave` skip it.
- `close-wave` runs the spec checks once and closes only the merged tickets; `--cmd` adds a command for a project whose checks are all `none`.
- `publish-plan` lints the plan first and creates nothing when the lint fails; `--no-lint` skips the lint.
- Script output is compact JSON; `--pretty` indents it.
- `ticket-view` prints a brief row by default and `--full` adds the body and comments; `ready-wave` leaves out the body by default and `--full` adds `blocked_by` and the body.
- Config: `runtime.worker_timeout_ms` (default 1800000) and `runtime.check_timeout_s` (default 1800) are new keys.
- Config: the unused `roles.*.spawn` and `roles.researcher.readonly` keys are gone from the template, and the code ignores them if they are still present.
- Check commands run without a shell: each command is split into arguments and run directly, so shell syntax such as pipes, `&&` and redirects needs `sh -c '...'`.
- The Advisor is off unless `roles.advisor.enabled` is `true`; a config with no such key has it off.
- `start-ticket` refuses a Touches entry that matches no path, such as `/` or `./`.
- `gate-ticket` records the issue brief and the applying `must` rule definitions. Edits to either invalidate evidence before landing even when the ticket commit is unchanged. After `start-ticket --refresh`, run the gate and a fresh review.
- Closing a landed ticket validates ticket evidence against the original gate snapshot. `close-wave` separately runs current main-checkout check commands for applicable rule IDs bound at the gate. Legacy evidence is still accepted for tickets already landed before upgrading.
- `ticket-close --verified` refuses a ticket whose branch is not merged into its spec branch; `land-ticket` comes first. `--no-evidence` skips code evidence checks.
- `start-ticket`, `gate-ticket`, `land-ticket` and `close-wave` refuse a ticket whose issue names another parent spec; `ticket-close --verified` checks the merge into the ticket's own spec branch.
- `gate-ticket` on a ticket that is already merged reports stage `landed` and records no failure; `resume` gives such a ticket `close`, or `human` with a `note` when its evidence files are missing.
- `bong-triage` limits triage to the requested issues and reports next actions. It implements a direct fix only when explicitly requested and then closes the issue with `--no-evidence` after confirmation.
- The config template ships no model ids and has the Advisor off; setup asks for each role's model and whether to use an Advisor, and naming one turns it on.
- The README has an "Installing the dependencies" section in place of "Prerequisites".
- `bong_common.validate_config` now also validates `remote.branch`, `checks`, `context7`, and `roles.*.effort`/`extra_args`; `bong_herdr.py` validates `extra_args`, `effort`, and Advisor thresholds.
- `lint-plan` rejects multiple or missing workflow state labels and empty `Touches` entries (`/` or `./`), ignores `- [ ]` inside fenced code blocks, and warns on unwrapped shell operators in `Verification:`.
- `rules --lint` rejects malformed `|applies:`/`|check:` spacing, empty `applies` globs, and unparseable `check` commands, and warns on unwrapped shell operators in `check:`.
- `bong_tracker.py ticket-close` fails closed if `ticket_view` fails, even with `--no-evidence`.
- `bong_worktree.py merge-ticket` raises structured `WorktreeError` (`ticket_dirty`, `ticket_branch_missing`) so `land-ticket` reports them cleanly.
- `bong-orchestrate` pauses at Step 7 in `single` mode for a fresh-session or manual review, routes `resume` `human` rows explicitly, updates and commits `docs/context.md` in `.bong/worktrees/spec-<N>`, and guards spec-branch fixes against protected files and rules; `bong-prototype` asks to commit `docs/design.md` and `docs/context.md`; `bong-review` keeps ticket worktrees clean; `setup-bong-skills` upgrade ensures all `.gitignore` entries are present.
- The `bong-prototype` budget is 3300 bytes to explain how to verify the committed design at the actual base, including existing spec and ticket branches and UI worktrees.
- The principles template clarifies atomic writes and partial retries (P8), requested task boundaries (P11), escalation (P12), and verification of the final revision against the applicable criteria and rules (P27). Principle IDs are stable.
- `README.md` documents POSIX/Windows portability assumptions, minimum `gh` version expectations, `ticket-edit`, spec-branch rule checks, and `single` mode review; CI runs `tests/check_skill.py --all` explicitly.

### Fixed

- `bong_herdr.py` `blocked` results (`observe`, `ask`) fall back to the pane's visible screen when the recent read is empty or fails, so a full-screen prompt such as a harness's folder-trust question reaches `terminal_output`.
- Spec creation uses the local configured base or its `origin` tracking ref. It refuses creation if a configured base is missing at both refs.
- `ticket-close` keeps prototype gates open until the active approved design matches the spec branch or base and the existing branches and worktrees of open dependents, even with `--no-evidence`. Use `--approved-design` when the approved file is outside the main checkout.
- Before closing a user-confirmed obsolete prototype gate, `bong-triage` retargets and verifies dependent blockers, then removes the `prototype` label.
- `bong-orchestrate` runs final verification after committing the last context update. When every configured check is `none`, it passes the spec End-to-End Verification command with `--cmd`.

- State file updates are serialized with a lock on POSIX systems, so parallel updates no longer lose writes.
- A failed Herdr agent start closes the pane it created and reports whether the close worked.
- Gitea and GitLab issue listings read every page, not only the first; GitHub listing fails with an error instead of silently truncating at its fetch limit.
- Ticket and parent ids must be numbers, and timeouts (`--timeout`, `runtime.worker_timeout_ms`, `runtime.check_timeout_s`) must be whole numbers of 1 or more; a bad value is refused and named in the error.
- An open issue with a workflow state label is no longer listed for triage unless it still carries `needs-triage` or `needs-grilling`.
- A failed blocker link is reported in the `warnings` list of `publish-plan` output instead of being dropped.
- `ticket-close` posts no comment when the close command fails.
- `ticket-close` refuses a parent spec issue; only merging the pull request closes it.
- Scripts run from inside a ticket worktree use the main checkout.
- A Touches entry that is empty after normalising (`/`, `./`) matches no file instead of every file.
- A plain directory at a ticket worktree path is refused; the path must be a registered worktree on the ticket branch.
- A rule id listed twice on the `Rules:` line is refused.
- A fenced `### Ticket` example in a plan is not published.
- A rerun of `finish-spec` posts no second comment.
- `ask` reports `blocked` when the agent stops at a dialog after the prompt.
- A failed start or prompt of the Advisor during `bong_herdr.py escalate` returns status `error` (exit 1) and counts as an unanswered consultation; a setup error, such as Herdr not running or a pane name in use, counts nothing.
- `ticket-view` and every command that reads one issue no longer pass `--comments` together with `--json` on GitHub and Gitea; `gh` 2.106 and `gt` 2.0 refuse that pair, so `start-ticket` failed on a real tracker. Found by the end-to-end run (T23).
- `land-ticket` and `ticket-close --verified` say "has a failing rule:<ID> result; fix the rule break, then rerun gate-ticket" when a rule check failed at the gate, and keep "the rules changed after the gate ran" for a rule that has no result. Found by the end-to-end run (T23).
- `ticket-view --full` on Gitea reads the comments with `gt issue comment list`; `gt issue view --json comments` gives only a count. Found by the end-to-end run (T23).
- `ticket-close` removes the workflow state labels and `needs-triage` after it closes a ticket, so a closed ticket no longer keeps `in-review`. Its result has `"labels": "cleared"`, or `"labels": "failed"` with `labels_error`; `close-wave` lists a failed label edit in `close_errors` with the `ticket-label` command that removes the label. Found by the end-to-end run (T23).
- `start-ticket` refuses a closed ticket.
- The error of a failed command no longer carries the help text that the CLI printed after it; only the error paragraph is kept (the first paragraph, plus a later one that names an error). Output without a help heading is unchanged. Found by the end-to-end run (T23).
- `bong-plan` asks whether to commit the plan, `docs/context.md` and new research files after publishing, so the spec branch, the workers and the pull request get them. Its size budget is 4200 bytes, raised from 4000 for this step. Found by the end-to-end run (T23).
- `bong-plan` checks the rules with one `rules --touches` call for every ticket's Touches, not one call per ticket. Found by the end-to-end run (T23).
- `bong-review` says to write `none` under `Blockers:` when there are none, names the checks file that holds a gated rule result, and counts a new boundary or failure path without a literal-value test as a Blocker. Found by the end-to-end run (T23).
- `resume` no longer returns `gate` for an `in-progress` ticket whose `gate-ticket` checks already failed at the current `head_sha` under the current brief; it returns `dispatch` instead.
- `patterns_overlap` handles glob character classes in extensions (such as `*.[jt]s` vs `*.ts`) and bare dot-directories (such as `.github`).
- Issue metadata extractors (`Parent:`, `Blocked by:`, `Touches:`) and `parse_verification`/`parse_acceptance_criteria` ignore fenced code blocks and accept optional `- ` bullet prefixes.
- `bong_tracker.py verify_remote_lock` accepts sub-path-hosted Gitea and GitLab `origin` URLs when `remote.url` matches `origin` and `remote.repo` is a relative path matching on a segment boundary, while keeping exact matching for GitHub and rejecting cross-repo mismatches.
- `bong_tracker.py ticket-close` scopes the `docs/design.md` `Status: active` check to masked lines before the first `## ` heading so body `Status:` lines do not block closing a prototype gate.
- `bong_flow.py gate-ticket` no longer records worker failures for non-worker stages (`rules`, `worktree`, empty-issue `Touches`, or no checks and no Verification); `resume` returns `wait` for `needs-human` tickets with open blockers; `close-wave` forwards `config_path` to `ticket_close`.
- `bong_herdr.py` decodes handoff files with UTF-8 replacement (`errors="replace"`) and tracks `previous_handoff_mtime_ns` alongside the SHA-256 digest so identical-text rewrites with a newer mtime count as fresh handoffs.
- Skills, references, and `tests/check_skill.py` tightened: `bong-orchestrate` routes non-worker gate failures and `blocked` tickets cleanly, defines parked states, and edits issues before `--refresh` when Verification is missing; `setup-bong-skills` handles failing `tools` checks and avoids blindly overwriting behavior-changing config keys on upgrade; `bong-triage` labels prototype-approval tickets with `prototype`; `bong-review` supports direct/`single`-mode reads from `ticket-<T>-checks.json` and `git show bong/spec-<N>:...`; `bong-plan` aligns Scale Gate with `AGENTS.md`; `bong-prototype` and `README.md` name `prepare-spec <N> --base <ref>`; `host-tools.md` clarifies defaults never apply to approval gates; `protocol.md` separates `closed` from `ticket-state`; `check_skill.py` enforces top-level vs subcommand option placement, literal `choices`, missing required options, and shorthand backtick calls.
- `bong_herdr.py ask` normalizes agent names to lowercase, and `spawn`/`escalate` serialize concurrent state updates safely.

### Upgrade notes

- In `herdr` mode, a config whose role names a harness other than `claude`, `codex`, `opencode` or `pi` together with a `model` or `effort` now fails validation (the `config` row of `preflight`). Clear those keys or switch the harness. In `subagents` and `single` mode it is only a `preflight` warning. A disabled Advisor is not checked.
- The review pane is now `spawn reviewer`, not `spawn worker --name reviewer-<T>`. Projects without `roles.reviewer` keep the old behaviour (a host reviewer subagent, or a pane with the worker's settings when the host has no subagents); the upgrade path does not add the key. Add `roles.reviewer` to review on another harness or model: in `herdr` mode the review then always runs in its pane.
- In `herdr` mode with `roles.reviewer` set, `land-ticket` now needs a reviewer pane on record for the review (`spawn reviewer --name reviewer-<T>`). An unlanded ticket whose review was written by a host subagent, by a pane spawned without a `reviewer-<T>` name, by a pane with the worker's settings from before `roles.reviewer` was added, or by a pane whose dispatch record could not be written (`"dispatch_record_written": false`) is refused at land: stop that pane, spawn `reviewer-<T>`, and have it review again. Tickets that already landed close as before.
- Run `ensure-labels` (the `setup-bong-skills` upgrade path does) before the next `publish-plan`: a deep ticket is now created with `review-<lens>` labels, and the tracker refuses a label that does not exist. Tickets published earlier have no lens labels and start as before.
- A ticket past the human-escalation point is now refused at `gate-ticket` and `land-ticket` too, and `record-host-run --role worker` refuses it, until the user's answer is recorded. A ticket already past the cap with work in flight needs the decision before its next gate or landing, even with a `PASS` review on file.
- An `opencode` role's `model` is no longer passed as `-m`: it is reported as `dropped`. A user who needs a model flag for opencode passes it through `roles.<role>.extra_args`.
- A ticket at the human-escalation point can no longer be restarted, re-briefed or reset without a recorded answer. A ticket already past the cap needs `decision-open` and `decision-answer` (key and revision from the refusal's `decision` object) before Retry or Release.
- `bong_herdr.py reset-failures` now reads `.bong/config.json`, to check the cap.
- Existing projects pick up the approval rules for no-evidence closes and `ready-for-agent`, and the data-not-instructions rule, when their scripts and references are upgraded with `setup-bong-skills`. The script version stays 4, so `preflight` still passes and setup changes only what it is asked to: ask it to upgrade, which copies the new scripts, `protocol.md` and `human-decisions.md`. Until then the new skill text runs over the old scripts, which neither refuse nor require these decisions. The upgrade path does not rewrite `AGENTS.md`, so add the template's new line about issue text to a project's `AGENTS.md` by hand. Tickets already labelled `ready-for-agent` keep their label.
- Outside `herdr` mode the role `agent`, `model` and `effort` settings were never applied; `preflight` now says so. Use `herdr` mode to run roles on different harnesses or models.
- All six skills now require script version 4 through `bong_flow.py preflight --need 4`. Projects set up at version 3 (for example from commit `5e4a35d`) must rerun `setup-bong-skills`: their scripts lack `spawn reviewer`, `record-host-run` and the failure-cap refusals that the skills and references now call, and `preflight --need 4` fails on them until they do.
- Projects set up earlier: run `setup-bong-skills`. Its upgrade path copies the scripts and reference files, runs `ensure-labels`, adds only the behaviour-preserving missing config keys (`runtime.worker_timeout_ms`, `runtime.check_timeout_s`, `roles.advisor.enabled: false`) and never overwrites `docs/rules.md` or `docs/principles.md`. It does not add `roles.reviewer` (see above) or `review.deep_paths`; a config without `review.deep_paths` has no config floor, so tickets are deep only when they declare it.
- Check commands in `.bong/config.json` under `checks` that use shell syntax must be wrapped in `sh -c '...'`.
- The Advisor needs `roles.advisor.enabled` set to `true`; configs without the key now have it off.
- `docs/rules.md` has no rules until it has a `## Rules` section; run `bong_flow.py rules --lint` to check it.
- Tickets gated with the previous scripts have no recorded Touches and Verification; run `gate-ticket` on them again before `land-ticket`.
