# Review checklist details

Load this file for `standard` and `deep` reviews (`light` reviews check criteria, scope, test validity, and any design contract directly from the brief).

With a brief, block on the criteria and lenses in the brief. Only without a brief, run `python3 <scripts>/bong_build.py review-criteria`: it prints them as JSON (`criteria` by part and depth, `lenses`, `design`), and you block on each one. This file adds only how to check.

## How to check

1. Cite each criterion's evidence as file, line, and the test or check that proves it.
2. For each criterion, run one example of your own that the tests lack, at its boundary. For dates or times, also a time zone ahead of UTC and one behind.
3. For a UI screen (including `light`), compare it with the bound `docs/design.md` (`## Design Tokens` + `## Screen: <id>`): layout structure, tokens and colours, fonts, copy and headings, interactive states, breakpoints and the accessibility target. Include `"design"` evidence in the JSON. Minor pixel deltas are `note` unless the design doc says `exact`.
4. For a deep review, apply every lens from `review-criteria` and return `"lenses"` evidence.
