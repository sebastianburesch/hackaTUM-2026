# CCR-0142 – Erosion forensics

**Requested by:** dev/full-implementation · **Status:** proposed · **Date:** 2026-11-29

## Motivation
The finding origins (CCR-0141) answer *when, which commit, which PR* for one finding. For the erosion findings of a
repository (cycles, layer violations, API bypasses) management also asks: when did the erosion **first** appear, even
if it grew since, and how many bug fixes had to change code on both sides of it afterwards – compared with before and
with comparable files. All inputs are stored; nothing is added to the analysis run.

## Exact change
1. **Model** `app/domain/models/forensics.py`: `ErosionReport`, `ErosionObject`, `ErosionCost`, `GrowthStep`,
   `BoundaryFix` (claim level + template parameters, no free text, pseudonyms only).
2. **API**
   - `GET /api/v1/analyses/{aid}/erosion` → `ErosionReport` (top 15 by priority, rest counted in `skipped`).
   - `GET /api/v1/analyses/{aid}/erosion/{fingerprint}` → `ErosionObject` (404 unknown, 422 not an erosion rule).
   Repository analyses only (422 for systems). `ForensicsService` (`app/services/forensics.py`, LRU 32 per analysis)
   reuses `OriginService` – new method `context_for(analysis, fingerprint)` extracted from `origin()`, which behaves
   unchanged. Logic in the pure package `app/forensics/` (imports `app.origins`, domain, ports only).
3. **Statistics** `app/domain/algorithms/stats.py`: `rate_test` (exact conditional Poisson test via
   `scipy.stats.binomtest`, ≥ 5 events) and `benjamini_hochberg`.
4. **Import contract**: `app.forensics` joins "comparison, origins, forensics and renderers import only domain,
   contracts and ports".
5. **Frontend**: feature `erosion` (page, object detail, drawer line through `drawerSections` for
   ARCH-001/002/003/007).

## Rules
Never invents a commit (birth only from `trace`), no causal wording (tested over `erosion.json`), no persons,
deterministic (hash-based control selection), no effect on ranking, scores or actions.

## Known limits
- Lineage resolution is bounded by the analysed snapshots; shapes that appear and vanish between two snapshots are
  not seen. Predecessor matching (node subset) is a heuristic and can be wrong when modules are split or merged.
- Bug fixes are recognised by subject regex (`repository.history`); squash/rebase merges count as one commit.
- Temporal association, not causation: the before/after and control comparisons make it robust, not proven.
- Thresholds (`app/forensics/claims.py`) are project heuristics.

## Affected modules
Backbone (API, bootstrap, stats), BE-14 (documentation), new frontend feature `erosion`.

## Migration
Additive.
