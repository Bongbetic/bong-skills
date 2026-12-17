# Deep review

A ticket with a deep review depth needs these lenses as well as the standard review. Do not lower the depth without the user's approval. Record each lens with its evidence for the exact commit.

- **Security:** sign-in, permissions, trust boundaries, secrets, untrusted input and what happens on refusal. Check that the wrong person cannot change protected data.
- **Data:** migration order, integrity, what a deletion removes, existing records, concurrent changes, backup and recovery. Check what must remain after a failure.
- **API:** inputs, outputs, versions, compatibility, paging, retries and errors, for the callers that exist.
- **Money:** units, currencies, rounding, ledger integrity, transactions, duplicate requests and partial failures.

A missing lens, a failed check, an open safety concern or a contradiction blocks. Say what is uncertain and what would settle it.
