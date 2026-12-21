# Measuring Bong Skills token use

## Controller and brief measurements

Run `python3 scripts/measure_tokens.py` in this checkout for UTF-8 byte counts. For token counts, run `uv run --no-project --with tiktoken python scripts/measure_tokens.py --tokens`. The tokenizer is optional and only used for development. The first run may download tokenizer data. The shipped controller and standard tests use only the Python standard library.

Both modes run the same disposable test fixtures with a simulated GitHub CLI. The program compares command results, try counts, warning presence, readiness, findings and labels. It counts controller responses for the coordinator and each distinct handoff file once for its worker or reviewer. It never launches agents. Temporary paths and commit hashes cause small differences between runs.

One measured run with o200k_base gave the following token counts. Each pair shows full and compact modes, respectively.

| Scenario | Responses | Coordinator | Reduction | Worker briefs | Reviewer briefs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Success | 15 | 6,473 → 2,460 | 62.0% | 1,763 → 1,763 | 1,368 → 1,387 |
| Interrupted | 9 | 4,555 → 1,351 | 70.3% | 874 → 872 | 489 → 487 |
| Failed | 6 | 5,210 → 2,451 | 53.0% | 2,193 → 2,208 | 0 → 0 |
| Readiness | 9 | 4,130 → 1,574 | 61.9% | 880 → 886 | 1,173 → 1,162 |

The success fixture includes two tickets and a final review. The interrupted fixture resumes a single ticket with two status reads. The failure fixture stops after three unsuccessful implementations. The readiness fixture exercises all six gates through RELEASE_READY. The benchmark requires at least 45% smaller coordinator responses for success and readiness. The regression suite also checks fresh-process recovery, 1, 10 and 100 ticket summaries, full diagnostics and a 45% minimum byte reduction for the two-ticket response projection.

## Live release qualification

Before measuring, record the owner's agreed whole percentage using the [qualification guide](../../tests/evals/qualification.md). The 45% fixture budget concerns coordinator responses only. The live target covers input plus output across all participating roles in each scenario. Retain unrounded totals for the decision. Record three full and compact pairs for each of success, interrupted, failed and readiness. Use the guide's grouped evidence format for release assessment. The standalone JSONL comparison below remains useful for diagnostics.

## Measuring actual sessions

Fixture counts exclude model replies, reasoning, cached input and project file reads. To compare real sessions, use per-call usage counters from the same harness. Match project revision, task, models, role assignments, checks and outcome. Use one pair ID per repeat. Run equivalent success, interruption and failure cases. Confirm the same approval decisions, warnings, findings, review independence and final state before accepting a comparison.

Keep exports outside the project. Supply one JSON object per model call, for example

```json
{"project":"fixture@revision","task":"sub","scenario":"success","pair":1,"mode":"full","role":"worker","model":"example","input":1000,"cached":200,"file_read":300,"output":180,"retries":0}
{"project":"fixture@revision","task":"sub","scenario":"success","pair":1,"mode":"compact","role":"worker","model":"example","input":910,"cached":190,"file_read":320,"output":185,"retries":0}
```

Use `coordinator`, `worker` and `reviewer` for the roles that participated. Input includes cached tokens and file reads. These subsets may overlap. Output includes any counted reasoning tokens. Record each retry once on its first call. Use per-call deltas for cumulative counters and exclude prompts, file contents and credentials. If the harness lacks a counter, leave the comparison unqualified until you can measure it.

Run `python3 scripts/measure_tokens.py --usage /path/to/usage.jsonl`. The report groups paired runs by role and model, reports cached and uncached input separately and counts total input plus output once. Compare file reads and retry counts before attributing a reduction to compact responses. No live usage export was used for the fixture results above.

## v10.3 byte measurements (baseline vs final)

Measured with `python3 scripts/measure_tokens.py` (UTF-8 bytes, standard library only):

| Static metric | v10.2 baseline | v10.3 final | Change |
| --- | ---: | ---: | ---: |
| Skill count | 6 | 7 | +1 (`bong-release` opt-in) |
| All `SKILL.md` bytes | 16,727 | 13,417 | −19.8% |
| Total description chars | 749 | 801 | +52 (budget: 1,000) |
| Templates bytes | 9,927 | 7,456 | −24.9% |

| Scenario | Turns | v10.2 compact coord | v10.3 full coord | v10.3 compact coord | Reduction | v10.3 quad (full → compact) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `success` | 15 | 8,276 | 22,706 | 8,634 | 62.0% | 192,882 → 70,636 |
| `l2_single` | 9 | 4,934 | 12,877 | 5,113 | 60.3% | 69,635 → 25,858 |
| `interrupted` | 9 | 4,594 | 16,153 | 4,773 | 70.5% | 89,981 → 25,938 |
| `failed` | 6 | 7,088 | 17,136 | 7,946 | 53.6% | 51,933 → 21,276 |
| `readiness` | 9 | 5,257 | 14,298 | 5,436 | 62.0% | 72,206 → 25,884 |

The default fixture exercises the v10.2-compatible path without `--advance`, so turn counts match baseline and compact coordinator payloads include the new structured metadata (`code`, `delta_file`, `worker_resumable`, zero-stall `next` options). Worker briefs in the default fixture reflect the new cache-friendly preamble and scoped `context_pack` inventory (`failed` worker: 6,842 B → 8,297 B). Turn-collapse savings from `--advance`, worker resume via `delta_file`, and single-ticket final-review skipping apply when `--advance` is enabled and have not yet been measured in live paired runs.
