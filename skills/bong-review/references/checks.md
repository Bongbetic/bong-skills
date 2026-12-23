# Review checklist details

Load this file for `standard` and `deep` reviews (`light` reviews check criteria, scope, test validity, and any design contract directly from the brief).

## Verification & boundary checks

1. Each acceptance criterion is met: cite file, line, and the test or check proving it.
2. Tests prove behaviour and fail without the change. A skipped case, zero-test run, crash, changed assertion, or test that cannot fail proves nothing.
3. Limits, caps, and boundaries have a test past the boundary that fails if the limit is removed.
4. For each criterion, run one example of your own that the tests lack, at its boundary. When criteria or the diff involve dates or times, also check a time zone ahead of UTC and one behind.
5. A `(keeps)` test calls the code under change and fails if that behaviour breaks; block one that does not.

## Scope & design checks

6. Nothing outside the ticket's scope changed. No copied logic and no new dependency without reason.
7. Correctness, error handling, permissions, data loss, and the full user journey are sound.
8. For UI tickets (including `light`), verify the screen against the bound `docs/design.md` (`## Design Tokens` + `## Screen: <id>`): layout structure, tokens/colours, fonts, copy/headings, interactive states, breakpoints, and accessibility target. Include `"design"` evidence in JSON. Minor pixel deltas are `note` unless the design doc says `exact`.
9. A result contradicting a current plan document is blocked.
10. For a deep review, apply every requested lens in `references/depth.md` and return `"lenses"` evidence.
