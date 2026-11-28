# 0005 – Palette: `text-secondary` darkened for WCAG AA

**Status:** accepted · **Owner:** backbone

## Context
The token build runs a contrast check (`npm run check -w @reposcope/design-tokens`). The reference palette's light
`text-secondary` (`#64748b`) reaches only 4.47:1 on the page background, below WCAG AA (4.5:1) for body text.

## Decision
Light `text-secondary` is **`#5f6b80`** (≥ 4.5:1 on `bg` and `surface`). All other reference colours are kept; dark
mode is unchanged.

## Consequences
A barely visible shift of secondary text; the contrast check runs in CI and fails on regressions.
