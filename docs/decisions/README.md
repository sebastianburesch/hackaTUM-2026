# Architecture Decision Records

Numbering (Abschnitt 0.4): backbone `0001–0099`; module ADRs `1000 + n` with the module id in the title
(`1003-be-14-szz-window.md`). Format: context, decision, consequences. Heuristic thresholds in `rules/` cite their
ADR as `source: heuristic:ADR-NNNN`.

| ADR | Title |
|---|---|
| [0001](0001-backbone-architecture.md) | Backbone architecture: hexagonal Python backend, Postgres queue, React shell |
| [0002](0002-product-name-and-design.md) | Product name RepoScope; reuse of the existing reference design |
| [0003](0003-npm-workspaces.md) | npm workspaces instead of pnpm |
| [0004](0004-git-cli-and-mirror.md) | Git CLI (hardened) instead of pygit2; bare mirror in the backbone |
| [0005](0005-palette-contrast.md) | Palette: `text-secondary` darkened for WCAG AA |
| [0006](0006-analysis-dedup-index.md) | Analysis de-duplication only for succeeded analyses |
| [0007](0007-catalog-additions.md) | Artefact catalogue additions beyond Abschnitt 14 |
| [0008](0008-fixture-stub-steps.md) | Fixture stub steps and the "Stub-Daten" marker |
| [0009](0009-frontend-toolchain.md) | Frontend toolchain versions and minimal shell features |
| [0010](0010-priority-weights.md) | Heuristic: severity weights and effort cost in the priority function |
| [0011](0011-module-partition.md) | Heuristic: module partition thresholds |
| [0012](0012-noise-band.md) | Heuristic: noise band for trends |
| [0013](0013-architecture-conformance.md) | Heuristic: architecture conformance metric |
| [0014](0014-hotspot-score.md) | Heuristic: hotspot score |
| [0015](0015-docker-image.md) | Docker image: generated Dockerfile, tool fragments, tool registry |
