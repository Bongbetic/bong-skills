# Human decisions

Use `python3 .bong/scripts/bong_flow.py resume --parent <N>` and its `decisions` rows to recover the current question, revision, ID and answer for each key. Keep the same local state file across sessions. An answer of `null` is pending. A timeout or recommendation supplies no consent.

```bash
python3 .bong/scripts/bong_flow.py decision-open <N> <key> <revision> --question "<exact question>"
python3 .bong/scripts/bong_flow.py decision-answer <N> <key> <revision> --id <decision-id> --answer approve
```

Open before asking. Ask only for a pending decision, using the host question tool or numbered chat. Record `approve` or `reject` only from the user, with the ID captured when asking. Retry interrupted commands with the same arguments. Reuse a matching saved answer. When inputs change, open the new revision with `--replaces <current-id>`. Replace a rejection for the same revision only if the user explicitly asks to reconsider. Keep credentials out of decision records.

## Prototype approval

For a prototype gate with a parent spec, use `prototype-<T>`. Bind the revision to exactly what the user sees. For a self-contained preview use `git hash-object --no-filters -- <file>`. For a committed preview use the full commit ID only when it fixes the route and its dependencies. Ask whether the user approves that exact preview. Record `Approve` as `approve` and either `Iterate` or `New direction` as `reject`. Recheck the fingerprint before using a saved approval. Approvals without a parent or for an unversioned dynamic preview stay manual.
