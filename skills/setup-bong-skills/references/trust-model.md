# Trust model

## What the records mean

| Label | Facts |
| --- | --- |
| `observed` | Commits, diffs, test-file hashes, and the order and results of the tests and checks the controller ran |
| `reported` | Who approved, which model ran, who wrote the code, that a worker stopped, and that a reviewer was independent |

Two different model names do not prove an independent review, and no text claims that they do.

## What Bong cannot protect against

The session, the workers, and the controller all run as the same user. Any of them could edit files elsewhere, change the records, or skip the controller. `observed` test results assume an honest worker, because the tests are code the worker wrote. Bong catches mistakes and does not prevent deliberate misuse. For prevention, run the harness in a container of your own and protect the main branch.

To catch the likely accident — a worker editing the wrong folder — the controller saves the main checkout's uncommitted work to a private Git ref and compares its HEAD, branch, and file status before and after each agent turn. On a difference it stops and prints how to restore the saved state. Reviewers get their own copy of the commit, and no brief names the main checkout.
