# 0002 – Product name and design

**Status:** accepted · **Owner:** backbone

## Context
The repository contained a built prototype whose styling should be reused. The guide names the product
`PRODUCT_NAME = "RepoScope"`.

## Decision
- The product is called **RepoScope** everywhere (UI, API title, images, reports). The prototype's name and any
  third-party brand names, logos or wording are not used.
- The look of the reference build is kept: navy sidebar (240 px) with the three-bar brand mark, sticky top bar with
  search and `Strg K`, cards with 12 px radius and `elev-xs`, Inter Variable, the colour tokens and dark mode via
  `data-theme` on `<html>` (set before first paint). The built reference is archived in `docs/design/reference/`
  for comparison.
- All colours, fonts and sizes live in `packages/design-tokens/tokens.json`; components never hard-code colours
  (ESLint rule).

## Consequences
Visual changes are token changes. The archived reference is documentation only and not part of any build.
