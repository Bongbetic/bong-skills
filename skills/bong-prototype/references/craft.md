# UI Craft & Iteration Guide

Load this file only when establishing a UI design system, creating clickable prototypes, or updating an approved screen design.

## 1. Surface Mode & 3-Axis Profile

Commit to these before writing HTML/CSS and record them at the top of `docs/design.md`:
- **Surface:** `operate` (apps/dashboards — clear hierarchy, fast scanning), `persuade` (marketing/landing — narrative rhythm, strong focal point), `read` (long-form/docs — measure, contrast, calm typography), or `experience` (immersive/interactive).
- **Density:** `compact` | `balanced` | `spacious`.
- **Motion:** `none` | `subtle` | `expressive`.

## 2. Anti-Slop Craft Rules

- **Typography:** Pick a deliberate display + body font pairing suited to the domain. Never default to generic `Inter`/`Roboto`/`Arial` unless the user or existing brand specifies them; list banned fonts in `Disallow-Fonts`.
- **Color & Tokens:** Define CSS custom properties (`--bg`, `--surface`, `--text`, `--muted`, `--accent`, `--border`, semantic states) in `docs/prototypes/tokens.css` and list exact approved hexes in `## Design Tokens`. Avoid pure `#000000` backgrounds, unapproved purple/indigo gradients (`#6366f1`, `#8b5cf6`), or unapproved hardcoded hexes.
- **Composition:** Match layout complexity to surface mode. Avoid cards-inside-cards, uniform 3-card filler grids, decorative glows, and `lorem ipsum` (use realistic domain copy).
- **States & Accessibility:** Design every interactive surface for `default`, `hover/focus` (`:focus-visible` ring, never bare `outline: none`), `loading`, `empty`, `error`, and `invalid`. Give every `<img>` meaningful `alt` text. Check `375px`, `768px`, and `1280px` breakpoints and WCAG 2.2 AA contrast.

## 3. Token-First Prototyping & `v1 -> v2` Iterations

- Store prototypes in `docs/prototypes/` (never `.bong/`, which Git excludes).
- Keep shared CSS tokens in `docs/prototypes/tokens.css` so production UI workers reuse exact variable names and pass the zero-LLM deterministic linter at `bong_build.py green` (`Strict-Tokens: true` by default; set `Strict-Tokens: false` only for legacy codebases).
- **Optional canvas import:** If the user already uses a connected visual design canvas (such as Paper or a local styleguide), read approved tokens and screen structure from it into `docs/design.md` — never require an external tool.
- **Iterating (`v1` → `v2`):** Use crisp adjustment levers (*denser / airier / bolder / quieter*). Write `docs/prototypes/<screen>-v2.html` (preserving `v1`), update `tokens.css` if tokens changed, set `Version: v2`, `Status: approved`, `Supersedes: v1`, and append `- YYYY-MM-DD: <screen> v1 -> v2: <delta>` under `## Design History`. After committing, revise/re-accept any active plan referencing `<screen>` so `bong_build.py` rebinds and rebuilds affected UI tickets.
