# Deep review

Use the approved risk and applicable lenses in addition to the standard independent review. Do not lower review depth without the decision owner's approval. Run checks only with current authorization for the exact command, working directory and policy. A specialist must be independent where the risk requires one.

- **Security:** inspect authentication, authorization, trust boundaries, secrets, untrusted input and denial paths. Verify that the wrong actor cannot change protected state.
- **Data:** inspect migration order, integrity, deletion scope, existing records, concurrency, backup and recovery. Check what must remain after failure or deletion.
- **API:** inspect input and output contracts, versions, compatibility, pagination, retries and errors across actual consumers.
- **Money:** inspect units, currencies, rounding, ledger integrity, transactions, duplicate requests and partial failures.

Record each required lens and its evidence against the exact candidate. A missing required result, failed mandatory check, unresolved safety concern or contradiction blocks acceptance. Clearly identify uncertainty and what could resolve it. A written verdict cannot replace proof. Recheck affected lenses after a changed scope, rule, candidate or base.
